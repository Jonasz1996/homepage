"""Plugin Zoeken (Jonas, 2026-12-07): Whoogle in de homepage, met meerdere bronnen."""

import json

import httpx
import pytest

from app.routers import zoeken

DDG_HTML = """
<div class="result results_links results_links_deep web-result result--ad">
  <a class="result__a" href="https://ads.example/x">Advertentie</a>
</div>
<div class="result results_links results_links_deep web-result">
  <h2 class="result__title"><a rel="nofollow" class="result__a"
     href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fwww.proxmox.com%2Fen%2F%3Futm_source%3Dddg&amp;rut=abc">Proxmox <b>VE</b></a></h2>
  <a class="result__snippet" href="//duckduckgo.com/l/?uddg=x">Open-source <b>virtualisatie</b> &amp; meer</a>
</div>
<div class="result results_links results_links_deep web-result">
  <h2 class="result__title"><a rel="nofollow" class="result__a"
     href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fpve.proxmox.com%2Fwiki">Proxmox wiki</a></h2>
  <a class="result__snippet">Documentatie</a>
</div>
"""
GOOGLE_HTML = '<div><a href="/url?q=https://forum.proxmox.com/&amp;sa=U&amp;ved=x"><h3 class="x">Forum</h3></a></div>'
SEEN: list[httpx.Request] = []


def handler(req: httpx.Request) -> httpx.Response:
    SEEN.append(req)
    assert "cookie" not in req.headers
    if req.url.host == "html.duckduckgo.com":
        return httpx.Response(200, text=DDG_HTML)
    if req.url.host == "api.search.brave.com":
        if req.headers.get("x-subscription-token") != "BSA-geheim":
            return httpx.Response(401, json={})
        return httpx.Response(200, json={"web": {"results": [
            {"url": "https://www.proxmox.com/en/", "title": "Proxmox - officieel", "description": "Brave"},
            {"url": "https://www.reddit.com/r/Proxmox/?fbclid=1", "title": "r/Proxmox", "description": "<strong>Reddit</strong>"}]}})
    if req.url.host == "zoek.lan":
        return httpx.Response(403, text="forbidden")
    if req.url.host == "www.google.com":
        return httpx.Response(200, text=GOOGLE_HTML)
    return httpx.Response(404)


@pytest.fixture
def mock(monkeypatch):
    SEEN.clear()
    zoeken._cache.clear()
    real = httpx.AsyncClient

    def client(*a, **kw):
        kw["transport"] = httpx.MockTransport(handler)
        return real(*a, **kw)
    monkeypatch.setattr(zoeken.httpx, "AsyncClient", client)


def test_ddg_parser_slaat_advertenties_over():
    rows = zoeken.parse_ddg(DDG_HTML)
    assert [r["title"] for r in rows] == ["Proxmox VE", "Proxmox wiki"]
    assert rows[0]["url"] == "https://www.proxmox.com/en/?utm_source=ddg" and rows[0]["snippet"] == "Open-source virtualisatie & meer"


def test_links_zonder_tracking():
    assert zoeken.clean_url("https://a.be/x?utm_source=y&id=3&gclid=z#top") == "https://a.be/x?id=3"
    assert zoeken.clean_url("javascript:alert(1)") is None and zoeken.clean_url("//b.be") == "https://b.be/"


def test_google_parser():
    assert zoeken.parse_google(GOOGLE_HTML) == [{"url": "https://forum.proxmox.com/", "title": "Forum", "snippet": ""}]


async def test_zoeken_met_meerdere_bronnen(authed, mock):
    r = await authed.get("/api/zoeken", params={"q": "proxmox"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert [x["title"] for x in d["results"]] == ["Proxmox VE", "Proxmox wiki"]
    assert d["results"][0]["url"] == "https://www.proxmox.com/en/" and d["bronnen"][0]["ok"]

    # Brave aan zonder sleutel kan niet; met sleutel wel, en die komt nooit terug.
    r = await authed.put("/api/zoeken/settings", json={"bronnen": ["duckduckgo", "brave"]})
    assert r.status_code == 422
    r = await authed.put("/api/zoeken/settings", json={"bronnen": ["duckduckgo", "brave", "google", "searxng"],
                                                        "searxng": "http://zoek.lan", "brave_key": "BSA-geheim"})
    assert r.status_code == 200, r.text
    assert r.json()["brave"] is True and "BSA-geheim" not in r.text
    assert "BSA-geheim" not in json.dumps((await authed.get("/api/zoeken/settings")).json())
    d = (await authed.get("/api/zoeken", params={"q": "proxmox"})).json()
    first = d["results"][0]
    # Dezelfde pagina van DuckDuckGo en Brave: één resultaat met beide bronnen.
    assert first["url"] == "https://www.proxmox.com/en/" and first["bronnen"] == ["duckduckgo", "brave"]
    assert {x["url"] for x in d["results"]} >= {"https://www.reddit.com/r/Proxmox/", "https://forum.proxmox.com/"}
    st = {s["bron"]: s for s in d["bronnen"]}
    assert st["searxng"]["ok"] is False and "format=json" in st["searxng"]["fout"]
    assert st["google"]["ok"] and st["brave"]["n"] == 2
    # Een tweede keer: uit de cache.
    n = len(SEEN)
    assert (await authed.get("/api/zoeken", params={"q": "Proxmox"})).json()["cache"] is True and len(SEEN) == n
    # De sleutel wissen.
    r = await authed.put("/api/zoeken/settings", json={"bronnen": ["duckduckgo"], "brave_key": ""})
    assert r.json()["brave"] is False


async def test_plugin_uit_en_controles(authed, mock):
    assert (await authed.get("/api/zoeken", params={"q": ""})).status_code == 422
    assert (await authed.put("/api/zoeken/settings", json={"bronnen": ["bing"]})).status_code == 422
    assert (await authed.put("/api/zoeken/settings", json={"bronnen": ["searxng"], "searxng": "http://127.0.0.1"})).status_code == 400
    assert (await authed.put("/api/plugins/zoeken", json={"aan": False})).status_code == 200
    assert (await authed.get("/api/zoeken", params={"q": "x"})).status_code == 404
