"""Aandacht (knop ! in de titelbalk): alles wat nu je aandacht vraagt, op één plek en gesorteerd op ernst.

Leest alleen wat de worker al bijhoudt, geen trage API's, zodat het venster meteen opent. Elk punt zegt welk venster
het oplost (fix); de frontend maakt er een knop van. "Negeren" verbergt een punt tot het verandert (sig) of weg is.
"""

import hashlib
import logging
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from . import nieuweservice as ns
from .health import domains as dom, scan as hw, security, selfcheck as sc, snapshots as snap
from .integrations import REGISTRY
from .integrations.zabbix import RED_FROM
from .models import AppState, CronJob, Device, MaintenanceWindow, Service, ServiceState, UpdateRun, User
from .monitoring import (cluster, coverage, devices, exposure as expo, noodplan, planned, restoretest, rollup,
                         tokens as tok, updates as upd, zabbix as zbx)
from .monitoring import buitencheck as bc
from .monitoring.engine import KEEP_CHECKS_DAYS, MASS_KEY, active
from .syslog import server as rxs

ACK_KEY = "attention_ack"
RANK = {"err": 0, "warn": 1, "info": 2}
# Bij gelijke ernst: wat het meeste stuk kan maken eerst.
AREAS = ("services", "checks", "back-ups", "cluster", "hardware", "opslag", "netwerk", "homepage", "zabbix", "cron", "updates",
         "certificaten", "domeinen", "integraties", "cloud", "publiek", "beveiliging", "apparaten", "snapshots", "onderhoud")
CERT_DAYS = 14
MAX_PER_AREA = 8
UPDATE_RUN_DAYS = 7
# Onderhoud met de hand (niet gepland) dat nog zo lang loopt, of voor zoveel services tegelijk: opvallen in "!".
# Onderhoud zet de meldingen en zelfherstel uit, ook van alles wat ervan afhangt.
MAINT_LONG = timedelta(hours=24)
MAINT_MANY = 10
PBS_KINDS = {"task": "laatste back-up mislukt", "verify": "verify mislukt", "late": "geen back-up in meer dan 26 uur"}
RUN_BAD = {"fout": "mislukt", "services_down": "zette services down", "terugdraaien_mislukt": "terugdraaien mislukt"}


def _aware(dt: datetime | None) -> datetime | None:
    return dt.replace(tzinfo=dt.tzinfo or timezone.utc) if dt else None


def _days(n: int) -> str:
    return f"{n} dag{'en' if n != 1 else ''}"


def ago(delta: timedelta) -> str:
    m = int(delta.total_seconds() // 60)
    if m < 60:
        return f"{max(m, 1)} min"
    if m < 48 * 60:
        return f"{m // 60} uur"
    return _days(m // 1440)


def item(key: str, level: str, area: str, title: str, text: str = "", fix: dict | None = None, sig=None,
         since: datetime | str | None = None) -> dict:
    """sig: wat er moet veranderen voor een genegeerd punt terugkomt (standaard de titel)."""
    raw = f"{level}|{title if sig is None else sig}"
    return {"key": key, "level": level, "area": area, "title": title, "text": text, "fix": fix,
            "sig": hashlib.sha1(raw.encode(), usedforsecurity=False).hexdigest()[:12],
            "since": since.isoformat() if isinstance(since, datetime) else since}


async def _state(db: AsyncSession, key: str) -> dict:
    st = await db.get(AppState, key)
    return dict(st.value or {}) if st else {}


def _cap(items: list[dict], area: str, title: str, fix: dict | None, key: str | None = None) -> list[dict]:
    """Heel veel punten van één soort: de eerste tonen en de rest samenvatten."""
    if len(items) <= MAX_PER_AREA:
        return items
    rest = items[MAX_PER_AREA - 1:]
    level = min((i["level"] for i in rest), key=RANK.__getitem__)
    names = ", ".join(i["title"] for i in rest[:4]) + (" …" if len(rest) > 4 else "")
    return items[:MAX_PER_AREA - 1] + [item(f"{key or area}:meer", level, area, title.format(n=len(rest)), names, fix,
                                            sig=len(rest))]


async def services(db: AsyncSession, now: datetime, ctx: dict) -> list[dict]:
    """Services die down zijn (niet in onderhoud), gegroepeerd onder de verste ouder die ook down is. Ook checks die
    niet meer lopen, en (ter info) gepauzeerde checks, zodat je die niet vergeet."""
    svcs = {s.id: s for s in (await db.execute(select(Service))).scalars()}
    states = {s.service_id: s for s in (await db.execute(select(ServiceState))).scalars()
              if s.service_id in svcs and active(svcs[s.service_id].check)}
    ctx["names"] = {i: s.name for i, s in svcs.items()}
    ctx["integrated"] = {i for i, s in svcs.items() if s.type in REGISTRY or s.api_id}

    def chain(sid: int):
        seen, p = {sid}, svcs[sid].parent_id
        while p and p not in seen and p in svcs:
            seen.add(p)
            yield p
            p = svcs[p].parent_id

    def maint(sid: int) -> bool:
        return any((_aware(svcs[x].maintenance_until) or now) > now for x in [sid, *chain(sid)])

    down = {sid for sid, st in states.items() if st.status == "down" and not maint(sid)}
    ctx["down"] = down
    under: dict[int, list[str]] = {}
    roots = []
    for sid in sorted(down, key=lambda i: svcs[i].name.lower()):
        cause = None
        for a in chain(sid):
            if a in down:
                cause = a
        if cause:
            under.setdefault(cause, []).append(svcs[sid].name)
        else:
            roots.append(sid)
    out = []
    for sid in roots:
        st = states[sid]
        since = _aware(st.since)
        text = f"{st.last_error or 'reageert niet'} · al {ago(now - since)}"
        kids = under.get(sid, [])
        if kids:
            text += f". Ook down: {', '.join(kids[:5])}" + (f" en {len(kids) - 5} meer" if len(kids) > 5 else "")
        out.append(item(f"down:{sid}", "err", "services", f"{svcs[sid].name} is down", text,
                        {"window": "detail", "service_id": sid}, sig=f"down:{since.isoformat()}", since=since))
    stale = [item(f"stale:{sid}", "warn", "checks", f"De check van {svcs[sid].name} loopt niet meer",
                  "Er kwam geen resultaat meer binnen; de tegel staat op grijs. Kijk in hw naar de worker of op de "
                  "container: journalctl -u homepage-worker -n 50", {"window": "detail", "service_id": sid},
                  sig=f"stale:{_aware(st.last_check).isoformat() if st.last_check else ''}",
                  since=_aware(st.last_check))
             for sid, st in sorted(states.items(), key=lambda x: svcs[x[0]].name.lower())
             if st.stale and not maint(sid)]
    paused = [item(f"paused:{i}", "info", "checks", f"Check van {s.name} staat gepauzeerd",
                   "Zolang hij gepauzeerd is, merkt het dashboard niet als dit uitvalt.",
                   {"window": "detail", "service_id": i})
              for i, s in sorted(svcs.items(), key=lambda x: x[1].name.lower())
              if (s.check or {}).get("type") and (s.check or {}).get("paused")]
    certs = []
    for sid, st in states.items():
        exp = _aware(st.cert_expires_at)
        if not exp or maint(sid) or sid in down or svcs[sid].check.get("cert_notify") is False:
            continue
        days = (exp - now).total_seconds() / 86400
        if days > (svcs[sid].check.get("cert_days") or CERT_DAYS):
            continue
        level = "err" if days <= 3 else "warn"
        when = "is verlopen" if days < 0 else f"verloopt over {_days(int(days))}" if days >= 1 else "verloopt vandaag"
        certs.append(item(f"cert:{sid}", level, "certificaten", f"Certificaat van {svcs[sid].name} {when}",
                          f"Geldig tot {exp.astimezone().strftime('%d/%m/%Y %H:%M')}. NPM vernieuwt normaal 30 dagen op "
                          "voorhand: kijk in NPM waarom dat niet lukte.", {"window": "detail", "service_id": sid},
                          sig=level))
    return (_cap(out, "services", "Nog {n} services down", None)
            + _cap(stale, "checks", "Nog {n} checks lopen niet", None, key="stale")
            + _cap(paused, "checks", "Nog {n} checks gepauzeerd", None, key="paused") + certs)


async def cron_jobs(db: AsyncSession, now: datetime, ctx: dict) -> list[dict]:
    rows = (await db.execute(select(CronJob).where(
        CronJob.removed_at.is_(None), CronJob.system.is_(False), CronJob.muted.is_(False),
        CronJob.last_status.in_(("fout", "gemist"))).order_by(CronJob.last_status, CronJob.target_name))).scalars()
    out = []
    for j in rows:
        last = _aware(j.last_run_at)
        if j.last_status == "fout":
            text = f"Exitcode {j.last_exit}" if j.last_exit is not None else "Mislukt"
            text += f", {ago(now - last)} geleden" if last else ""
        else:
            text = "Liep niet op het geplande moment" + (f"; laatst {ago(now - last)} geleden" if last else "")
        out.append(item(f"cron:{j.id}", "err" if j.last_status == "fout" else "warn", "cron",
                        f"{j.alias or j.name} op {j.target_name}: {'mislukt' if j.last_status == 'fout' else 'niet gelopen'}",
                        text, {"window": "cron", "job": j.id}, sig=f"{j.last_status}:{last}", since=last))
    return _cap(out, "cron", "Nog {n} cronjobs met een probleem", {"window": "cron", "filter": "probleem"})


async def backups(db: AsyncSession, now: datetime, ctx: dict) -> list[dict]:
    out = []
    for svc in (await db.execute(select(Service).where(Service.type == "proxmoxbackupserver"))).scalars():
        st = await _state(db, f"pbs_problems:{svc.id}")
        probs = st.get("items") or {}
        for k in st.get("keys") or []:
            if k not in probs:  # oudere stand zonder teksten
                store, _, rest = k.partition(":")
                group, _, kind = rest.rpartition(":")
                probs[k] = f"{store}:{group}: {PBS_KINDS.get(kind, kind)}"
        if not probs:
            continue
        bad = any(not k.endswith(":late") for k in probs)
        lines = [probs[k] for k in sorted(probs)]
        out.append(item(f"pbs:{svc.id}", "err" if bad else "warn", "back-ups",
                        f"{svc.name}: {len(lines)} back-up{'s' if len(lines) != 1 else ''} met een probleem",
                        "; ".join(lines[:4]) + (f" en {len(lines) - 4} meer" if len(lines) > 4 else ""),
                        {"window": "detail", "service_id": svc.id}, sig=",".join(sorted(probs))))
    rt = await _state(db, restoretest.STATE_KEY)
    last = (rt.get("history") or [None])[0]
    # Het moment van die test zelf: last_at schuift ook op bij een proef en bij het aanzetten.
    at = (last or {}).get("at") or rt.get("last_at")
    if last and not last.get("ok"):
        what = f"{last.get('name') or 'CT'} ({last.get('source_vmid') or '?'})"
        out.append(item("restoretest", "err", "back-ups", f"Hersteltest mislukt: {what}",
                        f"Bij {last.get('step')}: {last.get('error')}", {"window": "restoretest"}, sig=at, since=at))
    if last and last.get("cleanup_error"):
        out.append(item("restoretest:opruimen", "warn", "back-ups", f"Test-CT {last.get('vmid')} niet opgeruimd",
                        f"{last['cleanup_error']}. Verwijder hem zelf in Proxmox.", {"window": "restoretest"},
                        sig=at))
    return out + await backup_coverage(db)


async def noodplan_items(db: AsyncSession, now: datetime, ctx: dict) -> list[dict]:
    """Eén punt als het noodplan te oud is, een deel al twee weken uit een oud noodplan komt, of de maskering iets
    moest vervangen. Nog nooit gemaakt: dat zegt de checklist. Een bron die alleen deze week niet lukte: dat meldt de
    cluster of de PBS al."""
    v = await _state(db, noodplan.STATE_KEY)
    if not v.get("at"):
        return []
    probs = noodplan.problems(v, now)
    if not probs:
        return []
    return [item("noodplan", "warn", "back-ups", "Noodplan verouderd of onvolledig",
                 "; ".join(t for _, t in probs) + ". Infrastructuur → Noodplan → nu bijwerken.",
                 {"window": "noodplan"}, sig=",".join(k for k, _ in probs))]


async def self_in_pbs(db: AsyncSession) -> bool:
    """Staat de container van het dashboard zelf (op hostnaam) op minstens één PBS? Uit de back-updekking."""
    from .monitoring.upgrade import me

    host = me().hostname
    if not host:
        return False
    for c in (await _state(db, coverage.STATE_KEY)).get("clusters") or []:
        for r in c.get("rows") or []:
            if str(r.get("name") or "").split(".")[0].lower() == host and int(r.get("pbs_count") or 0) >= 1:
                return True
    return False


async def backup_coverage(db: AsyncSession) -> list[dict]:
    """Per VM/CT met een echt probleem een punt; wie in geen enkele back-upjob zit, en wie maar op één PBS staat,
    elk samen in één punt (na een verse installatie waren dat er tientallen)."""
    out, single, nojob = [], [], []
    fix = {"window": "health", "tab": "backups"}
    for c in (await _state(db, coverage.STATE_KEY)).get("clusters") or []:
        for r in c["rows"]:
            if r["level"] == "ok":
                continue
            if r["level"] == "warn" and r["pbs_count"] == 1 and r["jobs"]:
                single.append(r)
                continue
            if not r["jobs"]:
                nojob.append(r)
                continue
            what = f"{r['name']} ({r['type'].upper()} {r['vmid']})"
            out.append(item(f"cov:{r['vmid']}", r["level"], "back-ups", f"{what} {r['why']}",
                            "Staat uit, daarom niet rood." if r["stopped"] and r["level"] == "warn" else "", fix,
                            sig=r["why"]))
    if nojob:
        level = "err" if any(r["level"] == "err" for r in nojob) else "warn"
        kinds = {"ct": "CT", "vm": "VM"}
        count: dict[str, int] = {}
        for r in nojob:
            k = kinds.get(str(r["type"]).lower(), str(r["type"]).upper())
            count[k] = count.get(k, 0) + 1
        what = " en ".join(f"{n} {k}" + ("'s" if n != 1 else "") for k, n in sorted(count.items()))
        names = ", ".join(r["name"] for r in nojob[:6]) + (" …" if len(nojob) > 6 else "")
        out.append(item("cov:nojob", level, "back-ups", f"{what} zonder back-up", f"In geen enkele back-upjob: {names}.",
                        fix, sig=str(len(nojob))))
    if single:
        where = sorted({r["copies"][0]["pbs"] for r in single})
        what = "VM/CT's" if len(single) != 1 else "VM/CT"
        out.append(item("cov:single", "warn", "back-ups", f"{len(single)} {what} maar op één PBS",
                        f"Alleen op {', '.join(where)}. Een sync tussen je twee PBS'en zet ze in één keer dubbel.", fix,
                        sig=str(len(single))))
    return out


async def updates(db: AsyncSession, now: datetime, ctx: dict) -> list[dict]:
    out = []
    u = await _state(db, upd.KEY)
    targets = [t for t in u.get("targets") or [] if not t.get("error")]
    sec = [t for t in targets if t.get("security")]
    total = sum(t.get("count") or 0 for t in targets)
    if sec:
        n = sum(t["security"] for t in sec)
        out.append(item("updates", "warn", "updates", f"{n} beveiligingsupdate{'s' if n != 1 else ''} op "
                        f"{len(sec)} machine{'s' if len(sec) != 1 else ''}",
                        ", ".join(f"{t['name']} ({t['security']})" for t in sec[:6]) + (" …" if len(sec) > 6 else ""),
                        {"window": "updates"}, sig="security"))
    elif total:
        busy = [t for t in targets if t.get("count")]
        out.append(item("updates", "info", "updates", f"{total} update{'s' if total != 1 else ''} op "
                        f"{len(busy)} machine{'s' if len(busy) != 1 else ''}",
                        ", ".join(f"{t['name']} ({t['count']})" for t in busy[:6]) + (" …" if len(busy) > 6 else ""),
                        {"window": "updates"}, sig="updates"))
    runs = (await db.execute(select(UpdateRun).where(UpdateRun.created_at >= now - timedelta(days=UPDATE_RUN_DAYS))
                             .order_by(UpdateRun.created_at.desc()))).scalars()
    latest: dict[str, UpdateRun] = {}
    for r in runs:
        latest.setdefault(r.target, r)
    for r in latest.values():
        if r.status in RUN_BAD:
            out.append(item(f"update:{r.target}", "err", "updates", f"Update op {r.target_name} {RUN_BAD[r.status]}",
                            (r.error or "").strip().splitlines()[-1][:200] if r.error else "Bekijk de uitvoer in apt.",
                            {"window": "updates"}, sig=r.id, since=_aware(r.finished_at or r.created_at)))
        elif r.status == "ok" and r.reboot_needed:
            out.append(item(f"reboot:{r.target}", "info", "updates", f"{r.target_name} moet herstarten",
                            "Na de laatste updates (bv. een nieuwe kernel).", {"window": "updates"}, sig=r.id))
    return out


async def hardware(db: AsyncSession, now: datetime, ctx: dict) -> list[dict]:
    cfg = await hw.settings(db)
    out = []
    fix = {"window": "health", "tab": "schijven"}
    for h in (await _state(db, hw.STATE_KEY)).get("hosts") or []:
        name = h.get("name") or "?"
        if h.get("error"):
            out.append(item(f"hw:{h.get('key')}", "warn", "hardware", f"Hardwarecheck van {name} lukt niet",
                            str(h["error"]), fix, sig=h["error"]))
            continue
        for d in h.get("disks") or []:
            if d.get("level") in ("warn", "err"):
                why = ", ".join(d.get("why") or [])
                out.append(item(f"disk:{h.get('key')}:{d.get('dev')}", d["level"], "hardware",
                                f"{name}: schijf {d.get('model') or d.get('dev')}", why, fix, sig=why))
        for p in h.get("pools") or []:
            if p.get("level") in ("warn", "err"):
                why = ", ".join(p.get("why") or [])
                out.append(item(f"pool:{h.get('key')}:{p.get('name')}", p["level"], "hardware",
                                f"{name}: ZFS-pool {p.get('name')}", why, fix, sig=why))
        if (h.get("throttle") or {}).get("now"):
            out.append(item(f"throttle:{h.get('key')}", "warn", "hardware", f"{name} wordt afgeremd",
                            ", ".join(h["throttle"]["now"]), {"window": "health", "tab": "temperatuur"}))
        if h.get("cpu_temp") is not None and h["cpu_temp"] >= cfg["cpu_warn"]:
            out.append(item(f"hot:{h.get('key')}", "warn", "hardware", f"{name}: CPU {h['cpu_temp']:.0f} °C",
                            f"Boven je grens van {cfg['cpu_warn']} °C.", {"window": "health", "tab": "temperatuur"},
                            sig="hot"))
    old = [s for s in (await _state(db, snap.STATE_KEY)).get("items") or [] if (s.get("age_days") or 0) >= cfg["snapshot_days"]]
    if old:
        out.append(item("snapshots", "info", "snapshots", f"{len(old)} snapshot{'s' if len(old) != 1 else ''} ouder dan "
                        f"{_days(cfg['snapshot_days'])}",
                        ", ".join(f"{s.get('vmid')}/{s.get('name')} ({int(s['age_days'])} d)" for s in old[:4])
                        + (" …" if len(old) > 4 else ""), {"window": "health", "tab": "snapshots"}, sig=len(old)))
    for d in (await _state(db, dom.STATE_KEY)).get("items") or []:
        dl = d.get("days_left")
        if dl is None or dl > 30:
            continue
        level = "err" if dl <= 7 else "warn"
        out.append(item(f"domain:{d['name']}", level, "domeinen",
                        f"Domein {d['name']} {'is verlopen' if dl < 0 else f'verloopt over {_days(dl)}'}",
                        f"Vervaldatum {d.get('expires')}" + (f" bij {d['registrar']}" if d.get("registrar") else ""),
                        {"window": "health", "tab": "domeinen"}, sig=level))
    return _cap(out, "hardware", "Nog {n} hardwarepunten", fix)


def _n(n: int) -> str:
    """1234 → 1.234"""
    return f"{n:,}".replace(",", ".")


LOSS_WHY = {
    rxs.FULL: f"De database was onbereikbaar en de wachtrij van de syslog-ontvanger ({_n(rxs.QUEUE_MAX)} regels) zat "
              "vol: nieuwe regels van apparaten die via UDP sturen (router, switch, NAS) vielen weg. Machines die via "
              "TCP sturen (rsyslog uitgerold vanuit het dashboard) houden hun regels dan zelf vast.",
    rxs.REJECTED: "De database weigerde ze (of ze waren onleesbaar); waarom staat in de logregels van de "
                  "syslog-ontvanger (diagnose).",
    rxs.STOPPED: "Bij het stoppen van de syslog-ontvanger (herstart of update) raakte de wachtrij niet op tijd leeg: "
                 "de database was onbereikbaar of traag.",
}


def syslog_items(rx: dict | None, fix: dict) -> list[dict]:
    """De syslog-ontvanger: draait hij, en raakten er logregels niet in de database? Oranje en zonder push: de
    logregels zelf zijn geen storing, en een herstart van PostgreSQL 's nachts is geen reden om iemand te wekken."""
    if rx is None:
        return []
    out = []
    if not rx["ok"]:
        out.append(item("syslog", "warn", "homepage", "De syslog-ontvanger draait niet",
                        f"{rx['why'][:1].upper()}{rx['why'][1:]}. Zonder ontvanger komen er geen logregels binnen en "
                        "werken de meldingsregels niet. Draait hij wel, dan kan hij misschien niet in de database "
                        "schrijven (schijf vol?). In de container: systemctl status homepage-syslog.", fix))
    loss = rx.get("loss")
    if loss:
        n = loss["n"]
        # Bij een volle wachtrij of een te trage stop was de database de oorzaak.
        err = (rx.get("last_error") or {}).get("error") if loss.get("why") in (rxs.FULL, rxs.STOPPED) else None
        out.append(item("syslog:verlies", "warn", "homepage", f"{_n(n)} logregel{'s' if n != 1 else ''} niet bewaard",
                        LOSS_WHY.get(loss.get("why"), "") + (f" Laatste fout van de database: {err}" if err else ""),
                        fix, sig=loss["since"], since=loss["since"]))
    return out


async def homepage(db: AsyncSession, now: datetime, ctx: dict) -> list[dict]:
    fix = {"window": "health", "tab": "homepage"}
    out = []
    worker = sc.worker_status(await _state(db, sc.HEARTBEAT_KEY), now)
    if not worker["ok"]:
        out.append(item("worker", "err", "homepage", "De worker van het dashboard draait niet",
                        f"Zonder worker geen checks, meldingen of back-ups: {worker['why']}. "
                        "In de container: systemctl status homepage-worker.", fix))
    hourly = await rollup.lag(db, now)
    # Nieuwe code gebouwd, maar API of worker niet herstart (codeversie.py): nieuwe knoppen geven 404 en fixes in de
    # backend werken nog niet.
    from . import codeversie as cv
    old = [n for n, stale in (("API", cv.api_stale()),
                              ("worker", cv.worker_stale(await _state(db, sc.HEARTBEAT_KEY)))) if stale]
    if old:
        out.append(item("herstart", "err", "homepage", f"Nieuwe versie gebouwd, maar de {' en de '.join(old)} draait nog de oude",
                        "Herstart ze op elke node (de VIP-houder als laatste): systemctl restart homepage-api "
                        "homepage-worker, of cf-homepage-api cf-homepage-worker op een ClusterForge-node.", fix,
                        sig="|".join(old)))
    # Draait de worker niet, dan zegt het punt hierboven al genoeg.
    if hourly["late"] and worker["ok"]:
        behind = timedelta(hours=hourly["behind_h"])
        left = KEEP_CHECKS_DAYS - behind.days
        loss = (f"Blijft dit zo, dan verdwijnen over {_days(left)} de eerste checks voor goed en krijgt de "
                "jaargrafiek een gat." if left > 0 else "Er verdwijnen nu al checks voor goed: de jaargrafiek krijgt "
                "een gat.")
        out.append(item("uurtotalen", "warn", "homepage",
                        f"De worker telt de checks al {ago(behind)} niet meer per uur op" if hourly["until"]
                        else "De worker telt de checks niet per uur op",
                        "De grafiek en de uptime over 7 dagen tot een jaar en het weekrapport halen die uren nu uit "
                        f"de losse checks. Met TimescaleDB worden losse checks na {KEEP_CHECKS_DAYS} dagen gewist, ook "
                        f"als ze nog niet opgeteld zijn. {loss} Zonder TimescaleDB wacht het opruimen, maar groeit de "
                        "database. In de container: journalctl -u homepage-worker | grep uurtotalen.", fix,
                        # Negeren geldt een week; daarna (of als het weer even lukte) komt het terug.
                        sig=f"{hourly['until']}|{behind.days // 7}"))
    out.extend(syslog_items(sc.syslog_status(await _state(db, rxs.STATE_KEY), now), fix))
    mass = await _state(db, MASS_KEY)
    if mass.get("since"):
        since = _aware(datetime.fromisoformat(mass["since"]))
        out.append(item("massastoring", "err", "homepage", "Het dashboard bereikt bijna niets",
                        f"Begon met {mass.get('failing')} van de {mass.get('total')} checks tegelijk mislukt, "
                        f"{ago(now - since)} geleden. Zolang dit duurt, komt er geen melding per service. Het stopt "
                        "vanzelf als minder dan 30% van de checks nog faalt.", {"window": "health", "tab": "homepage"},
                        sig=mass["since"], since=since))
    s = await _state(db, sc.STATE_KEY)
    if s.get("stale"):
        out.append(item("selfbackup", "err", "homepage", "Geen recente back-up van het dashboard",
                        "De nachtelijke kopie van de database ontbreekt.", fix))
    if (s.get("verified") or {}).get("ok") is False:
        out.append(item("selfverify", "err", "homepage", "De laatste back-up van het dashboard is onleesbaar",
                        str((s.get("verified") or {}).get("why") or ""), fix))
    out += _restore(s.get("restore") or {}, now, fix)
    off = s.get("offsite") or {}
    if off.get("enabled") and off.get("error"):
        out.append(item("offsite", "err", "homepage", "Kopie buiten de container mislukt", str(off["error"]), fix,
                        sig=off["error"]))
    if off.get("enabled") and off.get("key_stale"):
        out.append(item("offsite-sleutel", "err", "homepage", "De sleutel in de kopie buiten de container is verouderd",
                        sc.KEY_STALE, fix))
    if not (await hw.settings(db)).get("offsite") and not await self_in_pbs(db):
        # Geen kopie buiten de container en de container zelf staat op geen enkele PBS: één zin en de knop. Oranje
        # als er ook nergens een kopie van secret.key is (dan zijn de geheimen in elke back-up onleesbaar).
        level = "info" if (await security.check_secret_key(db))["level"] == "ok" else "warn"
        out.append(item("offsite-voorstel", level, "homepage", "Back-up van het dashboard staat alleen in de container",
                        "Zet een kopie op je NAS, PBS-opslag of USB-schijf: anders is ze mee weg met de container."
                        + (" Bewaar ook secret.key ergens anders." if level == "warn" else ""),
                        {"window": "health", "tab": "homepage", "label": "kopie instellen"}, sig=level))
    conns = s.get("connections") or {}
    if conns.get("level"):
        out.append(item("db-verbindingen", conns["level"], "homepage", "PostgreSQL laat te weinig verbindingen toe",
                        str(conns.get("why") or ""), fix, sig=f"{conns.get('max')}|{conns.get('need')}"))
    disk = sc.disk_alert(s)
    if disk:
        pct = max((d.get("pct") or 0 for d in s.get("disks") or []), default=0)
        out.append(item("selfdisk", disk, "homepage", f"De schijf van de container is {pct:.0f}% vol",
                        sc.DISK_FULL if disk == "err" else
                        f"Boven {sc.DISK_WARN}% ruimt het dashboard zelf de oudste logregels op (de laatste 3 dagen "
                        "blijven). Helpt dat niet, ruim dan op of maak de schijf van de CT groter.", fix, sig=disk))
    return out


def _restore(r: dict, now: datetime, fix: dict) -> list[dict]:
    """De maandelijkse test van de back-up (terugzetten in een testdatabase): mislukt, overgeslagen, of al te lang
    niet gelukt (de timer loopt niet, of de test was er nog nooit)."""
    if r.get("status") == "fout":
        return [item("selfrestore", "err", "homepage", "De back-up van het dashboard lukt niet terug te zetten",
                     f"{r.get('dump') or 'De nieuwste dump'}: {r.get('why') or 'onbekende fout'}. " +
                     (f"Wat pg_restore schreef, staat in {sc.RESTORE_LOG} bij de back-ups. " if r.get("log") else "") +
                     f"Opnieuw proberen: {sc.RESTORE_RUN}.", fix,
                     sig=r.get("at"), since=r.get("at"))]
    since = r.get("last_ok") or r.get("missing_since")
    days = (now - _aware(datetime.fromisoformat(since))).days if since else 0
    if days > sc.RESTORE_STALE.days:
        skipped = f"De laatste keer overgeslagen: {r.get('why')}. " if r.get("status") == "overgeslagen" else ""
        return [item("selfrestore", "warn", "homepage",
                     f"De back-up van het dashboard is al {_days(days)} niet op een testdatabase teruggezet",
                     f"{skipped}Dat gebeurt elke 1e van de maand om 04:15 (homepage-backuptest.timer). Op de "
                     f"container: {sc.RESTORE_RUN}", fix, sig=since)]
    if r.get("status") == "overgeslagen":
        return [item("selfrestore", "warn", "homepage", "Test van de back-up van het dashboard overgeslagen",
                     str(r.get("why") or ""), fix, sig=r.get("at"))]
    return []


async def clusters(db: AsyncSession, now: datetime, ctx: dict) -> list[dict]:
    alerts = (await _state(db, cluster.STATE_KEY)).get("alerts") or {}
    return [item(f"cluster:{k}", a["level"], "cluster", a["text"], "", {"window": "health", "tab": "cluster"})
            for k, a in alerts.items()]


CF_SYNC_AFTER = timedelta(hours=1)


CF_SYNC_STIL = timedelta(hours=2)


def _cf_stil(v: dict, now: datetime) -> dict | None:
    """Ronde 30 nr. 6: de sync loopt om de 5 minuten. Is de laatste poging (gelukt of niet) al twee uur oud, dan draait
    ze niet meer (worker stil of vastgelopen), en zegt de fout van toen niets meer."""
    at = (v.get("last") or {}).get("at")
    if not (v.get("service_id") and at):
        return None
    try:
        last = _aware(datetime.fromisoformat(at))
    except (TypeError, ValueError):
        return None
    if now - last < CF_SYNC_STIL:
        return None
    return item("cf-sync-stil", "warn", "integraties", f"ClusterForge-tegels: al {ago(now - last)} niet meer gesynchroniseerd",
                "De sync van het ClusterForge-beheer loopt normaal om de 5 minuten, maar de laatste poging is van "
                f"{ago(now - last)} geleden. Draait de worker (Gezondheid → homepage)? Op de container: "
                "systemctl status homepage-worker (of cf-homepage-worker op de cluster van ClusterForge).",
                {"window": "health", "tab": "homepage"}, sig=at, since=last)


async def clusterforge_sync(db: AsyncSession, now: datetime, ctx: dict) -> list[dict]:
    """De ClusterForge-tegels (beheer) lukken al een uur niet: met de laatste fout en wanneer het laatst lukte."""
    from .clusterforge_sync import STATE_KEY

    v = await _state(db, STATE_KEY)
    err, since = (v.get("last") or {}).get("error"), v.get("failing_since")
    stil = _cf_stil(v, now)
    if stil:
        return [stil]
    if not (v.get("service_id") and err and since):
        return []
    try:
        start = _aware(datetime.fromisoformat(since))
        ok = _aware(datetime.fromisoformat(v["last_ok"])) if v.get("last_ok") else None
    except ValueError:
        return []
    if now - start < CF_SYNC_AFTER:
        return []
    text = f"Laatste fout: {str(err)[:200]}. " + (f"Laatst gelukt {ago(now - ok)} geleden." if ok else
                                                   "Nog nooit gelukt sinds het beheer aan staat.")
    return [item("cf-sync", "warn", "integraties", f"ClusterForge-tegels: synchroniseren lukt al {ago(now - start)} niet",
                 text + " De tegels blijven staan zoals ze waren.", {"window": "detail", "service_id": v["service_id"]},
                 sig=since, since=start)]


async def clusterforge_nodes(db: AsyncSession, now: datetime, ctx: dict) -> list[dict]:
    """Nodes van ClusterForge met beveiligingsupdates of een herstart nodig, één punt per cluster (ronde 3 nr. 5).
    Uit de laatste sync van het beheer: geen extra verzoeken."""
    from .clusterforge_sync import MARK, STATE_KEY

    v = await _state(db, STATE_KEY)
    if not v.get("service_id") or (v.get("last") or {}).get("error"):
        return []  # beheer uit, of de sync loopt mis (dat staat er al apart): geen oude gegevens tonen
    tiles = {}
    for s in (await db.execute(select(Service).where(Service.type == "clusterforge"))).scalars():
        key = str((s.config or {}).get(MARK) or "")
        if key.startswith("cluster:"):
            tiles[key[8:]] = s.id
    out = []
    for c in v.get("aandacht") or []:
        nodes = c.get("nodes") or []
        sec = [n for n in nodes if n.get("security")]
        reboot = [n for n in nodes if n.get("reboot")]
        parts = []
        if sec:
            parts.append(f"{len(sec)} met beveiligingsupdates")
        if reboot:
            parts.append(f"{len(reboot)} met een herstart nodig")
        detail = ", ".join(n["host"] + (f" ({n['security']} beveiliging" + (", herstart)" if n.get("reboot") else ")")
                                        if n.get("security") else " (herstart)") for n in nodes[:10])
        out.append(item(f"cf-nodes:{c.get('cluster')}", "warn", "updates", f"{c.get('name')}: {' en '.join(parts)}",
                        detail + (f" en {len(nodes) - 10} meer" if len(nodes) > 10 else "") +
                        ". Bijwerken en herstarten doe je in ClusterForge.",
                        {"window": "detail", "service_id": tiles.get(c.get("cluster"), v["service_id"])},
                        sig=detail))
    return out


async def capacity(db: AsyncSession, now: datetime, ctx: dict) -> list[dict]:
    out = []
    names = ctx.get("names") or {}
    for st in (await db.execute(select(AppState).where(AppState.key.like("disk_full:%")))).scalars():
        sid, _, name = st.key.removeprefix("disk_full:").partition(":")
        days = (st.value or {}).get("level")
        if days is None:
            continue
        where = names.get(int(sid)) if sid.isdigit() else None
        out.append(item(f"full:{sid}:{name}", "err" if days <= 3 else "warn", "opslag",
                        f"{name} vol binnen {_days(days)}", f"Op {where}." if where else "", {"window": "capacity"}))
    return out


async def network(db: AsyncSession, now: datetime, ctx: dict) -> list[dict]:
    out = []
    fix = {"window": "net", "tab": "internet"}
    for st in (await db.execute(select(AppState).where(AppState.key.like("net_gw:%")))).scalars():
        v = st.value or {}
        if v.get("error"):
            out.append(item(st.key, "warn", "netwerk", "Gateways in OPNsense niet leesbaar", str(v["error"]), fix,
                            sig=v["error"]))
        for g in v.get("items") or []:
            if g.get("level") in ("warn", "err"):
                extra = [f"{g['loss_pct']:.0f}% verlies" if g.get("loss_pct") else "",
                         f"{g['delay_ms']:.0f} ms" if g.get("delay_ms") else ""]
                out.append(item(f"{st.key}:{g['name']}", g["level"], "netwerk",
                                f"{g['name']}: {'down' if g['level'] == 'err' else 'problemen'}",
                                ", ".join(x for x in [g.get("label") or "", *extra] if x), fix))
    for st in (await db.execute(select(AppState).where(AppState.key.like("net_tunnel:%")))).scalars():
        v = st.value or {}
        if v.get("error"):
            out.append(item(st.key, "warn", "netwerk", "Cloudflare-tunnels niet leesbaar", str(v["error"]), fix,
                            sig=v["error"]))
        for t in v.get("items") or []:
            if t.get("status") not in (None, "healthy"):
                level = "err" if t["status"] in ("down", "inactive") else "warn"
                out.append(item(f"{st.key}:{t['name']}", level, "netwerk", f"Tunnel {t['name']}: {t['status']}",
                                "Van buitenaf zijn je services misschien niet bereikbaar.", fix))
    new = list((await db.execute(select(Device).where(Device.known.is_(False)).order_by(Device.first_seen))).scalars())
    if new:
        names = ", ".join(d.name or d.hostname or d.vendor or d.ip or d.mac for d in new[:5])
        # Genegeerd komt het alleen terug als er een echt nieuw onbekend apparaat bijkomt, niet als je er een als
        # gekend markeert of er een opgeruimd wordt (refresh houdt bij wanneer het laatste bijkwam).
        last_new = (await _state(db, devices.STATE_KEY)).get("last_new")
        out.append(item("devices", "warn", "apparaten", f"{len(new)} nieuw{'e' if len(new) != 1 else ''} "
                        f"{'apparaten' if len(new) != 1 else 'apparaat'} op je netwerk", names + (" …" if len(new) > 5 else "")
                        + ". Ken je ze? Geef ze een naam of markeer ze als gekend.",
                        {"window": "net", "tab": "apparaten"}, sig=f"nieuw sinds {last_new or '-'}"))
    return out


async def outside_checks(db: AsyncSession, now: datetime, ctx: dict) -> list[dict]:
    """De check van buitenaf: precies wat gemeld werd. Een stille tegel (thuis al stuk, onderhoud, pauze, tunnel, NPM,
    in een groep of bij een massastoring) krijgt geen eigen punt."""
    cfg = await _state(db, bc.CONFIG_KEY)
    if not cfg.get("enabled") or not cfg.get("worker_url") or not cfg.get("token"):
        return []
    s = await bc.state(db)
    fix = {"window": "net", "tab": "buitencheck"}
    out = []
    w = s["worker"]
    # Zoals de melding: niet als het dashboard zelf geen internet heeft of thuis bijna niets bereikt.
    if (int(w.get("fail") or 0) >= bc.WORKER_FAIL_AFTER and not (await _state(db, "public_ip")).get("error")
            and not (await _state(db, MASS_KEY)).get("since")):
        out.append(item("buiten:worker", "warn", "netwerk", "De check van buitenaf werkt niet", w.get("error") or "",
                        fix, sig=w.get("error")))
    if mass := s["mass"]:
        out.append(item("buiten:massa", "err", "netwerk", "Van buitenaf is bijna niets bereikbaar",
                        f"{mass.get('failing')} van de {mass.get('total')} checks · {mass.get('why')}", fix,
                        since=mass.get("since")))
        return out
    for cause, g in s["groups"].items():
        since = bc._dt(g.get("since")) or now
        out.append(item(f"buiten:groep:{cause}", "err", "netwerk",
                        f"{len(g.get('tiles') or [])} tegels van buitenaf onbereikbaar",
                        f"{g.get('why') or cause} · al {ago(now - since)}", fix, since=since))
    down = {int(k): e for k, e in s["tiles"].items()
            if e.get("status") == "down" and not e.get("quiet") and bc._fresh(e, now)}
    if not down:
        return out
    svcs = {r[0]: r for r in (await db.execute(select(Service.id, Service.name, Service.parent_id,
                                                      Service.maintenance_until, Service.check))).all()}
    up = {st.service_id for st in (await db.execute(select(ServiceState).where(ServiceState.service_id.in_(down))))
          .scalars() if st.status == "up" and st.service_id in svcs and active(svcs[st.service_id][4])}

    def quiet(sid: int) -> bool:
        seen, x = set(), sid
        while x and x in svcs and x not in seen:
            seen.add(x)
            if (_aware(svcs[x][3]) or now) > now:
                return True
            x = svcs[x][2]
        check = svcs[sid][4] or {}
        return bool(check.get("type") and check.get("paused"))

    tiles = []
    for sid, e in sorted(down.items(), key=lambda x: (svcs[x[0]][1].lower() if x[0] in svcs else "")):
        if sid not in svcs or sid in ctx.get("down", set()) or quiet(sid):
            continue
        since = bc._dt(e.get("since")) or now
        tiles.append(item(f"buiten:{sid}", "err", "netwerk", f"{svcs[sid][1]}: van buitenaf onbereikbaar",
                          f"{bc._cap(e.get('why')) or 'onbereikbaar'} · al {ago(now - since)}."
                          + (" Thuis werkt het wel." if sid in up else ""), fix, sig=f"buiten:{e.get('since')}",
                          since=since))
    return out + _cap(tiles, "netwerk", "Nog {n} tegels van buitenaf onbereikbaar", fix, key="buiten")


async def zabbix(db: AsyncSession, now: datetime, ctx: dict) -> list[dict]:
    z = await _state(db, zbx.STATE_KEY)
    if not z:
        return []
    out = []
    if z.get("error"):
        out.append(item("zabbix", "warn", "zabbix", "Zabbix niet bereikbaar", str(z["error"]),
                        {"window": "detail", "service_id": z.get("service_id")}, sig=z["error"]))
    tile: dict[str, int] = {}
    for sid, rows in (z.get("map") or {}).items():
        for r in rows:
            if r.get("role") == "eigen" or r["id"] not in tile:
                tile[r["id"]] = int(sid)
    probs: dict[str, list[dict]] = {}
    for p in z.get("problems") or []:
        if p.get("severity", 0) >= RED_FROM:
            probs.setdefault(p["host_id"], []).append(p)
    down = ctx.get("down") or set()
    for h in z.get("hosts") or []:
        ps = probs.get(h["id"], [])
        sid = tile.get(h["id"])
        if not (h.get("down") or ps) or sid in down:
            continue  # een tegel die al down is, staat er al
        fix = {"window": "detail", "service_id": sid or z.get("service_id")}
        if h.get("down"):
            out.append(item(f"zbx:{h['id']}", "err", "zabbix", f"Zabbix: {h['name']} onbereikbaar",
                            "Zabbix krijgt geen gegevens meer van deze host.", fix))
        else:
            out.append(item(f"zbx:{h['id']}", "err", "zabbix", f"Zabbix: {h['name']}",
                            "; ".join(p["name"] for p in ps[:3]) + (f" en {len(ps) - 3} meer" if len(ps) > 3 else ""),
                            fix, sig=",".join(sorted(p["name"] for p in ps))))
    return _cap(out, "zabbix", "Nog {n} hosts met problemen in Zabbix", None)


async def safety(db: AsyncSession, now: datetime, ctx: dict) -> list[dict]:
    out = []
    for c in (await security.check_sessions(db), await security.check_outside(db)):
        if c["level"] in ("warn", "err"):
            out.append(item(f"sec:{c['key']}", c["level"], "beveiliging", c["title"], c["text"], c["fix"],
                            sig=len(c["items"]) if c["key"] == "sessions" else c["text"]))
    return out


async def maintenance(db: AsyncSession, now: datetime, ctx: dict) -> list[dict]:
    out = []
    plan: dict[int, datetime] = {}  # service → einde van het geplande venster dat nu loopt
    for w in (await db.execute(select(MaintenanceWindow).where(MaintenanceWindow.enabled.is_(True)))).scalars():
        span = planned.active(w, now)
        if span:
            out.append(item(f"maint:{w.id}", "info", "onderhoud", f"Onderhoud bezig: {w.name}",
                            f"Tot {span[1].astimezone().strftime('%H:%M')}; meldingen staan zolang uit.",
                            {"window": "planned"}, sig=span[0].isoformat()))
            for s in await planned.targets(db, w):
                plan[s.id] = max(plan.get(s.id, span[1]), span[1])
    return out + adhoc_maintenance(list((await db.execute(select(Service).where(
        Service.maintenance_until > now))).scalars()), plan, now)


def adhoc_maintenance(svcs: list[Service], plan: dict[int, datetime], now: datetime) -> list[dict]:
    """Onderhoud met de hand (de knoppen in de tegel of bij de groep) dat nog meer dan een dag loopt, of voor veel
    services tegelijk. Wat een gepland venster zette, staat al hierboven. Zo valt een week onderhoud op honderd tegels
    op, ook als niemand naar de tegels kijkt. De knop opent de tegel: daar staat "onderhoud stoppen"."""
    def until(s: Service) -> datetime:
        return _aware(s.maintenance_until)

    hand = sorted((s for s in svcs if until(s) > now and not (s.id in plan and until(s) <= plan[s.id])),
                  key=lambda s: (until(s), s.name.lower()))
    if len(hand) > MAINT_MANY:
        last = hand[-1]
        names = ", ".join(s.name for s in hand[:5]) + f" en {len(hand) - 5} meer"
        return [item("maint:veel", "warn", "onderhoud", f"{len(hand)} services in onderhoud",
                     f"Met de hand, tot uiterlijk {until(last).astimezone().strftime('%d/%m %H:%M')}: {names}. Zolang "
                     "komen er geen meldingen over, en zelfherstel staat uit. Stoppen: in de tegel, of met ⏸ bij de "
                     "groep (0 minuten).", {"window": "detail", "service_id": last.id},
                     sig=f"{len(hand)}:{until(last).isoformat()}")]
    # Per tegel, of per groep die samen in onderhoud ging (zelfde einde).
    long: dict[tuple, list[Service]] = {}
    for s in hand:
        if until(s) - now > MAINT_LONG:
            long.setdefault((s.group_id, until(s)), []).append(s)
    out = []
    for (_, end), ss in long.items():
        what = ss[0].name if len(ss) == 1 else (f"{len(ss)} services ({', '.join(s.name for s in ss[:4])}"
                                                + (" …)" if len(ss) > 4 else ")"))
        out.append(item(f"maint:hand:{ss[0].id}", "warn", "onderhoud",
                        f"{what} in onderhoud tot {end.astimezone().strftime('%d/%m %H:%M')}",
                        f"Nog {ago(end - now)}, met de hand gezet. Zolang komen er geen meldingen over, ook niet over "
                        "wat ervan afhangt, en zelfherstel staat uit.",
                        {"window": "detail", "service_id": ss[0].id}, sig=end.isoformat()))
    return out


async def new_services(db: AsyncSession, now: datetime, ctx: dict) -> list[dict]:
    """Een nieuwe service (of opruimen) die halverwege stopte: wat al gemaakt of weg is, blijft zo tot je het ongedaan
    maakt of afwerkt. Een run die niets achterliet, staat alleen in de geschiedenis."""
    out = []
    for raw in ns.runs_of(await _state(db, ns.STATE_KEY)):
        r = ns.effective(raw)
        if r.get("status") not in ("gestopt", "onderbroken") or r.get("undone_by"):
            continue
        steps = r.get("steps") or []
        if not (r.get("created") or r.get("removed") or any(s.get("status") == "onbekend" for s in steps)):
            continue
        nr = next((s.get("nr") for s in steps if s.get("status") in ("fout", "onbekend")), "?")
        fqdn = r.get("fqdn") or "?"
        if r.get("kind") == "maken":
            title, rest = f"Nieuwe service {fqdn} half gemaakt", f"Al gemaakt: {ns._labels(r.get('created') or [])}."
        else:
            what = "Opruimen van" if r.get("kind") == "opruimen" else "Ongedaan maken van"
            title, rest = f"{what} {fqdn} gestopt", f"Al verwijderd: {ns._labels(r.get('removed') or [])}."
        out.append(item(f"ns:{r['id']}", "warn", "services", title, f"Gestopt bij stap {nr}: {r.get('error')}. {rest}",
                        {"window": "nieuweservice", "tab": "geschiedenis"}, sig=r["status"], since=r.get("updated_at")))
    return out


def integrations(errors: dict[int, str], ctx: dict) -> list[dict]:
    names, down = ctx.get("names") or {}, ctx.get("down") or set()
    out = [item(f"api:{sid}", "warn", "integraties", f"{names[sid]}: de API geeft een fout", err,
                {"window": "detail", "service_id": sid}, sig=err)
           for sid, err in sorted(errors.items(), key=lambda x: names.get(x[0], "").lower())
           if sid in (ctx.get("integrated") or set()) and sid not in down]
    return _cap(out, "integraties", "Nog {n} tegels waarvan de API een fout geeft", {"window": "api"})


async def public_names(db: AsyncSession, now: datetime, ctx: dict) -> list[dict]:
    """Netwerk › publiek: namen die van buitenaf open staan, records die over te nemen zijn, wildcards en records
    zonder host. Leest alleen de samenvatting die de ronde (elk uur) bewaart: geen API's, geen markeringen."""
    s = await _state(db, expo.SUMMARY_KEY)
    if not s:
        return []
    fix = {"window": "net", "tab": "publiek"}
    red = []
    for r in s.get("red") or []:
        name, why = r.get("name") or "?", r.get("why") or ""
        if r.get("state") == "overname":
            red.append(item(f"pub:overname:{name}", "err", "publiek", f"{name}: DNS-record kan overgenomen worden", why,
                            fix, sig=r.get("sig")))
        else:
            red.append(item(f"pub:{name}", "err", "publiek", f"{name} staat open van buitenaf",
                            f"{why} Bedoeld zo? Markeer het als bewust in Netwerk › publiek.", fix, sig=r.get("sig")))
    out = _cap(red, "publiek", "Nog {n} namen open van buitenaf", fix, key="pub:open")
    for w in s.get("wildcards") or []:
        out.append(item(f"pub:wildcard:{w.get('name')}", "warn", "publiek", f"Wildcard {w.get('name')} in Cloudflare",
                        w.get("why") or "", fix, sig=w.get("sig")))
    n = int(s.get("wees_n") or 0)
    if n:
        names = list(s.get("wees") or [])
        out.append(item("pub:wees", "warn", "publiek", f"{n} DNS-record{'s' if n != 1 else ''} zonder host",
                        ", ".join(names[:5]) + (" …" if n > 5 else "") + ". Opruimen in Cloudflare, of markeren als bewust.",
                        fix, sig=",".join(sorted(names))))
    n = int(s.get("verborgen_n") or 0)
    if n:
        # De namen zelf als vingerafdruk: wordt een andere naam bereikbaar, dan komt het punt terug (ook als n gelijk blijft).
        out.append(item("pub:verborgen", "warn", "publiek", f"{n} interne namen via je thuis-IP bereikbaar zonder login",
                        s.get("origin_text") or "", fix, sig=",".join(sorted(s.get("verborgen") or [])) or n))
    errors = s.get("errors") or []
    if errors:
        out.append(item("pub:fout", "warn", "publiek", "Niet na te gaan wat publiek is", str(errors[0]), fix,
                        sig=str(errors[0])))
    at = _aware(datetime.fromisoformat(s["at"])) if s.get("at") else None
    if at and (now - at).total_seconds() > expo.STALE_AFTER:
        out.append(item("pub:oud", "warn", "publiek", "Overzicht van wat publiek is, is oud",
                        f"Laatst gelukt {ago(now - at)} geleden.", fix))
    return out


async def token_expiry(db: AsyncSession, now: datetime, ctx: dict) -> list[dict]:
    """API-tokens die binnen 30 dagen verlopen (de worker vraagt het twee keer per dag na, monitoring/tokens.py)."""
    return [item(key, level, "integraties", title, text, {"window": "api"}, sig=f"{level}|{text}")
            for key, level, title, text in tok.attention_items(await _state(db, tok.STATE_KEY), now)]


# Ronde 13 nr. 3: het beveiligingsniveau van ClusterForge (SOC) dat in Aandacht komt, met het niveau van het punt.
CF_SOC = {"verhoogd": "warn", "kritiek": "err"}


async def clusterforge_unprotected(db, now, ctx):
    """Ronde 15 nr. 6: nodes zonder bescherming (CrowdSec of firewall) volgens het SOC van ClusterForge."""
    from .clusterforge_sync import STATE_KEY
    v = await _state(db, STATE_KEY); soc = v.get("soc") or {}
    n = int(soc.get("unprotected") or 0)
    if not v.get("service_id") or (v.get("last") or {}).get("error") or n <= 0: return []
    beschermd = f" (beschermd: {soc['protected']})" if soc.get("protected") else ""
    return [item("cf-unprotected", "warn", "beveiliging",
                 f"{n} node{'s' if n != 1 else ''} zonder bescherming in ClusterForge",
                 f"Volgens het beveiligingsoverzicht van ClusterForge{beschermd} draait op {'die nodes' if n != 1 else 'die node'} "
                 "geen CrowdSec of firewall. Kijk in ClusterForge bij het SOC welke en zet de bescherming aan.",
                 {"window": "detail", "service_id": v["service_id"]}, sig=str(n))]


HOOK_FAILING = timedelta(hours=1)


async def check_webhooks(db, now, ctx):
    """Ronde 17 nr. 3: de webhook van een check lukt al een uur niet (de meldingen komen dan niet aan waar je ze wil)."""
    from .monitoring.checkhooks import STATE_KEY
    fouten = (await _state(db, STATE_KEY)).get("fouten") or {}
    if not fouten:
        return []
    names = dict((await db.execute(select(Service.id, Service.name)
                                   .where(Service.id.in_([int(k) for k in fouten])))).all())
    out = []
    for key, f in fouten.items():
        try:
            since = _aware(datetime.fromisoformat(str(f.get("sinds") or f.get("op"))))
        except ValueError:
            continue
        if int(key) not in names or now - since < HOOK_FAILING:
            continue
        out.append(item(f"hook:{key}", "warn", "checks", f"Webhook van {names[int(key)]} lukt niet",
                        f"{f.get('fout')}. Meldingen over deze tegel komen niet aan op dat adres. Pas het aan bij ✎ "
                        "bewerken → Monitoring, en probeer het met de knop test.",
                        {"window": "detail", "service_id": int(key)}, sig=str(f.get("fout")), since=since))
    return out


CF_WORST = {"critical": "kritiek", "high": "hoog"}


async def clusterforge_incidents(db, now, ctx):
    """Ronde 16 nr. 3: clusters met een open incident van niveau hoog of kritiek (uit de laatste sync van het beheer)."""
    from .clusterforge_sync import MARK, STATE_KEY
    v = await _state(db, STATE_KEY)
    if not v.get("service_id") or (v.get("last") or {}).get("error"):
        return []
    tiles = {}
    for s in (await db.execute(select(Service).where(Service.type == "clusterforge"))).scalars():
        key = str((s.config or {}).get(MARK) or "")
        if key.startswith("cluster:"):
            tiles[key[8:]] = s.id
    out = []
    for c in v.get("incidenten") or []:
        n = int(c.get("open") or 0)
        worst = CF_WORST.get(c.get("worst"), c.get("worst"))
        out.append(item(f"cf-incident:{c.get('cluster')}", "err", "beveiliging",
                        f"{c.get('name')}: {n} open incident{'en' if n != 1 else ''} ({worst})",
                        "ClusterForge heeft een open incident van niveau hoog of kritiek op dit cluster. Bekijk en sluit "
                        "het in ClusterForge bij Incidenten.",
                        {"window": "detail", "service_id": tiles.get(c.get("cluster"), v["service_id"])},
                        sig=f"{n}|{c.get('worst')}"))
    return out


async def clusterforge_soc(db: AsyncSession, now: datetime, ctx: dict) -> list[dict]:
    """Het beveiligingsoverzicht van ClusterForge staat op verhoogd of kritiek (uit de laatste sync van het beheer)."""
    from .clusterforge_sync import STATE_KEY

    v = await _state(db, STATE_KEY)
    soc = v.get("soc") or {}
    level = CF_SOC.get(str(soc.get("level") or ""))
    if not v.get("service_id") or (v.get("last") or {}).get("error") or not level:
        return []
    reason = soc.get("reason") or "geen reden opgegeven"
    return [item("cf-soc", level, "beveiliging", f"Beveiliging in ClusterForge: {soc.get('label') or soc.get('level')}",
                 f"{reason}. Kijk in ClusterForge bij het beveiligingsoverzicht (SOC): aanvallen, bans en onbeschermde "
                 "nodes.", {"window": "detail", "service_id": v["service_id"]}, sig=f"{soc.get('level')}|{reason}")]


CF_FLAP = 3
CF_FLAP_WINDOW = timedelta(hours=24)


async def clusterforge_failovers(db: AsyncSession, now: datetime, ctx: dict) -> list[dict]:
    """Ronde 11 nr. 5: een VIP die blijft wisselen (CF_FLAP failovers of meer in 24 uur), uit het logboek van het beheer
    (clusterforge_sync.failover_log). Eén failover is een melding; telkens opnieuw wijst op keepalived of het netwerk."""
    from .clusterforge_sync import MARK, STATE_KEY

    v = await _state(db, STATE_KEY)
    if not v.get("service_id"):
        return []
    recent: dict[str, list[dict]] = {}
    for e in v.get("failover_log") or []:
        try:
            at = _aware(datetime.fromisoformat(str(e.get("at"))))
        except (TypeError, ValueError):
            continue
        if at and now - at <= CF_FLAP_WINDOW:
            recent.setdefault(str(e.get("cluster")), []).append({**e, "_at": at})
    if not any(len(x) >= CF_FLAP for x in recent.values()):
        return []
    tiles = {}
    for s in (await db.execute(select(Service).where(Service.type == "clusterforge"))).scalars():
        key = str((s.config or {}).get(MARK) or "")
        if key.startswith("cluster:"):
            tiles[key[8:]] = s.id
    out = []
    for cid, moves in recent.items():
        if len(moves) < CF_FLAP:
            continue
        name = moves[0].get("name") or cid
        nodes = sorted({str(m.get("van")) for m in moves} | {str(m.get("naar")) for m in moves})
        first = min(m["_at"] for m in moves)
        out.append(item(f"cf-flap:{cid}", "warn", "integraties",
                        f"VIP van {name} wisselde {len(moves)} keer in 24 uur",
                        f"Tussen {', '.join(nodes)}. Een VIP die blijft verspringen wijst meestal op keepalived (een "
                        "node die zijn gezondheidscheck niet haalt) of op het netwerk tussen de nodes. Kijk in "
                        "ClusterForge bij het cluster.",
                        {"window": "detail", "service_id": tiles.get(cid, v["service_id"])},
                        sig=f"{cid}|{first.date()}", since=first))
    return out



async def sso_groups(db: AsyncSession, now: datetime, ctx: dict) -> list[dict]:
    """Ronde 27 nr. 3 (SSO-principe): een groep bij Authentik die naar een beheerder wijst, laat iedereen in die groep
    binnen als die beheerder, zonder eigen account en zonder dat iemand zijn naam ooit koppelde. Kan bewust zijn, maar
    hoort zichtbaar te zijn; een kijker (alleen lezen) is de veilige keuze."""
    admins = {u.lower() for u in (await db.execute(select(User.username).where(User.role != "kijker"))).scalars()}
    out = []
    for key, via in (("oidc", "OIDC"), ("forward_auth", "forward-auth")):
        cfg = await _state(db, key)
        if not cfg.get("enabled"):
            continue
        for group, account in sorted((cfg.get("groups") or {}).items()):
            if str(account).lower() in admins:
                out.append(item(f"ssogroep:{key}:{group.lower()}", "warn", "beveiliging",
                                f"Authentik-groep {group} meldt aan als beheerder {account}",
                                f"Iedereen in {group} komt via {via} binnen als {account}, met alle rechten van een "
                                "beheerder. Koppel liever ieders eigen naam, of laat de groep naar een alleen-lezen "
                                "account wijzen.", {"window": "security", "tab": "sso"}, sig=f"{group}={account}"))
    return out


async def lokale_beheerder(db: AsyncSession, now: datetime, ctx: dict) -> list[dict]:
    """Ronde 28 nr. 2 (SSO-principe): met Authentik aan moet er minstens één beheerder zijn die ook zonder Authentik
    binnenkan, met eigen wachtwoord en 2FA. Anders kan niemand nog iets beheren als Authentik of NPM wegvalt."""
    from .routers.forwardauth import KEY as FA_KEY, enabled as fa_enabled

    oidc_cfg, fa_cfg = await _state(db, "oidc"), await _state(db, FA_KEY)
    sso = [n for n, on in (("OIDC", bool(oidc_cfg.get("enabled") and oidc_cfg.get("issuer"))),
                           ("forward-auth", fa_enabled(fa_cfg))) if on]
    if not sso:
        return []
    rows = (await db.execute(select(User).where(User.role != "kijker"))).scalars()
    lokaal = [u for u in rows if u.totp_enabled and u.password_hash and not u.password_hash.startswith("!")]
    if lokaal:
        return []
    return [item("lokale-beheerder", "err", "beveiliging", "Geen beheerder kan zonder Authentik aanmelden",
                 f"Aanmelden via {' en '.join(sso)} staat aan, maar geen enkele beheerder heeft een eigen wachtwoord met "
                 "2FA. Valt Authentik of NPM weg, dan kan niemand nog iets beheren. Zet voor minstens één beheerder 2FA "
                 "aan (⚿ → wachtwoord), of op de container: homepage-beheer 2fa-reset.",
                 {"window": "security", "tab": "password"}, sig=",".join(sso))]


API_TOKEN_WARN = timedelta(days=7)
API_TOKEN_IDLE = timedelta(days=90)


async def api_tokens(db: AsyncSession, now: datetime, ctx: dict) -> list[dict]:
    """Ronde 28 nr. 3: een API-token (⚿ → API-tokens) dat binnen een week vervalt, of de afgelopen week verviel: een
    extensie of script dat het gebruikt, stopt dan zonder dat iemand het merkt."""
    from .models import ApiToken

    rows = (await db.execute(select(ApiToken, User.username).join(User, User.id == ApiToken.user_id))).all()
    out = []
    for t, owner in rows:
        # Ronde 29 nr. 6: al 90 dagen niet gebruikt (of nooit, en 90 dagen oud): wat niemand gebruikt, trek je in.
        last = t.last_used_at or t.created_at
        last = last if last.tzinfo else last.replace(tzinfo=timezone.utc)
        if now - last > API_TOKEN_IDLE:
            nooit = t.last_used_at is None
            out.append(item(f"apitoken-idle:{t.id}", "info", "beveiliging",
                            f"API-token {t.name} van {owner} {'nooit' if nooit else 'al ' + str((now - last).days) + ' dagen niet'} gebruikt",
                            f"Het token {t.name} ({t.prefix}…) werd {'nog nooit' if nooit else 'sinds ' + last.astimezone().strftime('%d/%m/%Y') + ' niet meer'} "
                            "gebruikt. Wat niemand gebruikt, trek je beter in: een vergeten token is een open deur.",
                            {"window": "security", "tab": "tokens"}, sig=f"{t.id}|{nooit}"))
        if t.expires_at is None:
            continue
        exp = t.expires_at if t.expires_at.tzinfo else t.expires_at.replace(tzinfo=timezone.utc)
        if exp - now > API_TOKEN_WARN or now - exp > API_TOKEN_WARN:
            continue
        dag = exp.astimezone().strftime("%d/%m %H:%M")
        if exp <= now:
            title, text = (f"API-token {t.name} van {owner} is verlopen",
                           f"Het token {t.name} ({t.prefix}…) werkt sinds {dag} niet meer. Wat het gebruikte (een "
                           "extensie of script), krijgt nu 401: maak een nieuw token en trek dit in.")
        else:
            dagen = -((now - exp) // timedelta(days=1))  # naar boven afgerond: 3 dagen min een seconde is "3 dagen"
            title = f"API-token {t.name} van {owner} vervalt over {dagen} dag{'en' if dagen != 1 else ''}"
            text = (f"Het token {t.name} ({t.prefix}…) werkt tot {dag}. Maak op tijd een nieuw token voor de extensie "
                    "of het script dat het gebruikt.")
        out.append(item(f"apitoken:{t.id}", "warn", "beveiliging", title, text, {"window": "security", "tab": "tokens"},
                        sig=f"{t.id}|{exp <= now}"))
    return out


async def node_sleutels(db: AsyncSession, now: datetime, ctx: dict) -> list[dict]:
    """Meer nodes (een homepage-cluster van ClusterForge): elke node moet dezelfde secret.key hebben, anders kan een
    node niet lezen wat een andere versleuteld opsloeg (het client secret van Authentik, API-sleutels)."""
    from . import nodesleutel

    nodes, cfg = await _state(db, nodesleutel.KEY), await _state(db, "oidc")
    probs = nodesleutel.problems(nodes, now, cfg)
    if not probs:
        return []
    return [item("node-sleutels", "err", "beveiliging", "De nodes van het dashboard lezen elkaars geheimen niet",
                 " ".join(probs), {"window": "security", "tab": "sso"}, sig="|".join(probs))]


async def node_versies(db: AsyncSession, now: datetime, ctx: dict) -> list[dict]:
    """Ronde 31 nr. 1: een node die na een update niet herstart werd, of een andere versie draait."""
    from . import nodesleutel

    probs = nodesleutel.versie_problemen(await _state(db, nodesleutel.KEY), now)
    if not probs:
        return []
    return [item("node-versies", "warn", "homepage", "Niet elke node van het dashboard draait de nieuwe versie",
                 " ".join(probs), {"window": "health", "tab": "homepage"}, sig="|".join(probs))]


async def oidc_secret(db: AsyncSession, now: datetime, ctx: dict) -> list[dict]:
    """Ronde 31 nr. 4: de dagelijkse controle van het client secret bij Authentik zei dat het niet (meer) klopt."""
    v = await _state(db, "oidc_secret_check")
    if v.get("secret") != "fout":
        return []
    return [item("oidc-secret", "err", "beveiliging", "Authentik weigert het client secret van het dashboard",
                 "Inloggen via Authentik mislukt tot het klopt. Werd het secret in Authentik vernieuwd? Kopieer het uit "
                 "de provider in Authentik naar ⚿ → authentik en sla op. Je wachtwoord en 2FA werken gewoon.",
                 {"window": "security", "tab": "sso"}, sig="fout", since=v.get("at"))]


async def oidc_redirect_http(db: AsyncSession, now: datetime, ctx: dict) -> list[dict]:
    """Ronde 31 nr. 5: de laatste login via Authentik begon met een redirect-URI over http."""
    v = await _state(db, "oidc_redirect")
    if not v.get("uri"):
        return []
    return [item("oidc-redirect-http", "warn", "beveiliging", "De redirect-URI van Authentik is http, niet https",
                 f"Een login via Authentik gebruikte {v['uri']}: de browser brengt de code dan onversleuteld terug, en "
                 "met een https-adres in Authentik mislukt het. Kijk na of NPM X-Forwarded-Proto meestuurt, of vul in "
                 "⚿ → authentik de basis-URL in (https://…).", {"window": "security", "tab": "sso"},
                 sig=v["uri"], since=v.get("at"))]


async def proxy_untrusted(db: AsyncSession, now: datetime, ctx: dict) -> list[dict]:
    """Test 13/12 nr. 2: verzoeken komen via een reverse proxy die de API niet vertrouwt. Dan krijgen sessies, het
    auditlog en de modus "van buitenaf" het adres van de proxy in plaats van dat van de bezoeker."""
    from . import proxy

    h = proxy.untrusted_hint()
    if not h:
        return []
    return [item("proxy-untrusted", "err", "beveiliging",
                 f"Verzoeken komen via proxy {h['proxy']}, maar die is niet ingesteld",
                 f"Sessies, het auditlog en de modus van buitenaf zien daardoor {h['proxy']} in plaats van het adres "
                 f"van de bezoeker (laatst {h['client']}), en van buitenaf telt dan als thuis. Is {h['proxy']} je "
                 f"Nginx Proxy Manager, zet dan HOMEPAGE_NPM_IP={h['proxy']} (op ClusterForge: in de specificatie van "
                 "het homepage-cluster, anders in /etc/homepage/homepage.env en install.sh opnieuw). Een andere proxy: "
                 f"HOMEPAGE_TRUSTED_PROXIES={h['proxy']}. Herstart daarna de API.",
                 {"window": "security", "tab": "outside"}, sig=h["proxy"])]


async def worker_slot(db: AsyncSession, now: datetime, ctx: dict) -> list[dict]:
    """Uitrolbug 13/12: de worker wacht op het slot van de checks (ClusterForge) dat een andere sessie vasthoudt."""
    from . import werkerslot

    s = await werkerslot.status(db, now)
    if not s or s["wacht_s"] < werkerslot.WAIT_WARN.total_seconds():
        return []
    await werkerslot.release_if_orphaned(db, s)
    wie = ", ".join(map(str, s["wachtend"]))
    houder = f"{s['houder']} (pid {s['houder_pid']}, {s['houder_idle_s'] // 60} min idle)" if s["houder"] else "niemand"
    return [item("worker-slot", "err", "homepage", f"De worker wacht al {s['wacht_s'] // 60} min op het slot van de checks",
                 f"{wie} wacht op het slot dat {houder} vasthoudt: er komen geen checkresultaten binnen en /api/healthz "
                 "geeft 503. " + ("Geen enkele worker leeft: het dashboard geeft het slot zelf vrij."
                                  if s["verweesd"] else
                 f"Draait er op {s['houder']} geen worker meer, beëindig dan die sessie: "
                 f"SELECT pg_terminate_backend({s['houder_pid']});"),
                 {"window": "health", "tab": "homepage"}, sig=str(s["houder_pid"]))]


async def proxy_no_xff(db: AsyncSession, now: datetime, ctx: dict) -> list[dict]:
    """Uitrolbug 13/12: NPM is vertrouwd, maar geeft het adres van de bezoeker niet mee."""
    from . import proxy

    h = proxy.no_xff_hint()
    if not h:
        return []
    return [item("proxy-no-xff", "warn", "beveiliging",
                 f"Proxy {h['proxy']} geeft het adres van de bezoeker niet mee",
                 f"Verzoeken via {h['proxy']} hebben geen X-Forwarded-For of X-Real-IP met het adres van de bezoeker: "
                 f"sessies en het auditlog tonen daardoor {h['proxy']}. Heeft de proxy host in NPM een eigen "
                 "`location /` onder Advanced, zet daar dan: proxy_set_header X-Real-IP $remote_addr; "
                 "proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for; proxy_set_header X-Forwarded-Proto $scheme;",
                 {"window": "security", "tab": "outside"}, sig=h["proxy"])]


async def proxy_direct(db: AsyncSession, now: datetime, ctx: dict) -> list[dict]:
    """Security-bundel 13/12: het dashboard werd rechtstreeks over gewone http geopend (geen TLS), niet via de proxy."""
    from . import proxy

    h = proxy.direct_hint()
    if not h or proxy.guard_on():
        return []
    return [item("proxy-direct", "warn", "beveiliging",
                 f"Het dashboard werd rechtstreeks over http geopend vanaf {h['peer']}",
                 f"{h['peer']} kwam niet via je reverse proxy maar rechtstreeks op de API ({h['path']}), zonder TLS: "
                 "wachtwoorden en sessies gaan dan onversleuteld over het netwerk. Laat de poort van de API (of de VIP) "
                 "alleen toe vanaf de proxy (firewall; op ClusterForge in de specificatie), of zet "
                 "HOMEPAGE_ALLEEN_VIA_PROXY=1: dan antwoordt de API rechtstreeks alleen nog op /api/healthz, /api/ping, "
                 "push en webhooks. Niet nodig met de nginx van install.sh (HOMEPAGE_LAN_OPEN=0 doet dat al).",
                 {"window": "security", "tab": "outside"}, sig=h["peer"])]


async def node_klok(db: AsyncSession, now: datetime, ctx: dict) -> list[dict]:
    """Ronde 33 nr. 1: een node waarvan de klok afwijkt (2FA-codes en tokens mislukken daar)."""
    from . import nodesleutel

    probs = nodesleutel.klok_problemen(await _state(db, nodesleutel.KEY), now)
    if not probs:
        return []
    return [item("node-klok", "warn", "homepage", "De klok van een node van het dashboard loopt verkeerd",
                 " ".join(probs), {"window": "health", "tab": "homepage"}, sig="klok")]


async def node_schijf(db: AsyncSession, now: datetime, ctx: dict) -> list[dict]:
    """Ronde 33 nr. 3: de schijf van een node van het dashboard is bijna vol."""
    from . import nodesleutel

    probs = nodesleutel.schijf_problemen(await _state(db, nodesleutel.RES_KEY), now)
    if not probs:
        return []
    return [item("node-schijf", "err", "homepage", "De schijf van een node van het dashboard is bijna vol",
                 " ".join(probs), {"window": "health", "tab": "homepage"}, sig="schijf")]


async def cloud_quota(db: AsyncSession, now: datetime, ctx: dict) -> list[dict]:
    """Plugin Cloud-apps (Jonas, 2026-12-07): een veld van een cloud-API boven zijn drempel (bijna op, veel bounces of
    bedreigingen). Alleen rood: oranje staat al op het kaartje Cloud."""
    from . import plugins
    from .routers import widgets

    if not await plugins.enabled(db, "cloudapps"):
        return []
    out = []
    for t in await widgets.cloud_tiles(db):
        bad = [f for f in t["fields"] if f.get("level") == "err"]
        if bad:
            text = " · ".join(f"{f.get('label')}: {widgets._short(f.get('value'))}" for f in bad)
            out.append(item(f"cloud:{t['id']}", "err", "cloud", f"{t['name']}: quotum of drempel bereikt", text,
                            {"window": "detail", "service_id": t["id"]}, sig=",".join(str(f.get("label")) for f in bad)))
    return _cap(out, "cloud", "Nog {n} cloud-API's boven hun drempel", {"window": "api"})


SOURCES = (services, backups, noodplan_items, clusters, hardware, capacity, network, outside_checks, homepage, zabbix,
           cron_jobs, updates, safety, maintenance, public_names, new_services, token_expiry, clusterforge_sync,
           clusterforge_nodes, clusterforge_failovers, clusterforge_soc, clusterforge_unprotected,
           clusterforge_incidents, check_webhooks, sso_groups, lokale_beheerder, api_tokens, node_sleutels, node_versies, oidc_secret, oidc_redirect_http, worker_slot, proxy_untrusted, proxy_no_xff, proxy_direct, node_klok, node_schijf, cloud_quota)


log = logging.getLogger("homepage.aandacht")
# Hoe lang elke bron de laatste keer duurde, in ms (ronde 3 nr. 9). De diagnose toont het; trager dan SLOW_MS komt in
# de log. Aandacht wordt elke 2 minuten per tabblad gevraagd: meten wat traag is, geen cache die oude punten laat staan.
TIMINGS: dict[str, float] = {}
SLOW_MS = 1000


async def collect(db: AsyncSession, errors: dict[int, str] | None = None) -> dict:
    """{items, ignored, counts, stale}: stale zijn genegeerde punten die er niet meer zijn (de router ruimt ze op)."""
    now = datetime.now(timezone.utc)
    ctx: dict = {}
    items: list[dict] = []
    for fn in SOURCES:
        start = time.perf_counter()
        try:
            items += await fn(db, now, ctx)
        except SQLAlchemyError:
            raise  # de transactie is dan stuk: niet verder op dezelfde sessie
        except Exception as e:  # ronde 34 nr. 6: één kapotte bron mag Aandacht niet leegmaken
            log.exception("Aandacht: bron %s faalde", fn.__name__)
            items.append(item(f"bron-fout:{fn.__name__}", "warn", "homepage",
                              "Een controle van Aandacht faalde",
                              f"{fn.__name__}: {type(e).__name__}. De rest van Aandacht werkt; het diagnosebestand "
                              "(knop onder !) helpt om het te herstellen.", sig=f"{fn.__name__}|{type(e).__name__}"))
        ms = round((time.perf_counter() - start) * 1000, 1)
        TIMINGS[fn.__name__] = ms
        if ms > SLOW_MS:
            log.warning("Aandacht: bron %s duurde %.0f ms", fn.__name__, ms)
    items += integrations(errors or {}, ctx)
    # Ronde 34 nr. 1: een bron met een onbekend gebied mag Aandacht (en de diagnose) nooit laten crashen.
    for i in items:
        if i.get("area") not in AREAS:
            log.warning("Aandacht: onbekend gebied %r bij %s", i.get("area"), i.get("key"))
            i["area"] = "homepage"
    items.sort(key=lambda i: (RANK[i["level"]], AREAS.index(i["area"]), i["title"].lower()))
    acks = (await _state(db, ACK_KEY)).get("items") or {}
    shown, hidden = [], []
    for i in items:
        a = acks.get(i["key"])
        if a and a.get("sig") == i["sig"]:
            hidden.append({**i, "ignored_at": a.get("at")})
        else:
            shown.append(i)
    keys = {i["key"] for i in items}
    counts = {lv: sum(1 for i in shown if i["level"] == lv) for lv in RANK}
    return {"items": shown, "ignored": hidden, "counts": counts, "at": now.isoformat(),
            "stale": [k for k in acks if k not in keys]}
