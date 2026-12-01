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


def test_kuma_http_rest():
    """Nr. 3: body, headers, time-out, doorverwijzingen, retryInterval en resendInterval."""
    m = {"type": "http", "url": "https://app.example/api", "method": "POST", "interval": 60,
         "body": '{"ping": 1}', "httpBodyEncoding": "json",
         "headers": '{"Accept": "application/json", "Authorization": "Bearer x", "X-Api-Key": "y", "X-Tenant": "thuis"}',
         "timeout": 12.5, "maxredirects": 0, "retryInterval": 20, "resendInterval": 90}
    c = clean_check(kuma_check(m))
    assert (c["body"], c["body_type"]) == ('{"ping": 1}', "json")
    assert c["headers"] == {"Accept": "application/json", "X-Tenant": "thuis"}
    assert (c["timeout"], c["follow_redirects"], c["retry_interval"], c["remind_hours"]) == (12, False, 20, 2)


def test_kuma_http_standaard():
    """Wat Kuma standaard heeft, verandert hier niets."""
    m = {"type": "http", "url": "https://app.example", "interval": 60, "body": "", "headers": "",
         "timeout": 48, "maxredirects": 10, "retryInterval": 60, "resendInterval": 0, "httpBodyEncoding": "json"}
    c = clean_check(kuma_check(m))
    for k in ("body", "headers", "follow_redirects", "retry_interval", "remind_hours"):
        assert k not in c, k
    assert c["timeout"] == 48


@pytest.mark.parametrize(("velden", "weg"), [
    ({"method": "GET", "body": "x"}, "body"),  # een body bij GET stuurt het dashboard niet
    ({"headers": "{kapot"}, "headers"),
    ({"headers": "[1, 2]"}, "headers"),
    ({"timeout": 0}, "timeout"),
    ({"timeout": "veel"}, "timeout"),
    ({"timeout": 120}, "timeout"),
    ({"retryInterval": 5}, "retry_interval"),
])
def test_kuma_http_rommel(velden, weg):
    c = clean_check(kuma_check({"type": "http", "url": "https://app.example", "interval": 60, **velden}))
    assert weg not in c


def test_kuma_xml_en_lange_resend():
    c = clean_check(kuma_check({"type": "keyword", "url": "https://a.example", "keyword": "ok", "method": "PUT",
                                "body": "<a/>", "httpBodyEncoding": "xml", "interval": 300, "resendInterval": 10**5}))
    assert (c["body_type"], c["remind_hours"], c["keyword"]) == ("text", 168, "ok")
    # Ook bij andere soorten: retryInterval en resendInterval.
    c = clean_check(kuma_check({"type": "ping", "hostname": "10.0.0.1", "interval": 120, "retryInterval": 30,
                                "resendInterval": 1}))
    assert (c["retry_interval"], c["remind_hours"]) == (30, 1)


def test_kuma_wat_niet_meekomt():
    """Nr. 4: aanmelding, geheime headers en een JSON-voorwaarde staan in de voorvertoning, de rest van de check komt
    wel mee. Geen wachtwoord in de check of de voorvertoning."""
    import json

    from app.routers.importexport import parse_import, preview_service

    mons = [
        {"id": 1, "name": "basic", "type": "http", "url": "https://a.example", "authMethod": "basic",
         "basic_auth_user": "jonas", "basic_auth_pass": "geheim"},
        {"id": 2, "name": "oud", "type": "http", "url": "https://b.example", "basic_auth_user": "x"},
        {"id": 3, "name": "mtls", "type": "keyword", "url": "https://c.example", "keyword": "ok", "authMethod": "mtls",
         "tlsCert": "-----BEGIN CERTIFICATE-----"},
        {"id": 4, "name": "hdr", "type": "http", "url": "https://d.example",
         "headers": '{"Authorization": "Bearer geheim", "Accept": "text/html"}'},
        {"id": 5, "name": "json", "type": "json-query", "url": "https://e.example", "jsonPath": "$.n",
         "jsonPathOperator": ">", "expectedValue": "3"},
        {"id": 6, "name": "jsonata", "type": "json-query", "url": "https://f.example", "jsonPath": "$count(items)"},
        {"id": 7, "name": "gewoon", "type": "http", "url": "https://g.example", "authMethod": None},
        {"id": 8, "name": "ping", "type": "ping", "hostname": "h", "basic_auth_user": "x"},
    ]
    [(_, groups)] = parse_import(json.dumps({"version": "1.23.0", "monitorList": mons}))
    rows = {s["name"]: preview_service(s) for s in groups[0][1]}
    assert "basic auth" in rows["basic"]["lost"] and "basic auth" in rows["oud"]["lost"]
    assert "mTLS" in rows["mtls"]["lost"]
    assert "Authorization" in rows["hdr"]["lost"]
    assert "JSON-voorwaarde >" in rows["json"]["lost"] and "$count(items)" in rows["jsonata"]["lost"]
    for name in ("gewoon", "ping"):
        assert "lost" not in rows[name]
    for name, row in rows.items():
        assert row["check"], name  # de check zelf komt wel mee
        assert "geheim" not in json.dumps(row)
    tegels = {s["name"]: s for s in groups[0][1]}
    assert "geheim" not in json.dumps(tegels["basic"]["check"]) + json.dumps(tegels["hdr"]["check"])


async def test_cache_buster(monkeypatch):
    """Nr. 5: elke keer een andere ?_cb=, de rest van het adres blijft."""
    import httpx

    from app.monitoring import checks

    assert "cache_bust" not in clean_check({"type": "tcp", "target": "h:1", "cache_bust": True})
    seen = []

    async def fake(target, check, client=None):
        seen.append(httpx.URL(target))
        return checks.Outcome(True)

    monkeypatch.setattr(checks, "check_http", fake)
    check = clean_check({"type": "http", "target": "https://app.example/health?x=1", "cache_bust": True})
    for _ in range(2):
        assert (await checks._run_check(check, None)).ok
    assert all(u.params["x"] == "1" and u.path == "/health" for u in seen)
    assert len({u.params["_cb"] for u in seen}) == 2
    await checks._run_check(clean_check({"type": "http", "target": "https://app.example/"}), None)
    assert "_cb" not in seen[-1].params
    assert kuma_check({"type": "http", "url": "https://a.example", "cacheBust": True})["cache_bust"] is True
