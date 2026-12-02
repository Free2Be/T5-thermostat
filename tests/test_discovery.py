"""Discovery helpers against real sockets."""

from __future__ import annotations

import asyncio

from custom_components.t5_keepalive.discovery import (
    async_find_on_host,
    async_is_hap_server,
)

HAP_470 = (
    b"HTTP/1.1 470 Connection Authorization Required\r\n"
    b"Content-Type: application/hap+json\r\nContent-Length: 17\r\n\r\n"
    b'{"status":-70401}'
)


async def _server(response: bytes) -> tuple[asyncio.Server, int]:
    async def handle(reader, writer):
        await reader.read(1024)
        writer.write(response)
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    return server, server.sockets[0].getsockname()[1]


async def test_hap_fingerprint(socket_enabled) -> None:
    """A HAP server is recognised; a web server is not."""
    hap, hap_port = await _server(HAP_470)
    web, web_port = await _server(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nhi")
    try:
        assert await async_is_hap_server("127.0.0.1", hap_port)
        assert not await async_is_hap_server("127.0.0.1", web_port)
        found = await async_find_on_host("127.0.0.1", hap_port, port_scan=False)
        assert found and found.port == hap_port
        assert await async_find_on_host("127.0.0.1", web_port, port_scan=False) is None
    finally:
        hap.close()
        web.close()
