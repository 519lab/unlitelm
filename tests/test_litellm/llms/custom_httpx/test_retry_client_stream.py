import asyncio
import socket
import struct
from collections.abc import AsyncIterator

import anyio
import httpx
import pytest

from litellm.llms.custom_httpx.http_handler import AsyncHTTPHandler, MaskedHTTPStatusError

URL = "https://api.example.com/items"


class _Body(httpx.AsyncByteStream):
    async def __aiter__(self) -> AsyncIterator[bytes]:
        yield b"first "
        await anyio.lowlevel.checkpoint()
        yield b"last"


class _Transport(httpx.AsyncBaseTransport):
    """Answers with one response, and refuses to stream a body once it is closed, like a real connection pool."""

    def __init__(self, status_code: int = 200) -> None:
        self.status_code = status_code
        self.requests: list[tuple[str, bytes]] = []
        self.closed = False

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.requests.append((request.method, await request.aread()))
        return httpx.Response(self.status_code, stream=self._body())

    def _body(self) -> httpx.AsyncByteStream:
        transport = self

        class _PooledBody(_Body):
            async def __aiter__(self) -> AsyncIterator[bytes]:
                async for chunk in super().__aiter__():
                    if transport.closed:
                        raise httpx.ReadError("connection pool closed")
                    yield chunk

        return _PooledBody()

    async def aclose(self) -> None:
        await anyio.lowlevel.checkpoint()
        self.closed = True


class _Handler(AsyncHTTPHandler):
    """Fails the first attempt with the given error and sends the retry through the given transport."""

    def __init__(self, error: type[httpx.TransportError], retry: _Transport) -> None:
        super().__init__()

        def fail(request: httpx.Request) -> httpx.Response:
            raise error("dropped", request=request)

        self.client = httpx.AsyncClient(transport=httpx.MockTransport(fail))
        self._retry = retry

    def create_client(self, *args: object, **kwargs: object) -> httpx.AsyncClient:
        retry = getattr(self, "_retry", None)
        return httpx.AsyncClient(transport=retry or httpx.MockTransport(lambda _: httpx.Response(500)))


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
async def test_retry_after_a_failed_connection_repeats_the_same_request(method: str):
    retry = _Transport()
    response = await getattr(_Handler(httpx.ConnectError, retry), method)(URL, content=b'{"a":1}')

    assert response.text == "first last"
    assert retry.requests == [(method.upper(), b'{"a":1}')]
    assert retry.closed


@pytest.mark.asyncio
async def test_retry_after_a_failed_connection_repeats_the_uploaded_file():
    retry = _Transport()
    await _Handler(httpx.ConnectError, retry).post(URL, files={"file": ("a.txt", b"file contents")})

    [(_, body)] = retry.requests
    assert b"file contents" in body


@pytest.mark.asyncio
@pytest.mark.parametrize("method, resent", [("post", False), ("patch", False), ("put", True), ("delete", True)])
async def test_only_idempotent_methods_are_sent_again_after_a_disconnect(method: str, resent: bool):
    retry = _Transport()
    send = getattr(_Handler(httpx.RemoteProtocolError, retry), method)
    if resent:
        await send(URL, content=b"x")
        assert retry.requests == [(method.upper(), b"x")]
    else:
        with pytest.raises(httpx.RemoteProtocolError):
            await send(URL, content=b"x")
        assert retry.requests == []


@pytest.mark.asyncio
async def test_retried_stream_can_be_read_to_the_end_and_then_closes_its_client():
    retry = _Transport()
    response = await _Handler(httpx.ConnectError, retry).post(URL, json={}, stream=True)

    assert not retry.closed
    assert [chunk async for chunk in response.aiter_bytes()] == [b"first ", b"last"]
    assert retry.closed


@pytest.mark.asyncio
async def test_abandoned_retried_stream_closes_its_client():
    retry = _Transport()
    response = await _Handler(httpx.ConnectError, retry).post(URL, json={}, stream=True)

    with anyio.CancelScope() as scope:
        async for _ in response.aiter_bytes():
            scope.cancel()
            await anyio.lowlevel.checkpoint()
    await response.aclose()
    assert retry.closed


@pytest.mark.asyncio
@pytest.mark.parametrize("stream", [True, False])
async def test_error_status_on_the_retry_is_masked_and_closes_its_client(stream: bool):
    retry = _Transport(status_code=400)
    with pytest.raises(MaskedHTTPStatusError) as raised:
        await _Handler(httpx.ConnectError, retry).post(f"{URL}?key=secret-value", json={}, stream=stream)

    assert raised.value.response.status_code == 400
    assert "secret-value" not in str(raised.value.request.url)
    assert retry.closed


@pytest.mark.asyncio
async def test_connection_reset_after_the_request_was_received_is_not_sent_again(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    received: list[bytes] = []

    async def reset(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        received.append(await reader.readuntil(b"\r\n\r\n"))
        writer.get_extra_info("socket").setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
        writer.transport.abort()

    handler = AsyncHTTPHandler()
    async with await asyncio.start_server(reset, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        with pytest.raises(httpx.ReadError):
            await handler.post(f"http://127.0.0.1:{port}/", content=b"done")
    await handler.close()

    assert len(received) == 1
