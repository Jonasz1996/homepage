"""API voor integraties: velden op de tegels, het mini dashboard, acties, de NPM-import en tegels per ClusterForge-cluster."""

import asyncio
import time
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import outside
from ..db import get_db
from ..deps import audit, current_user, notify, recent_auth
from ..integrations import REGISTRY, Integration, IntegrationError, build, calls
from ..integrations.base import log_unexpected
from ..integrations.clusterforge import ClusterForge
from ..integrations.rest import RestApi
from ..integrations.npm import NginxProxyManager, host_url
from ..layout import record_revision
from ..models import AppState, Group, Service, ServiceState, User
from ..monitoring.checks import HttpClients
from ..wol import normalize_mac

router = APIRouter(prefix="/api", tags=["integrations"])

clients = HttpClients()
# Iets langer dan hoe vaak het dashboard vraagt (60 s / 20 s), zodat een open tabblad de API's niet elke keer raakt.
SUMMARY_TTL = 90
DETAIL_TTL = 30
ACTIONS_TTL = 60
# (service_id, soort) -> (verloopt, vingerafdruk, resultaat)
_cache: dict[tuple[int, str], tuple[float, tuple, dict]] = {}
# (service_id, soort) -> wanneer de berekening begon die er laatst in schreef (of wanneer een actie het wiste). Een
# oudere berekening die pas daarna afloopt (twee tabbladen, of het overzicht dat met vers opnieuw rekent terwijl de
# vorige nog loopt), overschrijft zo geen nieuwer resultaat.
_since: dict[tuple[int, str], float] = {}


def _fingerprint(s: Service) -> tuple:
    api = s.__dict__.get("api")
    return (s.type, s.url, repr(s.config), s.secrets, s.api_id, api.updated_at if api else None)


def _integration(s: Service) -> Integration:
    return build(s, clients)


async def _cached(s: Service, kind: str, ttl: int, fn) -> dict:
    key = (s.id, kind)
    fp = _fingerprint(s)
    hit = _cache.get(key)
    if hit and hit[0] > time.monotonic() and hit[1] == fp:
        return hit[2]
    begin = time.monotonic()
    integ = None
    try:
        integ = _integration(s)
        if kind == "summary":
            ttl = max(ttl, interval_seconds(integ.config))
        result = await fn(integ)
    except IntegrationError as e:
        result = {"error": str(e)}
    except Exception as e:  # noqa: BLE001 - een kapotte API mag het dashboard niet breken; de fout gaat naar de log
        log_unexpected(f"{s.type} {kind}", e)
        result = {"error": f"Onverwacht antwoord ({type(e).__name__})"}
    if begin >= _since.get(key, float("-inf")):
        # Fouten korter bewaren, zodat een herstelde service snel weer verschijnt.
        _cache[key] = (time.monotonic() + (ttl if "error" not in result else 10), fp, result)
        _since[key] = begin
    return result


def interval_seconds(config: dict) -> int:
    """Plugin Cloud-apps: "interval" (minuten) in de instellingen van een API, zodat een gratis quotum niet elke 90
    seconden een verzoek kost. Hoogstens een dag."""
    try:
        return max(0, min(int(float((config or {}).get("interval") or 0) * 60), 86400))
    except (TypeError, ValueError):
        return 0


def summary_cache(service_id: int) -> dict | None:
    """De laatste samenvatting van een tegel uit de cache (ook verlopen), of None."""
    hit = _cache.get((service_id, "summary"))
    return hit[2] if hit else None


def last_errors() -> dict[int, str]:
    """De laatst gekende fout per tegel (ook als die al verlopen is), voor het aandacht-overzicht."""
    return {sid: r["error"] for (sid, kind), (_, _, r) in list(_cache.items()) if kind == "summary" and "error" in r}


async def _service(db: AsyncSession, service_id: int) -> Service:
    s = await db.get(Service, service_id)
    if s is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Service niet gevonden")
    return s


@router.get("/integrations")
async def list_integrations(user: User = Depends(current_user)):
    return [{"name": c.name, "label": c.label, "config": c.config_help, "secrets": c.secret_help,
             "actions": sorted(c.actions)} for c in REGISTRY.values()]


@router.get("/widgets")
async def widgets(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    services = (await db.execute(select(Service).where(Service.type.in_(list(REGISTRY))))).scalars().all()
    up = set((await db.execute(select(ServiceState.service_id).where(
        ServiceState.service_id.in_([s.id for s in services]), ServiceState.status == "up"))).scalars())
    own = {s.id for s in services if s.id in up and own_check(s.check)}
    # Verbinding teruggeven vóór de (soms trage) API's van de integraties: de services zijn al geladen.
    await db.close()
    sem = asyncio.Semaphore(10)

    async def one(s: Service):
        data = await _summary_within(s, sem)
        return s.id, soften_status(data, REGISTRY[s.type].label) if s.id in own else data

    return {str(sid): data for sid, data in await asyncio.gather(*(one(s) for s in services))}


# Zo lang wacht /api/widgets op één tegel (onder overzicht.WIDGETS_BUDGET, zodat de snelle tegels vers zijn). Wie
# trager is (een node die niet antwoordt), krijgt zijn vorige stand (stale) of anders "te traag"; zijn berekening
# loopt door en vult de cache, zodat hij bij de volgende ronde (het dashboard vraagt elke minuut) er wel is.
WIDGET_TIMEOUT = 6.0
# service_id -> de laatste samenvatting zonder fout, voor een tegel die te traag is.
_last_good: dict[int, dict] = {}
# (service_id, vingerafdruk) -> de lopende berekening van de samenvatting, zodat een trage tegel niet bij elke ronde opnieuw start.
_running: dict[int, asyncio.Task] = {}


async def _summary_within(s: Service, sem: asyncio.Semaphore) -> dict:
    # Per tegel én zijn instellingen: na een wijziging (andere link, sleutel) niet aansluiten bij een berekening die
    # nog de oude tegel las.
    key = (s.id, _fingerprint(s))
    task = _running.get(key)
    if task is None or task.done():
        async def run() -> dict:
            async with sem:
                return await _cached(s, "summary", SUMMARY_TTL, _fields)
        task = _running[key] = asyncio.create_task(run())
        task.add_done_callback(lambda t, k=key: _running.pop(k, None) if _running.get(k) is t else None)
    try:
        data = await asyncio.wait_for(asyncio.shield(task), WIDGET_TIMEOUT)
    except TimeoutError:
        if s.id in _last_good:
            return {**_last_good[s.id], "stale": True}
        return {"error": f"Te traag (meer dan {WIDGET_TIMEOUT:.0f} s): volgt bij de volgende ronde", "slow": True}
    if "error" not in data:
        _last_good[s.id] = data
    return data


def own_check(check: dict | None) -> bool:
    """Kijkt de homepage zelf (ping, tcp, http, ...) en niet via de API van de integratie?"""
    c = check or {}
    return bool(c.get("type")) and c.get("type") not in ("api", "push") and not c.get("paused")


def soften_status(data: dict, source: str) -> dict:
    """Een veld "Status: Down" van de integratie (bv. ClusterForge) terwijl de eigen check van de homepage de tegel
    gezond ziet: dan stond er "2.2 ms" naast "Status Down". De eigen check wint voor de kleur van de tegel; het veld
    blijft, als waarschuwing met de bron erbij, zodat je ziet dat de bron iets anders zegt."""
    fields = data.get("fields")
    if not fields:
        return data
    out = []
    for f in fields:
        if str(f.get("label") or "").strip().lower() == "status" and f.get("level") == "err":
            f = {**f, "label": f"{source}", "level": "warn",
                 "title": f"{source} zegt {f.get('value')}, maar de eigen check van de homepage krijgt antwoord."}
        out.append(f)
    return {**data, "fields": out}


async def _fields(i: Integration) -> dict:
    fields = await i.summary()
    # Eigen calls op een ingebouwde integratie (bv. een extra endpoint van Proxmox) komen erachter.
    if i.calls and not isinstance(i, RestApi):
        fields = (fields + await calls.tile_fields(i))[:calls.MAX_TILE_FIELDS + 4]
    return {"fields": fields}


async def _detail(i: Integration) -> dict:
    data = await i.detail()
    if i.calls and not isinstance(i, RestApi):
        data = {**data, "sections": [*data.get("sections", []), *await calls.sections(i)]}
    return data


async def _extra_sections(db: AsyncSession, s: Service) -> list[dict]:
    """Wat de homepage zelf bijhoudt over een tegel en niet uit zijn API komt. Ronde 10 nr. 4: de laatste failovers
    van een ClusterForge-cluster (uit het beheer, monitoring/clusterforge_sync.py)."""
    cluster = str((s.config or {}).get("cluster") or "") if s.type == "clusterforge" else ""
    if not cluster:
        return []
    from .. import clusterforge_sync
    st = await db.get(AppState, clusterforge_sync.STATE_KEY)
    value = (st.value if st is not None else None) or {}
    if not value.get("service_id"):
        return []
    return [clusterforge_sync.failover_section(value.get("failover_log"), cluster)]


@router.get("/services/{service_id}/integration")
async def integration_detail(service_id: int, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    s = await _service(db, service_id)
    if s.type not in REGISTRY:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Deze service heeft geen integratie")
    extra = await _extra_sections(db, s)
    await db.close()
    data = await _cached(s, "detail", DETAIL_TTL, _detail)
    if extra:
        data = {**data, "sections": [*data.get("sections", []), *extra]}
    api = s.__dict__.get("api")
    return {"label": REGISTRY[s.type].label + (f" · {api.name}" if api else ""), "api_id": s.api_id, **data}


class ActionIn(BaseModel):
    action: str = Field(max_length=40)
    params: dict = Field(default_factory=dict)


@router.post("/services/{service_id}/integration/action", dependencies=[outside.guard("acties")])
async def integration_action(service_id: int, data: ActionIn, request: Request,
                             user: User = Depends(recent_auth), db: AsyncSession = Depends(get_db)):
    s = await _service(db, service_id)
    try:
        integ = _integration(s)
        if data.action.startswith("call:"):
            message = await calls.action(integ, data.action)
        elif data.action not in integ.actions:
            raise IntegrationError("Onbekende actie")
        else:
            message = await integ.action(data.action, data.params)
    except IntegrationError as e:
        await audit(db, request, user, "integration_action_failed", service=s.name, op=data.action, error=str(e))
        await db.commit()
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(e)) from e
    await audit(db, request, user, "integration_action", service=s.name, op=data.action, params=data.params)
    notify(db, f"{s.name}: {message}", level="info", source="actie", service_id=s.id)
    await db.commit()
    for kind in ("detail", "summary", "actions"):
        _cache.pop((s.id, kind), None)
        _since[(s.id, kind)] = time.monotonic()
    return {"ok": True, "message": message}


@router.get("/actions")
async def quick_actions(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    """Alle acties van alle integraties, voor de zoekbalk. Uitvoeren gaat via de actie-endpoint hierboven."""
    services = (await db.execute(select(Service).where(or_(
        Service.type.in_([n for n, c in REGISTRY.items() if c.actions]), Service.api_id.is_not(None))))).scalars().all()
    every = (await db.execute(select(Service))).scalars().all()
    await db.close()
    sem = asyncio.Semaphore(10)

    async def one(s: Service):
        async with sem:
            data = await _cached(s, "actions", ACTIONS_TTL, _actions)
            return [{**a, "service_id": s.id, "service": s.name} for a in data.get("items", [])]

    out = [a for chunk in await asyncio.gather(*(one(s) for s in services)) for a in chunk]
    # Wake-on-LAN voor elke service met een MAC-adres (bv. de HP-nodes).
    for s in every:
        if normalize_mac(str((s.config or {}).get("mac") or "")):
            out.append({"id": "wol", "label": "wekken (Wake-on-LAN)", "target": s.name, "service_id": s.id,
                        "service": s.name, "endpoint": f"/services/{s.id}/wol", "confirm": True})
    return out


async def _actions(i: Integration) -> dict:
    # Eigen acties uit API-beheer staan vast: daarvoor hoeft niets opgevraagd te worden.
    own = [{"id": f"call:{c['id']}", "label": c["name"], "confirm": bool(c["confirm"]), "danger": c["method"] == "DELETE"}
           for c in i.calls if c["show"] == "action"]
    return {"items": [*(await i.quick_actions() if i.actions else []), *own]}


# --- NPM: proxy hosts als tegels importeren ------------------------------------

def _norm(url: str | None) -> str | None:
    if not url:
        return None
    p = urlsplit(url)
    return (p.hostname or "").lower() or None


async def _npm(db: AsyncSession, service_id: int) -> NginxProxyManager:
    s = await _service(db, service_id)
    if s.type != "npm":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Dit is geen NPM-service")
    return _integration(s)


@router.get("/services/{service_id}/npm/hosts")
async def npm_hosts(service_id: int, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    try:
        hosts = await (await _npm(db, service_id)).proxy_hosts()
    except IntegrationError as e:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(e)) from e
    known = {_norm(u) for u in (await db.execute(select(Service.url))).scalars()}
    out = []
    for h in hosts:
        url = host_url(h)
        if not url:
            continue
        name = urlsplit(url).hostname.split(".")[0]
        out.append({"url": url, "name": name, "enabled": bool(h.get("enabled")), "exists": _norm(url) in known,
                    "forward": f"{h.get('forward_host')}:{h.get('forward_port')}"})
    return sorted(out, key=lambda x: x["name"])


class NpmImportIn(BaseModel):
    group_id: int
    hosts: list[dict] = Field(max_length=500)
    monitor: bool = True


@router.post("/services/{service_id}/npm/import")
async def npm_import(service_id: int, data: NpmImportIn, request: Request,
                     user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    await _npm(db, service_id)
    if await db.get(Group, data.group_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Groep niet gevonden")
    known = {_norm(u) for u in (await db.execute(select(Service.url))).scalars()}
    pos = (await db.execute(select(func.coalesce(func.max(Service.position), -1))
                            .where(Service.group_id == data.group_id))).scalar_one() + 1
    added = 0
    for h in data.hosts:
        url, name = str(h.get("url") or ""), str(h.get("name") or "").strip()[:80]
        if not url.startswith(("http://", "https://")) or not name or _norm(url) in known:
            continue
        known.add(_norm(url))
        db.add(Service(group_id=data.group_id, name=name, url=url[:500], icon=f"{name.lower()}.png", position=pos,
                       type="link", config={},
                       check={"type": "http", "interval": 60} if data.monitor else {}))
        pos += 1
        added += 1
    if added:
        await record_revision(db, user, f"{added} services geïmporteerd uit NPM")
        await audit(db, request, user, "npm_import", added=added)
    await db.commit()
    return {"added": added}


# --- ClusterForge: een tegel per cluster ---------------------------------------------

async def _clusterforge(db: AsyncSession, service_id: int) -> tuple[Service, ClusterForge]:
    s = await _service(db, service_id)
    if s.type != "clusterforge":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Dit is geen ClusterForge-tegel")
    integ = _integration(s)
    if not isinstance(integ, ClusterForge):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Dit is geen ClusterForge-tegel")
    return s, integ


def _cf_keys(services) -> set[str]:
    """Clusters die al een eigen tegel hebben (slug, naam of id, zonder hoofdletters)."""
    return {str((x.config or {}).get("cluster") or "").strip().lower() for x in services
            if x.type == "clusterforge" and (x.config or {}).get("cluster")}


@router.get("/services/{service_id}/clusterforge/clusters")
async def clusterforge_clusters(service_id: int, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    _, integ = await _clusterforge(db, service_id)
    known = _cf_keys((await db.execute(select(Service).where(Service.type == "clusterforge"))).scalars())
    try:
        rows = await integ.clusters()
    except IntegrationError as e:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(e)) from e
    out = []
    for c in rows:
        keys = {str(c.get(k) or "").lower() for k in ("slug", "name", "id")} - {""}
        out.append({"slug": c.get("slug"), "name": c.get("name"), "status": c.get("status"),
                    "status_label": c.get("status_label"), "ok": bool(c.get("ok")), "url": integ.link(c.get("url")),
                    "exists": bool(keys & known)})
    return sorted(out, key=lambda x: str(x["name"] or "").lower())


class ClusterForgeImportIn(BaseModel):
    group_id: int
    clusters: list[str] = Field(max_length=200)
    monitor: bool = True


@router.post("/services/{service_id}/clusterforge/import")
async def clusterforge_import(service_id: int, data: ClusterForgeImportIn, request: Request,
                              user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    """Een tegel per gekozen cluster, met dezelfde API (of dezelfde url en sleutels) als de ClusterForge-tegel.
    De check van zo'n tegel wordt rood zolang het cluster niet in orde is; hij hangt af van de ClusterForge-tegel,
    zodat een storing van ClusterForge zelf één melding blijft."""
    parent, integ = await _clusterforge(db, service_id)
    if await db.get(Group, data.group_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Groep niet gevonden")
    try:
        rows = {str(c.get("slug")): c for c in await integ.clusters()}
    except IntegrationError as e:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(e)) from e
    known = _cf_keys((await db.execute(select(Service).where(Service.type == "clusterforge"))).scalars())
    pos = (await db.execute(select(func.coalesce(func.max(Service.position), -1))
                            .where(Service.group_id == data.group_id))).scalar_one() + 1
    # Instellingen van de ClusterForge-tegel zelf (url, link, insecure), zonder de keuze van cluster of SOC.
    # De url van de API altijd in de instellingen: de url van de nieuwe tegel zelf is de link naar het cluster.
    base = {**{k: v for k, v in (parent.config or {}).items() if k not in ("cluster", "soc")}, "url": integ.base}
    added = 0
    for slug in data.clusters:
        c = rows.get(str(slug))
        if c is None or str(slug).lower() in known:
            continue
        known.add(str(slug).lower())
        db.add(Service(group_id=data.group_id, name=str(c.get("name") or slug)[:80], url=(integ.link(c.get("url")) or "")[:500] or None,
                       icon="mdi-server-network", position=pos, type="clusterforge",
                       config={**({} if parent.api_id else base), "cluster": str(slug)},
                       secrets=None if parent.api_id else parent.secrets, api_id=parent.api_id, parent_id=parent.id,
                       check={"type": "api", "interval": 60} if data.monitor else {}))
        pos += 1
        added += 1
    if added:
        await record_revision(db, user, f"{added} ClusterForge-clusters als tegel toegevoegd")
        await audit(db, request, user, "clusterforge_import", added=added)
    await db.commit()
    return {"added": added}


# --- Containers van een Portainer-tegel, voor de container-check ------------------

@router.get("/services/{pid}/containers")
async def portainer_containers(pid: int, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    from ..monitoring.integrationchecks import is_portainer, list_containers

    if not is_portainer(await _service(db, pid)):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Dit is geen Portainer-tegel")
    try:
        return await list_containers(db, pid, clients)
    except IntegrationError as e:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(e)) from e
