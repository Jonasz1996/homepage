"""Ronde 17 nr. 7: Redis, MQTT en wss:// met TLS tegen een lokale TLS-server: certificaat, insecure en tls_name."""
import asyncio

from app.monitoring.checks import run_check
from app.monitoring import protocols

from .test_tcp_tls import END, _cert


async def _tls_server(tmp_path, handler):
    async def wrap(reader, writer):
        try:
            await handler(reader, writer)
            await writer.drain()
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            writer.close()
    server = await asyncio.start_server(wrap, "127.0.0.1", 0, ssl=_cert(tmp_path))
    return server, server.sockets[0].getsockname()[1]


async def _pong(reader, writer):
    await reader.readexactly(6)
    writer.write(b"+PONG\r\n")


async def test_redis_tls(tmp_path):
    server, port = await _tls_server(tmp_path, _pong)
    async with server:
        ok = await run_check({"type": "redis", "target": f"127.0.0.1:{port}", "tls": True, "insecure": True}, None)
        assert ok.ok and ok.cert_expires == END
        bad = await run_check({"type": "redis", "target": f"127.0.0.1:{port}", "tls": True}, None)
        assert not bad.ok and bad.error.startswith("Certificaat niet vertrouwd")
        # Zonder tls tegen een TLS-poort: geen Redis-antwoord.
        plain = await run_check({"type": "redis", "target": f"127.0.0.1:{port}", "timeout": 2}, None)
        assert not plain.ok


async def test_mqtt_tls_poort(tmp_path):
    async def connack(reader, writer):
        head = await reader.readexactly(2)
        await reader.readexactly(head[1])
        writer.write(bytes([0x20, 2, 0, 0]))
        await writer.drain()
        await reader.read(2)
    server, port = await _tls_server(tmp_path, connack)
    async with server:
        ok = await run_check({"type": "mqtt", "target": f"127.0.0.1:{port}", "tls": True, "insecure": True,
                              "tls_name": "ldap.lan"}, None)
        assert ok.ok and ok.cert_expires == END
    assert protocols.split_target("mqtt", "broker", tls=True) == ("broker", 8883)


async def test_wss(tmp_path):
    async def upgrade(reader, writer):
        key = ""
        while (line := await reader.readline()) not in (b"\r\n", b""):
            name, _, value = line.decode().partition(":")
            if name.lower() == "sec-websocket-key":
                key = value.strip()
        writer.write(f"HTTP/1.1 101 OK\r\nSec-WebSocket-Accept: {protocols.ws_accept(key)}\r\n\r\n".encode())
    server, port = await _tls_server(tmp_path, upgrade)
    async with server:
        ok = await run_check({"type": "websocket", "target": f"wss://127.0.0.1:{port}/", "insecure": True}, None)
        assert ok.ok and ok.cert_expires == END
        bad = await run_check({"type": "websocket", "target": f"wss://127.0.0.1:{port}/"}, None)
        assert not bad.ok and bad.error.startswith("Certificaat niet vertrouwd")
