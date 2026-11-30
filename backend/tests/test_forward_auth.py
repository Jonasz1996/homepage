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


async def test_groep_wordt_kijker(authed):
    """Ronde 1 nr. 4: een onbekende naam in een gekoppelde groep van Authentik meldt aan op dat account."""
    assert (await authed.post("/api/users", json={"username": "kijkers"})).status_code == 201
    r = await authed.put("/api/auth/forward/settings", json={"enabled": True, "groups": {"bestaatniet": "niemand"}})
    assert r.status_code == 422 and "niemand" in r.json()["detail"]
    out = await _setup(authed, groups={"homepage-kijkers": "kijkers", "homepage-admins": "jonas"})
    secret = out["secret"]
    assert "X-authentik-groups $authentik_groups" in out["snippet"]
    assert (await authed.get("/api/auth/forward/settings")).json()["groups"]["homepage-kijkers"] == "kijkers"
    authed.cookies.clear()
    h = {"X-Homepage-Forward-Secret": secret}
    # Onbekende naam zonder gekoppelde groep: niets.
    r = await authed.post("/api/auth/forward", headers={**h, USER: "gast", "X-authentik-groups": "iets|anders"})
    assert r.status_code == 403
    # In de kijkersgroep: aangemeld als kijker, ook zonder 2FA op dat account (een kijker kan niets gevaarlijks).
    r = await authed.post("/api/auth/forward", headers={**h, USER: "gast", "X-authentik-groups": "Gebruikers|homepage-kijkers"})
    assert r.status_code == 200 and r.json()["username"] == "kijkers", r.text
    st = (await authed.get("/api/auth/state")).json()
    assert st["user"]["role"] == "kijker"
    assert (await authed.get("/api/apis")).status_code == 403
    authed.cookies.clear()
    # Een bekende naam gaat voor de groep.
    r = await authed.post("/api/auth/forward", headers={**h, USER: "jonas", "X-authentik-groups": "homepage-kijkers"})
    assert r.json()["username"] == "jonas"


async def test_sessies_tonen_de_methode(authed):
    """Ronde 1 nr. 6: ⚿ → sessies zegt hoe elke sessie aanmeldde."""
    secret = (await _setup(authed))["secret"]
    assert {s["method"] for s in (await authed.get("/api/auth/sessions")).json()} == {"wachtwoord"}
    authed.cookies.clear()
    r = await authed.post("/api/auth/forward", headers={USER: "jonas", "X-Homepage-Forward-Secret": secret})
    assert r.status_code == 200
    got = {s["method"] for s in (await authed.get("/api/auth/sessions")).json() if s["current"]}
    assert got == {"forward"}


async def test_afmelden_ook_bij_authentik(authed, monkeypatch):
    """Ronde 1 nr. 5: wie via Authentik binnenkwam, krijgt bij afmelden het afmeldadres van Authentik mee."""
    from app.routers import oidc as oidc_router

    secret = (await _setup(authed))["secret"]
    # Met wachtwoord: niets.
    r = await authed.post("/api/auth/logout")
    assert r.status_code == 200 and "authentik_logout" not in r.json()
    # Via forward-auth: de outpost op dezelfde host.
    authed.cookies.clear()
    r = await authed.post("/api/auth/forward", headers={USER: "jonas", "X-Homepage-Forward-Secret": secret})
    assert r.status_code == 200
    r = await authed.post("/api/auth/logout")
    assert r.json()["authentik_logout"] == "/outpost.goauthentik.io/sign_out"
    # Via OIDC: het end_session_endpoint uit de discovery; lukt die niet, gewoon afmelden.
    agen, db = await _db()
    monkeypatch.setattr(oidc_router, "_settings", lambda db: _async({"enabled": True, "issuer": "https://auth", "client_id": "x"}))
    monkeypatch.setattr(oidc_router, "discovery", lambda c, i: _async({"end_session_endpoint": "https://auth/end-session/"}))
    assert await oidc_router.authentik_logout(db, "authentik") == "https://auth/end-session/"
    monkeypatch.setattr(oidc_router, "discovery", lambda c, i: _async({"end_session_endpoint": "javascript:alert(1)"}))
    assert await oidc_router.authentik_logout(db, "authentik") is None
    assert await oidc_router.authentik_logout(db, "wachtwoord") is None
    await agen.aclose()


async def _async(v):
    return v
