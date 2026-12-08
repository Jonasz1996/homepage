"""Plugin Blootstelling WAN (Jonas, 2026-12-08): Shodan InternetDB, meldingen bij een nieuwe poort of CVE, de laatste
waarde met "verouderd" als de API faalt, en het verbruik per dienst."""

from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import select

from app import secapi
from app.db import get_db
from app.main import app
from app.models import AppState, Notification
from app.routers import wan

STATE = {"mode": "ok", "ports": [22, 443], "vulns": ["CVE-2023-48795"]}
SEEN: list[httpx.Request] = []


def handler(req: httpx.Request) -> httpx.Response:
    SEEN.append(req)
    assert req.method == "GET" and req.url.host == "internetdb.shodan.io"
    if STATE["mode"] == "down":
        raise httpx.ConnectError("geen route")
    if STATE["mode"] == "onbekend":
        return httpx.Response(404, json={"detail": "No information available"})
    return httpx.Response(200, json={"ip": req.url.path.strip("/"), "ports": STATE["ports"], "vulns": STATE["vulns"],
                                     "tags": ["self-signed"], "cpes": ["cpe:/a:openbsd:openssh:9.2"],
                                     "hostnames": ["thuis.example"]}, headers={"X-RateLimit-Remaining": "99"})


@pytest.fixture
def mock(monkeypatch):
    SEEN.clear()
    STATE.update(mode="ok", ports=[22, 443], vulns=["CVE-2023-48795"])
    real = httpx.AsyncClient
    monkeypatch.setattr(secapi, "make_client", lambda: real(transport=httpx.MockTransport(handler)))
    wan._gap.last.clear()


async def _db():
    agen = app.dependency_overrides[get_db]()
    return agen, await agen.__anext__()


async def _run(now: datetime, force: bool = False) -> None:
    agen, db = await _db()
    await wan.run(db, now, force=force)
    await db.commit()
    await agen.aclose()


async def _notes() -> list[Notification]:
    agen, db = await _db()
    rows = list((await db.execute(select(Notification).where(Notification.source == "beveiliging")
                                  .order_by(Notification.id))).scalars())
    await agen.aclose()
    return rows


async def test_ip_instellen_en_nulmeting(authed, mock):
    r = await authed.get("/api/wan")
    assert r.status_code == 200 and r.json()["ip"] is None and r.json()["data"] is None
    for bad in ("192.168.1.1", "geen-ip", "10.0.0.1"):
        assert (await authed.put("/api/wan/settings", json={"ip": bad})).status_code == 422, bad
    r = await authed.put("/api/wan/settings", json={"ip": "8.8.8.8"})
    assert r.json()["ip"] == "8.8.8.8" and r.json()["ip_bron"] == "ingesteld"
    r = await authed.post("/api/wan/vernieuwen")
    d = r.json()
    assert r.status_code == 200 and d["data"]["ports"] == [22, 443] and not d["verouderd"]
    assert d["data"]["cves"] == [{"id": "CVE-2023-48795", "url": "https://nvd.nist.gov/vuln/detail/CVE-2023-48795"}]
    # De eerste keer is een nulmeting: geen melding.
    assert await _notes() == []
    # Niet twee keer kort na elkaar.
    assert (await authed.post("/api/wan/vernieuwen")).status_code == 429


async def test_nieuwe_poort_en_cve_melden_en_verouderd(authed, mock):
    await authed.put("/api/wan/settings", json={"ip": "8.8.8.8"})
    t = datetime.now(timezone.utc)
    await _run(t)
    n = len(SEEN)
    await _run(t + timedelta(hours=1))  # nog vers: niet opnieuw
    assert len(SEEN) == n
    STATE.update(ports=[22, 443, 8080], vulns=["CVE-2023-48795", "CVE-2024-6387"])
    await _run(t + timedelta(hours=25))
    notes = await _notes()
    # Centraal meldingsysteem: een probleem per poort en per CVE, met een vaste ID.
    assert [(x.title, x.level, x.push_key) for x in notes] == [
        ("WAN: nieuwe open poort 8080", "warn", "wan:poort:8080"),
        ("WAN: nieuwe CVE CVE-2024-6387", "warn", "wan:cve:CVE-2024-6387")]
    # Weer dicht en de CVE weg: "Opgelost" met dezelfde ID.
    STATE.update(ports=[22, 443], vulns=["CVE-2023-48795"])
    await _run(t + timedelta(hours=50))
    notes = await _notes()
    assert [(x.title, x.level, x.push_key, x.recovers) for x in notes[-2:]] == [
        ("WAN: poort 8080 is weer dicht", "ok", "wan:poort:8080", "warn"),
        ("WAN: CVE-2024-6387 is weg", "ok", "wan:cve:CVE-2024-6387", "warn")]
    # InternetDB plat: de laatste waarde blijft, verouderd, met de fout.
    STATE["mode"] = "down"
    await _run(t + timedelta(hours=75))
    d = (await authed.get("/api/wan")).json()
    assert d["data"]["ports"] == [22, 443] and d["verouderd"] is True and "niet bereikbaar" in d["fout"]
    # In het kaartje Beveiliging van de widgetrij.
    w = (await authed.get("/api/widgetrij")).json()["items"]
    bev = next(x for x in w if x["key"] == "beveiliging")
    row = next(r for r in bev["rows"] if r["w"] == "wan")
    assert "verouderd" in row["s"]
    # Het verbruik per dienst telt mee (voor API-sleutels en verbruik).
    agen, db = await _db()
    use = (await db.get(AppState, secapi.USAGE_KEY)).value["shodan-internetdb"]
    await agen.aclose()
    assert use["n_dag"] >= 1 and use["fout"] and use["limiet"]["x-ratelimit-remaining"] == "99"


async def test_niets_bekend_en_automatisch_ip(authed, mock):
    agen, db = await _db()
    db.add(AppState(key="public_ip", value={"ip": "1.1.1.1"}))
    await db.commit()
    await agen.aclose()
    STATE["mode"] = "onbekend"
    d = (await authed.post("/api/wan/vernieuwen")).json()
    assert d["ip"] == "1.1.1.1" and d["ip_bron"].startswith("publiek IP")
    assert d["data"]["onbekend"] is True and d["data"]["ports"] == [] and d["fout"] is None


async def test_plugin_uit(authed, mock):
    assert (await authed.put("/api/plugins/wan", json={"aan": False})).status_code == 200
    assert (await authed.get("/api/wan")).status_code == 404
    await _run(datetime.now(timezone.utc), force=True)
    assert SEEN == []
    w = (await authed.get("/api/widgetrij")).json()["items"]
    assert next(x for x in w if x["key"] == "beveiliging").get("leeg") is True


def test_masker():
    assert secapi.mask("abcdefghijklmnop") == "••••mnop"
    assert secapi.mask("kort") == "••••" and secapi.mask("") == ""
