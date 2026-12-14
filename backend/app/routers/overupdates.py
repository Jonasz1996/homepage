"""Plugin Over & updates (Jonas, 2026-12-13): Beheer → Over & updates.

- Welke versie er draait: versie, commit, kanaal en wanneer ze gebouwd/geïnstalleerd is (/etc/homepage/versie van
  install.sh, anders rechtstreeks uit de git-repository van de code).
- Nieuwe releases via de GitHub Releases-API, met hun release-notes. Welke repository is instelbaar (een toekomstige
  publieke organisatie): in het venster, anders HOMEPAGE_RELEASE_REPO, anders de origin van de code zelf.
- Een eenklik-zelfupdate voor een gewone installatie (bootstrap.sh/install.sh). De API draait niet als root en mag
  niets installeren: ze legt alleen een aanvraag (de tag) in /var/lib/homepage-zelfupdate/aanvraag.d. systemd
  (homepage-zelfupdate.path) start dan homepage-zelfupdate als root: kopie van /etc/homepage, update naar die tag (met
  de kopie van de database die install.sh voor elke update maakt), healthcheck, en bij een fout automatisch terug
  (homepage-terugzetten). Die haalt de code altijd van de origin van /opt/homepage, nooit van een adres uit de
  aanvraag: wie de API overneemt, kan zo geen andere code als root laten draaien.
- Een installatie die ClusterForge bijwerkt (een node van een homepage-cluster): geen knop, maar "Beheerd door
  ClusterForge" met de stappen daar.
- Een link naar de documentatie en een bescheiden "Buy me a coffee"-link, beide instelbaar en zonder pop-up."""

import contextlib
import json
import os
import re
import secrets
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from .. import outside, plugins
from ..config import get_settings
from ..db import ensure_state, get_db
from ..deps import audit, current_user, recent_auth
from ..models import AppState, User
from .versie import installed

router = APIRouter(prefix="/api/over", tags=["over"], dependencies=[plugins.guard("overupdates")])

SETTINGS_KEY = "over_updates"
CACHE_KEY = "over_releases"
TTL = 6 * 3600
MAX_RELEASES = 10
ROOT = Path(__file__).resolve().parents[3]
CF_MARKERS = (Path("/etc/systemd/system/cf-homepage-api.service"), Path("/etc/cf-homepage"), Path("/opt/cf-homepage"))
TAG_RE = re.compile(r"^v?\d+\.\d+\.\d+(-[0-9A-Za-z.]{1,30})?$")
REPO_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/[A-Za-z0-9._-]{1,100}$")
_last_check = {"at": 0.0}


def make_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=10, follow_redirects=True,
                             headers={"User-Agent": "homepage-over-updates", "Accept": "application/vnd.github+json"})


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


# ---- versies ------------------------------------------------------------------------------------------------------

def version_key(v: str | None) -> tuple | None:
    """Sorteersleutel voor vX.Y.Z, vX.Y.Z-rc1 en de uitvoer van git describe (vX.Y.Z-12-gabc1234 = 12 commits verder
    dan vX.Y.Z). None als het geen versienummer is (een commit zonder tag)."""
    if not v:
        return None
    v = v.strip()
    ahead = 0
    m = re.search(r"-(\d+)-g[0-9a-f]{4,40}$", v)
    if m:
        ahead, v = int(m.group(1)), v[: m.start()]
    m = re.match(r"^v?(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.]+))?$", v)
    if not m:
        return None
    pre = m.group(4) or ""
    # Een voorlopige versie (rc) komt voor de echte; "verder dan" komt erna.
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)), 0 if pre else 1, pre, ahead)


def newer(tag: str, current: str | None) -> bool | None:
    """Is tag nieuwer dan wat draait? None als dat niet te zeggen valt (draait een commit zonder versienummer)."""
    a, b = version_key(tag), version_key(current)
    if a is None or b is None:
        return None
    return a > b


def _git_dir() -> Path:
    return ROOT / ".git"


def git_head() -> str | None:
    """De commit van de code, zonder git aan te roepen (de API heeft geen schrijfrechten en git is soms niet nodig)."""
    g = _git_dir()
    try:
        head = (g / "HEAD").read_text().strip()
        if not head.startswith("ref: "):
            return head[:40] if re.fullmatch(r"[0-9a-f]{40}", head) else None
        ref = head[5:]
        f = g / ref
        if f.is_file():
            return f.read_text().strip()[:40]
        for line in (g / "packed-refs").read_text().splitlines():
            if line.endswith(" " + ref):
                return line.split(" ", 1)[0][:40]
    except OSError:
        pass
    return None


def git_origin() -> str | None:
    try:
        text = (_git_dir() / "config").read_text()
    except OSError:
        return None
    m = re.search(r'\[remote "origin"\][^\[]*?url\s*=\s*(\S+)', text)
    return m.group(1) if m else None


def build_date() -> str | None:
    f = ROOT / "frontend" / "dist" / "index.html"
    try:
        return datetime.fromtimestamp(f.stat().st_mtime, timezone.utc).replace(microsecond=0).isoformat()
    except OSError:
        return None


def managed_by() -> str | None:
    door = get_settings().beheerd_door.strip().lower()
    if door in ("clusterforge", "docker"):
        return door
    return "clusterforge" if any(p.exists() for p in CF_MARKERS) else None


def current_version() -> dict:
    v = installed()
    commit = v.get("commit") or git_head()
    return {"versie": v.get("versie") if v.get("versie") != "dev" else (commit[:7] if commit else "dev"),
            "commit": commit, "kanaal": v.get("kanaal"), "geinstalleerd": v.get("datum"), "gebouwd": build_date(),
            "beheerd_door": managed_by()}


# ---- instellingen -------------------------------------------------------------------------------------------------

def parse_repo(value: str | None) -> dict | None:
    """owner/repo, https://github.com/owner/repo(.git) of git@github.com:owner/repo.git → api- en webadres. Een ander
    https-adres dat op /releases eindigt (Gitea, Forgejo: zelfde vorm) wordt zo gebruikt."""
    v = (value or "").strip()
    if not v:
        return None
    m = re.match(r"^(?:https://github\.com/|git@github\.com:)?([^/\s]+/[^/\s]+?)(?:\.git)?/?$", v)
    if m and REPO_RE.match(m.group(1)) and (v.startswith(("https://github.com/", "git@github.com:")) or "://" not in v):
        name = m.group(1)
        return {"naam": name, "api": f"https://api.github.com/repos/{name}/releases",
                "web": f"https://github.com/{name}"}
    u = urlparse(v)
    if u.scheme == "https" and u.netloc and u.path.rstrip("/").endswith("/releases") and not u.username:
        return {"naam": v, "api": v.rstrip("/"), "web": v.rstrip("/").removesuffix("/releases")}
    return None


def _https_or_empty(v: str, what: str) -> str:
    v = v.strip()
    if not v:
        return ""
    u = urlparse(v)
    if u.scheme != "https" or not u.netloc or u.username or u.password:
        raise HTTPException(422, f"{what}: alleen een https-adres")
    return v


def _http_or_empty(v: str, what: str) -> str:
    """ClusterForge staat op het LAN: daar mag ook http."""
    v = v.strip()
    u = urlparse(v)
    if v and (u.scheme not in ("http", "https") or not u.netloc or u.username or u.password):
        raise HTTPException(422, f"{what}: alleen een http- of https-adres")
    return v


async def load_settings(db: AsyncSession) -> dict:
    st = await db.get(AppState, SETTINGS_KEY)
    saved = (st.value or {}) if st else {}
    return {"repo": saved.get("repo", ""), "docs_url": saved.get("docs_url", ""),
            "koffie_url": saved.get("koffie_url", ""), "sponsor_url": saved.get("sponsor_url", ""),
            "cf_url": saved.get("cf_url", ""),
            "voorlopig": bool(saved.get("voorlopig", False))}


def effective(cfg: dict) -> dict:
    """Wat geldt: het venster, anders homepage.env, anders afgeleid (repo: de origin van de code, docs: zijn README)."""
    s = get_settings()
    bron = "venster" if cfg["repo"] else "homepage.env" if s.release_repo else "origin"
    repo = parse_repo(cfg["repo"] or s.release_repo or git_origin())
    docs = cfg["docs_url"] or s.docs_url or (f"{repo['web']}#readme" if repo and "github.com" in repo["web"] else "")
    return {"repo": repo, "repo_bron": bron if repo else None, "docs_url": docs,
            "koffie_url": cfg["koffie_url"] or s.koffie_url, "sponsor_url": cfg.get("sponsor_url") or s.sponsor_url}


class InstellingenIn(BaseModel):
    repo: str = Field("", max_length=300)
    docs_url: str = Field("", max_length=500)
    koffie_url: str = Field("", max_length=500)
    sponsor_url: str = Field("", max_length=500)
    cf_url: str = Field("", max_length=500)
    voorlopig: bool = False


# ---- releases -----------------------------------------------------------------------------------------------------

def _norm_release(r: dict) -> dict | None:
    if not isinstance(r, dict) or r.get("draft"):
        return None
    tag = str(r.get("tag_name") or "")[:60]
    if not TAG_RE.match(tag):
        return None
    url = str(r.get("html_url") or "")
    branch = str(r.get("target_commitish") or "")[:100]
    return {"tag": tag, "branch": branch if re.fullmatch(r"[A-Za-z0-9._/-]{1,100}", branch) else "", "naam": str(r.get("name") or tag)[:200], "notes": str(r.get("body") or "")[:20000],
            "datum": r.get("published_at") or r.get("created_at"), "voorlopig": bool(r.get("prerelease")),
            "url": url if url.startswith("https://") else ""}


async def fetch_releases(api_url: str) -> list[dict]:
    async with make_client() as client:
        r = await client.get(api_url, params={"per_page": 30})
    if r.status_code == 404:
        raise ValueError("repository niet gevonden (of nog privé)")
    if r.status_code in (403, 429):
        raise ValueError("limiet van GitHub bereikt, later opnieuw")
    if r.status_code != 200:
        raise ValueError(f"HTTP {r.status_code}")
    data = r.json()
    if not isinstance(data, list):
        raise ValueError("geen lijst met releases")
    out = [x for x in (_norm_release(r) for r in data) if x]
    out.sort(key=lambda x: version_key(x["tag"]) or (), reverse=True)
    return out


async def releases(db: AsyncSession, eff: dict, force: bool = False) -> dict:
    """De releases uit de cache (6 uur), anders nu opgehaald. Een mislukte poging laat de vorige lijst staan."""
    repo = eff["repo"]
    if not repo:
        return {"releases": [], "ts": None, "fout": "geen repository ingesteld"}
    st = await ensure_state(db, CACHE_KEY, {})
    c = st.value or {}
    fresh = c.get("api") == repo["api"] and c.get("ts") and \
        (now_utc() - datetime.fromisoformat(c["ts"])).total_seconds() < TTL
    if fresh and not force:
        return c
    try:
        lst = await fetch_releases(repo["api"])
        c = {"api": repo["api"], "ts": now_utc().isoformat(), "releases": lst, "fout": None}
    except (httpx.HTTPError, ValueError) as e:
        msg = str(e) or type(e).__name__
        same = c.get("api") == repo["api"]
        c = {"api": repo["api"], "ts": c.get("ts") if same else None,
             "releases": c.get("releases", []) if same else [], "fout": msg[:200], "fout_ts": now_utc().isoformat()}
    st.value = c
    await db.commit()
    return c


# ---- zelfupdate ---------------------------------------------------------------------------------------------------

def _dir() -> Path:
    return get_settings().zelfupdate_dir


def read_status() -> dict | None:
    try:
        d = json.loads((_dir() / "status.json").read_text())
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else None


def read_log(lines: int = 80) -> list[str]:
    try:
        with open(_dir() / "log", "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - 64 * 1024))
            text = f.read().decode("utf-8", "replace")
    except OSError:
        return []
    text = re.sub(r"\x1b\[[0-9;]*m", "", text)
    return text.splitlines()[-lines:]


def busy(status: dict | None) -> bool:
    """Loopt er nog een update? (bezig en niet ouder dan 2 uur: een update die zo lang duurt, is gestopt)."""
    if not status or status.get("toestand") != "bezig":
        return False
    try:
        start = datetime.fromisoformat(status.get("start") or "")
    except ValueError:
        return False
    return (now_utc() - start).total_seconds() < 7200


def zelfupdate_state() -> dict:
    """Kan de knop hier werken? Niet op ClusterForge, en alleen als homepage-zelfupdate geïnstalleerd is."""
    door = managed_by()
    if door:
        return {"kan": False, "reden": door}
    inbox = _dir() / "aanvraag.d"
    if not inbox.is_dir():
        return {"kan": False, "reden": "niet_geinstalleerd"}
    if not os.access(inbox, os.W_OK):
        return {"kan": False, "reden": "geen_rechten"}
    return {"kan": True, "reden": None}


def write_request(tag: str, user: str) -> str:
    inbox = _dir() / "aanvraag.d"
    rid = secrets.token_hex(8)
    tmp = inbox / f".aanvraag.{rid}"
    tmp.write_text(f"tag={tag}\nid={rid}\ndoor={re.sub(r'[^A-Za-z0-9._@-]', '', user)[:60]}\n"
                   f"ts={now_utc().isoformat()}\n")
    try:
        tmp.replace(inbox / "aanvraag")
    except OSError:
        with contextlib.suppress(OSError):
            tmp.unlink()
        raise
    return rid


class UpdateIn(BaseModel):
    tag: str = Field(min_length=5, max_length=60)


# ---- routes -------------------------------------------------------------------------------------------------------

async def _payload(db: AsyncSession, force: bool = False) -> dict:
    cfg = await load_settings(db)
    eff = effective(cfg)
    cur = current_version()
    rel = await releases(db, eff, force=force)
    lst = [r for r in rel.get("releases") or [] if cfg["voorlopig"] or not r["voorlopig"]]
    for r in lst:
        r["nieuwer"] = newer(r["tag"], cur["versie"])
    nieuw = [r for r in lst if r["nieuwer"]]
    laatste = lst[0] if lst else None
    status = read_status()
    return {"versie": cur, "instellingen": cfg, "repo": eff["repo"], "repo_bron": eff["repo_bron"],
            "docs_url": eff["docs_url"], "koffie_url": eff["koffie_url"], "sponsor_url": eff["sponsor_url"],
            "releases": lst[:MAX_RELEASES], "laatste": laatste, "nieuwe": [r["tag"] for r in nieuw],
            "update_beschikbaar": bool(nieuw), "gecontroleerd": rel.get("ts"), "fout": rel.get("fout"),
            "zelfupdate": {**zelfupdate_state(), "status": status, "bezig": busy(status)},
            "origin": git_origin()}


@router.get("")
async def over(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    return await _payload(db)


@router.post("/controleren")
async def controleren(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    if time.monotonic() - _last_check["at"] < 30:
        raise HTTPException(429, "Net nog gecontroleerd, probeer zo opnieuw.")
    _last_check["at"] = time.monotonic()
    return await _payload(db, force=True)


@router.put("/instellingen")
async def instellingen(data: InstellingenIn, request: Request, user: User = Depends(recent_auth),
                       db: AsyncSession = Depends(get_db)):
    repo = data.repo.strip()
    if repo and not parse_repo(repo):
        raise HTTPException(422, "Repository: owner/repo, https://github.com/owner/repo of een https-adres dat op "
                                 "/releases eindigt")
    value = {"repo": repo, "docs_url": _https_or_empty(data.docs_url, "Documentatie"),
             "koffie_url": _https_or_empty(data.koffie_url, "Buy me a coffee"),
             "sponsor_url": _https_or_empty(data.sponsor_url, "Sponsor"),
             "cf_url": _http_or_empty(data.cf_url, "ClusterForge"), "voorlopig": data.voorlopig}
    st = await ensure_state(db, SETTINGS_KEY, {})
    st.value = value
    await audit(db, request, user, "over_instellingen", repo=repo or None)
    await db.commit()
    return await _payload(db)


@router.get("/update")
async def update_status(user: User = Depends(current_user)):
    status = read_status()
    return {"status": status, "bezig": busy(status), "log": read_log()}


@router.post("/update", dependencies=[outside.guard("updates")])
async def update_start(data: UpdateIn, request: Request, user: User = Depends(recent_auth),
                       db: AsyncSession = Depends(get_db)):
    state = zelfupdate_state()
    if state["reden"] == "clusterforge":
        raise HTTPException(409, "Deze homepage wordt door ClusterForge bijgewerkt.")
    if state["reden"] == "docker":
        raise HTTPException(409, "Deze homepage draait in Docker: werk bij met docker compose pull "
                                 "&& docker compose up -d.")
    if not state["kan"]:
        raise HTTPException(409, "De zelfupdate is hier niet geïnstalleerd: werk één keer bij met het "
                                 "bootstrap-commando, daarna kan het met deze knop.")
    if busy(read_status()):
        raise HTTPException(409, "Er loopt al een update.")
    tag = data.tag.strip()
    if not TAG_RE.match(tag):
        raise HTTPException(422, "Geen geldige versie")
    p = await _payload(db)
    known = {r["tag"]: r for r in p["releases"]}
    if tag not in known:
        raise HTTPException(422, "Die versie staat niet bij de releases.")
    if known[tag]["nieuwer"] is False:
        raise HTTPException(422, "Die versie is niet nieuwer dan wat er draait.")
    try:
        rid = write_request(tag, user.username)
    except OSError as e:
        raise HTTPException(500, f"Aanvraag niet weggeschreven: {e.strerror or e}") from None
    await audit(db, request, user, "zelfupdate", tag=tag, van=p["versie"]["versie"])
    await db.commit()
    return {"ok": True, "id": rid, "tag": tag}
