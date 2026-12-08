"""Diagnose-export (knop "diagnose ↓" onder !): één JSON-bestand om bij een foutmelding te voegen.

Erin: versies, de processen, het aandacht-overzicht, de instellingen-checklist, de fouten per integratie en per
achtergrondtaak, de laatste meldingen, tijdlijn en audit, wat de proefmodus zou doen, de laatste runs van Nieuwe
service, hoe het laatste noodplan liep, de laatste 200 logregels van de API, de worker en de syslog-ontvanger, en (met
POST) wat de browser zelf bijhield: zijn laatste fouten en mislukte verzoeken. Die ring komt alleen in deze ene
export: hij wordt nergens bewaard.

Alleen lezen: geen ensure_state, geen nieuwe VAPID-sleutels, en genegeerde punten worden hier niet opgeruimd (dat
doet routers/attention.overview wel). Geheimen komen er niet in. Versleutelde kolommen en AppState met geheimen
worden niet eens opgevraagd, behalve door known_secrets, dat ze alleen ontsleutelt om ze overal te maskeren. Wat
overblijft gaat door masking.mask_tree: de bekende geheimen (ook url-gecodeerd en als base64 van
gebruiker:wachtwoord) en alles wat op een token, sleutel of wachtwoord lijkt. IP-adressen en namen blijven staan.
"""

import asyncio
import contextlib
import importlib.metadata
import json
import logging
from contextvars import ContextVar
import os
import platform
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone

from fastapi.encoders import jsonable_encoder
from sqlalchemy import or_, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import SQLAlchemyError

from . import attention, logring, nieuweservice as ns, nodesleutel, proef
from .config import get_settings
from .health import selfcheck as sc
from .integrations import REGISTRY
from .masking import MIN_KNOWN, basic, mask_tree, variants
from .models import (ApiConnection, AppState, AuditLog, CronJob, Event, HealRule, Notification, PushMonitor,
                     PushSubscription, Service, ServiceState, SshHost, SshKey, UpdateRun, User, WebhookSource)
from .monitoring import noodplan, restoretest, upgrade, watchdog
from .routers import attention as attention_router, integrations as integ, overzicht as overzicht_router, versie
from .security import decrypt
from .syslog import server as rxs

log = logging.getLogger("homepage.api")

FORMAAT = 1
# De checklist vraagt de API van elke tegel en de rechten van de Proxmox-tokens: hoogstens zo lang.
SETUP_TIMEOUT = 25
LAST = 50
PROEF_EVENTS = 20
# Van de proeven op de tijdlijn alleen de nieuwste met hun hele plan; per plan hoogstens zoveel stappen, en van elk
# script het begin en het einde (een update-plan van een hele cluster heeft er één per machine).
PROEF_PLANS = 5
PROEF_STEPS = 30
PROEF_SCRIPT = 1500
NS_RUNS = 5
NS_STEP = ("nr", "key", "title", "status", "fatal", "started_at", "finished_at")
# De ring van de browser: zoveel regels, elke tekst hoogstens zo lang (de browser kort zelf ook al in).
BROWSER = 50
BROWSER_KINDS = ("fout", "belofte", "api")
BROWSER_TEXT = 500
BROWSER_PATH = 300
UPDATE_DAYS = 7
OUTPUT_TAIL = 2048
MAX_ERRORS = 30
# Elke tekst in de export hoogstens zo lang (begin en einde), zodat het maskeren snel blijft.
MAX_TEXT = 8000
PACKAGES = ("fastapi", "starlette", "uvicorn", "pydantic", "sqlalchemy", "alembic", "asyncpg", "httpx", "asyncssh",
            "cryptography")

# AppState die mee mag, telkens teruggebracht tot tijdstippen, fouten en aantallen: in de ruwe waarde staan soms
# megabytes aan hosts of pakketten.
BACKGROUND = ("containerlogs", "zabbix", "npm_routes", "cluster", "coverage", "config_last", "devices", "health",
              "snapshots", "domains", "selfcheck", "diskguard", "updates", "cron", "restoretest", "massastoring",
              "update_auto_last", "check_hourly", "buitencheck_state", "exposure_summary")
BACKGROUND_PREFIX = ("net_gw:", "net_tunnel:", "pbs_problems:")
# Nooit mee, ook niet verkort: daar staan geheimen in (of wie wanneer van waar keek).
DENY = ("offsite_key", "webpush", "ntfy", "oidc", "ssh_defaults", "ssh_snippets", "ssh_pin", "attention_ack", "outside_seen",
        # Het geheim van de Worker, en zijn adres: wie dat kent, kan de dagelijkse limiet opgebruiken.
        "buitencheck")

# Wat van een AppState-waarde overblijft.
SCALARS = {"at", "checked_at", "scanned_at", "last_at", "since", "date", "started", "count", "items", "lines", "seen",
           "new", "changed", "failing", "total", "pct", "stale", "ok", "enabled", "down", "step", "until"}
ERRORS = {"error", "errors", "cleanup_error"}
NAMES = ("key", "name", "service", "service_id", "vmid", "node")

# Sleutels in de geheimen van een tegel of API die geen geheim zijn: zo blijven token-ID's leesbaar.
USER_KEYS = ("username", "user", "action_username")
WITHHELD = "(weggelaten: kan een commando met een wachtwoord bevatten)"
PAIRS = (("username", "password"), ("user", "password"), ("action_username", "action_password"))
# De bekende geheimen van de export die nu gemaakt wordt: inkorten laat er ook geen stuk van staan.
_KNOWN: ContextVar[tuple[str, ...]] = ContextVar("diagnose_known", default=())


def filename(at: datetime) -> str:
    return f"homepage-diagnose-{at.astimezone(timezone.utc).strftime('%Y%m%d-%H%M')}.json"


def _tail(t: str | None, n: int) -> str | None:
    """De laatste n tekens, zonder een half woord of een stuk van een geheim vooraan."""
    if not t or len(t) <= n:
        return t
    return "… " + logring.after(t, len(t) - n, _KNOWN.get())


async def _value(db: AsyncSession, key: str) -> dict:
    st = await db.get(AppState, key)
    return dict(st.value) if st and isinstance(st.value, dict) else {}


async def _rows(db: AsyncSession, stmt) -> list[dict]:
    return [dict(r._mapping) for r in (await db.execute(stmt)).all()]


# --- geheimen ---------------------------------------------------------------------------------------------------

def _bounded(x):
    if isinstance(x, str):
        return logring.bound(x, MAX_TEXT, _KNOWN.get())
    if isinstance(x, dict):
        return {k: _bounded(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_bounded(v) for v in x]
    return x


def _leaves(x) -> list[str]:
    if isinstance(x, str):
        return [x]
    if isinstance(x, dict):
        return [s for v in x.values() for s in _leaves(v)]
    if isinstance(x, list):
        return [s for v in x for s in _leaves(v)]
    return []


async def known_secrets(db: AsyncSession, counts: Counter | None = None) -> list[str]:  # noqa: C901
    """Elk geheim dat het dashboard bewaart, ontsleuteld: alleen om het in de export te maskeren, het gaat nergens
    anders heen. Wat niet te ontsleutelen is (bv. na een nieuwe secret.key) telt als "onleesbaar"."""
    out: list[str] = []
    bad = 0

    def dec(v) -> str | None:
        nonlocal bad
        if not v:
            return None
        try:
            return decrypt(v)
        except Exception:  # noqa: BLE001 - een andere sleutel of een kapotte waarde
            bad += 1
            return None

    def dec_json(v) -> dict:
        nonlocal bad
        s = dec(v)
        try:
            d = json.loads(s) if s else {}
        except ValueError:
            bad += 1
            return {}
        return d if isinstance(d, dict) else {}

    def pair(user, password) -> None:
        if isinstance(password, str) and password:
            out.append(password)
            if isinstance(user, str):
                out.append(basic(user, password) or "")

    def from_secrets(d: dict) -> None:
        for k, v in d.items():
            if k not in USER_KEYS:
                out.extend(_leaves(v))
        for u, p in PAIRS:
            pair(d.get(u), d.get(p))

    for col in (Service.secrets, ApiConnection.secrets):
        for v in (await db.execute(select(col).where(col.is_not(None)))).scalars():
            from_secrets(dec_json(v))
    for user, pw in (await db.execute(select(SshHost.username, SshHost.password)
                                      .where(SshHost.password.is_not(None)))).all():
        pair(user or "root", dec(pw))
    for v in (await db.execute(select(SshKey.private_key))).scalars():
        if pem := dec(v):
            # De hele sleutel, en elke regel apart (voor als hij ergens anders afgebroken staat).
            out.append(pem.strip())
            out.extend(s.strip() for s in pem.splitlines() if len(s.strip()) >= 16 and not s.startswith("-----"))
    for col in (WebhookSource.token, PushMonitor.token, User.totp_secret):
        for v in (await db.execute(select(col).where(col.is_not(None)))).scalars():
            out.append(dec(v) or "")
    for v in (await db.execute(select(PushSubscription.data))).scalars():
        d = dec_json(v)
        out.extend(_leaves(d))
        if isinstance(d.get("endpoint"), str):
            # Het laatste stuk van het pushadres is het eigenlijke geheim.
            out.append(d["endpoint"].rstrip("/").rsplit("/", 1)[-1])
    ssh = await _value(db, "ssh_defaults")
    pair(ssh.get("username") or "root", dec(ssh.get("password")))
    out.append(dec((await _value(db, "oidc")).get("client_secret")) or "")
    out.append(dec((await _value(db, "webpush")).get("private")) or "")
    nt = await _value(db, "ntfy")
    out.append(dec(nt.get("token")) or "")
    out.append(os.environ.get("NTFY_TOKEN") or "")
    # Op een openbare server (ntfy.sh) is het topic zelf het geheim: wie het kent, leest mee.
    out.append(str(nt.get("topic") or ""))
    bc = await _value(db, "buitencheck")
    out.append(dec(bc.get("token")) or "")
    out.append(dec(bc.get("token_next")) or "")
    # De naam van de Worker (en dus zijn workers.dev-adres): wie die kent, kan de dagelijkse limiet opgebruiken.
    out.append(str(bc.get("name") or ""))
    s = get_settings()
    for f in (s.secret_key_file, s.setup_token_file):
        try:
            out.append(f.read_text().strip())
        except OSError:
            pass
    try:
        url = make_url(s.database_url)
        pair(url.username, url.password)
    except Exception:  # noqa: BLE001 - een vreemde url: dan niets om te maskeren
        pass
    if counts is not None and bad:
        counts["onleesbaar"] += bad
    return [v for v in out if isinstance(v, str) and v]


# --- onderdelen -------------------------------------------------------------------------------------------------

async def _database(db: AsyncSession) -> dict:
    out = {"soort": db.bind.dialect.name, "server_version": None, "timescaledb": None, "alembic": None,
           "hypertables": None, "grootte": None}
    if out["soort"] != "postgresql":
        return out
    out["server_version"] = (await db.execute(text("SHOW server_version"))).scalar()
    out["timescaledb"] = (await db.execute(text(
        "SELECT extversion FROM pg_extension WHERE extname = 'timescaledb'"))).scalar()
    # Een fout zou de hele transactie afbreken: elke vraag die kan mislukken in een savepoint.
    with contextlib.suppress(Exception):
        async with db.begin_nested():
            out["alembic"] = (await db.execute(text("SELECT version_num FROM alembic_version"))).scalar()
    if out["timescaledb"]:
        with contextlib.suppress(Exception):
            async with db.begin_nested():
                out["hypertables"] = sorted((await db.execute(text(
                    "SELECT hypertable_name FROM timescaledb_information.hypertables"))).scalars())
    out["grootte"] = await sc.db_size(db)
    return out


async def _versie(db: AsyncSession, user: User, frontend_nr: int | None) -> dict:
    packages = {}
    for name in PACKAGES:
        try:
            packages[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            packages[name] = None
    return {**versie.installed(), "frontend_nieuws": frontend_nr,
            "gezien": (await _value(db, versie.STATE_KEY)).get(str(user.id)),
            "python": platform.python_version(), "systeem": platform.platform(terse=True), "venv": sys.prefix,
            "pakketten": packages, "database": await _database(db)}


async def _processen(db: AsyncSession, now: datetime) -> dict:
    hb = await _value(db, sc.HEARTBEAT_KEY)
    syslog = await _value(db, logring.state_key("syslog"))
    return {"api": {"pid": os.getpid(), "started": logring.started()},
            "worker": {**sc.worker_status(hb, now), "pid": hb.get("pid")},
            # De syslog-ontvanger: zijn teken van leven en tellers (ontvangen, bewaard, verloren, de laatste
            # databasefout), en wanneer hij zijn logregels bewaarde.
            "syslog": {**{k: syslog.get(k) for k in ("at", "pid", "started")},
                       "ontvanger": await _value(db, rxs.STATE_KEY)},
            "worker_alert": await _value(db, "worker_alert"), "api_alert": await _value(db, watchdog.API_KEY),
            "healthz_seen": await _value(db, watchdog.SEEN_KEY)}


async def _instellingen(db: AsyncSession, user: User) -> dict:
    """Dezelfde stappen als GET /api/attention/setup, met een eigen sessie en een tijdslimiet: een API die blijft
    hangen mag de rest van de export niet tegenhouden (en een afgebroken vraag de sessie van het verzoek niet)."""
    s = AsyncSession(db.bind, expire_on_commit=False)
    try:
        return await asyncio.wait_for(attention_router.setup(user=user, db=s), SETUP_TIMEOUT)
    except asyncio.TimeoutError:
        return {"fout": "time-out"}
    except Exception as e:  # de rest van de export moet er toch komen
        log.exception("instellingen-checklist voor de diagnose mislukt")
        return {"fout": type(e).__name__}
    finally:
        with contextlib.suppress(Exception):
            await s.close()


async def _integraties(db: AsyncSession) -> list[dict]:
    """Per tegel met een API: de toestand van de check en de laatste fout van de API (zonder adres of sleutels)."""
    errors = integ.last_errors()
    rows = await _rows(db, select(
        Service.id, Service.name, Service.type, ApiConnection.kind.label("api_kind"),
        ApiConnection.name.label("api_name"), ServiceState.status, ServiceState.since, ServiceState.last_check,
        ServiceState.fail_count, ServiceState.last_error, ServiceState.stale)
        .outerjoin(ApiConnection, ApiConnection.id == Service.api_id)
        .outerjoin(ServiceState, ServiceState.service_id == Service.id)
        .where(or_(Service.type.in_(list(REGISTRY)), Service.api_id.is_not(None)))
        .order_by(Service.name, Service.id))
    for r in rows:
        kind, name = r.pop("api_kind"), r.pop("api_name")
        r["api"] = {"kind": kind, "name": name} if kind else None
        r["tegel_fout"] = errors.get(r["id"])
    return rows


def _errors(x):
    """Fouten zoals ze bewaard zijn (tekst, lijst of per naam), ingekort."""
    if isinstance(x, str):
        return logring.cut(x, 1000, _KNOWN.get())
    if isinstance(x, list):
        return [_errors(i) for i in x[:MAX_ERRORS]]
    if isinstance(x, dict):
        return {str(k): _errors(v) for k, v in list(x.items())[:MAX_ERRORS]}
    return x


def brief(value: dict, depth: int = 0) -> dict:
    """Een AppState-waarde teruggebracht tot tijdstippen, fouten en aantallen. Een lijst wordt een aantal, plus de
    rijen met een fout (alleen hun naam en de fout)."""
    out = {}
    for k, x in value.items():
        if k in ERRORS:
            out[k] = _errors(x)
        elif x is None or isinstance(x, (str, int, float, bool)):
            if k in SCALARS:
                out[k] = logring.cut(x, 200, _KNOWN.get()) if isinstance(x, str) else x
        elif isinstance(x, list) and depth == 0:
            bad = [{**{n: i[n] for n in NAMES if n in i}, "error": _errors(i["error"])}
                   for i in x if isinstance(i, dict) and i.get("error")]
            out[k] = {"aantal": len(x), **({"fouten": bad[:MAX_ERRORS]} if bad else {})}
        elif isinstance(x, dict) and depth == 0 and (sub := brief(x, 1)):
            out[k] = sub
    return out


def _selfcheck(v: dict) -> dict:
    off, size, r = v.get("offsite") or {}, v.get("db") or {}, v.get("restore") or {}
    restore = {k: r.get(k) for k in ("status", "at", "dump", "seconds", "alembic", "timescaledb", "postgresql",
                                     "last_ok", "missing_since")}
    if isinstance(r.get("why"), str):
        restore["why"] = logring.cut(r["why"], 200, _KNOWN.get())
    restore["tabellen"] = len(r.get("tables") or {})
    return {"checked_at": v.get("checked_at"), "stale": v.get("stale"), "backup_dir": v.get("backup_dir"),
            "backups": (v.get("backups") or [])[:3], "verified": v.get("verified"), "restore": restore,
            "disks": v.get("disks"), "db": {"total": size.get("total"), "tables": (size.get("tables") or [])[:5]},
            "offsite": {k: off.get(k) for k in ("enabled", "dir", "at", "count", "error", "key_stale")},
            "rollup": v.get("rollup"),
            "alerts": v.get("alerts")}


def _restoretest(v: dict) -> dict:
    history = [h for h in v.get("history") or [] if isinstance(h, dict)]
    out = brief({k: x for k, x in v.items() if k not in ("history", "dry_history", "settings")})
    out["tests"] = len(history)
    if history:
        out["laatste"] = {k: history[0].get(k) for k in ("at", "ok", "manual", "step", "error", "cleanup_error",
                                                          "seconds", "name", "source_vmid", "vmid", "node")}
    return out


def _buitencheck(v: dict) -> dict:
    """De check van buitenaf: tijden, fouten en aantallen, zonder namen of adressen."""
    tiles = [e for e in (v.get("tiles") or {}).values() if isinstance(e, dict)]
    w, mass = v.get("worker") or {}, v.get("mass") or {}
    return {"round_at": v.get("round_at"),
            "worker": {k: w.get(k) for k in ("ok_at", "colo", "script", "fail", "error_at")}
            | ({"error": _errors(w["error"])} if w.get("error") else {}),
            "tegels": len(tiles), "down": sum(e.get("status") == "down" for e in tiles),
            "stil": sum(bool(e.get("quiet")) for e in tiles),
            "massa": {k: mass.get(k) for k in ("since", "failing", "total")} if mass else None,
            "groepen": [{"cause": str(c)[:40], "since": g.get("since"), "count": len(g.get("tiles") or [])}
                        for c, g in (v.get("groups") or {}).items() if isinstance(g, dict)]}
def _exposure(v: dict) -> dict:
    """Netwerk › publiek: tijdstippen, aantallen, ontbrekende rechten en fouten, zonder namen."""
    counts = v.get("counts") if isinstance(v.get("counts"), dict) else {}
    return {"at": v.get("at"), "checked_at": v.get("checked_at"), "never": v.get("never"),
            "counts": {k: x for k, x in counts.items() if isinstance(x, int)},
            "missing": [str(x) for x in v.get("missing") or []], "optional": [str(x) for x in v.get("optional") or []],
            "origin": v.get("origin"), "errors": _errors(list(v.get("errors") or []))}


def _pbs(v: dict) -> dict:
    items = v.get("items") or {}
    return {"aantal": len(v.get("keys") or items), "problemen": _errors(list(items.values()))}


async def _achtergrond(db: AsyncSession) -> dict:
    """Wat de achtergrondtaken laatst vonden (alleen de sleutels uit BACKGROUND, nooit iets uit DENY)."""
    rows = (await db.execute(select(AppState).where(or_(
        AppState.key.in_(BACKGROUND), *[AppState.key.startswith(p, autoescape=True) for p in BACKGROUND_PREFIX]))
        .order_by(AppState.key))).scalars()
    out = {}
    for st in rows:
        v = st.value if isinstance(st.value, dict) else {}
        if st.key == "selfcheck":
            out[st.key] = _selfcheck(v)
        elif st.key == restoretest.STATE_KEY:
            out[st.key] = _restoretest(v)
        elif st.key.startswith("pbs_problems:"):
            out[st.key] = _pbs(v)
        elif st.key == "buitencheck_state":
            out[st.key] = _buitencheck(v)
        elif st.key == "exposure_summary":
            out[st.key] = _exposure(v)
        else:
            out[st.key] = brief(v)
    return out


async def _updates(db: AsyncSession, now: datetime) -> list[dict]:
    rows = await _rows(db, select(
        UpdateRun.id, UpdateRun.target, UpdateRun.target_name, UpdateRun.trigger, UpdateRun.security_only,
        UpdateRun.status, UpdateRun.exit_code, UpdateRun.reboot_needed, UpdateRun.checks, UpdateRun.error,
        UpdateRun.output, UpdateRun.created_at, UpdateRun.started_at, UpdateRun.finished_at, UpdateRun.rolled_back_at)
        .where(UpdateRun.created_at >= now - timedelta(days=UPDATE_DAYS))
        .order_by(UpdateRun.created_at.desc(), UpdateRun.id.desc()).limit(100))
    for r in rows:
        r["error"] = _tail(r["error"], OUTPUT_TAIL)
        r["output"] = _tail(r["output"], OUTPUT_TAIL)
    return rows


def _heal(rules: list[HealRule]) -> list[dict]:
    # De parameters van een actie niet: alleen wat de regel doet.
    return [{"id": r.id, "service_id": r.service_id, "enabled": r.enabled, "after": r.after,
             "max_per_hour": r.max_per_hour,
             "actie": {k: (r.action or {}).get(k) for k in ("kind", "action", "op", "name", "label", "service_id",
                                                             "host_id") if (r.action or {}).get(k) is not None},
             "last_at": r.last_at, "last_result": r.last_result, "dry_run": bool(getattr(r, "dry_run", False))}
            for r in rules]


def _plan(p):
    """Een proefplan, begrensd: hoogstens PROEF_STEPS stappen en van elk script het begin en het einde."""
    if not isinstance(p, dict) or not p:
        return p
    steps = [s for s in p.get("steps") or [] if isinstance(s, dict)]
    out = {**p, "steps": [{**s, "script": logring.cut(s["script"], PROEF_SCRIPT, _KNOWN.get())}
                          if isinstance(s.get("script"), str) else s for s in steps[:PROEF_STEPS]]}
    if len(steps) > PROEF_STEPS:
        out["stappen_weggelaten"] = len(steps) - PROEF_STEPS
    for k in ("checks", "skipped", "after", "warnings"):
        if isinstance(p.get(k), list):
            out[k] = p[k][:MAX_ERRORS]
    return out


async def _proef(db: AsyncSession, rules: list[HealRule]) -> dict:
    """Welke automatische runs alleen als proef lopen, en wat ze laatst zouden gedaan hebben. Elke vlag met een
    standaardwaarde: wie ze nog niet kent (een oudere stand), heeft ze uit."""
    upd = await _value(db, upgrade.SETTINGS_KEY)
    rt = await _value(db, restoretest.STATE_KEY)
    dry = [h for h in rt.get("dry_history") or [] if isinstance(h, dict)]
    dry.sort(key=lambda h: str(h.get("at") or ""), reverse=True)
    events = await _rows(db, select(Event.id, Event.ts, Event.kind, Event.level, Event.title, Event.service_id,
                                    Event.body, Event.data)
                         .where(Event.title.startswith(proef.EVENT_PREFIX, autoescape=True))
                         .order_by(Event.ts.desc(), Event.id.desc()).limit(PROEF_EVENTS))
    for i, e in enumerate(events):
        plan = (e.pop("data") or {}).get("plan")
        if plan and i < PROEF_PLANS:
            e["plan"] = _plan(plan)
            del e["body"]  # dezelfde inhoud als tekst
        elif e["body"]:
            # Een oudere proef: alleen het begin en het einde van de tekst.
            e["body"] = logring.cut(e["body"], 1000, _KNOWN.get())
    return {"vlaggen": {"update_settings.proef": bool(upd.get("proef", False)),
                        "update_settings.cleanup_proef": bool(upd.get("cleanup_proef", False)),
                        "heal_rules.dry_run": sum(1 for r in rules if getattr(r, "dry_run", False)),
                        "restoretest.dry": bool(restoretest.settings(rt).get("dry", False))},
            "update_auto_proef": _plan(await _value(db, "update_auto_proef")) or None,
            "update_cleanup_proef": _plan(await _value(db, "update_cleanup_proef")) or None,
            "restoretest_dry_history": [{**h, "plan": _plan(h.get("plan"))} if "plan" in h else h for h in dry[:3]],
            "tijdlijn": events}


async def _nieuwe_service(db: AsyncSession) -> dict:
    """De laatste runs van Nieuwe service: soort, stand, de stappen met hun stand en fout, en wat nog zelf te doen is.
    Niet de invoer, de calls of wat een stap bewaarde om iets ongedaan te maken (daar staan ID's en oude
    instellingen in): van wat gemaakt of verwijderd is alleen de soort."""
    runs = ns.runs_of(await _value(db, ns.STATE_KEY))
    out = []
    for run in runs[:NS_RUNS]:
        r = ns.effective(run)
        steps = [s for s in r.get("steps") or [] if isinstance(s, dict)]
        out.append({**{k: r.get(k) for k in ("id", "kind", "of", "fqdn", "by", "at", "updated_at", "status",
                                             "undone_by", "can_undo")},
                    "error": _errors(r.get("error")), "warning": _errors(r.get("warning")),
                    "todo": _errors(list(r.get("todo") or [])),
                    "steps": [{**{k: s.get(k) for k in NS_STEP}, "detail": _errors(s.get("detail"))}
                              for s in steps[:MAX_ERRORS]],
                    "created": [c.get("kind") for c in r.get("created") or [] if isinstance(c, dict)][:MAX_ERRORS],
                    "removed": [c.get("kind") for c in r.get("removed") or [] if isinstance(c, dict)][:MAX_ERRORS]})
    return {"echt": await ns.real(db), "runs": len(runs), "laatste": out}


async def _noodplan(db: AsyncSession, now: datetime) -> dict:
    """Hoe het laatste noodplan liep: wanneer, of de laatste poging mislukte (en waarom), welke bronnen mislukten of
    uit een vorig noodplan komen, en de kopie buiten de container. Niet het document of de gegevens zelf."""
    v = await _value(db, noodplan.STATE_KEY)
    srcs = [x for x in v.get("sources") or [] if isinstance(x, dict)]
    off = v.get("offsite") if isinstance(v.get("offsite"), dict) else {}
    failed = v.get("failed") if isinstance(v.get("failed"), dict) else None
    running = v.get("running") if isinstance(v.get("running"), dict) else None
    try:
        n = noodplan.counts(v.get("data")) if v.get("at") else None
    except Exception:  # noqa: BLE001 - een vreemde bewaarde waarde mag de export niet tegenhouden
        n = {"fout": "onleesbaar"}
    return {**{k: v.get(k) for k in ("at", "tried", "trigger", "by", "seconds", "masked", "masked_kinds")},
            "running": {k: running.get(k) for k in ("at", "by")} if running else None,
            "loopt": noodplan.is_busy(v, now),
            "failed": {"at": failed.get("at"), "error": _errors(failed.get("error"))} if failed else None,
            "bronnen": len(srcs),
            "bronnen_fout": [{**{k: x.get(k) for k in ("key", "name", "covered", "from", "failing_since")},
                              "error": _errors(x.get("error"))}
                             for x in srcs if not x.get("ok")][:MAX_ERRORS],
            "offsite": {k: off.get(k) for k in ("enabled", "at")} | {"error": _errors(off.get("error"))},
            "aantallen": n,
            "problemen": [{"key": k, "text": _errors(t)} for k, t in noodplan.problems(v, now)]}


def _browser_text(x, n: int) -> str | None:
    return logring.bound(x, n, _KNOWN.get()) if isinstance(x, str) and x else None


def _browser_path(x) -> str | None:
    """Een pad zonder querystring of #: daar staan soms codes of tokens in."""
    return _browser_text(x.split("?", 1)[0].split("#", 1)[0], BROWSER_PATH) if isinstance(x, str) else None


def browser(entries: list | None) -> dict | None:
    """Wat de browser zelf bijhield: niet opgevangen fouten, verworpen beloftes en mislukte API-verzoeken (methode,
    pad, status). Alleen de laatste BROWSER, elke tekst begrensd; daarna gemaskeerd zoals de rest. Alleen voor deze
    export: dit wordt nergens bewaard."""
    if entries is None:
        return None
    rows = [e for e in entries if isinstance(e, dict)]
    out = []
    for e in rows[-BROWSER:]:
        kind = e.get("kind") if e.get("kind") in BROWSER_KINDS else "?"
        row = {"kind": kind, "at": _browser_text(e.get("at"), 40), "msg": _browser_text(e.get("msg"), BROWSER_TEXT)}
        if kind == "api":
            st = e.get("status")
            row |= {"method": _browser_text(e.get("method"), 10), "path": _browser_path(e.get("path")),
                    "status": st if isinstance(st, int) and not isinstance(st, bool) else None}
        elif e.get("waar"):
            row["waar"] = _browser_path(e.get("waar"))
        out.append(row)
    return {"aantal": len(rows), "regels": out}


async def _logs(db: AsyncSession) -> dict:
    out = {"api": {"pid": os.getpid(), "started": logring.started(), "regels": logring.lines(logring.EXPORT)}}
    for role in ("worker", "syslog"):
        v = await _value(db, logring.state_key(role))
        out[role] = {"at": v.get("at"), "pid": v.get("pid"), "started": v.get("started"),
                     "regels": (v.get("lines") or [])[-logring.EXPORT:]}
    out["tip"] = ("De worker en de syslog-ontvanger bewaren hun regels elke minuut. Wat vlak voor een crash kwam, "
                  "staat in journald: journalctl -u homepage-worker -n 200 (of homepage-api, homepage-syslog), als "
                  "root op de container.")
    return out


# --- samen ------------------------------------------------------------------------------------------------------

async def build(db: AsyncSession, user: User, frontend_nr: int | None = None, ring: list | None = None) -> dict:
    """De hele export, gemaskeerd en klaar voor JSON. Schrijft niets. ring: wat de browser zelf bijhield (POST), of
    None."""
    counts: Counter = Counter()
    raw = set(await known_secrets(db, counts))
    # Een kort wachtwoord of een gewoon woord (homepage, proxmox, ...) overal vervangen, zou het net verraden
    # ("***-worker"). Zulke waarden vangen alleen de patronen; de export zegt dat ze er zijn.
    weak = {v for v in raw if len(v.strip()) < MIN_KNOWN or v.strip().isalpha() and len(v.strip()) <= 12}
    known = variants(raw - weak)
    token = _KNOWN.set(tuple(known))
    try:
        # Eerst alles tekst (tijdstippen ook), dan maskeren: zo ontsnapt er niets via de JSON-codering.
        out = mask_tree(_bounded(jsonable_encoder(await _export(db, user, frontend_nr, ring))), known, counts)
    finally:
        _KNOWN.reset(token)
    if weak:
        counts["zwak"] = len(weak)
        out["let_op"] = (f"{len(weak)} bewaarde wachtwoorden of geheimen zijn kort of een gewoon woord. Die zijn "
                         "alleen gemaskeerd waar ze eruitzien als een wachtwoord (in een url, header of key=value). "
                         "Kies sterkere wachtwoorden, of kijk het bestand extra na voor je het deelt.")
    out["gemaskeerd"] = dict(sorted(counts.items()))
    return out


async def _veilig(naam: str, make) -> dict | list:
    """Ronde 34 nr. 7: één deel van de diagnose dat faalt (rare gegevens, een bug), wordt {"fout": soort}; de rest
    van het bestand komt er wel. Juist dan is de diagnose nodig. Een databasefout niet: de sessie is dan stuk."""
    try:
        return await make()
    except SQLAlchemyError:
        raise
    except Exception as e:  # ook een bug: de diagnose moet er dan juist komen
        log.exception("Diagnose: deel %s faalde", naam)
        return {"fout": type(e).__name__}


async def _nodes(db: AsyncSession, now: datetime) -> dict:
    return nodesleutel.overzicht(await _value(db, nodesleutel.KEY), now, await _value(db, "oidc"),
                                 await _value(db, nodesleutel.WORKER_KEY), await _value(db, nodesleutel.RES_KEY),
                                 nodesleutel.vip_houders(await _value(db, "clusterforge_beheer")))


async def _export(db: AsyncSession, user: User, frontend_nr: int | None, ring: list | None = None) -> dict:
    now = datetime.now(timezone.utc)
    # Eerst de checklist: die vraagt de API's van de tegels (en vult zo ook de fouten per tegel aan). De sessie van
    # het verzoek houdt intussen geen transactie open.
    await db.close()
    setup = await _veilig("instellingen", lambda: _instellingen(db, user))
    rules = list((await db.execute(select(HealRule).order_by(HealRule.id))).scalars())
    aandacht = await _veilig("aandacht", lambda: attention.collect(db, integ.last_errors()))
    aandacht.pop("stale", None)
    # Per bron hoe lang ze duurde (ms), traagste eerst: zo zie je wat Aandacht traag maakt.
    aandacht["duur_ms"] = dict(sorted(attention.TIMINGS.items(), key=lambda kv: -kv[1]))
    export = {
        "formaat": FORMAAT,
        "gemaakt": now.isoformat(),
        "bestand": filename(now),
        "versie": await _veilig("versie", lambda: _versie(db, user, frontend_nr)),
        "processen": await _veilig("processen", lambda: _processen(db, now)),
        "aandacht": aandacht,
        # Per deel van het hoofdscherm (/api/overzicht) hoe lang het duurde (ms), het traagste eerst (ronde 4 nr. 9).
        "overzicht_ms": overzicht_router.tijden(),
        "instellingen": setup,
        "integraties": await _veilig("integraties", lambda: _integraties(db)),
        "achtergrond": await _veilig("achtergrond", lambda: _achtergrond(db)),
        # Ronde 31 nr. 3: de nodes van het dashboard (versie, vingerafdruk van secret.key, client secret leesbaar).
        "nodes": await _veilig("nodes", lambda: _nodes(db, now)),
        "webhooks": await _rows(db, select(
            WebhookSource.id, WebhookSource.name, WebhookSource.kind, WebhookSource.enabled, WebhookSource.service_id,
            WebhookSource.created_at, WebhookSource.last_at, WebhookSource.count, WebhookSource.last_error)
            .order_by(WebhookSource.id)),
        "pushtoestellen": await _rows(db, select(
            PushSubscription.id, PushSubscription.label, PushSubscription.min_level, PushSubscription.created_at,
            PushSubscription.last_ok_at, PushSubscription.fail_count, PushSubscription.last_error,
            PushSubscription.warned, PushSubscription.gone_at).order_by(PushSubscription.id)),
        "zelfherstel": _heal(rules),
        "updates": await _veilig("updates", lambda: _updates(db, now)),
        # Zonder het commando zelf: daar staat soms een wachtwoord in.
        "cron": await _rows(db, select(
            CronJob.id, CronJob.target_name, CronJob.name, CronJob.alias, CronJob.kind, CronJob.schedule,
            CronJob.last_status, CronJob.last_exit, CronJob.last_run_at, CronJob.monitored, CronJob.muted)
            .where(CronJob.removed_at.is_(None), CronJob.last_status.in_(("fout", "gemist")))
            .order_by(CronJob.target_name, CronJob.id)),
        "meldingen": await _rows(db, select(
            Notification.id, Notification.ts, Notification.level, Notification.source, Notification.title,
            Notification.body, Notification.service_id, Notification.read_at)
            .order_by(Notification.ts.desc(), Notification.id.desc()).limit(LAST)),
        "tijdlijn": await _rows(db, select(Event.id, Event.ts, Event.kind, Event.level, Event.title, Event.body,
                                           Event.service_id).order_by(Event.ts.desc(), Event.id.desc()).limit(LAST)),
        "audit": await _rows(db, select(AuditLog.id, AuditLog.ts, AuditLog.user_id, AuditLog.action, AuditLog.detail,
                                        AuditLog.ip).order_by(AuditLog.ts.desc(), AuditLog.id.desc()).limit(LAST)),
        "proef": await _veilig("proef", lambda: _proef(db, rules)),
        "nieuwe_service": await _veilig("nieuwe_service", lambda: _nieuwe_service(db)),
        "noodplan": await _veilig("noodplan", lambda: _noodplan(db, now)),
        "logs": await _veilig("logs", lambda: _logs(db)),
        "browser": browser(ring),
    }
    # Een cronregel kan een wachtwoord bevatten (mysqldump -p..., curl -u ...): de tijdlijn zet het commando van een
    # nieuwe of verdwenen job in de tekst.
    for e in export["tijdlijn"]:
        if e["kind"] == "cron" and e["body"]:
            e["body"] = WITHHELD
    # Een mislukte login bewaart wat er als gebruikersnaam getypt werd: soms het wachtwoord, in het verkeerde vak.
    names = set((await db.execute(select(User.username))).scalars())
    for a in export["audit"]:
        d = a["detail"]
        if a["action"] == "login_failed" and isinstance(d, dict) and d.get("username") not in names:
            a["detail"] = {**d, "username": "***"}
    return export
