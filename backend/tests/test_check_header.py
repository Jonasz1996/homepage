"""Ronde 11 nr. 3: een HTTP-check met een verwachte header."""
import httpx
import pytest

from app.monitoring.checks import check_http, header_error
from app.schemas import CheckIn


def test_header_error():
    h = httpx.Headers({"Server": "nginx/1.25", "X-Thing": "Ja"})
    assert header_error({}, h) is None
    assert header_error({"header_name": "server", "header_value": "NGINX"}, h) is None
    assert header_error({"header_name": "X-Thing"}, h) is None
    assert header_error({"header_name": "X-Weg"}, h) == "Header X-Weg ontbreekt"
    assert "verwacht 'caddy'" in header_error({"header_name": "Server", "header_value": "caddy"}, h)


async def test_check_http_met_header():
    def handler(req):
        return httpx.Response(200, text="ok", headers={"X-Authentik-Version": "2025.10.1"})
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    ok = await check_http("http://auth.test/", {"header_name": "x-authentik-version", "header_value": "2025."}, client)
    assert ok.ok
    bad = await check_http("http://auth.test/", {"header_name": "x-authentik-version", "header_value": "2024."}, client)
    assert not bad.ok and "verwacht '2024.'" in bad.error
    await client.aclose()


def test_schema():
    c = CheckIn(type="http", target="https://x.test", header_name="Server", header_value=" nginx ")
    assert (c.header_name, c.header_value) == ("Server", "nginx")
    c = CheckIn(type="tcp", target="x:22", header_name="Server", header_value="nginx")
    assert c.header_name is None and c.header_value is None
    with pytest.raises(ValueError, match="header_name"):
        CheckIn(type="http", target="https://x.test", header_name="Bad Header")
