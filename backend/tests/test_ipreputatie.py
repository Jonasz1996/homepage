"""Plugin IP-reputatie (Jonas, 2026-12-08): CrowdSec CTI, AbuseIPDB en GreyNoise, met 24 uur cache, quotum en
sleutels die nooit terugkomen."""

import json

import httpx
import pytest

from app import secapi

SEEN: list[httpx.Request] = []
MODE = {"abuse": "ok"}


def handler(req: httpx.Request) -> httpx.Response:
    SEEN.append(req)
    assert req.method == "GET"
    host = req.url.host
    if host == "cti.api.crowdsec.net":
        if req.headers.get("x-api-key") != "cs-sleutel-1234":
            return httpx.Response(403, json={"message": "Forbidden"})
        if req.url.path.endswith("/9.9.9.9"):
            return httpx.Response(404, json={"message": "not found"})
        return httpx.Response(200, json={
            "ip": "45.1.2.3", "reputation": "malicious", "scores": {"overall": {"total": 4}},
            "behaviors": [{"name": "ssh:bruteforce", "label": "SSH Bruteforce"}],
            "classifications": {"classifications": [{"name": "scanner", "label": "Scanner"}]},
            "location": {"country": "NL"}, "as_name": "Hoster BV", "history": {"last_seen": "2026-12-07T10:00:00"}},
            headers={"x-ratelimit-remaining": "25"})
    if host == "api.abuseipdb.com":
        if MODE["abuse"] == "429":
            return httpx.Response(429, json={})
        assert req.headers["key"] == "ab-sleutel-5678" and req.url.params["maxAgeInDays"] == "90"
        return httpx.Response(200, json={"data": {"ipAddress": req.url.params["ipAddress"], "abuseConfidenceScore": 87,
                                                   "totalReports": 41, "countryCode": "NL", "isp": "Hoster BV",
                                                   "usageType": "Data Center", "isTor": False}})
    if host == "api.greynoise.io":
        assert "key" not in req.headers  # zonder sleutel
        return httpx.Response(200, json={"ip": "45.1.2.3", "noise": True, "riot": False, "classification": "malicious",
                                         "name": "unknown", "last_seen": "2026-12-07"})
    return httpx.Response(404)


@pytest.fixture
def mock(monkeypatch):
    SEEN.clear()
    MODE["abuse"] = "ok"
    real = httpx.AsyncClient
    monkeypatch.setattr(secapi, "make_client", lambda: real(transport=httpx.MockTransport(handler)))


async def _keys(authed, **extra):
    r = await authed.put("/api/ipreputatie/settings", json={"crowdsec_key": "cs-sleutel-1234",
                                                             "abuseipdb_key": "ab-sleutel-5678", **extra})
    assert r.status_code == 200, r.text
    return r.json()


async def test_sleutels_gemaskeerd(authed, mock):
    out = await _keys(authed)
    assert out["crowdsec_key"] == "••••1234" and out["abuseipdb_key"] == "••••5678" and out["greynoise_key"] == ""
    text = json.dumps(out) + (await authed.get("/api/ipreputatie/settings")).text
    assert "cs-sleutel" not in text and "ab-sleutel" not in text and "_enc" not in text
    # Zonder sleutelveld blijft hij; leeg wist hem.
    out = (await authed.put("/api/ipreputatie/settings", json={"crowdsec_key": ""})).json()
    assert out["crowdsec_key"] == "" and out["abuseipdb_key"] == "••••5678"
    assert (await authed.put("/api/ipreputatie/settings", json={"bronnen": ["shodan"]})).status_code == 422


async def test_drie_bronnen_en_cache(authed, mock):
    await _keys(authed)
    for bad in ("192.168.1.10", "10.0.0.1", "geen ip"):
        assert (await authed.get("/api/ipreputatie", params={"ip": bad})).status_code == 422, bad
    assert SEEN == []  # een privé-adres gaat nooit naar buiten
    d = (await authed.get("/api/ipreputatie", params={"ip": "45.1.2.3"})).json()
    assert d["oordeel"] == "kwaadaardig"
    b = {x["bron"]: x for x in d["bronnen"]}
    assert b["crowdsec"]["data"]["score"] == "malicious, score 4/5" and "SSH Bruteforce" in b["crowdsec"]["data"]["details"]
    assert b["abuseipdb"]["data"]["score"] == "87% kans op misbruik" and b["abuseipdb"]["data"]["oordeel"] == "kwaadaardig"
    assert b["greynoise"]["data"]["oordeel"] == "kwaadaardig"
    # Quotum: CrowdSec 1 van 30 deze maand, en de kop zegt nog 25.
    assert d["quotum"]["crowdsec"] == {"gebruikt": 1, "quotum": 30, "per": "maand", "over": 25, "geldig": True}
    # Tweede keer: uit de cache (24 uur), geen nieuwe oproepen.
    n = len(SEEN)
    await authed.get("/api/ipreputatie", params={"ip": "45.1.2.3"})
    assert len(SEEN) == n
    # Niet gezien = onbekend, geen fout.
    d = (await authed.get("/api/ipreputatie", params={"ip": "9.9.9.9", })).json()
    assert {x["bron"]: x for x in d["bronnen"]}["crowdsec"]["data"]["oordeel"] == "onbekend"


async def test_quotum_op_en_fouten(authed, mock):
    await _keys(authed, crowdsec_quotum=1, bronnen=["crowdsec", "abuseipdb"])
    await authed.get("/api/ipreputatie", params={"ip": "45.1.2.3"})
    MODE["abuse"] = "429"
    n = len(SEEN)
    d = (await authed.get("/api/ipreputatie", params={"ip": "45.1.2.4"})).json()
    b = {x["bron"]: x for x in d["bronnen"]}
    # CrowdSec: quotum op, dus niet gevraagd; AbuseIPDB: 429 als fout, zonder sleutel in de tekst.
    assert "quotum op" in b["crowdsec"]["fout"] and not any(r.url.host == "cti.api.crowdsec.net" for r in SEEN[n:])
    assert b["abuseipdb"]["fout"] == "quotum op (429)" and "ab-sleutel" not in json.dumps(d)
    # Een geweigerde sleutel: ongeldig in het verbruik en het kaartje.
    await authed.put("/api/ipreputatie/settings", json={"crowdsec_key": "fout-sleutel-0000", "crowdsec_quotum": 30})
    d = (await authed.get("/api/ipreputatie", params={"ip": "45.1.2.5"})).json()
    assert {x["bron"]: x for x in d["bronnen"]}["crowdsec"]["fout"] == "sleutel geweigerd (403)"
    w = (await authed.get("/api/widgetrij")).json()["items"]
    row = next(r for r in next(x for x in w if x["key"] == "beveiliging")["rows"] if r["w"] == "ipreputatie")
    assert "sleutel ongeldig" in row["s"] and row["level"] == "warn"


async def test_kijker_en_plugin_uit(authed, mock):
    from .test_alleen_lezen import _kijker
    c, _ = await _kijker(authed)
    try:
        assert (await c.get("/api/ipreputatie", params={"ip": "45.1.2.3"})).status_code == 403
    finally:
        await c.aclose()
    assert (await authed.put("/api/plugins/ipreputatie", json={"aan": False})).status_code == 200
    assert (await authed.get("/api/ipreputatie", params={"ip": "45.1.2.3"})).status_code == 404
