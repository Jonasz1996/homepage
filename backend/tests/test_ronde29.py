"""Ronde 29 (BACKLOG.md): ontkoppelen dat echt ontkoppelt, en API-tokens die je kunt beperken, vernieuwen en afremmen."""

from datetime import datetime, timedelta, timezone

import pyotp
from sqlalchemy import select

from app.models import Session, User

from .test_buitenaf import _db
from .test_later_oidc import SETTINGS, _link, provider  # noqa: F401 (fixture)


# --- nr. 1: Authentik ontkoppelen meldt die sessies af ---------------------------------------------------------------

async def _sessie(sid: str, method: str, group: str | None = None) -> None:
    agen, db = await _db()
    jonas = (await db.execute(select(User).where(User.username == "jonas"))).scalar_one()
    now = datetime.now(timezone.utc)
    db.add(Session(id=sid, user_id=jonas.id, mfa_ok=True, created_at=now, auth_at=now,
                   expires_at=now + timedelta(hours=8), method=method, via_group=group))
    await db.commit()
    await agen.aclose()


async def _ids() -> set[str]:
    agen, db = await _db()
    try:
        return set((await db.execute(select(Session.id))).scalars())
    finally:
        await agen.aclose()


async def test_ontkoppelen_meldt_authentik_sessies_af(authed, provider):  # noqa: F811
    await authed.put("/api/auth/oidc/settings", json=SETTINGS)
    await _link(authed, provider)
    await _sessie("via-authentik-gsm", "authentik")
    await _sessie("via-groep", "authentik", group="kijkers")  # hoort bij de groep, niet bij de koppeling
    await _sessie("met-wachtwoord", "password")
    voor = await _ids()
    r = await authed.post("/api/auth/reauth", json={"code": pyotp.TOTP(authed.totp_secret).now()})
    assert r.status_code == 200, r.text
    assert (await authed.delete("/api/auth/oidc/link")).status_code == 200
    na = await _ids()
    assert voor - na == {"via-authentik-gsm"}
    assert {"via-groep", "met-wachtwoord"} <= na
    assert (await authed.get("/api/auth/state")).json()["user"]  # je eigen sessie blijft


# --- nr. 2: een token beperkt tot pagina's -----------------------------------------------------------------------------

async def _twee_paginas(authed) -> tuple[int, int, int, int]:
    """Twee pagina's met elk een tegel: (pagina A, tegel A, pagina B, tegel B)."""
    out = []
    for name in ("A", "B"):
        page = (await authed.post("/api/pages", json={"name": name})).json()["id"]
        g = (await authed.post("/api/groups", json={"page_id": page, "name": "G"})).json()["id"]
        r = await authed.post("/api/services", json={"group_id": g, "name": f"t{name}", "url": f"https://{name}.lan",
                                                     "type": "link"})
        assert r.status_code == 201, r.text
        out += [page, r.json()["id"]]
    return tuple(out)


async def test_token_alleen_eigen_paginas(authed):
    from .test_ronde27 import _bare
    pa, sa, pb, sb = await _twee_paginas(authed)
    r = await authed.post("/api/tokens", json={"name": "gsm", "paginas": [pa]})
    assert r.status_code == 201, r.text
    assert r.json()["paginas"] == [pa]
    h = {"Authorization": f"Bearer {r.json()['token']}"}
    async with _bare() as c:
        pages = (await c.get("/api/layout", headers=h)).json()["pages"]
        assert [p["id"] for p in pages] == [pa]
        st = (await c.get("/api/overzicht?delen=status", headers=h)).json()["delen"]["status"]
        assert str(sb) not in st
        assert (await c.get(f"/api/services/{sa}/history", headers=h)).status_code == 200
        assert (await c.get(f"/api/services/{sb}/history", headers=h)).status_code in (403, 404)
    # Zonder beperking: alles.
    tok = (await authed.post("/api/tokens", json={"name": "alles"})).json()["token"]
    async with _bare() as c:
        pages = (await c.get("/api/layout", headers={"Authorization": f"Bearer {tok}"})).json()["pages"]
        assert {pa, pb} <= {p["id"] for p in pages}


async def test_token_onbekende_pagina(authed):
    r = await authed.post("/api/tokens", json={"name": "x", "paginas": [999999]})
    assert r.status_code == 422 and "999999" in r.json()["detail"]


# --- nr. 3: token vernieuwen ------------------------------------------------------------------------------------------

async def test_token_vernieuwen(authed):
    from .test_later_oidc import _stale
    from .test_ronde27 import _bare
    pa, _sa, _pb, _sb = await _twee_paginas(authed)
    oud = (await authed.post("/api/tokens", json={"name": "ext", "dagen": 30, "paginas": [pa]})).json()
    r = await authed.post(f"/api/tokens/{oud['id']}/vernieuwen")
    assert r.status_code == 200, r.text
    nieuw = r.json()
    assert nieuw["token"] != oud["token"] and nieuw["name"] == "ext" and nieuw["paginas"] == [pa]
    assert nieuw["id"] == oud["id"] and nieuw["last_used_at"] is None
    async with _bare() as c:
        assert (await c.get("/api/layout", headers={"Authorization": f"Bearer {oud['token']}"})).status_code == 401
        assert (await c.get("/api/layout", headers={"Authorization": f"Bearer {nieuw['token']}"})).status_code == 200
    # Een verse 2FA, zoals bij het maken.
    await _stale(authed)
    r = await authed.post(f"/api/tokens/{oud['id']}/vernieuwen")
    assert r.status_code == 403 and r.json()["detail"] == "reauth_required"


# --- nr. 4: token afremmen ---------------------------------------------------------------------------------------------

async def test_token_afremmen_per_token(authed, monkeypatch):
    from app import apitokens

    from .test_ronde27 import _bare
    monkeypatch.setattr(apitokens, "PER_MINUTE", 3)
    monkeypatch.setattr(apitokens, "_minuut", {})
    a = (await authed.post("/api/tokens", json={"name": "a"})).json()["token"]
    b = (await authed.post("/api/tokens", json={"name": "b"})).json()["token"]
    async with _bare() as c:
        codes = [(await c.get("/api/version", headers={"Authorization": f"Bearer {a}"})).status_code for _ in range(4)]
        assert codes == [200, 200, 200, 429]
        r = await c.get("/api/version", headers={"Authorization": f"Bearer {a}"})
        assert r.status_code == 429 and 1 <= int(r.headers["retry-after"]) <= 60
        # Een ander token (ook vanaf hetzelfde IP) en je gewone sessie merken er niets van.
        assert (await c.get("/api/version", headers={"Authorization": f"Bearer {b}"})).status_code == 200
    assert (await authed.get("/api/version")).status_code == 200


# --- nr. 5: ETag op de stand voor scripts -------------------------------------------------------------------------------

async def test_overzicht_etag_voor_tokens(authed):
    from .test_ronde27 import _bare
    tok = (await authed.post("/api/tokens", json={"name": "poll"})).json()["token"]
    h = {"Authorization": f"Bearer {tok}"}
    async with _bare() as c:
        r = await c.get("/api/overzicht?delen=status", headers=h)
        assert r.status_code == 200 and r.json()["delen"] == {"status": {}}
        etag = r.headers["etag"]
        assert r.headers["vary"] == "Authorization"
        r2 = await c.get("/api/overzicht?delen=status", headers={**h, "If-None-Match": etag})
        assert r2.status_code == 304 and r2.content == b"" and r2.headers["etag"] == etag
    # De browser (sessie, geen token) krijgt gewoon JSON zonder ETag: "tijd" moet vers blijven.
    r = await authed.get("/api/overzicht?delen=status", headers={"If-None-Match": etag})
    assert r.status_code == 200 and "etag" not in r.headers


# --- nr. 6: Aandacht als een token al 90 dagen niet gebruikt is ---------------------------------------------------------

async def test_aandacht_token_ongebruikt(authed):
    from app.models import ApiToken
    assert (await authed.post("/api/tokens", json={"name": "vergeten"})).status_code == 201

    def idle(r):
        return [i for i in r.json()["items"] if i["key"].startswith("apitoken-idle:")]
    assert idle(await authed.get("/api/attention")) == []
    agen, db = await _db()
    t = (await db.execute(select(ApiToken))).scalar_one()
    t.created_at = datetime.now(timezone.utc) - timedelta(days=100)
    await db.commit()
    (it,) = idle(await authed.get("/api/attention"))
    assert it["level"] == "info" and "nooit gebruikt" in it["title"]
    t.last_used_at = datetime.now(timezone.utc) - timedelta(days=95)
    await db.commit()
    (it,) = idle(await authed.get("/api/attention"))
    assert "al 95 dagen niet gebruikt" in it["title"]
    t.last_used_at = datetime.now(timezone.utc) - timedelta(days=3)
    await db.commit()
    await agen.aclose()
    assert idle(await authed.get("/api/attention")) == []


# --- nr. 7: tokennaam uniek per account --------------------------------------------------------------------------------

async def test_tokennaam_uniek(authed):
    assert (await authed.post("/api/tokens", json={"name": "Firefox"})).status_code == 201
    r = await authed.post("/api/tokens", json={"name": " firefox "})
    assert r.status_code == 409 and "vernieuw" in r.json()["detail"]
    assert (await authed.post("/api/tokens", json={"name": "firefox-2"})).status_code == 201


# --- nr. 9: security ---------------------------------------------------------------------------------------------------

async def _token_voor(user_id: int, name: str, paginas=None) -> str:
    from app.apitokens import new_token
    from app.models import ApiToken
    from app.security import token_id
    agen, db = await _db()
    plain = new_token()
    db.add(ApiToken(user_id=user_id, name=name, token_hash=token_id(plain), prefix=plain[:10], paginas=paginas))
    await db.commit()
    await agen.aclose()
    return plain


async def test_token_ziet_nooit_meer_dan_de_kijker(authed):
    """Een kijker die alleen pagina A ziet, met een token voor pagina B: dat token ziet niets (niet ineens B)."""
    from .test_ronde27 import _bare
    pa, _sa, pb, _sb = await _twee_paginas(authed)
    uid = (await authed.post("/api/users", json={"username": "lezer"})).json()["id"]
    assert (await authed.put(f"/api/users/{uid}/paginas", json={"paginas": [pa]})).status_code == 200
    alleen_b = await _token_voor(uid, "b", [pb])
    beide = await _token_voor(uid, "ab", [pa, pb])
    async with _bare() as c:
        r = await c.get("/api/layout", headers={"Authorization": f"Bearer {alleen_b}"})
        assert r.status_code == 200 and r.json()["pages"] == []
        r = await c.get("/api/layout", headers={"Authorization": f"Bearer {beide}"})
        assert [p["id"] for p in r.json()["pages"]] == [pa]


async def test_favorieten_volgen_de_beperking(authed):
    from .test_ronde27 import _bare
    pa, sa, pb, sb = await _twee_paginas(authed)
    assert (await authed.put("/api/favorieten", json={"ids": [sa, sb]})).status_code == 200
    agen, db = await _db()
    jonas = (await db.execute(select(User.id).where(User.username == "jonas"))).scalar_one()
    await agen.aclose()
    tok = await _token_voor(jonas, "fav", [pa])
    async with _bare() as c:
        r = await c.get("/api/favorieten", headers={"Authorization": f"Bearer {tok}"})
        assert r.status_code == 200 and r.json()["ids"] == [sa]


async def test_vernieuwen_niet_van_een_ander(authed):
    uid = (await authed.post("/api/users", json={"username": "lezer"})).json()["id"]
    await _token_voor(uid, "van-lezer")
    other = next(t for t in (await authed.get("/api/tokens?alle=1")).json() if t["name"] == "van-lezer")
    # Intrekken mag een beheerder (ronde 28), vernieuwen niet: dan kreeg hij het geheim van een ander in handen.
    assert (await authed.post(f"/api/tokens/{other['id']}/vernieuwen")).status_code == 404


async def test_paginas_gevalideerd(authed):
    assert (await authed.post("/api/tokens", json={"name": "x", "paginas": ["a"]})).status_code == 422
    assert (await authed.post("/api/tokens", json={"name": "y", "paginas": list(range(1, 102))})).status_code == 422
