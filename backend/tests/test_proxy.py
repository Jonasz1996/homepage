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


async def _call(scope):
    sent, seen = [], {}

    async def app(sc, receive, send):
        seen["ok"] = True

    async def send(msg):
        sent.append(msg)

    await proxy.ProxyMiddleware(app)(scope, None, send)
    return seen.get("ok", False), sent


def _scope(peer, path="/api/layout", headers=()):
    return {"type": "http", "client": (peer, 1), "server": ("192.168.50.10", 80), "path": path,
            "headers": list(headers)}


async def test_rechtstreeks_over_http_in_aandacht(npm, monkeypatch):
    """Security-bundel 13/12: de VIP antwoordde over http zonder TLS. Zonder guard: doorlaten, wel melden."""
    monkeypatch.setattr(proxy, "last_direct", None)
    ok, _ = await _call(_scope("192.168.1.77"))
    assert ok
    items = await attention.proxy_direct(None, None, {})
    assert len(items) == 1 and "192.168.1.77" in items[0]["title"]
    # Via NPM of de machine zelf: niets.
    monkeypatch.setattr(proxy, "last_direct", None)
    await _call(_scope(npm, headers=[(b"x-forwarded-for", b"8.8.8.8")]))
    await _call(_scope("192.168.50.10"))
    await _call(_scope("192.168.1.77", "/api/healthz"))
    assert await attention.proxy_direct(None, None, {}) == []


async def test_alleen_via_proxy(npm, monkeypatch):
    monkeypatch.setattr(get_settings(), "alleen_via_proxy", True)
    ok, sent = await _call(_scope("192.168.1.77"))
    assert not ok and sent[0]["status"] == 403 and b"TLS" in sent[1]["body"]
    # Een vervalste X-Forwarded-For helpt niet.
    ok, _ = await _call(_scope("192.168.1.77", headers=[(b"x-forwarded-for", b"192.168.50.246")]))
    assert not ok
    for peer, path in ((npm, "/api/layout"), ("127.0.0.1", "/"), ("192.168.1.77", "/api/healthz"),
                       ("192.168.1.77", "/api/push/abc"), ("192.168.50.10", "/api/layout")):
        assert (await _call(_scope(peer, path)))[0], (peer, path)
    # Zonder proxy ingesteld staat de guard uit (anders kan niemand er nog bij).
    monkeypatch.setattr(get_settings(), "npm_ip", "")
    assert (await _call(_scope("192.168.1.77")))[0]


async def test_security_txt(client, monkeypatch):
    from app import securitytxt
    from app.routers import overupdates
    monkeypatch.setattr(get_settings(), "release_repo", "owner/homepage")
    r = await client.get("/.well-known/security.txt")
    assert r.status_code == 200
    assert "Contact: https://github.com/owner/homepage/security/advisories/new" in r.text
    assert "Expires: " in r.text and "Policy: https://github.com/owner/homepage/security/policy" in r.text
    assert (await client.get("/api/security.txt")).text == r.text
    monkeypatch.setattr(get_settings(), "security_contact", "mailto:security@example.com")
    assert (await client.get("/.well-known/security.txt")).text.startswith("Contact: mailto:security@example.com\n")
    # Niets bekend: 404 (zonder Contact is security.txt ongeldig).
    monkeypatch.setattr(get_settings(), "release_repo", "")
    monkeypatch.setattr(get_settings(), "security_contact", "")
    monkeypatch.setattr(overupdates, "git_origin", lambda: None)
    assert (await client.get("/.well-known/security.txt")).status_code == 404
    assert securitytxt.build("javascript:x", None) is None


async def test_npm_zonder_xff_in_aandacht(npm, monkeypatch):
    """Uitrolbug 13/12: een NPM-host met eigen location / stuurde geen X-Forwarded-For."""
    monkeypatch.setattr(proxy, "last_no_xff", None)
    await _call(_scope(npm))  # geen X-Forwarded-For
    items = await attention.proxy_no_xff(None, None, {})
    assert len(items) == 1 and npm in items[0]["title"] and "location /" in items[0]["text"]
    monkeypatch.setattr(proxy, "last_no_xff", None)
    await _call(_scope(npm, headers=[(b"x-forwarded-for", b"8.8.8.8")]))
    await _call(_scope("127.0.0.1"))
    assert await attention.proxy_no_xff(None, None, {}) == []


def test_npm_ip_mag_een_lijst_zijn(monkeypatch):
    monkeypatch.setattr(get_settings(), "npm_ip", "192.168.50.245, 192.168.50.246,10.20.0.0/30")
    monkeypatch.setattr(get_settings(), "trusted_proxies", "")
    assert proxy.real_client("192.168.50.246", {"x-forwarded-for": "8.8.8.8"}) == "8.8.8.8"
    assert proxy.real_client("10.20.0.2", {"x-forwarded-for": "8.8.8.8"}) == "8.8.8.8"
