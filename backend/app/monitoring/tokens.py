"""Vervaldatum van de API-tokens (verbeterplan ronde 3, stap 4).

Een verlopen token zie je anders pas als een functie stopt (de nachtelijke updates, de back-upcheck, Netwerk ›
publiek). Twee keer per dag vraagt de worker per API wanneer zijn token(s) verlopen, waar de API dat zelf vertelt:

- Proxmox VE en PBS: GET /access/users/<gebruiker>/token/<naam> met dat token zelf (expire, 0 = nooit). Voor het
  lees- en het actietoken apart.
- Cloudflare (DNS, Tunnel en het Workers-token): GET /user/tokens/verify, en voor een account-token
  /accounts/<id>/tokens/verify (expires_on, leeg = nooit).
- Home Assistant: het long-lived token is een JWT met exp (zonder netwerk).
- GitHub (projectstatus): de header github-authentication-token-expiration bij elke call.
- Authentik (ronde 10 nr. 3): GET /api/v3/core/tokens/?identifier=<token_identifier> (expires, expiring=false =
  nooit). Zonder token_identifier het enige API-token dat het account ziet.

Andere API's (NPM, OPNsense, Zabbix, AdGuard, ...) gebruiken een gebruiker of een sleutel zonder vervaldatum: die
staan er niet in. Opslag in AppState (token_expiry), geen tabel. Aandacht toont wat binnen 30 dagen verloopt; één
melding op 14 dagen en één als het verlopen is.
"""

import asyncio
import base64
import json
import logging
from datetime import datetime, timezone
from urllib.parse import quote

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import ensure_state
from ..deps import notify
from ..integrations import IntegrationError, from_api
from ..integrations.cloudflare import API as CF_API
from ..models import ApiConnection

log = logging.getLogger("homepage.tokens")

STATE_KEY = "token_expiry"
EVERY = 12 * 3600
WARN_DAYS = 30
ERR_DAYS = 7
NOTIFY_DAYS = 14
KINDS = ("proxmox", "proxmoxbackupserver", "cloudflare", "cloudflared", "homeassistant", "projectstatus", "authentik")
TIMEOUT = 15


def _iso(dt: datetime | None) -> str | None:
    return dt.astimezone(timezone.utc).isoformat() if dt else None


def _from_epoch(v) -> datetime | None:
    try:
        n = int(v or 0)
    except (TypeError, ValueError):
        return None
    return datetime.fromtimestamp(n, timezone.utc) if n > 0 else None


def _from_iso(v) -> datetime | None:
    if not v:
        return None
    try:
        dt = datetime.fromisoformat(str(v).replace("Z", "+00:00").replace(" UTC", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def jwt_exp(token: str | None) -> datetime | None:
    """exp uit een JWT (zonder de handtekening na te gaan: alleen om te tonen wanneer het verloopt)."""
    parts = str(token or "").split(".")
    if len(parts) != 3:
        return None
    try:
        body = json.loads(base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4)))
    except (ValueError, TypeError):
        return None
    return _from_epoch(body.get("exp")) if isinstance(body, dict) else None


def entry(label: str, *, expires: datetime | None = None, never: bool = False, error: str | None = None) -> dict:
    return {"label": label, "expires": _iso(expires), "never": never and expires is None, "error": error}


async def _pve_token(integ, label: str, token_id: str, headers: dict, prefix: str = "/api2/json") -> dict:
    user, _, name = token_id.partition("!")
    if not user or not name:
        return entry(label, error="geen token-id als gebruiker@realm!naam")
    data = await integ.request("GET", f"{prefix}/access/users/{quote(user, safe='')}/token/{quote(name, safe='')}",
                               headers=headers)
    d = (data or {}).get("data") or {}
    exp = _from_epoch(d.get("expire"))
    return entry(label, expires=exp, never=not exp)


async def _proxmox(integ) -> list[dict]:
    out = []
    pairs = [("leestoken", integ.secrets.get("username"), False)]
    if integ.split:
        pairs.append(("actietoken", integ.secrets.get("action_username"), True))
    for label, tid, write in pairs:
        try:
            out.append(await _pve_token(integ, f"{label} {tid}", str(tid or ""), integ.headers(write)))
        except IntegrationError as e:
            out.append(entry(f"{label} {tid}", error=str(e)[:200]))
    return out


async def _pbs(integ) -> list[dict]:
    tid = str(integ.secrets.get("username") or "")
    try:
        return [await _pve_token(integ, f"token {tid}", tid, integ.headers())]
    except IntegrationError as e:
        return [entry(f"token {tid}", error=str(e)[:200])]


async def _cf_verify(client, token: str, account: str | None) -> tuple[datetime | None, bool]:
    """(vervaldatum, nooit). Eerst als gebruikerstoken, dan als account-token."""
    paths = ["/user/tokens/verify"] + ([f"/accounts/{account}/tokens/verify"] if account else [])
    last = "Cloudflare kent dit token niet"
    for p in paths:
        try:
            r = await client.get(CF_API + p, headers={"Authorization": f"Bearer {token}"}, timeout=TIMEOUT)
        except Exception as e:  # netwerkfouten als tekst
            raise IntegrationError(f"Cloudflare niet bereikbaar: {type(e).__name__}") from e
        try:
            data = r.json()
        except ValueError:
            data = {}
        res = (data or {}).get("result") if isinstance(data, dict) else None
        if r.status_code == 200 and isinstance(res, dict) and data.get("success", True):
            exp = _from_iso(res.get("expires_on"))
            return exp, exp is None
        last = f"Cloudflare: HTTP {r.status_code}"
    raise IntegrationError(last)


async def _cloudflare(integ) -> list[dict]:
    out = []
    account = str(integ.config.get("account") or "").strip().lower() or None
    for key, label in (("token", "API-token"), ("workers_token", "Workers-token")):
        tok = integ.secrets.get(key)
        if not tok:
            continue
        try:
            exp, never = await _cf_verify(integ.client, tok, account)
            out.append(entry(label, expires=exp, never=never))
        except IntegrationError as e:
            out.append(entry(label, error=str(e)[:200]))
    return out


async def _homeassistant(integ) -> list[dict]:
    tok = integ.secrets.get("token")
    if not tok:
        return []
    exp = jwt_exp(tok)
    return [entry("long-lived token", expires=exp, never=exp is None)]


async def _github(integ) -> list[dict]:
    if not integ.secrets.get("token"):
        return []
    try:
        r = await integ._send("GET", "/rate_limit", headers=integ.headers())
    except IntegrationError as e:
        return [entry("token", error=str(e)[:200])]
    raw = r.headers.get("github-authentication-token-expiration")
    exp = _from_iso(raw.replace(" UTC", "").strip() + "+00:00") if raw else None
    return [entry("token", expires=exp, never=exp is None)]


async def _authentik(integ) -> list[dict]:
    if not integ.secrets.get("token"):
        return []
    ident = str(integ.config.get("token_identifier") or "").strip()
    try:
        data = await (integ.get("/core/tokens/", identifier=ident) if ident
                      else integ.get("/core/tokens/", intent="api", page_size=20))
    except IntegrationError as e:
        return [entry("API-token", error=str(e)[:200])]
    rows = [r for r in ((data or {}).get("results") or []) if isinstance(r, dict)]
    if ident:
        rows = [r for r in rows if r.get("identifier") == ident]
        if not rows:
            return [entry(f"API-token {ident}", error="Authentik kent geen token met die identifier")]
    elif len(rows) != 1:
        # Meer dan één (een admin ziet alle tokens): niet raden welk het onze is.
        return []
    t = rows[0]
    label = f"API-token {t.get('identifier') or ''}".strip()
    exp = _from_iso(t.get("expires")) if t.get("expiring", True) else None
    return [entry(label, expires=exp, never=exp is None)]


async def _authentik_all(integ) -> list[dict]:
    """Het API-token en (ronde 12 nr. 2) de certificaten in Authentik: die van de outposts, SAML en OIDC verlopen ook.
    Mag het token de certificaten niet zien, dan vallen ze gewoon weg."""
    out = await _authentik(integ)
    if not integ.secrets.get("token"):
        return out
    for c in await integ.certificates() or []:
        out.append(entry(f"certificaat {c['name']}", expires=c["expires"], never=c["expires"] is None))
    return out


CHECKS = {"proxmox": _proxmox, "proxmoxbackupserver": _pbs, "cloudflare": _cloudflare, "cloudflared": _cloudflare,
          "homeassistant": _homeassistant, "projectstatus": _github, "authentik": _authentik_all}


async def check_api(integ, kind: str) -> list[dict]:
    try:
        return await asyncio.wait_for(CHECKS[kind](integ), TIMEOUT * 2)
    except (IntegrationError, asyncio.TimeoutError) as e:
        return [entry("token", error=str(e)[:200] or "time-out")]


def days_left(e: dict, now: datetime) -> float | None:
    exp = _from_iso(e.get("expires"))
    return (exp - now).total_seconds() / 86400 if exp else None


async def run_tokens(db: AsyncSession, http, now: datetime | None = None, only: int | None = None) -> dict:
    """De ronde van de worker: per API de tokens nagaan, bewaren, en melden wat binnenkort verloopt.

    only: alleen deze API (na een nieuw token in API-beheer); de andere blijven zoals de laatste ronde ze vond."""
    now = now or datetime.now(timezone.utc)
    q = select(ApiConnection).where(ApiConnection.kind.in_(KINDS)).order_by(ApiConnection.id)
    if only is not None:
        q = q.where(ApiConnection.id == only)
    conns = (await db.execute(q)).scalars().all()
    todo = []
    for a in conns:
        try:
            todo.append((a.id, a.name, a.kind, from_api(a, {}, http)))
        except IntegrationError as e:
            todo.append((a.id, a.name, a.kind, e))
    await db.commit()  # geen open transactie tijdens de calls naar buiten
    results = await asyncio.gather(*(check_api(i, kind) if not isinstance(i, Exception)
                                     else asyncio.sleep(0, [entry("token", error=str(i)[:200])])
                                     for _, _, kind, i in todo))
    st = await ensure_state(db, STATE_KEY, {})
    prev = (st.value or {}).get("apis") or {}
    apis = {k: v for k, v in prev.items() if k != str(only)} if only is not None else {}
    for (aid, name, kind, _), tokens in zip(todo, results):
        told = dict((prev.get(str(aid)) or {}).get("told") or {})
        for t in tokens:
            d = days_left(t, now)
            k = t["label"]
            level = "verlopen" if d is not None and d <= 0 else "bijna" if d is not None and d <= NOTIFY_DAYS else None
            if level and told.get(k) != f"{level}:{t['expires']}":
                when = _from_iso(t["expires"])
                title = (f"{name}: {k} is verlopen" if level == "verlopen"
                         else f"{name}: {k} verloopt over {max(1, round(d))} dagen")
                notify(db, title, f"Vervaldatum {when:%d/%m/%Y}. Maak een nieuw token en zet het in API-beheer.",
                       level="err" if level == "verlopen" else "warn", source="tokens", key=f"token:{aid}:{k}")
                told[k] = f"{level}:{t['expires']}"
            elif not level and k in told and d is not None:
                # Centraal meldingsysteem (8/12): een nieuw token (verder weg dan de drempel) sluit het probleem.
                was = told.pop(k)
                notify(db, f"{name}: {k} is vernieuwd", f"Nieuwe vervaldatum {_from_iso(t['expires']):%d/%m/%Y}.",
                       level="ok", source="tokens", key=f"token:{aid}:{k}",
                       recovers="err" if was.startswith("verlopen") else "warn")
        apis[str(aid)] = {"name": name, "kind": kind, "tokens": tokens, "told": told}
    st.value = {"apis": apis, "at": now.isoformat() if only is None else (st.value or {}).get("at")}
    return st.value


def attention_items(state: dict, now: datetime) -> list[tuple[str, str, str, str]]:
    """(sleutel, niveau, titel, tekst) voor Aandacht: tokens die binnen WARN_DAYS verlopen of al verlopen zijn."""
    out = []
    for aid, a in (state.get("apis") or {}).items():
        for t in a.get("tokens") or []:
            d = days_left(t, now)
            if d is None or d > WARN_DAYS:
                continue
            level = "err" if d <= ERR_DAYS else "warn"
            when = _from_iso(t["expires"])
            title = (f"{a.get('name')}: {t['label']} is verlopen" if d <= 0
                     else f"{a.get('name')}: {t['label']} verloopt over {max(1, round(d))} dagen")
            out.append((f"token:{aid}:{t['label']}", level, title, f"Vervaldatum {when:%d/%m/%Y}."))
    return out
