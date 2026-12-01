"""SSO-punten van Jonas (1/12, uit de SSO-migratie): de testknop gaat het client secret echt na, de redirect-URI is
https achter NPM, en elke node van het cluster kan het client secret lezen."""

import httpx
import pytest
from cryptography.fernet import Fernet
from starlette.requests import Request

from app.routers import oidc as oidc_router

from .test_later_oidc import SETTINGS, provider  # noqa: F401


def _req(headers: dict, client=("127.0.0.1", 5000), scheme="http") -> Request:
    return Request({"type": "http", "method": "GET", "path": "/", "query_string": b"", "scheme": scheme,
                    "server": ("dash.jbogaert.be", 80), "client": client,
                    "headers": [(k.lower().encode(), v.encode()) for k, v in {"host": "dash.jbogaert.be", **headers}.items()]})


def test_redirect_uri_volgt_x_forwarded_proto_van_de_lokale_nginx():
    assert oidc_router._redirect_uri(_req({"X-Forwarded-Proto": "https"}), {}) == \
        "https://dash.jbogaert.be/api/auth/oidc/callback"
    # Een lijst (meer proxies): de eerste.
    assert oidc_router._base_url(_req({"X-Forwarded-Proto": "https, http"})).startswith("https://")
    # Zonder header: wat het verzoek zelf is.
    assert oidc_router._base_url(_req({})).startswith("http://")
    # Van een ander adres dan de lokale nginx geloven we de header niet.
    assert oidc_router._base_url(_req({"X-Forwarded-Proto": "https"}, client=("192.168.0.50", 1))).startswith("http://")
    # Rommel telt niet.
    assert oidc_router._base_url(_req({"X-Forwarded-Proto": "javascript"})).startswith("http://")
    # Een ingevulde basis-URL wint altijd.
    assert oidc_router._redirect_uri(_req({}), {"redirect_base": "https://home.jbogaert.be/"}) == \
        "https://home.jbogaert.be/api/auth/oidc/callback"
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
    r = (await authed.post("/api/auth/oidc/test")).json()
    assert r["ok"] is False and r["secret"] == "niet_te_lezen" and "secret.key" in r["error"]
