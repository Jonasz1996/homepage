"""Ronde 12 nr. 2: certificaten in Authentik die verlopen (Tokenverval en het mini dashboard)."""
from datetime import datetime, timedelta, timezone

import httpx

from app.integrations.authentik import Authentik, cert_field
from app.monitoring import tokens

NOW = datetime.now(timezone.utc)


def iso(d: datetime) -> str:
    return d.isoformat().replace("+00:00", "Z")


CERTS = [
    {"name": "authentik Self-signed Certificate", "cert_expiry": iso(NOW + timedelta(days=10))},
    {"name": "saml", "cert_expiry": iso(NOW + timedelta(days=300))},
    {"name": "alleen sleutel", "cert_expiry": None},
]


def _integ(certs_status=200):
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/v3/core/tokens/":
            return httpx.Response(200, json={"results": [{"identifier": "homepage", "expiring": False}]})
        if req.url.path == "/api/v3/crypto/certificatekeypairs/":
            if certs_status != 200:
                return httpx.Response(certs_status, json={"detail": "You do not have permission"})
            return httpx.Response(200, json={"results": CERTS})
        return httpx.Response(404, json={"detail": "Not found."})
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return Authentik("http://auth", {"token_identifier": "homepage"}, {"token": "t"}, client)


async def test_certificaten_in_tokenverval():
    out = await tokens.check_api(_integ(), "authentik")
    labels = {e["label"]: e for e in out}
    assert set(labels) == {"API-token homepage", "certificaat authentik Self-signed Certificate", "certificaat saml",
                           "certificaat alleen sleutel"}
    assert labels["certificaat saml"]["expires"]
    assert labels["certificaat alleen sleutel"]["never"] is True


async def test_zonder_recht_alleen_het_token():
    [e] = await tokens.check_api(_integ(certs_status=403), "authentik")
    assert e["label"] == "API-token homepage"


def test_veld_het_eerst_verlopende():
    certs = [{"name": "a", "expires": NOW + timedelta(days=200)}, {"name": "b", "expires": NOW + timedelta(days=10, hours=1)}]
    f = cert_field(certs, NOW)
    assert f["value"] == "b: nog 10 dagen" and f["level"] == "warn"
    assert cert_field([{"name": "a", "expires": NOW + timedelta(days=200)}], NOW)["level"] == "ok"
    assert cert_field([{"name": "x", "expires": NOW - timedelta(days=1)}], NOW) == {
        "label": "certificaat", "value": "x verlopen", "level": "err"}
    assert cert_field([{"name": "y", "expires": None}], NOW) is None
