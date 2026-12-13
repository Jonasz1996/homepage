"""Plugin API-sleutels en verbruik (Jonas, 2026-12-08): sleutels gemaskeerd, geldig of niet, verbruik tegenover het
quotum en de vervaldatum, zonder zelf iets bij de diensten op te vragen."""

import json
from datetime import datetime, timedelta, timezone

from app import secapi
from app.db import ensure_state, get_db
from app.main import app
from app.models import ApiConnection
from app.routers import sleutels
from app.security import encrypt, encrypt_json


async def _db():
    agen = app.dependency_overrides[get_db]()
    return agen, await agen.__anext__()


async def _setup(now: datetime, *, ab_used: int = 3, cs_refused: bool = False, expires: datetime | None = None) -> None:
    agen, db = await _db()
    await secapi.save_cfg(db, "ipreputatie", {"crowdsec_quotum": 30, "abuseipdb_quotum": 10},
                          {"crowdsec_key": "cs-geheim-1234", "abuseipdb_key": "ab-geheim-5678"})
    for _ in range(ab_used):
        await secapi.record(db, "abuseipdb", ok=True, limiet={"x-ratelimit-limit": "1000", "x-ratelimit-remaining": "997"},
                            now=now)
    await secapi.record(db, "crowdsec-cti", ok=not cs_refused, geldig=False if cs_refused else None,
                        fout="sleutel geweigerd (403)" if cs_refused else None, now=now)
    await secapi.record(db, "shodan-internetdb", ok=True, now=now)
    a = ApiConnection(name="Cloudflare", kind="cloudflared", url="https://api.cloudflare.com/client/v4",
                      secrets=encrypt_json({"token": "cf-tunnel-token-abcd", "password": "wachtwoord-geheim"}))
    db.add(a)
    db.add(ApiConnection(name="Zonder sleutel", kind="rest", url="http://192.168.40.9"))
    await db.flush()
    st = await ensure_state(db, "token_expiry", {})
    st.value = {"at": now.isoformat(), "apis": {str(a.id): {"name": "Cloudflare", "kind": "cloudflared", "told": {},
                "tokens": [{"label": "token", "expires": (expires.isoformat() if expires else None),
                            "never": expires is None, "error": None}]}}}
    z = await ensure_state(db, "zoeken", {})
    z.value = {"brave_enc": encrypt("brave-geheim-9999")}
    await db.commit()
    await agen.aclose()


async def test_overzicht(authed):
    now = datetime.now(timezone.utc)
    await _setup(now, expires=now + timedelta(days=200))
    r = await authed.get("/api/sleutels")
    assert r.status_code == 200
    text = r.text
    for secret in ("cs-geheim", "ab-geheim", "cf-tunnel-token", "wachtwoord", "brave-geheim"):
        assert secret not in text
    d = r.json()
    rows = {x["dienst"]: x for x in d["diensten"]}
    ab = rows["abuseipdb"]
    assert ab["sleutel"] == "••••5678" and ab["status"] == "ok" and ab["geldig"] is True
    assert ab["vandaag"] == 3 and ab["quotum"] == 10 and ab["per"] == "dag" and ab["over"] == 7
    cs = rows["crowdsec-cti"]
    assert cs["sleutel"] == "••••1234" and cs["per"] == "maand" and cs["quotum"] == 30 and cs["maand"] == 1
    sh = rows["shodan-internetdb"]
    assert sh["sleutel"] == "" and not sh["sleutel_mogelijk"] and sh["vandaag"] == 1 and sh["maand"] == 1
    # Plugin bans staat aan maar zonder sleutel: geen sleutel.
    assert rows["crowdsec-lapi"]["status"] == "geen sleutel"
    assert d["brave"]["sleutel"] == "••••9999"
    assert len(d["apis"]) == 1
    cf = d["apis"][0]
    assert {k["naam"]: k["masker"] for k in cf["sleutels"]} == {"password": "••••", "token": "••••abcd"}
    assert cf["geldig"] is True and cf["verloopt"]
    w = (await authed.get("/api/widgetrij")).json()["items"]
    row = next(r for r in next(i for i in w if i["key"] == "beveiliging")["rows"] if r["w"] == "sleutels")
    assert row["level"] == "ok" and row["s"] == "4 sleutel(s) in orde"


async def test_problemen(authed):
    now = datetime.now(timezone.utc)
    await _setup(now, ab_used=9, cs_refused=True, expires=now + timedelta(days=5))
    d = (await authed.get("/api/sleutels")).json()
    rows = {x["dienst"]: x for x in d["diensten"]}
    assert rows["crowdsec-cti"]["status"] == "geweigerd" and rows["crowdsec-cti"]["geldig"] is False
    assert rows["abuseipdb"]["over"] == 1
    err, warn = sleutels.problems(d)
    assert err == ["CrowdSec CTI geweigerd"]
    assert "AbuseIPDB 9/10 per dag" in warn and any(w.startswith("Cloudflare verloopt over") for w in warn)
    w = (await authed.get("/api/widgetrij")).json()["items"]
    row = next(r for r in next(i for i in w if i["key"] == "beveiliging")["rows"] if r["w"] == "sleutels")
    assert row["level"] == "err" and "CrowdSec CTI geweigerd" in row["s"]
    assert "geheim" not in json.dumps(w)


def test_token_state():
    s = sleutels._token_state({"tokens": [{"label": "token", "expires": None, "never": False,
                                           "error": "Cloudflare antwoordt 401"}]})
    assert s["geldig"] is False and s["fout"]
    s = sleutels._token_state({"tokens": [{"label": "token", "expires": None, "never": False, "error": "time-out"}]})
    assert s["geldig"] is None
    assert sleutels._token_state(None)["geldig"] is None


async def test_plugin_uit(authed):
    assert (await authed.put("/api/plugins/sleutels", json={"aan": False})).status_code == 200
    assert (await authed.get("/api/sleutels")).status_code == 404


async def test_meldingen_met_probleem_id(authed, cloud):
    """Centraal meldingsysteem (8/12): sleutel geweigerd (rood) en quotum bijna op (oranje) als probleem met een vaste
    ID, één keer, en "Opgelost" met dezelfde ID als het voorbij is. Nooit de sleutel in de melding."""
    from sqlalchemy import select

    from app.models import Notification

    now = datetime.now(timezone.utc)
    await _setup(now, ab_used=9, cs_refused=True)

    async def run(at):
        agen, db = await _db()
        await sleutels.worker_round(db, at)
        await db.commit()
        out = [(n.level, n.push_key, n.recovers, n.title, n.body or "") for n in (await db.execute(
            select(Notification).where(Notification.source == "beveiliging").order_by(Notification.id))).scalars()]
        await agen.aclose()
        return out

    notes = await run(now)
    assert {(lv, k) for lv, k, *_ in notes} == {("err", "sleutels:geweigerd:crowdsec-cti"),
                                                ("warn", "sleutels:quotum:abuseipdb")}
    assert "geheim" not in json.dumps(notes) and "1234" not in json.dumps(notes)
    assert len(await run(now)) == 2  # niet opnieuw
    agen, db = await _db()
    await secapi.record(db, "crowdsec-cti", ok=True, geldig=True, now=now + timedelta(days=1))
    await db.commit()
    await agen.aclose()
    notes = await run(now + timedelta(days=1))  # een nieuwe dag: het dagquotum is weer vrij
    assert {(lv, k, r) for lv, k, r, *_ in notes[2:]} == {("ok", "sleutels:geweigerd:crowdsec-cti", "err"),
                                                          ("ok", "sleutels:quotum:abuseipdb", "warn")}


# --- cloudservices per app (8/12): de acht extra metingen ---------------------------------------------------------

import httpx
import pytest

from app import cloudverbruik
from app.models import Group, Page, Service, ServiceState

CLOUD = {"mode": "ok", "seen": []}


def cloud_handler(req: httpx.Request) -> httpx.Response:
    CLOUD["seen"].append(req)
    host, path = req.url.host, req.url.path
    assert req.method in ("GET", "HEAD")
    if CLOUD["mode"] == "down":
        raise httpx.ConnectError("weg")
    if host == "192.168.40.60":
        assert "authorization" not in req.headers and "api-key" not in req.headers
        return httpx.Response(200, json={"opensubtitles": {"remaining_downloads": 15, "allowed_downloads": 20,
                                                           "reset_time_utc": "2026-12-09T00:00:00Z"}})
    if host == "api.github.com" and path == "/rate_limit":
        assert req.headers["authorization"] == "Bearer gh-token-9876"
        return httpx.Response(200, json={"resources": {"core": {"limit": 5000, "used": 120, "remaining": 4880,
                                                                "reset": 1796000000}}})
    if host == "api.brevo.com":
        if req.headers.get("api-key") != "brevo-geheim-1111":
            return httpx.Response(401, json={"message": "Key not found"})
        return httpx.Response(200, json={"plan": [{"type": "free", "creditsType": "sendLimit", "credits": 60}]})
    if host == "auth.docker.io":
        return httpx.Response(200, json={"token": "anoniem"})
    if host == "registry-1.docker.io":
        assert req.method == "HEAD"
        return httpx.Response(200, headers={"ratelimit-limit": "100;w=21600", "ratelimit-remaining": "76;w=21600"})
    if host == "api.themoviedb.org":
        assert req.url.params.get("api_key") == "tmdb-geheim-2222"
        return httpx.Response(200, json={"images": {}})
    if host == "api.anthropic.com":
        assert req.headers["x-api-key"] == "sk-ant-admin-geheim-3333" and path.endswith("/cost_report")
        if req.url.params.get("page") == "p2":
            return httpx.Response(200, json={"data": [{"results": [{"amount": "1000.00", "currency": "USD"}]}],
                                             "has_more": False, "next_page": None})
        return httpx.Response(200, json={"data": [{"results": [{"amount": "2550.00", "currency": "USD"}]},
                                                  {"results": []}], "has_more": True, "next_page": "p2"})
    return httpx.Response(404)


@pytest.fixture
def cloud(monkeypatch):
    CLOUD["mode"], CLOUD["seen"] = "ok", []
    real = httpx.AsyncClient
    monkeypatch.setattr(secapi, "make_client", lambda: real(transport=httpx.MockTransport(cloud_handler)))
    sleutels._gap.last.clear()


async def test_niet_ingesteld_vraagt_niets(authed, cloud):
    d = (await authed.post("/api/sleutels/vernieuwen")).json()
    for k in ("opensubtitles", "brevo", "tmdb", "anthropic", "github", "letsencrypt"):
        assert d["extra"][k]["status"] == "niet ingesteld", k
    hosts = {r.url.host for r in CLOUD["seen"]}
    assert hosts <= {"auth.docker.io", "registry-1.docker.io"}  # alleen Docker Hub, anoniem
    assert d["extra"]["dockerhub"]["data"]["over"] == 76
    apps = {a["app"]: a["diensten"] for a in d["per_app"]}
    assert list(apps)[:4] == ["homepage", "ClusterForge", "media", "AI-verslag"]
    media = {x["id"]: x for x in apps["media"]}
    assert media["opensubtitles"]["status"] == "niet ingesteld" and media["subdl"]["status"] == "niet gemeten"
    assert "Mailrelay" in media["brevo"]["apps"]


async def test_acht_extra_metingen(authed, cloud):
    agen, db = await _db()
    db.add(ApiConnection(name="GitHub", kind="projectstatus", url="https://api.github.com",
                         secrets=encrypt_json({"token": "gh-token-9876"})))
    page = Page(name="p", groups=[Group(name="g", services=[Service(name="NPM-site")])])
    db.add(page)
    await db.flush()
    sid = page.groups[0].services[0].id
    db.add(ServiceState(service_id=sid, status="up", cert_expires_at=datetime.now(timezone.utc) + timedelta(days=40)))
    await db.commit()
    await agen.aclose()
    r = await authed.put("/api/sleutels/settings", json={
        "opensubtitles_url": "http://192.168.40.60:8080/api/status/opensubtitles", "brevo_quotum": 300,
        "anthropic_budget_usd": 50, "brevo_key": "brevo-geheim-1111", "tmdb_key": "tmdb-geheim-2222",
        "anthropic_admin_key": "sk-ant-admin-geheim-3333"})
    assert r.status_code == 200
    for secret in ("geheim", "gh-token"):
        assert secret not in r.text
    d = r.json()
    x = dict(d["extra"])
    assert all(v["status"] == "ok" for v in x.values()), {k: v["status"] for k, v in x.items()}
    assert x["opensubtitles"]["data"]["over"] == 15 and x["opensubtitles"]["data"]["gebruikt"] == 5
    assert x["github"]["data"]["quotum"] == 5000 and x["github"]["data"]["per"] == "uur"
    assert x["brevo"]["data"]["over"] == 60 and x["brevo"]["data"]["gebruikt"] == 240
    assert x["dockerhub"]["data"]["per"] == "6 uur" and x["dockerhub"]["data"]["gebruikt"] == 24
    assert "40 d" in x["letsencrypt"]["data"]["tekst"] or "39 d" in x["letsencrypt"]["data"]["tekst"]
    assert x["tmdb"]["data"]["geldig"] is True
    assert x["anthropic"]["data"]["gebruikt"] == 35.5 and x["anthropic"]["data"]["over"] == 14.5
    assert d["instellingen"]["brevo_key"] == "••••1111" and d["instellingen"]["anthropic_admin_key"] == "••••3333"
    # Brevo: 240 van 300 per dag = 80 %: oranje in het kaartje.
    err, warn = sleutels.problems(d)
    assert not err and any(w.startswith("Brevo 240/300") for w in warn)
    # Een API die plat gaat: de laatste waarde blijft, met verouderd.
    CLOUD["mode"] = "down"
    sleutels._gap.last.clear()
    d = (await authed.post("/api/sleutels/vernieuwen")).json()
    assert d["extra"]["brevo"]["status"] == "fout" and d["extra"]["brevo"]["verouderd"]
    assert d["extra"]["brevo"]["data"]["over"] == 60
    item = next(i for a in d["per_app"] if a["app"] == "homepage" for i in a["diensten"] if i["id"] == "brevo")
    assert "laatste poging" in item["tekst"] and item["sleutel"] == "••••1111"
    # Een geweigerde sleutel: rood, zonder de sleutel.
    CLOUD["mode"] = "ok"
    sleutels._gap.last.clear()
    d = (await authed.put("/api/sleutels/settings", json={"brevo_key": "fout-0000", "brevo_quotum": 300})).json()
    assert d["extra"]["brevo"]["status"] == "geweigerd" and "fout-0000" not in json.dumps(d)
    assert "Brevo geweigerd" in sleutels.problems(d)[0]


async def test_crowdsec_quotum_gedeeld(authed, cloud):
    now = datetime.now(timezone.utc)
    agen, db = await _db()
    await secapi.save_cfg(db, "ipreputatie", {"crowdsec_quotum": 30}, {"crowdsec_key": "cs-geheim-1234"})
    await secapi.record(db, "crowdsec-cti", ok=True, limiet={"x-ratelimit-remaining": "10"}, now=now)
    await db.commit()
    await agen.aclose()
    d = (await authed.get("/api/sleutels")).json()
    cs = next(r for r in d["diensten"] if r["dienst"] == "crowdsec-cti")
    # De homepage deed 1 oproep, maar CrowdSec zegt nog 10 van 30: AI-verslag gebruikte er 19.
    assert cs["gedeeld"] == "AI-verslag" and cs["gebruikt"] == 20 and cs["over"] == 10
    await authed.put("/api/sleutels/settings", json={"crowdsec_gedeeld": False})
    cs = next(r for r in (await authed.get("/api/sleutels")).json()["diensten"] if r["dienst"] == "crowdsec-cti")
    assert cs["gedeeld"] is None and cs["gebruikt"] == 1


def test_catalogus_klopt():
    ids = [c["id"] for c in cloudverbruik.CATALOGUS]
    assert len(ids) == len(set(ids))
    for c in cloudverbruik.CATALOGUS:
        b = c["bron"]
        assert b is None or b in ("brave", "cloudflare") or b.startswith("sec:") or b[6:] in cloudverbruik.CHECKS
