"""Plugin IP-reputatie (Jonas, 2026-12-08): hoe betrouwbaar is een IP-adres, volgens drie gratis bronnen.

- CrowdSec CTI: GET https://cti.api.crowdsec.net/v2/smoke/<ip>, kop x-api-key. Klein maandquotum: de homepage telt
  zelf mee, toont wat er nog over is, en vraagt niets meer als het op is.
- AbuseIPDB: GET https://api.abuseipdb.com/api/v2/check?ipAddress=<ip>&maxAgeInDays=90, kop Key (1000 per dag).
- GreyNoise community: GET https://api.greynoise.io/v3/community/<ip>, kop key (optioneel; zonder sleutel een kleinere
  limiet).

Elke bron apart aan of uit; de sleutels vul je zelf in (versleuteld, nooit terug naar de browser). Een antwoord blijft
24 uur bewaard per bron en IP (in de database, dus gedeeld door de nodes). Vragen kan vanuit het venster, Ctrl+K (een
IP-adres typen) en andere vensters (dash.open('ipreputatie', { ip })). Alleen publieke IP-adressen: een privé-adres
gaat nooit naar buiten."""

import ipaddress
import time
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import outside, plugins, secapi, viewer
from ..config import tzinfo
from ..db import get_db
from ..deps import audit, current_user
from ..models import AppState, User

router = APIRouter(prefix="/api/ipreputatie", tags=["ipreputatie"], dependencies=[plugins.guard("ipreputatie")])

PLUGIN = "ipreputatie"
TTL = 24 * 3600
BRONNEN = ("crowdsec", "abuseipdb", "greynoise")
NAMEN = {"crowdsec": "CrowdSec CTI", "abuseipdb": "AbuseIPDB", "greynoise": "GreyNoise"}
DIENST = {"crowdsec": "crowdsec-cti", "abuseipdb": "abuseipdb", "greynoise": "greynoise"}
SECRETS = ("crowdsec_key", "abuseipdb_key", "greynoise_key")
# Quotum: CrowdSec per maand, AbuseIPDB per dag (instelbaar; het gratis plan kan veranderen).
DEFAULT = {"bronnen": ["crowdsec", "abuseipdb", "greynoise"], "crowdsec_quotum": 30, "abuseipdb_quotum": 1000}
ORDE = {"kwaadaardig": 3, "verdacht": 2, "onbekend": 1, "goed": 0}
_last_prune = 0.0


def public_ip(ip: str) -> str:
    try:
        a = ipaddress.ip_address(ip.strip())
    except ValueError:
        raise HTTPException(422, "Geen geldig IP-adres") from None
    if not a.is_global:
        raise HTTPException(422, "Een privé-adres: dat vraagt de homepage niet na bij een dienst buiten")
    return str(a)


# --- per bron ---------------------------------------------------------------------------------------------------

def norm_crowdsec(d: dict | None, ip: str) -> dict:
    if d is None:
        return {"oordeel": "onbekend", "score": "niet gezien door CrowdSec", "details": [],
                "link": f"https://app.crowdsec.net/cti/{ip}"}
    rep = (d.get("reputation") or "unknown").lower()
    oordeel = {"malicious": "kwaadaardig", "suspicious": "verdacht", "known": "verdacht", "benign": "goed",
               "safe": "goed"}.get(rep, "onbekend")
    total = ((d.get("scores") or {}).get("overall") or {}).get("total")
    behaviors = [b.get("label") or b.get("name") for b in d.get("behaviors") or [] if isinstance(b, dict)]
    cls = [c.get("label") or c.get("name") for c in (d.get("classifications") or {}).get("classifications") or []
           if isinstance(c, dict)]
    loc = d.get("location") or {}
    details = [x for x in [f"{d.get('as_name') or ''} {loc.get('country') or ''}".strip(),
                           ", ".join(filter(None, behaviors))[:200], ", ".join(filter(None, cls))[:200],
                           f"laatst gezien {((d.get('history') or {}).get('last_seen') or '')[:10]}"
                           if (d.get("history") or {}).get("last_seen") else ""] if x]
    return {"oordeel": oordeel, "score": f"{rep}" + (f", score {total}/5" if total is not None else ""),
            "details": details, "link": f"https://app.crowdsec.net/cti/{ip}"}


def norm_abuseipdb(d: dict, ip: str) -> dict:
    d = (d or {}).get("data") or {}
    score = int(d.get("abuseConfidenceScore") or 0)
    oordeel = "kwaadaardig" if score >= 75 else "verdacht" if score >= 25 else "goed" if d.get("totalReports") == 0 \
        or score == 0 else "onbekend"
    details = [x for x in [f"{d.get('isp') or ''} {d.get('countryCode') or ''}".strip(), d.get("usageType") or "",
                           f"{d.get('totalReports') or 0} meldingen (90 dagen)",
                           "Tor-exit" if d.get("isTor") else "", "op de witte lijst" if d.get("isWhitelisted") else "",
                           f"laatst gemeld {str(d.get('lastReportedAt'))[:10]}" if d.get("lastReportedAt") else ""] if x]
    return {"oordeel": oordeel, "score": f"{score}% kans op misbruik", "details": details,
            "link": f"https://www.abuseipdb.com/check/{ip}"}


def norm_greynoise(d: dict | None, ip: str) -> dict:
    if d is None:
        return {"oordeel": "onbekend", "score": "niet gezien door GreyNoise", "details": [],
                "link": f"https://viz.greynoise.io/ip/{ip}"}
    cls = (d.get("classification") or "unknown").lower()
    oordeel = {"malicious": "kwaadaardig", "benign": "goed"}.get(cls, "verdacht" if d.get("noise") else "onbekend")
    details = [x for x in [d.get("name") if d.get("name") and d.get("name") != "unknown" else "",
                           "scant het internet (noise)" if d.get("noise") else "",
                           "bekende dienst (RIOT)" if d.get("riot") else "",
                           f"laatst gezien {d.get('last_seen')}" if d.get("last_seen") else ""] if x]
    return {"oordeel": oordeel, "score": cls, "details": details, "link": d.get("link") or f"https://viz.greynoise.io/ip/{ip}"}


async def ask(db: AsyncSession, bron: str, ip: str, cfg: dict) -> dict:
    if bron == "crowdsec":
        key = secapi.secret(cfg, "crowdsec_key")
        if not key:
            raise secapi.ApiFout("geen sleutel ingesteld", geldig=None)
        status, d = await secapi.fetch(db, DIENST[bron], f"https://cti.api.crowdsec.net/v2/smoke/{ip}",
                                       headers={"x-api-key": key}, ok_status=(404,))
        return norm_crowdsec(None if status == 404 else d, ip)
    if bron == "abuseipdb":
        key = secapi.secret(cfg, "abuseipdb_key")
        if not key:
            raise secapi.ApiFout("geen sleutel ingesteld")
        _, d = await secapi.fetch(db, DIENST[bron], "https://api.abuseipdb.com/api/v2/check",
                                  headers={"Key": key, "Accept": "application/json"},
                                  params={"ipAddress": ip, "maxAgeInDays": 90})
        return norm_abuseipdb(d, ip)
    key = secapi.secret(cfg, "greynoise_key")
    status, d = await secapi.fetch(db, DIENST[bron], f"https://api.greynoise.io/v3/community/{ip}",
                                   headers={"key": key} if key else {}, ok_status=(404,))
    return norm_greynoise(None if status == 404 else d, ip)


# --- quotum -----------------------------------------------------------------------------------------------------

async def quota(db: AsyncSession, cfg: dict) -> dict:
    """Per bron: gebruikt (deze maand of vandaag, zoals de bron telt), het quotum, wat er over is, en de limieten uit de
    antwoordkoppen van de laatste oproep."""
    st = await db.get(AppState, secapi.USAGE_KEY)
    use = (st.value or {}) if st else {}
    local = secapi.now_utc().astimezone(tzinfo())
    out = {}
    for b in BRONNEN:
        u = use.get(DIENST[b]) or {}
        if b == "crowdsec":
            used = int(u.get("n_maand") or 0) if u.get("maand") == local.strftime("%Y-%m") else 0
            q, per = int(cfg.get("crowdsec_quotum") or 0), "maand"
        elif b == "abuseipdb":
            used = int(u.get("n_dag") or 0) if u.get("dag") == local.date().isoformat() else 0
            q, per = int(cfg.get("abuseipdb_quotum") or 0), "dag"
        else:
            used = int(u.get("n_dag") or 0) if u.get("dag") == local.date().isoformat() else 0
            q, per = 0, "dag"
        lim = u.get("limiet") or {}
        remaining = lim.get("x-ratelimit-remaining") or lim.get("ratelimit-remaining")
        over = (q - used) if q else None
        if remaining is not None and str(remaining).isdigit():
            over = int(remaining) if over is None else min(over, int(remaining))
        out[b] = {"gebruikt": used, "quotum": q or None, "per": per, "over": over, "geldig": u.get("geldig")}
    return out


async def _prune(db: AsyncSession) -> None:
    """Antwoorden ouder dan 2 dagen weg (hoogstens één keer per uur per proces)."""
    global _last_prune
    if time.monotonic() - _last_prune < 3600:
        return
    _last_prune = time.monotonic()
    limit = secapi.now_utc() - timedelta(days=2)
    rows = (await db.execute(select(AppState.key, AppState.value).where(AppState.key.like("sec:rep:%")).limit(5000))).all()
    old = [k for k, v in rows if not isinstance(v, dict) or not v.get("poging")
           or datetime.fromisoformat(v["poging"]) < limit]
    if old:
        await db.execute(delete(AppState).where(AppState.key.in_(old)))


async def lookup(db: AsyncSession, ip: str, cfg: dict) -> dict:
    q = await quota(db, cfg)
    out = []
    for b in [b for b in cfg["bronnen"] if b in BRONNEN]:
        name = f"rep:{b}:{ip}"
        value = await secapi.cached_value(db, name)
        if secapi.due(value, TTL):
            if q[b]["over"] is not None and q[b]["over"] <= 0:
                v = {**secapi.view(value, TTL), "fout": f"quotum op ({q[b]['gebruikt']} deze {q[b]['per']})"}
            else:
                v = secapi.view(await secapi.refresh(db, name, lambda b=b: ask(db, b, ip, cfg)), TTL)
        else:
            v = secapi.view(value, TTL)
        out.append({"bron": b, "naam": NAMEN[b], **v})
    await _prune(db)
    known = [r["data"]["oordeel"] for r in out if r.get("data")]
    oordeel = max(known, key=lambda o: ORDE.get(o, 0)) if known else "onbekend"
    return {"ip": ip, "oordeel": oordeel, "bronnen": out, "quotum": await quota(db, cfg)}


@router.get("")
async def check(ip: str = Query(min_length=2, max_length=60), user: User = Depends(current_user),
                db: AsyncSession = Depends(get_db)):
    if viewer.is_viewer(user):
        raise HTTPException(403, viewer.DENIED)
    ip = public_ip(ip)
    cfg = await secapi.load_cfg(db, PLUGIN, DEFAULT)
    out = await lookup(db, ip, cfg)
    await db.commit()
    return out


async def _settings_out(db: AsyncSession) -> dict:
    cfg = await secapi.load_cfg(db, PLUGIN, DEFAULT)
    return {**secapi.public(cfg, SECRETS), "keuzes": [{"key": b, "naam": NAMEN[b]} for b in BRONNEN],
            "quotum": await quota(db, cfg)}


@router.get("/settings")
async def read_settings(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    if viewer.is_viewer(user):
        raise HTTPException(403, viewer.DENIED)
    return await _settings_out(db)


class SettingsIn(BaseModel):
    bronnen: list[str] = Field(default_factory=lambda: list(BRONNEN), max_length=len(BRONNEN))
    crowdsec_quotum: int = Field(default=30, ge=0, le=100000)
    abuseipdb_quotum: int = Field(default=1000, ge=0, le=1000000)
    # None = ongewijzigd, "" = wissen.
    crowdsec_key: str | None = Field(default=None, max_length=300)
    abuseipdb_key: str | None = Field(default=None, max_length=300)
    greynoise_key: str | None = Field(default=None, max_length=300)


@router.put("/settings", dependencies=[outside.guard("acties")])
async def write_settings(data: SettingsIn, request: Request, user: User = Depends(current_user),
                         db: AsyncSession = Depends(get_db)):
    if any(b not in BRONNEN for b in data.bronnen):
        raise HTTPException(422, "Onbekende bron")
    secrets = {"crowdsec_key": data.crowdsec_key, "abuseipdb_key": data.abuseipdb_key,
               "greynoise_key": data.greynoise_key}
    await secapi.save_cfg(db, PLUGIN, {"bronnen": list(dict.fromkeys(data.bronnen)),
                                       "crowdsec_quotum": data.crowdsec_quotum,
                                       "abuseipdb_quotum": data.abuseipdb_quotum}, secrets)
    # Andere sleutels of bronnen: de bewaarde antwoorden (en fouten als "geen sleutel") gelden niet meer.
    await db.execute(delete(AppState).where(AppState.key.like("sec:rep:%")))
    await audit(db, request, user, "ipreputatie", bronnen=", ".join(data.bronnen),
                sleutels=", ".join(k for k, v in secrets.items() if v is not None) or "ongewijzigd")
    await db.commit()
    return await _settings_out(db)


async def widget_rows(db: AsyncSession) -> list[dict]:
    if not await plugins.enabled(db, PLUGIN):
        return []
    cfg = await secapi.load_cfg(db, PLUGIN, DEFAULT)
    q = await quota(db, cfg)
    parts, level = [], "ok"
    for b in [b for b in cfg["bronnen"] if b in BRONNEN]:
        x = q[b]
        if not cfg.get(f"{b}_key_enc") and not (b == "greynoise" and x["gebruikt"]):
            continue
        if x["geldig"] is False:
            parts.append(f"{NAMEN[b]}: sleutel ongeldig")
            level = "warn"
            continue
        if x["quotum"]:
            parts.append(f"{NAMEN[b]} {x['gebruikt']}/{x['quotum']} per {x['per']}")
            if x["gebruikt"] >= 0.8 * x["quotum"]:
                level = "warn"
        else:
            parts.append(f"{NAMEN[b]} {x['gebruikt']} vandaag")
    if not parts:
        return []  # nog niets ingesteld of gebruikt: geen regel
    return [{"t": "IP-reputatie", "s": " · ".join(parts), "level": level, "w": "ipreputatie"}]


secapi.WIDGET_ROWS[PLUGIN] = widget_rows
