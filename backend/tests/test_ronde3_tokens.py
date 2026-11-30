"""Verbeterplan ronde 3, stap 4: de vervaldatum van de API-tokens."""

import base64
import json
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy import select

from app import attention
from app.models import ApiConnection, AppState, Notification
from app.monitoring import tokens
from app.monitoring.checks import HttpClients
from app.security import encrypt_json

from .test_capacity import _db

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
SOON = NOW + timedelta(days=10)
LATER = NOW + timedelta(days=200)


def _jwt(body: dict) -> str:
    enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")  # noqa: E731
    return f"{enc({'alg': 'HS256'})}.{enc(body)}.handtekening"


def test_jwt_exp():
    assert tokens.jwt_exp(_jwt({"exp": int(SOON.timestamp())})) == SOON
    assert tokens.jwt_exp(_jwt({"iss": "x"})) is None
    assert tokens.jwt_exp("geen-jwt") is None and tokens.jwt_exp(None) is None


def _handler(req: httpx.Request) -> httpx.Response:
    p = req.url.path
    auth = req.headers.get("authorization", "")
    if p.endswith("/access/users/lees%40pve/token/r") or p.endswith("/access/users/lees@pve/token/r"):
        return httpx.Response(200, json={"data": {"expire": int(SOON.timestamp()), "privsep": 0}})
    if p.endswith("/access/users/actie%40pve/token/w") or p.endswith("/access/users/actie@pve/token/w"):
        return httpx.Response(200, json={"data": {"expire": 0}})
    if p.endswith("/access/users/backup%40pbs/token/d") or p.endswith("/access/users/backup@pbs/token/d"):
        return httpx.Response(403, json={"data": None})
    if p == "/client/v4/user/tokens/verify":
        if "gebruiker" in auth:
            return httpx.Response(200, json={"success": True, "result": {"id": "1", "status": "active",
                                                                         "expires_on": LATER.isoformat()}})
        return httpx.Response(401, json={"success": False, "result": None})
    if p.endswith("/tokens/verify"):  # account-token
        return httpx.Response(200, json={"success": True, "result": {"id": "2", "status": "active"}})
    if p == "/rate_limit":
        return httpx.Response(200, json={}, headers={"github-authentication-token-expiration": "2026-12-03 10:00:00 UTC"})
    return httpx.Response(404)


def _api(name, kind, url, secrets, config=None):
    return ApiConnection(name=name, kind=kind, url=url, config=config or {}, secrets=encrypt_json(secrets))


async def test_ronde_meldt_en_toont(authed, monkeypatch):
    from app.integrations import cloudflare

    monkeypatch.setattr(tokens, "CF_API", "https://api.cloudflare.com/client/v4")
    assert cloudflare.API.startswith("https://api.cloudflare.com")
    agen, db = await _db()
    db.add_all([
        _api("pve", "proxmox", "https://192.168.0.50:8006",
             {"username": "lees@pve!r", "password": "a", "action_username": "actie@pve!w", "action_password": "b"}),
        _api("pbs", "proxmoxbackupserver", "https://192.168.0.60:8007", {"username": "backup@pbs!d", "password": "c"}),
        _api("cf", "cloudflare", "https://api.cloudflare.com/client/v4",
             {"token": "gebruiker", "workers_token": "account"}, {"account": "a" * 32}),
        _api("ha", "homeassistant", "http://192.168.0.70:8123", {"token": _jwt({"exp": int((NOW - timedelta(days=1)).timestamp())})}),
        _api("gh", "projectstatus", "https://api.github.com", {"token": "ghp_x"}, {"owner": "jonas"}),
        _api("npm", "npm", "https://npm", {"email": "a", "password": "b"}),
    ])
    await db.commit()
    http = HttpClients(httpx.MockTransport(_handler))
    st = await tokens.run_tokens(db, http, now=NOW)
    await db.commit()
    by = {a["name"]: {t["label"]: t for t in a["tokens"]} for a in st["apis"].values()}
    assert "npm" not in by  # geen token met een vervaldatum
    assert by["pve"]["leestoken lees@pve!r"]["expires"] == SOON.isoformat()
    assert by["pve"]["actietoken actie@pve!w"]["never"] is True
    assert by["pbs"]["token backup@pbs!d"]["error"]  # mag zijn eigen token niet lezen: geen datum, wel zichtbaar
    assert by["cf"]["API-token"]["expires"] == LATER.isoformat()
    assert by["cf"]["Workers-token"]["never"] is True  # account-token zonder vervaldatum
    assert by["ha"]["long-lived token"]["expires"] is not None
    assert by["gh"]["token"]["expires"] == datetime(2026, 12, 3, 10, tzinfo=timezone.utc).isoformat()

    titles = set((await db.execute(select(Notification.title).where(Notification.source == "tokens"))).scalars())
    assert titles == {"pve: leestoken lees@pve!r verloopt over 10 dagen", "ha: long-lived token is verlopen",
                      "gh: token verloopt over 2 dagen"}
    # Een tweede ronde meldt niets opnieuw.
    await tokens.run_tokens(db, http, now=NOW + timedelta(hours=12))
    await db.commit()
    n = len((await db.execute(select(Notification.id).where(Notification.source == "tokens"))).scalars().all())
    assert n == 3

    # Aandacht: wat binnen 30 dagen verloopt; de cf-token (200 dagen) niet.
    items = tokens.attention_items(st, NOW)
    levels = {t: lv for _, lv, t, _ in items}
    assert levels == {"pve: leestoken lees@pve!r verloopt over 10 dagen": "warn", "ha: long-lived token is verlopen": "err",
                      "gh: token verloopt over 2 dagen": "err"}
    got = await attention.token_expiry(db, NOW, {})
    assert {i["fix"]["window"] for i in got} == {"api"} and len(got) == 3

    # API-beheer toont het per API.
    r = (await authed.get("/api/apis")).json()
    pve = next(a for a in r["apis"] if a["name"] == "pve")
    assert {t["label"] for t in pve["tokens"]} == {"leestoken lees@pve!r", "actietoken actie@pve!w"}
    assert not any("told" in a for a in r["apis"])
    await db.execute(AppState.__table__.delete().where(AppState.key == tokens.STATE_KEY))
    await db.execute(ApiConnection.__table__.delete().where(ApiConnection.name.in_(["pve", "pbs", "cf", "ha", "gh", "npm"])))
    await db.commit()
    await agen.aclose()


async def test_meteen_nagaan_na_een_nieuw_token(authed, monkeypatch):
    """API-beheer vraagt na bewaren meteen de vervaldatum van die ene API na; de rest blijft zoals de ronde ze vond."""
    from app.routers import integrations as integrations_router

    monkeypatch.setattr(integrations_router, "clients", HttpClients(httpx.MockTransport(_handler)))
    agen, db = await _db()
    pve = _api("pve", "proxmox", "https://192.168.0.50:8006", {"username": "lees@pve!r", "password": "a"})
    npm = _api("npm", "npm", "https://npm", {"email": "a", "password": "b"})
    db.add_all([pve, npm, AppState(key=tokens.STATE_KEY, value={"at": "2026-12-01T00:00:00+00:00", "apis": {
        "999": {"name": "ander", "kind": "cloudflare", "tokens": [{"label": "API-token"}], "told": {}}}})])
    await db.commit()
    r = await authed.post(f"/api/apis/{pve.id}/tokens")
    assert r.status_code == 200, r.text
    assert [t["label"] for t in r.json()["tokens"]] == ["leestoken lees@pve!r"]
    st = (await db.get(AppState, tokens.STATE_KEY, populate_existing=True)).value
    assert set(st["apis"]) >= {"999", str(pve.id)} and st["at"] == "2026-12-01T00:00:00+00:00"
    assert (await authed.post(f"/api/apis/{npm.id}/tokens")).json() == {"tokens": []}
    assert (await authed.post("/api/apis/99999/tokens")).status_code == 404
    await db.execute(AppState.__table__.delete().where(AppState.key == tokens.STATE_KEY))
    await db.execute(ApiConnection.__table__.delete().where(ApiConnection.id.in_([pve.id, npm.id])))
    await db.commit()
    await agen.aclose()


def test_frontend_kent_dezelfde_soorten():
    """API-beheer gaat na bewaren alleen na voor de soorten die de worker kent: dezelfde lijst."""
    import re
    from pathlib import Path

    src = (Path(__file__).parents[2] / "frontend/src/lib/ApiManager.svelte").read_text()
    kinds = re.search(r"const TOKEN_KINDS = \[([^\]]*)\]", src).group(1)
    assert tuple(re.findall(r"'([a-z]+)'", kinds)) == tokens.KINDS
