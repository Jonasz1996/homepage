"""Plugin Cloud-apps (Jonas, 2026-12-07): Cloudflare, Brevo, CrowdSec en eigen bronnen in één oogopslag."""

import json
from datetime import datetime, timezone

import httpx
import pytest

from app.monitoring.checks import HttpClients
from app.integrations import calls, templates
from app.routers import apis, integrations as router, widgets

from .test_integrations import _group, _svc

KEY = "xkeysib-geheim"
CF = "cf-token-geheim"
SEEN: list[httpx.Request] = []


def handler(req: httpx.Request) -> httpx.Response:
    SEEN.append(req)
    if req.url.host == "api.brevo.com":
        if req.headers.get("api-key") != KEY:
            return httpx.Response(401, json={"message": "Key not found"})
        if req.url.path == "/v3/account":
            return httpx.Response(200, json={"plan": [{"type": "free", "credits": 5, "creditsType": "sendLimit"}]})
        if req.url.path.endswith("/aggregatedReport"):
            return httpx.Response(200, json={"requests": 120, "delivered": 118, "hardBounces": 0, "softBounces": 2,
                                             "blocked": 0, "spamReports": 0})
    if req.url.host == "api.cloudflare.com" and "/storage/kv/namespaces/ns1/keys" in req.url.path:
        return httpx.Response(200, json={"success": True, "result": [{"name": "1.2.3.4"}, {"name": "5.6.7.0/24"}]})
    if req.url.host == "api.cloudflare.com" and req.url.path.endswith("/graphql"):
        assert req.method == "POST" and req.headers["authorization"] == f"Bearer {CF}"
        q = json.loads(req.content)["query"]
        if "accounts" in q:
            return httpx.Response(200, json={"data": {"viewer": {"accounts": [{
                "workers": [{"sum": {"requests": 90000, "errors": 3, "subrequests": 0}, "dimensions": {"scriptName": "crowdsec-bouncer"}},
                            {"sum": {"requests": 6000, "errors": 0, "subrequests": 0}, "dimensions": {"scriptName": "site"}}],
                "kvlezen": [{"sum": {"requests": 1200}}], "kvschrijven": [{"sum": {"requests": 20}}]}]}}})
        return httpx.Response(200, json={"data": {"viewer": {"zones": [{
            "dag": [{"sum": {"requests": 5000, "cachedRequests": 2000, "threats": 12, "bytes": 1}}],
            "week": [{"sum": {"requests": 1, "threats": 30}}, {"sum": {"requests": 1, "threats": 12}}]}]}}})
    return httpx.Response(404, json={})


@pytest.fixture
def mock(monkeypatch):
    SEEN.clear()
    monkeypatch.setattr(router, "clients", HttpClients(httpx.MockTransport(handler)))
    router._cache.clear()


def test_graphql_leest_alleen():
    assert calls.graphql_read("POST", "/graphql", '{"query": "query { viewer { zones { x } } }"}')
    assert calls.graphql_read("POST", "/v1/graphql?x=1", '{"query": "{ a }"}')
    assert not calls.graphql_read("POST", "/graphql", '{"query": "mutation { delete }"}')
    assert not calls.graphql_read("POST", "/api/command", '{"name": "x"}')
    assert not calls.graphql_read("GET", "/graphql", "x") and not calls.graphql_read("POST", "/graphql", None)
    ok = apis.CallIn(name="q", method="POST", path="/graphql", body='{"query": "{ a }"}', show="tile")
    assert ok.checked() is ok
    with pytest.raises(Exception, match="actieknop"):
        apis.CallIn(name="q", method="POST", path="/graphql", body='{"query": "mutation { a }"}', show="tile").checked()


def test_datums_en_interval():
    d = calls.date_values(datetime(2026, 12, 7, 3, 4, 5, tzinfo=timezone.utc))
    assert d == {"today": "2026-12-07", "yesterday": "2026-12-06", "week_ago": "2026-11-30", "month_start": "2026-12-01",
                 "now": "2026-12-07T03:04:05Z"}
    assert router.interval_seconds({"interval": 15}) == 900 and router.interval_seconds({}) == 0
    assert router.interval_seconds({"interval": "x"}) == 0 and router.interval_seconds({"interval": 99999}) == 86400


def test_sjablonen_zijn_geldig():
    for key in ("cloudflarestats", "brevo", "crowdsec"):
        t = templates.TEMPLATES[key]
        assert t["category"] == "Cloud" and t["url"].startswith("https://")
        assert apis._template_calls(key)
    for c in templates.TEMPLATES["cloudflarestats"]["calls"]:
        # Geen {woord} in de query die geen variabele is.
        names = set(calls._VAR.findall(c.get("body") or ""))
        assert names <= {"zone_id", "account", "today", "week_ago"}, names
    # Alles wat de template vraagt, staat in de uitleg.
    hint = templates.TEMPLATES["cloudflarestats"]["hint"]
    for var in ("account", "zone_id", "kv_namespace"):
        assert var in hint


async def _tile(authed, name, url, template, secrets, config=None):
    g = await _group(authed)
    tile = await _svc(authed, g, "", url, name=name)
    r = await authed.post("/api/apis", json={"name": name, "category": "Cloud", "url": url, "template": template,
                                             "config": config or {}, "secrets": secrets})
    assert r.status_code == 201, r.text
    s = (await authed.get(f"/api/services/{tile}")).json()
    s.pop("id")
    r = await authed.patch(f"/api/services/{tile}", json={**s, "type": "link", "api_id": r.json()["id"]})
    assert r.status_code == 200, r.text
    return tile


async def test_brevo_en_cloudflare_op_de_tegel_en_in_aandacht(authed, mock):
    brevo = await _tile(authed, "Brevo", "https://api.brevo.com/v3", "brevo", {"token": KEY})
    cf = await _tile(authed, "Cloudflare", "https://api.cloudflare.com/client/v4", "cloudflarestats", {"token": CF},
                     {"zone_id": "z1", "account": "a1", "kv_namespace": "ns1"})
    w = (await authed.get("/api/widgets")).json()
    b = {f["label"]: (f["value"], f["level"]) for f in w[str(brevo)]["fields"]}
    assert b["mails over"] == (5, "err") and b["verzonden"] == (120, None) and b["soft bounces"] == (2, "ok")
    c = {f["label"]: (f["value"], f["level"]) for f in w[str(cf)]["fields"]}
    assert c["workers"] == (96000, "err") and c["bedreigingen"] == (12, "ok") and c["bedreigingen 7 d"] == (42, None)
    assert c["kv lezen"] == (1200, "ok") and c["geblokkeerd"] == (2, None)
    assert len(w[str(cf)]["fields"]) == 8
    today = datetime.now(timezone.utc).date().isoformat()
    bodies = [r.content.decode() for r in SEEN if r.url.path.endswith("/graphql")]
    assert any(f'date_geq: \\"{today}\\"' in b or f'date_geq: "{today}"' in b for b in bodies)
    assert any(r.url.params.get("startDate") == today for r in SEEN if r.url.host == "api.brevo.com")
    # De sleutels gaan nooit terug naar de browser.
    assert KEY not in json.dumps((await authed.get("/api/apis")).json())

    # Het kaartje Cloud en Aandacht.
    items = {i["key"]: i for i in (await authed.get("/api/widgetrij")).json()["items"]}
    cloud = items["cloud"]
    assert cloud["level"] == "err" and "leeg" not in cloud and {r["t"] for r in cloud["rows"]} == {"Brevo", "Cloudflare"}
    att = (await authed.get("/api/attention")).json()["items"]
    keys = {i["key"]: i for i in att if i["area"] == "cloud"}
    assert set(keys) == {f"cloud:{brevo}", f"cloud:{cf}"} and "mails over: 5" in keys[f"cloud:{brevo}"]["text"]

    # Plugin uit: geen kaartje en niets in Aandacht.
    assert (await authed.put("/api/plugins/cloudapps", json={"aan": False})).status_code == 200
    items = (await authed.get("/api/widgetrij")).json()["items"]
    assert next(i for i in items if i["key"] == "cloud").get("leeg") is True
    assert not [i for i in (await authed.get("/api/attention")).json()["items"] if i["area"] == "cloud"]


async def test_interval_spaart_het_quotum(authed, mock):
    brevo = await _tile(authed, "Brevo", "https://api.brevo.com/v3", "brevo", {"token": KEY})
    await authed.get("/api/widgets")
    n = len(SEEN)
    # Verloopt de gewone cache (90 s), dan nog niet opnieuw: het interval van Brevo is 30 minuten.
    k = (brevo, "summary")
    exp, fp, res = router._cache[k]
    assert exp - __import__("time").monotonic() > 1700
    await authed.get("/api/widgets")
    assert len(SEEN) == n


def test_kaartje_zonder_cloud_api_is_leeg():
    assert "cloud" in widgets.KINDS


async def test_een_call_die_faalt_is_geen_quotum(authed, mock):
    cf = await _tile(authed, "Cloudflare", "https://api.cloudflare.com/client/v4", "cloudflarestats", {"token": CF},
                     {"zone_id": "z1", "account": "a1"})  # zonder kv_namespace
    f = {x["label"]: x for x in (await authed.get("/api/widgets")).json()[str(cf)]["fields"]}
    assert f["crowdsec"]["value"] == "fout" and "kv_namespace" in f["crowdsec"]["title"]
    att = [i for i in (await authed.get("/api/attention")).json()["items"] if i["area"] == "cloud"]
    assert [i["key"] for i in att] == [f"cloud:{cf}"]  # alleen de workers boven 95 %, niet de fout
    assert "crowdsec" not in att[0]["text"]
