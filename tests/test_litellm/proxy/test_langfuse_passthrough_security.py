import socket
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

import litellm
from litellm.proxy._types import UserAPIKeyAuth
from litellm.proxy.vertex_ai_endpoints.langfuse_endpoints import (
    _build_langfuse_proxy_target,
    _get_langfuse_proxy_credentials,
)


def test_dynamic_langfuse_host_requires_dynamic_credentials(monkeypatch):
    monkeypatch.setattr(litellm, "user_url_validation", True, raising=False)
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "global-public")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "global-secret")

    with pytest.raises(HTTPException) as exc:
        _get_langfuse_proxy_credentials(
            dynamic_host_supplied=True,
            dynamic_langfuse_public_key=None,
            dynamic_langfuse_secret_key=None,
        )

    assert exc.value.status_code == 400


def test_global_langfuse_host_can_use_env_credentials(monkeypatch):
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "global-public")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "global-secret")

    public_key, secret_key = _get_langfuse_proxy_credentials(
        dynamic_host_supplied=False,
        dynamic_langfuse_public_key=None,
        dynamic_langfuse_secret_key=None,
    )

    assert public_key == "global-public"
    assert secret_key == "global-secret"


@pytest.mark.parametrize(
    "endpoint",
    [
        "../api/public/projects",
        "%2e%2e/api/public/projects",
        "%252e%252e%252fapi/public/projects",
        "api\\public\\projects",
        "%2f%2fattacker.example/api",
    ],
)
def test_langfuse_proxy_target_rejects_traversal_paths(endpoint):
    with pytest.raises(HTTPException) as exc:
        _build_langfuse_proxy_target(
            endpoint=endpoint,
            base_target_url="https://cloud.langfuse.com",
            dynamic_host_supplied=False,
        )

    assert exc.value.status_code == 400


def test_dynamic_langfuse_proxy_target_rejects_internal_host(monkeypatch):
    monkeypatch.setattr(litellm, "user_url_validation", True, raising=False)

    with pytest.raises(HTTPException) as exc:
        _build_langfuse_proxy_target(
            endpoint="api/public/projects",
            base_target_url="http://127.0.0.1:3000",
            dynamic_host_supplied=True,
        )

    assert exc.value.status_code == 400


def test_dynamic_langfuse_proxy_target_preserves_host_header_for_http(monkeypatch):
    monkeypatch.setattr(litellm, "user_url_validation", True, raising=False)

    def fake_getaddrinfo(host, port, proto):
        assert host == "langfuse.example"
        assert port == 80
        assert proto == socket.IPPROTO_TCP
        return [
            (
                socket.AF_INET,
                socket.SOCK_STREAM,
                socket.IPPROTO_TCP,
                "",
                ("8.8.8.8", 80),
            )
        ]

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)

    target_url, headers = _build_langfuse_proxy_target(
        endpoint="api/public/projects",
        base_target_url="http://langfuse.example",
        dynamic_host_supplied=True,
    )

    assert target_url == "http://8.8.8.8/api/public/projects"
    assert headers["Host"] == "langfuse.example"


@contextmanager
def _http_server(respond):
    hits = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            respond(self)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield server.server_address[1], hits
    finally:
        server.shutdown()
        server.server_close()


def _internal_response(handler):
    handler.send_response(200)
    handler.send_header("content-length", "8")
    handler.end_headers()
    handler.wfile.write(b"internal")


@pytest.mark.parametrize("validation, follows", [(True, False), (False, True)])
def test_dynamic_langfuse_host_cannot_redirect_to_an_unchecked_address(validation, follows, monkeypatch):
    """GHSA-3j2q: only the first host was checked, and the shared client followed redirects anywhere."""
    from litellm.proxy.vertex_ai_endpoints import langfuse_endpoints

    app = FastAPI()
    app.include_router(langfuse_endpoints.router)

    with _http_server(_internal_response) as (internal_port, internal_hits):

        def redirect(handler):
            handler.send_response(302)
            handler.send_header("location", f"http://127.0.0.1:{internal_port}/secret")
            handler.send_header("content-length", "0")
            handler.end_headers()

        with _http_server(redirect) as (langfuse_port, langfuse_hits):
            host = f"127.0.0.1:{langfuse_port}"
            callback_vars = {"langfuse_public_key": "pk", "langfuse_secret_key": "sk", "langfuse_host": f"http://{host}"}
            key = UserAPIKeyAuth(
                api_key="hashed",
                metadata={
                    "logging": [
                        {"callback_name": "langfuse", "callback_type": "success", "callback_vars": callback_vars}
                    ]
                },
            )
            monkeypatch.setattr(litellm, "user_url_validation", validation, raising=False)
            monkeypatch.setattr(litellm, "user_url_allowed_hosts", [host], raising=False)
            monkeypatch.setattr(langfuse_endpoints, "user_api_key_auth", AsyncMock(return_value=key))
            response = TestClient(app, follow_redirects=False).get(
                "/langfuse/api/public/projects", auth=("pk", "sk-virtual")
            )

    assert langfuse_hits == ["/api/public/projects"]
    assert internal_hits == (["/secret"] if follows else [])
    assert response.status_code == (200 if follows else 302)
