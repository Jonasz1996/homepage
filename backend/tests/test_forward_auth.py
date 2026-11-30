"""Aanmelden via forward-auth van Authentik in NPM, ook thuis (testronde 30/11)."""

from sqlalchemy import select

from app.models import AuditLog, Session

from .test_buitenaf import _db

USER = "X-authentik-username"


async def _setup(authed, **extra):
    r = await authed.put("/api/auth/forward/settings", json={"enabled": True, **extra})
    assert r.status_code == 200, r.text
    return r.json()


async def test_aanmelden_met_geheim(authed):
    out = await _setup(authed, users={"akadmin": "jonas"})
    secret = out["secret"]
    assert f'X-Homepage-Forward-Secret "{secret}"' in out["snippet"] and "$authentik_username" in out["snippet"]
    settings = (await authed.get("/api/auth/forward/settings")).json()
    assert settings["enabled"] and settings["has_secret"] and "secret" not in settings
    assert (await authed.get("/api/auth/oidc")).json()["forward"] is True

    authed.cookies.clear()
    assert (await authed.get("/api/layout")).status_code == 401
    # Zonder geheim (rechtstreeks op het VIP, of een vervalste header): niets.
    r = await authed.post("/api/auth/forward", headers={USER: "jonas"})
    assert r.status_code == 403
    r = await authed.post("/api/auth/forward", headers={USER: "jonas", "X-Homepage-Forward-Secret": "fout"})
    assert r.status_code == 403
    # Met geheim, naam via de koppeling akadmin → jonas.
    r = await authed.post("/api/auth/forward", headers={USER: "akadmin", "X-Homepage-Forward-Secret": secret})
    assert r.status_code == 200, r.text
    assert r.json()["username"] == "jonas"
    assert (await authed.get("/api/layout")).status_code == 200
    # Aangemeld, maar geen verse 2FA: een gevaarlijke actie vraagt nog de eigen code.
    agen, db = await _db()
    rows = (await db.execute(select(AuditLog.action, AuditLog.detail).where(AuditLog.action.in_(("login", "login_failed"))))).all()
    assert ("login", {"method": "forward", "authentik": "akadmin"}) in [(a, d) for a, d in rows]
    assert any(a == "login_failed" and d.get("reason") == "fout geheim" for a, d in rows)
    assert len((await db.execute(select(Session))).scalars().all()) >= 1
    await agen.aclose()


async def test_onbekende_naam_en_nieuw_geheim(authed):
    first = (await _setup(authed))["secret"]
    assert "secret" not in await _setup(authed)  # opnieuw bewaren: het geheim blijft
    second = (await _setup(authed, new_secret=True))["secret"]
    assert second != first
    authed.cookies.clear()
    r = await authed.post("/api/auth/forward", headers={USER: "jonas", "X-Homepage-Forward-Secret": first})
    assert r.status_code == 403  # het oude geheim werkt niet meer
    first = second
    r = await authed.post("/api/auth/forward", headers={USER: "iemand", "X-Homepage-Forward-Secret": first})
    assert r.status_code == 403 and "iemand" in r.json()["detail"]
    r = await authed.post("/api/auth/forward", headers={"X-Homepage-Forward-Secret": first})
    assert r.status_code == 403


async def test_uit_en_onbekend_account(authed):
    r = await authed.put("/api/auth/forward/settings", json={"enabled": True, "users": {"a": "bestaatniet"}})
    assert r.status_code == 422
    r = await authed.put("/api/auth/forward/settings", json={"enabled": False})
    assert r.status_code == 200
    authed.cookies.clear()
    r = await authed.post("/api/auth/forward", headers={USER: "jonas", "X-Homepage-Forward-Secret": "x"})
    assert r.status_code == 404
