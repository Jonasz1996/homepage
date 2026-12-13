"""Ronde 17 (Jonas, zoals Uptime Kuma): checks die een protocol spreken, omgekeerd, en meldingen per check."""

import asyncio
import json
import struct

import httpx
import pytest
from app.deps import notify
from app.models import AppState, Group, Page, Service
from app.monitoring import checkhooks, ntfy, protocols
from app.monitoring.checks import run_check, target_for
from app.routers.importexport import kuma_check
from app.schemas import CheckIn, clean_check

from .test_capacity import _db


async def _serve(handler):
    async def wrap(reader, writer):
        try:
            await handler(reader, writer)
            await writer.drain()
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            writer.close()
    server = await asyncio.start_server(wrap, "127.0.0.1", 0)
    return server, f"127.0.0.1:{server.sockets[0].getsockname()[1]}"


async def _check(kind: str, handler, **extra):
    server, where = await _serve(handler)
    async with server:
        return await run_check({"type": kind, "target": where, **extra}, None)


def _reply(data: bytes, first: int = 0):
    async def handler(reader, writer):
        if first:
            await reader.readexactly(first)
        writer.write(data)
    return handler


# --- Redis -------------------------------------------------------------------------------------------------

async def test_redis():
    out = await _check("redis", _reply(b"+PONG\r\n", 6))
    assert out.ok and out.latency_ms is not None and out.note is None
    out = await _check("redis", _reply(b"-NOAUTH Authentication required.\r\n", 6))
    assert out.ok and out.note == protocols.LOGIN
    out = await _check("redis", _reply(b"-LOADING Redis is loading the dataset in memory\r\n", 6))
    assert not out.ok and "bezig" in out.error
    out = await _check("redis", _reply(b"HTTP/1.1 400 Bad Request\r\n", 6))
    assert not out.ok and "Geen Redis-antwoord" in out.error


# --- PostgreSQL --------------------------------------------------------------------------------------------

async def test_postgres():
    seen = []

    async def handler(reader, writer):
        seen.append(await reader.readexactly(8))
        writer.write(b"N")
    assert (await _check("postgres", handler)).ok
    assert seen == [struct.pack("!ii", 8, 80877103)]
    assert (await _check("postgres", _reply(b"S", 8))).ok
    out = await _check("postgres", _reply(b"", 8))
    assert not out.ok and "zonder antwoord" in out.error


# --- MySQL -------------------------------------------------------------------------------------------------

def _mysql_packet(body: bytes) -> bytes:
    return len(body).to_bytes(3, "little") + b"\x00" + body


async def test_mysql():
    hello = _mysql_packet(b"\x0a10.11.6-MariaDB\x00" + b"\x01\x00\x00\x00" + b"x" * 20)
    assert (await _check("mysql", _reply(hello))).ok
    refused = _mysql_packet(b"\xff" + (1130).to_bytes(2, "little") + b"Host '10.0.0.5' is not allowed")
    out = await _check("mysql", _reply(refused))
    assert out.ok and "1130" in out.note
    other = _mysql_packet(b"\xff" + (1040).to_bytes(2, "little") + b"Too many connections")
    out = await _check("mysql", _reply(other))
    assert not out.ok and out.error == "MySQL-fout 1040: Too many connections"
    assert not (await _check("mysql", _reply(b"SSH-2.0-OpenSSH_9.6\r\n"))).ok


# --- MQTT --------------------------------------------------------------------------------------------------

def _mqtt(code: int):
    async def handler(reader, writer):
        head = await reader.readexactly(2)
        assert head[0] == 0x10
        body = await reader.readexactly(head[1])
        assert body.startswith(b"\x00\x04MQTT\x04")
        writer.write(bytes([0x20, 2, 0, code]))
        await writer.drain()
        await reader.read(2)
    return handler


async def test_mqtt():
    assert (await _check("mqtt", _mqtt(0))).ok
    out = await _check("mqtt", _mqtt(5))
    assert out.ok and out.note == protocols.LOGIN
    out = await _check("mqtt", _mqtt(3))
    assert not out.ok and "server niet beschikbaar" in out.error


# --- Minecraft ---------------------------------------------------------------------------------------------

async def _minecraft(reader, writer):
    size = await protocols._read_varint(reader)
    await reader.readexactly(size)  # handshake
    await reader.readexactly(2)  # de vraag
    status = json.dumps({"version": {"name": "1.21.1", "protocol": 767},
                         "players": {"max": 20, "online": 3}, "description": {"text": "hoi"}}).encode()
    data = b"\x00" + protocols._varint(len(status)) + status
    writer.write(protocols._varint(len(data)) + data)


async def test_minecraft():
    out = await _check("minecraft", _minecraft)
    assert out.ok and out.note == "3/20 spelers, 1.21.1"
    assert not (await _check("minecraft", _reply(b"\x05\x01garbage"))).ok
    assert protocols.minecraft_note({"players": "x"}) is None


# --- Websocket ---------------------------------------------------------------------------------------------

def _ws(status: int = 101, accept: bool = True):
    async def handler(reader, writer):
        key = ""
        while (line := await reader.readline()) not in (b"\r\n", b""):
            name, _, value = line.decode().partition(":")
            if name.lower() == "sec-websocket-key":
                key = value.strip()
        answer = protocols.ws_accept(key) if accept else "fout"
        writer.write(f"HTTP/1.1 {status} X\r\nUpgrade: websocket\r\nSec-WebSocket-Accept: {answer}\r\n\r\n".encode())
    return handler


async def test_websocket():
    server, where = await _serve(_ws())
    async with server:
        out = await run_check({"type": "websocket", "target": f"ws://{where}/api/websocket"}, None)
    assert out.ok and out.status_code == 101
    server, where = await _serve(_ws(accept=False))
    async with server:
        out = await run_check({"type": "websocket", "target": f"ws://{where}/"}, None)
    assert not out.ok and "Sec-WebSocket-Accept" in out.error
    server, where = await _serve(_ws(status=200))
    async with server:
        out = await run_check({"type": "websocket", "target": f"ws://{where}/"}, None)
    assert not out.ok and out.error == "Geen websocket: HTTP 200"
    # Zonder doel: de URL van de tegel als ws://.
    server, where = await _serve(_ws())
    async with server:
        assert (await run_check({"type": "websocket"}, f"http://{where}/socket")).ok


# --- doel, poorten, fouten ---------------------------------------------------------------------------------

def test_doel():
    assert target_for({"type": "redis"}, "https://cache.example.com/x") == "cache.example.com:6379"
    assert target_for({"type": "postgres"}, "http://[fd00::5]:8080") == "[fd00::5]:5432"
    assert target_for({"type": "websocket"}, "https://ha.example.com") == "wss://ha.example.com/"
    assert target_for({"type": "minecraft", "target": "mc:25566"}, None) == "mc:25566"
    assert protocols.split_target("mqtt", "broker", tls=True) == ("broker", 8883)
    assert protocols.split_target("mqtt", "[fd00::1]:1884") == ("fd00::1", 1884)
    assert protocols.split_target("redis", "host:abc") is None


async def test_dicht_en_timeout():
    out = await run_check({"type": "redis", "target": "127.0.0.1:1"}, None)
    assert not out.ok and "geweigerd" in out.error.lower()

    async def silent(reader, writer):
        await asyncio.sleep(5)
    out = await _check("postgres", silent, timeout=1)
    assert not out.ok and out.error == "Time-out"


# --- omgekeerd ---------------------------------------------------------------------------------------------

async def test_omgekeerd():
    out = await run_check({"type": "tcp", "target": "127.0.0.1:1", "invert": True}, None)
    assert out.ok and out.error is None
    server, where = await _serve(_reply(b""))
    async with server:
        out = await run_check({"type": "tcp", "target": where, "invert": True}, None)
    assert not out.ok and out.error == protocols.INVERTED


# --- schema ------------------------------------------------------------------------------------------------

def test_schema():
    assert clean_check({"type": "redis", "target": "192.168.40.30", "tls": True, "starttls": "smtp"}) == {
        "type": "redis", "target": "192.168.40.30", "tls": True, "interval": 60}
    assert clean_check({"type": "mysql", "target": "[fd00::1]:3307"})["target"] == "[fd00::1]:3307"
    assert "tls" not in clean_check({"type": "postgres", "tls": True})
    for bad in ({"type": "redis", "target": "redis://x"}, {"type": "websocket", "target": "https://x"},
                {"type": "http", "webhook": "ftp://x"}, {"type": "http", "webhook": "https://u:p@x"}):
        with pytest.raises(ValueError, match="Doel|Webhook"):
            clean_check(bad)
    assert "invert" not in clean_check({"type": "push", "interval": 300, "invert": True})
    assert clean_check({"type": "ping", "invert": True, "slow_ms": 10})["invert"] is True
    assert CheckIn(type="http", notify="ntfy", webhook=" https://x/h ").webhook == "https://x/h"


def test_kuma():
    assert kuma_check({"type": "redis", "databaseConnectionString": "redis://:geheim@192.168.40.40:6380"}) == {
        "interval": 60, "down_after": 1, "type": "redis", "target": "192.168.40.40:6380"}
    pg = kuma_check({"type": "postgres", "databaseConnectionString": "postgres://u:p@db.lan/x"})
    assert pg["target"] == "db.lan" and "p@" not in json.dumps(pg)
    assert kuma_check({"type": "mqtt", "hostname": "broker", "port": 1883})["target"] == "broker:1883"
    assert kuma_check({"type": "gamedig", "game": "minecraft", "hostname": "mc", "port": "25565"})["type"] == "minecraft"
    assert kuma_check({"type": "gamedig", "game": "fivem", "hostname": "x"}) is None  # ronde 19: csgo wordt steam
    ws = kuma_check({"type": "websocket-upgrade", "url": "wss://ha/api/websocket", "ignoreTls": True})
    assert ws["type"] == "websocket" and ws["insecure"] is True
    assert kuma_check({"type": "port", "hostname": "x", "port": 23, "upsideDown": True})["invert"] is True
    assert kuma_check({"type": "radius", "hostname": "x"}) is None
    for m in ({"type": "redis", "databaseConnectionString": "redis://:geheim@192.168.40.40:6380"},
              {"type": "gamedig", "game": "minecraft", "hostname": "mc", "port": 25565}):
        assert clean_check(kuma_check(m))


# --- meldingen per check -----------------------------------------------------------------------------------

async def _service(check: dict) -> int:
    agen, db = await _db()
    svc = Service(name="NAS", url="http://nas", check=check)
    db.add(Page(name="p", groups=[Group(name="g", services=[svc])]))
    await db.commit()
    sid = svc.id
    await agen.aclose()
    return sid


async def test_ntfy_per_check(authed):
    sid = await _service({"type": "ping", "notify": "ntfy"})
    other = await _service({"type": "ping"})
    agen, db = await _db()
    assert await ntfy.critical_ids(db) == {sid}
    svc = await db.get(Service, sid)
    assert ntfy.is_critical(svc) and not ntfy.is_critical(await db.get(Service, other))
    await agen.aclose()


async def _hooks(handler) -> int:
    agen, db = await _db()
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        n = await checkhooks.run_hooks(db, client)
    await agen.aclose()
    return n


async def test_webhook(authed):
    sent: list[tuple[str, dict]] = []

    def ok(request: httpx.Request) -> httpx.Response:
        sent.append((str(request.url), json.loads(request.content)))
        return httpx.Response(204)
    sid = await _service({"type": "ping", "webhook": "https://hooks.example/abc"})
    plain = await _service({"type": "ping"})
    assert await _hooks(ok) == 0  # de eerste keer: alleen de cursor, oude meldingen niet
    agen, db = await _db()
    notify(db, "NAS down", "Time-out", level="err", source="monitor", service_id=sid)
    notify(db, "Plex down", None, level="err", source="monitor", service_id=plain)
    await db.commit()
    await agen.aclose()
    assert await _hooks(ok) == 1
    url, body = sent[0]
    assert url == "https://hooks.example/abc"
    assert body["status"] == "down" and body["content"] == "NAS down: Time-out" and body["service"]["id"] == sid
    assert await _hooks(ok) == 0  # niet twee keer
    # Lukt het niet, dan staat de fout bij de tegel en gaat de cursor toch verder.
    agen, db = await _db()
    notify(db, "NAS weer bereikbaar", None, level="ok", source="monitor", service_id=sid, recovers="err")
    await db.commit()
    await agen.aclose()
    assert await _hooks(lambda r: httpx.Response(500)) == 0
    agen, db = await _db()
    st = await db.get(AppState, checkhooks.STATE_KEY)
    assert st.value["fouten"][str(sid)]["fout"] == "HTTP 500"
    await agen.aclose()
    assert await _hooks(ok) == 0


async def test_webhook_proef(authed, monkeypatch):
    from app.routers import integrations
    sent = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(200)
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(integrations.clients, "get", lambda insecure: client)
    r = await authed.post("/api/checks/webhook-proef", json={"webhook": "https://hooks.example/x", "name": "NAS"})
    assert r.json() == {"ok": True, "error": None}
    assert sent[0]["status"] == "test" and "NAS" in sent[0]["content"]
    r = await authed.post("/api/checks/webhook-proef", json={"webhook": "geen adres"})
    assert r.status_code == 422
    await client.aclose()


async def test_export_zonder_webhook(authed):
    await _service({"type": "ping", "webhook": "https://discord.com/api/webhooks/1/geheim", "notify": "ntfy"})
    text = (await authed.get("/api/export")).text
    assert "geheim" not in text and "notify: ntfy" in text


async def test_responstijd_per_periode(authed):
    from datetime import datetime, timedelta, timezone

    from app.models import CheckResult
    sid = await _service({"type": "ping"})
    agen, db = await _db()
    now = datetime.now(timezone.utc)
    for i, ms in enumerate((10.0, 30.0)):
        db.add(CheckResult(service_id=sid, ts=now - timedelta(minutes=5 + i), ok=True, latency_ms=ms))
    await db.commit()
    await agen.aclose()
    h = (await authed.get(f"/api/services/{sid}/history?range=24h")).json()
    assert h["latency_all"]["24h"] == 20.0 and h["uptime_all"]["24h"] == 1.0
    assert set(h["latency_all"]) == {"24h", "7d", "30d", "1y"}


async def test_omgekeerd_instelfout_blijft_fout():
    """Ronde 17 nr. 1: zonder doel, of met een fout doel, is een omgekeerde check niet groen."""
    out = await run_check({"type": "tcp", "invert": True}, None)
    assert not out.ok and out.error == "Geen doel ingesteld"
    out = await run_check({"type": "tcp", "target": "geen-poort", "invert": True}, None)
    assert not out.ok and out.error.startswith("Doel")
    out = await run_check({"type": "websocket", "target": "http://x", "invert": True}, None)
    assert not out.ok and out.error.startswith("Doel")
    out = await run_check({"type": "redis", "target": "host:abc", "invert": True}, None)
    assert not out.ok and out.error.startswith("Doel")


# --- ronde 17: webhooks ------------------------------------------------------------------------------------

def test_webhook_geen_link_local():
    for bad in ("http://169.254.169.254/latest/meta-data", "http://127.0.0.1:8000/x", "http://localhost/x",
                "http://[::1]/x", "http://0.0.0.0/x", "http://[fe80::1]/x", "http://[::ffff:169.254.1.1]/x"):
        with pytest.raises(ValueError, match="link-local"):
            clean_check({"type": "ping", "webhook": bad})
    assert clean_check({"type": "ping", "webhook": "http://192.168.40.50:8123/api/webhook/x"})["webhook"]


async def test_webhook_naam_naar_link_local(monkeypatch):
    async def fake(host, port, *a, **kw):
        return [(2, 1, 6, "", ("169.254.169.254", 0))]
    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", fake)
    called = []
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: called.append(r) or httpx.Response(200))) as c:
        error = await checkhooks.send(c, "https://metadata.example/x", {})
    assert "geweigerd" in error and called == []


async def test_webhooks_tegelijk_en_in_volgorde(authed, monkeypatch):
    """Ronde 17 nr. 4: de tegels tegelijk, per tegel in volgorde; nr. 2 en 3: de fout, sinds wanneer, en Aandacht."""
    from datetime import datetime, timedelta, timezone

    from app import attention
    monkeypatch.setattr(checkhooks, "_blocked", lambda url: asyncio.sleep(0))
    a = await _service({"type": "ping", "webhook": "https://a.example/h"})
    b = await _service({"type": "ping", "webhook": "https://b.example/h"})
    assert await _hooks(lambda r: httpx.Response(200)) == 0
    agen, db = await _db()
    for sid in (a, b):
        notify(db, "down", None, level="err", source="monitor", service_id=sid)
        notify(db, "weer bereikbaar", None, level="ok", source="monitor", service_id=sid, recovers="err")
    await db.commit()
    await agen.aclose()
    seen: list[tuple[str, str]] = []
    busy = peak = 0

    async def handler(r: httpx.Request):
        nonlocal busy, peak
        busy += 1
        peak = max(peak, busy)
        await asyncio.sleep(0.05)
        busy -= 1
        seen.append((r.url.host, json.loads(r.content)["status"]))
        return httpx.Response(500 if r.url.host == "b.example" else 200)
    assert await _hooks(handler) == 2
    assert peak == 2
    assert [s for h, s in seen if h == "a.example"] == ["down", "up"]
    agen, db = await _db()
    st = await db.get(AppState, checkhooks.STATE_KEY)
    fout = st.value["fouten"][str(b)]
    assert fout["fout"] == "HTTP 500" and fout["sinds"]
    now = datetime.now(timezone.utc)
    assert await attention.check_webhooks(db, now, {}) == []
    [it] = await attention.check_webhooks(db, now + timedelta(hours=2), {})
    assert it["title"] == "Webhook van NAS lukt niet" and it["fix"] == {"window": "detail", "service_id": b}
    await agen.aclose()
    h = (await authed.get(f"/api/services/{b}/history?range=24h")).json()
    assert h["webhook_error"]["fout"] == "HTTP 500"
    assert (await authed.get(f"/api/services/{a}/history?range=24h")).json()["webhook_error"] is None


# --- MongoDB (ronde 17 nr. 5) ------------------------------------------------------------------------------

def _bson(fields: list[tuple[int, str, bytes]]) -> bytes:
    body = b"".join(bytes([k]) + n.encode() + b"\x00" + v for k, n, v in fields)
    return struct.pack("<i", len(body) + 5) + body + b"\x00"


def _mongo(fields):
    async def handler(reader, writer):
        size = struct.unpack("<i", await reader.readexactly(4))[0]
        rest = await reader.readexactly(size - 4)
        assert struct.unpack_from("<i", rest, 8)[0] == 2013 and b"hello" in rest
        doc = _bson(fields)
        body = struct.pack("<i", 0) + b"\x00" + doc
        writer.write(struct.pack("<iiii", 16 + len(body), 7, 1, 2013) + body)
    return handler


def _str(s: str) -> bytes:
    return struct.pack("<i", len(s) + 1) + s.encode() + b"\x00"


async def test_mongodb():
    ok = [(0x08, "helloOk", b"\x01"), (0x03, "topologyVersion", _bson([(0x10, "x", struct.pack("<i", 1))])),
          (0x10, "maxWireVersion", struct.pack("<i", 21)), (0x01, "ok", struct.pack("<d", 1.0))]
    out = await _check("mongodb", _mongo(ok))
    assert out.ok and out.note is None
    rs = [(0x02, "setName", _str("rs0")), (0x08, "isWritablePrimary", b"\x00"), (0x01, "ok", struct.pack("<d", 1.0))]
    assert (await _check("mongodb", _mongo(rs))).note == "rs0: secondary"
    auth = [(0x01, "ok", struct.pack("<d", 0.0)), (0x02, "errmsg", _str("requires authentication")),
            (0x10, "code", struct.pack("<i", 13))]
    out = await _check("mongodb", _mongo(auth))
    assert out.ok and out.note == protocols.LOGIN
    assert not (await _check("mongodb", _reply(b"HTTP/1.1 400 Bad Request\r\n\r\n" + b"x" * 40))).ok
    assert target_for({"type": "mongodb"}, "http://db.lan") == "db.lan:27017"
    assert kuma_check({"type": "mongodb", "databaseConnectionString": "mongodb://u:p@db.lan:27018/x"})["target"] == "db.lan:27018"


# --- RabbitMQ (ronde 18 nr. 2) -------------------------------------------------------------------------------

def _amqp_start(props: dict[str, str]) -> bytes:
    table = b"".join(bytes([len(k)]) + k.encode() + b"S" + struct.pack("!I", len(v)) + v.encode()
                     for k, v in props.items())
    table = b"\x0ccapabilities" + b"F" + struct.pack("!I", 0) + b"\x05debug" + b"t\x01" + table
    payload = struct.pack("!HHBB", 10, 10, 0, 9) + struct.pack("!I", len(table)) + table
    payload += struct.pack("!I", 5) + b"PLAIN" + struct.pack("!I", 5) + b"en_US"
    return struct.pack("!BHI", 1, 0, len(payload)) + payload + b"\xce"


async def test_rabbitmq():
    seen = []

    async def handler(reader, writer):
        seen.append(await reader.readexactly(8))
        writer.write(_amqp_start({"product": "RabbitMQ", "version": "3.13.1"}))
    out = await _check("rabbitmq", handler)
    assert out.ok and out.note == "RabbitMQ 3.13.1" and seen == [protocols.AMQP_HEADER]
    assert (await _check("rabbitmq", _reply(_amqp_start({}), 8))).note is None
    out = await _check("rabbitmq", _reply(b"AMQP\x00\x00\x09\x01", 8))
    assert not out.ok and "protocolversie" in out.error
    out = await _check("rabbitmq", _reply(b"HTTP/1.1 400 Bad Request\r\n\r\n", 8))
    assert not out.ok and "AMQP" in out.error
    assert target_for({"type": "rabbitmq"}, "http://mq.lan:15672") == "mq.lan:5672"


# --- SQL Server (ronde 18 nr. 3) -----------------------------------------------------------------------------

def _tds_reply(major=16, minor=0, build=4135, kind=0x04) -> bytes:
    data = struct.pack("!BBHH", major, minor, build, 0) + b"\x02"
    payload = struct.pack("!BHH", 0x00, 11, 6) + struct.pack("!BHH", 0x01, 17, 1) + b"\xff" + data
    return struct.pack("!BBHHBB", kind, 0x01, 8 + len(payload), 0, 1, 0) + payload


async def test_sqlserver():
    seen = []

    async def handler(reader, writer):
        head = await reader.readexactly(8)
        seen.append(head[0])
        await reader.readexactly(struct.unpack("!H", head[2:4])[0] - 8)
        writer.write(_tds_reply())
    out = await _check("sqlserver", handler)
    assert out.ok and out.note == "SQL Server 2022 (16.0.4135)" and seen == [0x12]
    assert (await _check("sqlserver", _reply(_tds_reply(99, 1, 2), 8))).note == "SQL Server 99.1.2"
    out = await _check("sqlserver", _reply(_tds_reply(kind=0x01), 8))
    assert not out.ok and "SQL Server" in out.error
    assert protocols.tds_prelogin()[0] == 0x12
    assert target_for({"type": "sqlserver"}, "http://sql.lan") == "sql.lan:1433"


# --- Kafka (ronde 18 nr. 4) ----------------------------------------------------------------------------------

def _kafka_reply(error=0, correlation=protocols.KAFKA_CORRELATION) -> bytes:
    body = struct.pack("!ihi", correlation, error, 1) + struct.pack("!hhh", 18, 0, 3)
    return struct.pack("!i", len(body)) + body


async def test_kafka():
    n = len(protocols.kafka_request())
    out = await _check("kafka", _reply(_kafka_reply(), n))
    assert out.ok and out.note is None
    out = await _check("kafka", _reply(_kafka_reply(35), n))
    assert out.ok and "niet ondersteund" in out.note
    out = await _check("kafka", _reply(_kafka_reply(correlation=7), n))
    assert not out.ok and "Kafka" in out.error
    out = await _check("kafka", _reply(b"HTTP/1.1 400 Bad Request\r\n\r\n", n))
    assert not out.ok and "Kafka" in out.error
    assert target_for({"type": "kafka"}, "http://kafka.lan") == "kafka.lan:9092"


# --- Over UDP: gameserver en SNMP (ronde 18 nr. 5 en 6) ------------------------------------------------------

async def _udp_check(kind: str, answer, **extra):
    """answer(data) -> bytes of None (geen antwoord)."""
    class P(asyncio.DatagramProtocol):
        def connection_made(self, t):
            self.t = t

        def datagram_received(self, data, addr):
            if (reply := answer(data)) is not None:
                self.t.sendto(reply, addr)
    t, _ = await asyncio.get_running_loop().create_datagram_endpoint(P, local_addr=("127.0.0.1", 0))
    try:
        port = t.get_extra_info("sockname")[1]
        return await run_check({"type": kind, "target": f"127.0.0.1:{port}", **extra}, None)
    finally:
        t.close()


def _a2s(players=3, most=16, game_map="de_dust2") -> bytes:
    return (b"\xff\xff\xff\xffI\x11" + b"Mijn server\x00" + game_map.encode() + b"\x00cstrike\x00Counter-Strike\x00"
            + struct.pack("<h", 10) + bytes([players, most, 0]) + b"dl\x00\x01")


async def test_steam():
    asked = []

    def answer(data):
        asked.append(data)
        if data == protocols.A2S_INFO:
            return b"\xff\xff\xff\xffA\x01\x02\x03\x04"
        return _a2s() if data == protocols.A2S_INFO + b"\x01\x02\x03\x04" else None
    out = await _udp_check("steam", answer)
    assert out.ok and out.note == "3/16 spelers, de_dust2" and len(asked) == 2
    assert (await _udp_check("steam", lambda d: _a2s(0, 8, ""))).note == "0/8 spelers"
    out = await _udp_check("steam", lambda d: b"hallo")
    assert not out.ok and "gameserver" in out.error
    out = await _udp_check("steam", lambda d: None, timeout=1)
    assert not out.ok and out.error == "Time-out"
    assert target_for({"type": "steam"}, "http://cs.lan") == "cs.lan:27015"


def _snmp_reply(request: bytes, tag: int, value: bytes, status: int = 0, community: bytes = b"public"):
    _, message, _ = protocols._ber_read(request, 0)
    parts = protocols._ber_items(message)
    if parts[1][1] != community:
        return None  # een verkeerde community: geen antwoord, zoals een echte agent
    rid, _, _, binds = protocols._ber_items(parts[2][1])
    oid = protocols._ber_items(protocols._ber_items(binds[1])[0][1])[0]
    t = protocols._tlv
    bind = t(0x30, t(0x30, t(0x06, oid[1]) + t(tag, value)))
    pdu = t(0xA2, t(0x02, rid[1]) + t(0x02, bytes([status])) + t(0x02, b"\x00") + bind)
    return t(0x30, t(0x02, b"\x01") + t(0x04, community) + pdu)


async def test_snmp():
    ticks = (3 * 86400 + 5 * 3600) * 100
    out = await _udp_check("snmp", lambda d: _snmp_reply(d, 0x43, ticks.to_bytes(4, "big")))
    assert out.ok and out.note == "uptime 3 d 5 u"
    out = await _udp_check("snmp", lambda d: _snmp_reply(d, 0x04, b"Linux nas 6.8", community=b"geheim"),
                           community="geheim", oid="1.3.6.1.2.1.1.1.0", expect="Linux")
    assert out.ok and out.note is None
    out = await _udp_check("snmp", lambda d: _snmp_reply(d, 0x04, b"FreeBSD"), oid="1.3.6.1.2.1.1.1.0",
                           expect="Linux")
    assert not out.ok and out.error == "SNMP: 1.3.6.1.2.1.1.1.0 → FreeBSD (verwacht Linux)"
    out = await _udp_check("snmp", lambda d: _snmp_reply(d, 0x80, b""), oid="1.3.6.1.4.1.99999.1")
    assert not out.ok and "bestaat niet" in out.error
    out = await _udp_check("snmp", lambda d: _snmp_reply(d, 0x05, b"", status=5))
    assert not out.ok and out.error == "SNMP-fout 5"
    out = await _udp_check("snmp", lambda d: _snmp_reply(d, 0x43, b"\x01"), community="fout", timeout=1)
    assert not out.ok and "community" in out.error
    assert protocols._ber_oid("1.3.6.1.4.1.311") == bytes([0x2B, 6, 1, 4, 1, 0x82, 0x37])
    assert target_for({"type": "snmp"}, "http://switch.lan") == "switch.lan:161"


def test_snmp_community_geheim():
    c = clean_check({"type": "snmp", "community": " geheim ", "oid": "1.3.6.1.2.1.1.5.0"})
    assert c["community"] == "geheim" and c["oid"] == "1.3.6.1.2.1.1.5.0"
    assert "community" not in clean_check({"type": "tcp", "target": "a:1", "community": "x"})
    with pytest.raises(ValueError, match="check oid"):
        clean_check({"type": "snmp", "oid": "iso.3.6"})
    from app.routers.importexport import _export_check
    assert "community" not in _export_check(c)


# --- Rommel als antwoord (ronde 18 nr. 8) --------------------------------------------------------------------

RUBBISH = [b"", b"\x00", b"\x01\x02\x03", b"\xff" * 64, b"HTTP/1.1 200 OK\r\n\r\n", bytes(range(256)),
           struct.pack("!i", 2_000_000_000) + b"\x00" * 12, b"\x00" * 40]
TCP_KINDS = [k for k in protocols.PORTS if k not in protocols.UDP_TALK]


@pytest.mark.parametrize("kind", TCP_KINDS)
@pytest.mark.parametrize("junk", range(len(RUBBISH)))
async def test_rommel_over_tcp(kind, junk):
    async def handler(reader, writer):
        try:
            async with asyncio.timeout(0.2):
                await reader.read(4096)
        except TimeoutError:
            pass
        writer.write(RUBBISH[junk])
    out = await _check(kind, handler, timeout=2)
    assert not out.ok, (kind, junk, out)
    assert out.error and not out.error.startswith("Interne fout") and out.error != "Time-out", (kind, junk, out.error)


@pytest.mark.parametrize("kind", list(protocols.UDP_TALK))
@pytest.mark.parametrize("junk", range(1, len(RUBBISH)))
async def test_rommel_over_udp(kind, junk):
    out = await _udp_check(kind, lambda d: RUBBISH[junk], timeout=2)
    assert not out.ok and out.error and not out.error.startswith("Interne fout"), (kind, junk, out.error)


def test_rommel_in_de_ontleders():
    """Willekeurige bytes: een ontleder geeft None, een waarde of een ProtocolError, nooit iets anders."""
    import random
    rnd = random.Random(18)
    for _ in range(3000):
        data = rnd.randbytes(rnd.randrange(0, 80))
        protocols.a2s_note(b"\xff\xff\xff\xffI" + data)
        protocols.tds_version(data)
        try:
            protocols.amqp_table(data)
        except (struct.error, IndexError):
            pass  # rabbitmq() vangt die op
        for parse in (lambda d: protocols.snmp_value(d, 1), protocols.bson_top):
            try:
                parse(data)
            except (protocols.ProtocolError, ValueError, struct.error, IndexError):
                pass


async def test_snmp_v1():
    """Ronde 19 nr. 4: SNMP v1 (versie 0 in het bericht)."""
    seen = []

    def answer(data):
        seen.append(protocols._ber_items(protocols._ber_read(data, 0)[1])[0][1])
        return _snmp_reply(data, 0x43, (100 * 3600).to_bytes(4, "big"))
    out = await _udp_check("snmp", answer, snmp_version="1")
    assert out.ok and out.note == "uptime 1 u 0 min" and seen == [b"\x00"]
    await _udp_check("snmp", answer)
    assert seen[-1] == b"\x01"
    assert clean_check({"type": "snmp", "snmp_version": "1"})["snmp_version"] == "1"
    assert "snmp_version" not in clean_check({"type": "ping", "snmp_version": "1"})
    from app.routers.importexport import kuma_check
    assert kuma_check({"type": "snmp", "hostname": "ups.lan", "snmpVersion": "1"})["snmp_version"] == "1"
