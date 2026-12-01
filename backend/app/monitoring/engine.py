"""Verwerkt check-resultaten: opslaan, status bijhouden en meldingen sturen."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import delete_before, ensure_state
from ..deps import event, notify
from ..models import (AppState, AuditLog, CheckHourly, CheckResult, Event, Group, MaintenanceWindow, Metric,
                      Notification, Service, ServiceState, Session, UpdateRun)
from . import rollup
from .checks import Outcome, target_for
from .upgrade import DONE

# Standaard pas na zoveel mislukte checks op rij "down" (vermijdt valse meldingen); per check in te stellen.
DOWN_AFTER = 3
# Faalt het grootste deel van alle checks tegelijk, dan ligt het aan het dashboard zelf (netwerk, DNS van de
# container): één melding in plaats van honderd.
MASS_SHARE = 0.6
MASS_END_SHARE = 0.3
MASS_MIN = 5
MASS_KEY = "massastoring"
# Wat zo kort voor de massastoring apart als down gemeld werd, hoort bij dezelfde golf.
MASS_WAVE = timedelta(minutes=15)
# Hoelang wat bewaard blijft. Met TimescaleDB doet het bewaarbeleid van de hypertables dat (migraties 0025 en 0007,
# tests/test_timescale.py kijkt of het dezelfde getallen zijn); zonder ruimt de worker zelf op (cleanup).
# Losse checks 90 dagen; per uur opgeteld (rollup.py) 400 dagen: genoeg voor de 1j-grafiek en de uptime over een jaar.
KEEP_CHECKS_DAYS = 90
KEEP_HOURLY_DAYS = 400
KEEP_METRICS_DAYS = 180
# Ongelezen meldingen die na een half jaar nog openstaan, leest niemand meer.
KEEP_UNREAD_DAYS = 180
KEEP_UPDATE_RUNS_DAYS = 365


def _fmt_duration(delta: timedelta) -> str:
    minutes = int(delta.total_seconds() // 60)
    if minutes < 60:
        return f"{max(minutes, 1)} min"
    hours, minutes = divmod(minutes, 60)
    if hours < 48:
        return f"{hours} u {minutes} min"
    return f"{hours // 24} dagen"


def _aware(dt: datetime | None) -> datetime | None:
    return dt.replace(tzinfo=timezone.utc) if dt and dt.tzinfo is None else dt


def active(check: dict | None) -> bool:
    """Een check die echt loopt: ingesteld en niet gepauzeerd."""
    return bool(isinstance(check, dict) and check.get("type") and not check.get("paused"))


def down_after(check: dict | None) -> int:
    """Na zoveel mislukte checks op rij down. Een push-check meldt een uitgebleven signaal hoogstens één keer per
    interval: daar is één keer al genoeg (zoals in Kuma)."""
    default = 1 if (check or {}).get("type") == "push" else DOWN_AFTER
    try:
        n = int((check or {}).get("down_after") or default)
    except (TypeError, ValueError):
        n = default
    return min(max(n, 1), 10)


def _remind_every(check: dict | None) -> timedelta | None:
    try:
        hours = int((check or {}).get("remind_hours") or 0)
    except (TypeError, ValueError):
        return None
    return timedelta(hours=hours) if hours > 0 else None


def identity(check: dict | None, url: str | None) -> tuple | None:
    """Wat er gecheckt wordt. Verandert dit, dan hoort de oude status (down, twijfel) niet meer bij de tegel."""
    if not active(check):
        return None
    try:
        target = target_for(check, url)
    except ValueError:
        # Kapot adres (poort buiten bereik, half IPv6-adres): de check zelf meldt dat als fout.
        target = ("ongeldig", url)
    return (check.get("type"), target, check.get("portainer_id"), check.get("env"),
            check.get("container"), check.get("path"))


def silencing(old: dict | None, new: dict | None) -> str | None:
    """Zet deze wijziging een lopende check stil? Dan wat er gebeurt, anders None. (Een nieuwe afhankelijkheid van
    iets dat down of in onderhoud is: zie parent_silencing.)"""
    old, new = old or {}, new or {}
    if active(old) and not active(new):
        return "check gepauzeerd" if new.get("type") else "check verwijderd"
    if old.get("type") and new.get("type") and new.get("notify") == "uit" and old.get("notify") != "uit":
        return "meldingen uitgezet"
    if old.get("type") and new.get("type") and (old.get("notify") or "push") in ("push", "ntfy") and new.get("notify") == "centrum":
        return "meldingen niet meer op je gsm"
    # Leeg = aan (zie _cert_notes).
    if old.get("type") and new.get("type") and new.get("cert_notify") is False and old.get("cert_notify") is not False:
        return "certificaatmeldingen uitgezet"
    return None


async def _silenced_below(db: AsyncSession, service: Service, check: dict | None, why: str, now: datetime,
                          group_id: int | None = None) -> str | None:
    """Een tegel zonder lopende check (geen of gepauzeerd) meldt zelf niets, maar wat eronder hangt wel: onderhoud geldt
    ook voor alles eronder (in_maintenance), en een kind van een ouder die down is, meldt niets. Dan telt wat er (direct
    of verder) onder hangt met een lopende check en nu niet al in onderhoud is; wat al in group_id zit, valt daar toch
    al onder. `why` met die services erbij, anders None."""
    if active(check):
        return why
    rows = (await db.execute(select(Service.id, Service.parent_id))).all()
    children: dict[int, list[int]] = {}
    for sid, parent in rows:
        if parent:
            children.setdefault(parent, []).append(sid)
    names, seen, todo = [], {service.id}, [service.id]
    while todo:
        for c in children.get(todo.pop(), []):
            if c in seen:
                continue
            seen.add(c)
            todo.append(c)
            s = await db.get(Service, c)
            if active(s.check) and s.group_id != group_id and not await in_maintenance(db, s, now):
                names.append(s.name)
    if not names:
        return None
    names.sort()
    return f"{why}, legt {names[0]}" + (f" en {len(names) - 1} andere" if len(names) > 1 else "") + " stil"


async def parent_silencing(db: AsyncSession, service: Service, check: dict | None, parent_id: int | None,
                           now: datetime | None = None) -> str | None:
    """Wordt een lopende check stil doordat hij een nieuwe ouder krijgt die nu in onderhoud of down is? Onderhoud geldt
    ook voor alles eronder (in_maintenance), en een kind van een ouder die down is, meldt niets (_parent_failing). Ook
    zonder eigen check: dan voor wat eronder hangt (_silenced_below). Dan wat er gebeurt, anders None. Met de stand van
    nu: vóór de wijziging aanroepen."""
    if not parent_id or parent_id == service.parent_id:
        return None
    parent = await db.get(Service, parent_id)
    if parent is None:
        return None
    now = now or datetime.now(timezone.utc)
    if await in_maintenance(db, parent, now):
        return await _silenced_below(db, service, check, f"afhankelijk van {parent.name} (in onderhoud)", now)
    if await _failing(db, [parent, *await ancestors(db, parent)]):
        return await _silenced_below(db, service, check, f"afhankelijk van {parent.name} (down)", now)
    return None


async def group_silencing(db: AsyncSession, service: Service, check: dict | None, group_id: int | None,
                          now: datetime | None = None) -> str | None:
    """Wordt een lopende check stil doordat hij naar een groep gaat met gepland onderhoud dat nu loopt of nog komt? Een
    venster voor een groep geldt voor alles wat er op dat moment in zit (planned.targets): wie er vlak voor in gaat,
    is er bij elke keer stil. Ook zonder eigen check: dan voor wat eronder hangt (_silenced_below). Dan wat er gebeurt,
    anders None. Vóór de wijziging aanroepen."""
    from . import planned  # planned importeert deze module zelf
    if not group_id or group_id == service.group_id:
        return None
    now = now or datetime.now(timezone.utc)
    windows = (await db.execute(select(MaintenanceWindow).where(MaintenanceWindow.group_id == group_id,
                                                                MaintenanceWindow.enabled.is_(True)))).scalars().all()
    # Liefst een venster dat nu loopt, anders het eerstvolgende.
    nxt = {w.id: planned.next_run(w, now) for w in windows}
    w = next((w for w in windows if planned.active(w, now)), None) or min(
        (w for w in windows if nxt[w.id]), key=lambda w: nxt[w.id], default=None)
    if w is None:
        return None
    when = " loopt" if planned.active(w, now) else f", volgende keer {planned._local(nxt[w.id]):%d/%m %H:%M}"
    group = await db.get(Group, group_id)
    return await _silenced_below(db, service, check, f"naar groep {group.name if group else group_id} "
                                 f"(gepland onderhoud '{w.name}'{when})", now, group_id)


def restarts(old: dict | None, new: dict | None) -> bool:
    """Begint de check opnieuw (ander type, ander interval, pauze of hervat)? Een push-check rekent dan vanaf nu:
    oude signalen en het oude interval tellen niet meer."""
    def key(c: dict) -> tuple:
        return c.get("type"), c.get("interval"), bool(c.get("paused"))
    return key(old or {}) != key(new or {})


async def reset_state(db: AsyncSession, service_id: int) -> None:
    """Oude status weg: een down-status zonder check zou anders voor altijd blijven staan, en alles wat ervan
    afhangt voor altijd stil houden."""
    await db.execute(delete(ServiceState).where(ServiceState.service_id == service_id))


def notify_mode(service: Service) -> str:
    """Melden, zoals ingesteld op de check: push (hier en op de gsm), ntfy (ook meteen via ntfy), centrum (alleen hier)
    of uit (alleen tijdlijn)."""
    return (service.check or {}).get("notify") or "push"


def alert(db: AsyncSession, service: Service, title: str, body: str | None, level: str,
          data: dict | None = None, key: str | None = None) -> None:
    """Melding voor een service, zoals ingesteld op de check: hier en op de gsm, alleen hier, of alleen tijdlijn.
    Down, nog down en weer bereikbaar gaan over dezelfde storing: op de gsm vervangt de nieuwste de vorige."""
    mode = notify_mode(service)
    if mode == "uit":
        event(db, "storing", title, body, level, service.id, data)
        return
    notify(db, title, body, level=level, source="monitor", service_id=service.id, data=data, push=mode != "centrum",
           key=key or f"svc{service.id}", recovers="err")


async def ancestors(db: AsyncSession, service: Service, limit: int = 6) -> list[Service]:
    """Waar deze service van afhangt, van dichtbij naar ver (bv. CT → node)."""
    out, seen, cur = [], {service.id}, service
    while cur.parent_id and cur.parent_id not in seen and len(out) < limit:
        cur = await db.get(Service, cur.parent_id)
        if cur is None:
            break
        seen.add(cur.id)
        out.append(cur)
    return out


async def in_maintenance(db: AsyncSession, service: Service, now: datetime) -> bool:
    for s in [service, *await ancestors(db, service)]:
        until = _aware(s.maintenance_until)
        if until and until > now:
            return True
    return False


async def dependents_count(db: AsyncSession, service_id: int) -> int:
    """Hoeveel services (direct of verder) van deze service afhangen."""
    rows = (await db.execute(select(Service.id, Service.parent_id))).all()
    children: dict[int, list[int]] = {}
    for sid, parent in rows:
        if parent:
            children.setdefault(parent, []).append(sid)
    seen, todo = set(), [service_id]
    while todo:
        for c in children.get(todo.pop(), []):
            if c not in seen and c != service_id:
                seen.add(c)
                todo.append(c)
    return len(seen)


async def _parent_failing(db: AsyncSession, service: Service) -> Service | None:
    return await _failing(db, await ancestors(db, service))


async def _failing(db: AsyncSession, chain: list[Service]) -> Service | None:
    for a in chain:
        # Een ouder zonder (lopende) check zegt niets, ook al staat er nog een oude status. Een ouder met meldingen
        # uit ook niet: zijn storing komt nergens als melding, dus dan moet het kind zelf melden.
        if not active(a.check) or (a.check or {}).get("notify") == "uit":
            continue
        st = await db.get(ServiceState, a.id)
        if st and (st.status == "down" or st.fail_count > 0):
            return a
    return None


async def failing_share(db: AsyncSession, now: datetime | None = None, wave_from: datetime | None = None
                        ) -> tuple[int, int]:
    """(aantal checks dat nu faalt, aantal lopende checks).

    Wat al apart gemeld is (een pc die meestal uit staat) telt niet mee, en ook niet wat daardoor stil down is (de
    CT's op een node die gemeld is): anders begint een massastoring te snel, en eindigt ze nooit. Wat sinds wave_from
    apart gemeld werd, telt wel mee: dat hoort bij dezelfde golf (snelle checks zijn eerder down dan trage)."""
    now = now or datetime.now(timezone.utc)
    svcs = {sid: (check, parent) for sid, check, parent in
            (await db.execute(select(Service.id, Service.check, Service.parent_id))).all()}
    ids = [sid for sid, (check, _) in svcs.items() if active(check)]
    if not ids:
        return 0, 0
    states = {st.service_id: st for st in (await db.execute(
        select(ServiceState).where(ServiceState.service_id.in_(ids)))).scalars()}
    reported = {sid for sid, st in states.items() if st.status == "down" and not st.quiet}
    known = {sid for sid in reported if not (wave_from and (_aware(states[sid].since) or now) > wave_from)}
    explained = set(known)
    for sid, st in states.items():
        if st.status != "down" or not st.quiet:
            continue
        seen, p = {sid}, svcs[sid][1]
        while p and p not in seen and p in svcs:
            # Ook een node uit de golf zelf: zijn CT's zijn stil omdat hij down is, niet door de massastoring.
            if p in reported:
                explained.add(sid)
                break
            seen.add(p)
            p = svcs[p][1]
    failing = sum(1 for sid, st in states.items() if st.fail_count > 0 and sid not in explained)
    return failing, len(ids) - len(explained)


async def in_mass_outage(db: AsyncSession) -> bool:
    st = await db.get(AppState, MASS_KEY)
    return bool(st and (st.value or {}).get("since"))


async def _mass_start(db: AsyncSession, now: datetime) -> bool:
    """Faalt nu het grootste deel van de checks? Dan één melding en geen aparte per service."""
    if await in_mass_outage(db):
        return True
    failing, total = await failing_share(db, now, now - MASS_WAVE)
    if total < MASS_MIN or failing < MASS_SHARE * total:
        return False
    await ensure_state(db, MASS_KEY, {})
    # Vergrendeld opnieuw lezen: checks die in dezelfde ronde falen, komen hier tegelijk. Maar één stuurt de melding.
    st = (await db.execute(select(AppState).where(AppState.key == MASS_KEY).with_for_update()
                           .execution_options(populate_existing=True))).scalar_one()
    if (st.value or {}).get("since"):
        return True
    st.value = {"since": now.isoformat(), "failing": failing, "total": total}
    notify(db, "Het dashboard bereikt bijna niets",
           f"{failing} van de {total} checks mislukken tegelijk. Meestal ligt het aan het netwerk of de DNS van de "
           "container van het dashboard, of is er een node of switch uitgevallen. Zolang dit duurt, komt er geen "
           "melding per service; wat daarna nog down is, meldt het apart.",
           level="err", source="homepage")
    return True


async def mass_check(db: AsyncSession, now: datetime | None = None) -> None:
    """Elke minuut (worker): is de massastoring voorbij?

    Geteld zoals bij het begin, met dezelfde golf: anders is ze een minuut later al voorbij (wat de golf startte,
    telt dan niet meer mee) en begint ze bij de volgende down opnieuw. Wat van die golf een kwartier later nog altijd
    down is, is apart gemeld: dat houdt ze niet open, als de rest weer werkt."""
    now = now or datetime.now(timezone.utc)
    st = await db.get(AppState, MASS_KEY)
    if not st or not (st.value or {}).get("since"):
        return
    since = _aware(datetime.fromisoformat(st.value["since"]))
    failing, total = await failing_share(db, now, since - MASS_WAVE)
    over = total < MASS_MIN or failing < MASS_END_SHARE * total
    if not over and now - since > MASS_WAVE:
        # Zoals een nieuwe massastoring nu zou tellen: zo begint er meteen erna ook geen nieuwe.
        failing, total = await failing_share(db, now, now - MASS_WAVE)
        over = not failing or failing < MASS_END_SHARE * total
    if over:
        st.value = {}
        event(db, "gezondheid", f"Het dashboard bereikt weer bijna alles na {_fmt_duration(now - since)}", level="ok")


def cert_days(check: dict | None) -> int:
    """Ronde 26 nr. 3: vanaf hoeveel dagen voor het verloopt het certificaat oranje wordt (standaard 14)."""
    v = (check or {}).get("cert_days")
    return v if isinstance(v, int) and v > 3 else 14


def _cert_notes(db: AsyncSession, service: Service, state: ServiceState, expires: datetime, now: datetime) -> None:
    state.cert_expires_at = expires
    days = (expires - now).total_seconds() / 86400
    warn = cert_days(service.check)
    if days > warn:
        state.cert_notified = 0  # vernieuwd
        return
    threshold = 3 if days <= 3 else warn
    if state.cert_notified and state.cert_notified <= threshold:
        return
    state.cert_notified = threshold
    if (service.check or {}).get("cert_notify") is False:
        return
    when = "verlopen" if days < 0 else f"vervalt over {max(0, int(days))} dagen"
    alert(db, service, f"Certificaat van {service.name} {when}", f"Geldig tot {expires:%d/%m/%Y %H:%M} UTC.",
          "err" if threshold == 3 else "warn", key=f"cert{service.id}")


async def _still_down(db: AsyncSession, service: Service, state: ServiceState, outcome: Outcome,
                      now: datetime) -> None:
    since = _aware(state.since)
    if state.quiet:
        # Stil gebleven omdat een ouder (of alles) down was. Is dat voorbij en deze nog niet, dan nu wel melden.
        if await _parent_failing(db, service) is None and not await in_mass_outage(db):
            state.quiet = False
            state.reminded_at = now
            alert(db, service, f"{service.name} is nog down",
                  f"Waar het van afhing is weer in orde, deze service niet. {outcome.error or ''}".strip(), "err",
                  {"down": True})
        return
    every = _remind_every(service.check)
    if every and now - (_aware(state.reminded_at) or since) >= every:
        state.reminded_at = now
        alert(db, service, f"{service.name} is nog altijd down",
              f"Al {_fmt_duration(now - since)}. {outcome.error or ''}".strip(), "err", {"down": True, "reminder": True})


async def record(db: AsyncSession, service: Service, outcome: Outcome, now: datetime | None = None) -> ServiceState:
    now = now or datetime.now(timezone.utc)
    maint = await in_maintenance(db, service, now)
    error = outcome.error[:300] if outcome.error else outcome.error
    db.add(CheckResult(service_id=service.id, ts=now, ok=outcome.ok, latency_ms=outcome.latency_ms,
                       status_code=outcome.status_code, error=error, maintenance=maint))
    state = await db.get(ServiceState, service.id)
    if state is None:
        state = ServiceState(service_id=service.id, status="unknown", since=now, fail_count=0, quiet=False,
                             cert_notified=0)
        db.add(state)
    state.last_check = now
    state.latency_ms = outcome.latency_ms
    state.stale = False
    if outcome.status_code is not None:
        state.redirected_to = (outcome.redirected_to or "")[:255] or None
    state.note = (outcome.note or "")[:120] or None
    if outcome.cert_expires:
        _cert_notes(db, service, state, outcome.cert_expires, now)
    if maint:
        # Onderhoud: niets beslissen en niets melden. Na het onderhoud telt het gewoon weer.
        state.last_error = error
        return state
    since = _aware(state.since)

    if outcome.ok:
        state.fail_count = 0
        state.last_error = None
        if state.status != "up":
            if state.status == "down" and not state.quiet:
                alert(db, service, f"{service.name} is weer bereikbaar", f"Was {_fmt_duration(now - since)} down.",
                      "ok", {"down_s": int((now - since).total_seconds()), "down_at": since.isoformat()})
            state.status, state.since, state.quiet, state.reminded_at = "up", now, False, None
    else:
        state.fail_count += 1
        state.last_error = error
        if state.status == "down":
            await _still_down(db, service, state, outcome, now)
        elif state.fail_count >= down_after(service.check):
            cause = await _parent_failing(db, service)
            state.quiet = cause is not None or await _mass_start(db, now)
            if not state.quiet:
                affected = await dependents_count(db, service.id)
                body = outcome.error or ""
                if affected:
                    body = f"{body}\n{affected} services hangen hiervan af.".strip()
                alert(db, service, f"{service.name} is down" + (f" ({affected} services getroffen)" if affected else ""),
                      body, "err", {"down": True})
            state.status, state.since, state.reminded_at = "down", now, None
    return state


async def cleanup(db: AsyncSession) -> None:
    """Zonder TimescaleDB: oude checks, uurtotalen en metingen opruimen."""
    now = datetime.now(timezone.utc)
    # In stukjes met een commit ertussen: na een lange stilstand blijft elke DELETE onder de statement_timeout.
    # Een losse check pas weg als zijn uur in de uurtotalen zit en niet meer opnieuw opgeteld wordt: anders krijgt
    # de jaargrafiek een gat (de worker stond lang stil, of de uurtotalen lukken niet). Nog nooit opgeteld: niets weg.
    until = await rollup.watermark(db)
    if until is not None:
        cutoff = min(now - timedelta(days=KEEP_CHECKS_DAYS), until - rollup.REDO)
        await delete_before(db, CheckResult.ts, cutoff, timedelta(hours=6))
    await delete_before(db, CheckHourly.hour, now - timedelta(days=KEEP_HOURLY_DAYS), timedelta(days=30))
    await delete_before(db, Metric.ts, now - timedelta(days=KEEP_METRICS_DAYS), timedelta(days=1))


async def housekeeping(db: AsyncSession) -> None:
    """Verlopen sessies, oude auditlog, oude tijdlijn, oude meldingen en oude update-runs opruimen."""
    now = datetime.now(timezone.utc)
    await db.execute(delete(Session).where(Session.expires_at < now))
    from ..routers.auth import audit_keep_days
    await db.execute(delete(AuditLog).where(AuditLog.ts < now - timedelta(days=await audit_keep_days(db))))
    await db.execute(delete(Event).where(Event.ts < now - timedelta(days=365)))
    await db.execute(delete(Notification).where(Notification.read_at.is_not(None),
                                                Notification.ts < now - timedelta(days=30)))
    await db.execute(delete(Notification).where(Notification.read_at.is_(None),
                                                Notification.ts < now - timedelta(days=KEEP_UNREAD_DAYS)))
    from . import meldingen
    await meldingen.tidy(db, now)
    # Alleen afgeronde runs: een run die (nog) loopt blijft staan, hoe oud ook.
    await db.execute(delete(UpdateRun).where(UpdateRun.status.in_(DONE),
                                             UpdateRun.created_at < now - timedelta(days=KEEP_UPDATE_RUNS_DAYS)))
