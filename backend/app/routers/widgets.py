"""Plugin Widgets (Jonas, 2026-12-07): een rij bovenaan het dashboard met wat je in één oogopslag wil zien.

- clusterforge: lopende taken (als ClusterForge ze geeft op /tasks) en open incidenten uit de laatste sync;
- zabbix: de open problemen uit de laatste ronde van de worker;
- backups: VM's en CT's zonder recente back-up (back-updekking);
- nas: de opslag uit Proxmox waarvan de naam het filter bevat (standaard "nas"), met vrije ruimte;
- weer: het weer van nu (zoals bovenaan, Instellingen → Weergave);
- agenda: de volgende afspraken uit een ICS-adres (standaard dat van Jonas).

Bijna alles komt uit wat de worker al bewaart (snel, geen extra verkeer). Alleen de agenda en de taken van ClusterForge
worden opgehaald, met een cache. Een widget die faalt, geeft zijn fout; de andere werken door."""

import time
from datetime import datetime, timedelta, timezone

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import outside, plugins
from ..config import tzinfo
from ..db import ensure_state, get_db
from ..deps import audit, current_user
from ..integrations import IntegrationError, build, ics
from ..models import ApiConnection, AppState, Service, User
from ..monitoring import capacity, coverage
from ..monitoring import zabbix as zmon
from . import integrations as integrations_router
from .weergave import _check_url

router = APIRouter(prefix="/api/widgetrij", tags=["widgets"], dependencies=[plugins.guard("widgets")])

STATE_KEY = "widgets"
KINDS = ("clusterforge", "zabbix", "backups", "nas", "weer", "agenda", "cloud", "beveiliging")
# Later bijgekomen: staan aan bij wie de lijst al eens bewaarde, tot je ze zelf uitzet ("gezien").
LATER = ("beveiliging",)
DEFAULT = {"aan": list(KINDS), "ics": "http://192.168.105.172:5269/ics", "nas": "nas", "dagen": 7}
ICS_TTL, ERR_TTL, CF_TTL, MAX_ICS = 600, 120, 30, 3_000_000
_cache: dict[str, tuple[float, object]] = {}


class SettingsIn(BaseModel):
    aan: list[str] = Field(default_factory=lambda: list(KINDS), max_length=len(KINDS))
    ics: str = Field(default="", max_length=500)
    nas: str = Field(default="nas", max_length=40)
    dagen: int = Field(default=7, ge=1, le=60)


async def settings(db: AsyncSession) -> dict:
    st = await db.get(AppState, STATE_KEY)
    return {**DEFAULT, **((st.value or {}) if st else {})}


async def _state(db: AsyncSession, key: str) -> dict:
    st = await db.get(AppState, key)
    return dict(st.value) if st and isinstance(st.value, dict) else {}


def _cached(key: str, ttl: float):
    hit = _cache.get(key)
    return hit[1] if hit and hit[0] > time.monotonic() else None


def _store(key: str, ttl: float, value):
    _cache[key] = (time.monotonic() + ttl, value)
    return value


async def w_zabbix(db: AsyncSession, cfg: dict) -> dict:
    v = await _state(db, zmon.STATE_KEY)
    if not v.get("service_id"):
        return {"level": None, "text": "Geen Zabbix-tegel ingesteld", "rows": [], "leeg": True}
    hosts = {h["id"]: h["name"] for h in v.get("hosts") or []}
    probs = sorted(v.get("problems") or [], key=lambda p: -int(p.get("severity") or 0))
    level = "err" if any(int(p.get("severity") or 0) >= zmon.RED_FROM for p in probs) else "warn" if probs else "ok"
    return {"level": level, "text": f"{len(probs)} open alarm(en)" if probs else "Geen open alarmen",
            "error": v.get("error"),
            "rows": [{"t": str(p.get("name"))[:120], "s": hosts.get(p.get("host_id"), ""),
                      "level": "err" if int(p.get("severity") or 0) >= zmon.RED_FROM else "warn"} for p in probs[:5]]}


async def w_backups(db: AsyncSession, cfg: dict) -> dict:
    v = await _state(db, coverage.STATE_KEY)
    if not v.get("clusters"):
        return {"level": None, "text": "Nog geen back-updekking (Proxmox en PBS nodig)", "rows": [], "leeg": True}
    c = coverage.counts(v)
    rows = [r for cl in v["clusters"] for r in cl.get("rows") or [] if r.get("level") in ("err", "warn")]
    rows.sort(key=lambda r: r.get("level") != "err")
    level = "err" if c["err"] else "warn" if c["warn"] else "ok"
    return {"level": level, "text": f"{c['ok']} van {c['total']} in orde",
            "rows": [{"t": str(r.get("name") or r.get("vmid")), "s": str(r.get("why") or "")[:100],
                      "level": r["level"]} for r in rows[:5]]}


async def w_nas(db: AsyncSession, cfg: dict) -> dict:
    flt = (cfg.get("nas") or "").strip().lower()
    rows = await capacity.storage_trends(db)
    mine = [t for t in rows if flt and flt in str(t.get("name") or "").lower()] if flt else rows
    if not mine:
        return {"level": None, "text": f"Geen opslag met \"{flt}\" in de naam (Proxmox-tegel nodig)" if flt
                else "Geen opslag gevonden", "rows": [], "leeg": True}
    out, worst = [], 0.0
    for t in sorted(mine, key=lambda t: -(t["used"] / t["total"] if t.get("total") else 0))[:4]:
        pct = t["used"] / t["total"] * 100 if t.get("total") else 0
        worst = max(worst, pct)
        free = (t["total"] - t["used"]) / 1e9 if t.get("total") else None
        out.append({"t": t["name"], "s": f"{pct:.0f}% gebruikt" + (f", {free:.0f} GB vrij" if free is not None else "")
                    + (f", vol over ~{t['days_left']:.0f} dagen" if t.get("days_left") else ""),
                    "level": "err" if pct >= 90 else "warn" if pct >= 80 else "ok", "pct": round(pct, 1)})
    return {"level": "err" if worst >= 90 else "warn" if worst >= 80 else "ok",
            "text": f"{out[0]['t']}: {out[0]['pct']:.0f}% gebruikt", "rows": out}


async def w_weer(db: AsyncSession, cfg: dict) -> dict:
    from . import klokweer

    kw = await klokweer.settings(db)
    if kw.get("lat") is None or kw.get("lon") is None:
        return {"level": None, "text": "Kies een plaats in Instellingen → Weergave", "rows": [], "leeg": True}
    nu = await klokweer.current(float(kw["lat"]), float(kw["lon"]))
    if not isinstance(nu, dict) or nu.get("error"):
        return {"level": None, "text": (nu or {}).get("error") or "Geen weer", "rows": []}
    return {"level": None, "text": str(kw.get("plaats") or ""), "weer": {k: nu.get(k) for k in
            ("temp", "min", "max", "regen", "tekst", "wind", "dag", "code") if k in nu}, "rows": []}


async def _ics_text(url: str) -> str:
    hit = _cached("ics:" + url, ICS_TTL)
    if isinstance(hit, IntegrationError):
        raise hit
    if hit is not None:
        return hit
    try:
        async with httpx.AsyncClient(timeout=10, follow_redirects=True, verify=False,  # noqa: S501 - agenda op het LAN
                                     headers={"User-Agent": "homepage-dashboard"}) as client:
            r = await client.get(url)
    except httpx.HTTPError as e:
        # Ook een fout even onthouden: anders wacht elke ververs van de rij opnieuw tot de time-out.
        raise _store("ics:" + url, ERR_TTL, IntegrationError(f"Agenda niet bereikbaar ({type(e).__name__})")) from e
    if r.status_code >= 400:
        raise _store("ics:" + url, ERR_TTL, IntegrationError(f"De agenda antwoordde met fout {r.status_code}"))
    if len(r.content) > MAX_ICS:
        raise _store("ics:" + url, ERR_TTL, IntegrationError("De agenda is te groot (meer dan 3 MB)"))
    return _store("ics:" + url, ICS_TTL, r.text)


async def w_agenda(db: AsyncSession, cfg: dict) -> dict:
    url = (cfg.get("ics") or "").strip()
    if not url:
        return {"level": None, "text": "Geen agenda ingesteld", "rows": [], "leeg": True}
    tz = tzinfo()
    now = datetime.now(timezone.utc)
    try:
        text = await _ics_text(url)
    except IntegrationError as e:
        return {"level": "warn", "text": str(e), "rows": []}
    occ = ics.expand(ics.parse_cached(text), now, now + timedelta(days=int(cfg.get("dagen") or 7)), tz)
    return {"level": None, "text": f"{len(occ)} afspraak/afspraken" if occ else "Niets gepland",
            "rows": [{"t": o.summary[:120] or "(zonder titel)", "s": ics.when(o, now, tz)} for o in occ[:5]]}


async def w_clusterforge(db: AsyncSession, cfg: dict) -> dict:
    v = await _state(db, "clusterforge_beheer")
    sid = v.get("service_id")
    if not sid:
        return {"level": None, "text": "Geen ClusterForge-tegel ingesteld", "rows": [], "leeg": True}
    rows = [{"t": str(i.get("title") or i.get("name") or "incident")[:120], "s": str(i.get("cluster") or ""),
             "level": "err"} for i in (v.get("incidenten") or []) if isinstance(i, dict)][:3]
    tasks = _cached(f"cf:{sid}", CF_TTL)
    if tasks is None:
        svc = (await db.execute(select(Service).where(Service.id == sid))).scalar_one_or_none()
        tasks = []
        if svc is not None:
            try:
                data = await build(svc, integrations_router.clients).get("/tasks")
                items = data.get("items") if isinstance(data, dict) else data
                tasks = [t for t in items or [] if isinstance(t, dict)]
            except IntegrationError as e:
                # Een ClusterForge zonder /tasks (oudere versie): dan alleen de incidenten.
                tasks = {"error": str(e)[:200]}
        _store(f"cf:{sid}", CF_TTL, tasks)
    note = None
    if isinstance(tasks, dict):
        note, tasks = tasks.get("error"), []
    running = [t for t in tasks if str(t.get("status") or "").lower() in ("running", "pending", "queued", "bezig")]
    rows = [{"t": str(t.get("title") or t.get("name") or t.get("kind") or "taak")[:120],
             "s": str(t.get("cluster") or t.get("status") or ""), "level": None} for t in running[:5]] + rows
    level = "err" if v.get("incidenten") else "ok"
    text = f"{len(running)} taak/taken bezig" if running else "Geen taken bezig"
    return {"level": level, "text": text, "rows": rows, "note": note}


CLOUD = "cloud"


def _short(v) -> str:
    if isinstance(v, dict) and "bytes" in v:
        return f"{v['bytes'] / 1e9:.1f} GB"
    return str(v)[:40]


async def cloud_tiles(db: AsyncSession) -> list[dict]:
    """Plugin Cloud-apps: de tegels op een API van de categorie Cloud (Cloudflare, Brevo, CrowdSec of een eigen bron
    die je daar zet), met hun velden uit de laatste samenvatting en het slechtste niveau."""
    conns = (await db.execute(select(ApiConnection.id).where(ApiConnection.category.ilike(CLOUD)))).scalars().all()
    if not conns:
        return []
    out = []
    for s in (await db.execute(select(Service).where(Service.api_id.in_(conns)).order_by(Service.name))).scalars():
        data = integrations_router.summary_cache(s.id)
        if data is None:
            out.append({"id": s.id, "name": s.name, "level": None, "fields": [], "text": "nog niet opgehaald"})
            continue
        if data.get("error"):
            out.append({"id": s.id, "name": s.name, "level": "warn", "fields": [], "text": str(data["error"])[:120]})
            continue
        # Een call die faalde (bv. kv_namespace nog niet ingesteld) is oranje, geen "quotum bereikt".
        fields = [{**f, "level": "warn"} if f.get("value") == "fout" and f.get("title") else f
                  for f in data.get("fields") or [] if isinstance(f, dict)]
        lv = "err" if any(f.get("level") == "err" for f in fields) else "warn" if any(f.get("level") == "warn" for f in fields) \
            else "ok" if fields else None
        out.append({"id": s.id, "name": s.name, "level": lv, "fields": fields, "text": ""})
    return out


async def w_cloud(db: AsyncSession, cfg: dict) -> dict:
    tiles = await cloud_tiles(db) if await plugins.enabled(db, "cloudapps") else []
    if not tiles:
        return {"level": None, "text": "Nog geen cloud-API (API-beheer → sjabloon Cloudflare, Brevo of CrowdSec)",
                "rows": [], "leeg": True}
    rows = []
    for t in sorted(tiles, key=lambda t: {"err": 0, "warn": 1}.get(t["level"] or "", 2)):
        bad = [f for f in t["fields"] if f.get("level") in ("err", "warn")] or t["fields"][:2]
        rows.append({"t": t["name"], "s": t["text"] or " · ".join(f"{f.get('label')} {_short(f.get('value'))}" for f in bad),
                     "level": t["level"]})
    worst = "err" if any(t["level"] == "err" for t in tiles) else "warn" if any(t["level"] == "warn" for t in tiles) else "ok"
    n = sum(1 for t in tiles if t["level"] in ("err", "warn"))
    return {"level": worst, "text": f"{n} van {len(tiles)} vraagt aandacht" if n else f"{len(tiles)} in orde",
            "rows": rows[:6]}


async def w_beveiliging(db: AsyncSession, cfg: dict) -> dict:
    """De security-plugins (Blootstelling WAN, ...): één rij per plugin die aan staat, met de laatste waarde."""
    from .. import secapi

    rows: list[dict] = []
    for fn in secapi.WIDGET_ROWS.values():
        rows.extend(await fn(db))
    if not rows:
        return {"level": None, "text": "Geen security-plugin aan", "rows": [], "leeg": True}
    worst = "err" if any(r.get("level") == "err" for r in rows) else "warn" if any(r.get("level") == "warn" for r in rows) \
        else "ok"
    n = sum(1 for r in rows if r.get("level") in ("err", "warn"))
    return {"level": worst, "text": f"{n} van {len(rows)} vraagt aandacht" if n else (rows[0]["s"] if len(rows) == 1 else
            f"{len(rows)} in orde"), "rows": rows[:8]}


WIDGETS = {"clusterforge": ("ClusterForge", w_clusterforge), "zabbix": ("Zabbix", w_zabbix),
           "backups": ("Back-ups", w_backups), "nas": ("NAS", w_nas), "weer": ("Weer", w_weer),
           "agenda": ("Agenda", w_agenda), "cloud": ("Cloud", w_cloud), "beveiliging": ("Beveiliging", w_beveiliging)}


def active(cfg: dict) -> list[str]:
    seen = cfg.get("gezien") or []
    return [k for k in cfg["aan"] if k in KINDS] + [k for k in LATER if k not in cfg["aan"] and k not in seen]


@router.get("")
async def read(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    cfg = await settings(db)
    out = []
    for key in [k for k in active(cfg) if k in WIDGETS]:
        title, fn = WIDGETS[key]
        try:
            out.append({"key": key, "title": title, **await fn(db, cfg)})
        except Exception as e:  # noqa: BLE001 - één widget die faalt, mag de rij niet leegmaken
            out.append({"key": key, "title": title, "level": "warn", "text": f"Mislukt ({type(e).__name__})",
                        "rows": []})
    return {"items": out}


@router.get("/settings")
async def read_settings(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    cfg = await settings(db)
    return {**cfg, "aan": active(cfg), "kinds": [{"key": k, "title": WIDGETS[k][0]} for k in KINDS]}


# Het ICS-adres haalt de container op: van buitenaf hoort het wijzigen bij "acties" (zoals de achtergrond).
@router.put("/settings", dependencies=[outside.guard("acties")])
async def write_settings(data: SettingsIn, request: Request, user: User = Depends(current_user),
                         db: AsyncSession = Depends(get_db)):
    if any(k not in KINDS for k in data.aan):
        raise HTTPException(422, "Onbekende widget")
    ics_url = _check_url(data.ics) if data.ics.strip() else ""
    st = await ensure_state(db, STATE_KEY)
    st.value = {"aan": list(dict.fromkeys(data.aan)), "ics": ics_url, "nas": data.nas.strip(), "dagen": data.dagen,
                "gezien": list(KINDS)}
    await audit(db, request, user, "widgets", aan=st.value["aan"], ics=bool(ics_url))
    await db.commit()
    _cache.clear()
    return await read_settings(user, db)
