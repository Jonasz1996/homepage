"""Plugin Dreigingsfeeds (Jonas, 2026-12-08): tellers uit openbare dreigingsfeeds, en of je eigen WAN-IP erop staat.

- abuse.ch (gratis Auth-Key, kop Auth-Key): ThreatFox (IOC's van de laatste 48 uur, export), URLhaus (recente
  kwaadaardige URL's) en Feodo Tracker (C2-servers van botnets, aanbevolen blokkeerlijst).
- Spamhaus DROP (netwerken die je nooit wil binnenlaten, JSON per regel, zonder sleutel).
- Tor: de lijst met exit-nodes van het Tor-project (zonder sleutel).

Elke feed apart, om de 6 uur door de worker, met een eigen cache: faalt er één, dan blijft zijn laatste teller staan
(verouderd) en werken de andere door. De homepage bewaart alleen tellers en de top-5 (malware, dreiging), niet de
lijsten zelf. Staat je publieke IP op Feodo, DROP of de Tor-lijst, dan is dat een melding (bron beveiliging, rood)."""

import ipaddress
import json
from collections import Counter
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from .. import outside, plugins, secapi, viewer
from ..db import get_db
from ..deps import audit, current_user, notify
from ..models import AppState, User

router = APIRouter(prefix="/api/dreiging", tags=["dreiging"], dependencies=[plugins.guard("dreiging")])

PLUGIN = "dreiging"
TTL = 6 * 3600
FEEDS = ("threatfox", "urlhaus", "feodo", "spamhaus", "tor")
NAMEN = {"threatfox": "ThreatFox", "urlhaus": "URLhaus", "feodo": "Feodo Tracker", "spamhaus": "Spamhaus DROP",
         "tor": "Tor-exits"}
UITLEG = {"threatfox": "IOC's (laatste 48 uur)", "urlhaus": "recente kwaadaardige URL's", "feodo": "C2-servers van botnets",
          "spamhaus": "netwerken op de DROP-lijst", "tor": "Tor-exitnodes"}
ABUSECH = ("threatfox", "urlhaus", "feodo")
URLS = {"threatfox": "https://threatfox.abuse.ch/export/json/recent/",
        "urlhaus": "https://urlhaus-api.abuse.ch/v1/urls/recent/",
        "feodo": "https://feodotracker.abuse.ch/downloads/ipblocklist_recommended.json",
        "spamhaus": "https://www.spamhaus.org/drop/drop_v4.json",
        "tor": "https://check.torproject.org/torbulkexitlist"}
DIENST = {"threatfox": "abusech", "urlhaus": "abusech", "feodo": "abusech", "spamhaus": "spamhaus", "tor": "torproject"}
SECRETS = ("abusech_key",)
DEFAULT = {"feeds": list(FEEDS), "melden": True}


def top(counter: Counter, n: int = 5) -> list[dict]:
    return [{"naam": str(k)[:60], "n": v} for k, v in counter.most_common(n) if k]


def parse_threatfox(d) -> dict:
    rows = [x for v in (d or {}).values() if isinstance(v, list) for x in v if isinstance(x, dict)] \
        if isinstance(d, dict) else []
    return {"aantal": len(rows), "top": top(Counter(x.get("malware_printable") for x in rows))}


def parse_urlhaus(d) -> dict:
    urls = [u for u in (d or {}).get("urls") or [] if isinstance(u, dict)] if isinstance(d, dict) else []
    online = sum(1 for u in urls if u.get("url_status") == "online")
    return {"aantal": len(urls), "online": online, "top": top(Counter(u.get("threat") for u in urls))}


def parse_feodo(d, wan: str | None) -> dict:
    rows = [x for x in d or [] if isinstance(x, dict)] if isinstance(d, list) else []
    ips = {str(x.get("ip_address")) for x in rows}
    return {"aantal": len(rows), "online": sum(1 for x in rows if x.get("status") == "online"),
            "top": top(Counter(x.get("malware") for x in rows)), "wan_erop": (wan in ips) if wan else None}


def parse_spamhaus(text: str, wan: str | None) -> dict:
    nets = []
    for line in (text or "").splitlines():
        try:
            x = json.loads(line)
        except ValueError:
            continue
        if isinstance(x, dict) and x.get("cidr"):
            try:
                nets.append(ipaddress.ip_network(x["cidr"], strict=False))
            except ValueError:
                continue
    hit = None
    if wan:
        a = ipaddress.ip_address(wan)
        hit = any(a in n for n in nets if n.version == a.version)
    return {"aantal": len(nets), "wan_erop": hit}


def parse_tor(text: str, wan: str | None) -> dict:
    ips = {line.strip() for line in (text or "").splitlines() if line.strip() and not line.startswith("#")}
    return {"aantal": len(ips), "wan_erop": (wan in ips) if wan else None}


async def wan_ip(db: AsyncSession) -> str | None:
    st = await db.get(AppState, "public_ip")
    ip = (st.value or {}).get("ip") if st else None
    try:
        return str(ipaddress.ip_address(ip)) if ip else None
    except ValueError:
        return None


async def collect(db: AsyncSession, feed: str, cfg: dict, wan: str | None) -> dict:
    headers = {}
    if feed in ABUSECH:
        key = secapi.secret(cfg, "abusech_key")
        if not key:
            raise secapi.ApiFout("geen Auth-Key van abuse.ch ingesteld")
        headers["Auth-Key"] = key
    as_text = feed in ("spamhaus", "tor")
    _, d = await secapi.fetch(db, DIENST[feed], URLS[feed], headers=headers, timeout=30, as_text=as_text)
    if feed == "urlhaus" and isinstance(d, dict) and d.get("query_status") not in (None, "ok"):
        raise secapi.ApiFout(f"URLhaus: {str(d.get('query_status'))[:60]}")
    if feed == "threatfox" and isinstance(d, dict) and d.get("query_status") not in (None, "ok") and len(d) <= 2:
        raise secapi.ApiFout(f"ThreatFox: {str(d.get('query_status'))[:60]}")
    parse = {"threatfox": lambda: parse_threatfox(d), "urlhaus": lambda: parse_urlhaus(d),
             "feodo": lambda: parse_feodo(d, wan), "spamhaus": lambda: parse_spamhaus(d, wan),
             "tor": lambda: parse_tor(d, wan)}[feed]
    out = parse()
    if not out["aantal"]:
        raise secapi.ApiFout("lege lijst (onverwacht antwoord)")
    return out


async def run(db: AsyncSession, now: datetime | None = None, force: bool = False) -> None:
    if not await plugins.enabled(db, PLUGIN):
        return
    cfg = await secapi.load_cfg(db, PLUGIN, DEFAULT)
    wan = await wan_ip(db)
    for feed in [f for f in cfg["feeds"] if f in FEEDS]:
        name = f"feed:{feed}"
        old = await secapi.cached_value(db, name)
        if not force and not secapi.due(old, TTL, now):
            continue
        was = (old.get("data") or {}).get("wan_erop")
        value = await secapi.refresh(db, name, lambda feed=feed: collect(db, feed, cfg, wan), now)
        hit = (value.get("data") or {}).get("wan_erop") if not value.get("fout") else None
        if hit and not was and cfg.get("melden", True):
            notify(db, f"Je publieke IP staat op {NAMEN[feed]}",
                   f"{wan} staat op de lijst {NAMEN[feed]} ({UITLEG[feed]}). Kijk of er iets in je netwerk besmet is of "
                   "misbruikt wordt, en vraag eventueel om verwijdering.", level="err", source="beveiliging",
                   key=f"dreiging:{feed}")
        elif was and hit is False and cfg.get("melden", True):
            notify(db, f"Je publieke IP staat niet meer op {NAMEN[feed]}", None, level="ok", source="beveiliging",
                   key=f"dreiging:{feed}", recovers="err")


async def worker_round(db: AsyncSession) -> None:
    await run(db)


async def _out(db: AsyncSession) -> dict:
    cfg = await secapi.load_cfg(db, PLUGIN, DEFAULT)
    feeds = []
    for f in FEEDS:
        v = secapi.view(await secapi.cached_value(db, f"feed:{f}"), TTL)
        feeds.append({"feed": f, "naam": NAMEN[f], "uitleg": UITLEG[f], "aan": f in cfg["feeds"],
                      "sleutel_nodig": f in ABUSECH, **v})
    return {"feeds": feeds, "wan": await wan_ip(db), "instellingen": secapi.public(cfg, SECRETS)}


@router.get("")
async def read(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    if viewer.is_viewer(user):
        raise HTTPException(403, viewer.DENIED)
    return await _out(db)


_gap = secapi.Gap(60)


@router.post("/vernieuwen")
async def refresh_now(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    if viewer.is_viewer(user):
        raise HTTPException(403, viewer.DENIED)
    if not _gap.ok(PLUGIN):
        raise HTTPException(429, "Net vernieuwd, probeer zo opnieuw")
    await run(db, force=True)
    await db.commit()
    return await _out(db)


class SettingsIn(BaseModel):
    feeds: list[str] = Field(default_factory=lambda: list(FEEDS), max_length=len(FEEDS))
    melden: bool = True
    abusech_key: str | None = Field(default=None, max_length=300)


@router.put("/settings", dependencies=[outside.guard("acties")])
async def write_settings(data: SettingsIn, request: Request, user: User = Depends(current_user),
                         db: AsyncSession = Depends(get_db)):
    if viewer.is_viewer(user):
        raise HTTPException(403, viewer.DENIED)
    if any(f not in FEEDS for f in data.feeds):
        raise HTTPException(422, "Onbekende feed")
    await secapi.save_cfg(db, PLUGIN, {"feeds": list(dict.fromkeys(data.feeds)), "melden": data.melden},
                          {"abusech_key": data.abusech_key})
    if data.abusech_key is not None:
        # Een nieuwe sleutel: de feeds van abuse.ch bij de volgende ronde meteen opnieuw.
        for f in ABUSECH:
            v = await secapi.cached_value(db, f"feed:{f}")
            if v:
                from ..db import ensure_state
                (await ensure_state(db, secapi.cache_key(f"feed:{f}"))).value = {**v, "poging": None, "ts": v.get("ts")}
    await audit(db, request, user, "dreiging", feeds=", ".join(data.feeds),
                sleutel="gewijzigd" if data.abusech_key is not None else "ongewijzigd")
    await db.commit()
    return await _out(db)


async def widget_rows(db: AsyncSession) -> list[dict]:
    if not await plugins.enabled(db, PLUGIN):
        return []
    cfg = await secapi.load_cfg(db, PLUGIN, DEFAULT)
    parts, level, hits = [], "ok", []
    for f in [f for f in FEEDS if f in cfg["feeds"]]:
        v = secapi.view(await secapi.cached_value(db, f"feed:{f}"), TTL)
        d = v["data"]
        if d:
            parts.append(f"{NAMEN[f]} {d['aantal']}" + (" (verouderd)" if v["verouderd"] else ""))
            if d.get("wan_erop"):
                hits.append(NAMEN[f])
            if v["verouderd"]:
                level = "warn"
    if not parts:
        return []
    if hits:
        return [{"t": "Dreigingsfeeds", "s": "je publieke IP staat op " + ", ".join(hits), "level": "err", "w": "dreiging"}]
    return [{"t": "Dreigingsfeeds", "s": " · ".join(parts), "level": level, "w": "dreiging"}]


secapi.WIDGET_ROWS[PLUGIN] = widget_rows
