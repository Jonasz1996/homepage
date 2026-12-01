"""Ronde 14 nr. 6: mislukte systeemtaken van Authentik in het mini dashboard, voor nieuwe en oude versies."""
import httpx

from app.integrations.authentik import Authentik, task_failed

NEW = {"results": [
    {"uid": "thuis", "actor_name": "authentik.sources.ldap.tasks.ldap_sync", "aggregated_status": "error",
     "mtime": "2026-12-01T00:10:00Z", "messages": [{"event": "begin"}, {"event": "LDAP: verbinding geweigerd"}]},
    {"actor_name": "authentik.blueprints.v1.tasks.apply", "aggregated_status": "done", "mtime": "2026-12-01T00:11:00Z"},
    {"actor_name": "authentik.outposts.tasks.outpost_send_update", "aggregated_status": "rejected",
     "mtime": "2026-12-01T00:20:00Z"},
]}
OLD = [{"name": "clean_expired_models", "full_name": "clean_expired_models", "status": "error",
        "finish_timestamp": "2026-11-30T23:00:00Z", "messages": ["kapot"]},
       {"name": "ok", "status": "successful"}]


def _client(paths: dict):
    def handler(req: httpx.Request):
        p = req.url.path
        if p == "/api/v3/admin/version/":
            return httpx.Response(200, json={"version_current": "2025.10.1"})
        if p == "/api/v3/outposts/instances/":
            return httpx.Response(200, json={"results": []})
        if p in paths:
            code, body = paths[p]
            return httpx.Response(code, json=body)
        return httpx.Response(404, json={"detail": "Not found."})
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_task_failed():
    assert task_failed({"status": "successful"}) is None
    t = task_failed(NEW["results"][0])
    assert t["name"] == "authentik.sources.ldap.tasks.ldap_sync (thuis)" and t["message"] == "LDAP: verbinding geweigerd"
    assert task_failed(OLD[0])["message"] == "kapot"


async def test_nieuwe_versie():
    async with _client({"/api/v3/tasks/tasks/": (200, NEW)}) as c:
        a = Authentik("https://auth.example", {}, {"token": "t"}, c)
        tasks = await a.failed_tasks()
        assert [t["name"].split(".")[-1] for t in tasks] == ["outpost_send_update", "ldap_sync (thuis)"]
        d = await a.detail()
    info = {f["label"]: f for f in d["sections"][0]["items"]}
    assert info["mislukte taken"]["value"] == 2 and info["mislukte taken"]["level"] == "warn"
    table = next(s for s in d["sections"] if s["title"] == "mislukte taken")
    assert len(table["rows"]) == 2


async def test_oude_versie():
    async with _client({"/api/v3/events/system_tasks/": (200, OLD)}) as c:
        tasks = await Authentik("https://auth.example", {}, {"token": "t"}, c).failed_tasks()
    assert [t["name"] for t in tasks] == ["clean_expired_models"]


async def test_geen_recht_of_onbekend():
    async with _client({"/api/v3/tasks/tasks/": (403, {"detail": "nee"})}) as c:
        a = Authentik("https://auth.example", {}, {"token": "t"}, c)
        assert await a.failed_tasks() is None
        d = await a.detail()
    assert "mislukte taken" not in {f["label"] for f in d["sections"][0]["items"]}
    async with _client({}) as c:
        assert await Authentik("https://auth.example", {}, {"token": "t"}, c).failed_tasks() is None


async def test_niets_mislukt():
    async with _client({"/api/v3/tasks/tasks/": (200, {"results": [NEW["results"][1]]})}) as c:
        d = await Authentik("https://auth.example", {}, {"token": "t"}, c).detail()
    info = {f["label"]: f for f in d["sections"][0]["items"]}
    assert info["mislukte taken"]["value"] == 0 and info["mislukte taken"]["level"] == "ok"
    assert all(s["title"] != "mislukte taken" for s in d["sections"])
