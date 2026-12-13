"""Ronde 2 nr. 6: Transmission, met de handdruk van de RPC (409 en X-Transmission-Session-Id)."""

import base64
import json

import httpx
import pytest

from app.integrations import REGISTRY, transmission
from app.integrations.base import IntegrationError
from app.integrations.transmission import SESSION_HEADER, Transmission


class FakeTransmission:
    def __init__(self, auth=None):
        self.sid = "sessie-1"
        self.auth = auth
        self.seen = []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        assert req.method == "POST" and req.url.path == "/transmission/rpc"
        if self.auth and req.headers.get("authorization") != "Basic " + base64.b64encode(self.auth.encode()).decode():
            return httpx.Response(401)
        self.seen.append(req.headers.get(SESSION_HEADER))
        if req.headers.get(SESSION_HEADER) != self.sid:
            return httpx.Response(409, headers={SESSION_HEADER: self.sid}, text="<h1>409: Conflict</h1>")
        body = json.loads(req.content)
        if body["method"] == "session-stats":
            args = {"downloadSpeed": 2048, "uploadSpeed": 512, "activeTorrentCount": 2, "torrentCount": 3}
        elif body["method"] == "torrent-get":
            assert "name" in body["arguments"]["fields"]
            args = {"torrents": [
                {"name": "B", "status": 6, "rateDownload": 0, "leftUntilDone": 0, "percentDone": 1, "error": 0},
                {"name": "A", "status": 4, "rateDownload": 1000, "leftUntilDone": 5000, "percentDone": 0.5, "error": 0},
                {"name": "C", "status": 0, "rateDownload": 0, "leftUntilDone": 9, "percentDone": 0.1, "error": 3,
                 "errorString": "No data found"}]}
        else:
            return httpx.Response(200, json={"result": "method name not recognized"})
        return httpx.Response(200, json={"result": "success", "arguments": args})


@pytest.fixture(autouse=True)
def _clean():
    transmission._sessions.clear()
    yield
    transmission._sessions.clear()


def _integ(fake, secrets=None, url="http://192.168.40.50:9091"):
    return Transmission(url, {}, secrets or {}, httpx.AsyncClient(transport=httpx.MockTransport(fake)))


async def test_handdruk_en_tegel():
    fake = FakeTransmission()
    t = _integ(fake)
    items = {x["label"]: x["value"] for x in await t.summary()}
    assert items["↓ per s"] == {"bytes": 2048} and items["actief"] == 2 and items["totaal"] == 3
    assert items["fouten"] == 1
    # Eerst zonder id (409), dan met; daarna onthouden: geen 409 meer.
    assert fake.seen[:2] == [None, "sessie-1"] and fake.seen[2:] == ["sessie-1"]

    # Transmission herstart: nieuwe id, één nieuwe 409, dan weer goed.
    fake.sid, fake.seen = "sessie-2", []
    d = await _integ(fake).detail()
    assert fake.seen == ["sessie-1", "sessie-2", "sessie-2", "sessie-2"]
    rows = d["sections"][1]["rows"]
    assert [r[0]["v"] for r in rows] == ["C", "A", "B"]  # fouten eerst, dan wat bezig is
    assert rows[0][1] == {"v": "No data found", "level": "warn"} and rows[1][1]["v"] == "downloaden"


async def test_aanmelding_en_fouten():
    fake = FakeTransmission(auth="jonas:geheim")
    with pytest.raises(IntegrationError) as e:
        await _integ(fake).rpc("session-stats")
    assert e.value.status == 401
    assert (await _integ(fake, {"username": "jonas", "password": "geheim"}).rpc("session-stats"))["torrentCount"] == 3

    with pytest.raises(IntegrationError, match="method name not recognized"):
        await _integ(FakeTransmission()).rpc("bestaat-niet")

    # Altijd 409 zonder id: niet eindeloos opnieuw.
    calls = []

    def stuck(req):
        calls.append(req)
        return httpx.Response(409)
    with pytest.raises(IntegrationError, match="409"):
        await _integ(stuck).rpc("session-stats")
    assert len(calls) == 1

    with pytest.raises(IntegrationError, match="rpc_path"):
        await Transmission("http://t:9091", {"rpc_path": "http://elders/rpc"}, {},
                           httpx.AsyncClient(transport=httpx.MockTransport(stuck))).rpc("session-stats")


def test_sjabloon():
    from app.integrations import templates

    assert REGISTRY["transmission"] is Transmission
    t = templates.TEMPLATES["transmission"]
    assert t["kind"] == "transmission" and t["category"] == "Downloads"
