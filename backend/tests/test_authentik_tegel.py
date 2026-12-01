"""Ronde 9 nr. 1: de Authentik-tegel (versie, gebruikers, logins, workers, outposts), nagebootst."""

from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app.integrations import REGISTRY, IntegrationError
from app.integrations.authentik import Authentik, outpost_state
from app.integrations.templates import TEMPLATES
from app.monitoring.integrationchecks import HEALTH

NOW = datetime.now(timezone.utc)


def iso(d: datetime) -> str:
    return d.isoformat().replace("+00:00", "Z")


def api(state: dict):
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request):
        seen.append(req)
        if req.headers.get("authorization") != "Bearer tok":
            return httpx.Response(403, json={"detail": "Token invalid/expired"})
        p = req.url.path
        if p == "/api/v3/admin/version/":
            return httpx.Response(200, json={"version_current": "2025.10.1", "version_latest": state.get("latest", "2025.10.1"),
                                             "outdated": state.get("latest") is not None, "build_hash": "abcdef0123456789"})
        if p == "/api/v3/admin/workers/":
            return httpx.Response(200, json=[{"worker_id": "w"}] * state.get("workers", 1))
        if p == "/api/v3/core/users/":
            if req.url.params["page_size"] != "1":  # de lijst voor beheerders (ronde 15 nr. 4)
                return httpx.Response(200, json={"results": [{"username": "jonas", "is_superuser": True,
                                                              "last_login": iso(NOW)}]})
            return httpx.Response(200, json={"pagination": {"count": 7}, "results": [{}]})
        if p == "/api/v3/events/events/":
            if req.url.params["action"] == "login_failed":
                return httpx.Response(200, json={"results": [{"created": iso(NOW - timedelta(hours=1)),
                                                              "user": {"username": "AnonymousUser"},
                                                              "context": {"username": "jonas"}, "client_ip": "203.0.113.7"},
                                                             {"created": iso(NOW - timedelta(days=2))}]})
            return httpx.Response(200, json={"results": [{"created": iso(NOW - timedelta(minutes=m))} for m in (5, 50, 90)]})
        if p == "/api/v3/outposts/instances/":
            return httpx.Response(200, json={"results": [
                {"pk": "a", "name": "authentik Embedded Outpost", "type": "proxy", "providers": [1, 2, 3]},
                {"pk": "b", "name": "ldap", "type": "ldap", "providers": [4]}]})
        if p == "/api/v3/outposts/instances/a/health/":
            return httpx.Response(200, json=[{"last_seen": iso(NOW - timedelta(seconds=20)), "version": "2025.10.1"}])
        if p == "/api/v3/outposts/instances/b/health/":
            return httpx.Response(200, json=state.get("ldap", []))
        return httpx.Response(404, json={"detail": "Not found."})

    return handler, seen


async def test_tegel_en_mini_dashboard():
    handler, seen = api({"latest": "2025.12.0", "ldap": [{"last_seen": iso(NOW), "version": "2025.10.1"}]})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        a = Authentik("https://auth.example/", {}, {"token": "tok"}, c)
        f = {x["label"]: x for x in await a.summary()}
        assert f["versie"]["value"] == "2025.10.1 (nieuwer: 2025.12.0)" and f["versie"]["level"] == "warn"
        assert f["gebruikers"]["value"] == 7
        assert f["logins 24u"]["value"] == 3
        assert f["mislukt 24u"]["value"] == 1 and f["mislukt 24u"]["level"] == "warn"
        d = await a.detail()
        rows = d["sections"][1]["rows"]
        assert [(r[0]["v"], r[2]["level"], r[5]["v"]) for r in rows] == [
            ("authentik Embedded Outpost", "ok", 3), ("ldap", "ok", 1)]
        assert {i["label"]: i["value"] for i in d["sections"][0]["items"]}["workers"] == 1
        # Ronde 12 nr. 1: de laatste mislukte logins, met de getypte naam en het IP.
        by = {sec["title"]: sec for sec in d["sections"]}
        failed = by["laatste mislukte logins"]
        # Ronde 13 nr. 1: ook de laatste geslaagde logins.
        assert len(by["laatste logins"]["rows"]) == 3 and by["laatste logins"]["columns"] == ["wanneer", "wie", "IP"]
        assert [(r[1]["v"], r[2]["v"]) for r in failed["rows"]] == [("jonas", "203.0.113.7"), ("?", "—")]
        assert await a.health() == {"version": "2025.10.1"}
    # Alleen lezen.
    assert {r.method for r in seen} == {"GET"}


async def test_check_rood_bij_outpost_zonder_verbinding_of_zonder_worker():
    handler, _ = api({"ldap": []})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        a = Authentik("https://auth.example", {}, {"token": "tok"}, c)
        with pytest.raises(IntegrationError, match="Outpost niet verbonden: ldap"):
            await a.health()
    handler, _ = api({"workers": 0, "ldap": [{"last_seen": iso(NOW)}]})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        with pytest.raises(IntegrationError, match="Geen worker"):
            await Authentik("https://auth.example", {}, {"token": "tok"}, c).health()


async def test_fout_token_en_zonder_token():
    handler, _ = api({})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        with pytest.raises(IntegrationError, match="HTTP 403"):
            await Authentik("https://auth.example", {}, {"token": "fout"}, c).summary()
        with pytest.raises(IntegrationError, match="Geheim ontbreekt: token"):
            await Authentik("https://auth.example", {}, {}, c).summary()


def test_outpost_status():
    assert outpost_state({}, [], NOW) == ("niet verbonden", "err")
    old = [{"last_seen": "2026-01-01T10:00:00Z"}]
    assert outpost_state({}, old, NOW) == ("stil sinds 01/01 10:00 UTC", "err")
    assert outpost_state({}, [{"last_seen": iso(NOW), "version_outdated": True}], NOW)[1] == "warn"


def test_geregistreerd():
    assert REGISTRY["authentik"] is Authentik
    assert "authentik" in HEALTH
    assert TEMPLATES["authentik"]["kind"] == "authentik"


async def test_drempel_mislukte_logins():
    """Ronde 11 nr. 6: rood (tegel en check) vanaf failed_err mislukte logins in 24 uur."""
    handler, _ = api({"ldap": [{"last_seen": iso(NOW)}]})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        a = Authentik("https://auth.example", {"failed_err": 1}, {"token": "tok"}, c)
        f = {x["label"]: x for x in await a.summary()}
        assert f["mislukt 24u"]["level"] == "err"
        with pytest.raises(IntegrationError, match="1 mislukte logins in 24 uur"):
            await a.health()
        b = Authentik("https://auth.example", {"failed_err": "x"}, {"token": "tok"}, c)
        assert b.failed_limit() == 25 and await b.health() == {"version": "2025.10.1"}


def test_mislukte_login_rij():
    from app.integrations.authentik import failed_row
    assert [c["v"] for c in failed_row({"user": {"username": "bob"}})] == ["—", "bob", "—"]
    assert failed_row({"context": {"username": {"username": "oud"}}})[1]["v"] == "oud"
    assert failed_row({"context": "x", "user": None})[1]["v"] == "?"
