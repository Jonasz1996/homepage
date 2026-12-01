"""Projectstatus: per GitHub-repo de laatste release of merge, de open pull requests en de laatste uitrol.

Alleen GET-verzoeken op de REST-API van GitHub (https://api.github.com, of die van GitHub Enterprise) met een
read-only token: een fine-grained token met enkel leesrechten (Metadata, Contents, Pull requests, Deployments,
Actions) op de gekozen repo's, of een klassiek token zonder scopes voor publieke repo's. Er zijn geen acties.

Zoals de agenda (ics.py) haalt de tegel GitHub niet bij elke verversing op maar om de `refresh` minuten
(standaard 10): zo blijft één token ruim onder de limiet van GitHub (5000 verzoeken per uur, zonder token 60).

"Laatste uitrol" is de laatste deployment van de repo (GitHub Deployments, bv. een environment "production"),
en zonder deployments de laatste run van GitHub Actions op de standaardbranch. Met `workflow` (bv. deploy.yml)
telt alleen die workflow.

config: {"url": "https://api.github.com", "repos": "Jonasz1996/homepage, Jonasz1996/vaultx", "owner": "Jonasz1996",
         "workflow": "", "refresh": 10, "alert_failed": true}
secrets: {"token": "github_pat_… of ghp_…"}
"""

import asyncio
import hashlib
import re
import time
from datetime import datetime
from typing import Any, ClassVar
from urllib.parse import quote, urlsplit

import httpx

from .base import Forbidden, Integration, IntegrationError, cell, field

API = "https://api.github.com"
DEFAULT_REFRESH = 10  # minuten
MAX_REPOS = 20
STALE_MAX = 24 * 3600  # een oude kopie tonen als GitHub even weg is, tot een dag oud
REPO = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")

# cache-sleutel -> (opgehaald op (monotonic), opgehaald op (epoch), gegevens per repo)
_CACHE: dict[str, tuple[float, float, list[dict]]] = {}

# status van een deployment of conclusie van een workflow-run -> (tekst, niveau)
STATES = {
    "success": ("gelukt", "ok"), "failure": ("mislukt", "err"), "error": ("fout", "err"),
    "cancelled": ("geannuleerd", "warn"), "timed_out": ("time-out", "err"), "action_required": ("wacht op actie", "warn"),
    "startup_failure": ("start mislukt", "err"), "skipped": ("overgeslagen", None), "neutral": ("neutraal", None),
    "stale": ("verouderd", None), "inactive": ("vervangen", None),
    "in_progress": ("bezig", None), "queued": ("in de wachtrij", None), "pending": ("wacht", None),
    "waiting": ("wacht", None), "requested": ("aangevraagd", None),
}
FAILED = {"failure", "error", "timed_out", "startup_failure"}


def parse_repos(value: Any) -> list[str]:
    """"a/b, https://github.com/c/d.git" of een lijst -> ["a/b", "c/d"] (zonder dubbels, hoogstens MAX_REPOS)."""
    items = value if isinstance(value, list) else re.split(r"[\s,;]+", str(value or ""))
    out: list[str] = []
    for raw in items:
        s = str(raw or "").strip()
        if not s:
            continue
        if "://" in s or s.lower().startswith("github.com/"):
            s = urlsplit(s if "://" in s else "https://" + s).path
        s = s.strip("/").removesuffix(".git")
        parts = s.split("/")
        s = "/".join(parts[:2])
        if not REPO.match(s):
            raise IntegrationError(f"Geen repo: '{str(raw)[:60]}' (schrijf eigenaar/naam, bv. Jonasz1996/homepage)")
        if s.lower() not in {r.lower() for r in out}:
            out.append(s)
    return out[:MAX_REPOS]


def _ts(value: Any) -> float | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def rel(epoch: float | None, now: float | None = None) -> str:
    """Kort "… geleden" voor in een tekst op de tegel."""
    if not epoch:
        return "—"
    s = max(0, int((now or time.time()) - epoch))
    if s < 90:
        return "net"
    if s < 5400:
        return f"{s // 60} min geleden"
    if s < 2 * 86400:
        return f"{s // 3600} u geleden"
    return f"{s // 86400} d geleden"


def _age(epoch: float | None) -> dict | None:
    return {"age": max(0.0, time.time() - epoch)} if epoch else None


def _flag(v: Any, default: bool) -> bool:
    if v is None or v == "":
        return default
    if isinstance(v, str):
        return v.strip().lower() not in ("0", "false", "nee", "no", "uit", "off")
    return bool(v)


def _num(v: Any, default: int, lo: int, hi: int) -> int:
    try:
        return min(hi, max(lo, int(v)))
    except (TypeError, ValueError):
        return default


class ProjectStatus(Integration):
    name = "projectstatus"
    label = "Projectstatus (GitHub)"
    config_help: ClassVar[dict[str, str]] = {
        "url": f"{API} (of https://github.com/<eigenaar>; GitHub Enterprise: https://<server>/api/v3)",
        "repos": "repo's als eigenaar/naam, gescheiden door komma's (bv. Jonasz1996/homepage, Jonasz1996/vaultx)",
        "owner": "optioneel, zonder repos: de laatst bijgewerkte repo's van deze gebruiker of organisatie (hoogstens 20)",
        "workflow": "optioneel: alleen deze workflow telt als uitrol (bv. deploy.yml); standaard de deployments van "
                    "GitHub, anders de laatste Actions-run op de standaardbranch",
        "refresh": f"om de hoeveel minuten GitHub opnieuw vragen (standaard {DEFAULT_REFRESH})",
        "alert_failed": "true (standaard): de check wordt rood als de laatste uitrol mislukte",
    }
    secret_help: ClassVar[dict[str, str]] = {"token": "read-only token van GitHub (fine-grained github_pat_… met enkel leesrechten, of ghp_…)"}
    # Eigen calls uit API-beheer: rechtstreeks op de API van GitHub (bv. /repos/<eigenaar>/<repo>/issues).
    call_prefix = ""
    explain_401 = True

    def __init__(self, url, config, secrets, client):
        config = dict(config or {})
        raw = str(config.get("url") or url or "").strip() or API
        parts = urlsplit(raw if "://" in raw else "https://" + raw)
        # https://github.com/<eigenaar>[/<repo>] mag ook: de API is dan api.github.com, de rest vult owner of repos.
        guess: list[str] = []
        if parts.netloc.lower() in ("github.com", "www.github.com"):
            guess = [p for p in parts.path.split("/") if p][:2]
            raw = API
        config["url"] = raw
        super().__init__(raw, config, secrets, client)
        self.repos = parse_repos(self.config.get("repos"))
        self.owner = str(self.config.get("owner") or "").strip().strip("/")
        if not self.repos and not self.owner and guess:
            if len(guess) == 2:
                self.repos = parse_repos("/".join(guess))
            else:
                self.owner = guess[0]
        self.workflow = str(self.config.get("workflow") or "").strip()
        self.refresh = _num(self.config.get("refresh"), DEFAULT_REFRESH, 1, 24 * 60) * 60
        self.alert_failed = _flag(self.config.get("alert_failed"), True)
        host = urlsplit(self.base).netloc.lower()
        self.web = "https://github.com" if host == "api.github.com" else f"{urlsplit(self.base).scheme}://{host}"

    # --- aanmelding en calls ------------------------------------------------------

    def headers(self) -> dict:
        h = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
             "User-Agent": "homepage-dashboard"}
        if self.secrets.get("token"):
            h["Authorization"] = f"Bearer {self.secrets['token']}"
        return h

    async def call_auth(self) -> dict:
        return {"headers": self.headers()}

    def _error_detail(self, r: httpx.Response) -> str | None:
        try:
            body = r.json() or {}
        except ValueError:
            return None
        msg = body.get("message") if isinstance(body, dict) else None
        if r.status_code == 401:
            return "GitHub weigert het token (HTTP 401): verlopen, ingetrokken of fout ingevuld"
        if isinstance(msg, str) and msg:
            return f"GitHub: {msg[:160]} (HTTP {r.status_code})"
        return None

    async def get(self, path: str, params: dict | None = None, missing_ok: bool = False) -> Any:
        try:
            return await self.request("GET", path, headers=self.headers(), params=params)
        except Forbidden as e:
            raise Forbidden("Geweigerd door GitHub (HTTP 403): het token mag dit niet lezen, of de limiet van GitHub is op "
                            "(zonder token 60 verzoeken per uur). Geef het token leesrecht op Metadata, Contents, "
                            "Pull requests, Deployments en Actions.") from e
        except IntegrationError as e:
            if missing_ok and e.status == 404:
                return None
            raise

    # --- ophalen --------------------------------------------------------------------

    async def repo_list(self) -> list[str]:
        if self.repos:
            return self.repos
        if not self.owner:
            raise IntegrationError("Geen repo's: vul repos in (bv. Jonasz1996/homepage) of owner")
        o = quote(self.owner, safe="")
        data = await self.get(f"/users/{o}/repos", {"sort": "pushed", "per_page": 100, "type": "owner"}, missing_ok=True)
        if data is None:
            data = await self.get(f"/orgs/{o}/repos", {"sort": "pushed", "per_page": 100}, missing_ok=True)
        if data is None:
            raise IntegrationError(f"GitHub kent geen gebruiker of organisatie '{self.owner}'")
        live = [r for r in data if isinstance(r, dict) and not r.get("archived") and not r.get("fork")]
        live.sort(key=lambda r: _ts(r.get("pushed_at")) or 0, reverse=True)
        return [r["full_name"] for r in live[:MAX_REPOS] if r.get("full_name")]

    async def _uitrol(self, path: str, branch: str) -> dict | None:
        if self.workflow:
            wf = quote(self.workflow, safe="")
            runs = await self.get(f"{path}/actions/workflows/{wf}/runs", {"per_page": 1}, missing_ok=True)
            if runs is None:
                raise IntegrationError(f"Workflow '{self.workflow}' bestaat niet in {path.removeprefix('/repos/')}")
            return self._run((runs.get("workflow_runs") or [None])[0])
        deps = await self.get(f"{path}/deployments", {"per_page": 1}) or []
        if deps:
            d = deps[0]
            st = (await self.get(f"{path}/deployments/{d['id']}/statuses", {"per_page": 1}) or [None])[0] or {}
            state = st.get("state") or "pending"
            return {"bron": "deployment", "naam": d.get("environment") or "deployment", "state": state,
                    "at": _ts(st.get("created_at") or d.get("created_at")),
                    "href": st.get("log_url") or st.get("target_url") or st.get("environment_url") or None,
                    "ref": d.get("ref")}
        runs = await self.get(f"{path}/actions/runs", {"per_page": 1, "branch": branch, "exclude_pull_requests": "true"})
        return self._run(((runs or {}).get("workflow_runs") or [None])[0])

    @staticmethod
    def _run(run: dict | None) -> dict | None:
        if not run:
            return None
        state = run.get("conclusion") if run.get("status") == "completed" else run.get("status")
        return {"bron": "workflow", "naam": run.get("name") or run.get("display_title") or "workflow",
                "state": state or "pending", "at": _ts(run.get("updated_at") or run.get("run_started_at")),
                "href": run.get("html_url"), "ref": run.get("head_branch")}

    async def repo(self, full: str) -> dict:
        path = "/repos/" + "/".join(quote(p, safe="") for p in full.split("/"))
        try:
            info = await self.get(path, missing_ok=True)
            if info is None:
                raise IntegrationError(f"{full}: repo niet gevonden of het token heeft er geen toegang toe")
            branch = info.get("default_branch") or "main"
            release, closed, open_prs, uitrol = await asyncio.gather(
                self.get(f"{path}/releases/latest", missing_ok=True),
                self.get(f"{path}/pulls", {"state": "closed", "base": branch, "sort": "updated", "direction": "desc",
                                           "per_page": 30}),
                self.get(f"{path}/pulls", {"state": "open", "per_page": 100}),
                self._uitrol(path, branch),
            )
            merged = [p for p in closed or [] if p.get("merged_at")]
            merged.sort(key=lambda p: p["merged_at"], reverse=True)
            m = merged[0] if merged else None
            prs = [{"nr": p.get("number"), "titel": p.get("title") or "", "auteur": (p.get("user") or {}).get("login"),
                    "at": _ts(p.get("created_at")), "draft": bool(p.get("draft")), "href": p.get("html_url")}
                   for p in open_prs or []]
            return {
                "repo": full, "href": info.get("html_url") or f"{self.web}/{full}", "branch": branch,
                "private": bool(info.get("private")), "pushed": _ts(info.get("pushed_at")),
                "release": {"tag": release.get("tag_name"), "naam": release.get("name") or release.get("tag_name"),
                            "at": _ts(release.get("published_at") or release.get("created_at")),
                            "href": release.get("html_url")} if release else None,
                "merge": {"nr": m.get("number"), "titel": m.get("title") or "", "at": _ts(m["merged_at"]),
                          "href": m.get("html_url")} if m else None,
                "open": prs, "open_meer": len(prs) >= 100, "uitrol": uitrol, "error": None,
            }
        except IntegrationError as e:
            return {"repo": full, "href": f"{self.web}/{full}", "error": str(e)[:240]}

    async def fetch(self, force: bool = False) -> tuple[list[dict], float, str | None]:
        """(gegevens per repo, opgehaald op (epoch), waarschuwing) met een eigen cache, zoals de agenda."""
        token = hashlib.sha256(str(self.secrets.get("token") or "").encode()).hexdigest()[:16]
        key = "|".join([self.base, ",".join(self.repos), self.owner, self.workflow, token])
        hit = _CACHE.get(key)
        if hit and not force and time.monotonic() - hit[0] < self.refresh:
            return hit[2], hit[1], None
        try:
            names = await self.repo_list()
            data = list(await asyncio.gather(*(self.repo(n) for n in names)))
            if data and all(d["error"] for d in data):
                raise IntegrationError(data[0]["error"])
        except IntegrationError as e:
            if hit and time.monotonic() - hit[0] < STALE_MAX:
                return hit[2], hit[1], str(e)
            raise
        _CACHE[key] = (time.monotonic(), time.time(), data)
        return data, time.time(), None

    # --- check van de tegel --------------------------------------------------------

    @staticmethod
    def problems(data: list[dict], alert_failed: bool = True) -> list[str]:
        out = [d["error"] for d in data if d.get("error")]
        if alert_failed:
            for d in data:
                u = d.get("uitrol")
                if u and u["state"] in FAILED:
                    out.append(f"{d['repo']}: uitrol {u['naam']} {STATES[u['state']][0]}")
        return out

    async def health(self) -> dict:
        """Rood als het token niet werkt, een repo niet te lezen is of (alert_failed) de laatste uitrol mislukte."""
        data, _, warn = await self.fetch()
        if warn:
            raise IntegrationError(warn)
        bad = self.problems(data, self.alert_failed)
        if bad:
            raise IntegrationError("; ".join(bad)[:300])
        return {"repos": len(data)}

    # --- tegel ---------------------------------------------------------------------

    @staticmethod
    def _state(u: dict | None) -> tuple[str, str | None]:
        if not u:
            return "geen uitrol", None
        text, lvl = STATES.get(u["state"], (u["state"], None))
        return text, lvl

    @staticmethod
    def _laatste(d: dict) -> str:
        r, m = d.get("release"), d.get("merge")
        if r:
            return f"{r['tag']} ({rel(r['at'])})"
        if m:
            return f"#{m['nr']} ({rel(m['at'])})"
        return "—"

    def _n_open(self, d: dict) -> str:
        return f"{len(d['open'])}+" if d.get("open_meer") else str(len(d["open"]))

    async def summary(self) -> list[dict]:
        data, at, warn = await self.fetch()
        fields: list[dict] = []
        if len(data) == 1 and not data[0].get("error"):
            d = data[0]
            r, m, u = d["release"], d["merge"], d["uitrol"]
            text, lvl = self._state(u)
            fields.append(field("release", f"{r['tag']} · {rel(r['at'])}" if r else "geen"))
            fields.append(field("laatste merge", f"#{m['nr']} · {rel(m['at'])}" if m else "—"))
            fields.append(field("open PR's", self._n_open(d)))
            fields.append(field("uitrol", f"{text} · {rel(u['at'])}" if u else text, lvl))
        else:
            for d in data:
                name = d["repo"].split("/", 1)[1]
                if d.get("error"):
                    fields.append(field(name, d["error"], "err"))
                    continue
                text, lvl = self._state(d["uitrol"])
                fields.append(field(name, f"{self._laatste(d)} · {self._n_open(d)} PR · {text}", lvl))
        if not self.secrets.get("token"):
            fields.append(field("token", "geen: limiet 60 verzoeken per uur", "warn"))
        if warn:
            fields.append(field("GitHub", f"oude kopie ({rel(at)}): {warn}", "warn"))
        return fields

    # --- mini dashboard ---------------------------------------------------------------

    async def detail(self) -> dict:
        data, at, warn = await self.fetch()
        rows = []
        for d in data:
            if d.get("error"):
                rows.append([cell(d["repo"], "err", d["href"]), cell(d["error"], "err"), cell("—"), cell("—"),
                             cell("—"), cell("—")])
                continue
            r, m, u = d["release"], d["merge"], d["uitrol"]
            text, lvl = self._state(u)
            rows.append([
                cell(d["repo"], None, d["href"]),
                cell(f"{r['tag']} · {rel(r['at'])}" if r else "—", None, r and r.get("href")),
                cell(f"#{m['nr']} {m['titel'][:60]} · {rel(m['at'])}" if m else "—", None, m and m.get("href")),
                cell(self._n_open(d), "warn" if any(not p["draft"] for p in d["open"]) else None),
                cell(f"{u['naam']} · {rel(u['at'])}" if u else "—", None, u and u.get("href")),
                cell(text, lvl),
            ])
        sections: list[dict] = [{"kind": "table", "title": "repo's",
                                 "columns": ["repo", "laatste release", "laatste merge", "open PR's", "laatste uitrol",
                                             "status"],
                                 "empty": "Geen repo's.", "rows": rows}]

        prs = [(d["repo"], p) for d in data if not d.get("error") for p in d["open"]]
        prs.sort(key=lambda x: x[1]["at"] or 0, reverse=True)
        sections.append({"kind": "table", "title": "open pull requests",
                         "columns": ["repo", "PR", "door", "geopend", "soort"], "empty": "Geen open pull requests.",
                         "rows": [[cell(repo.split("/", 1)[1]), cell(f"#{p['nr']} {p['titel'][:80]}", None, p["href"]),
                                   cell(p["auteur"] or "—"), cell(_age(p["at"])),
                                   cell("concept" if p["draft"] else "klaar voor review", None if p["draft"] else "ok")]
                                  for repo, p in prs[:50]]})

        deploys = [(d, d["uitrol"]) for d in data if not d.get("error") and d["uitrol"]]
        sections.append({"kind": "table", "title": "laatste uitrol per repo",
                         "columns": ["repo", "bron", "naam", "branch/ref", "wanneer", "status"],
                         "empty": "Geen deployments of Actions-runs gevonden.",
                         "rows": [[cell(d["repo"].split("/", 1)[1]),
                                   cell("deployment" if u["bron"] == "deployment" else "Actions-run"),
                                   cell(u["naam"], None, u.get("href")), cell(u.get("ref") or "—"), cell(_age(u["at"])),
                                   cell(*self._state(u))] for d, u in deploys]})

        info = [field("repo's", len(data)), field("opgehaald", rel(at), "warn" if warn else None),
                field("ververst om de", f"{self.refresh // 60} min"),
                field("uitrol telt", f"workflow {self.workflow}" if self.workflow
                      else "deployments, anders de laatste Actions-run"),
                field("rood bij mislukte uitrol", "ja" if self.alert_failed else "nee")]
        if warn:
            info.append(field("fout bij ophalen", warn, "warn"))
        try:
            lim = ((await self.get("/rate_limit")) or {}).get("resources", {}).get("core") or {}
            if lim:
                left, total = int(lim.get("remaining", 0)), int(lim.get("limit", 0))
                info.append(field("limiet GitHub", f"{left}/{total} over dit uur",
                                  "warn" if total and left < total * 0.1 else "ok"))
        except (IntegrationError, ValueError, TypeError):
            pass
        info.append(field("token", "ingevuld" if self.secrets.get("token") else "geen (60 verzoeken per uur)",
                          None if self.secrets.get("token") else "warn"))
        sections.append({"kind": "kv", "title": "GitHub", "items": info})
        return {"sections": sections}
