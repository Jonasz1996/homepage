"""Ronde 10 nr. 3: de vervaldatum van het API-token van Authentik in Tokenverval."""
import httpx

from app.integrations.authentik import Authentik
from app.monitoring import tokens

TOKENS = [
    {"identifier": "homepage", "intent": "api", "expiring": True, "expires": "2026-12-20T10:00:00.000000Z"},
    {"identifier": "ci", "intent": "api", "expiring": False, "expires": None},
]


def _integ(config=None, rows=TOKENS, status=200):
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req.url)
        if req.url.path != "/api/v3/core/tokens/":
            return httpx.Response(404)
        if status != 200:
            return httpx.Response(status, json={"detail": "Token invalid/expired"})
        ident = req.url.params.get("identifier")
        res = [r for r in rows if not ident or r["identifier"] == ident]
        return httpx.Response(200, json={"results": res})
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return Authentik("http://auth", {"url": "http://auth", **(config or {})}, {"token": "t"}, client), seen


async def test_met_identifier():
    integ, seen = _integ({"token_identifier": "homepage"})
    [e] = await tokens.check_api(integ, "authentik")
    assert e["label"] == "API-token homepage" and e["expires"].startswith("2026-12-20T10:00")
    assert seen[0].params["identifier"] == "homepage"


async def test_nooit():
    integ, _ = _integ({"token_identifier": "ci"})
    [e] = await tokens.check_api(integ, "authentik")
    assert e["never"] is True and e["expires"] is None


async def test_onbekende_identifier():
    integ, _ = _integ({"token_identifier": "weg"})
    [e] = await tokens.check_api(integ, "authentik")
    assert "geen token" in e["error"]


async def test_zonder_identifier_alleen_als_er_een_is():
    integ, _ = _integ(rows=TOKENS[:1])
    [e] = await tokens.check_api(integ, "authentik")
    assert e["label"] == "API-token homepage"
    integ, _ = _integ(rows=TOKENS)
    assert await tokens.check_api(integ, "authentik") == []


async def test_geweigerd():
    integ, _ = _integ({"token_identifier": "homepage"}, status=403)
    [e] = await tokens.check_api(integ, "authentik")
    assert "403" in e["error"]


def test_soort_bekend():
    assert "authentik" in tokens.KINDS and "authentik" in tokens.CHECKS
