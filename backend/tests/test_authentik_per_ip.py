"""Ronde 13 nr. 2: mislukte logins per IP, en de events één keer per tegel opvragen."""
from datetime import datetime, timedelta, timezone

import httpx

from app.integrations.authentik import Authentik, by_ip

NOW = datetime.now(timezone.utc)


def ev(ip, name=None, hours=1):
    e = {"created": (NOW - timedelta(hours=hours)).isoformat(), "client_ip": ip}
    if name:
        e["context"] = {"username": name}
    return e


def test_per_ip():
    events = [ev("203.0.113.7", f"u{i}") for i in range(6)] + [ev("198.51.100.1", "jonas"), ev("198.51.100.1", "jonas"),
                                                              ev(None)]
    rows = [[c["v"] for c in r] for r in by_ip(events)]
    assert rows[0] == ["203.0.113.7", 6, "u0, u1, u2, u3, u4 …"]
    assert rows[1] == ["198.51.100.1", 2, "jonas"]
    assert rows[2] == ["—", 1, "—"]
    assert by_ip(events)[0][1]["level"] == "warn" and by_ip(events)[1][1]["level"] is None
    assert len(by_ip([ev(f"10.0.0.{i}") for i in range(9)])) == 5


async def test_detail_vraagt_de_events_een_keer():
    calls = []

    def handler(req: httpx.Request):
        p = req.url.path
        if p == "/api/v3/admin/version/":
            return httpx.Response(200, json={"version_current": "2025.10.1"})
        if p == "/api/v3/events/events/":
            calls.append((req.url.params["action"], req.url.params["page_size"]))
            if req.url.params["action"] == "login_failed":
                return httpx.Response(200, json={"results": [ev("203.0.113.7", "x"), ev("203.0.113.7", "y", hours=30)]})
            return httpx.Response(200, json={"results": []})
        if p == "/api/v3/outposts/instances/":
            return httpx.Response(200, json={"results": []})
        return httpx.Response(404, json={"detail": "Not found."})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        d = await Authentik("https://auth.example", {}, {"token": "t"}, c).detail()
    by = {s["title"]: s for s in d["sections"]}
    assert [[x["v"] for x in r] for r in by["mislukte logins per IP (24 uur)"]["rows"]] == [["203.0.113.7", 1, "x"]]
    assert calls.count(("login_failed", "500")) == 1 and calls.count(("login", "500")) == 1
