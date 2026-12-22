"""
How a configured pass-through endpoint's ``auth`` setting applies to a request.

Route registration and request authentication both read raw config, so they share this one interpretation: reading it
twice let ``auth: "true"`` register a protected route that then accepted requests without a key.
"""

from collections.abc import Mapping, Sequence
from typing import Final, TypeGuard

from fastapi import Request
from pydantic import TypeAdapter, ValidationError

_AUTH_FLAG: Final = TypeAdapter(bool)


def pass_through_auth_enabled(endpoint: Mapping[str, object], *, default: bool) -> bool:
    try:
        return _AUTH_FLAG.validate_python(endpoint.get("auth", default))
    except ValidationError:
        return False


def _is_entry(endpoint: object) -> TypeGuard[Mapping[str, object]]:  # guard-ok: config keys are strings
    return isinstance(endpoint, dict)


def _is_sequence(methods: object) -> TypeGuard[Sequence[object]]:  # guard-ok: isinstance can't name the element type
    return isinstance(methods, (list, tuple))


def _serves(endpoint: Mapping[str, object], route: str, method: str) -> bool:
    if endpoint.get("path", "") != route:
        return False
    methods: Final = endpoint.get("methods")
    if not _is_sequence(methods) or not methods:
        return True
    return method in {str(allowed).upper() for allowed in methods}


def pass_through_serving_entries(
    endpoints: Sequence[object], route: str, request: Request
) -> tuple[Mapping[str, object], ...]:
    """The configured entries that handle this request; HEAD falls back to GET, as routing does."""
    scope_method: Final[object] = request.scope.get("method", "")
    method: Final = str(scope_method).upper()
    entries: Final = tuple(endpoint for endpoint in endpoints if _is_entry(endpoint))
    serving: Final = tuple(endpoint for endpoint in entries if _serves(endpoint, route, method))
    if serving or method != "HEAD":
        return serving
    return tuple(endpoint for endpoint in entries if _serves(endpoint, route, "GET"))


def pass_through_request_is_open(
    endpoints: Sequence[object], route: str, request: Request, *, default_auth: bool
) -> bool:
    serving: Final = pass_through_serving_entries(endpoints, route, request)
    return bool(serving) and not any(pass_through_auth_enabled(endpoint, default=default_auth) for endpoint in serving)
