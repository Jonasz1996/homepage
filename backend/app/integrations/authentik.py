"""Authentik: de login voor de apps (SSO), via zijn API v3 met een API-token.

Zoals de Authentik-widget van homepage.dev: gebruikers, logins en mislukte logins van de laatste 24 uur, plus wat
homepage.dev niet toont: de versie (en of er een nieuwere is), de workers en of elke outpost verbonden is. Een outpost
zonder verbonden instantie betekent dat de apps erachter (forward-auth via NPM) niet meer binnenlaten.

Alleen lezen: GET op /api/v3/admin/version/, /admin/workers/, /core/users/, /events/events/ (ook verdachte verzoeken
en fouten, ronde 20) en /outposts/instances/,
plus /crypto/certificatekeypairs/ (de vervaldatum van de certificaten), /core/applications/ (de apps achter de
login) en /policies/bindings/ (welke apps voor iedereen open staan, ronde 24); zonder die rechten vallen die gewoon weg.
Het token: in Authentik Directory → Tokens and App passwords → Create, soort API Token, van een (service)account dat
die dingen mag zien (bv. een eigen groep met de rechten view_user, view_event, view_outpost, view_certificatekeypair
en view_application (en view_policybinding), of een beheerder).
"""

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any, ClassVar
from urllib.parse import urlencode

import httpx

from .base import Forbidden, Integration, IntegrationError, ago, cell, field

API = "/api/v3"
FAILED_ERR = 25
# Een instantie van een outpost meldt zich om de paar seconden; langer stil = niet verbonden.
OUTPOST_STALE = 5 * 60
MAX_OUTPOSTS = 50
OUTPOST_PARALLEL = 5
# Zoveel mislukte logins toont het mini dashboard (ronde 12 nr. 1).
FAILED_ROWS = 10
# Mislukte logins per IP (ronde 13 nr. 2): de grootste zoveel, en oranje vanaf zoveel van hetzelfde IP.
TOP_IPS = 5
IP_WARN = 5
MAX_CERTS = 100
MAX_APPS = 200
# Ronde 14 nr. 6: systeemtaken. Nieuwe versies (2025.8+): /tasks/tasks/ met aggregated_status; daarvoor
# /events/system_tasks/ (2024.2+) en nog eerder /admin/system_tasks/, met status.
TASK_PATHS = ("/tasks/tasks/", "/events/system_tasks/", "/admin/system_tasks/")
TASK_BAD = {"error", "rejected"}
MAX_TASKS = 200
TASK_ROWS = 10
# Ronde 15 nr. 4: beheerders, en actieve accounts die lang niet inlogden (een vergeten account is een risico).
MAX_USERS = 500
# Ronde 15 nr. 5: de vragen van het mini dashboard tegelijk, hoogstens zoveel tegelijk.
DETAIL_PARALLEL = 4
IDLE_DAYS = 90
SERVICE_TYPES = {"service_account", "internal_service_account"}
# Ronde 16 nr. 2: de soorten tweede factor (herstelcodes tellen niet: die zijn een reserve, geen factor). Een soort die
# deze versie niet kent (404) wordt overgeslagen.
MFA_PATHS = ("/authenticators/admin/totp/", "/authenticators/admin/webauthn/", "/authenticators/admin/duo/",
             "/authenticators/admin/sms/", "/authenticators/admin/email/")
MAX_DEVICES = 1000
# Verloopt een certificaat binnen zoveel dagen, dan is het veld oranje (Aandacht komt via Tokenverval, ook 30 dagen).
CERT_WARN_DAYS = 30
# Ronde 20 nr. 6: events die op een aanval of een kapotte instelling wijzen, uit de laatste 24 uur.
ALARMS = {"suspicious_request": "verdacht verzoek", "configuration_error": "configuratiefout",
          "system_exception": "uitzondering",
          # Ronde 21 nr. 6: iemand logt in als een ander, en fouten in een policy of property mapping.
          "impersonation_started": "inloggen als ander", "policy_exception": "fout in policy",
          "property_mapping_exception": "fout in property mapping"}
ALARM_ROWS = 15
MAX_BLUEPRINTS = 200
MAX_BINDINGS = 1000
MAX_TOKENS = 500
TOKEN_INTENTS = {"api", "app_password"}


def _n(v: Any) -> int:
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


def _when(ts: Any) -> datetime | None:
    if not ts:
        return None
    try:
        d = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _since(ts: Any) -> dict | None:
    d = _when(ts)
    return {"age": ago(d.timestamp())} if d else None


def login_row(e: dict) -> list[dict]:
    """Eén login, gelukt of mislukt: wanneer, welke naam (bij een mislukte zet Authentik de getypte naam in
    context.username, de gebruiker is dan meestal AnonymousUser) en van welk IP."""
    ctx = e.get("context") if isinstance(e.get("context"), dict) else {}
    user = e.get("user") if isinstance(e.get("user"), dict) else {}
    name = ctx.get("username") or user.get("username") or "?"
    if isinstance(name, dict):  # oudere versies: {"username": ...}
        name = name.get("username") or "?"
    when = _when(e.get("created"))
    return [cell({"age": ago(when.timestamp())} if when else "—"), cell(str(name)[:80]),
            cell(str(e.get("client_ip") or "—")[:64])]


failed_row = login_row


def alarm_row(e: dict) -> list[dict]:
    """Eén verdacht verzoek of fout: wanneer, welke soort, wie, van waar en het bericht."""
    ctx = e.get("context") if isinstance(e.get("context"), dict) else {}
    user = e.get("user") if isinstance(e.get("user"), dict) else {}
    when = _when(e.get("created"))
    other = ctx.get("user") if isinstance(ctx.get("user"), dict) else {}
    msg = (ctx.get("message") or ctx.get("path") or ctx.get("exception") or ctx.get("reason")
           or (f"als {other['username']}" if other.get("username") else "—"))
    return [cell({"age": ago(when.timestamp())} if when else "—"),
            cell(ALARMS.get(str(e.get("action")), str(e.get("action") or "?")), "warn"),
            cell(str(user.get("username") or "—")[:80]), cell(str(e.get("client_ip") or "—")[:64]),
            cell(str(msg)[:200])]


def blueprint_row(b: dict) -> list[dict]:
    when = _when(b.get("last_applied"))
    return [cell(str(b.get("name") or "?")[:80], "warn"), cell(str(b.get("path") or "—")[:120]),
            cell({"age": ago(when.timestamp())} if when else "—")]


def alarms(per_action: list[list[dict] | None]) -> list[dict] | None:
    """Alle soorten samen, nieuwste eerst; None als het token geen events mag zien."""
    if all(x is None for x in per_action):
        return None
    rows = [e for x in per_action if x for e in x]
    return sorted(rows, key=lambda e: _when(e.get("created")) or datetime.min.replace(tzinfo=timezone.utc),
                  reverse=True)


def cert_field(certs: list[dict], now: datetime) -> dict | None:
    """Het certificaat dat het eerst verloopt: rood als het al verlopen is, oranje binnen CERT_WARN_DAYS."""
    dated = sorted((c for c in certs if c.get("expires")), key=lambda c: c["expires"])
    if not dated:
        return None
    first = dated[0]
    days = (first["expires"] - now).total_seconds() / 86400
    if days < 0:
        return field("certificaat", f"{first['name']} verlopen", "err")
    lvl = "warn" if days < CERT_WARN_DAYS else "ok"
    return field("certificaat", f"{first['name']}: nog {int(days)} dagen", lvl)


def app_row(a: dict) -> list[dict]:
    """Eén applicatie: naam (met de link om ze te openen), de soort provider en de naam ervan."""
    prov = a.get("provider_obj") if isinstance(a.get("provider_obj"), dict) else {}
    launch = str(a.get("launch_url") or a.get("meta_launch_url") or "")
    href = launch if launch.lower().startswith(("http://", "https://")) else None
    kind = str(prov.get("verbose_name") or prov.get("component") or "").removeprefix("ak-provider-").removesuffix("-form")
    return [cell(str(a.get("name") or a.get("slug") or "?")[:100], None, href),
            cell(kind or ("geen provider" if not prov else "—"), None if prov else "warn"),
            cell(str(prov.get("name") or "—")[:100])]


def open_apps(apps: list[dict], bound: set[str]) -> list[dict]:
    """Applicaties met een provider maar zonder binding: in Authentik mag dan elke gebruiker erin (een policy, groep of
    gebruiker eraan beperkt dat). Soms zo bedoeld, vaak vergeten."""
    return [a for a in apps if (a.get("provider") or a.get("provider_obj")) and str(a.get("pk")) not in bound]


def by_ip(events: list[dict], top: int = TOP_IPS) -> list[list[dict]]:
    """Ronde 13 nr. 2: mislukte logins per IP (de grootste eerst), met de namen die er vanaf dat IP geprobeerd werden."""
    count: dict[str, int] = {}
    names: dict[str, set[str]] = {}
    for e in events:
        ip = str(e.get("client_ip") or "—")[:64]
        count[ip] = count.get(ip, 0) + 1
        name = login_row(e)[1]["v"]
        if name != "?":
            names.setdefault(ip, set()).add(name)
    rows = []
    for ip, n in sorted(count.items(), key=lambda x: (-x[1], x[0]))[:top]:
        tried = sorted(names.get(ip) or [])
        rows.append([cell(ip), cell(n, "warn" if n >= IP_WARN else None),
                     cell(", ".join(tried[:5]) + (" …" if len(tried) > 5 else "") or "—")])
    return rows


def _task_message(msgs: Any) -> str:
    """Het laatste bericht van een taak: een tekst (oud) of een logregel {"event": ...} (nieuw)."""
    if not isinstance(msgs, list) or not msgs:
        return ""
    last = msgs[-1]
    return str((last.get("event") or "") if isinstance(last, dict) else last)[:300]


def task_failed(t: dict) -> dict | None:
    """Een mislukte taak als {name, when, message}, of None als de taak niet mislukt is (oude en nieuwe vorm)."""
    status = str(t.get("aggregated_status") or t.get("status") or "").lower()
    if status not in TASK_BAD:
        return None
    name = t.get("actor_name") or t.get("full_name") or t.get("name") or t.get("description") or "?"
    if t.get("uid") and t.get("uid") not in str(name):
        name = f"{name} ({t['uid']})"
    when = _when(t.get("mtime") or t.get("finish_timestamp") or t.get("start_timestamp"))
    return {"name": str(name)[:120], "when": when, "message": _task_message(t.get("messages"))}


def task_row(t: dict) -> list[dict]:
    return [cell(t["name"]), cell({"age": ago(t["when"].timestamp())} if t["when"] else "—"),
            cell(t["message"] or "—", "err")]


def user_row(u: dict, now: datetime, idle: bool = False) -> list[dict]:
    last = _when(u.get("last_login"))
    name = str(u.get("username") or "?")[:80]
    if u.get("name") and u.get("name") != u.get("username"):
        name = f"{name} ({str(u['name'])[:60]})"
    return [cell(name), cell({"age": ago(last.timestamp())} if last else "nooit", "warn" if idle else None)]


def idle_users(users: list[dict], now: datetime, days: int = IDLE_DAYS) -> list[dict]:
    """Actieve, gewone accounts zonder login in de laatste `days` dagen (of nooit), langst geleden eerst."""
    cut = now - timedelta(days=days)
    out = [u for u in users if u.get("is_active", True) and str(u.get("type") or "") not in SERVICE_TYPES
           and (_when(u.get("last_login")) or datetime.min.replace(tzinfo=timezone.utc)) < cut]
    return sorted(out, key=lambda u: _when(u.get("last_login")) or datetime.min.replace(tzinfo=timezone.utc))


def device_owner(d: dict):
    """De pk van de eigenaar van een authenticator: een getal, of een object met pk (afhankelijk van de versie)."""
    u = d.get("user")
    return u.get("pk") if isinstance(u, dict) else u


def without_mfa(users: list[dict], owners: set) -> list[dict]:
    """Actieve, gewone accounts zonder tweede factor; beheerders eerst, dan op naam."""
    out = [u for u in users if u.get("is_active", True) and str(u.get("type") or "") not in SERVICE_TYPES
           and u.get("pk") not in owners]
    return sorted(out, key=lambda u: (not u.get("is_superuser"), str(u.get("username") or "")))


def mfa_row(u: dict, now: datetime) -> list[dict]:
    return [*user_row(u, now)[:1], cell("beheerder" if u.get("is_superuser") else "gebruiker",
                                         "err" if u.get("is_superuser") else "warn"), *user_row(u, now)[1:]]


def version_field(v: dict) -> dict:
    cur = str(v.get("version_current") or "?")
    latest = str(v.get("version_latest") or "")
    if v.get("outdated") and latest:
        return field("versie", f"{cur} (nieuwer: {latest})", "warn")
    return field("versie", cur, "ok" if v.get("version_current") else None)


def outpost_state(o: dict, health: list[dict], now: datetime) -> tuple[str, str | None]:
    """(tekst, niveau) van één outpost: verbonden als een instantie zich de laatste minuten meldde."""
    seen = [d for d in (_when(h.get("last_seen")) for h in health) if d]
    fresh = [d for d in seen if (now - d).total_seconds() < OUTPOST_STALE]
    if not health:
        return "niet verbonden", "err"
    if not fresh:
        return "stil sinds " + (max(seen).astimezone(timezone.utc).strftime("%d/%m %H:%M") + " UTC" if seen else "?"), "err"
    if any(h.get("version_outdated") for h in health):
        return f"verbonden ({len(fresh)}), oude versie", "warn"
    return f"verbonden ({len(fresh)})", "ok"


class Authentik(Integration):
    name = "authentik"
    label = "Authentik"
    config_help: ClassVar[dict[str, str]] = {
        "url": "https://auth.jbogaert.be (het adres van Authentik, zonder /api; of rechtstreeks http://<IP>:9000)",
        "insecure": "true bij https met een zelfondertekend certificaat (bv. https://<IP>:9443)",
        "failed_err": "rood vanaf zoveel mislukte logins in 24 uur (standaard 25; een mogelijke aanval)",
        "token_identifier": "de Identifier van het API-token in Authentik (voor Tokenverval; leeg = het enige API-token "
                            "dat dit account ziet)",
    }
    secret_help: ClassVar[dict[str, str]] = {"token": "API-token (Authentik: Directory → Tokens and App passwords → Create, soort API Token)"}
    call_prefix = API
    explain_401 = True

    def headers(self) -> dict:
        return {"Authorization": f"Bearer {self.need('token')[0]}", "Accept": "application/json"}

    async def call_auth(self) -> dict:
        return {"headers": self.headers()}

    def _error_detail(self, r: httpx.Response) -> str | None:
        # Authentik geeft {"detail": "..."} bij 401/403 (token ongeldig, geen recht).
        try:
            body = r.json()
        except ValueError:
            return None
        if isinstance(body, dict) and isinstance(body.get("detail"), str) and body["detail"]:
            return f"Authentik: {body['detail'][:200]} (HTTP {r.status_code})"
        return None

    async def get(self, path: str, **params) -> Any:
        q = f"?{urlencode(params)}" if params else ""
        return await self.request("GET", f"{API}{path}{q}", headers=self.headers())

    async def version(self) -> dict:
        v = await self.get("/admin/version/")
        if not isinstance(v, dict) or "version_current" not in v:
            raise IntegrationError("Geen antwoord van de API van Authentik: klopt de url (zonder /api)?")
        return v

    async def count(self, path: str, **params) -> int | None:
        """Het aantal uit de paginering (één resultaat ophalen is genoeg), of None als het token het niet mag zien."""
        try:
            data = await self.get(path, page_size=1, **params)
        except IntegrationError:
            return None
        return _n((data or {}).get("pagination", {}).get("count")) if isinstance(data, dict) else None

    async def workers(self) -> int | None:
        try:
            w = await self.get("/admin/workers/")
        except IntegrationError:
            return None
        # Oudere versies: {"count": n}; nieuwere: een lijst met een regel per worker.
        if isinstance(w, list):
            return len(w)
        return _n(w.get("count")) if isinstance(w, dict) else None

    async def day_events(self, action: str) -> list[dict] | None:
        """Gebeurtenissen van deze soort in de laatste 24 uur (nieuwste eerst, tot 500), of None als het token ze niet
        mag zien. Per tegel één keer opgevraagd: de tegel en het mini dashboard gebruiken dezelfde lijst."""
        cache = self.__dict__.setdefault("_day_events", {})
        if action not in cache:
            try:
                data = await self.get("/events/events/", action=action, ordering="-created", page_size=500)
            except IntegrationError:
                data = None
            if not isinstance(data, dict):
                cache[action] = None
            else:
                since = datetime.now(timezone.utc) - timedelta(days=1)
                cache[action] = [e for e in data.get("results") or []
                                 if isinstance(e, dict) and (_when(e.get("created")) or since) > since]
        return cache[action]

    async def logins(self, action: str) -> int | None:
        """Het aantal gebeurtenissen van deze soort in de laatste 24 uur."""
        events = await self.day_events(action)
        return None if events is None else len(events)

    async def recent_events(self, action: str) -> list[dict] | None:
        """De laatste FAILED_ROWS gebeurtenissen van deze soort, nieuwste eerst, of None als het token de events niet
        mag zien."""
        try:
            data = await self.get("/events/events/", action=action, ordering="-created", page_size=FAILED_ROWS)
        except IntegrationError:
            return None
        rows = (data.get("results") or []) if isinstance(data, dict) else []
        return [e for e in rows if isinstance(e, dict)][:FAILED_ROWS]

    async def failed_events(self) -> list[dict] | None:
        return await self.recent_events("login_failed")

    async def certificates(self) -> list[dict] | None:
        """De certificaten in Authentik (ronde 12 nr. 2): [{name, expires}] met expires een datetime of None, of None
        als het token ze niet mag zien (recht view_certificatekeypair)."""
        try:
            data = await self.get("/crypto/certificatekeypairs/", page_size=MAX_CERTS)
        except IntegrationError:
            return None
        rows = (data.get("results") or []) if isinstance(data, dict) else []
        return [{"name": str(c.get("name") or "?")[:100], "expires": _when(c.get("cert_expiry"))}
                for c in rows if isinstance(c, dict)]

    async def applications(self) -> list[dict] | None:
        """De applicaties in Authentik (ronde 12 nr. 4), of None als het token ze niet mag zien (recht
        view_application)."""
        try:
            data = await self.get("/core/applications/", page_size=MAX_APPS, ordering="name")
        except IntegrationError:
            return None
        rows = (data.get("results") or []) if isinstance(data, dict) else []
        return [a for a in rows if isinstance(a, dict)]

    async def orphan_providers(self) -> list[dict] | None:
        """Ronde 23 nr. 6: providers die aan geen applicatie hangen (ook niet als backchannel), of None als het token ze
        niet mag zien. Zo'n provider is vergeten of half opgeruimd: hij doet niets, maar kan nog een geheim bevatten."""
        try:
            data = await self.get("/providers/all/", page_size=MAX_APPS)
        except IntegrationError:
            return None
        rows = (data.get("results") or []) if isinstance(data, dict) else []
        return [p for p in rows if isinstance(p, dict) and not p.get("assigned_application_name")
                and not p.get("assigned_backchannel_application_name")]

    async def bound_targets(self) -> set[str] | None:
        """Ronde 24 nr. 4: de pk's waar een ingeschakelde binding (policy, groep of gebruiker) aan hangt, of None als het
        token ze niet mag zien (recht view_policybinding)."""
        try:
            data = await self.get("/policies/bindings/", page_size=MAX_BINDINGS)
        except IntegrationError:
            return None
        rows = data.get("results") if isinstance(data, dict) else data
        return {str(b.get("target")) for b in (rows or []) if isinstance(b, dict) and b.get("enabled", True)
                and b.get("target")}

    async def forever_tokens(self) -> list[dict] | None:
        """Ronde 25 nr. 4: API-tokens en app-wachtwoorden die nooit verlopen (expiring=false), zonder de tokens die
        Authentik zelf beheert (outposts: managed), of None als het token ze niet mag zien (recht view_token)."""
        try:
            data = await self.get("/core/tokens/", page_size=MAX_TOKENS, ordering="identifier")
        except IntegrationError:
            return None
        rows = data.get("results") if isinstance(data, dict) else data
        return [t for t in (rows or []) if isinstance(t, dict) and t.get("expiring") is False and not t.get("managed")
                and str(t.get("intent") or "") in TOKEN_INTENTS]

    async def users(self) -> list[dict] | None:
        """De actieve accounts (ronde 15 nr. 4), of None als het token ze niet mag zien (recht view_user)."""
        try:
            data = await self.get("/core/users/", is_active="true", page_size=MAX_USERS, ordering="username")
        except IntegrationError:
            return None
        rows = (data.get("results") or []) if isinstance(data, dict) else []
        return [u for u in rows if isinstance(u, dict)]

    async def mfa_owners(self) -> set | None:
        """De accounts met minstens één tweede factor (ronde 16 nr. 2), of None als het token de authenticators niet
        mag zien (recht view_totpdevice en de andere soorten)."""
        owners: set = set()
        seen = False
        for path in MFA_PATHS:
            try:
                data = await self.get(path, page_size=MAX_DEVICES)
            except Forbidden:
                return None
            except IntegrationError:  # 404: deze soort bestaat niet in deze versie
                continue
            seen = True
            rows = data.get("results") if isinstance(data, dict) else data
            owners |= {device_owner(d) for d in (rows or []) if isinstance(d, dict)} - {None}
        return owners if seen else None

    async def broken_blueprints(self) -> list[dict] | None:
        """Ronde 22 nr. 7: ingeschakelde blueprints met status error, of None als het token ze niet mag zien."""
        try:
            data = await self.get("/managed/blueprints/", page_size=MAX_BLUEPRINTS)
        except IntegrationError:
            return None
        rows = data.get("results") if isinstance(data, dict) else data
        return [b for b in (rows or []) if isinstance(b, dict) and b.get("enabled", True)
                and str(b.get("status") or "").lower() == "error"]

    async def failed_tasks(self) -> list[dict] | None:
        """De mislukte systeemtaken (ronde 14 nr. 6), nieuwste eerst, of None als het token ze niet mag zien of deze
        versie ze niet kent."""
        for path in TASK_PATHS:
            try:
                data = await self.get(path, page_size=MAX_TASKS)
            except Forbidden:
                return None
            except IntegrationError:  # 404: een andere versie, dus het volgende pad
                continue
            rows = data.get("results") if isinstance(data, dict) else data
            bad = [x for x in (task_failed(t) for t in (rows or []) if isinstance(t, dict)) if x]
            old = datetime.min.replace(tzinfo=timezone.utc)
            return sorted(bad, key=lambda x: x["when"] or old, reverse=True)
        return None

    async def outposts(self) -> list[tuple[dict, list[dict]]]:
        """Elke outpost met de gezondheid van zijn instanties. Die vragen gaan tegelijk (ronde 12 nr. 7), hoogstens
        OUTPOST_PARALLEL tegelijk, zodat veel outposts de tegel niet traag maken en Authentik niet overspoeld wordt."""
        try:
            data = await self.get("/outposts/instances/", page_size=MAX_OUTPOSTS)
        except Forbidden:  # ronde 13 nr. 8: zonder view_outpost valt alleen dit deel weg, niet de hele tegel
            return []
        rows = [o for o in ((data.get("results") or []) if isinstance(data, dict) else []) if isinstance(o, dict)]
        gate = asyncio.Semaphore(OUTPOST_PARALLEL)

        async def health(o: dict) -> list[dict]:
            async with gate:
                try:
                    h = await self.get(f"/outposts/instances/{o.get('pk')}/health/")
                except IntegrationError:
                    return []
            return h if isinstance(h, list) else []

        return list(zip(rows, await asyncio.gather(*(health(o) for o in rows))))

    # --- check van de tegel --------------------------------------------------------

    def failed_limit(self) -> int:
        try:
            n = int(self.config.get("failed_err") or FAILED_ERR)
        except (TypeError, ValueError):
            n = FAILED_ERR
        return max(n, 1)

    async def health(self) -> dict:
        """Rood als het token niet werkt, er geen worker loopt, een outpost niet verbonden is of er (ronde 11 nr. 6)
        failed_err of meer mislukte logins waren in 24 uur. De vier vragen gaan tegelijk (ronde 16 nr. 9); de fouten
        komen in dezelfde volgorde als toen ze na elkaar liepen (eerst de versie: token of adres fout)."""
        v, workers, outposts, failed = await self._all(self.version(), self.workers(), self.outposts(),
                                                       self.logins("login_failed"))
        if workers == 0:
            raise IntegrationError("Geen worker van Authentik actief (e-mails, outposts en taken blijven liggen)")
        now = datetime.now(timezone.utc)
        bad = [str(o.get("name") or "?") for o, h in outposts if outpost_state(o, h, now)[1] == "err"]
        if bad:
            raise IntegrationError(f"Outpost niet verbonden: {', '.join(bad)}"[:200])
        if failed is not None and failed >= self.failed_limit():
            raise IntegrationError(f"{failed} mislukte logins in 24 uur (rood vanaf {self.failed_limit()}): "
                                   "kijk in Authentik bij Events van wie en van waar")
        return {"version": v.get("version_current")}

    # --- tegel ---------------------------------------------------------------------

    async def _all(self, *coros) -> list:
        """Ronde 15 nr. 5: tegelijk, met een grens (DETAIL_PARALLEL), in de volgorde van de argumenten. Faalt er een
        (de versie: token of adres fout), dan die fout, zoals toen ze na elkaar liepen; de andere lopen wel af."""
        gate = self.__dict__.setdefault("_gate", asyncio.Semaphore(DETAIL_PARALLEL))

        async def one(c):
            async with gate:
                return await c
        out = await asyncio.gather(*(one(c) for c in coros), return_exceptions=True)
        for x in out:
            if isinstance(x, BaseException):
                raise x
        return out

    async def _fields(self) -> tuple[dict, list[dict]]:
        v, users, ok, failed = await self._all(self.version(), self.count("/core/users/", is_active="true"),
                                               self.logins("login"), self.logins("login_failed"))
        out = [version_field(v)]
        if users is not None:
            out.append(field("gebruikers", users))
        if ok is not None:
            out.append(field("logins 24u", ok))
        if failed is not None:
            out.append(field("mislukt 24u", failed,
                             "err" if failed >= self.failed_limit() else "warn" if failed else "ok"))
        return v, out

    async def summary(self) -> list[dict]:
        _, fields = await self._fields()
        return fields

    # --- mini dashboard ---------------------------------------------------------------

    async def detail(self) -> dict:
        # Eerst de velden (die vullen ook de cache van de logins van 24 uur), dan de rest tegelijk.
        v, fields = await self._fields()
        (workers, outposts, certs, tasks, users, apps, logins, failed,
         day_failed, owners, blueprints, orphans, bound, forever, *alarm_lists) = await self._all(
            self.workers(), self.outposts(), self.certificates(), self.failed_tasks(), self.users(),
            self.applications(), self.recent_events("login"), self.failed_events(), self.day_events("login_failed"),
            self.mfa_owners(), self.broken_blueprints(), self.orphan_providers(), self.bound_targets(), self.forever_tokens(),
            *(self.day_events(a) for a in ALARMS))
        alarm = alarms(alarm_lists)
        now = datetime.now(timezone.utc)
        rows = []
        for o, h in outposts:
            text, lvl = outpost_state(o, h, now)
            last = max((d for d in (_when(x.get("last_seen")) for x in h) if d), default=None)
            versions = sorted({str(x.get("version") or "?") for x in h})
            rows.append([cell(o.get("name") or "?"), cell(o.get("type") or "—"), cell(text, lvl),
                         cell(", ".join(versions) or "—"),
                         cell({"age": ago(last.timestamp())} if last else "—"),
                         cell(len(o.get("providers") or []))])
        cert = cert_field(certs, now) if certs else None
        extra = [cert] if cert else []
        if tasks is not None:
            extra.append(field("mislukte taken", len(tasks), "warn" if tasks else "ok"))
        if alarm is not None:
            extra.append(field("verdacht 24u", len(alarm), "warn" if alarm else "ok"))
        if blueprints is not None:
            extra.append(field("blueprints met fout", len(blueprints), "warn" if blueprints else "ok"))
        if orphans is not None:
            extra.append(field("providers zonder app", len(orphans), "warn" if orphans else "ok"))
        # Ronde 24 nr. 4: een app (met provider) zonder enige binding laat elke gebruiker van Authentik binnen.
        unbound = open_apps(apps, bound) if apps is not None and bound is not None else None
        if unbound is not None:
            extra.append(field("open voor iedereen", len(unbound), "warn" if unbound else "ok"))
        if forever is not None:
            extra.append(field("tokens zonder vervaldatum", len(forever), "warn" if forever else "ok"))
        info = fields + extra + [
            field("workers", workers if workers is not None else "—",
                  "err" if workers == 0 else "ok" if workers else None),
            field("nieuwste versie", v.get("version_latest") or "—"),
            field("build", str(v.get("build_hash") or "—")[:12]),
        ]
        sections = [
            {"kind": "kv", "title": "Authentik", "items": info, "href": self.base},
            {"kind": "table", "title": "outposts", "columns": ["naam", "soort", "status", "versie", "laatst gezien",
                                                               "providers"],
             "empty": "Geen outposts (of het token mag ze niet zien).", "rows": rows},
        ]
        if users is not None:
            admins = [u for u in users if u.get("is_superuser")]
            idle = idle_users(users, now)
            info.insert(len(fields), field("beheerders", len(admins)))
            sections.append({"kind": "table", "title": "beheerders", "columns": ["account", "laatste login"],
                             "empty": "Geen beheerders gevonden.", "rows": [user_row(u, now) for u in admins]})
            bare = without_mfa(users, owners) if owners is not None else None
            if bare is not None:
                admins_bare = sum(1 for u in bare if u.get("is_superuser"))
                info.insert(len(fields) + 1, field("zonder 2FA", len(bare),
                                                   "err" if admins_bare else "warn" if bare else "ok"))
            if bare:
                sections.append({"kind": "table", "title": "zonder tweede factor",
                                 "columns": ["account", "rol", "laatste login"], "filter": len(bare) > 10,
                                 "rows": [mfa_row(u, now) for u in bare]})
            if idle:
                sections.append({"kind": "table", "title": f"actief, maar {IDLE_DAYS} dagen niet ingelogd",
                                 "columns": ["account", "laatste login"], "filter": len(idle) > 10,
                                 "rows": [user_row(u, now, True) for u in idle]})
        if alarm:
            sections.append({"kind": "table", "title": "verdacht en fouten (24 uur)",
                             "columns": ["wanneer", "soort", "wie", "IP", "bericht"], "filter": len(alarm) > 10,
                             "rows": [alarm_row(e) for e in alarm[:ALARM_ROWS]]})
        if blueprints:
            sections.append({"kind": "table", "title": "blueprints met een fout",
                             "columns": ["naam", "pad", "laatst toegepast"],
                             "rows": [blueprint_row(b) for b in blueprints[:TASK_ROWS]]})
        if orphans:
            sections.append({"kind": "table", "title": "providers zonder applicatie", "columns": ["naam", "soort"],
                             "filter": len(orphans) > 10,
                             "rows": [[cell(str(p.get("name") or "?")[:80], "warn"),
                                       cell(str(p.get("verbose_name") or p.get("component") or "—")[:60])]
                                      for p in orphans]})
        if unbound:
            sections.append({"kind": "table", "title": "apps zonder beleid (open voor elke gebruiker)",
                             "columns": ["naam", "provider", "naam provider"], "filter": len(unbound) > 10,
                             "rows": [app_row(a) for a in unbound]})
        if forever:
            sections.append({"kind": "table", "title": "tokens die nooit verlopen",
                             "columns": ["token", "soort", "van", "beschrijving"], "filter": len(forever) > 10,
                             "rows": [[cell(str(t.get("identifier") or "?")[:80], "warn"),
                                       cell("app-wachtwoord" if t.get("intent") == "app_password" else "API"),
                                       cell(str((t.get("user_obj") or {}).get("username") or "—")[:80]),
                                       cell(str(t.get("description") or "—")[:120])] for t in forever]})
        if tasks:
            sections.append({"kind": "table", "title": "mislukte taken", "columns": ["taak", "wanneer", "bericht"],
                             "rows": [task_row(t) for t in tasks[:TASK_ROWS]]})
        if apps is not None:
            sections.append({"kind": "table", "title": "applicaties", "filter": len(apps) > 10,
                             "columns": ["naam", "provider", "naam provider"],
                             "empty": "Geen applicaties.", "rows": [app_row(a) for a in apps]})
        if logins is not None:
            # Ronde 13 nr. 1: wie er laatst binnenkwam, wanneer en van waar.
            sections.append({"kind": "table", "title": "laatste logins", "columns": ["wanneer", "wie", "IP"],
                             "empty": "Geen logins.", "rows": [login_row(e) for e in logins]})
        if day_failed:
            sections.append({"kind": "table", "title": "mislukte logins per IP (24 uur)",
                             "columns": ["IP", "aantal", "geprobeerde namen"], "rows": by_ip(day_failed)})
        if failed is not None:
            sections.append({"kind": "table", "title": "laatste mislukte logins", "columns": ["wanneer", "naam", "IP"],
                             "empty": "Geen mislukte logins.", "rows": [login_row(e) for e in failed]})
        return {"sections": sections}
