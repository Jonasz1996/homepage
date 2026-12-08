"""Plugin Actieve bans (Jonas, 2026-12-08): CrowdSec LAPI met een bouncer-sleutel, alleen lezen."""

from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app import secapi
from app.db import get_db
from app.main import app
from app.routers import bans

DECISIONS = [
    {"id": 1, "origin": "CAPI", "type": "ban", "scope": "Ip", "value": "1.1.1.1", "scenario": "crowdsecurity/ssh-bf"},
    {"id": 2, "origin": "CAPI", "type": "ban", "scope": "Ip", "value": "1.1.1.2", "scenario": "crowdsecurity/ssh-bf"},
    {"id": 3, "origin": "crowdsec", "type": "ban", "scope": "Ip", "value": "45.1.2.3",
     "scenario": "crowdsecurity/http-probing", "duration": "3h59m"},
    {"id": 4, "origin": "cscli", "type": "ban", "scope": "Country", "value": "xx", "scenario": "manual"},
    {"id": 5, "origin": "crowdsec", "type": "captcha", "scope": "Ip", "value": "45.1.2.4",
     "scenario": "crowdsecurity/http-probing"}]
STATE = {"mode": "ok"}
SEEN: list[httpx.Request] = []


def handler(req: httpx.Request) -> httpx.Response:
    SEEN.append(req)
    assert req.method == "GET" and req.url.path == "/v1/decisions"
    if req.headers.get("x-api-key") != "bouncer-geheim-4242":
        return httpx.Response(403, json={"message": "access forbidden"})
    if STATE["mode"] == "down":
        raise httpx.ConnectError("weg")
    if STATE["mode"] == "leeg":
        return httpx.Response(200, text="null", headers={"content-type": "application/json"})
    return httpx.Response(200, json=DECISIONS)


@pytest.fixture
def mock(monkeypatch):
    SEEN.clear()
    STATE["mode"] = "ok"
    real = httpx.AsyncClient
    monkeypatch.setattr(secapi, "make_client", lambda: real(transport=httpx.MockTransport(handler)))
    bans._gap.last.clear()


async def test_bans_tellen(authed, mock):
    d = (await authed.get("/api/bans")).json()
    assert d["data"] is None and d["instellingen"]["bouncer_key"] == ""
    assert (await authed.put("/api/bans/settings", json={"lapi": "http://127.0.0.1:8080"})).status_code == 400
    r = await authed.put("/api/bans/settings", json={"lapi": "http://192.168.1.50:8080/", "bouncer_key": "bouncer-geheim-4242"})
    d = r.json()
    assert r.status_code == 200 and "bouncer-geheim" not in r.text and d["instellingen"]["bouncer_key"] == "••••4242"
    x = d["data"]
    assert x["aantal"] == 5 and x["bans"] == 4 and x["eigen"] == 3
    assert {h["key"]: h["n"] for h in x["herkomst"]} == {"CAPI": 2, "crowdsec": 2, "cscli": 1}
    assert x["scenarios"][0] == {"naam": "http-probing", "n": 2} and x["landen"] == [{"naam": "XX", "n": 1}]
    assert x["nieuwste"][0]["waarde"] == "45.1.2.4" and str(SEEN[0].url) == "http://192.168.1.50:8080/v1/decisions"
    w = (await authed.get("/api/widgetrij")).json()["items"]
    row = next(r for r in next(i for i in w if i["key"] == "beveiliging")["rows"] if r["w"] == "bans")
    assert row["s"].startswith("4 actieve bans, 3 uit eigen detectie")


async def test_lapi_plat_en_leeg(authed, mock):
    await authed.put("/api/bans/settings", json={"lapi": "http://192.168.1.50:8080", "bouncer_key": "bouncer-geheim-4242"})
    STATE["mode"] = "down"
    agen = app.dependency_overrides[get_db]()
    db = await agen.__anext__()
    await bans.run(db, datetime.now(timezone.utc) + timedelta(minutes=20))
    await db.commit()
    await agen.aclose()
    d = (await authed.get("/api/bans")).json()
    assert d["verouderd"] and d["data"]["aantal"] == 5 and "niet bereikbaar" in d["fout"]
    STATE["mode"] = "leeg"
    d = (await authed.post("/api/bans/vernieuwen")).json()
    assert d["data"]["aantal"] == 0 and not d["fout"]
    # Een verkeerde sleutel: geweigerd, zonder de sleutel in de tekst.
    d = (await authed.put("/api/bans/settings", json={"lapi": "http://192.168.1.50:8080", "bouncer_key": "fout-0000"})).json()
    assert d["fout"] == "sleutel geweigerd (403)" and "fout-0000" not in str(d)


async def test_plugin_uit(authed, mock):
    assert (await authed.put("/api/plugins/bans", json={"aan": False})).status_code == 200
    assert (await authed.get("/api/bans")).status_code == 404
