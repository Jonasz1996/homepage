"""Tegels opruimen in bulk: wat in het archief staat (weg in ClusterForge) en wat al lang down is, in één keer weg.

Een beheerde tegel van ClusterForge die daar nog bestaat, zou bij de volgende sync gewoon terugkomen. Daarom onthoudt
de homepage de sleutel ervan (AppState "cf_verborgen"): de sync slaat die over tot je hem terugzet. Een revisie
terugzetten (Versies) brengt de tegels zelf terug, de sleutels blijven verborgen tot je ze hier terugzet."""

import re
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import plugins, tilestate
from ..db import get_db
from ..deps import audit, current_session, current_user
from ..layout import record_revision
from ..models import AppState, Group, Service, ServiceState, Session, User
from ..monitoring import autotegels, clusterforge as cfapps
from ..monitoring.clusterforge import _archive_group, is_managed
from .layout import _guard_removal

router = APIRouter(prefix="/api/opruimen", tags=["opruimen"])

HIDDEN = cfapps.HIDDEN
MAX_IDS = 300
DEFAULT_DAYS = 7


def _utc(t: datetime | None) -> datetime | None:
    return t.replace(tzinfo=timezone.utc) if t is not None and t.tzinfo is None else t


async def hidden_keys(db: AsyncSession) -> dict[str, str]:
    """De verborgen sleutels van ClusterForge-tegels: {cf_key: naam van de tegel toen hij weg ging}."""
    row = await db.get(AppState, HIDDEN)
    return dict((row.value or {}).get("keys") or {}) if row else {}


async def _save_hidden(db: AsyncSession, keys: dict[str, str]) -> None:
    row = await db.get(AppState, HIDDEN)
    if row is None:
        db.add(AppState(key=HIDDEN, value={"keys": keys}))
    else:
        row.value = {"keys": keys}


@router.get("")
async def candidates(days: int = DEFAULT_DAYS, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    """Wat weg mag: alles in het archief, tegels uit Docker-labels waarvan de container weg is, tegels die minstens
    `days` dagen down zijn (zonder lopend onderhoud) en tegels met dezelfde link als een andere."""
    days = max(1, min(days, 365))
    groups = list((await db.execute(select(Group))).scalars().all())
    names = {g.id: g.name for g in groups}
    archive = _archive_group(groups)
    services = (await db.execute(select(Service).order_by(Service.group_id, Service.position, Service.id))).scalars().all()
    states = {s.service_id: s for s in (await db.execute(select(ServiceState))).scalars().all()}
    now = datetime.now(timezone.utc)
    out = []
    for s in services:
        cfg = s.config or {}
        st = states.get(s.id)
        reason, since = None, None
        if (archive is not None and s.group_id == archive.id) or cfg.get("cf_weg"):
            reason, since = "archief", cfg.get("cf_weg") or cfg.get("auto_weg")
        elif cfg.get("docker_weg"):
            # Tegel uit Docker-labels waarvan de container uit Portainer verdween (ronde 3 nr. 4).
            reason, since = "container", cfg["docker_weg"]
        elif st is not None and st.status == "down" and not (s.check or {}).get("paused") \
                and (s.maintenance_until is None or _utc(s.maintenance_until) < now) \
                and _utc(st.since) <= now - timedelta(days=days):
            reason, since = "down", _utc(st.since).isoformat()
        if reason is None:
            continue
        out.append({"id": s.id, "name": s.name, "group": names.get(s.group_id, ""), "url": s.url, "reason": reason,
                    "since": since, "error": st.last_error if st and reason == "down" else None,
                    "clusterforge": is_managed(s), "terug": bool(cfg.get("auto_weg"))})
    out += _duplicates([s for s in services if s.id not in {c["id"] for c in out}], names)
    hidden = await hidden_keys(db)
    return {"days": days, "candidates": out, "hidden": [{"key": k, "name": v} for k, v in sorted(hidden.items())],
            "auto": await autotegels.settings(db)}


def _squash(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def _duplicates(services: list[Service], names: dict[int, str]) -> list[dict]:
    """Tegels met dezelfde link als een andere (bv. "Llm api" en Filebrowser allebei naar filebrowser.jbogaert.be). Van
    elk stel blijft de tegel waarvan de naam in de link staat (anders de oudste); de rest staat in de lijst. Niet voor
    Proxmox- en PBS-nodes, die vaak hetzelfde clusteradres delen."""
    by_addr: dict[str, list[Service]] = {}
    for s in services:
        if s.type in ("proxmox", "pbs") or (s.config or {}).get("node"):
            continue
        if addr := cfapps.address(s.url):
            by_addr.setdefault(addr, []).append(s)
    out = []
    for addr, same in by_addr.items():
        if len(same) < 2:
            continue
        host = _squash(addr.split("/")[0].split(":")[0].split(".")[0])
        keep = next((s for s in same if host and (_squash(s.name) in host or host in _squash(s.name))), same[0])
        for s in same:
            if s is keep:
                continue
            out.append({"id": s.id, "name": s.name, "group": names.get(s.group_id, ""), "url": s.url, "reason": "dubbel",
                        "since": None, "error": f"zelfde link als {keep.name}", "clusterforge": is_managed(s)})
    return out


class BulkIn(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=MAX_IDS)


@router.post("")
async def remove(data: BulkIn, request: Request, sess: Session = Depends(current_session),
                 user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    """Haalt de gekozen tegels in één keer weg. Een lopende check stilleggen vraagt (zoals één tegel verwijderen) een
    recente 2FA en geeft een melding. ClusterForge-tegels blijven daarna weg bij de sync."""
    ids = sorted(set(data.ids))
    services = (await db.execute(select(Service).where(Service.id.in_(ids)))).scalars().all()
    if len(services) != len(ids):
        missing = sorted(set(ids) - {s.id for s in services})
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Tegels niet gevonden: {', '.join(map(str, missing[:10]))}")
    await _guard_removal(db, request, sess, user, list(services))
    hidden = await hidden_keys(db)
    names = []
    for s in services:
        cfg = s.config or {}
        if is_managed(s) and cfg.get("cf_key"):
            hidden[str(cfg["cf_key"])] = s.name
        names.append(s.name)
        await db.delete(s)
    await _save_hidden(db, hidden)
    await tilestate.purge(db, set(ids))
    await audit(db, request, user, "services_bulk_deleted", count=len(names), names=names[:50])
    await record_revision(db, user, f"{len(names)} tegels opgeruimd")
    await db.commit()
    return {"ok": True, "removed": len(names)}


@router.get("/verborgen")
async def hidden_list(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    """De ClusterForge-tegels die je verborg (hier of met "verbergen" in de details van een tegel)."""
    return [{"key": k, "name": v} for k, v in sorted((await hidden_keys(db)).items())]


@router.delete("/verborgen/{key:path}")
async def unhide(key: str, request: Request, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    """Een verborgen ClusterForge-tegel mag terug: de volgende sync maakt hem opnieuw (als hij daar nog bestaat)."""
    hidden = await hidden_keys(db)
    if key not in hidden:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Niet verborgen")
    name = hidden.pop(key)
    await _save_hidden(db, hidden)
    await audit(db, request, user, "cf_tile_unhidden", key=key, name=name)
    await db.commit()
    return {"ok": True}


class AutoIn(BaseModel):
    npm: bool = False
    docker: bool = False
    archive: bool = False
    archive_days: int = Field(default=autotegels.DEFAULT_DAYS, ge=1, le=365)


@router.put("/auto")
async def put_auto(data: AutoIn, request: Request, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    """Vanzelf: nieuwe proxy hosts uit NPM als tegel, en tegels die lang down zijn naar het archief (BACKLOG J3)."""
    await autotegels.save(db, data.model_dump())
    await audit(db, request, user, "auto_tegels", **data.model_dump())
    await db.commit()
    return await autotegels.settings(db)


@router.post("/terug/{service_id}")
async def restore(service_id: int, request: Request, user: User = Depends(current_user),
                  db: AsyncSession = Depends(get_db)):
    """Een tegel die vanzelf naar het archief ging, terug naar zijn groep met een lopende check."""
    s = await db.get(Service, service_id)
    if s is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Tegel niet gevonden")
    if not await autotegels.restore(db, s):
        raise HTTPException(status.HTTP_409_CONFLICT, "Deze tegel ging niet vanzelf naar het archief")
    await audit(db, request, user, "service_restored", name=s.name)
    await record_revision(db, user, f"{s.name} terug uit het archief")
    await db.commit()
    return {"ok": True}


# --- Plugin Iconen raden (Jonas, 2026-12-07) ----------------------------------------------------------------------
async def _zonder_icoon(db: AsyncSession) -> list[tuple[Service, str]]:
    from .. import icoonraden

    out = []
    for s in (await db.execute(select(Service).order_by(Service.id))).scalars():
        if (s.icon or "").strip():
            continue
        icon = icoonraden.guess(s.name, s.url, (s.config or {}).get("app") if isinstance(s.config, dict) else None)
        if icon:
            out.append((s, icon))
    return out


@router.get("/iconen", dependencies=[plugins.guard("autoicoon")])
async def icon_proposal(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    """Tegels zonder icoon waarvoor we een icoon kennen: {id, name, icon}."""
    return {"items": [{"id": s.id, "name": s.name, "icon": icon} for s, icon in await _zonder_icoon(db)]}


@router.post("/iconen", dependencies=[plugins.guard("autoicoon")])
async def icon_apply(request: Request, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    """Geeft elke tegel zonder icoon het geraden icoon; één versie (Versies), zodat je het terug kan zetten."""
    rows = await _zonder_icoon(db)
    if rows:
        for s, icon in rows:
            s.icon = icon
        await record_revision(db, user, f"iconen geraden voor {len(rows)} tegels")
        await audit(db, request, user, "iconen_geraden", aantal=len(rows))
        await db.commit()
    return {"changed": len(rows), "names": [s.name for s, _ in rows][:50]}
