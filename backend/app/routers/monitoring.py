import re
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import case, func, select, update
from sqlalchemy import event as sa_event
from sqlalchemy.orm import Session as OrmSession
from sqlalchemy.ext.asyncio import AsyncSession

from .. import viewer
from ..db import get_db
from ..deps import audit, confirm_silence, current_session, current_user, event, notify, recent_auth
from ..layout import record_revision
from ..models import AppState, CheckResult, Group, Service, ServiceState, Session, User
from ..monitoring import buitencheck, checks, coverage, rollup, routes
from ..monitoring.engine import active, down_after, reset_state
from ..monitoring.rollup import NOT_MAINT
from ..schemas import TAG, CheckIn, clean_check, clean_tags

router = APIRouter(prefix="/api", tags=["monitoring"])

# range -> (lengte, bucketgrootte in seconden). Vanaf 7 dagen zijn de tijdvakken hele uren: die komen uit de
# uurtotalen (monitoring/rollup.py), alleen het lopende uur nog uit de losse checks.
RANGES = {
    "1h": (timedelta(hours=1), 60),
    "24h": (timedelta(hours=24), 300),
    "7d": (timedelta(days=7), 3600),
    "30d": (timedelta(days=30), 4 * 3600),
    "1y": (timedelta(days=365), 86400),
}
SPARK_POINTS = 30


def _aware(dt: datetime | None) -> datetime | None:
    return dt.replace(tzinfo=timezone.utc) if dt and dt.tzinfo is None else dt


def _ok_count():
    return func.sum(case((CheckResult.ok, 1), else_=0))


# De uptime over 24 uur verandert nauwelijks per minuut, maar telt wel alle checks van een dag op. Het dashboard
# vraagt /status elke paar seconden: één keer per minuut rekenen is genoeg. (engine, verloopt, uptime per service)
UPTIME_TTL = 60
_uptime_cache: tuple[object, float, dict[int, float | None]] | None = None


async def _uptime_24h(db: AsyncSession, now: datetime) -> dict[int, float | None]:
    global _uptime_cache
    hit = _uptime_cache
    # Per database-engine (de tests maken er per test een nieuwe).
    if hit and hit[0] is db.bind and hit[1] > time.monotonic():
        return hit[2]
    uptime = {
        sid: (ok / total if total else None)
        for sid, ok, total in (await db.execute(
            select(CheckResult.service_id, _ok_count(), func.count())
            .where(CheckResult.ts >= now - timedelta(hours=24), NOT_MAINT)
            .group_by(CheckResult.service_id)
        )).all()
    }
    _uptime_cache = (db.bind, time.monotonic() + UPTIME_TTL, uptime)
    return uptime


# Ronde 10 nr. 10: twee tabbladen (of de gsm en de pc) vragen elk om de paar seconden de status. Binnen
# STATUS_TTL krijgt de tweede hetzelfde antwoord, zonder de zware vragen (uptime en sparklines) opnieuw. Elke schrijf-
# actie in dit proces (een check van de knop "nu", onderhoud, pauze, een nieuwe tegel) maakt de cache meteen ongeldig;
# wat de worker schrijft (een ander proces) is hoogstens STATUS_TTL later zichtbaar.
STATUS_TTL = 2.0
_status_cache: tuple[object, int, float, dict] | None = None
_writes = 0


@sa_event.listens_for(OrmSession, "after_flush")
def _count_write(session, flush_context) -> None:
    global _writes
    _writes += 1


@router.get("/status")
async def all_status(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    global _status_cache
    hit = _status_cache
    if hit is not None and hit[0] is db.bind and hit[1] == _writes and hit[2] > time.monotonic():
        return dict(hit[3])
    gen = _writes
    out = await _all_status(db)
    _status_cache = (db.bind, gen, time.monotonic() + STATUS_TTL, out)
    return dict(out)


async def _all_status(db: AsyncSession) -> dict:
    now = datetime.now(timezone.utc)
    states = (await db.execute(select(ServiceState))).scalars().all()
    uptime = await _uptime_24h(db, now)
    spark: dict[int, list] = defaultdict(list)
    rows = (await db.execute(
        select(CheckResult.service_id, CheckResult.latency_ms, CheckResult.ok)
        .where(CheckResult.ts >= now - timedelta(hours=1))
        .order_by(CheckResult.service_id, CheckResult.ts)
    )).all()
    for sid, latency, ok in rows:
        spark[sid].append(latency if ok else None)

    rows = (await db.execute(
        select(Service.id, Service.name, Service.parent_id, Service.maintenance_until, Service.check))).all()
    services = {sid: (name, parent, _aware(until)) for sid, name, parent, until, _ in rows}
    checks = {sid: check or {} for sid, *_, check in rows}
    by_id = {s.service_id: s for s in states}

    def chain(sid: int):
        seen = {sid}
        parent = services.get(sid, (None, None, None))[1]
        while parent and parent not in seen and parent in services:
            seen.add(parent)
            yield parent
            parent = services[parent][1]

    def maintenance(sid: int):
        ends = [services[x][2] for x in [sid, *chain(sid)] if services.get(x) and services[x][2] and services[x][2] > now]
        return max(ends) if ends else None

    def cause(sid: int):
        # De verste ouder die down is: de echte oorzaak (node), niet de CT ertussen.
        root = None
        for a in chain(sid):
            if by_id.get(a) and by_id[a].status == "down":
                root = services[a][0]
        return root

    out = {
        str(s.service_id): {
            "status": s.status,
            "since": _aware(s.since),
            "last_check": _aware(s.last_check),
            "latency_ms": s.latency_ms,
            "last_error": s.last_error,
            "uptime_24h": uptime.get(s.service_id),
            "spark": spark[s.service_id][-SPARK_POINTS:],
            "maintenance_until": maintenance(s.service_id),
            "cause": cause(s.service_id) if s.status == "down" else None,
            "cert_expires_at": _aware(s.cert_expires_at),
            # Twijfel: mislukt, maar nog niet down (zoveel keer op rij nodig).
            "fail_count": s.fail_count,
            "down_after": down_after(checks.get(s.service_id)),
            "redirected_to": s.redirected_to,
            "note": s.note,
            "stale": s.stale,
        }
        for s in states if active(checks.get(s.service_id))
    }
    # Services zonder (lopende) check maar wel in onderhoud (bv. een node waarvan alleen de kinderen gecheckt
    # worden), of met een gepauzeerde check.
    for sid in services:
        paused = bool(checks.get(sid, {}).get("type") and checks[sid].get("paused"))
        if str(sid) not in out and (paused or maintenance(sid)):
            out[str(sid)] = {"status": None, "maintenance_until": maintenance(sid), "paused": paused,
                             "uptime_24h": uptime.get(sid)}
    # De check van buitenaf (Netwerk → check van buitenaf), ook voor een tegel zonder check van binnenuit. Niet "buiten":
    # dat is in /api/overzicht al van waar je verbonden bent.
    for sid, view in (await buitencheck.tile_views(db, now, services)).items():
        out.setdefault(str(sid), {"status": None})["vanbuiten"] = view
    # De laatste back-up van de VM/CT achter de tegel (uit de back-updekking van de worker), ook zonder integratie.
    cov = await db.get(AppState, coverage.STATE_KEY)
    if cov is not None:
        svc_rows = (await db.execute(select(Service.id, Service.name, Service.url, Service.config))).all()
        for sid, info in coverage.per_service(cov.value, [tuple(r) for r in svc_rows]).items():
            out.setdefault(str(sid), {"status": None})["backup"] = info
    return out


# Uptime over 24 uur, 7 en 30 dagen en een jaar naast elkaar (zoals Kuma), per service vijf minuten onthouden.
# 24 uur uit de losse checks, de rest met de uurtotalen.
UPTIME_ALL = {"24h": timedelta(hours=24), "7d": timedelta(days=7), "30d": timedelta(days=30), "1y": timedelta(days=365)}
_uptime_all_cache: dict[tuple[int, int], tuple[float, dict, dict]] = {}


async def _periods(db: AsyncSession, service_id: int, now: datetime) -> tuple[dict, dict]:
    """Uptime en gemiddelde responstijd (ms, buiten onderhoud) per periode, vijf minuten onthouden (ronde 17: de
    responstijd naast het percentage, zoals Kuma)."""
    key = (id(db.bind), service_id)
    hit = _uptime_all_cache.get(key)
    if hit and hit[0] > time.monotonic():
        return hit[1], hit[2]
    up, ms = {}, {}
    for name, span in UPTIME_ALL.items():
        per = await rollup.totals(db, now - span, service_id=service_id, hourly=name != "24h")
        tot = per.get((service_id, 0))
        up[name] = tot.uptime if tot else None
        ms[name] = round(tot.avg, 1) if tot and tot.avg is not None else None
    if len(_uptime_all_cache) > 1000:
        _uptime_all_cache.clear()
    _uptime_all_cache[key] = (time.monotonic() + 300, up, ms)
    return up, ms


async def _uptime_all(db: AsyncSession, service_id: int, now: datetime) -> dict:
    return (await _periods(db, service_id, now))[0]


async def _series(db: AsyncSession, service_id: int, start: datetime, size: int) -> dict:
    """Grafiek, uptime en verstoringen van start tot nu, per tijdvak van size seconden. De latency telt ook de
    checks tijdens onderhoud mee, de uptime niet."""
    per = await rollup.totals(db, start, size=size, service_id=service_id)
    points, outages = [], []
    total_ok = total = 0
    for (_, b), tot in sorted(per.items()):
        t = datetime.fromtimestamp(b * size, timezone.utc)
        up = tot.uptime
        points.append({"t": t, "avg": tot.chart_avg, "min": tot.chart_min, "max": tot.chart_max, "up": up})
        total_ok += tot.ok
        total += tot.checks
        # Opeenvolgende tijdvakken met mislukte checks samenvoegen tot één verstoring.
        if up is not None and up < 1:
            end = t + timedelta(seconds=size)
            if outages and outages[-1]["end"] >= t:
                outages[-1]["end"] = end
                outages[-1]["worst"] = min(outages[-1]["worst"], up)
            else:
                outages.append({"start": t, "end": end, "worst": up})
    return {"uptime": total_ok / total if total else None, "checks": total, "points": points,
            "outages": outages[::-1][:50]}


CSV_RANGES = {"1h": timedelta(hours=1), "24h": timedelta(hours=24), "7d": timedelta(days=7), "30d": timedelta(days=30)}
CSV_MAX = 200_000


def csv_cell(v) -> str:
    """Eén cel: tussen aanhalingstekens als het moet, en nooit een formule (een foutmelding die met = begint, zou een
    rekenblad anders uitvoeren)."""
    text = "" if v is None else str(v)
    if text[:1] in ("=", "+", "-", "@", "\t", "\r"):
        text = "'" + text
    if any(c in text for c in ',"\n\r;'):
        text = '"' + text.replace('"', '""') + '"'
    return text


def _csv_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-")[:60] or "tegel"


@router.get("/services/{service_id}/history.csv")
async def history_csv(service_id: int, range: str = Query("24h", pattern="^(1h|24h|7d|30d)$"),
                      user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    """Ronde 11 nr. 4: de losse checks van een periode als CSV (tijd in de ingestelde tijdzone, status, ms, code,
    onderhoud, fout), om in een rekenblad te openen."""
    from ..config import tzinfo
    svc = await db.get(Service, service_id)
    if svc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Service niet gevonden")
    since = datetime.now(timezone.utc) - CSV_RANGES[range]
    rows = (await db.execute(
        select(CheckResult.ts, CheckResult.ok, CheckResult.latency_ms, CheckResult.status_code,
               CheckResult.maintenance, CheckResult.error)
        .where(CheckResult.service_id == service_id, CheckResult.ts >= since)
        .order_by(CheckResult.ts).limit(CSV_MAX)
    )).all()
    tz = tzinfo()

    def lines():
        yield "tijd,status,ms,http,onderhoud,fout\r\n"
        for ts, ok, ms, code, maint, err in rows:
            when = (_aware(ts) or ts).astimezone(tz).isoformat(timespec="seconds")
            yield ",".join(csv_cell(v) for v in (when, "up" if ok else "down",
                                                 "" if ms is None else round(ms, 1), code or "",
                                                 "ja" if maint else "", err)) + "\r\n"

    name = f"{_csv_name(svc.name)}-{range}.csv"
    return StreamingResponse(lines(), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="{name}"',
                                      "Cache-Control": "no-store"})


@router.get("/services/{service_id}/history")
async def history(service_id: int, range: str = Query("24h", pattern="^(1h|24h|7d|30d|1y)$"), live: bool = False,
                  user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    """live: alleen de status van nu en de laatste checks (het mini dashboard ververst die elke 30 s, ook als de
    grafiek over een week of een jaar maar om de paar minuten opnieuw laadt)."""
    svc = await db.get(Service, service_id)
    visible = await viewer.service_ids(db, user)  # een kijker: alleen de tegels op zijn pagina's (ronde 7 nr. 3)
    if svc is None or (visible is not None and service_id not in visible):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Service niet gevonden")
    now = datetime.now(timezone.utc)
    state = await db.get(ServiceState, service_id)
    last = (await db.execute(
        select(CheckResult).where(CheckResult.service_id == service_id).order_by(CheckResult.ts.desc()).limit(10)
    )).scalars().all()
    current = {
        "state": {
            "status": state.status, "since": _aware(state.since), "latency_ms": state.latency_ms,
            "last_error": state.last_error, "last_check": _aware(state.last_check),
            "cert_expires_at": _aware(state.cert_expires_at), "fail_count": state.fail_count,
            "redirected_to": state.redirected_to, "note": state.note, "stale": state.stale,
            "down_after": down_after(svc.check),
        } if state else None,
        "recent": [
            {"ts": _aware(r.ts), "ok": r.ok, "latency_ms": r.latency_ms, "status_code": r.status_code, "error": r.error,
             "maintenance": bool(r.maintenance)}
            for r in last
        ],
    }
    if live:
        return current
    span, size = RANGES[range]
    series = await _series(db, service_id, now - span, size)
    return {
        "range": range,
        "bucket_seconds": size,
        # Gaat de check rechtstreeks naar de server achter NPM (zonder DNS), en zo niet, waarom niet.
        "route": routes.describe(svc.check, svc.url, await routes.load(db)),
        "uptime": series["uptime"],
        **dict(zip(("uptime_all", "latency_all"), await _periods(db, service_id, now), strict=True)),
        "checks": series["checks"],
        "points": series["points"],
        "outages": series["outages"],
        # Ronde 17 nr. 2: de laatste mislukte webhook van deze check (niet voor een kijker).
        "webhook_error": await _webhook_error(db, svc) if visible is None else None,
        **current,
    }


async def _webhook_error(db: AsyncSession, svc: Service) -> dict | None:
    from ..monitoring.checkhooks import STATE_KEY
    if not (svc.check or {}).get("webhook"):
        return None
    st = await db.get(AppState, STATE_KEY)
    return (((st.value or {}).get("fouten") or {}) if st else {}).get(str(svc.id))


# --- Onderhoud ------------------------------------------------------------------

class MaintenanceIn(BaseModel):
    # 0 = onderhoud stoppen.
    minutes: int = Field(ge=0, le=7 * 24 * 60)


def _until(minutes: int) -> datetime | None:
    return datetime.now(timezone.utc) + timedelta(minutes=minutes) if minutes else None


def _later(until: datetime | None, cur: datetime | None) -> bool:
    """Begint of verlengt dit onderhoud (dan staan er langer meldingen uit)? Stoppen of inkorten niet."""
    return until is not None and (cur is None or _aware(cur) < until)


def _when(until: datetime) -> str:
    return until.astimezone().strftime("%d/%m %H:%M")


def _shorter(name: str, minutes: int) -> str:
    """Stoppen of inkorten op de tijdlijn (beginnen of verlengen staat er al via de melding van confirm_silence)."""
    return f"Onderhoud {name}: " + (f"{minutes} min" if minutes else "gestopt")


# Onderhoud zet de meldingen van de service en alles wat ervan afhangt uit, en ook zelfherstel: beginnen of verlengen
# vraagt daarom een recente 2FA en geeft een melding (zoals een check pauzeren). Stoppen en inkorten blijven vrij.
@router.post("/services/{service_id}/maintenance")
async def service_maintenance(service_id: int, data: MaintenanceIn, request: Request,
                              sess: Session = Depends(current_session), user: User = Depends(current_user),
                              db: AsyncSession = Depends(get_db)):
    s = await db.get(Service, service_id)
    if s is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Service niet gevonden")
    until = _until(data.minutes)
    if _later(until, s.maintenance_until):
        await confirm_silence(db, request, sess, user, f"Onderhoud: {s.name} tot {_when(until)}", "maintenance",
                              service_id=s.id, service=s.name, minutes=data.minutes)
    else:
        await audit(db, request, user, "maintenance", service=s.name, minutes=data.minutes)
        event(db, "wijziging", _shorter(s.name, data.minutes), service_id=s.id)
    s.maintenance_until = until
    await db.commit()
    return {"maintenance_until": s.maintenance_until}


@router.post("/groups/{group_id}/maintenance")
async def group_maintenance(group_id: int, data: MaintenanceIn, request: Request,
                            sess: Session = Depends(current_session), user: User = Depends(current_user),
                            db: AsyncSession = Depends(get_db)):
    g = await db.get(Group, group_id)
    if g is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Groep niet gevonden")
    until = _until(data.minutes)
    longer = sum(1 for cur in (await db.execute(select(Service.maintenance_until).where(
        Service.group_id == group_id))).scalars() if _later(until, cur))
    if longer:
        await confirm_silence(db, request, sess, user,
                              f"Onderhoud voor groep {g.name}: {longer} service{'s' if longer != 1 else ''} "
                              f"tot {_when(until)}", "maintenance", group=g.name, minutes=data.minutes)
    else:
        await audit(db, request, user, "maintenance", group=g.name, minutes=data.minutes)
        event(db, "wijziging", _shorter(g.name, data.minutes))
    await db.execute(update(Service).where(Service.group_id == group_id).values(maintenance_until=until))
    await db.commit()
    return {"maintenance_until": until}


def tag_key(t) -> str:
    """Een tag zoals in het zoekveld: kleine letters, een spatie wordt _ (ronde 23 nr. 7)."""
    return "_".join(str(t).lower().split())


async def tagged(db: AsyncSession, tag: str) -> tuple[str, list[Service]]:
    """(sleutel, tegels met die tag); hoofdletters en spatie/_ tellen niet, een # ervoor mag."""
    want = tag_key(tag.strip().lstrip("#"))
    # Ronde 24 nr. 7: een tag die geen tag kan zijn (te lang, vreemde tekens) is een fout, geen "niets gevonden".
    if want and not TAG.match(want):
        raise HTTPException(422, "Geen geldige tag: letters, cijfers en . : / + - _, hoogstens 32 tekens")
    rows = [s for s in (await db.execute(select(Service))).scalars() if any(tag_key(t) == want for t in (s.tags or []))]
    return want, rows


@router.post("/tags/{tag}/maintenance")
async def tag_maintenance(tag: str, data: MaintenanceIn, request: Request,
                          sess: Session = Depends(current_session), user: User = Depends(current_user),
                          db: AsyncSession = Depends(get_db)):
    """Ronde 23 nr. 1: alle tegels met deze tag (hoofdletters tellen niet) in onderhoud, zoals per groep."""
    want, rows = await tagged(db, tag)
    if not want or not rows:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Geen tegels met die tag")
    until = _until(data.minutes)
    longer = sum(1 for s in rows if _later(until, s.maintenance_until))
    if longer:
        await confirm_silence(db, request, sess, user,
                              f"Onderhoud voor #{want}: {longer} service{'s' if longer != 1 else ''} "
                              f"tot {_when(until)}", "maintenance", tag=want, minutes=data.minutes)
    else:
        await audit(db, request, user, "maintenance", tag=want, minutes=data.minutes)
        event(db, "wijziging", _shorter(f"#{want}", data.minutes))
    for s in rows:
        s.maintenance_until = until
    await db.commit()
    return {"maintenance_until": until, "services": len(rows)}


class TagRenameIn(BaseModel):
    naar: str = Field(default="", max_length=40)


@router.post("/tags/{tag}/rename")
async def tag_rename(tag: str, data: TagRenameIn, request: Request, user: User = Depends(current_user),
                     db: AsyncSession = Depends(get_db)):
    """Ronde 24 nr. 1: een tag hernoemen (of met naar="" weghalen) bij alle tegels in één keer. Een tag die
    ClusterForge zette, blijft: de volgende sync zou hem toch terugzetten."""
    from ..clusterforge_sync import CF_TAGS
    try:
        new = clean_tags([data.naar], strict=True) if data.naar.strip() else []
    except ValueError as e:
        raise HTTPException(422, str(e)) from None
    want, rows = await tagged(db, tag)
    if not want or not rows:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Geen tegels met die tag")
    done = skipped = 0
    for s in rows:
        if any(tag_key(t) == want for t in (s.config or {}).get(CF_TAGS) or []):
            skipped += 1
            continue
        out: list[str] = []
        for t in s.tags or []:
            out.extend(new if tag_key(t) == want else [t])
        seen: set[str] = set()  # "Media server" en "media_server" zijn in het zoekveld dezelfde tag: één houden
        s.tags = clean_tags([t for t in out if not (tag_key(t) in seen or seen.add(tag_key(t)))])
        done += 1
    if done:
        what = f"hernoemd naar #{new[0]}" if new else "weggehaald"
        await audit(db, request, user, "tag_renamed", tag=want, naar=new[0] if new else "", services=done)
        await record_revision(db, user, f"Tag #{want} {what} bij {done} tegel{'s' if done != 1 else ''}")
        await db.commit()
    return {"services": done, "overgeslagen": skipped, "naar": new[0] if new else None}


# --- Pauzeren ---------------------------------------------------------------------------------------------------

class PauseIn(BaseModel):
    paused: bool


@router.post("/services/{service_id}/pause")
async def pause_check(service_id: int, data: PauseIn, request: Request, sess: Session = Depends(current_session),
                      user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    """Check pauzeren (instellingen blijven bewaard) of hervatten. Pauzeren vraagt een recente 2FA en geeft een
    melding: een gestolen sessie zou anders als eerste de bewaking stilleggen."""
    s = await db.get(Service, service_id)
    if s is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Service niet gevonden")
    check = dict(s.check or {})
    if not check.get("type"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Deze tegel heeft geen check")
    if bool(check.get("paused")) == data.paused:
        return {"paused": data.paused}
    if data.paused:
        await recent_auth(sess, user)
        check["paused"] = True
        notify(db, f"Check gepauzeerd: {s.name}", "Was jij dit niet, kijk dan in ⚿ naar de sessies.", level="warn",
               source="auth", service_id=s.id)
    else:
        check.pop("paused", None)
    s.check, s.check_changed_at = check, datetime.now(timezone.utc)
    # Bij pauzeren en hervatten begint de status opnieuw: geen oude "down" die zijn kinderen stil houdt.
    await reset_state(db, s.id)
    await audit(db, request, user, "check_paused" if data.paused else "check_resumed", service=s.name)
    await record_revision(db, user, f"Check van '{s.name}' {'gepauzeerd' if data.paused else 'hervat'}")
    await db.commit()
    return {"paused": data.paused}


class ProefIn(BaseModel):
    check: dict
    url: str | None = Field(default=None, max_length=500)


# Ronde 9 nr. 5: nu testen is geen poortscanner. Hoogstens PROEF_MAX keer per PROEF_WINDOW seconden per gebruiker.
PROEF_MAX = 20
PROEF_WINDOW = 60.0
_proef_calls: dict[int, deque[float]] = {}


def proef_wait(user_id: int, now: float | None = None) -> int:
    """0 = mag; anders hoeveel seconden nog wachten. Telt de poging mee als ze mag."""
    now = time.monotonic() if now is None else now
    q = _proef_calls.setdefault(user_id, deque())
    while q and q[0] <= now - PROEF_WINDOW:
        q.popleft()
    if len(q) >= PROEF_MAX:
        return max(1, int(q[0] + PROEF_WINDOW - now + 0.999))
    q.append(now)
    return 0


@router.post("/checks/proef")
async def check_proef(data: ProefIn, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    """Een check één keer uitvoeren met wat er in het formulier staat, zonder op te slaan (ronde 8 nr. 3). Zelfde
    weg als de worker (ook zonder DNS via de routes), maar niets in de geschiedenis of meldingen."""
    if wait := proef_wait(user.id):
        raise HTTPException(429, f"Even wachten: hoogstens {PROEF_MAX} keer per minuut testen (nog {wait} s)",
                            headers={"Retry-After": str(wait)})
    try:
        check = clean_check(data.check)
    except ValueError as e:
        raise HTTPException(422, str(e)) from None
    if not check:
        raise HTTPException(422, "Kies eerst een soort check")
    if check["type"] in checks.NOT_HERE:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Deze check kan je pas na opslaan zien werken")
    try:
        table = await routes.load(db)
    except Exception:  # noqa: BLE001 - dan via de naam, zoals de worker zonder routes
        table = None
    from .integrations import clients
    out = await checks.run_check(check, (data.url or "").strip() or None, clients, table)
    return {"ok": out.ok, "latency_ms": out.latency_ms, "status_code": out.status_code, "error": out.error,
            "cert_expires": out.cert_expires, "note": out.note, "redirected_to": out.redirected_to}


class WebhookProefIn(BaseModel):
    webhook: str = Field(max_length=500)
    name: str | None = Field(default=None, max_length=200)


@router.post("/checks/webhook-proef")
async def webhook_proef(data: WebhookProefIn, user: User = Depends(current_user)):
    """Ronde 17: een testbericht naar de webhook van een check, zonder op te slaan. Telt mee voor de proefgrens."""
    if wait := proef_wait(user.id):
        raise HTTPException(429, f"Even wachten: hoogstens {PROEF_MAX} keer per minuut testen (nog {wait} s)",
                            headers={"Retry-After": str(wait)})
    try:
        url = CheckIn.model_validate({"type": "http", "webhook": data.webhook}).webhook
    except ValueError as e:
        raise HTTPException(422, str(e).splitlines()[-1][:300]) from None
    from ..monitoring import checkhooks
    from .integrations import clients
    name = (data.name or "").strip() or "Test"
    body = {"content": f"Test van het dashboard voor {name}", "text": f"Test van het dashboard voor {name}",
            "title": "Test", "body": None, "level": "info", "status": "test",
            "time": datetime.now(timezone.utc).isoformat(), "service": {"id": None, "name": name, "url": None}}
    error = await checkhooks.send(clients.get(False), url, body)
    return {"ok": error is None, "error": error}
