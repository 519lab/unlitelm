"""Ties the short-lived client of a retried request to the response it returned."""

from collections.abc import AsyncIterator

import anyio
import httpx


class RetryClientStream(httpx.AsyncByteStream):
    """A response body that closes the client it is read through once it is finished or abandoned."""

    def __init__(self, stream: httpx.AsyncByteStream, client: httpx.AsyncClient) -> None:
        self._stream = stream
        self._client = client

    async def __aiter__(self) -> AsyncIterator[bytes]:
        try:
            async for chunk in self._stream:
                yield chunk
        finally:
            await self.aclose()

    async def aclose(self) -> None:
        # A caller that disconnects cancels every further await in its scope, which would leak the client
        with anyio.CancelScope(shield=True):
            try:
                await self._stream.aclose()
            finally:
                await self._client.aclose()


async def close_client(client: httpx.AsyncClient) -> None:
    with anyio.CancelScope(shield=True):
        await client.aclose()


async def close_client_with_response(response: httpx.Response, client: httpx.AsyncClient) -> httpx.Response:
    if response.is_closed or not isinstance(response.stream, httpx.AsyncByteStream):
        await close_client(client)
        return response
    response.stream = RetryClientStream(response.stream, client)
    return response
