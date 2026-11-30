"""BACKLOG J3: tegels vanzelf maken en dode tegels vanzelf wegzetten. Allebei opt-in (Tegels opruimen → vanzelf).

- Een nieuwe proxy host in NPM (één die er bij de vorige ronde nog niet was en nog geen tegel heeft) wordt een tegel
  met een http-check in de groep "Nieuw" op de eerste pagina. Verplaats hem daarna gerust: hij komt niet terug.
- Een tegel die al `archive_days` dagen down is (zonder pauze of lopend onderhoud) gaat naar de ingeklapte groep
  Archief, met een gepauzeerde check (telt dan niet meer als down). Tegels opruimen toont hem bij "archief"; daar zet
  je hem terug of haal je hem echt weg. Nodes van Proxmox en PBS blijven altijd staan.

Elke actie geeft één melding en één versie (Versies), zodat je ziet wat er gebeurde en het terug kan zetten."""

from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..deps import notify
from ..layout import record_revision
from ..models import AppState, Group, Page, Service, ServiceState

KEY = "auto_tegels"
NEW_GROUP = "Nieuw"
ARCHIVE = "Archief"
DEFAULT_DAYS = 14
_ARCHIVE_NAMES = ("archief", "opruimen")


async def settings(db: AsyncSession) -> dict:
    row = await db.get(AppState, KEY)
    v = dict(row.value or {}) if row else {}
    return {"npm": bool(v.get("npm")), "archive": bool(v.get("archive")),
            "archive_days": int(v.get("archive_days") or DEFAULT_DAYS)}


async def save(db: AsyncSession, value: dict) -> None:
    row = await db.get(AppState, KEY)
    if row is None:
        db.add(AppState(key=KEY, value=value))
    else:
        row.value = value


def _utc(t: datetime | None) -> datetime | None:
    return t.replace(tzinfo=timezone.utc) if t is not None and t.tzinfo is None else t


async def _group(db: AsyncSession, name: str, *, position: int, collapsed: bool = False,
                 match: tuple[str, ...] | None = None) -> Group | None:
    """De groep met deze naam (of een die begint met een van `match`), anders een nieuwe op de eerste pagina."""
    wanted = match or (name.lower(),)
    for g in (await db.execute(select(Group).order_by(Group.id))).scalars():
        low = g.name.strip().lower()
        if low == name.lower() or (match and low.startswith(wanted)):
            return g
    page = (await db.execute(select(Page).order_by(Page.position, Page.id).limit(1))).scalars().first()
    if page is None:
        return None
    g = Group(page_id=page.id, name=name, position=position, collapsed=collapsed)
    db.add(g)
    await db.flush()
    return g


async def add_npm_hosts(db: AsyncSession, npm: Service, hosts: list[tuple[str, str]]) -> int:
    """Maakt een tegel per (naam, url) in de groep Nieuw. Geeft het aantal terug."""
    if not hosts:
        return 0
    group = await _group(db, NEW_GROUP, position=-1)
    if group is None:
        return 0
    pos = (await db.execute(select(func.coalesce(func.max(Service.position), -1))
                            .where(Service.group_id == group.id))).scalar_one() + 1
    for name, url in hosts:
        db.add(Service(group_id=group.id, name=name[:80], url=url[:500], icon=f"{name.lower()}.png", position=pos,
                       type="link", config={"auto_npm": datetime.now(timezone.utc).date().isoformat()},
                       check={"type": "http", "interval": 60}))
        pos += 1
    shown = ", ".join(n for n, _ in hosts[:5]) + (f" en {len(hosts) - 5} meer" if len(hosts) > 5 else "")
    await record_revision(db, None, f"{len(hosts)} tegels vanzelf uit NPM")
    notify(db, f"{len(hosts)} nieuwe tegel{'s' if len(hosts) > 1 else ''} uit NPM",
           f"{shown}. Ze staan in de groep {NEW_GROUP}; verplaats ze of haal ze weg.", level="info", source="npm",
           service_id=npm.id, push=False)
    return len(hosts)


def host_name(url: str) -> str:
    return (urlsplit(url).hostname or "").split(".")[0]


def _is_node(s: Service) -> bool:
    return s.type in ("proxmox", "pbs", "proxmoxbackupserver") or bool((s.config or {}).get("node"))


async def archive_dead(db: AsyncSession, now: datetime | None = None) -> int:
    """Zet tegels die al lang down zijn in het archief (als dat aan staat). Geeft het aantal terug."""
    cfg = await settings(db)
    if not cfg["archive"]:
        return 0
    now = now or datetime.now(timezone.utc)
    limit = now - timedelta(days=max(1, cfg["archive_days"]))
    groups = (await db.execute(select(Group))).scalars().all()
    archive_ids = {g.id for g in groups if g.name.strip().lower().startswith(_ARCHIVE_NAMES)}
    rows = (await db.execute(select(Service, ServiceState).join(ServiceState, ServiceState.service_id == Service.id)
                             .where(ServiceState.status == "down"))).all()
    dead = [s for s, st in rows
            if s.group_id not in archive_ids and not _is_node(s) and not (s.check or {}).get("paused")
            and (s.maintenance_until is None or _utc(s.maintenance_until) < now)
            and st.since is not None and _utc(st.since) <= limit
            and (s.config or {}).get("auto_hersteld", "") < limit.date().isoformat()]
    if not dead:
        return 0
    archive = await _group(db, ARCHIVE, position=2000, collapsed=True, match=_ARCHIVE_NAMES)
    if archive is None:
        return 0
    today = now.date().isoformat()
    for s in dead:
        s.config = {**(s.config or {}), "auto_weg": today, "auto_terug": s.group_id}
        s.check = {**(s.check or {}), "paused": True}
        s.group_id = archive.id
    names = [s.name for s in dead]
    shown = ", ".join(names[:8]) + (f" en {len(names) - 8} meer" if len(names) > 8 else "")
    await record_revision(db, None, f"{len(dead)} dode tegels naar het archief")
    notify(db, f"{len(dead)} tegel{'s' if len(dead) > 1 else ''} naar het archief",
           f"{shown}: al {cfg['archive_days']} dagen down. Terugzetten of echt weghalen in Tegels opruimen.",
           level="info", source="opruimen", push=False)
    return len(dead)


async def restore(db: AsyncSession, s: Service) -> bool:
    """Een tegel die vanzelf naar het archief ging terug naar zijn groep, met een lopende check."""
    cfg = s.config or {}
    if not cfg.get("auto_weg"):
        return False
    back = await db.get(Group, cfg.get("auto_terug")) if cfg.get("auto_terug") else None
    if back is None:
        back = await _group(db, NEW_GROUP, position=-1)
    if back is not None:
        s.group_id = back.id
    # Teruggezet: de volgende archive_days dagen niet opnieuw wegzetten, ook al was hij al lang down.
    s.config = {**{k: v for k, v in cfg.items() if k not in ("auto_weg", "auto_terug")},
                "auto_hersteld": datetime.now(timezone.utc).date().isoformat()}
    s.check = {k: v for k, v in (s.check or {}).items() if k != "paused"}
    return True
