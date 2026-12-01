"""Ronde 20 nr. 6: verdachte verzoeken, configuratiefouten en uitzonderingen van Authentik (24 uur) in het mini
dashboard."""
from datetime import datetime, timedelta, timezone

import httpx

from app.integrations.authentik import Authentik

NOW = datetime.now(timezone.utc)


def _ts(minutes: int) -> str:
    return (NOW - timedelta(minutes=minutes)).isoformat()


EVENTS = {
    "suspicious_request": [{"action": "suspicious_request", "created": _ts(5), "client_ip": "203.0.113.9",
                            "user": {"username": "AnonymousUser"}, "context": {"message": "Ongeldige token"}},
                           {"action": "suspicious_request", "created": _ts(60 * 30), "context": {}}],  # te oud
    "configuration_error": [{"action": "configuration_error", "created": _ts(10),
                             "context": {"message": "Geen flow voor deze app"}}],
    "system_exception": [{"action": "system_exception", "created": _ts(1), "context": {"exception": "KeyError"}}],
}


def _client(events: dict | None, code: int = 200):
    def handler(req: httpx.Request):
        p = req.url.path
        if p == "/api/v3/admin/version/":
            return httpx.Response(200, json={"version_current": "2025.10.1"})
        if p == "/api/v3/outposts/instances/":
            return httpx.Response(200, json={"results": []})
        if p == "/api/v3/events/events/":
            if events is None:
                return httpx.Response(code, json={"detail": "nee"})
            return httpx.Response(200, json={"results": events.get(req.url.params["action"], [])})
        return httpx.Response(404, json={"detail": "Not found."})
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def _detail(events, code=200):
    async with _client(events, code) as c:
        d = await Authentik("https://auth.example", {}, {"token": "t"}, c).detail()
    return {f["label"]: f for f in d["sections"][0]["items"]}, {s["title"]: s for s in d["sections"]}


async def test_verdacht():
    info, sections = await _detail(EVENTS)
    assert (info["verdacht 24u"]["value"], info["verdacht 24u"]["level"]) == (3, "warn")
    rows = sections["verdacht en fouten (24 uur)"]["rows"]
    assert [r[1]["v"] for r in rows] == ["uitzondering", "verdacht verzoek", "configuratiefout"]
    assert [r[4]["v"] for r in rows] == ["KeyError", "Ongeldige token", "Geen flow voor deze app"]
    assert rows[1][3]["v"] == "203.0.113.9"


async def test_niets_verdacht():
    info, sections = await _detail({})
    assert (info["verdacht 24u"]["value"], info["verdacht 24u"]["level"]) == (0, "ok")
    assert "verdacht en fouten (24 uur)" not in sections


async def test_geen_recht():
    info, sections = await _detail(None, 403)
    assert "verdacht 24u" not in info and "verdacht en fouten (24 uur)" not in sections


async def test_inloggen_als_ander_en_policyfouten():
    """Ronde 21 nr. 6."""
    events = {"impersonation_started": [{"action": "impersonation_started", "created": _ts(3),
                                         "user": {"username": "akadmin"},
                                         "context": {"user": {"username": "jonas"}}}],
              "policy_exception": [{"action": "policy_exception", "created": _ts(7),
                                    "context": {"message": "NameError: x"}}],
              "property_mapping_exception": [{"action": "property_mapping_exception", "created": _ts(9),
                                              "context": {"message": "KeyError: 'groups'"}}]}
    info, sections = await _detail(events)
    assert info["verdacht 24u"]["value"] == 3
    rows = sections["verdacht en fouten (24 uur)"]["rows"]
    assert [r[1]["v"] for r in rows] == ["inloggen als ander", "fout in policy", "fout in property mapping"]
    assert [r[4]["v"] for r in rows] == ["als jonas", "NameError: x", "KeyError: 'groups'"]
    assert rows[0][2]["v"] == "akadmin"
