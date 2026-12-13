"""Plugin Certificaten en domein (Jonas, 2026-12-08): crt.sh, alarm bij een onbekende uitgever, RDAP via Gezondheid."""

from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import select

from app import secapi
from app.db import get_db
from app.health import scan
from app.main import app
from app.models import AppState, Notification
from app.routers import certdomein

LE = "C=US, O=Let's Encrypt, CN=R11"
CERTS = [
    {"id": 1, "issuer_name": LE, "common_name": "example.com", "name_value": "example.com\n*.example.com",
     "not_before": "2026-11-01T00:00:00", "not_after": "2027-01-30T00:00:00"},
    {"id": 1, "issuer_name": LE, "common_name": "example.com", "name_value": "example.com",
     "not_before": "2026-11-01T00:00:00", "not_after": "2027-01-30T00:00:00"},
    {"id": 2, "issuer_name": "C=US, O=Google Trust Services, CN=WE1", "common_name": "media.example.com",
     "name_value": "media.example.com", "not_before": "2026-12-01T00:00:00", "not_after": "2027-03-01T00:00:00"}]
STATE = {"certs": CERTS, "down": False}
SEEN: list[httpx.Request] = []


def handler(req: httpx.Request) -> httpx.Response:
    SEEN.append(req)
    assert req.method == "GET" and req.url.host == "crt.sh"
    assert req.url.params["q"] == "%.example.com" and req.url.params["exclude"] == "expired"
    if STATE["down"]:
        return httpx.Response(502, text="Bad Gateway")
    return httpx.Response(200, json=STATE["certs"])


@pytest.fixture
def mock(monkeypatch):
    SEEN.clear()
    STATE.update(certs=list(CERTS), down=False)
    real = httpx.AsyncClient
    monkeypatch.setattr(secapi, "make_client", lambda: real(transport=httpx.MockTransport(handler)))
    certdomein._gap.last.clear()
    # Geen domein vast in de code (13/12): zonder instelling dat van de meeste https-tegels.
    from app.monitoring import buitencheck

    async def zone(db):
        return ["example.com"]
    monkeypatch.setattr(buitencheck, "default_suffixes", zone)


async def _run(now, force=False):
    agen = app.dependency_overrides[get_db]()
    db = await agen.__anext__()
    await certdomein.run(db, now, force=force)
    await db.commit()
    notes = list((await db.execute(select(Notification).where(Notification.source == "beveiliging")
                                   .order_by(Notification.id))).scalars())
    await agen.aclose()
    return notes


async def test_zonder_tegels_geen_domein(authed):
    d = (await authed.get("/api/certdomein")).json()
    assert d["domeinen"] == [] and d["instellingen"]["domeinen"] == []


def test_uitgever():
    assert certdomein.issuer_org(LE) == "Let's Encrypt"
    assert certdomein.issuer_org("CN=Rare CA") == "CN=Rare CA"


async def test_certificaten_en_onbekende_uitgever(authed, mock):
    t = datetime.now(timezone.utc)
    assert await _run(t) == []
    d = (await authed.get("/api/certdomein")).json()["domeinen"][0]
    assert d["domein"] == "example.com" and d["data"]["aantal"] == 2 and d["data"]["aantal_namen"] == 3
    assert d["data"]["vreemd"] == [] and d["data"]["eerst_verloopt"]["tot"] == "2027-01-30"
    STATE["certs"] = [*CERTS, {"id": 3, "issuer_name": "C=XX, O=Rare CA, CN=Rare", "common_name": "vpn.example.com",
                                "name_value": "vpn.example.com", "not_before": "2026-12-08T00:00:00",
                                "not_after": "2027-12-08T00:00:00"}]
    notes = await _run(t + timedelta(hours=7))
    assert len(notes) == 1 and notes[0].level == "err"
    assert notes[0].title == "Certificaat voor vpn.example.com van onbekende uitgever Rare CA"
    assert "https://crt.sh/?id=3" in notes[0].body
    # Niet nog eens.
    assert len(await _run(t + timedelta(hours=14))) == 1
    # crt.sh plat: laatste waarde blijft.
    STATE["down"] = True
    await _run(t + timedelta(hours=21))
    d = (await authed.get("/api/certdomein")).json()["domeinen"][0]
    assert d["verouderd"] and d["fout"] == "antwoord 502" and d["data"]["aantal"] == 3
    w = (await authed.get("/api/widgetrij")).json()["items"]
    row = next(r for r in next(x for x in w if x["key"] == "beveiliging")["rows"] if r["w"] == "certdomein")
    assert row["level"] == "err" and "onbekende uitgever" in row["s"]
    # Centraal meldingsysteem: vaste probleem-ID, en "Opgelost" met dezelfde ID als de uitgever bekend wordt.
    assert notes[0].push_key == "certdomein:example.com:3"
    STATE["down"] = False
    r = await authed.put("/api/certdomein/settings", json={"domeinen": ["example.com"],
                                                           "uitgevers": [*certdomein.DEFAULT["uitgevers"], "Rare CA"]})
    assert r.status_code == 200
    notes = await _run(t + timedelta(hours=28))
    assert [(x.level, x.push_key, x.recovers) for x in notes[1:]] == [("ok", "certdomein:example.com:3", "err")]
    assert len(await _run(t + timedelta(hours=35))) == 2


async def test_instellingen_en_rdap(authed, mock):
    assert (await authed.put("/api/certdomein/settings", json={"domeinen": ["geen domein"]})).status_code == 422
    r = await authed.put("/api/certdomein/settings", json={"domeinen": ["https://Example.com/"],
                                                           "uitgevers": ["Let's Encrypt"]})
    assert r.status_code == 200 and r.json()["instellingen"]["domeinen"] == ["example.com"]
    # Het domein staat nu ook in Gezondheid → Domeinen (RDAP).
    agen = app.dependency_overrides[get_db]()
    db = await agen.__anext__()
    assert (await scan.settings(db))["domains"] == [{"name": "example.com"}]
    db.add(AppState(key="domains", value={"items": [{"name": "example.com", "expires": "2027-01-10", "days_left": 20,
                                                     "registrar": "Registrar BV"}]}))
    await db.commit()
    await agen.aclose()
    notes = await _run(datetime.now(timezone.utc))
    # Google Trust Services staat nu niet meer in de lijst: dat certificaat is vreemd.
    assert len(notes) == 1 and "Google Trust Services" in notes[0].title
    d = (await authed.get("/api/certdomein")).json()["domeinen"][0]
    assert d["rdap"]["expires"] == "2027-01-10" and d["rdap"]["days_left"] == 20


async def test_plugin_uit(authed, mock):
    assert (await authed.put("/api/plugins/certdomein", json={"aan": False})).status_code == 200
    assert (await authed.get("/api/certdomein")).status_code == 404
    await _run(datetime.now(timezone.utc), force=True)
    assert SEEN == []
