"""Verbeterplan ronde 3, stap 4: een alleen-lezen account voor huisgenoten."""

import pyotp
from httpx import ASGITransport, AsyncClient

from app import viewer
from app.main import app

from .conftest import H
from .test_integrations import _group, _svc


async def _kijker(authed) -> tuple[AsyncClient, dict]:
    """Een kijker aanmaken en laten inloggen: tijdelijk wachtwoord, eigen wachtwoord, 2FA."""
    r = await authed.post("/api/users", json={"username": "huisgenoot"})
    assert r.status_code == 201, r.text
    info = r.json()
    assert info["role"] == "kijker" and len(info["password"]) == 19
    c = AsyncClient(transport=ASGITransport(app=app), base_url="http://test", headers=H)
    r = await c.post("/api/auth/login", json={"username": "huisgenoot", "password": info["password"]})
    assert r.status_code == 200 and r.json()["nieuw_wachtwoord"] is True, r.text
    assert (await c.post("/api/auth/password/nieuw", json={"new": "een-eigen-wachtwoord"})).status_code == 200
    secret = (await c.get("/api/auth/totp/enroll")).json()["secret"]
    assert (await c.post("/api/auth/totp/enable", json={"code": pyotp.TOTP(secret).now()})).status_code == 200
    return c, info


def test_lijst_van_wat_mag():
    assert viewer.allowed("GET", "/api/layout") and viewer.allowed("GET", "/api/services/12/history")
    assert not viewer.allowed("POST", "/api/layout") and not viewer.allowed("GET", "/api/apis")
    assert viewer.guard_allows("GET", "/") and viewer.guard_allows("POST", "/api/auth/logout")
    assert not viewer.guard_allows("WS", "/api/ssh/ws/1") and not viewer.guard_allows("GET", "/api/auth/audit")
    s = viewer.service({"id": 1, "name": "Plex", "url": "https://plex", "type": "proxmox",
                        "config": {"node": "pve50"}, "notes": "wachtwoord in de kluis", "secret_keys": ["token"],
                        "check": {"type": "http", "url": "http://192.168.40.5", "headers": {"X": "y"}, "paused": True}})
    assert s["config"] == {} and s["secret_keys"] == [] and "notes" not in s
    assert s["check"] == {"type": "http", "paused": True} and s["type"] == "link"


async def test_kijker_ziet_alleen_de_tegels(authed):
    g = await _group(authed)
    sid = await _svc(authed, g, "", "https://plex.example.com", name="Plex")
    c, info = await _kijker(authed)
    try:
        st = (await c.get("/api/auth/state")).json()
        assert st["mfa_ok"] is True and st["user"]["role"] == "kijker"
        lay = (await c.get("/api/layout")).json()
        svc = lay["pages"][0]["groups"][0]["services"][0]
        assert svc["name"] == "Plex" and svc["config"] == {}
        assert (await c.get(f"/api/services/{sid}/history?range=24h")).status_code == 200
        ov = (await c.get("/api/overzicht?delen=status,aandacht,meldingen")).json()
        assert set(ov["delen"]) <= {"status"}
        # Geen acties, instellingen of terminal: ook niet via een route die alleen current_session vraagt.
        for method, path in (("GET", "/api/apis"), ("POST", "/api/pages"), ("GET", "/api/ssh/hosts"),
                             ("GET", "/api/auth/audit"), ("GET", "/api/users"), ("POST", f"/api/services/{sid}/pause"),
                             ("GET", "/api/configs"), ("GET", "/api/notifications")):
            r = await c.request(method, path, json={})
            assert r.status_code == 403, (path, r.status_code)
            assert r.json()["detail"] == viewer.DENIED
        # Zijn eigen sessies en wachtwoord wel.
        assert (await c.get("/api/auth/sessions")).status_code == 200
        # De beheerder ziet het account, en kan het opnieuw instellen of verwijderen.
        users = (await authed.get("/api/users")).json()["users"]
        assert [u["role"] for u in users] == ["admin", "kijker"]
        r = await authed.post(f"/api/users/{info['id']}/reset")
        assert r.status_code == 200 and r.json()["password"] != info["password"]
        assert (await c.get("/api/layout")).status_code == 401  # afgemeld
        assert (await authed.delete(f"/api/users/{users[0]['id']}")).status_code == 409  # de beheerder niet
        assert (await authed.delete(f"/api/users/{info['id']}")).status_code == 200
        assert [u["username"] for u in (await authed.get("/api/users")).json()["users"]] == ["jonas"]
    finally:
        await c.aclose()


async def test_dubbele_naam_en_2fa_check(authed):
    assert (await authed.post("/api/users", json={"username": "JONAS"})).status_code == 409
    assert (await authed.post("/api/users", json={"username": "a b"})).status_code == 422
    assert (await authed.post("/api/users", json={"username": "gast"})).status_code == 201
    # Een uitnodiging die nog open staat, telt niet als account zonder 2FA.
    from app.health import security

    from .test_capacity import _db
    agen, db = await _db()
    r = await security.check_2fa(db)
    assert "gast" not in r["text"]
    await agen.aclose()


async def test_zonder_login_altijd_de_beheerder(authed):
    from app import zonderlogin

    from .test_capacity import _db
    await authed.post("/api/users", json={"username": "gast"})
    agen, db = await _db()
    u = await zonderlogin.home_user(db)
    assert u.username == "jonas"
    await agen.aclose()


def _routes():
    from starlette.routing import Route

    for r in app.router.routes:
        for sub in getattr(getattr(r, "original_router", None), "routes", None) or [r]:
            if isinstance(sub, Route) and sub.path.startswith("/api"):
                yield sub


def test_paden_met_een_staart_tellen_niet():
    """De lijst vergelijkt het hele pad: een nieuwe regel of een achtervoegsel maakt er geen toegelaten pad van."""
    assert viewer.allowed("GET", "/api/layout")
    assert not viewer.allowed("GET", "/api/layout\n") and not viewer.allowed("GET", "/api/layoutx")
    assert not viewer.guard_allows("GET", "/api/healthz\n")


async def test_elke_route_weigert_een_kijker(authed):
    """Alle routes van de API, ook die later bijkomen: een kijker krijgt 403, behalve wat viewer.py toelaat."""
    import re

    c, _ = await _kijker(authed)
    tried = 0
    try:
        for r in _routes():
            path = re.sub(r"\{[^}:]+:path\}", "x/y", r.path)
            path = re.sub(r"\{[^}]+\}", "1", path)
            for method in sorted(r.methods - {"HEAD", "OPTIONS"}):
                if viewer.guard_allows(method, path):
                    continue
                resp = await c.request(method, path, json={})
                assert resp.status_code == 403, (method, r.path, resp.status_code)
                assert resp.json()["detail"] == viewer.DENIED, (method, r.path)
                tried += 1
        assert tried > 200  # de lijst van routes is echt doorlopen
    finally:
        await c.aclose()


async def test_kijker_ziet_alleen_gekozen_paginas(authed):
    """Ronde 7 nr. 3: per kijker de pagina's; de rest (status, geschiedenis, favorieten) volgt. Leeg = alle."""
    from datetime import datetime, timezone

    from app.models import Service, ServiceState

    from .test_capacity import _db

    thuis = (await authed.post("/api/pages", json={"name": "Thuis"})).json()["id"]
    lab = (await authed.post("/api/pages", json={"name": "Lab"})).json()["id"]
    g1 = (await authed.post("/api/groups", json={"page_id": thuis, "name": "Media"})).json()["id"]
    g2 = (await authed.post("/api/groups", json={"page_id": lab, "name": "Servers"})).json()["id"]
    plex = await _svc(authed, g1, "", "https://plex.example.com", name="Plex")
    pve = await _svc(authed, g2, "", "https://pve.example.com", name="PVE")
    agen, db = await _db()
    now = datetime.now(timezone.utc)
    for sid in (plex, pve):
        (await db.get(Service, sid)).check = {"type": "http"}
        db.add(ServiceState(service_id=sid, status="down", since=now, last_check=now,
                            last_error="ConnectError 192.168.40.50", note="geheime notitie"))
    await db.commit()
    await agen.aclose()
    c, info = await _kijker(authed)
    try:
        # Zonder keuze: alles, maar de status zonder foutmelding of notitie.
        assert {p["name"] for p in (await c.get("/api/layout")).json()["pages"]} >= {"Thuis", "Lab"}
        st = (await c.get("/api/overzicht?delen=status")).json()["delen"]["status"]
        assert {str(plex), str(pve)} <= set(st)
        assert st[str(plex)]["status"] == "down" and "last_error" not in st[str(plex)] and "note" not in st[str(plex)]
        # Alleen Thuis.
        assert (await c.put(f"/api/users/{info['id']}/paginas", json={"paginas": [thuis]})).status_code == 403
        assert (await authed.put(f"/api/users/{info['id']}/paginas", json={"paginas": [9999]})).status_code == 422
        r = await authed.put(f"/api/users/{info['id']}/paginas", json={"paginas": [thuis]})
        assert r.status_code == 200 and r.json()["paginas"] == [thuis]
        users = (await authed.get("/api/users")).json()["users"]
        assert [u["paginas"] for u in users if u["id"] == info["id"]] == [[thuis]]
        assert [p["name"] for p in (await c.get("/api/layout")).json()["pages"]] == ["Thuis"]
        st = (await c.get("/api/overzicht?delen=status")).json()["delen"]["status"]
        assert str(plex) in st and str(pve) not in st
        assert (await c.get(f"/api/services/{plex}/history?range=24h")).status_code == 200
        assert (await c.get(f"/api/services/{pve}/history?range=24h")).status_code == 404
        assert (await c.put("/api/favorieten", json={"ids": [pve, plex]})).json()["ids"] == [plex]
        # De beheerder ziet nog alles.
        assert (await authed.get(f"/api/services/{pve}/history?range=24h")).status_code == 200
        # Terug naar alle pagina's.
        r = await authed.put(f"/api/users/{info['id']}/paginas", json={"paginas": []})
        assert r.json()["paginas"] == []
        assert (await c.get(f"/api/services/{pve}/history?range=24h")).status_code == 200
    finally:
        await c.aclose()


async def test_kijker_krijgt_niets_uit_het_zoeken(authed):
    """Ronde 7 nr. 9: /api/search doorzoekt notities, cronjobs, SSH-hosts, configuraties en logregels. Een kijker krijgt
    er niets van: 403, ook met een zoekterm die bestaat. De beheerder vindt het wel."""
    g = await _group(authed)
    sid = await _svc(authed, g, "", "https://plex.example.com", name="Plex")
    assert (await authed.put(f"/api/services/{sid}/notes", json={"notes": "wachtwoord-xyz in de kluis"})).status_code == 200
    r = await authed.get("/api/search?q=wachtwoord-xyz")
    assert r.status_code == 200 and str(sid) in r.text  # de beheerder vindt de notitie
    c, _ = await _kijker(authed)
    try:
        for q in ("plex", "wachtwoord-xyz", "192.168.40.1"):
            r = await c.get(f"/api/search?q={q}")
            assert r.status_code == 403 and r.json()["detail"] == viewer.DENIED, q
        assert not viewer.allowed("GET", "/api/search")
    finally:
        await c.aclose()
