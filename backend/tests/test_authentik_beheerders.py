"""Ronde 15 nr. 4: beheerders en accounts die lang niet inlogden, in het mini dashboard van Authentik."""
from datetime import datetime, timedelta, timezone

import httpx

from app.integrations.authentik import Authentik, idle_users

# Ronde 34 nr. 2: relatief aan vandaag (de integratie rekent met de echte klok; een vaste datum liep af).
NOW = datetime.now(timezone.utc)


def _iso(days):
    return (NOW - timedelta(days=days)).isoformat()


USERS = [
    {"username": "akadmin", "name": "authentik Default Admin", "is_superuser": True, "is_active": True,
     "type": "internal", "last_login": _iso(200)},
    {"username": "jonas", "name": "Jonas", "is_superuser": True, "is_active": True, "type": "internal",
     "last_login": _iso(1)},
    {"username": "gast", "name": "gast", "is_superuser": False, "is_active": True, "type": "external",
     "last_login": None},
    {"username": "homepage", "is_superuser": False, "is_active": True, "type": "service_account", "last_login": None},
    {"username": "oud", "is_superuser": False, "is_active": False, "type": "internal", "last_login": _iso(400)},
]


def test_idle_users():
    assert [u["username"] for u in idle_users(USERS, NOW)] == ["gast", "akadmin"]
    assert idle_users(USERS, NOW, days=300) == [USERS[2]]


def _client(users_status=200):
    def handler(req: httpx.Request):
        p = req.url.path
        if p == "/api/v3/admin/version/":
            return httpx.Response(200, json={"version_current": "2025.10.1"})
        if p == "/api/v3/outposts/instances/":
            return httpx.Response(200, json={"results": []})
        if p == "/api/v3/core/users/" and req.url.params.get("page_size") != "1":
            assert req.url.params.get("is_active") == "true"
            return httpx.Response(users_status, json={"results": USERS} if users_status == 200 else {"detail": "nee"})
        return httpx.Response(403, json={"detail": "nee"})
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_mini_dashboard():
    async with _client() as c:
        d = await Authentik("https://auth.example", {}, {"token": "t"}, c).detail()
    info = {f["label"]: f["value"] for f in d["sections"][0]["items"]}
    assert info["beheerders"] == 2
    by = {s["title"]: s for s in d["sections"]}
    assert [r[0]["v"] for r in by["beheerders"]["rows"]] == ["akadmin (authentik Default Admin)", "jonas (Jonas)"]
    idle = by["actief, maar 90 dagen niet ingelogd"]["rows"]
    assert [r[0]["v"] for r in idle] == ["gast", "akadmin (authentik Default Admin)"]
    assert idle[0][1] == {"v": "nooit", "level": "warn"}


async def test_zonder_recht():
    async with _client(403) as c:
        d = await Authentik("https://auth.example", {}, {"token": "t"}, c).detail()
    assert "beheerders" not in {s["title"] for s in d["sections"]}
