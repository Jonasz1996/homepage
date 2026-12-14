"""Inloggen via Authentik standaard van buitenaf, met de eigen login als noodweg (Jonas, 2026-11-29).

Zonder keuze staat aanmelden op "thuis": thuis geen login, van buitenaf wel. Staat Authentik aan, dan zegt
/api/auth/oidc aan het loginscherm dat Authentik de voorkeur heeft (het stuurt je er meteen heen); met je eigen
wachtwoord en 2FA inloggen blijft kunnen, maar geeft een melding."""

from pathlib import Path

import pyotp
from sqlalchemy import select

from app import zonderlogin
from app.health import security
from app.models import AppState, AuditLog, Notification

from .conftest import PASSWORD
from .test_buitenaf import CF, _db
from .test_zonder_login import LAN, WAN, _client


async def _oidc(enabled: bool = True) -> None:
    agen, db = await _db()
    db.add(AppState(key="oidc", value={"enabled": enabled, "issuer": "https://auth.example/application/o/hp/",
                                       "client_id": "homepage", "label": "Authentik"}))
    await db.commit()
    await agen.aclose()


async def _rows(model, *where):
    agen, db = await _db()
    try:
        return list((await db.execute(select(model).where(*where))).scalars())
    finally:
        await agen.aclose()


def test_standaard_aanmelden():
    """Testinstallatie 14/12: een verse installatie meldt standaard aan (met 2FA); een bestaande zonder eigen keuze houdt
    "thuis" via migratie 0040."""
    assert '\nDEFAULT = "uit"\n' in Path(zonderlogin.__file__).read_text()
    mig = next((Path(zonderlogin.__file__).parents[1] / "alembic" / "versions").glob("0040_*.py")).read_text()
    assert "EXISTS (SELECT 1 FROM users)" in mig and "\"thuis\"" in mig


async def test_standaard_buiten_vraagt_login(authed, monkeypatch):
    monkeypatch.setattr(zonderlogin, "DEFAULT", "thuis")
    async with _client(LAN) as c:
        assert (await c.get("/api/layout")).status_code == 200
    async with _client(WAN) as c:
        assert (await c.get("/api/layout")).status_code == 401
        assert (await c.get("/api/auth/state")).json()["mfa_ok"] is False
    assert (await authed.get("/api/outside")).json()["aanmelden"]["mode"] == "thuis"


async def test_loginscherm_kiest_authentik_van_buitenaf(authed, monkeypatch):
    monkeypatch.setattr(zonderlogin, "DEFAULT", "thuis")
    r = (await authed.get("/api/auth/oidc")).json()
    assert r == {"enabled": False, "label": "Authentik", "buiten": False, "voorkeur": False, "plat": False, "forward": False}
    await _oidc()
    assert (await authed.get("/api/auth/oidc")).json()["voorkeur"] is False  # thuis: gewoon de knop
    r = (await authed.get("/api/auth/oidc", headers=CF)).json()
    assert r["enabled"] and r["buiten"] and r["voorkeur"]
    async with _client(WAN) as c:
        assert (await c.get("/api/auth/oidc")).json()["voorkeur"] is True


async def test_authentik_uit_dan_geen_voorkeur(authed):
    await _oidc(enabled=False)
    r = (await authed.get("/api/auth/oidc", headers=CF)).json()
    assert r["buiten"] is True and r["voorkeur"] is False


async def _login(c, headers=None):
    r = await c.post("/api/auth/login", headers=headers or {},
                     json={"username": "jonas", "password": PASSWORD, "code": pyotp.TOTP(c.totp_secret).now()})
    assert r.status_code == 200 and r.json()["ok"], r.text


async def test_noodweg_van_buitenaf_geeft_melding(authed):
    await _oidc()
    authed.cookies.clear()
    await _login(authed, CF)
    notes = await _rows(Notification, Notification.title == "Ingelogd via de noodweg")
    assert len(notes) == 1 and notes[0].level == "warn"
    assert (await _rows(AuditLog, AuditLog.action == "login"))[-1].detail.get("noodweg") is True


async def test_thuis_met_authentik_geen_noodweg(authed):
    await _oidc()
    authed.cookies.clear()
    await _login(authed)
    assert not await _rows(Notification, Notification.title == "Ingelogd via de noodweg")
    assert "noodweg" not in ((await _rows(AuditLog, AuditLog.action == "login"))[-1].detail or {})


async def test_zonder_authentik_geen_noodweg_melding(authed):
    await _login(authed, CF)
    assert not await _rows(Notification, Notification.title == "Ingelogd via de noodweg")


async def test_veiligheidscheck_thuis(authed, monkeypatch):
    monkeypatch.setattr(zonderlogin, "DEFAULT", "thuis")
    agen, db = await _db()
    try:
        r = await security.check_2fa(db)
        assert r["level"] == "info" and "Authentik" in r["text"] and r["fix"]["tab"] == "sso"
    finally:
        await agen.aclose()
    await _oidc()
    agen, db = await _db()
    try:
        r = await security.check_2fa(db)
        assert r["level"] == "ok" and "noodweg" in r["text"]
    finally:
        await agen.aclose()


async def test_altijd_aanmelden_dan_ook_thuis_authentik(authed):
    """Testronde 30/11: ook op het LAN aanmelden. Staat aanmelden op "altijd" (uit), dan is Authentik ook thuis de
    gewone weg."""
    await _oidc()
    assert (await authed.get("/api/auth/oidc")).json()["voorkeur"] is True
