"""Checks die een protocol spreken, zoals Uptime Kuma: Redis, PostgreSQL, MySQL/MariaDB, MQTT, een Minecraft-server
en een websocket. Elke check opent zelf een verbinding, zegt het minimum om een antwoord te krijgen, en sluit weer.
Geen wachtwoorden: een server die om een login vraagt draait wel, en is dus gezond (met een kanttekening)."""

import asyncio
import base64
import hashlib
import json
import os
import ssl
import struct
import time
from collections.abc import Awaitable, Callable
from urllib.parse import urlsplit

from .checks import Outcome, _seconds, _short, _ssl_expiry, endpoint_of, tls_context

# De standaardpoort per soort: het doel mag dan alleen een host zijn.
PORTS = {"redis": 6379, "postgres": 5432, "mysql": 3306, "mqtt": 1883, "minecraft": 25565, "mongodb": 27017,
         "rabbitmq": 5672, "sqlserver": 1433, "kafka": 9092,
         "steam": 27015, "snmp": 161}
# Met tls (Redis met TLS, MQTTS op 8883): een andere standaardpoort.
TLS_PORTS = {"redis": 6379, "mqtt": 8883}
WEBSOCKET = "websocket"
KINDS = (*PORTS, WEBSOCKET)
NAMES = {"redis": "Redis", "postgres": "PostgreSQL", "mysql": "MySQL/MariaDB", "mqtt": "MQTT",
         "minecraft": "Minecraft", "mongodb": "MongoDB", "rabbitmq": "RabbitMQ", "sqlserver": "SQL Server", "kafka": "Kafka", "steam": "gameserver",
         "snmp": "SNMP", WEBSOCKET: "websocket"}
# Zoveel van een antwoord lezen, hoogstens (de statuspagina van Minecraft heeft een icoon in base64).
MAX_REPLY = 256_000
LOGIN = "vraagt een login (draait wel)"


class ProtocolError(Exception):
    """Wel een verbinding, maar niet het verwachte antwoord."""


def split_target(kind: str, target: str, tls: bool = False) -> tuple[str, int] | None:
    """host of host:poort (IPv6 tussen haken) naar (host, poort), met de standaardpoort van de soort."""
    target = target.strip()
    if "://" in target:
        parts = urlsplit(target)
        host, port = parts.hostname or "", parts.port
    elif target.startswith("["):
        host, _, rest = target[1:].partition("]")
        port = int(rest[1:]) if rest.startswith(":") and rest[1:].isdigit() else None
    elif target.count(":") == 1:
        host, _, p = target.partition(":")
        if not p.isdigit():
            return None
        port = int(p)
    else:
        host, port = target, None
    if not host or (port is not None and not 0 < port < 65536):
        return None
    return host, port or (TLS_PORTS.get(kind) if tls else None) or PORTS[kind]


def target_from_url(kind: str, url: str) -> str | None:
    """Zonder doel: de host van de tegel met de standaardpoort, of voor een websocket het adres als ws(s)://."""
    parts = urlsplit(url)
    if not parts.hostname:
        return None
    if kind == WEBSOCKET:
        scheme = "wss" if parts.scheme in ("https", "wss") else "ws"
        return f"{scheme}://{parts.netloc}{parts.path or '/'}"
    return endpoint_of(parts.hostname, PORTS[kind])


async def _read(reader: asyncio.StreamReader, n: int) -> bytes:
    try:
        return await reader.readexactly(n)
    except asyncio.IncompleteReadError:
        raise ProtocolError("De server sloot de verbinding zonder antwoord") from None


async def redis(reader, writer, _host: str, _port: int) -> str | None:
    writer.write(b"PING\r\n")
    await writer.drain()
    line = (await reader.readline())[:300].decode("utf-8", errors="replace").strip()
    if line == "+PONG":
        return None
    if line.startswith(("-NOAUTH", "-WRONGPASS")) or (line.startswith("-ERR") and "auth" in line.lower()):
        return LOGIN
    if line.startswith(("-LOADING", "-MASTERDOWN", "-BUSY")):
        raise ProtocolError(f"Redis is bezig: {line[1:]}")
    raise ProtocolError(f"Geen Redis-antwoord ({line[:80] or 'leeg'})")


async def postgres(reader, writer, _host: str, _port: int) -> str | None:
    # SSLRequest: de kortste vraag waar elke PostgreSQL op antwoordt (S = TLS kan, N = zonder TLS), zonder login.
    writer.write(struct.pack("!ii", 8, 80877103))
    await writer.drain()
    reply = await _read(reader, 1)
    if reply in (b"S", b"N"):
        return None
    raise ProtocolError(f"Geen PostgreSQL-antwoord ({reply!r})")


async def mysql(reader, _writer, _host: str, _port: int) -> str | None:
    # De server begint zelf: een handshake (protocol 10), of een foutpakket als hij dit IP niet toelaat.
    head = await _read(reader, 4)
    size = int.from_bytes(head[:3], "little")
    if not 0 < size <= MAX_REPLY:
        raise ProtocolError("Geen MySQL-antwoord")
    body = await _read(reader, size)
    if body[0] == 10:
        return None
    if body[0] == 0xFF and len(body) >= 3:
        code = int.from_bytes(body[1:3], "little")
        text = body[3:].decode("utf-8", errors="replace")
        text = (text[6:] if text.startswith("#") else text).strip()
        if code in (1129, 1130):  # host geblokkeerd of niet toegelaten: de server draait wel
            return f"weigert dit dashboard ({code})"
        raise ProtocolError(f"MySQL-fout {code}: {text[:120]}")
    raise ProtocolError("Geen MySQL-antwoord")


def _mqtt_connect(client_id: str) -> bytes:
    cid = client_id.encode()
    body = (b"\x00\x04MQTT\x04\x02\x00\x3c" + struct.pack("!H", len(cid)) + cid)
    return bytes([0x10, len(body)]) + body


MQTT_REFUSED = {1: "protocolversie niet ondersteund", 2: "client-id geweigerd", 3: "server niet beschikbaar"}


async def mqtt(reader, writer, _host: str, _port: int) -> str | None:
    writer.write(_mqtt_connect(f"homepage-{os.urandom(4).hex()}"))
    await writer.drain()
    ack = await _read(reader, 4)
    if ack[0] != 0x20 or ack[1] != 2:
        raise ProtocolError("Geen MQTT-antwoord")
    code = ack[3]
    if code == 0:
        writer.write(b"\xe0\x00")  # DISCONNECT, netjes
        return None
    if code in (4, 5):
        return LOGIN
    raise ProtocolError(f"MQTT weigert: {MQTT_REFUSED.get(code, f'code {code}')}")


def _varint(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


async def _read_varint(reader) -> int:
    n = 0
    for i in range(5):
        b = (await _read(reader, 1))[0]
        n |= (b & 0x7F) << (7 * i)
        if not b & 0x80:
            return n
    raise ProtocolError("Geen Minecraft-antwoord")


def _mc_string(s: str) -> bytes:
    raw = s.encode()
    return _varint(len(raw)) + raw


def _mc_packet(data: bytes) -> bytes:
    return _varint(len(data)) + data


async def minecraft(reader, writer, host: str, port: int) -> str | None:
    # Server List Ping (Java-editie, 1.7+): handshake naar "status", dan de vraag; het antwoord is JSON.
    writer.write(_mc_packet(b"\x00" + _varint(767) + _mc_string(host) + struct.pack("!H", port) + b"\x01")
                 + _mc_packet(b"\x00"))
    await writer.drain()
    size = await _read_varint(reader)
    if not 0 < size <= MAX_REPLY or await _read_varint(reader) != 0:
        raise ProtocolError("Geen Minecraft-antwoord")
    length = await _read_varint(reader)
    if not 0 < length <= MAX_REPLY:
        raise ProtocolError("Geen Minecraft-antwoord")
    try:
        status = json.loads(await _read(reader, length))
    except ValueError:
        raise ProtocolError("Geen Minecraft-antwoord (geen JSON)") from None
    return minecraft_note(status)


def minecraft_note(status) -> str | None:
    """'3/20 spelers, 1.21.1': wie er speelt, op de tegel."""
    if not isinstance(status, dict):
        return None
    players = status.get("players") if isinstance(status.get("players"), dict) else {}
    version = status.get("version") if isinstance(status.get("version"), dict) else {}
    parts = []
    if isinstance(players.get("online"), int) and isinstance(players.get("max"), int):
        parts.append(f"{players['online']}/{players['max']} spelers")
    if isinstance(version.get("name"), str) and version["name"]:
        parts.append(version["name"][:40])
    return ", ".join(parts) or None


# --- MongoDB (ronde 17 nr. 5) --------------------------------------------------------------------------------

def _cstring(s: str) -> bytes:
    return s.encode() + b"\x00"


def bson_hello() -> bytes:
    """{hello: 1, $db: "admin"} in BSON: het kleinste wat een MongoDB zonder login beantwoordt."""
    body = (b"\x10" + _cstring("hello") + struct.pack("<i", 1)
            + b"\x02" + _cstring("$db") + struct.pack("<i", 6) + _cstring("admin"))
    return struct.pack("<i", len(body) + 5) + body + b"\x00"


# Vaste lengtes van BSON-soorten om over te slaan: double, ObjectId, bool, datum, null, int32, timestamp, int64.
_BSON_FIXED = {0x01: 8, 0x07: 12, 0x08: 1, 0x09: 8, 0x0A: 0, 0x10: 4, 0x11: 8, 0x12: 8, 0x13: 16}


def bson_top(doc: bytes) -> dict:
    """De velden van het hoogste niveau die we nodig hebben (getallen, booleans, tekst); de rest overslaan."""
    out: dict = {}
    i, end = 4, min(len(doc), struct.unpack_from("<i", doc)[0]) - 1
    while i < end:
        kind = doc[i]
        name_end = doc.index(b"\x00", i + 1)
        name = doc[i + 1:name_end].decode("utf-8", errors="replace")
        i = name_end + 1
        if kind == 0x01:
            out[name] = struct.unpack_from("<d", doc, i)[0]
        elif kind == 0x08:
            out[name] = doc[i] == 1
        elif kind == 0x10:
            out[name] = struct.unpack_from("<i", doc, i)[0]
        elif kind == 0x02:
            n = struct.unpack_from("<i", doc, i)[0]
            out[name] = doc[i + 4:i + 3 + n].decode("utf-8", errors="replace")
            i += 4 + n
            continue
        if kind in _BSON_FIXED:
            i += _BSON_FIXED[kind]
        elif kind in (0x03, 0x04):
            i += struct.unpack_from("<i", doc, i)[0]
        elif kind == 0x05:
            i += 5 + struct.unpack_from("<i", doc, i)[0]
        else:
            break  # een soort die we niet kennen: wat we al hebben, volstaat
    return out


async def mongodb(reader, writer, _host: str, _port: int) -> str | None:
    doc = bson_hello()
    body = struct.pack("<i", 0) + b"\x00" + doc  # OP_MSG: flags, sectie 0
    writer.write(struct.pack("<iiii", 16 + len(body), 1, 0, 2013) + body)
    await writer.drain()
    head = await _read(reader, 16)
    size, _, _, op = struct.unpack("<iiii", head)
    if op != 2013 or not 21 <= size <= MAX_REPLY:
        raise ProtocolError("Geen MongoDB-antwoord")
    rest = await _read(reader, size - 16)
    try:
        reply = bson_top(rest[5:])
    except (struct.error, ValueError, IndexError):
        raise ProtocolError("Geen MongoDB-antwoord") from None
    if reply.get("ok") == 1:
        if reply.get("setName"):
            role = "primary" if reply.get("isWritablePrimary") or reply.get("ismaster") else "secondary"
            return f"{reply['setName']}: {role}"
        return None
    if reply.get("code") in (13, 18) or "auth" in str(reply.get("errmsg") or "").lower():
        return LOGIN
    return f"antwoordt ({str(reply.get('errmsg') or 'ok: 0')[:80]})"


# --- RabbitMQ (ronde 18 nr. 2): AMQP 0-9-1 ------------------------------------------------------------------------

AMQP_HEADER = b"AMQP\x00\x00\x09\x01"
# Zoveel bytes per soort veld in een AMQP-tabel (de rest heeft een lengte ervoor, of kennen we niet).
_AMQP_FIXED = {"t": 1, "b": 1, "B": 1, "s": 2, "u": 2, "I": 4, "i": 4, "f": 4, "l": 8, "L": 8, "d": 8, "T": 8, "D": 5,
               "V": 0}


def amqp_table(data: bytes) -> dict[str, str]:
    """De tekstvelden (S) uit een AMQP-veldtabel, zoals product en version. Stopt bij een soort die we niet kennen."""
    out, i = {}, 0
    while i < len(data):
        n = data[i]
        name = data[i + 1:i + 1 + n].decode("utf-8", "replace")
        i += 1 + n
        if i >= len(data):
            break
        kind = chr(data[i])
        i += 1
        if kind in ("S", "F", "A", "x"):
            (size,) = struct.unpack("!I", data[i:i + 4])
            if kind == "S":
                out[name] = data[i + 4:i + 4 + size].decode("utf-8", "replace")
            i += 4 + size
        elif kind in _AMQP_FIXED:
            i += _AMQP_FIXED[kind]
        else:
            break
    return out


async def rabbitmq(reader, writer, _host: str, _port: int) -> str | None:
    writer.write(AMQP_HEADER)
    await writer.drain()
    head = await _read(reader, 7)
    if head.startswith(b"AMQP"):
        raise ProtocolError("AMQP-server, maar een andere protocolversie dan 0-9-1")
    kind, channel, size = struct.unpack("!BHI", head)
    if kind != 1 or channel != 0 or not 4 <= size <= MAX_REPLY:
        raise ProtocolError("Geen AMQP-antwoord")
    payload = await _read(reader, size)
    if payload[:4] != struct.pack("!HH", 10, 10):  # Connection.Start
        raise ProtocolError("Geen AMQP-antwoord")
    try:
        (tsize,) = struct.unpack("!I", payload[6:10])
        props = amqp_table(payload[10:10 + tsize])
    except (struct.error, IndexError):
        return None
    product = " ".join(p for p in (props.get("product"), props.get("version")) if p)
    return product[:80] or None


# --- SQL Server (ronde 18 nr. 3): TDS PRELOGIN --------------------------------------------------------------------

SQL_RELEASES = {17: "2025", 16: "2022", 15: "2019", 14: "2017", 13: "2016", 12: "2014", 11: "2012"}


def tds_prelogin() -> bytes:
    """Een PRELOGIN-pakket: versie, geen versleuteling, geen instantie, thread-id en MARS."""
    options = [(0x00, b"\x00" * 6), (0x01, b"\x02"), (0x02, b"\x00"), (0x03, b"\x00" * 4), (0x04, b"\x00")]
    offset, heads, data = len(options) * 5 + 1, b"", b""
    for token, value in options:
        heads += struct.pack("!BHH", token, offset + len(data), len(value))
        data += value
    payload = heads + b"\xff" + data
    return struct.pack("!BBHHBB", 0x12, 0x01, 8 + len(payload), 0, 1, 0) + payload


def tds_version(payload: bytes) -> str | None:
    """De versie uit het PRELOGIN-antwoord, bv. "SQL Server 2022 (16.0.4135)"."""
    i = 0
    while i + 5 <= len(payload) and payload[i] != 0xFF:
        token, offset, length = struct.unpack("!BHH", payload[i:i + 5])
        if token == 0x00 and length >= 4 and offset + 4 <= len(payload):
            major, minor, build = struct.unpack("!BBH", payload[offset:offset + 4])
            release = SQL_RELEASES.get(major)
            return f"SQL Server {release} ({major}.{minor}.{build})" if release else f"SQL Server {major}.{minor}.{build}"
        i += 5
    return None


async def sqlserver(reader, writer, _host: str, _port: int) -> str | None:
    writer.write(tds_prelogin())
    await writer.drain()
    head = await _read(reader, 8)
    kind, _, size = struct.unpack("!BBH", head[:4])
    if kind != 0x04 or not 8 < size <= 4096:
        raise ProtocolError("Geen SQL Server-antwoord")
    return tds_version(await _read(reader, size - 8))


# --- Kafka (ronde 18 nr. 4): ApiVersions ----------------------------------------------------------------------------

KAFKA_CLIENT = b"homepage"
KAFKA_CORRELATION = 0x484F4D45  # "HOME"


def kafka_request() -> bytes:
    body = struct.pack("!hhih", 18, 0, KAFKA_CORRELATION, len(KAFKA_CLIENT)) + KAFKA_CLIENT
    return struct.pack("!i", len(body)) + body


async def kafka(reader, writer, _host: str, _port: int) -> str | None:
    writer.write(kafka_request())
    await writer.drain()
    (size,) = struct.unpack("!i", await _read(reader, 4))
    if not 6 <= size <= MAX_REPLY:
        raise ProtocolError("Geen Kafka-antwoord")
    reply = await _read(reader, size)
    correlation, error = struct.unpack("!ih", reply[:6])
    if correlation != KAFKA_CORRELATION:
        raise ProtocolError("Geen Kafka-antwoord")
    if error == 35:  # UNSUPPORTED_VERSION: een broker die v0 niet meer wil, draait wel
        return "antwoordt (ApiVersions v0 niet ondersteund)"
    if error:
        raise ProtocolError(f"Kafka-fout {error}")
    return None


# --- Over UDP (ronde 18 nr. 5 en 6): een vraag, een antwoord -------------------------------------------------------

class _Udp(asyncio.DatagramProtocol):
    def __init__(self):
        self.got: asyncio.Queue[bytes | Exception] = asyncio.Queue()

    def datagram_received(self, data, addr):
        self.got.put_nowait(data)

    def error_received(self, exc):
        self.got.put_nowait(exc)  # bv. ICMP poort onbereikbaar: ConnectionRefusedError


Ask = Callable[[bytes], Awaitable[bytes]]


# Steam/Source (Kuma: steam en gamedig): A2S_INFO, eventueel eerst een challenge.
A2S_INFO = b"\xff\xff\xff\xffTSource Engine Query\x00"


def _cstr(data: bytes, i: int) -> tuple[str, int]:
    end = data.index(b"\x00", i)
    return data[i:end].decode("utf-8", "replace"), end + 1


def a2s_note(data: bytes) -> str | None:
    """Spelers en map uit het A2S_INFO-antwoord, bv. "3/16 spelers, de_dust2"."""
    try:
        i = 6  # kop, 'I' en de protocolversie
        _name, i = _cstr(data, i)
        game_map, i = _cstr(data, i)
        _folder, i = _cstr(data, i)
        _game, i = _cstr(data, i)
        players, most = data[i + 2], data[i + 3]
    except (ValueError, IndexError):
        return None
    return f"{players}/{most} spelers" + (f", {game_map[:40]}" if game_map else "")


async def steam(ask: Ask, _check: dict) -> str | None:
    reply = await ask(A2S_INFO)
    if reply[:5] == b"\xff\xff\xff\xffA" and len(reply) >= 9:
        reply = await ask(A2S_INFO + reply[5:9])
    if reply[:5] != b"\xff\xff\xff\xffI":
        raise ProtocolError("Geen antwoord van een Steam/Source-gameserver")
    return a2s_note(reply)


# SNMP v2c: GET van sysUpTime of een eigen OID. Een verkeerde community krijgt geen antwoord (dus een time-out).
SYS_UPTIME = "1.3.6.1.2.1.1.3.0"
SNMP_ERRORS = {0x80: "dit object bestaat niet", 0x81: "deze instantie bestaat niet", 0x82: "einde van de MIB"}


def _ber_len(n: int) -> bytes:
    if n < 0x80:
        return bytes([n])
    raw = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([0x80 | len(raw)]) + raw


def _tlv(tag: int, value: bytes) -> bytes:
    return bytes([tag]) + _ber_len(len(value)) + value


def _ber_oid(oid: str) -> bytes:
    parts = [int(x) for x in oid.split(".")]
    out = bytes([40 * parts[0] + parts[1]])
    for n in parts[2:]:
        chunk = [n & 0x7F]
        while n > 0x7F:
            n >>= 7
            chunk.append(0x80 | (n & 0x7F))
        out += bytes(reversed(chunk))
    return out


def snmp_get(community: str, oid: str, request_id: int, version: int = 1) -> bytes:
    """Een GetRequest; version 0 = SNMP v1, 1 = v2c."""
    varbind = _tlv(0x30, _tlv(0x06, _ber_oid(oid)) + b"\x05\x00")
    pdu = _tlv(0xA0, _tlv(0x02, request_id.to_bytes(4, "big")) + _tlv(0x02, b"\x00") + _tlv(0x02, b"\x00")
               + _tlv(0x30, varbind))
    return _tlv(0x30, _tlv(0x02, bytes([version])) + _tlv(0x04, community.encode()) + pdu)


def _ber_read(data: bytes, i: int) -> tuple[int, bytes, int]:
    tag, n = data[i], data[i + 1]
    i += 2
    if n & 0x80:
        size = n & 0x7F
        n = int.from_bytes(data[i:i + size], "big")
        i += size
    if i + n > len(data):
        raise ValueError("afgebroken")
    return tag, data[i:i + n], i + n


def _ber_items(data: bytes) -> list[tuple[int, bytes]]:
    out, i = [], 0
    while i < len(data):
        tag, value, i = _ber_read(data, i)
        out.append((tag, value))
    return out


def snmp_text(tag: int, value: bytes) -> str:
    if tag == 0x43:  # TimeTicks: honderdsten van een seconde
        secs = int.from_bytes(value, "big") // 100
        days, rest = divmod(secs, 86400)
        return f"uptime {days} d {rest // 3600} u" if days else f"uptime {rest // 3600} u {rest % 3600 // 60} min"
    if tag in (0x02,):
        return str(int.from_bytes(value, "big", signed=True))
    if tag in (0x41, 0x42, 0x46):
        return str(int.from_bytes(value, "big"))
    if tag == 0x40 and len(value) == 4:
        return ".".join(str(b) for b in value)
    if tag == 0x04:
        text = value.decode("utf-8", "replace")
        return text if text.isprintable() else value.hex(":")
    return value.hex(":")


def snmp_value(reply: bytes, request_id: int) -> tuple[int, bytes]:
    """(tag, waarde) van de eerste varbind, of een ProtocolError."""
    try:
        tag, message, _ = _ber_read(reply, 0)
        parts = _ber_items(message) if tag == 0x30 else []
        if len(parts) < 3 or parts[2][0] != 0xA2:
            raise ProtocolError("Geen SNMP-antwoord")
        rid, status, _index, binds = _ber_items(parts[2][1])[:4]
        if int.from_bytes(rid[1], "big") != request_id:
            raise ProtocolError("Geen SNMP-antwoord")
        if code := int.from_bytes(status[1], "big"):
            raise ProtocolError(f"SNMP-fout {code}" + (" (dit object bestaat niet)" if code == 2 else ""))
        _, bind = _ber_items(binds[1])[0]
        return _ber_items(bind)[1]
    except (ValueError, IndexError):
        raise ProtocolError("Geen SNMP-antwoord") from None


async def snmp(ask: Ask, check: dict) -> str | None:
    oid = (check.get("oid") or "").strip() or SYS_UPTIME
    request_id = int.from_bytes(os.urandom(3), "big")
    version = 0 if check.get("snmp_version") == "1" else 1
    tag, value = snmp_value(await ask(snmp_get(check.get("community") or "public", oid, request_id, version)),
                            request_id)
    if tag in SNMP_ERRORS:
        raise ProtocolError(f"SNMP: {oid}: {SNMP_ERRORS[tag]}")
    text = snmp_text(tag, value)
    expect = (check.get("expect") or "").strip()
    if expect and expect not in text:
        raise ProtocolError(f"SNMP: {oid} → {text[:80]} (verwacht {expect})"[:300])
    return text[:80] if oid == SYS_UPTIME or not expect else None


UdpTalk = Callable[[Ask, dict], Awaitable[str | None]]
UDP_TALK: dict[str, UdpTalk] = {"steam": steam, "snmp": snmp}


async def check_udp(kind: str, host: str, port: int, check: dict) -> Outcome:
    loop = asyncio.get_running_loop()
    start = time.perf_counter()
    transport = None
    try:
        async with asyncio.timeout(_seconds(check.get("timeout"), 10)):
            transport, proto = await loop.create_datagram_endpoint(_Udp, remote_addr=(host, port))

            async def ask(data: bytes) -> bytes:
                transport.sendto(data)
                got = await proto.got.get()
                if isinstance(got, Exception):
                    raise got
                return got
            note = await UDP_TALK[kind](ask, check)
        return Outcome(True, round((time.perf_counter() - start) * 1000, 1), note=note)
    except ProtocolError as e:
        return Outcome(False, error=str(e)[:300])
    except (asyncio.TimeoutError, TimeoutError):
        return Outcome(False, error="Geen antwoord (time-out): klopt de community?" if kind == "snmp" else "Time-out")
    except OSError as e:
        return Outcome(False, error=_short(e))
    finally:
        if transport is not None:
            transport.close()


WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def ws_accept(key: str) -> str:
    return base64.b64encode(hashlib.sha1((key + WS_GUID).encode(), usedforsecurity=False).digest()).decode()


def ws_request(host_header: str, path: str, key: str) -> bytes:
    return (f"GET {path} HTTP/1.1\r\nHost: {host_header}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\nUser-Agent: homepage-check\r\n\r\n").encode()


async def _ws_headers(reader) -> tuple[int, dict[str, str]]:
    status = (await reader.readline()).decode("latin-1").split()
    if len(status) < 2 or not status[0].startswith("HTTP/") or not status[1].isdigit():
        raise ProtocolError("Geen HTTP-antwoord")
    headers: dict[str, str] = {}
    total = 0
    while (line := await reader.readline()) not in (b"\r\n", b"\n", b""):
        total += len(line)
        if total > 16_000:
            raise ProtocolError("Te veel headers")
        name, _, value = line.decode("latin-1").partition(":")
        headers[name.strip().lower()] = value.strip()
    return int(status[1]), headers


async def check_websocket(target: str, check: dict) -> Outcome:
    """Een websocket-upgrade (zoals Kuma): 101 Switching Protocols met de juiste Sec-WebSocket-Accept = gezond."""
    parts = urlsplit(target)
    if parts.scheme not in ("ws", "wss") or not parts.hostname:
        return Outcome(False, error="Doel voor een websocket begint met ws:// of wss://")
    secure = parts.scheme == "wss"
    try:
        port = parts.port or (443 if secure else 80)
    except ValueError:
        return Outcome(False, error="Doel: de poort klopt niet")
    path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    key = base64.b64encode(os.urandom(16)).decode()
    host_header = parts.netloc.rpartition("@")[2]
    kwargs = {"ssl": tls_context(bool(check.get("insecure"))), "server_hostname": parts.hostname} if secure else {}
    start = time.perf_counter()
    writer = None
    try:
        async with asyncio.timeout(_seconds(check.get("timeout"), 10)):
            reader, writer = await asyncio.open_connection(parts.hostname, port, limit=MAX_REPLY, **kwargs)
            writer.write(ws_request(host_header, path, key))
            await writer.drain()
            code, headers = await _ws_headers(reader)
        ms = round((time.perf_counter() - start) * 1000, 1)
        expires = _ssl_expiry(writer.get_extra_info("ssl_object")) if secure else None
        if code != 101:
            return Outcome(False, ms, code, error=f"Geen websocket: HTTP {code}", cert_expires=expires)
        if headers.get("sec-websocket-accept") != ws_accept(key):
            return Outcome(False, ms, code, error="Websocket-antwoord klopt niet (Sec-WebSocket-Accept)",
                           cert_expires=expires)
        return Outcome(True, ms, code, cert_expires=expires)
    except ProtocolError as e:
        return Outcome(False, error=str(e))
    except (asyncio.TimeoutError, TimeoutError):
        return Outcome(False, error="Time-out")
    except ssl.SSLCertVerificationError as e:
        return Outcome(False, error=f"Certificaat niet vertrouwd ({e.verify_message}): vul de naam op het certificaat "
                                    "in, of kies certificaatfouten negeren"[:300])
    except ssl.SSLError as e:
        return Outcome(False, error=f"TLS mislukt ({e.reason or e}): spreekt deze poort wel TLS?"[:300])
    except OSError as e:
        return Outcome(False, error=_short(e))
    finally:
        if writer is not None:
            writer.close()


Talk = Callable[[asyncio.StreamReader, asyncio.StreamWriter, str, int], Awaitable[str | None]]
TALK: dict[str, Talk] = {"redis": redis, "postgres": postgres, "mysql": mysql, "mqtt": mqtt, "minecraft": minecraft,
                         "mongodb": mongodb, "rabbitmq": rabbitmq,
                         "sqlserver": sqlserver, "kafka": kafka}


async def check_protocol(kind: str, target: str, check: dict) -> Outcome:
    """Verbinden, het protocol spreken, en de tijd tot het antwoord meten."""
    if kind == WEBSOCKET:
        return await check_websocket(target, check)
    tls = bool(check.get("tls")) and kind in TLS_PORTS
    where = split_target(kind, target, tls)
    if where is None:
        return Outcome(False, error=f"Doel is een host of host:poort (standaard {PORTS[kind]})")
    host, port = where
    if kind in UDP_TALK:
        return await check_udp(kind, host, port, check)
    kwargs = {}
    if tls:
        kwargs = {"ssl": tls_context(bool(check.get("insecure"))),
                  "server_hostname": (check.get("tls_name") or "").strip() or host}
    start = time.perf_counter()
    writer = None
    try:
        async with asyncio.timeout(_seconds(check.get("timeout"), 10)):
            reader, writer = await asyncio.open_connection(host, port, limit=MAX_REPLY, **kwargs)
            note = await TALK[kind](reader, writer, host, port)
        ms = round((time.perf_counter() - start) * 1000, 1)
        expires = _ssl_expiry(writer.get_extra_info("ssl_object")) if tls else None
        return Outcome(True, ms, cert_expires=expires, note=note)
    except ProtocolError as e:
        return Outcome(False, error=str(e)[:300])
    except (asyncio.TimeoutError, TimeoutError):
        return Outcome(False, error="Time-out")
    except ssl.SSLCertVerificationError as e:
        return Outcome(False, error=f"Certificaat niet vertrouwd ({e.verify_message}): vul de naam op het certificaat "
                                    "in, of kies certificaatfouten negeren"[:300])
    except ssl.SSLError as e:
        return Outcome(False, error=f"TLS mislukt ({e.reason or e}): spreekt deze poort wel TLS?"[:300])
    except OSError as e:
        return Outcome(False, error=_short(e))
    finally:
        if writer is not None:
            writer.close()


INVERTED = "Bereikbaar, maar deze check is omgekeerd: hij verwacht dat het niet lukt"


# Ronde 17 nr. 1: een instelfout (geen of een fout doel) blijft een fout, ook omgekeerd: anders is een vergeten doel
# groen.
SETUP_ERRORS = ("Doel", "Geen doel", "Onbekend check-type", "Interne fout")


def inverted(out: Outcome) -> Outcome:
    """Omgekeerd (Kuma: upside down): gezond als het niet lukt, down als het wel lukt. Een instelfout niet."""
    if not out.ok and (out.error or "").startswith(SETUP_ERRORS):
        return out
    if out.ok:
        return Outcome(False, out.latency_ms, out.status_code, INVERTED)
    return Outcome(True, out.latency_ms, out.status_code)
