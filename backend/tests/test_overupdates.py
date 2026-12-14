"""Plugin Over & updates (Jonas, 2026-12-13): versie, releases van GitHub met notes, instelbare links, en de
zelfupdate (een aanvraag voor homepage-zelfupdate, nooit op ClusterForge)."""

import json
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from app.config import get_settings
from app.routers import overupdates as ou

ROOT = Path(__file__).resolve().parents[2]
SEEN: list[httpx.Request] = []
STATE = {"mode": "ok"}

RELEASES = [
    {"tag_name": "v1.1.0", "name": "Homepage 1.1", "body": "## Nieuw\n- **Over & updates**", "draft": False,
     "prerelease": False, "published_at": "2026-12-10T10:00:00Z", "target_commitish": "main", "html_url": "https://github.com/acme/hp/releases/v1.1.0"},
    {"tag_name": "v1.2.0-rc1", "name": "", "body": "rc", "draft": False, "prerelease": True,
     "published_at": "2026-12-12T10:00:00Z", "html_url": "https://github.com/acme/hp/releases/v1.2.0-rc1"},
    {"tag_name": "v1.0.0", "name": "1.0", "body": "eerste", "draft": False, "prerelease": False,
     "published_at": "2026-11-01T10:00:00Z", "html_url": "javascript:alert(1)"},
    {"tag_name": "v9.9.9", "name": "concept", "body": "", "draft": True, "prerelease": False},
    {"tag_name": "main; rm -rf /", "name": "kwaad", "body": "", "draft": False, "prerelease": False},
]


def handler(req: httpx.Request) -> httpx.Response:
    SEEN.append(req)
    assert req.method == "GET"
    if STATE["mode"] == "down":
        raise httpx.ConnectError("geen route")
    if STATE["mode"] == "404":
        return httpx.Response(404, json={"message": "Not Found"})
    return httpx.Response(200, json=RELEASES)


@pytest.fixture
def env(monkeypatch, tmp_path):
    SEEN.clear()
    STATE["mode"] = "ok"
    real = httpx.AsyncClient
    monkeypatch.setattr(ou, "make_client", lambda: real(transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(ou, "CF_MARKERS", (tmp_path / "cf-homepage",))
    monkeypatch.setattr(ou, "git_origin", lambda: "https://github.com/acme/hp.git")
    monkeypatch.setattr(ou, "_last_check", {"at": 0.0})
    s = get_settings()
    vf = tmp_path / "versie"
    vf.write_text("versie=v1.0.0\ncommit=" + "a" * 40 + "\nkanaal=stabiel\ndatum=2026-11-02T10:00:00+01:00\n")
    monkeypatch.setattr(s, "version_file", vf)
    monkeypatch.setattr(s, "zelfupdate_dir", tmp_path / "zelfupdate")
    monkeypatch.setattr(s, "release_repo", "")
    monkeypatch.setattr(s, "docs_url", "")
    monkeypatch.setattr(s, "koffie_url", "")
    monkeypatch.setattr(s, "sponsor_url", "")
    monkeypatch.setattr(s, "beheerd_door", "")
    return tmp_path


def test_versies_vergelijken():
    assert ou.newer("v1.1.0", "v1.0.0") is True
    assert ou.newer("v1.0.0", "v1.0.0") is False
    # git describe: 12 commits verder dan v1.0.0 is niet ouder dan v1.0.0, wel dan v1.0.1.
    assert ou.newer("v1.0.0", "v1.0.0-12-gabc1234") is False
    assert ou.newer("v1.0.1", "v1.0.0-12-gabc1234") is True
    assert ou.newer("v1.2.0", "v1.2.0-rc1") is True
    assert ou.newer("v1.2.0-rc1", "v1.1.9") is True
    assert ou.newer("v1.0.10", "v1.0.9") is True
    assert ou.newer("v1.1.0", "abc1234") is None


def test_repo_lezen():
    for v in ("acme/hp", "https://github.com/acme/hp", "https://github.com/acme/hp.git", "git@github.com:acme/hp.git"):
        assert ou.parse_repo(v)["api"] == "https://api.github.com/repos/acme/hp/releases", v
    gitea = ou.parse_repo("https://git.example.org/api/v1/repos/acme/hp/releases")
    assert gitea["api"].endswith("/releases")
    for bad in ("", "acme", "http://github.com/acme/hp", "https://user:pw@git.example.org/x/releases", "a b/c",
                "file:///etc/passwd", "https://github.com/acme/hp/../x"):
        assert ou.parse_repo(bad) is None, bad


async def test_over_toont_versie_en_nieuwe_release(authed, env):
    r = await authed.get("/api/over")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["versie"]["versie"] == "v1.0.0" and d["versie"]["kanaal"] == "stabiel"
    assert d["versie"]["beheerd_door"] is None
    assert d["repo"]["naam"] == "acme/hp" and d["repo_bron"] == "origin"
    assert d["docs_url"] == "https://github.com/acme/hp#readme" and d["koffie_url"] == ""
    tags = [x["tag"] for x in d["releases"]]
    # Geen concepten, geen voorlopige (standaard), geen tag die geen versie is; nieuwste eerst.
    assert tags == ["v1.1.0", "v1.0.0"]
    assert d["nieuwe"] == ["v1.1.0"] and d["update_beschikbaar"]
    assert d["releases"][0]["notes"].startswith("## Nieuw")
    assert d["releases"][1]["url"] == ""  # geen javascript:-link
    assert d["releases"][0]["branch"] == "main" and d["releases"][1]["branch"] == ""
    assert d["zelfupdate"]["kan"] is False and d["zelfupdate"]["reden"] == "niet_geinstalleerd"
    # Uit de cache: geen tweede verzoek naar GitHub.
    await authed.get("/api/over")
    assert len(SEEN) == 1
    assert (await authed.post("/api/over/controleren")).status_code == 200
    assert len(SEEN) == 2
    assert (await authed.post("/api/over/controleren")).status_code == 429


async def test_github_onbereikbaar_houdt_de_vorige_lijst(authed, env):
    await authed.get("/api/over")
    STATE["mode"] = "down"
    r = await authed.post("/api/over/controleren")
    d = r.json()
    assert d["fout"] and [x["tag"] for x in d["releases"]] == ["v1.1.0", "v1.0.0"]


async def test_instellingen(authed, env):
    body = {"repo": "neworg/homepage", "docs_url": "https://docs.example.org", "koffie_url": "https://buymeacoffee.com/x",
            "cf_url": "http://192.0.2.5:8080", "voorlopig": True}
    r = await authed.put("/api/over/instellingen", json=body)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["repo"]["naam"] == "neworg/homepage" and d["repo_bron"] == "venster"
    assert d["docs_url"] == "https://docs.example.org" and d["koffie_url"] == "https://buymeacoffee.com/x"
    assert d["instellingen"]["cf_url"] == "http://192.0.2.5:8080"
    assert SEEN[-1].url.path == "/repos/neworg/homepage/releases"
    assert "v1.2.0-rc1" in [x["tag"] for x in d["releases"]]
    for bad in ({"repo": "niet goed"}, {"koffie_url": "http://x.example"}, {"docs_url": "javascript:alert(1)"},
                {"cf_url": "javascript:alert(1)"}):
        assert (await authed.put("/api/over/instellingen", json={**body, **bad})).status_code == 422, bad


async def test_env_standaard_en_venster_wint(authed, env, monkeypatch):
    monkeypatch.setattr(get_settings(), "release_repo", "envorg/hp")
    monkeypatch.setattr(get_settings(), "koffie_url", "https://ko-fi.com/env")
    d = (await authed.get("/api/over")).json()
    assert d["repo"]["naam"] == "envorg/hp" and d["repo_bron"] == "homepage.env" and d["koffie_url"].endswith("/env")


async def test_clusterforge_geen_knop(authed, env, monkeypatch):
    monkeypatch.setattr(get_settings(), "beheerd_door", "clusterforge")
    (env / "zelfupdate" / "aanvraag.d").mkdir(parents=True)
    d = (await authed.get("/api/over")).json()
    assert d["versie"]["beheerd_door"] == "clusterforge"
    assert d["zelfupdate"] == {**d["zelfupdate"], "kan": False, "reden": "clusterforge"}
    r = await authed.post("/api/over/update", json={"tag": "v1.1.0"})
    assert r.status_code == 409 and "ClusterForge" in r.json()["detail"]
    assert not (env / "zelfupdate" / "aanvraag.d" / "aanvraag").exists()


async def test_clusterforge_aan_de_map_herkend(authed, env, monkeypatch):
    (env / "cf-homepage").mkdir()
    d = (await authed.get("/api/over")).json()
    assert d["versie"]["beheerd_door"] == "clusterforge"


async def test_docker_geen_knop(authed, env, monkeypatch):
    monkeypatch.setattr(get_settings(), "beheerd_door", "docker")
    (env / "zelfupdate" / "aanvraag.d").mkdir(parents=True)
    d = (await authed.get("/api/over")).json()
    assert d["versie"]["beheerd_door"] == "docker"
    assert d["zelfupdate"]["kan"] is False and d["zelfupdate"]["reden"] == "docker"
    r = await authed.post("/api/over/update", json={"tag": "v1.1.0"})
    assert r.status_code == 409 and "docker compose pull" in r.json()["detail"]
    assert not (env / "zelfupdate" / "aanvraag.d" / "aanvraag").exists()


async def test_zelfupdate_aanvraag(authed, env):
    inbox = env / "zelfupdate" / "aanvraag.d"
    inbox.mkdir(parents=True)
    assert (await authed.get("/api/over")).json()["zelfupdate"]["kan"] is True
    # Alleen een bekende, nieuwere release.
    assert (await authed.post("/api/over/update", json={"tag": "v9.9.9"})).status_code == 422
    assert (await authed.post("/api/over/update", json={"tag": "v1.0.0"})).status_code == 422
    assert (await authed.post("/api/over/update", json={"tag": "main; rm -rf /"})).status_code == 422
    r = await authed.post("/api/over/update", json={"tag": "v1.1.0"})
    assert r.status_code == 200, r.text
    text = (inbox / "aanvraag").read_text()
    assert "tag=v1.1.0\n" in text and "door=jonas\n" in text
    assert list(inbox.iterdir()) == [inbox / "aanvraag"]
    # Een update die loopt: geen tweede.
    (env / "zelfupdate" / "status.json").write_text(json.dumps(
        {"toestand": "bezig", "stap": "installeren", "tag": "v1.1.0", "start": datetime.now(timezone.utc).isoformat()}))
    assert (await authed.post("/api/over/update", json={"tag": "v1.1.0"})).status_code == 409
    (env / "zelfupdate" / "log").write_text("==> \x1b[1mZelfupdate\x1b[0m\nregel 2\n")
    s = (await authed.get("/api/over/update")).json()
    assert s["bezig"] and s["log"] == ["==> Zelfupdate", "regel 2"]
    # Blijft een update te lang "bezig" staan (gestopt), dan mag een nieuwe.
    old = (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat()
    (env / "zelfupdate" / "status.json").write_text(json.dumps({"toestand": "bezig", "start": old}))
    assert (await authed.post("/api/over/update", json={"tag": "v1.1.0"})).status_code == 200


async def test_plugin_uit(authed, env):
    r = await authed.put("/api/plugins/overupdates", json={"aan": False})
    assert r.status_code == 200
    assert (await authed.get("/api/over")).status_code == 404


def test_git_head_zonder_git(tmp_path, monkeypatch):
    g = tmp_path / ".git"
    (g / "refs" / "heads").mkdir(parents=True)
    (g / "HEAD").write_text("ref: refs/heads/main\n")
    (g / "packed-refs").write_text("# pack-refs\n" + "b" * 40 + " refs/heads/main\n")
    monkeypatch.setattr(ou, "_git_dir", lambda: g)
    assert ou.git_head() == "b" * 40
    (g / "refs" / "heads" / "main").write_text("c" * 40 + "\n")
    assert ou.git_head() == "c" * 40
    (g / "HEAD").write_text("d" * 40 + "\n")
    assert ou.git_head() == "d" * 40
    (g / "config").write_text('[core]\n\tbare = false\n[remote "origin"]\n\turl = https://github.com/acme/hp\n')
    assert ou.git_origin() == "https://github.com/acme/hp"


def test_installer_zet_de_zelfupdate_klaar():
    inst = (ROOT / "deploy" / "install.sh").read_text()
    assert "/usr/local/sbin/homepage-zelfupdate" in inst and "homepage-zelfupdate.path" in inst
    assert "/var/lib/homepage-zelfupdate/aanvraag.d" in inst
    api = (ROOT / "deploy" / "homepage-api.service").read_text()
    assert "ReadWritePaths=-/var/lib/homepage-zelfupdate/aanvraag.d" in api
    path = (ROOT / "deploy" / "homepage-zelfupdate.path").read_text()
    assert "PathExists=/var/lib/homepage-zelfupdate/aanvraag.d/aanvraag" in path
    zu = (ROOT / "deploy" / "zelfupdate.sh").read_text()
    # De code komt altijd van de eigen origin, nooit van een adres uit de aanvraag.
    assert 'fetch -q origin "refs/tags/$TAG:refs/tags/$TAG"' in zu and "homepage-terugzetten --ja" in zu
    assert "cf-homepage" in zu


@pytest.mark.parametrize(("tag", "ok"), [("v1.2.3", True), ("1.2.3", True), ("v1.2.3-rc.1", True), ("main", False),
                                    ("v1.2.3;id", False), ("v1.2.3 x", False), ("-v1.2.3", False)])
def test_zelfupdate_script_tag_controle(tag, ok):
    # Dezelfde regex als in zelfupdate.sh, uitgevoerd in bash.
    zu = (ROOT / "deploy" / "zelfupdate.sh").read_text()
    line = next(x for x in zu.splitlines() if "=~" in x)
    rx = line.split("=~", 1)[1].split("]]", 1)[0].strip()
    rc = subprocess.run(["bash", "-c", f'TAG="$1"; [[ $TAG =~ {rx} ]]', "_", tag], check=False).returncode
    assert (rc == 0) is ok
    assert bool(ou.TAG_RE.match(tag)) is ok


def test_steunknoppen_standaard():
    """Jonas 14/12: Sponsor on GitHub en Buy me a coffee in Over & updates, met deze adressen als standaard."""
    from app.config import Settings
    s = Settings()
    assert s.koffie_url == "https://buymeacoffee.com/jbogaertlabs"
    assert s.sponsor_url == "https://github.com/sponsors/Jonasz1996"
