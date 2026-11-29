"""Projectstatus: tegel, mini dashboard en check, tegen een nagebootste GitHub REST-API (velden zoals GitHub ze geeft)."""

import httpx
import pytest

from app.integrations import REGISTRY, IntegrationError
from app.integrations import projectstatus as ps
from app.integrations.projectstatus import ProjectStatus, parse_repos
from app.models import Service
from app.monitoring import integrationchecks as ic
from app.monitoring.checks import HttpClients
from app.routers import integrations as router

from .test_integrations import _group, _svc
from .test_meldingen_onderhoud import _db

TOKEN = "github_pat_leesrecht0123456789abcdef"


def _pr(nr, title, merged=None, draft=False, created="2026-11-20T10:00:00Z"):
    return {"number": nr, "title": title, "merged_at": merged, "draft": draft, "created_at": created,
            "user": {"login": "Jonasz1996"}, "html_url": f"https://github.com/x/pull/{nr}"}


class FakeGitHub:
    def __init__(self):
        self.requests: list[httpx.Request] = []
        self.deploy_state = "success"
        self.run_conclusion = "success"
        self.revoked = False
        self.repos = {
            "Jonasz1996/homepage": {
                "release": {"tag_name": "v1.2.0", "name": "1.2.0", "published_at": "2026-11-28T12:00:00Z",
                            "html_url": "https://github.com/Jonasz1996/homepage/releases/tag/v1.2.0"},
                "closed": [_pr(55, "Accountherstel", "2026-11-23T22:00:00Z"), _pr(54, "Gesloten zonder merge"),
                           _pr(56, "Agenda", "2026-11-24T08:00:00Z")],
                "open": [_pr(57, "Projectstatus"), _pr(58, "Proef", draft=True, created="2026-11-21T10:00:00Z")],
                "deployments": [{"id": 7, "environment": "production", "ref": "main",
                                 "created_at": "2026-11-28T12:05:00Z"}],
            },
            "Jonasz1996/vaultx": {"release": None, "closed": [_pr(9, "Stats", "2026-11-22T09:00:00Z")], "open": [],
                                  "deployments": []},
        }

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.requests.append(req)
        assert req.method == "GET" and req.url.host == "api.github.com"
        if self.revoked:
            return httpx.Response(401, json={"message": "Bad credentials"})
        p = req.url.path
        if p == "/rate_limit":
            return httpx.Response(200, json={"resources": {"core": {"limit": 5000, "remaining": 4990}}})
        parts = p.split("/")
        full = "/".join(parts[2:4])
        if parts[1] != "repos" or full not in self.repos:
            return httpx.Response(404, json={"message": "Not Found"})
        r = self.repos[full]
        rest = "/".join(parts[4:])
        if rest == "":
            return httpx.Response(200, json={"full_name": full, "default_branch": "main", "private": False,
                                             "html_url": f"https://github.com/{full}",
                                             "pushed_at": "2026-11-28T12:00:00Z"})
        if rest == "releases/latest":
            return httpx.Response(200, json=r["release"]) if r["release"] else httpx.Response(404, json={"message": "Not Found"})
        if rest == "pulls":
            state = req.url.params["state"]
            return httpx.Response(200, json=r["closed"] if state == "closed" else r["open"])
        if rest == "deployments":
            return httpx.Response(200, json=r["deployments"])
        if rest == "deployments/7/statuses":
            return httpx.Response(200, json=[{"state": self.deploy_state, "created_at": "2026-11-28T12:10:00Z",
                                              "log_url": "https://github.com/Jonasz1996/homepage/actions/runs/1"}])
        if rest == "actions/runs":
            assert req.url.params["branch"] == "main"
            return httpx.Response(200, json={"workflow_runs": [{
                "name": "CI", "status": "completed", "conclusion": self.run_conclusion, "head_branch": "main",
                "updated_at": "2026-11-22T09:10:00Z", "html_url": "https://github.com/Jonasz1996/vaultx/actions/runs/2"}]})
        return httpx.Response(404, json={"message": "Not Found"})


@pytest.fixture
def gh(monkeypatch):
    fake = FakeGitHub()
    http = HttpClients(httpx.MockTransport(fake))
    monkeypatch.setattr(router, "clients", http)
    router._cache.clear()
    ps._CACHE.clear()
    yield fake, http
    ps._CACHE.clear()


async def _api(authed, repos="Jonasz1996/homepage, https://github.com/Jonasz1996/vaultx.git", token=TOKEN, **config) -> int:
    r = await authed.post("/api/apis", json={"name": "GitHub", "category": "Overig", "kind": "projectstatus",
                                             "url": "https://api.github.com", "config": {"repos": repos, **config},
                                             "secrets": {"token": token} if token else {}})
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def _tile(authed, g, api) -> int:
    sid = await _svc(authed, g, "link", "https://github.com/Jonasz1996", name="Projecten")
    assert (await authed.post(f"/api/apis/{api}/tiles", json={"service_ids": [sid]})).json()["changed"] == 1
    return sid


def _fields(w):
    return {f["label"]: f for f in w["fields"]}


def test_parse_repos():
    assert parse_repos("a/b, https://github.com/c/d.git\nA/B; github.com/e/f/pulls") == ["a/b", "c/d", "e/f"]
    assert parse_repos(["x/y"]) == ["x/y"]
    with pytest.raises(IntegrationError):
        parse_repos("geenrepo")
    assert REGISTRY["projectstatus"] is ProjectStatus


def test_github_url_as_address():
    i = ProjectStatus("https://github.com/Jonasz1996/homepage", {}, {}, None)
    assert i.base == "https://api.github.com" and i.repos == ["Jonasz1996/homepage"]
    i = ProjectStatus("https://github.com/Jonasz1996", {}, {}, None)
    assert i.owner == "Jonasz1996" and not i.repos


async def test_tile_and_mini_dashboard(authed, gh):
    fake, _ = gh
    g = await _group(authed)
    sid = await _tile(authed, g, await _api(authed))

    f = _fields((await authed.get("/api/widgets")).json()[str(sid)])
    assert f["homepage"]["value"].startswith("v1.2.0 (") and "2 PR · gelukt" in f["homepage"]["value"]
    assert f["homepage"]["level"] == "ok"
    # Geen release: de laatste merge; geen deployments: de laatste Actions-run op main.
    assert f["vaultx"]["value"].startswith("#9 (") and "0 PR · gelukt" in f["vaultx"]["value"]
    assert "token" not in f
    assert all(r.method == "GET" for r in fake.requests)
    assert fake.requests[0].headers["authorization"] == f"Bearer {TOKEN}"

    # Opnieuw: uit de cache, GitHub niet opnieuw gevraagd.
    n = len(fake.requests)
    await authed.get("/api/widgets", params={"vers": 1})
    d = (await authed.get(f"/api/services/{sid}/integration")).json()
    assert [r.url.path for r in fake.requests[n:]] == ["/rate_limit"]

    secs = {s["title"]: s for s in d["sections"]}
    home = secs["repo's"]["rows"][0]
    assert home[0] == {"v": "Jonasz1996/homepage", "level": None, "href": "https://github.com/Jonasz1996/homepage"}
    assert home[2]["v"].startswith("#56 Agenda")  # de nieuwste merge, niet de gesloten PR zonder merge
    assert home[3] == {"v": "2", "level": "warn"} and home[5] == {"v": "gelukt", "level": "ok"}
    prs = secs["open pull requests"]["rows"]
    assert [r[1]["v"] for r in prs] == ["#58 Proef", "#57 Projectstatus"] and prs[0][4]["v"] == "concept"  # nieuwste eerst
    up = {r[0]["v"]: r for r in secs["laatste uitrol per repo"]["rows"]}
    assert up["homepage"][1]["v"] == "deployment" and up["homepage"][2]["v"] == "production"
    assert up["vaultx"][1]["v"] == "Actions-run" and up["vaultx"][2]["v"] == "CI"
    info = {i["label"]: i["value"] for i in secs["GitHub"]["items"]}
    assert info["limiet GitHub"] == "4990/5000 over dit uur" and info["token"] == "ingevuld"
    assert TOKEN not in str(d)


async def test_one_repo_tile(authed, gh):
    g = await _group(authed)
    sid = await _tile(authed, g, await _api(authed, repos="Jonasz1996/homepage", token=""))
    f = _fields((await authed.get("/api/widgets")).json()[str(sid)])
    assert f["release"]["value"].startswith("v1.2.0 · ")
    assert f["laatste merge"]["value"].startswith("#56 · ")
    assert f["open PR's"]["value"] == "2"
    assert f["uitrol"]["value"].startswith("gelukt · ") and f["uitrol"]["level"] == "ok"
    assert f["token"]["level"] == "warn"


async def test_check_red_on_failed_uitrol_and_bad_token(authed, gh):
    fake, http = gh
    g = await _group(authed)
    sid = await _tile(authed, g, await _api(authed))
    agen, db = await _db()
    assert (await ic.check_api(db, await db.get(Service, sid), {"type": "api"}, http)).ok

    fake.deploy_state = "failure"
    ps._CACHE.clear()
    out = await ic.check_api(db, await db.get(Service, sid), {"type": "api"}, http)
    assert not out.ok and "Jonasz1996/homepage: uitrol production mislukt" in out.error

    fake.revoked = True
    ps._CACHE.clear()
    out = await ic.check_api(db, await db.get(Service, sid), {"type": "api"}, http)
    assert not out.ok and "weigert het token" in out.error and TOKEN not in out.error
    await db.close()


async def test_alert_failed_off_and_unknown_repo(authed, gh):
    fake, http = gh
    fake.run_conclusion = "failure"
    g = await _group(authed)
    sid = await _tile(authed, g, await _api(authed, repos="Jonasz1996/vaultx, Jonasz1996/bestaatniet",
                                             alert_failed="false"))
    f = _fields((await authed.get("/api/widgets")).json()[str(sid)])
    assert f["vaultx"]["level"] == "err" and "mislukt" in f["vaultx"]["value"]
    assert f["bestaatniet"]["level"] == "err" and "niet gevonden" in f["bestaatniet"]["value"]
    agen, db = await _db()
    out = await ic.check_api(db, await db.get(Service, sid), {"type": "api"}, http)
    # De mislukte run telt niet (alert_failed uit), de onbekende repo wel.
    assert not out.ok and "bestaatniet" in out.error and "uitrol" not in out.error
    await db.close()


async def test_stale_copy_when_github_is_away(gh):
    fake, http = gh
    i = ProjectStatus("https://api.github.com", {"repos": "Jonasz1996/vaultx"}, {"token": TOKEN}, http.get(False))
    data, _, warn = await i.fetch()
    assert warn is None and data[0]["merge"]["nr"] == 9
    fake.revoked = True
    data, _, warn = await i.fetch(force=True)
    assert data[0]["merge"]["nr"] == 9 and "weigert het token" in warn
