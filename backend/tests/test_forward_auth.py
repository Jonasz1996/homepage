"""Aanmelden via forward-auth van Authentik in NPM, ook thuis (testronde 30/11)."""

from sqlalchemy import select

from app.models import AuditLog, Notification, Session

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
    out = await _setup(authed, users={"jonas": "jonas"}, groups={"homepage-kijkers": "kijkers", "homepage-admins": "jonas"})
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
    # Ronde 4 nr. 1: de kijker komt echt binnen (vroeger "2FA vereist" op alles), zonder het scherm voor een nieuw
    # wachtwoord, en ziet zijn eigen sessies.
    assert st["mfa_ok"] is True and st["user"]["nieuw_wachtwoord"] is False
    assert (await authed.get("/api/layout")).status_code == 200
    assert (await authed.get("/api/overzicht", params={"delen": "status"})).status_code == 200
    sessions = (await authed.get("/api/auth/sessions")).json()
    assert [s["via_group"] for s in sessions if s["current"]] == ["homepage-kijkers"]
    assert (await authed.get("/api/apis")).status_code == 403
    authed.cookies.clear()
    # Een gekoppelde naam gaat voor de groep.
    r = await authed.post("/api/auth/forward", headers={**h, USER: "jonas", "X-authentik-groups": "homepage-kijkers"})
    assert r.json()["username"] == "jonas"


async def test_sessies_tonen_de_methode(authed):
    """Ronde 1 nr. 6: ⚿ → sessies zegt hoe elke sessie aanmeldde."""
    secret = (await _setup(authed, users={"jonas": "jonas"}))["secret"]
    assert {s["method"] for s in (await authed.get("/api/auth/sessions")).json()} == {"wachtwoord"}
    authed.cookies.clear()
    r = await authed.post("/api/auth/forward", headers={USER: "jonas", "X-Homepage-Forward-Secret": secret})
    assert r.status_code == 200
    got = {s["method"] for s in (await authed.get("/api/auth/sessions")).json() if s["current"]}
    assert got == {"forward"}


async def test_afmelden_ook_bij_authentik(authed, monkeypatch):
    """Ronde 1 nr. 5: wie via Authentik binnenkwam, krijgt bij afmelden het afmeldadres van Authentik mee."""
    from app.routers import oidc as oidc_router

    secret = (await _setup(authed, users={"jonas": "jonas"}))["secret"]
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


async def test_groep_weg_sessies_weg(authed):
    """Ronde 3 nr. 1: haal je een groep weg (of wijst hij naar een ander account), dan zijn de sessies die via die
    groep binnenkwamen meteen ingetrokken. Andere sessies blijven."""
    import pyotp

    from .conftest import PASSWORD

    assert (await authed.post("/api/users", json={"username": "kijkers"})).status_code == 201
    secret = (await _setup(authed, users={"jonas": "jonas"}, groups={"Homepage-Kijkers": "kijkers"}))["secret"]
    h = {"X-Homepage-Forward-Secret": secret}
    authed.cookies.clear()
    assert (await authed.post("/api/auth/forward", headers={**h, USER: "gast", "X-authentik-groups": "homepage-kijkers"})
            ).json()["username"] == "kijkers"
    viewer = authed.cookies.get("hp_session")
    authed.cookies.clear()
    assert (await authed.post("/api/auth/forward", headers={**h, USER: "jonas"})).json()["username"] == "jonas"
    own = authed.cookies.get("hp_session")
    rows = (await authed.get("/api/auth/sessions")).json()
    assert next(s for s in rows if s["current"])["via_group"] is None

    # Opnieuw met wachtwoord en 2FA (instellingen vragen een verse 2FA) en de groep anders hoofdletters: blijft.
    authed.cookies.clear()
    r = await authed.post("/api/auth/login", json={"username": "jonas", "password": PASSWORD,
                                                   "code": pyotp.TOTP(authed.totp_secret).now()})
    assert r.status_code == 200
    r = await authed.put("/api/auth/forward/settings", json={"enabled": True, "groups": {"homepage-kijkers": "kijkers"}})
    assert r.status_code == 200 and "sessions_revoked" not in r.json()
    # Weg: de kijker is afgemeld, jonas (zonder groep) niet.
    r = await authed.put("/api/auth/forward/settings", json={"enabled": True, "groups": {}})
    assert r.json()["sessions_revoked"] == 1
    agen, db = await _db()
    left = (await db.execute(select(Session))).scalars().all()
    assert left and all(s.via_group is None for s in left)
    log = (await db.execute(select(AuditLog).where(AuditLog.action == "forward_auth_settings")
                            .order_by(AuditLog.id.desc()))).scalars().first()
    assert log.detail["sessions_revoked"] == 1
    await agen.aclose()
    authed.cookies.set("hp_session", viewer)
    assert (await authed.get("/api/auth/state")).json()["user"] is None
    authed.cookies.set("hp_session", own)
    assert (await authed.get("/api/auth/state")).json()["user"]["username"] == "jonas"



async def test_kijker_met_wachtwoord_zonder_2fa(authed):
    """Ronde 4 nr. 1: alleen via Authentik mag een kijker zonder 2FA in het dashboard. Met het tijdelijke wachtwoord
    moet hij eerst een eigen wachtwoord en 2FA instellen, zoals altijd."""
    pw = (await authed.post("/api/users", json={"username": "kijkers"})).json()["password"]
    authed.cookies.clear()
    r = await authed.post("/api/auth/login", json={"username": "kijkers", "password": pw})
    assert r.status_code == 200 and r.json()["mfa_ok"] is False
    st = (await authed.get("/api/auth/state")).json()
    assert st["mfa_ok"] is False and st["user"]["nieuw_wachtwoord"] is True
    assert (await authed.get("/api/layout")).status_code == 401


async def test_eerste_login_via_groep_geeft_melding(authed):
    """Ronde 4 nr. 3: de eerste keer dat iemand via een groep binnenkomt (per groep en naam bij Authentik), een
    melding met naam, groep en IP. De tweede keer niet meer; een andere naam in dezelfde groep wel."""
    assert (await authed.post("/api/users", json={"username": "kijkers"})).status_code == 201
    secret = (await _setup(authed, groups={"homepage-kijkers": "kijkers"}, users={"akadmin": "jonas"}))["secret"]
    h = {"X-Homepage-Forward-Secret": secret}

    async def login(name, groups="homepage-kijkers"):
        authed.cookies.clear()
        r = await authed.post("/api/auth/forward", headers={**h, USER: name, "X-authentik-groups": groups})
        assert r.status_code == 200, r.text

    async def meldingen():
        agen, db = await _db()
        rows = (await db.execute(select(Notification).where(Notification.title == "Eerste login via een groep"))
                ).scalars().all()
        await agen.aclose()
        return [n.body for n in rows]

    await login("gast")
    first = await meldingen()
    assert len(first) == 1 and "gast" in first[0] and "homepage-kijkers" in first[0] and "kijkers" in first[0]
    await login("Gast")  # zelfde naam, andere hoofdletters
    assert len(await meldingen()) == 1
    await login("bezoeker")
    assert len(await meldingen()) == 2
    await login("akadmin", groups="")  # een gekoppelde naam, geen groep: geen melding
    assert len(await meldingen()) == 2


async def test_groep_logins_lijst_en_vergeten(authed):
    """Ronde 5 nr. 3: ⚿ → authentik toont wie via een groep binnenkwam; vergeten = de volgende keer weer een melding."""
    import pyotp

    from .conftest import PASSWORD

    assert (await authed.post("/api/users", json={"username": "kijkers"})).status_code == 201
    secret = (await _setup(authed, groups={"homepage-kijkers": "kijkers"}))["secret"]
    h = {"X-Homepage-Forward-Secret": secret}
    for name in ("gast", "bezoeker"):
        authed.cookies.clear()
        r = await authed.post("/api/auth/forward", headers={**h, USER: name, "X-authentik-groups": "homepage-kijkers"})
        assert r.status_code == 200
    # Als kijker: niet te zien.
    assert (await authed.get("/api/auth/groep-logins")).status_code == 403
    authed.cookies.clear()
    r = await authed.post("/api/auth/login", json={"username": "jonas", "password": PASSWORD,
                                                   "code": pyotp.TOTP(authed.totp_secret).now()})
    assert r.status_code == 200
    rows = (await authed.get("/api/auth/groep-logins")).json()
    assert [(x["name"], x["group"], x["user"], x["via"]) for x in rows] == [
        ("bezoeker", "homepage-kijkers", "kijkers", "via NPM"), ("gast", "homepage-kijkers", "kijkers", "via NPM")]
    assert rows[0]["ip"] and rows[0]["at"]

    assert (await authed.delete("/api/auth/groep-logins", params={"key": "bestaat|niet"})).status_code == 404
    r = await authed.delete("/api/auth/groep-logins", params={"key": rows[1]["key"]})
    assert r.json() == {"vergeten": 1}
    assert [x["name"] for x in (await authed.get("/api/auth/groep-logins")).json()] == ["bezoeker"]

    async def meldingen():
        agen, db = await _db()
        n = len((await db.execute(select(Notification).where(Notification.title == "Eerste login via een groep"))
                 ).scalars().all())
        await agen.aclose()
        return n
    before = await meldingen()
    own = authed.cookies.get("hp_session")
    authed.cookies.clear()
    await authed.post("/api/auth/forward", headers={**h, USER: "gast", "X-authentik-groups": "homepage-kijkers"})
    assert await meldingen() == before + 1  # vergeten: weer een melding
    authed.cookies.set("hp_session", own)
    assert (await authed.delete("/api/auth/groep-logins")).json() == {"vergeten": 2}
    assert (await authed.get("/api/auth/groep-logins")).json() == []


async def test_sessieduur_via_groep(authed):
    """Ronde 6 nr. 2: een sessie via een groep kan korter gelden dan een gewone, en glijdt dan niet mee. Korter maken
    geldt ook voor wie al binnen is."""
    from datetime import datetime, timedelta, timezone

    assert (await authed.post("/api/users", json={"username": "kijkers"})).status_code == 201
    secret = (await _setup(authed, groups={"homepage-kijkers": "kijkers"}))["secret"]
    h = {"X-Homepage-Forward-Secret": secret, USER: "gast", "X-authentik-groups": "homepage-kijkers"}
    r = (await authed.get("/api/auth/groep-sessie")).json()
    assert r["dagen"] is None and r["standaard"] >= 1
    own = authed.cookies.get("hp_session")

    # Al binnen via de groep, met de gewone duur.
    authed.cookies.clear()
    assert (await authed.post("/api/auth/forward", headers=h)).status_code == 200
    before = authed.cookies.get("hp_session")
    authed.cookies.set("hp_session", own)
    assert (await authed.put("/api/auth/groep-sessie", json={"dagen": 0})).status_code == 422
    r = (await authed.put("/api/auth/groep-sessie", json={"dagen": 1})).json()
    assert r["dagen"] == 1 and r["ingekort"] == 1

    authed.cookies.clear()
    assert (await authed.post("/api/auth/forward", headers=h)).status_code == 200
    agen, db = await _db()
    rows = (await db.execute(select(Session).where(Session.via_group.is_not(None)))).scalars().all()
    now = datetime.now(timezone.utc)
    for s in rows:
        left = s.expires_at.replace(tzinfo=s.expires_at.tzinfo or timezone.utc) - now
        assert timedelta(hours=23) < left <= timedelta(days=1)
    mine = (await db.execute(select(Session).where(Session.via_group.is_(None)))).scalars().all()
    assert mine and all(s.expires_at.replace(tzinfo=s.expires_at.tzinfo or timezone.utc) - now > timedelta(days=2)
                        for s in mine)
    # Na 20 uur glijdt ze niet: een gewone sessie zou nu verlengd worden.
    for s in rows:
        s.expires_at = now + timedelta(hours=4)
    await db.commit()
    await agen.aclose()
    assert (await authed.get("/api/layout")).status_code == 200
    agen, db = await _db()
    for s in (await db.execute(select(Session).where(Session.via_group.is_not(None)))).scalars():
        assert s.expires_at.replace(tzinfo=s.expires_at.tzinfo or timezone.utc) - now < timedelta(hours=5)
    await agen.aclose()
    assert before  # de eerste sessie bestond
    # Als kijker niet te veranderen.
    assert (await authed.put("/api/auth/groep-sessie", json={"dagen": 30})).status_code == 403
