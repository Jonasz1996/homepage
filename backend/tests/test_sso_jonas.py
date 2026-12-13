"""SSO-punten van Jonas (1/12, uit de SSO-migratie): de testknop gaat het client secret echt na, de redirect-URI is
https achter NPM, en elke node van het cluster kan het client secret lezen."""

from datetime import datetime, timedelta, timezone

import httpx
import pytest
from cryptography.fernet import Fernet
from starlette.requests import Request

from app import attention, nodesleutel
from app.models import AppState
from app.routers import oidc as oidc_router

from .test_buitenaf import _db
from .test_later_oidc import SETTINGS, provider  # noqa: F401


def _req(headers: dict, client=("127.0.0.1", 5000), scheme="http") -> Request:
    return Request({"type": "http", "method": "GET", "path": "/", "query_string": b"", "scheme": scheme,
                    "server": ("dash.example.com", 80), "client": client,
                    "headers": [(k.lower().encode(), v.encode()) for k, v in {"host": "dash.example.com", **headers}.items()]})


def test_redirect_uri_volgt_x_forwarded_proto_van_de_lokale_nginx():
    assert oidc_router._redirect_uri(_req({"X-Forwarded-Proto": "https"}), {}) == \
        "https://dash.example.com/api/auth/oidc/callback"
    # Een lijst (meer proxies): de eerste.
    assert oidc_router._base_url(_req({"X-Forwarded-Proto": "https, http"})).startswith("https://")
    # Zonder header: wat het verzoek zelf is.
    assert oidc_router._base_url(_req({})).startswith("http://")
    # Testronde 13/12 nr. 1: ook van een proxy op het LAN (NPM of ClusterForge zonder onze nginx ertussen) ...
    assert oidc_router._base_url(_req({"X-Forwarded-Proto": "https"}, client=("192.168.40.50", 1))).startswith("https://")
    # ... maar niet van een publiek adres.
    assert oidc_router._base_url(_req({"X-Forwarded-Proto": "https"}, client=("8.8.8.8", 1))).startswith("http://")
    # Rommel telt niet.
    assert oidc_router._base_url(_req({"X-Forwarded-Proto": "javascript"})).startswith("http://")
    # Een ingevulde basis-URL wint altijd.
    assert oidc_router._redirect_uri(_req({}), {"redirect_base": "https://home.example.com/"}) == \
        "https://home.example.com/api/auth/oidc/callback"
    # uvicorn met --proxy-headers zette het schema al: niets te veranderen.
    assert oidc_router._base_url(_req({"X-Forwarded-Proto": "https"}, scheme="https")).startswith("https://")


async def test_testknop_gaat_het_client_secret_na(authed, provider):  # noqa: F811
    assert (await authed.put("/api/auth/oidc/settings", json=SETTINGS)).status_code == 200
    r = (await authed.post("/api/auth/oidc/test")).json()
    assert r["ok"] is True and r["secret"] == "ok"
    assert provider.form is None  # geen echte token-uitwisseling: alleen de testcode
    # Een fout secret: Authentik zegt invalid_client, de knop zegt het.
    assert (await authed.put("/api/auth/oidc/settings", json={**SETTINGS, "client_secret": "fout"})).status_code == 200
    r = (await authed.post("/api/auth/oidc/test")).json()
    assert r["ok"] is False and r["secret"] == "fout" and "invalid_client" in r["error"]
    # Geen secret (public client): niets na te gaan, wel ok.
    assert (await authed.put("/api/auth/oidc/settings", json={**SETTINGS, "client_secret": ""})).status_code == 200
    r = (await authed.post("/api/auth/oidc/test")).json()
    assert r["ok"] is True and r["secret"] == "geen"
    assert r["redirect_uri"].endswith("/api/auth/oidc/callback") and "redirect_https" in r


@pytest.mark.parametrize(("status", "body", "expect"), [
    (401, {"error": "invalid_client"}, "fout"),
    (401, "<html>", "fout"),
    (400, {"error": "invalid_grant"}, "ok"),
    (400, {"error": "invalid_request"}, "ok"),
    (200, {"access_token": "x"}, "onbekend"),
    (502, "<html>proxy</html>", "onbekend"),
])
async def test_antwoorden_van_het_token_endpoint(status, body, expect):
    def handler(req):
        return httpx.Response(status, json=body) if isinstance(body, dict) else httpx.Response(status, text=body)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        cfg = {"client_id": "homepage", "client_secret": oidc_router.encrypt("geheim")}
        got = await oidc_router._check_secret(c, {"token_endpoint": "https://a/token/"}, cfg, _req({}))
    assert got == expect


async def test_secret_niet_te_lezen_op_deze_node(authed, provider, monkeypatch):  # noqa: F811
    assert (await authed.put("/api/auth/oidc/settings", json=SETTINGS)).status_code == 200
    # Een andere secret.key: het opgeslagen secret is hier niet te ontsleutelen.
    other = Fernet(Fernet.generate_key())
    monkeypatch.setattr(oidc_router, "decrypt", lambda v: other.decrypt(v.encode()).decode())
    monkeypatch.setattr(nodesleutel, "decrypt", lambda v: other.decrypt(v.encode()).decode())
    r = (await authed.post("/api/auth/oidc/test")).json()
    assert r["ok"] is False and r["secret"] == "niet_te_lezen" and "secret.key" in r["error"]
    assert [n["oidc"] for n in r["nodes"]] == ["fout"]
    assert any("niet te ontsleutelen" in p for p in r["node_problems"])


def test_problemen_tussen_nodes():
    now = datetime.now(timezone.utc)
    at = now.isoformat()
    cfg = {"client_secret": "blob"}
    blob = nodesleutel._blob_id(cfg)
    same = {"hp1": {"key": "aaa", "oidc": "ok", "blob": blob, "at": at},
            "hp2": {"key": "aaa", "oidc": "ok", "blob": blob, "at": at}}
    assert nodesleutel.problems(same, now, cfg) == []
    diff = {**same, "hp3": {"key": "bbb", "oidc": "fout", "blob": blob, "at": at}}
    probs = nodesleutel.problems(diff, now, cfg)
    assert len(probs) == 2 and "secret.key" in probs[0] and "hp3" in probs[0] and "hp3" in probs[1]
    # Een "fout" voor een vorig secret telt niet meer (na opnieuw invullen), een oude node ook niet.
    old = {**same, "hp3": {"key": "aaa", "oidc": "fout", "blob": "anders", "at": at},
           "hp4": {"key": "ccc", "oidc": "fout", "blob": blob, "at": (now - timedelta(days=30)).isoformat()}}
    assert nodesleutel.problems(old, now, cfg) == []


async def test_node_meldt_zich_en_aandacht(authed):
    agen, db = await _db()
    try:
        await _node_en_aandacht(db)
    finally:
        await agen.aclose()


async def _node_en_aandacht(db):
    now = datetime.now(timezone.utc)
    nodes = await nodesleutel.report(db, now)
    me = nodesleutel.node_name()
    assert nodes[me]["key"] == nodesleutel.key_fingerprint() and len(nodes[me]["key"]) == 12
    assert nodes[me]["oidc"] == "geen"
    assert await attention.node_sleutels(db, now, {}) == []
    st = await db.get(AppState, nodesleutel.KEY)
    st.value = {**st.value, "andere-node": {"key": "ffffffffffff", "oidc": "geen", "at": now.isoformat()}}
    await db.flush()
    items = await attention.node_sleutels(db, now, {})
    assert len(items) == 1 and items[0]["level"] == "err" and "andere-node" in items[0]["text"]
    # De sleutel zelf staat nergens in de stand.
    from app.config import get_settings
    assert get_settings().secret_key_file.read_bytes().strip().decode() not in str(st.value)
