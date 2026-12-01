"""Ronde 20: de rest van een HTTP-monitor van Uptime Kuma."""
import pytest

from app.monitoring.checks import _lookup, path_parts
from app.routers.importexport import kuma_check
from app.schemas import clean_check

DATA = {"data": {"status": "ok", "items": [{"naam": "a"}, {"naam": "b"}], "a b": 1}}


@pytest.mark.parametrize(("path", "want"), [
    ("data.status", ["data", "status"]),
    ("$.data.status", ["data", "status"]),
    ("$data.status", ["data", "status"]),
    ("data.items[1].naam", ["data", "items", "1", "naam"]),
    ("$['data'][\"a b\"]", ["data", "a b"]),
    ("$", []),
])
def test_path_parts(path, want):
    """Nr. 1: het pad zoals Kuma en Gatus het schrijven."""
    assert path_parts(path) == want


def test_lookup_met_haakjes():
    assert _lookup(DATA, "$.data.items[1].naam") == "b"
    assert _lookup(DATA, "data.items.0.naam") == "a"
    assert _lookup(DATA, "$.data['a b']") == 1
    assert _lookup(DATA, "$.data.items[5].naam") is None


def _kuma(**velden):
    return kuma_check({"type": "json-query", "url": "https://app.example/api", **velden})


def test_kuma_json_query():
    """Nr. 1: pad en verwachte waarde komen mee; een andere operator dan == alleen het pad; JSONata-functies niet."""
    c = clean_check(_kuma(jsonPath="$.status", expectedValue="ok"))
    assert (c["type"], c["json_path"], c["json_value"]) == ("http", "$.status", "ok")
    c = clean_check(_kuma(jsonPath="data.up", expectedValue=True))
    assert c["json_value"] == "true"
    c = clean_check(_kuma(jsonPath="$.count", jsonPathOperator=">", expectedValue="3"))
    assert c["json_path"] == "$.count" and "json_value" not in c
    for path in ("$count(items)", "$", "", None):
        assert "json_path" not in clean_check(_kuma(jsonPath=path, expectedValue="x"))


@pytest.mark.parametrize("method", ["PUT", "PATCH", "DELETE", "OPTIONS"])
async def test_methodes(method):
    """Nr. 2: elke methode gaat zo naar de app, met een body bij PUT, PATCH en DELETE."""
    import httpx

    from app.monitoring.checks import check_http

    seen = {}

    def handler(req: httpx.Request):
        seen.update(method=req.method, body=req.content, ctype=req.headers.get("content-type"))
        return httpx.Response(204)

    check = clean_check({"type": "http", "target": "http://x/", "method": method, "body": '{"a": 1}'})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        assert (await check_http("http://x/", check, c)).ok
    assert seen["method"] == method
    if method == "OPTIONS":
        assert seen["body"] == b""
    else:
        assert (seen["body"], seen["ctype"]) == (b'{"a": 1}', "application/json")


def test_kuma_methodes():
    for m in ("put", "PATCH", "DELETE", "OPTIONS", "HEAD"):
        assert kuma_check({"type": "http", "url": "https://a.example", "method": m})["method"] == m.upper()
    assert kuma_check({"type": "http", "url": "https://a.example", "method": "GET"})["method"] == "GET"
    assert "method" not in kuma_check({"type": "http", "url": "https://a.example", "method": "TRACE"})
