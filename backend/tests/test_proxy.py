"""Test 13/12 nr. 1 en 2: het echte adres en schema achter een reverse proxy zonder de nginx van de container."""
from types import SimpleNamespace

import pytest

from app import attention, proxy
from app.config import get_settings
from app.routers import oidc


@pytest.fixture
def npm(monkeypatch):
    monkeypatch.setattr(get_settings(), "npm_ip", "192.168.50.246")
    monkeypatch.setattr(get_settings(), "trusted_proxies", "")
    monkeypatch.setattr(proxy, "last_untrusted", None)
    return "192.168.50.246"


def test_vertrouwde_proxy_geeft_het_adres_van_de_bezoeker(npm):
    assert proxy.real_client(npm, {"x-forwarded-for": "203.0.113.7"}) == "203.0.113.7"
    # Het meest rechtse adres dat zelf geen vertrouwde proxy is (links kan de bezoeker zelf iets zetten).
    assert proxy.real_client(npm, {"x-forwarded-for": "6.6.6.6, 203.0.113.7, 127.0.0.1"}) == "203.0.113.7"
    # Onze nginx met een verkeerd NPM-IP: X-Forwarded-For is NPM zelf, X-Real-IP van NPM is de bezoeker.
    assert proxy.real_client(npm, {"x-forwarded-for": npm, "x-real-ip": "192.168.1.20"}) == "192.168.1.20"
    assert proxy.real_client("127.0.0.1", {"x-forwarded-for": "198.51.100.4"}) == "198.51.100.4"


def test_andere_afzender_kan_geen_adres_voorwenden(npm):
    assert proxy.real_client("192.168.1.50", {"x-forwarded-for": "10.0.0.1"}) is None
    assert proxy.real_client("203.0.113.9", {"x-real-ip": "192.168.1.2"}) is None


def test_extra_proxys_via_de_omgeving(npm, monkeypatch):
    monkeypatch.setattr(get_settings(), "trusted_proxies", "10.9.0.0/16, onzin")
    assert proxy.real_client("10.9.3.4", {"x-forwarded-for": "203.0.113.7"}) == "203.0.113.7"


async def test_middleware_zet_het_adres_in_sessies(npm, authed):
    me = await authed.get("/api/auth/sessions", headers={"x-forwarded-for": "203.0.113.7"})
    assert me.status_code == 200
    # De testclient verbindt vanaf 127.0.0.1 (vertrouwd): de middleware neemt het adres over.
    scope_client = proxy.real_client("127.0.0.1", {"x-forwarded-for": "203.0.113.7"})
    assert scope_client == "203.0.113.7"


async def test_niet_vertrouwde_proxy_in_aandacht(npm):
    seen = {}

    async def app(scope, receive, send):
        seen["client"] = scope["client"]

    mw = proxy.ProxyMiddleware(app)
    scope = {"type": "http", "client": ("192.168.5.5", 1234),
             "headers": [(b"x-forwarded-for", b"203.0.113.7"), (b"host", b"x")]}
    await mw(scope, None, None)
    assert seen["client"] == ("192.168.5.5", 1234)
    items = await attention.proxy_untrusted(None, None, {})
    assert len(items) == 1 and "192.168.5.5" in items[0]["title"] and items[0]["level"] == "err"
    # Via NPM (vertrouwd): het adres van de bezoeker, geen punt erbij.
    await mw({**scope, "client": (npm, 1)}, None, None)
    assert seen["client"] == ("203.0.113.7", 1)


def _req(peer, headers, base="http://dash.example.com/"):
    return SimpleNamespace(client=SimpleNamespace(host=peer), headers=headers, base_url=base)


def test_schema_van_een_proxy_op_het_lan(monkeypatch):
    monkeypatch.setattr(get_settings(), "public_url", "")
    assert oidc._base_url(_req("192.168.50.246", {"x-forwarded-proto": "https"})).startswith("https://")
    # Cloudflare doet de https en NPM kreeg http: CF-Visitor zegt het.
    assert oidc._base_url(_req("192.168.50.246", {"x-forwarded-proto": "http",
                                                  "cf-visitor": '{"scheme":"https"}'})).startswith("https://")
    assert oidc._base_url(_req("127.0.0.1", {"forwarded": "for=1.2.3.4;proto=https"})).startswith("https://")
    # Van een publiek adres niet.
    assert oidc._base_url(_req("8.8.8.8", {"x-forwarded-proto": "https"})).startswith("http://")


def test_publiek_adres_wint(monkeypatch):
    monkeypatch.setattr(get_settings(), "public_url", "https://dash.example.com/")
    assert oidc._base_url(_req("203.0.113.9", {})) == "https://dash.example.com/"
