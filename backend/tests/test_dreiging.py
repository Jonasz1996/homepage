"""Plugin Dreigingsfeeds (Jonas, 2026-12-08): abuse.ch, Spamhaus DROP en Tor, tellers per feed en je WAN-IP op een lijst."""

import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import select

from app import secapi
from app.db import get_db
from app.main import app
from app.models import AppState, Notification
from app.routers import dreiging

STATE = {"tor": "1.2.3.4\n5.6.7.8\n", "spamhaus_down": False}
SEEN: list[httpx.Request] = []


def handler(req: httpx.Request) -> httpx.Response:
    SEEN.append(req)
    assert req.method == "GET"
    host = req.url.host
    if host.endswith("abuse.ch"):
        if req.headers.get("auth-key") != "ak-geheim-9999":
            return httpx.Response(401, json={"query_status": "unknown_auth_key"})
        if host == "threatfox.abuse.ch":
            return httpx.Response(200, json={"1": [{"ioc_value": "x", "malware_printable": "Cobalt Strike"}],
                                             "2": [{"ioc_value": "y", "malware_printable": "Cobalt Strike"}],
                                             "3": [{"ioc_value": "z", "malware_printable": "AsyncRAT"}]})
        if host == "urlhaus-api.abuse.ch":
            return httpx.Response(200, json={"query_status": "ok", "urls": [
                {"url": "http://a", "url_status": "online", "threat": "malware_download"},
                {"url": "http://b", "url_status": "offline", "threat": "malware_download"}]})
        if host == "feodotracker.abuse.ch":
            return httpx.Response(200, json=[{"ip_address": "9.9.9.9", "status": "online", "malware": "QakBot"}])
    if host == "www.spamhaus.org":
        if STATE["spamhaus_down"]:
            raise httpx.ConnectTimeout("traag")
        lines = [{"cidr": "1.10.16.0/20", "sblid": "SBL1"}, {"cidr": "203.0.113.0/24", "sblid": "SBL2"},
                 {"type": "metadata", "records": 2}]
        return httpx.Response(200, text="\n".join(json.dumps(x) for x in lines))
    if host == "check.torproject.org":
        return httpx.Response(200, text=STATE["tor"])
    return httpx.Response(404)


@pytest.fixture
def mock(monkeypatch):
    SEEN.clear()
    STATE.update(tor="1.2.3.4\n5.6.7.8\n", spamhaus_down=False)
    real = httpx.AsyncClient
    monkeypatch.setattr(secapi, "make_client", lambda: real(transport=httpx.MockTransport(handler)))
    dreiging._gap.last.clear()


async def _db():
    agen = app.dependency_overrides[get_db]()
    return agen, await agen.__anext__()


async def _run(now, force=False):
    agen, db = await _db()
    await dreiging.run(db, now, force=force)
    await db.commit()
    notes = list((await db.execute(select(Notification).where(Notification.source == "beveiliging")
                                   .order_by(Notification.id))).scalars())
    await agen.aclose()
    return notes


async def _wan(ip):
    agen, db = await _db()
    st = await db.get(AppState, "public_ip")
    if st:
        st.value = {"ip": ip}
    else:
        db.add(AppState(key="public_ip", value={"ip": ip}))
    await db.commit()
    await agen.aclose()


async def test_tellers_en_sleutel(authed, mock):
    await _wan("203.0.113.9")
    await _run(datetime.now(timezone.utc))
    d = (await authed.get("/api/dreiging")).json()
    f = {x["feed"]: x for x in d["feeds"]}
    # Zonder Auth-Key: de feeds van abuse.ch zeggen het, zonder naar buiten te gaan.
    assert f["threatfox"]["fout"] == "geen Auth-Key van abuse.ch ingesteld"
    assert not any(r.url.host.endswith("abuse.ch") for r in SEEN)
    assert f["tor"]["data"] == {"aantal": 2, "wan_erop": False}
    # Spamhaus: het WAN-IP valt in een DROP-netwerk: rode melding.
    assert f["spamhaus"]["data"] == {"aantal": 2, "wan_erop": True}
    notes = await _run(datetime.now(timezone.utc))
    assert [n.title for n in notes] == ["Je publieke IP staat op Spamhaus DROP"] and notes[0].level == "err"
    r = await authed.put("/api/dreiging/settings", json={"abusech_key": "ak-geheim-9999"})
    assert r.json()["instellingen"]["abusech_key"] == "••••9999" and "ak-geheim" not in r.text
    d = (await authed.post("/api/dreiging/vernieuwen")).json()
    f = {x["feed"]: x for x in d["feeds"]}
    assert f["threatfox"]["data"]["aantal"] == 3 and f["threatfox"]["data"]["top"][0] == {"naam": "Cobalt Strike", "n": 2}
    assert f["urlhaus"]["data"]["online"] == 1 and f["feodo"]["data"]["wan_erop"] is False
    w = (await authed.get("/api/widgetrij")).json()["items"]
    row = next(r for r in next(x for x in w if x["key"] == "beveiliging")["rows"] if r["w"] == "dreiging")
    assert row["level"] == "err" and "Spamhaus DROP" in row["s"]


async def test_feed_plat_en_van_de_lijst(authed, mock):
    await _wan("5.6.7.8")
    t = datetime.now(timezone.utc)
    notes = await _run(t)
    assert [n.title for n in notes] == ["Je publieke IP staat op Tor-exits"]
    STATE.update(tor="1.2.3.4\n", spamhaus_down=True)
    notes = await _run(t + timedelta(hours=7))
    assert notes[-1].title == "Je publieke IP staat niet meer op Tor-exits" and notes[-1].level == "ok"
    d = (await authed.get("/api/dreiging")).json()
    sp = next(x for x in d["feeds"] if x["feed"] == "spamhaus")
    assert sp["verouderd"] and sp["fout"] == "time-out (geen antwoord)" and sp["data"]["aantal"] == 2


async def test_kijker_en_plugin_uit(authed, mock):
    assert (await authed.put("/api/dreiging/settings", json={"feeds": ["pastebin"]})).status_code == 422
    assert (await authed.put("/api/plugins/dreiging", json={"aan": False})).status_code == 200
    assert (await authed.get("/api/dreiging")).status_code == 404
    await _run(datetime.now(timezone.utc), force=True)
    assert SEEN == []
