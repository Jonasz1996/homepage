"""Openbare statuspagina (BACKLOG ronde 1 nr. 2), zoals de statuspagina van Uptime Kuma.

Opt-in en alleen-lezen. Je kiest welke tegels erop staan; een bezoeker zonder login ziet per tegel alleen de naam die je
koos, up/down/onderhoud en de uptime over 24 uur en 7 dagen. Geen adressen, foutmeldingen, notities of groepen.

- GET /api/openbaar/status: de gegevens voor de pagina /status (geen login; 404 als de pagina uit staat).
- GET /api/openbaar/status.atom: de storingen als Atom-feed (ronde 4 nr. 5).
- Gepland onderhoud van de komende dagen (ronde 7 nr. 1): uit Beheer → Gepland onderhoud, alleen voor gekozen tegels.
- GET/PUT /api/statuspagina: aan/uit, titel en de tegels (beheerder).

Van buitenaf komt /status alleen binnen als NPM (of de tunnel) het doorlaat; zonder login is dit het enige wat je
dan over je services ziet."""

import hashlib
import time
from collections import deque
from html import escape
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_db
from ..deps import audit, current_user, limit_ip
from ..i18n import tr
from ..models import AppState, Event, MaintenanceWindow, Service, ServiceState, User
from ..monitoring import planned, rollup
from ..monitoring.engine import cert_days

router = APIRouter(tags=["statuspagina"])

KEY = "statuspagina"
MAX_TILES = 100
CACHE_S = 30
DAY = 86400
DAYS = 30
INCIDENT_DAYS = 7
MAX_INCIDENTS = 20
PLANNED_DAYS = 7
MAX_PLANNED = 20
_cache: dict[int, tuple[float, dict]] = {}

# Zoveel verzoeken per minuut per IP op de openbare routes (ronde 2 nr. 1); daarna 429.
PER_MINUTE = 120
_hits: dict[str, deque] = {}


def public_rate(request: Request) -> None:
    """Begrenst de routes zonder login per IP. In het geheugen van dit proces: genoeg tegen iemand die blijft vragen."""
    ip = limit_ip(request)
    now = time.monotonic()
    q = _hits.get(ip)
    if q is None:
        if len(_hits) > 5000:  # veel verschillende IP's: de oude opruimen
            for k in [k for k, v in _hits.items() if not v or now - v[-1] > 60]:
                del _hits[k]
        q = _hits[ip] = deque()
    while q and now - q[0] > 60:
        q.popleft()
    if len(q) >= PER_MINUTE:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Te veel verzoeken, probeer zo opnieuw",
                            headers={"Retry-After": "60"})
    q.append(now)


async def settings(db: AsyncSession) -> dict:
    row = await db.get(AppState, KEY)
    v = dict(row.value or {}) if row else {}
    return {"enabled": bool(v.get("enabled")), "title": v.get("title") or "Status",
            "intro": v.get("intro") or "", "tiles": list(v.get("tiles") or []),
            "bericht": v.get("bericht") or "", "bericht_niveau": v.get("bericht_niveau") or "info",
            # Mag /status in zoekmachines (ronde 5 nr. 7)? Standaard niet.
            "indexeren": bool(v.get("indexeren")),
            # Ronde 17 nr. 8: de gemiddelde responstijd van 24 uur tonen? Standaard niet.
            "responstijd": bool(v.get("responstijd")),
            # Uitleg bij een storing (ronde 6 nr. 4): {"<tegel>|<begin>": tekst}.
            "uitleg": dict(v.get("uitleg") or {})}


def _utc(t: datetime | None) -> datetime | None:
    return t.replace(tzinfo=timezone.utc) if t is not None and t.tzinfo is None else t


def _state(s: Service, st: ServiceState | None, now: datetime) -> str:
    if s.maintenance_until is not None and _utc(s.maintenance_until) > now:
        return "onderhoud"
    if not (s.check or {}).get("type") or (s.check or {}).get("paused") or st is None:
        return "onbekend"
    return {"up": "up", "down": "down"}.get(st.status, "onbekend")


async def build(db: AsyncSession, cfg: dict, now: datetime | None = None) -> dict:
    """Wat de openbare pagina toont. Alleen de gekozen tegels, met de naam die je ervoor koos."""
    now = now or datetime.now(timezone.utc)
    out = [e for _, e in await entries(db, cfg, now)]
    down = sum(1 for x in out if x["status"] == "down")
    overall = "storing" if down else "onderhoud" if any(x["status"] == "onderhoud" for x in out) else "ok"
    return {"title": cfg["title"], "intro": cfg["intro"], "at": now.isoformat(), "overall": overall, "down": down,
            "bericht": cfg["bericht"], "bericht_niveau": cfg["bericht_niveau"] if cfg["bericht"] else None,
            "services": out, "storingen": [{k: v for k, v in x.items() if k != "key"}
                                           for x in await incidents(db, cfg, now)],
            "gepland": await upcoming(db, cfg, now),
            "indexeren": cfg["indexeren"]}


async def incidents(db: AsyncSession, cfg: dict, now: datetime) -> list[dict]:
    """De storingen van de laatste INCIDENT_DAYS dagen (ronde 3 nr. 3), nieuwste eerst: welke tegel (de naam van de
    pagina), van wanneer tot wanneer. Geen foutmeldingen of adressen. Een storing die nog loopt, heeft geen einde."""
    names = {int(t["id"]): t.get("name") or "" for t in cfg["tiles"] if str(t.get("id", "")).isdigit()}
    if not names:
        return []
    services = {s.id: s for s in (await db.execute(select(Service).where(Service.id.in_(names)))).scalars()}
    label = {sid: (names[sid] or s.name)[:80] for sid, s in services.items()}
    out = []
    since = now - timedelta(days=INCIDENT_DAYS)
    for e in (await db.execute(select(Event).where(Event.kind == "storing", Event.service_id.in_(label),
                                                   Event.ts >= since).order_by(Event.ts.desc()))).scalars():
        d = e.data or {}
        if not d.get("down_s") or not d.get("down_at"):
            continue  # alleen "weer bereikbaar": daarin staat hoe lang het duurde
        out.append({"name": label[e.service_id], "van": d["down_at"], "tot": _utc(e.ts).isoformat(),
                    "duur_s": int(d["down_s"]), "key": f"{e.service_id}|{d['down_at']}"})
    for st in (await db.execute(select(ServiceState).where(ServiceState.service_id.in_(label),
                                                           ServiceState.status == "down"))).scalars():
        s = services[st.service_id]
        if st.since is not None and _state(s, st, now) == "down":
            van = _utc(st.since).isoformat()
            out.append({"name": label[st.service_id], "van": van, "tot": None,
                        "duur_s": int((now - _utc(st.since)).total_seconds()), "key": f"{st.service_id}|{van}"})
    uitleg = cfg.get("uitleg") or {}
    for x in out:
        x["uitleg"] = uitleg.get(x["key"]) or None
    ongoing = [x for x in out if x["tot"] is None]
    done = sorted((x for x in out if x["tot"] is not None), key=lambda x: x["tot"], reverse=True)
    return (ongoing + done)[:MAX_INCIDENTS]


async def upcoming(db: AsyncSession, cfg: dict, now: datetime) -> list[dict]:
    """Gepland onderhoud dat de komende PLANNED_DAYS dagen begint, voor tegels op de pagina (ronde 7 nr. 1), eerst
    wat het eerst begint. Alleen de namen van de pagina en van wanneer tot wanneer: niet de naam van het venster (die
    is voor jezelf, bv. "kernel pve3"). Een venster op een groep telt voor de gekozen tegels in die groep."""
    names = {int(t["id"]): t.get("name") or "" for t in cfg["tiles"] if str(t.get("id", "")).isdigit()}
    if not names:
        return []
    services = {s.id: s for s in (await db.execute(select(Service).where(Service.id.in_(names)))).scalars()}
    if not services:
        return []
    label = {sid: (names[sid] or s.name)[:80] for sid, s in services.items()}
    by_group: dict[int, list[int]] = {}
    for sid, s in services.items():
        if s.group_id is not None:
            by_group.setdefault(s.group_id, []).append(sid)
    end = now + timedelta(days=PLANNED_DAYS)
    runs: dict[tuple[str, str], set[int]] = {}
    for w in (await db.execute(select(MaintenanceWindow).where(MaintenanceWindow.enabled.is_(True)))).scalars():
        sids = [w.service_id] if w.service_id in services else by_group.get(w.group_id, []) if w.group_id else []
        if not sids:
            continue
        for st, en in planned.occurrences(w, now, days=PLANNED_DAYS):
            if now < st < end:
                runs.setdefault((st.isoformat(), en.isoformat()), set()).update(sids)
    out = [{"van": van, "tot": tot, "names": sorted(label[sid] for sid in sids)}
           for (van, tot), sids in sorted(runs.items())]
    return out[:MAX_PLANNED]


async def entries(db: AsyncSession, cfg: dict, now: datetime, only: int | None = None) -> list[tuple[int, dict]]:
    """(id, wat de pagina over die tegel toont) voor de gekozen tegels, of alleen `only`."""
    wanted = {int(t["id"]): t for t in cfg["tiles"] if str(t.get("id", "")).isdigit()}
    if only is not None:
        wanted = {k: v for k, v in wanted.items() if k == only}
    services = {s.id: s for s in (await db.execute(select(Service).where(Service.id.in_(wanted)))).scalars()}
    states = {s.service_id: s for s in (await db.execute(
        select(ServiceState).where(ServiceState.service_id.in_(wanted)))).scalars()}
    day = await rollup.totals(db, now - timedelta(hours=24), service_id=only, hourly=False)
    week = await rollup.totals(db, now - timedelta(days=7), service_id=only)
    month = await rollup.totals(db, now - timedelta(days=DAYS), service_id=only)  # ronde 8 nr. 6
    # De laatste DAYS dagen (UTC), oudste eerst, zoals de balk van Uptime Kuma (ronde 2 nr. 4).
    today = int(now.timestamp()) // DAY
    per_day = await rollup.totals(db, datetime.fromtimestamp((today - DAYS + 1) * DAY, timezone.utc), size=DAY,
                                  service_id=only)
    out = []
    for sid, t in wanted.items():
        s = services.get(sid)
        if s is None:
            continue
        state = _state(s, states.get(sid), now)
        out.append((sid, {"name": (t.get("name") or s.name)[:80], "sectie": str(t.get("sectie") or "")[:60],
                          "status": state,
                    "uptime_24h": day[(sid, 0)].uptime if (sid, 0) in day else None,
                    **({"ms_24h": round(day[(sid, 0)].avg) if (sid, 0) in day and day[(sid, 0)].avg is not None
                        else None} if cfg.get("responstijd") else {}),
                    "uptime_7d": week[(sid, 0)].uptime if (sid, 0) in week else None,
                    "uptime_30d": month[(sid, 0)].uptime if (sid, 0) in month else None,
                    "days": [per_day[(sid, d)].uptime if (sid, d) in per_day else None
                             for d in range(today - DAYS + 1, today + 1)],
                    # Onderhoud uit ClusterForge (#128) loopt zolang het daar duurt: de eindtijd schuift elke 5 minuten
                    # een uur op, dus die tonen we niet (ronde 6 nr. 1).
                    "onderhoud_tot": _utc(s.maintenance_until).isoformat()
                    if state == "onderhoud" and not (s.config or {}).get("cf_onderhoud") else None}))
    return out


async def _public(db: AsyncSession) -> dict:
    """De gegevens van de openbare pagina, CACHE_S seconden onthouden. 404 als de pagina uit staat."""
    cfg = await settings(db)
    if not cfg["enabled"]:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Geen statuspagina")
    key = id(db.bind)
    hit = _cache.get(key)
    if hit and hit[0] > time.monotonic():
        return hit[1]
    data = await build(db, cfg)
    _cache.clear()
    _cache[key] = (time.monotonic() + CACHE_S, data)
    return data


@router.get("/api/openbaar/status", dependencies=[Depends(public_rate)])
async def public_status(response: Response, db: AsyncSession = Depends(get_db)):
    data = await _public(db)
    response.headers["Cache-Control"] = f"public, max-age={CACHE_S}"
    return data


def _duur(s: int) -> str:
    return tr(f"{s // 3600} u {s % 3600 // 60} min") if s >= 3600 else f"{max(1, s // 60)} min"


def atom(data: dict, base: str) -> str:
    """De storingen (en het bericht bovenaan) als Atom-feed (ronde 4 nr. 5), zoals de abonnementen van Statuspage.
    Dezelfde gegevens als de pagina: namen die je koos, van/tot, geen adressen of fouten. In de taal van ?taal=, anders
    de standaardtaal van de installatie (geen JSON: TaalJSONResponse vertaalt dit niet vanzelf)."""
    page = f"{base}/status"
    items = []
    for x in data["storingen"]:
        bezig = x["tot"] is None
        title = tr(f"{x['name']}: storing{' (bezig)' if bezig else ''}")
        text = (tr(f"{x['name']} is onbereikbaar sinds {x['van']}.") if bezig else
                tr(f"{x['name']} was onbereikbaar van {x['van']} tot {x['tot']} ({_duur(x['duur_s'])})."))
        if x.get("uitleg"):
            text += f" {x['uitleg']}"
        # Een lopende storing krijgt een nieuwe id als hij voorbij is: een feedlezer toont dan ook het einde.
        items.append((x["tot"] or x["van"], f"storing:{x['name']}:{x['van']}:{'bezig' if bezig else 'voorbij'}",
                      title, text))
    if data.get("bericht"):
        items.append((data["at"], f"bericht:{hashlib.sha256(data['bericht'].encode()).hexdigest()[:12]}",
                      f"{tr((data.get('bericht_niveau') or 'info').capitalize())}: {data['bericht'][:80]}", data["bericht"]))
    items.sort(key=lambda i: i[0], reverse=True)
    updated = items[0][0] if items else data["at"]
    out = ['<?xml version="1.0" encoding="utf-8"?>', '<feed xmlns="http://www.w3.org/2005/Atom">',
           f"<title>{escape(data['title'])}</title>", f'<link rel="alternate" href="{escape(page)}"/>',
           f'<link rel="self" href="{escape(base)}/api/openbaar/status.atom"/>',
           f"<id>{escape(page)}</id>", f"<updated>{escape(updated)}</updated>"]
    for at, key, title, text in items:
        out += ["<entry>", f"<id>{escape(page)}#{escape(key)}</id>", f"<title>{escape(title)}</title>",
                f"<updated>{escape(at)}</updated>", f'<link rel="alternate" href="{escape(page)}"/>',
                f"<author><name>{escape(data['title'])}</name></author>",
                f'<content type="text">{escape(text)}</content>', "</entry>"]
    out.append("</feed>")
    return "\n".join(out) + "\n"


@router.get("/api/openbaar/status.atom", dependencies=[Depends(public_rate)])
async def public_feed(request: Request, db: AsyncSession = Depends(get_db)):
    data = await _public(db)
    base = str(request.base_url).rstrip("/")
    return Response(atom(data, base), media_type="application/atom+xml; charset=utf-8",
                    headers={"Cache-Control": f"public, max-age={CACHE_S}"})


@router.get("/api/statuspagina")
async def read(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    cfg = await settings(db)
    # Voor de beheerder: de storingen van de week met hun sleutel, om er uitleg bij te zetten (ronde 6 nr. 4).
    return {**cfg, "storingen": await incidents(db, cfg, datetime.now(timezone.utc))}


class UitlegIn(BaseModel):
    key: str = Field(min_length=3, max_length=120, pattern=r"^\d+\|[0-9T:.+Z\-]+$")
    tekst: str = Field(default="", max_length=300)


@router.put("/api/statuspagina/uitleg")
async def put_uitleg(data: UitlegIn, request: Request, user: User = Depends(current_user),
                     db: AsyncSession = Depends(get_db)):
    """Uitleg bij een storing, zoals de incidenten van Uptime Kuma: op de pagina en in de feed. Leeg = weg."""
    row = await db.get(AppState, KEY)
    v = dict(row.value or {}) if row else {}
    uitleg = dict(v.get("uitleg") or {})
    tekst = data.tekst.strip()
    if tekst:
        uitleg[data.key] = tekst
    else:
        uitleg.pop(data.key, None)
    if len(uitleg) > 200:  # de oudste storingen eerst weg (de sleutel eindigt op het begin)
        uitleg = dict(sorted(uitleg.items(), key=lambda kv: kv[0].split("|", 1)[1])[-200:])
    v["uitleg"] = uitleg
    if row is None:
        db.add(AppState(key=KEY, value=v))
    else:
        row.value = v
    await audit(db, request, user, "statuspagina_uitleg", key=data.key, leeg=not tekst)
    await db.commit()
    _cache.clear()
    return {"key": data.key, "uitleg": tekst or None}


class TileIn(BaseModel):
    id: int
    name: str = Field(default="", max_length=80)
    # Een kop op de pagina (ronde 5 nr. 5): tegels met dezelfde sectie staan samen, zoals de groepen bij Uptime Kuma.
    sectie: str = Field(default="", max_length=60)


class SettingsIn(BaseModel):
    enabled: bool = False
    title: str = Field(default="Status", max_length=80)
    intro: str = Field(default="", max_length=500)
    tiles: list[TileIn] = Field(default_factory=list, max_length=MAX_TILES)
    # Een vrij bericht bovenaan de pagina (bv. gepland onderhoud), met hoe ernstig.
    bericht: str = Field(default="", max_length=500)
    bericht_niveau: str = Field(default="info", pattern="^(info|onderhoud|storing)$")
    indexeren: bool = False
    responstijd: bool = False


@router.put("/api/statuspagina")
async def write(data: SettingsIn, request: Request, user: User = Depends(current_user),
                db: AsyncSession = Depends(get_db)):
    ids = [t.id for t in data.tiles]
    known = set((await db.execute(select(Service.id).where(Service.id.in_(ids)))).scalars())
    tiles = [{"id": t.id, "name": t.name.strip(), **({"sectie": t.sectie.strip()} if t.sectie.strip() else {})}
             for t in data.tiles if t.id in known]
    value = {"enabled": data.enabled, "title": data.title.strip() or "Status", "intro": data.intro.strip(),
             "tiles": tiles, "bericht": data.bericht.strip(), "bericht_niveau": data.bericht_niveau,
             "indexeren": data.indexeren, "responstijd": data.responstijd}
    old = await db.get(AppState, KEY)
    if old is not None and (old.value or {}).get("uitleg"):
        value["uitleg"] = old.value["uitleg"]  # de uitleg bij storingen blijft
    row = await db.get(AppState, KEY)
    if row is None:
        db.add(AppState(key=KEY, value=value))
    else:
        row.value = value
    await audit(db, request, user, "statuspagina", enabled=data.enabled, tiles=len(tiles))
    await db.commit()
    _cache.clear()
    _badge_cache.clear()
    return await read(user, db)


# --- badges (ronde 1 nr. 3) --------------------------------------------------------------------------------------
# /api/openbaar/badge/<id>.svg (status), /api/openbaar/badge/<id>/uptime.svg (uptime 24 u) en
# /api/openbaar/badge/<id>/ping.svg (gemiddelde responstijd van het laatste uur, ronde 3 nr. 2), zoals de badges van
# Kuma, voor een README of wiki. Alleen voor tegels op de statuspagina (en alleen als die aan staat), met de naam die je
# daar koos.

_COLORS = {"up": "#3fb950", "down": "#e5534b", "onderhoud": "#d29922", "onbekend": "#8b949e"}


def _w(text: str) -> int:
    return 10 + int(len(text) * 6.4)


def badge_svg(label: str, value: str, color: str) -> str:
    lw, vw = _w(label), _w(value)
    label, value = escape(label), escape(value)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{lw + vw}" height="20" role="img" '
            f'aria-label="{label}: {value}"><title>{label}: {value}</title>'
            f'<rect width="{lw}" height="20" fill="#555"/><rect x="{lw}" width="{vw}" height="20" fill="{color}"/>'
            f'<g fill="#fff" text-anchor="middle" font-family="Verdana,DejaVu Sans,sans-serif" font-size="11">'
            f'<text x="{lw / 2}" y="14">{label}</text><text x="{lw + vw / 2}" y="14">{value}</text></g></svg>')


_badge_cache: dict[tuple[int, int], tuple[float, dict]] = {}


async def _badge_data(db: AsyncSession, service_id: int) -> dict:
    """Wat de badge toont, 30 s onthouden (een README op een drukke wiki vraagt hem vaak)."""
    key = (id(db.bind), service_id)
    hit = _badge_cache.get(key)
    if hit and hit[0] > time.monotonic():
        return hit[1]
    cfg = await settings(db)
    if not cfg["enabled"] or service_id not in {int(t["id"]) for t in cfg["tiles"]}:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Geen badge voor deze tegel")
    found = await entries(db, cfg, datetime.now(timezone.utc), only=service_id)
    if not found:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Geen badge voor deze tegel")
    # Gemiddelde responstijd van het laatste uur, voor de ping-badge (ronde 3 nr. 2). Alleen voor de badges: de
    # statuspagina zelf toont geen milliseconden.
    hour = await rollup.totals(db, datetime.now(timezone.utc) - timedelta(hours=1), service_id=service_id, hourly=False)
    # Ronde 19 nr. 2: ook over 24 uur (Kuma: duration), en (nr. 1) tot wanneer het certificaat geldt.
    day = await rollup.totals(db, datetime.now(timezone.utc) - timedelta(hours=24), service_id=service_id,
                              hourly=False)
    state = (await db.execute(select(ServiceState).where(ServiceState.service_id == service_id))).scalar_one_or_none()
    data = {**found[0][1], "ms_1h": hour[(service_id, 0)].avg if (service_id, 0) in hour else None,
            "ms_24h_badge": day[(service_id, 0)].avg if (service_id, 0) in day else None,
            "cert_expires": _utc(state.cert_expires_at) if state is not None else None,
            # Ronde 27 nr. 4: oranje vanaf de drempel van de check zelf (cert_days), zoals Aandacht.
            "cert_warn": cert_days(svc.check if (svc := await db.get(Service, service_id)) else None)}
    if len(_badge_cache) > 500:
        _badge_cache.clear()
    _badge_cache[key] = (time.monotonic() + CACHE_S, data)
    return data


def _svg(body: str) -> Response:
    return Response(body, media_type="image/svg+xml",
                    headers={"Cache-Control": f"public, max-age={CACHE_S}", "X-Content-Type-Options": "nosniff"})


def _label(label: str | None, default: str) -> str:
    """Ronde 19 nr. 3 (Kuma: label): een eigen tekst links op de badge, anders de naam van de tegel."""
    text = " ".join((label or "").split())[:40]
    return text or default


Label = Query(default=None, max_length=200)


@router.get("/api/openbaar/badge/{service_id}.svg", dependencies=[Depends(public_rate)])
async def badge_status(service_id: int, label: str | None = Label, db: AsyncSession = Depends(get_db)):
    x = await _badge_data(db, service_id)
    # Badges zijn geen JSON: de vertaling (?taal=, anders de standaardtaal) gebeurt hier.
    value = {"up": "up", "down": "down", "onderhoud": tr("onderhoud"), "onbekend": "?"}[x["status"]]
    return _svg(badge_svg(_label(label, x["name"]), value, _COLORS[x["status"]]))


# Ronde 19 nr. 2: de periode van de uptime-badge (Kuma: duration), in dagen.
UPTIME_DAYS = {1: ("uptime_24h", "24 u"), 7: ("uptime_7d", "7 d"), 30: ("uptime_30d", "30 d")}


@router.get("/api/openbaar/badge/{service_id}/uptime.svg", dependencies=[Depends(public_rate)])
async def badge_uptime(service_id: int, dagen: int = 1, label: str | None = Label, db: AsyncSession = Depends(get_db)):
    if dagen not in UPTIME_DAYS:
        raise HTTPException(422, "dagen is 1, 7 of 30")
    x = await _badge_data(db, service_id)
    key, period = UPTIME_DAYS[dagen]
    up = x.get(key)
    color = "#8b949e" if up is None else "#3fb950" if up >= 0.99 else "#d29922" if up >= 0.95 else "#e5534b"
    return _svg(badge_svg(_label(label, f"{x['name']} {tr(period)}"),
                          "—" if up is None else f"{up * 100:.2f}%".replace(".00%", "%"), color))


PING_WARN_MS = 500
PING_ERR_MS = 2000


@router.get("/api/openbaar/badge/{service_id}/ping.svg", dependencies=[Depends(public_rate)])
async def badge_ping(service_id: int, uur: int = 1, label: str | None = Label, db: AsyncSession = Depends(get_db)):
    if uur not in (1, 24):
        raise HTTPException(422, "uur is 1 of 24")
    x = await _badge_data(db, service_id)
    ms = x.get("ms_1h" if uur == 1 else "ms_24h_badge")
    color = ("#8b949e" if ms is None else "#3fb950" if ms < PING_WARN_MS else "#d29922" if ms < PING_ERR_MS
             else "#e5534b")
    name = f"{x['name']} ping" + (f" {tr('24 u')}" if uur == 24 else "")
    return _svg(badge_svg(_label(label, name), "—" if ms is None else f"{ms:.0f} ms", color))


CERT_WARN_DAYS = 14
CERT_ERR_DAYS = 3


@router.get("/api/openbaar/badge/{service_id}/certificaat.svg", dependencies=[Depends(public_rate)])
async def badge_cert(service_id: int, label: str | None = Label, db: AsyncSession = Depends(get_db)):
    """Ronde 19 nr. 1 (Kuma: cert-exp): hoeveel dagen het certificaat van de tegel nog geldt."""
    x = await _badge_data(db, service_id)
    until = x.get("cert_expires")
    name = _label(label, tr(f"{x['name']} certificaat"))
    if until is None:
        return _svg(badge_svg(name, "—", "#8b949e"))
    days = int((until - datetime.now(timezone.utc)).total_seconds() // 86400)
    warn = x.get("cert_warn") or CERT_WARN_DAYS
    color = "#3fb950" if days >= warn else "#d29922" if days >= CERT_ERR_DAYS else "#e5534b"
    value = tr("verlopen") if days < 0 else tr("1 dag") if days == 1 else tr(f"{days} dagen")
    return _svg(badge_svg(name, value, color))
