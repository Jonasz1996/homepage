"""Stap 2 van het verbeterplan: buitenmodus, twee Proxmox-tokens, SSH-sleutel vastzetten, poortlijst en de
veiligheidscheck."""

import asyncio
import os
from datetime import datetime, timedelta, timezone

import asyncssh
import httpx
import pyotp
import pytest
from sqlalchemy import select, update
from starlette.routing import Route, WebSocketRoute

from app import outside, ssh_pin
from app.db import get_db
from app.integrations import calls as callmod
from app.integrations.proxmox import Proxmox
from app.main import app
from app.models import AppState, Event, Notification, Session, SshHost
from app.monitoring import ports, watchdog
from app.monitoring.checks import HttpClients
from app.routers import integrations as integrations_router
from app.routers import push as pushroute

from .conftest import PASSWORD
from .test_beveiliging import _reauth
from .test_ssh import WS, _cookie

CF = {"X-Homepage-Via-Cf": "1"}


async def _db():
    agen = app.dependency_overrides[get_db]()
    return agen, await agen.__anext__()


async def _stale(authed) -> None:
    """Herbevestiging verlopen laten (zoals 15 minuten later)."""
    agen, db = await _db()
    await db.execute(update(Session).values(auth_at=datetime.now(timezone.utc) - timedelta(hours=1)))
    await db.commit()
    await agen.aclose()


# --- buitenmodus ---------------------------------------------------------------------------------------------

def _routes():
    for r in app.router.routes:
        for sub in getattr(getattr(r, "original_router", None), "routes", None) or [r]:
            yield sub


def _guarded() -> dict[str, str]:
    out = {}
    for r in _routes():
        if not isinstance(r, Route):
            continue
        for d in r.dependant.dependencies:
            if feat := getattr(d.call, "outside_feature", None):
                for m in r.methods - {"HEAD"}:
                    out[f"{m} {r.path}"] = feat
    return out


def test_welke_routes_van_buitenaf_uit_staan():
    """Bewust: een nieuwe gevaarlijke route hoort hier bij te komen."""
    assert _guarded() == {
        "POST /api/updates/install": "updates", "POST /api/updates/runs/{run_id}/rollback": "updates",
        "PUT /api/updates/settings": "updates", "POST /api/over/update": "updates",
        "POST /api/services/{service_id}/integration/action": "acties", "POST /api/services/{service_id}/wol": "acties",
        "POST /api/heal": "acties", "PUT /api/heal/{rule_id}": "acties", "POST /api/heal/{rule_id}/test": "acties",
        "DELETE /api/heal/{rule_id}": "acties",
        # De proef van zelfherstel kijkt met de bewaarde login via SSH op de machine.
        "POST /api/heal/proef": "acties", "POST /api/heal/{rule_id}/proef": "acties",
        "POST /api/health/snapshots/delete": "acties",
        "PUT /api/restoretest/settings": "acties", "POST /api/restoretest/run": "acties",
        "POST /api/devices/{mac}/scan": "acties",
        # Check van buitenaf: de Worker, zijn geheim of zijn adres, en wat met het bewaarde workers_token kijkt.
        "PUT /api/buitencheck/settings": "acties", "POST /api/buitencheck/token": "acties",
        "POST /api/buitencheck/deploy": "acties", "POST /api/buitencheck/deploy/proef": "acties",
        "POST /api/buitencheck/test": "acties",
        # API-beheer: alles waarmee de server een nieuw adres of pad ophaalt (van buitenaf ook met een verse 2FA). Een
        # tegel met integratie die een ander adres krijgt (layout, import) controleert dat zelf: outside.require.
        "POST /api/apis": "acties", "PATCH /api/apis/{api_id}": "acties", "POST /api/apis/{api_id}/calls": "acties",
        "PATCH /api/apis/calls/{call_id}": "acties", "POST /api/apis/{api_id}/try": "acties",
        "POST /api/apis/bulk": "acties", "POST /api/apis/herstel": "acties", "POST /api/apis/herstel/upload": "acties",
        "POST /api/clusterforge/koppelen": "acties",
        "GET /api/configs/versions/{vid}/download": "downloads", "GET /api/diagnose": "downloads",
        "GET /api/crashlog/export": "downloads",
        "POST /api/diagnose": "downloads",
        "GET /api/noodplan/document": "downloads",
        "POST /api/cron/jobs/{job_id}/monitor": "terminal", "POST /api/logs/rollout": "terminal",
        "GET /api/ssh/ready": "terminal", "POST /api/ssh/pin/check": "terminal", "POST /api/ssh/pin": "terminal",
        # De instellingen van de terminal: een host naar een ander adres zetten kan een wachtwoord laten weglekken.
        "POST /api/ssh/keys": "terminal", "DELETE /api/ssh/keys/{key_id}": "terminal", "POST /api/ssh/hosts": "terminal",
        "PATCH /api/ssh/hosts/{host_id}": "terminal", "DELETE /api/ssh/hosts/{host_id}": "terminal",
        "POST /api/ssh/hosts/{host_id}/forget-hostkey": "terminal", "PUT /api/ssh/defaults": "terminal",
        "PUT /api/ssh/snippets": "terminal", "POST /api/ssh/import": "terminal",
        # Runbooks voeren commando's uit op je machines, zoals de terminal: het hele venster.
        "GET /api/runbooks": "terminal", "POST /api/runbooks": "terminal", "PUT /api/runbooks/{rid}": "terminal",
        "DELETE /api/runbooks/{rid}": "terminal", "GET /api/runbooks/{rid}/proef": "terminal",
        "POST /api/runbooks/{rid}/run": "terminal", "GET /api/runbooks/{rid}/runs": "terminal",
        "GET /api/runbooks/runs/{run_id}": "terminal",
        "POST /api/runbooks/runs/{run_id}/stop": "terminal",
        # Bestanden naast de terminal (zoals WinSCP): openen, bladeren, bewerken, uploaden en downloaden. Sluiten mag
        # altijd (het ruimt alleen op).
        "POST /api/ssh/hosts/{host_id}/files": "terminal", "POST /api/ssh/hosts/{host_id}/files/hostkey": "terminal",
        "POST /api/ssh/files/{fs}/list": "terminal", "POST /api/ssh/files/{fs}/read": "terminal",
        "POST /api/ssh/files/{fs}/write": "terminal", "POST /api/ssh/files/{fs}/mkdir": "terminal",
        "POST /api/ssh/files/{fs}/rename": "terminal", "POST /api/ssh/files/{fs}/delete": "terminal",
        "POST /api/ssh/files/{fs}/chmod": "terminal", "POST /api/ssh/files/{fs}/download": "terminal",
        "GET /api/ssh/files/dl/{token}": "terminal", "POST /api/ssh/files/{fs}/upload": "terminal",
        "PUT /api/ssh/files/{fs}/upload/{uid}/{index}": "terminal",
        "POST /api/ssh/files/{fs}/upload/{uid}/finish": "terminal",
        "DELETE /api/ssh/files/{fs}/upload/{uid}": "terminal",
        "POST /api/backups/sync/create": "terminal",
        # De proef van de PBS-sync meldt zich via SSH aan op beide PBS'en (alleen lezen), net als de echte knop.
        "POST /api/backups/sync/proef": "terminal",
        # Nieuwe service: de proeven lezen NPM, Cloudflare en Proxmox en proberen een poort; de runs veranderen ze.
        "POST /api/nieuweservice/proef": "acties", "POST /api/nieuweservice/maken": "acties",
        "POST /api/nieuweservice/opruimen/proef": "acties", "POST /api/nieuweservice/opruimen": "acties",
        "POST /api/nieuweservice/runs/{run_id}/ongedaan/proef": "acties",
        "POST /api/nieuweservice/runs/{run_id}/ongedaan": "acties",
        # Echt uitvoeren aan of uit: van buitenaf geen van beide, zoals de runs zelf.
        "PUT /api/nieuweservice/echt": "acties",
        # Een achtergrond van een adres: de container haalt dat op (van buitenaf zou dat je LAN laten aftasten).
        "POST /api/achtergrond/url": "acties",
        "POST /api/huisstijl/logo/url": "acties",
        "PUT /api/widgetrij/settings": "acties",
        "PUT /api/zoeken/settings": "acties",
    "PUT /api/ipreputatie/settings": "acties",
    "PUT /api/dreiging/settings": "acties",
    "PUT /api/bans/settings": "acties",
    "POST /api/bans/vernieuwen": "acties",
        # Cloudservices per app (8/12): het statusadres van media en de sleutels.
        "PUT /api/sleutels/settings": "acties", "POST /api/sleutels/vernieuwen": "acties",
        # Het thema uit cssthema: ook dat haalt de container op.
        "PUT /api/thema": "acties", "POST /api/thema/vernieuwen": "acties",
    }
    ws = {r.path for r in _routes() if isinstance(r, WebSocketRoute)}
    assert ws == {"/api/ssh/ws/{host_id}", "/api/cron/ws/run/{job_id}", "/api/cron/ws/tail/{target}"}


async def test_nieuwe_service_van_buitenaf_uit(authed):
    """Een nieuwe service maken of opruimen verandert NPM, Cloudflare en Proxmox: van buitenaf staat dat uit, ook de
    proef (die probeert een poort). Kijken gaat wel."""
    new = {"name": "x", "ip": "192.168.40.27", "port": 80}
    for path, body in (("/api/nieuweservice/proef", new), ("/api/nieuweservice/maken", {**new, "plan_hash": "0" * 16}),
                       ("/api/nieuweservice/opruimen/proef", {"fqdn": "x.example.com"}),
                       ("/api/nieuweservice/opruimen", {"fqdn": "x.example.com", "plan_hash": "0" * 16}),
                       ("/api/nieuweservice/runs/ns-x/ongedaan/proef", None),
                       ("/api/nieuweservice/runs/ns-x/ongedaan", {"plan_hash": "0" * 16})):
        r = await authed.post(path, json=body, headers=CF)
        assert r.status_code == 403 and r.json()["detail"] == "buiten:acties", (path, r.text)
    for on in (True, False):
        r = await authed.put("/api/nieuweservice/echt", json={"on": on}, headers=CF)
        assert r.status_code == 403 and r.json()["detail"] == "buiten:acties", r.text
    assert (await authed.get("/api/nieuweservice/echt", headers=CF)).json()["on"] is False
    assert (await authed.get("/api/nieuweservice/domein", headers=CF)).json() == {"domain": None}
    assert (await authed.get("/api/nieuweservice/runs", headers=CF)).json() == {"runs": [], "busy": None}


async def test_thuis_en_buiten(authed):
    r = (await authed.get("/api/outside")).json()
    assert r["outside"] is False and r["why"] == "thuisnetwerk"
    assert [f["key"] for f in r["features"]] == list(outside.FEATURES)
    assert all(not f["allowed"] and f["mode"] == "uit" for f in r["features"])

    r = (await authed.get("/api/outside", headers=CF)).json()
    assert r["outside"] is True and r["why"] == "via Cloudflare" and r["access"] is None
    # Thuis gaat het verder dan de buitenmodus (hier: de herbevestiging), van buitenaf niet.
    await _stale(authed)
    assert (await authed.get("/api/ssh/ready")).json()["detail"] == "reauth_required"
    r = await authed.get("/api/ssh/ready", headers=CF)
    assert r.status_code == 403 and r.json()["detail"] == "buiten:terminal"
    for path, body in (("/api/updates/install", {"targets": []}), ("/api/health/snapshots/delete", {}),
                       ("/api/restoretest/run", None)):
        r = await authed.post(path, json=body, headers=CF)
        assert r.status_code == 403 and r.json()["detail"].startswith("buiten:"), (path, r.text)
    # Kijken kan wel.
    assert (await authed.get("/api/health", headers=CF)).status_code == 200
    assert (await authed.get("/api/export", headers=CF)).status_code == 200

    # Het bezoek is bewaard (voor de veiligheidscheck), met het slot dat ervoor stond.
    r = (await authed.get("/api/outside", headers={**CF, "X-Homepage-Access": "cloudflare-access"})).json()
    assert r["access"] == "cloudflare-access"
    assert r["seen"]["last"]["access"] == "cloudflare-access" and r["seen"]["visits"] == 2


async def test_een_uur_aanzetten_van_buitenaf(authed):
    r = await authed.put("/api/outside/features/terminal", json={"mode": "aan"}, headers=CF)
    assert r.status_code == 403 and "alleen thuis" in r.json()["detail"]
    r = await authed.put("/api/outside/features/terminal", json={"mode": "uur"}, headers=CF)
    assert r.status_code == 200, r.text
    t = next(f for f in r.json()["features"] if f["key"] == "terminal")
    assert t["allowed"] and t["mode"] == "uur"
    assert (await authed.get("/api/ssh/ready", headers=CF)).status_code == 200
    r = await authed.post("/api/updates/install", json={"targets": []}, headers=CF)
    assert r.json()["detail"] == "buiten:updates"  # de rest blijft uit

    agen, db = await _db()
    n = (await db.execute(Notification.__table__.select())).all()
    assert any("terminal één uur aan" in row.title for row in n)
    # Na het uur staat het weer uit.
    st = await db.get(AppState, outside.STATE_KEY)
    st.value = {**st.value, "features": {"terminal": {"mode": "uur", "until": "2020-01-01T00:00:00+00:00"}}}
    await db.commit()
    await agen.aclose()
    assert (await authed.get("/api/ssh/ready", headers=CF)).json()["detail"] == "buiten:terminal"

    # Wat als thuis telt, kan alleen thuis gewijzigd worden.
    r = await authed.put("/api/outside/settings", json={"home_ip": True, "networks": ["203.0.113.0/24"]}, headers=CF)
    assert r.status_code == 403
    r = await authed.put("/api/outside/settings", json={"home_ip": True, "networks": ["10.8.0.0/24", "x"]})
    assert r.status_code == 422
    r = await authed.put("/api/outside/settings", json={"home_ip": False, "networks": ["10.8.0.0/24"]})
    assert r.status_code == 200 and r.json()["networks"] == ["10.8.0.0/24"]


class _Conn:
    def __init__(self, ip, headers=None):
        self.client = type("C", (), {"host": ip})()
        self.headers = headers or {}


async def test_waar_komt_een_bezoek_vandaan(authed):
    agen, db = await _db()
    db.add(AppState(key="public_ip", value={"ip": "94.224.1.7"}))
    await db.commit()
    w = lambda ip, h=None: outside.where(_Conn(ip, h), db)
    assert (await w("192.168.40.20"))["outside"] is False
    assert (await w("100.101.1.2"))["outside"] is False  # Tailscale
    assert (await w("81.82.83.84"))["outside"] is True
    # Sinds 0.11.0 standaard uit (achter CGNAT delen vreemden dat adres): eerst aanzetten.
    assert (await w("94.224.1.7", {"x-homepage-via-cf": "1"}))["outside"] is True
    st = await db.get(AppState, outside.STATE_KEY) or AppState(key=outside.STATE_KEY, value={})
    st.value = {"home_ip": True}
    db.add(st)
    await db.commit()
    assert (await w("94.224.1.7", {"x-homepage-via-cf": "1"}))["why"] == "je eigen publieke IP"
    st.value = {"home_ip": False, "networks": ["2a02:1810::/32"]}
    db.add(st)
    await db.commit()
    assert (await w("94.224.1.7", {"x-homepage-via-cf": "1"}))["outside"] is True
    assert (await w("2a02:1810:1::5", {"x-homepage-via-cf": "1"}))["outside"] is False
    await agen.aclose()


FORGED = {"x-homepage-cf-forged": "1"}


async def _forged_notes(db) -> list[Notification]:
    q = select(Notification).where(Notification.push_key == outside.FORGED_KEY).order_by(Notification.id)
    return list((await db.execute(q)).scalars())


async def test_vervalste_cloudflare_header(authed, monkeypatch):
    """Wie NPM rechtstreeks bereikt en zelf CF-Connecting-IP meestuurt (nginx zet dan X-Homepage-Cf-Forged), is nooit
    thuis: ook niet met het eigen publieke IP of een IP uit een thuisnetwerk. Eén melding per uur, van welk adres ook:
    het adres kan gekozen zijn (NPM gelooft X-Real-IP van het LAN)."""
    agen, db = await _db()
    db.add(AppState(key="public_ip", value={"ip": "94.224.1.7"}))
    db.add(AppState(key=outside.STATE_KEY, value={"home_ip": True, "networks": ["10.8.0.0/24"]}))
    await db.commit()
    w = lambda ip, h=None: outside.where(_Conn(ip, h), db)
    assert (await w("94.224.1.7"))["outside"] is False
    r = await w("94.224.1.7", FORGED)
    assert r == {"outside": True, "via_cf": False, "ip": "94.224.1.7", "why": outside.FORGED_WHY}
    assert (await w("94.224.1.7", {**FORGED, "x-homepage-via-cf": "1"}))["why"] == outside.FORGED_WHY
    assert (await w("10.8.0.5", FORGED))["outside"] is True
    assert (await w("192.168.40.20", FORGED))["outside"] is True
    assert (await w("192.168.40.20", {"x-homepage-cf-forged": ""}))["outside"] is False

    # Eén melding per uur in totaal, in het meldingencentrum en op de tijdlijn; meer adressen geven er geen extra.
    for ip in ("2a02:1810:1:2::5", "2a02:1810:1:3::5", "203.0.113.1", "::ffff:203.0.113.2"):
        assert (await w(ip, FORGED))["outside"] is True
    notes = await _forged_notes(db)
    assert len(notes) == 1
    n = notes[0]
    assert n.title == "Vervalste Cloudflare-header" and n.level == "warn" and n.source == "auth"
    assert n.pushed_at is None  # wel naar de gsm
    assert "94.224.1.7" in n.body and "nginx-map.conf" in n.body
    events = (await db.execute(select(Event).where(Event.title == "Vervalste Cloudflare-header"))).scalars().all()
    assert len(events) == 1 and events[0].kind == "toegang"
    # Een uur later opnieuw, met het adres in IPv4-vorm (niet ::/64).
    later = datetime.now(timezone.utc) + timedelta(minutes=61)
    monkeypatch.setattr(outside, "_now", lambda: later)
    await w("::ffff:203.0.113.2", FORGED)
    notes = await _forged_notes(db)
    assert len(notes) == 2 and notes[1].body.startswith("Een verzoek van 203.0.113.2 ")
    assert notes[1].push_key == notes[0].push_key  # de nieuwe vervangt de oude op de gsm
    await agen.aclose()


@pytest.mark.skipif(not os.environ.get("HOMEPAGE_TEST_DATABASE_URL", "").startswith("postgresql"),
                    reason="gelijktijdige sessies: alleen op PostgreSQL")
async def test_vervalste_header_tegelijk_een_melding(authed):
    """Veel vervalste verzoeken tegelijk (elk met een eigen sessie, zoals in de API): toch maar één melding."""
    sessions = [await _db() for _ in range(12)]
    arrived = []

    def slow(db):
        # Elke commit wacht even tot de andere verzoeken ook zover zijn: zonder slot zien ze dan allemaal nog geen
        # melding. Met het slot wachten de andere in de database, dus niet eindeloos wachten.
        real = db.commit

        async def commit():
            arrived.append(1)
            for _ in range(20):
                if len(arrived) >= len(sessions):
                    break
                await asyncio.sleep(0.01)
            await real()
        db.commit = commit
    for _, db in sessions:
        slow(db)
    await asyncio.gather(*(outside.where(_Conn(f"203.0.113.{i}", FORGED), db) for i, (_, db) in enumerate(sessions)))
    assert len(await _forged_notes(sessions[0][1])) == 1
    for agen, _ in sessions:
        await agen.aclose()


async def test_ipv4_in_ipv6_vorm(authed):
    """::ffff:a.b.c.d (NPM op een dual-stack socket) telt als dat IPv4-adres: thuis-IP, thuisnetwerk, publiek."""
    agen, db = await _db()
    db.add(AppState(key="public_ip", value={"ip": "94.224.1.7"}))
    db.add(AppState(key=outside.STATE_KEY, value={"home_ip": True, "networks": ["10.8.0.0/24"]}))
    await db.commit()
    w = lambda ip, h=None: outside.where(_Conn(ip, h), db)
    assert await w("::ffff:94.224.1.7", {"x-homepage-via-cf": "1"}) == {
        "outside": False, "via_cf": True, "ip": "94.224.1.7", "why": "je eigen publieke IP"}
    assert (await w("::ffff:10.8.0.5"))["why"] == "thuisnetwerk 10.8.0.0/24"
    assert (await w("::ffff:81.82.83.84"))["why"] == "publiek IP"
    assert (await w("::ffff:192.168.40.20"))["outside"] is False
    await agen.aclose()


async def test_vervalste_header_deelt_de_limieten(authed):
    """Met een vervalste header kan het IP gekozen zijn: elk ander IP geeft dan geen extra pogingen."""
    await authed.post("/api/auth/logout")
    clients = []

    def client(ip: str, headers: dict | None = None) -> httpx.AsyncClient:
        c = httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=(ip, 1234)), base_url="http://test",
                              headers={**authed.headers, **(headers or {})})
        clients.append(c)
        return c

    bad = {"username": "jonas", "password": "fout-wachtwoord"}
    for i in range(5):
        assert (await client(f"203.0.113.{i}", FORGED).post("/api/auth/login", json=bad)).status_code == 401
    assert (await client("203.0.113.99", FORGED).post("/api/auth/login", json=bad)).status_code == 429
    # Zonder vervalste header telt elk IP apart; de eigenaar komt gewoon binnen.
    owner = client("192.168.40.10")
    r = await owner.post("/api/auth/login", json={"username": "jonas", "password": "fout-wachtwoord"})
    assert r.status_code == 401
    r = await owner.post("/api/auth/login", json={"username": "jonas", "password": PASSWORD,
                                                  "code": pyotp.TOTP(authed.totp_secret).now()})
    assert r.status_code == 200, r.text

    # Onbekende push-adressen: ook één teller voor alle vervalste verzoeken.
    pushroute._misses._fails.clear()
    try:
        for i in range(pushroute.MAX_MISSES):
            r = await client(f"198.51.100.{i}", FORGED).get(f"/api/push/{'z' * 40}{i:03d}")
            assert r.status_code == 404
        assert (await client("198.51.100.250", FORGED).get(f"/api/push/{'z' * 43}")).status_code == 429
        assert (await client("198.51.100.250").get(f"/api/push/{'z' * 43}")).status_code == 404
    finally:
        pushroute._misses._fails.clear()
        for c in clients:
            await c.aclose()


async def test_vervalste_cloudflare_header_via_de_api(authed):
    """De vlag van nginx: buiten. Ook als een bewaakte route het verzoek weigert, is de melding bewaard."""
    r = await authed.get("/api/ssh/ready", headers=FORGED)
    assert r.status_code == 403 and r.json()["detail"] == "buiten:terminal"
    agen, db = await _db()
    assert [n.body.split(" had ")[0] for n in await _forged_notes(db)] == ["Een verzoek van 127.0.0.1"]
    r = (await authed.get("/api/outside", headers=FORGED)).json()
    assert r["outside"] is True and r["why"] == outside.FORGED_WHY and r["via_cf"] is False
    r = await authed.put("/api/outside/settings", json={"home_ip": True, "networks": []}, headers=FORGED)
    assert r.status_code == 403
    assert len(await _forged_notes(db)) == 1  # één keer per uur
    await agen.aclose()
    # healthz (zonder database) telt het ook als van buitenaf.
    assert watchdog.is_outside(_Conn("192.168.40.20", FORGED)) is True
    assert watchdog.is_outside(_Conn("192.168.40.20")) is False


async def test_terminal_websocket_van_buitenaf(authed, monkeypatch):
    agen, db = await _db()
    db.add(SshHost(name="pve", host="127.0.0.1", port=22, username="root"))
    await db.commit()
    await agen.aclose()
    ws = WS("/api/ssh/ws/1", _cookie(authed))
    real = outside.where

    async def via_cf(conn, db, cfg=None):
        return {**await real(conn, db, cfg), "outside": True, "why": "via Cloudflare"}
    monkeypatch.setattr(outside, "where", via_cf)
    await ws.open()
    assert (await ws.json()) == {"t": "error", "m": "buiten:terminal"}
    await ws.close()


async def test_api_proberen_van_buitenaf(authed, monkeypatch):
    seen = []

    def handler(req: httpx.Request):
        seen.append(str(req.url))
        return httpx.Response(200, json={"version": "5.0"})
    monkeypatch.setattr(integrations_router, "clients", HttpClients(httpx.MockTransport(handler)))
    r = await authed.post("/api/apis", json={"name": "Radarr", "kind": "rest", "url": "http://radarr.lan"})
    aid = r.json()["id"]
    get = {"call": {"name": "x", "path": "/api/v3/system/status"}}
    post = {"call": {"name": "x", "method": "POST", "path": "/api/x"}}
    cid = (await authed.post(f"/api/apis/{aid}/calls", json=get["call"])).json()["id"]
    page = (await authed.post("/api/pages", json={"name": "P"})).json()["id"]
    g = (await authed.post("/api/groups", json={"page_id": page, "name": "G"})).json()["id"]
    tile = {"group_id": g, "name": "Intern", "type": "json", "url": "http://intern.lan",
            "config": {"url": "http://10.0.0.1:8080/status"}}
    imp = ("pages:\n- name: P2\n  groups:\n  - name: G\n    services:\n"
           "    - name: pve\n      type: proxmox\n      url: https://10.0.0.2:8006\n")

    # Van buitenaf, zonder acties: niets dat de server een nieuw adres of pad laat ophalen, ook geen GET.
    for method, path, body in (("post", f"/api/apis/{aid}/try", get), ("post", f"/api/apis/{aid}/try", post),
                               ("post", "/api/apis", {"name": "x", "kind": "rest", "url": "http://10.0.0.1"}),
                               ("patch", f"/api/apis/{aid}", {"name": "Radarr", "kind": "rest", "url": "http://10.0.0.1"}),
                               ("post", f"/api/apis/{aid}/calls", get["call"]),
                               ("patch", f"/api/apis/calls/{cid}", {**get["call"], "path": "/admin"}),
                               ("post", "/api/apis/bulk", {"items": [{"service_id": 1, "template": "rest"}]}),
                               ("post", "/api/services", tile), ("post", "/api/import", {"yaml": imp})):
        r = await getattr(authed, method)(path, json=body, headers=CF)
        assert r.status_code == 403 and r.json()["detail"] == "buiten:acties", (path, r.text)
    assert not seen
    # Een gewone snelkoppeling en kijken gaan wel; een integratie bewerken zonder ander adres ook.
    r = await authed.post("/api/services", json={**tile, "type": "link", "config": {}}, headers=CF)
    assert r.status_code == 201, r.text
    sid = (await authed.post("/api/services", json=tile)).json()["id"]  # thuis
    r = await authed.patch(f"/api/services/{sid}", json={**tile, "name": "Intern 2"}, headers=CF)
    assert r.status_code == 200, r.text
    r = await authed.patch(f"/api/services/{sid}", json={**tile, "config": {"url": "http://10.0.0.9/"}}, headers=CF)
    assert r.json()["detail"] == "buiten:acties"
    assert (await authed.get("/api/apis", headers=CF)).status_code == 200

    # Een uur aanzetten (dat vraagt zelf al de 2FA-code); met een oude bevestiging vraagt elke stap opnieuw 2FA.
    assert (await authed.put("/api/outside/features/acties", json={"mode": "uur"}, headers=CF)).status_code == 200
    await _stale(authed)
    new = {"name": "x", "kind": "rest", "url": "http://10.0.0.1"}
    for method, path, body in (("post", f"/api/apis/{aid}/try", get), ("post", "/api/apis", new),
                               ("post", "/api/services", tile), ("post", "/api/import", {"yaml": imp})):
        r = await getattr(authed, method)(path, json=body, headers=CF)
        assert r.status_code == 403 and r.json()["detail"] == "reauth_required", (path, r.text)
    await _reauth(authed)
    r = await authed.post(f"/api/apis/{aid}/try", json=get, headers=CF)
    assert r.status_code == 200 and r.json()["ok"] and r.json()["data"] == {"version": "5.0"}
    assert (await authed.post("/api/services", json=tile, headers=CF)).status_code == 201
    assert (await authed.post("/api/import", json={"yaml": imp}, headers=CF)).status_code == 200

    # Thuis zoals vroeger: een GET proberen zonder 2FA, iets dat verandert met.
    await _stale(authed)
    r = await authed.post(f"/api/apis/{aid}/try", json=get)
    assert r.status_code == 200 and r.json()["ok"]
    r = await authed.post(f"/api/apis/{aid}/try", json=post)
    assert r.status_code == 403 and r.json()["detail"] == "reauth_required"
    assert (await authed.post("/api/apis", json=new)).status_code == 201


# --- twee Proxmox-tokens -------------------------------------------------------------------------------------

async def test_proxmox_leestoken_en_actietoken():
    seen = []

    def handler(req: httpx.Request):
        seen.append((req.method, req.url.path, req.headers["authorization"]))
        return httpx.Response(200, json={"data": "UPID:x"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        one = Proxmox("https://pve:8006", {}, {"username": "lees@pve!d", "password": "a"}, c)
        two = Proxmox("https://pve:8006", {}, {"username": "lees@pve!d", "password": "a",
                                                "action_username": "doe@pve!a", "action_password": "b"}, c)
        params = {"node": "pve1", "type": "lxc", "vmid": 105}
        await one.action("reboot", params)
        await two.action("reboot", params)
        await two.get("/cluster/resources")
        await callmod.run(two, {"method": "POST", "path": "/nodes/pve1/lxc/105/status/start"})
        await callmod.run(two, {"method": "GET", "path": "/version"})
    assert [a for *_, a in seen] == ["PVEAPIToken=lees@pve!d=a", "PVEAPIToken=doe@pve!a=b", "PVEAPIToken=lees@pve!d=a",
                                     "PVEAPIToken=doe@pve!a=b", "PVEAPIToken=lees@pve!d=a"]
    assert not one.split and two.split


# --- SSH-sleutel vastzetten ----------------------------------------------------------------------------------

BLOB = "AAAAC3NzaC1lZDI1NTE5AAAAIGtest"


def test_regels_herschrijven():
    text = (f"# commentaar met {BLOB}\n"
            f"ssh-ed25519 {BLOB} homepage-homepage\n"
            f'command="echo hi there",no-pty ssh-ed25519 {BLOB} met opties\n'
            f'from="10.0.0.1",no-pty ssh-ed25519 {BLOB}\n'
            "ssh-ed25519 AAAAandere jonas@pc\n")
    new, n = ssh_pin.rewrite(text, BLOB, "192.168.50.156")
    assert n == 3
    lines = new.splitlines()
    assert lines[0].startswith("# commentaar") and lines[4] == "ssh-ed25519 AAAAandere jonas@pc"
    assert lines[1] == f'from="192.168.50.156" ssh-ed25519 {BLOB} homepage-homepage'
    assert lines[2] == f'from="192.168.50.156",command="echo hi there",no-pty ssh-ed25519 {BLOB} met opties'
    assert lines[3] == f'from="192.168.50.156",no-pty ssh-ed25519 {BLOB}'
    assert ssh_pin.pinned_from(new, BLOB) == ["192.168.50.156"] * 3
    back, _ = ssh_pin.rewrite(new, BLOB, None)
    assert back.splitlines()[1] == f"ssh-ed25519 {BLOB} homepage-homepage"
    assert back.splitlines()[2] == f'command="echo hi there",no-pty ssh-ed25519 {BLOB} met opties'
    assert new.endswith("\n")



def test_vastzetten_alleen_eigen_ips(monkeypatch):
    """Ronde 3: from= krijgt alleen de IP's van de dashboard-container zelf. Wat een machine meldt (SSH_CLIENT) of wat
    andere machines ooit meldden, telt alleen als het een eigen IP is."""
    from app.monitoring import upgrade
    monkeypatch.setattr(upgrade, "me", lambda: upgrade.Me(frozenset({"192.168.50.156", "fd00::5"}), frozenset(), "hp"))
    assert ssh_pin._pin_ips("192.168.50.156", {"10.6.6.6", "fd00::5"}) == "192.168.50.156,fd00::5"
    assert ssh_pin._pin_ips("10.6.6.6", set()) is None  # een gekaapte CT meldt een ander IP: niet vastzetten
    monkeypatch.setattr(upgrade, "me", lambda: upgrade.Me(frozenset(), frozenset(), "hp"))
    monkeypatch.setattr(ssh_pin.get_settings(), "syslog_target", "")
    assert ssh_pin._pin_ips("192.168.50.156", {"10.6.6.6"}) == "192.168.50.156"


def test_alleen_een_los_ip_adres():
    """Het IP komt van de machine zelf (SSH_CLIENT): alleen een los IPv4- of IPv6-adres mag in from=."""
    assert ssh_pin.ip_literal("192.168.50.156") == "192.168.50.156"
    assert ssh_pin.ip_literal(" fd00:0::1 ") == "fd00::1"
    for bad in ("", None, "*", "192.168.*", "?", "!10.0.0.1", "192.168.40.0/24", "10.0.0.1,10.0.0.2", "pve50.lan",
                '10.0.0.1"', '10.0.0.1",command="sh', 'fe80::1%x",command="sh', "fe80::1%eth0", "010.0.0.1"):
        assert ssh_pin.ip_literal(bad) is None, bad


def test_status_een_patroon_is_niet_vast():
    """from= met een patroon, een netwerk of een naam: werkt ook vanaf andere IP's, dus los (de veiligheidscheck
    toont het niet als groen)."""
    path = "/root/.ssh/authorized_keys"

    def state(frm: str, ip: str | None) -> dict:
        return ssh_pin._host_status(BLOB, ip, path, f'from="{frm}" ssh-ed25519 {BLOB} homepage\n')

    assert state("192.168.50.156", "192.168.50.156")["state"] == "vast"
    assert state("192.168.50.156,10.0.0.5", "10.0.0.5")["state"] == "vast"
    assert state("10.0.0.5", "192.168.50.156")["state"] == "anders"
    for frm in ("*", "192.168.10.*", "192.168.50.0/24", "192.168.50.156,*", "dashboard.lan", "!10.0.0.1,192.168.50.156"):
        st = state(frm, frm.split(",")[-1])
        assert st["state"] == "los" and "geen los IP-adres" in st["text"], (frm, st)
    st = state("10.0.0.5", None)
    assert st["state"] == "anders" and "geen geldig IP" in st["text"]


class PinServer(asyncssh.SSHServer):
    """Leest authorized_keys bij elke verbinding opnieuw, en asyncssh past from= toe zoals sshd."""

    def __init__(self, home):
        self.home = home

    def connection_made(self, conn):
        self.conn = conn

    def begin_auth(self, username):
        self.conn.set_authorized_keys(os.path.join(self.home, ".ssh", "authorized_keys"))
        return True


@pytest.fixture
async def pin_sshd(tmp_path):
    home = tmp_path / "root"
    (home / ".ssh").mkdir(parents=True)
    key = asyncssh.generate_private_key("ssh-ed25519", comment="homepage-test")
    ak = home / ".ssh" / "authorized_keys"
    ak.write_text("ssh-ed25519 AAAAandere jonas@pc\n" + key.export_public_key().decode())
    state = {"client": "127.0.0.1"}

    async def handle(process):
        # Zoals sshd: een shell met HOME en SSH_CLIENT van de verbinding.
        env = {"HOME": str(home), "PATH": os.environ["PATH"], "SSH_CLIENT": f"{state['client']} 40000 22"}
        p = await asyncio.create_subprocess_shell(process.command, env=env, stdin=asyncio.subprocess.PIPE,
                                                  stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)

        async def feed():
            try:
                while data := await process.stdin.read(65536):
                    p.stdin.write(data.encode())
                    await p.stdin.drain()
            finally:
                p.stdin.close()

        t = asyncio.create_task(feed())
        out, err = await asyncio.gather(p.stdout.read(), p.stderr.read())
        await p.wait()
        t.cancel()
        process.stdout.write(out.decode())
        process.stderr.write(err.decode())
        process.exit(p.returncode)

    host_key = asyncssh.generate_private_key("ssh-ed25519")
    server = await asyncssh.create_server(lambda: PinServer(str(home)), "127.0.0.1", 0, server_host_keys=[host_key],
                                          process_factory=handle)
    port = server.sockets[0].getsockname()[1]
    yield {"port": port, "host_key": host_key, "key": key, "ak": ak, "state": state}
    server.close()
    await server.wait_closed()


async def _pin_host(authed, pin_sshd) -> int:
    r = await authed.post("/api/ssh/keys", json={"name": "test", "private_key": pin_sshd["key"].export_private_key().decode()})
    kid = r.json()["id"]
    r = await authed.post("/api/ssh/hosts", json={"name": "pve50", "host": "127.0.0.1", "port": pin_sshd["port"],
                                                  "username": "root", "key_id": kid})
    hid = r.json()["id"]
    agen, db = await _db()
    h = await db.get(SshHost, hid)
    h.host_key = pin_sshd["host_key"].export_public_key().decode()
    await db.commit()
    await agen.aclose()
    return hid


async def test_sleutel_vastzetten_en_losmaken(authed, pin_sshd):
    hid = await _pin_host(authed, pin_sshd)
    r = await authed.post("/api/ssh/pin/check")
    assert r.status_code == 200, r.text
    assert r.json()["hosts"][str(hid)]["state"] == "los", r.json()

    r = await authed.post("/api/ssh/pin", json={"host_ids": [hid]})
    assert r.status_code == 200, r.text
    res = r.json()["results"][str(hid)]
    assert res["state"] == "vast" and res["changed"] == 1, res
    text = pin_sshd["ak"].read_text()
    assert 'from="127.0.0.1" ssh-ed25519' in text and text.startswith("ssh-ed25519 AAAAandere jonas@pc\n")
    assert (pin_sshd["ak"].parent / "authorized_keys.homepage-bak").exists()
    # Het dashboard kan er nog in (de controle na het vastzetten deed dat al; hier nog eens via de status).
    assert (await authed.post("/api/ssh/pin/check")).json()["hosts"][str(hid)]["state"] == "vast"

    r = await authed.post("/api/ssh/pin", json={"host_ids": [hid], "pin": False})
    assert r.json()["results"][str(hid)]["state"] == "los"
    assert "from=" not in pin_sshd["ak"].read_text()


async def test_vastzetten_zet_terug_als_het_dashboard_er_niet_meer_in_kan(authed, pin_sshd):
    hid = await _pin_host(authed, pin_sshd)
    before = pin_sshd["ak"].read_text()
    # De machine meldt een ander afzender-IP dan waarmee de verbinding echt binnenkomt.
    pin_sshd["state"]["client"] = "10.9.9.9"
    r = await authed.post("/api/ssh/pin", json={"host_ids": [hid]})
    res = r.json()["results"][str(hid)]
    assert res["error"].startswith("Teruggezet"), res
    assert pin_sshd["ak"].read_text() == before


@pytest.mark.parametrize("sender", ["*", "127.0.0.0/8", "127.0.0.1,*", '127.0.0.1",command="touch${{IFS}}{pwnd}',
                                    "dashboard.lan"])
async def test_vastzetten_weigert_een_ip_dat_geen_ip_is(authed, pin_sshd, sender):
    """Een overgenomen machine meldt een patroon, een netwerk of een eigen optie als afzender: niet vastzetten, en
    niets in authorized_keys veranderen."""
    hid = await _pin_host(authed, pin_sshd)
    before = pin_sshd["ak"].read_text()
    pwnd = pin_sshd["ak"].parent.parent / "gepwnd"
    pin_sshd["state"]["client"] = sender.format(pwnd=pwnd)
    r = await authed.post("/api/ssh/pin", json={"host_ids": [hid]})
    assert r.status_code == 200, r.text
    res = r.json()["results"][str(hid)]
    assert res["error"] == "De machine gaf geen geldig IP door (SSH_CLIENT): niet vastgezet", res
    assert res["state"] != "vast" and not res.get("changed")
    assert pin_sshd["ak"].read_text() == before
    assert not pwnd.exists()
    # Ook niet bewaard als IP van het dashboard, voor de from= van de andere machines.
    agen, db = await _db()
    assert await ssh_pin.seen_ips(db) == set()
    assert (await db.get(AppState, ssh_pin.STATE_KEY)).value["hosts"][str(hid)].get("ip") is None
    await agen.aclose()


async def test_vastzetten_met_het_eigen_ip_van_de_container(authed, pin_sshd, monkeypatch):
    """Alleen de eigen IP's van de container (netwerkkaarten en syslog_target): wat andere machines meldden (10.0.0.7)
    komt er niet meer in (ronde 3, Veiligheid)."""
    from app.config import get_settings
    from app.monitoring import upgrade
    monkeypatch.setattr(get_settings(), "syslog_target", "192.168.50.156")
    # De test-sshd draait op loopback: hier is 127.0.0.1 "een eigen IP" van de container.
    monkeypatch.setattr(upgrade, "me", lambda: upgrade.Me(frozenset({"127.0.0.1", "192.168.50.156"}), frozenset(), "hp"))
    hid = await _pin_host(authed, pin_sshd)
    agen, db = await _db()
    # Wat een machine vroeger (voor deze controle) als afzender meldde, en een andere machine die 10.0.0.7 zag.
    db.add(AppState(key=ssh_pin.STATE_KEY, value={"hosts": {"998": {"state": "los", "ip": '*",command="sh'},
                                                            "999": {"state": "vast", "ip": "10.0.0.7"}}}))
    await db.commit()
    assert await ssh_pin.seen_ips(db) == {"10.0.0.7"}
    await agen.aclose()

    r = await authed.post("/api/ssh/pin", json={"host_ids": [hid]})
    res = r.json()["results"][str(hid)]
    assert res["state"] == "vast" and res["changed"] == 1, res
    text = pin_sshd["ak"].read_text()
    assert f'from="127.0.0.1,192.168.50.156" {pin_sshd["key"].export_public_key().decode()}' in text, text

    # Een syslog_target dat geen IP is (bv. een naam), komt er niet in.
    monkeypatch.setattr(get_settings(), "syslog_target", "homepage.lan")
    monkeypatch.setattr(upgrade, "me", lambda: upgrade.Me(frozenset({"127.0.0.1"}), frozenset(), "hp"))
    assert ssh_pin._pin_ips("127.0.0.1", {"10.0.0.7"}) == "127.0.0.1"


async def test_vastzetten_vraagt_herbevestiging_en_mag_niet_van_buitenaf(authed, pin_sshd):
    hid = await _pin_host(authed, pin_sshd)
    r = await authed.post("/api/ssh/pin", json={"host_ids": [hid]}, headers=CF)
    assert r.json()["detail"] == "buiten:terminal"
    await _stale(authed)
    r = await authed.post("/api/ssh/pin", json={"host_ids": [hid]})
    assert r.json()["detail"] == "reauth_required"


# --- poortlijst ----------------------------------------------------------------------------------------------

async def test_poortlijst(authed, monkeypatch):
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "syslog_target", "192.168.50.156")
    monkeypatch.setattr(get_settings(), "npm_ip", "192.168.40.245")
    monkeypatch.setattr(ports, "nameservers", lambda: ["192.168.40.1"])

    async def fake_resolve(names):
        known = {"plex.example.com": ["192.168.40.245"], "pve50.lan": ["192.168.40.50"]}
        return {n: known.get(n, [n] if n[0].isdigit() else []) for n in names}
    monkeypatch.setattr(ports, "resolve", fake_resolve)

    page = (await authed.post("/api/pages", json={"name": "P"})).json()["id"]
    g = (await authed.post("/api/groups", json={"page_id": page, "name": "G"})).json()["id"]
    await authed.post("/api/services", json={"group_id": g, "name": "Plex", "url": "https://plex.example.com",
                                             "type": "link", "check": {"type": "http", "interval": 60}})
    await authed.post("/api/services", json={"group_id": g, "name": "pve50", "url": "https://192.168.40.50:8006",
                                             "type": "proxmox", "check": {"type": "ping", "interval": 60}})
    await authed.post("/api/services", json={"group_id": g, "name": "nas", "url": "http://nas.onbekend",
                                             "type": "link", "check": {"type": "tcp", "interval": 60}})
    await authed.post("/api/ssh/hosts", json={"name": "pve50", "host": "pve50.lan", "port": 22, "username": "root"})
    await authed.post("/api/ssh/hosts", json={"name": "ct", "host": "192.168.50.20", "port": 2222, "username": "root"})

    r = (await authed.get("/api/network/ports")).json()
    rows = {x["ip"]: x for x in r["rows"]}
    assert rows["192.168.40.50"]["ports"] == ["ping", "22/tcp", "8006/tcp"]
    assert rows["192.168.40.50"]["scope"] == "ander netwerk" and rows["192.168.40.50"]["names"] == ["pve50.lan"]
    assert rows["192.168.40.245"]["ports"] == ["443/tcp"] and "Plex (check)" in rows["192.168.40.245"]["used_by"]
    assert rows["192.168.50.20"]["scope"] == "zelfde netwerk"
    assert rows["192.168.40.1"]["ports"] == ["53/udp"]
    assert r["unresolved"] == [{"name": "nas.onbekend", "used_by": ["nas (check)"]}]
    assert r["opnsense"] == {"hosts": ["192.168.40.1", "192.168.40.50", "192.168.40.245"], "tcp": [22, 443, 8006],
                             "udp": [53], "ping": True}
    assert r["inbound"][0]["from"] == "192.168.40.245"


# --- veiligheidscheck ----------------------------------------------------------------------------------------

async def test_veiligheidscheck(authed, monkeypatch):
    def handler(req: httpx.Request):
        if req.url.path == "/api2/json/access/permissions":
            if "doe@pve" in req.headers["authorization"]:
                return httpx.Response(200, json={"data": {"/vms": {"VM.PowerMgmt": 1, "VM.Snapshot": 1}}})
            return httpx.Response(200, json={"data": {"/": {"Sys.Audit": 1, "VM.Audit": 1, "VM.PowerMgmt": 1}}})
        return httpx.Response(404)
    monkeypatch.setattr(integrations_router, "clients", HttpClients(httpx.MockTransport(handler)))

    page = (await authed.post("/api/pages", json={"name": "P"})).json()["id"]
    g = (await authed.post("/api/groups", json={"page_id": page, "name": "G"})).json()["id"]
    sid = (await authed.post("/api/services", json={"group_id": g, "name": "pve", "url": "https://192.168.40.50:8006",
                                                    "type": "proxmox", "secrets": {"username": "lees@pve!d", "password": "a"}})).json()["id"]
    r = (await authed.get("/api/security/check")).json()
    c = {x["key"]: x for x in r["checks"]}
    assert set(c) == {"2fa", "secret", "offsite", "sessions", "outside", "access", "sshpin", "tokens"}
    assert c["2fa"]["level"] == "ok" and c["outside"]["level"] == "ok"
    assert c["secret"]["level"] == "warn" and c["secret"]["fix"] == {"action": "secret_saved"}
    assert c["access"]["level"] == "info"
    assert c["tokens"]["level"] == "warn" and "één token voor alles" in c["tokens"]["items"][0]["text"]

    # Met een actietoken: het leestoken mag nog VM.PowerMgmt → nog altijd oranje, met een andere uitleg.
    r = await authed.patch(f"/api/services/{sid}", json={"group_id": g, "name": "pve", "url": "https://192.168.40.50:8006",
                                                         "type": "proxmox", "secrets": {"action_username": "doe@pve!a",
                                                                                        "action_password": "b"}})
    assert r.status_code == 200, r.text
    c = {x["key"]: x for x in (await authed.get("/api/security/check")).json()["checks"]}
    assert "het leestoken mag ook VM.PowerMgmt" in c["tokens"]["items"][0]["text"]

    # secret.key bevestigd, een bezoek van buitenaf zonder slot, de terminal altijd aan.
    assert (await authed.post("/api/security/secret-key-saved")).status_code == 200
    await authed.get("/api/outside", headers=CF)
    await authed.put("/api/outside/features/terminal", json={"mode": "aan"})
    c = {x["key"]: x for x in (await authed.get("/api/security/check")).json()["checks"]}
    assert c["secret"]["level"] == "ok"
    assert c["access"]["level"] == "warn"
    assert c["outside"]["level"] == "warn" and "terminal" in c["outside"]["text"]
