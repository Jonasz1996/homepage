import hashlib
import json
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import outside, tilestate, viewer
from ..db import get_db
from ..deps import audit, confirm_silence, current_session, current_user, notify, recent_auth
from ..integrations import REGISTRY
from ..layout import layout_diff, load_pages, pages_out, record_revision, restore_snapshot, service_out, snapshot
from ..models import ApiConnection, Group, Page, Revision, Service, Session, User
from ..monitoring import buitencheck
from ..monitoring.engine import active, group_silencing, identity, parent_silencing, reset_state, restarts, silencing
from ..schemas import GroupIn, OrderIn, PageIn, ServiceIn
from ..security import decrypt_json, encrypt_json

router = APIRouter(prefix="/api", tags=["layout"])


async def _guard_removal(db: AsyncSession, request: Request, sess: Session, user: User, services: list[Service]) -> None:
    """Een tegel met een lopende check (van binnenuit, of van buitenaf als die draait) verwijderen legt de bewaking stil,
    net als pauzeren: dat vraagt een recente 2FA en geeft een melding (ook op je gsm). Anders zou een gestolen sessie de
    check gewoon weggooien."""
    outside_ids = set(await buitencheck.running(db)) if services else set()
    names = sorted(s.name for s in services if active(s.check) or s.id in outside_ids)
    if not names:
        return
    await recent_auth(sess, user)
    await audit(db, request, user, "check_silenced", what="check verwijderd", services=names[:20])
    notify(db, f"Check verwijderd: {', '.join(names[:5])}" + (" …" if len(names) > 5 else ""),
           "Was jij dit niet, kijk dan in ⚿ naar de sessies.", level="warn", source="auth")


async def _get(db: AsyncSession, model, obj_id: int):
    obj = await db.get(model, obj_id)
    if obj is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{model.__name__} {obj_id} niet gevonden")
    return obj


async def _next_position(db: AsyncSession, column, parent_col=None, parent_id=None) -> int:
    stmt = select(func.coalesce(func.max(column), -1))
    if parent_col is not None:
        stmt = stmt.where(parent_col == parent_id)
    return (await db.execute(stmt)).scalar_one() + 1


def _matches(header: str | None, etag: str) -> bool:
    """If-None-Match: één of meer ETags; zwak of sterk maakt niet uit (nginx maakt een ETag zwak bij gzip)."""
    if not header:
        return False
    want = etag.removeprefix("W/")
    return any(t.strip() == "*" or t.strip().removeprefix("W/") == want for t in header.split(","))


@router.get("/layout")
async def get_layout(request: Request, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    """De indeling. Met een ETag (ronde 2 nr. 9): verandert er niets, dan 304 zonder JSON. De browser stuurt
    If-None-Match zelf mee en geeft fetch() dan het bewaarde antwoord."""
    out = pages_out(await load_pages(db))
    if viewer.is_viewer(user):
        # Alleen de pagina's die de beheerder voor deze kijker koos (ronde 7 nr. 3).
        keep = await viewer.page_ids(db, user)
        out = viewer.pages([p for p in out if keep is None or p["id"] in keep])
        tags = await viewer.tag_filter(db, user)
        if tags is not None:
            for p in out:
                for g in p.get("groups") or []:
                    g["services"] = [x for x in g.get("services") or [] if viewer.tile_matches(tags, x.get("tags"))]
                p["groups"] = [g for g in p.get("groups") or [] if g["services"]]
    body = json.dumps(jsonable_encoder({"pages": out}),
                      ensure_ascii=False, separators=(",", ":")).encode()
    # Per gebruiker: een kijker ziet minder, en een gedeelde cache mag het nooit bewaren.
    etag = 'W/"' + hashlib.sha256(f"{user.id}:".encode() + body).hexdigest()[:32] + '"'
    # Authorization: een API-token (ronde 27) ziet minder dan de sessie in dezelfde browser.
    headers = {"ETag": etag, "Cache-Control": "private, no-cache", "Vary": "Cookie, Authorization"}
    if _matches(request.headers.get("if-none-match"), etag):
        return Response(status_code=304, headers=headers)
    return Response(body, media_type="application/json", headers=headers)


# --- Pagina's ---------------------------------------------------------------

@router.post("/pages", status_code=201)
async def create_page(data: PageIn, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    page = Page(**data.model_dump(), position=await _next_position(db, Page.position))
    db.add(page)
    await record_revision(db, user, f"Pagina '{page.name}' toegevoegd")
    await db.commit()
    return {"id": page.id}


@router.patch("/pages/{page_id}")
async def update_page(page_id: int, data: PageIn, user: User = Depends(current_user),
                      db: AsyncSession = Depends(get_db)):
    page = await _get(db, Page, page_id)
    for k, v in data.model_dump().items():
        setattr(page, k, v)
    await record_revision(db, user, f"Pagina '{page.name}' aangepast")
    await db.commit()
    return {"ok": True}


@router.delete("/pages/{page_id}")
async def delete_page(page_id: int, request: Request, sess: Session = Depends(current_session),
                      user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    page = await _get(db, Page, page_id)
    await _guard_removal(db, request, sess, user, list((await db.execute(select(Service).join(Group).where(
        Group.page_id == page_id))).scalars()))
    await db.delete(page)
    await audit(db, request, user, "page_deleted", name=page.name)
    await record_revision(db, user, f"Pagina '{page.name}' verwijderd")
    await db.commit()
    return {"ok": True}


# --- Groepen ----------------------------------------------------------------

@router.post("/groups", status_code=201)
async def create_group(data: GroupIn, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    await _get(db, Page, data.page_id)
    group = Group(**data.model_dump(),
                  position=await _next_position(db, Group.position, Group.page_id, data.page_id))
    db.add(group)
    await record_revision(db, user, f"Groep '{group.name}' toegevoegd")
    await db.commit()
    return {"id": group.id}


@router.patch("/groups/{group_id}")
async def update_group(group_id: int, data: GroupIn, user: User = Depends(current_user),
                       db: AsyncSession = Depends(get_db)):
    group = await _get(db, Group, group_id)
    await _get(db, Page, data.page_id)
    for k, v in data.model_dump().items():
        setattr(group, k, v)
    await record_revision(db, user, f"Groep '{group.name}' aangepast")
    await db.commit()
    return {"ok": True}


@router.delete("/groups/{group_id}")
async def delete_group(group_id: int, request: Request, sess: Session = Depends(current_session),
                       user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    group = await _get(db, Group, group_id)
    await _guard_removal(db, request, sess, user, list((await db.execute(select(Service).where(
        Service.group_id == group_id))).scalars()))
    await db.delete(group)
    await audit(db, request, user, "group_deleted", name=group.name)
    await record_revision(db, user, f"Groep '{group.name}' verwijderd")
    await db.commit()
    return {"ok": True}


# --- Services ---------------------------------------------------------------

def _apply_secrets(service: Service, secrets: dict[str, str | None] | None) -> None:
    if secrets is None:
        return
    current = decrypt_json(service.secrets)
    for k, v in secrets.items():
        if v in (None, ""):
            current.pop(k, None)
        else:
            current[k] = v
    service.secrets = encrypt_json(current)


async def _check_parent(db: AsyncSession, service_id: int | None, parent_id: int | None) -> None:
    """Afhankelijkheid moet bestaan en mag geen kring vormen (A hangt af van B, B van A)."""
    seen = {service_id} if service_id else set()
    cur = parent_id
    while cur:
        if cur in seen:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Deze afhankelijkheid maakt een kring")
        seen.add(cur)
        parent = await db.get(Service, cur)
        if parent is None:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Service voor afhankelijkheid bestaat niet")
        cur = parent.parent_id


async def _api_type(db: AsyncSession, data: ServiceIn) -> None:
    """Een tegel met een API uit API-beheer krijgt de soort van die API als type."""
    if data.api_id is not None:
        data.type = (await _get(db, ApiConnection, data.api_id)).kind


def _fetches(data: ServiceIn) -> bool:
    """Haalt de server voor deze tegel zelf iets op bij het adres van de tegel (een integratie zonder API uit
    API-beheer)? Dan is een nieuw of gewijzigd adres van buitenaf een actie: zie outside.require."""
    return data.type in REGISTRY and data.api_id is None


@router.post("/services", status_code=201)
async def create_service(data: ServiceIn, request: Request, sess: Session = Depends(current_session),
                         user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    await _get(db, Group, data.group_id)
    await _check_parent(db, None, data.parent_id)
    await _api_type(db, data)
    if _fetches(data):
        await outside.require(request, db, "acties", sess, user)
    service = Service(**data.model_dump(exclude={"secrets", "tags"}), tags=data.tags or [],
                      position=await _next_position(db, Service.position, Service.group_id, data.group_id))
    _apply_secrets(service, data.secrets)
    db.add(service)
    await record_revision(db, user, f"Service '{service.name}' toegevoegd")
    await db.commit()
    return {"id": service.id}


COPY = " (kopie)"



def _copy_config(src: Service) -> dict:
    """De kopie is met de hand gemaakt, niet van ClusterForge: anders zou de sync hem als de zijne beheren en
    archiveren. Dus zonder de merktekens van de ClusterForge-tegels (monitoring/clusterforge.py) en van de sync van
    de clustertegels (clusterforge_sync.MARK)."""
    from .. import clusterforge_sync
    from ..monitoring import clusterforge as cfm
    drop = {clusterforge_sync.MARK} | (set(cfm.AUTO_KEYS) if cfm.is_managed(src) else set())
    return {k: v for k, v in (src.config or {}).items() if k not in drop}


@router.post("/services/{service_id}/duplicate", status_code=201)
async def duplicate_service(service_id: int, request: Request, sess: Session = Depends(current_session),
                            user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    """Ronde 10 nr. 2: zelfde check, groep, adres, API en instellingen, met "(kopie)" achter de naam. Niet mee: het
    push-adres (een eigen tabel), de geschiedenis, notities en onderhoud."""
    src = await _get(db, Service, service_id)
    if src.type in REGISTRY and src.api_id is None:
        await outside.require(request, db, "acties", sess, user)
    name = src.name[: 80 - len(COPY)] + COPY
    copy = Service(group_id=src.group_id, name=name, description=src.description, url=src.url, icon=src.icon,
                   type=src.type, check=dict(src.check or {}),
                   config=_copy_config(src),
                   secrets=src.secrets, parent_id=src.parent_id, api_id=src.api_id, tags=list(src.tags or []),
                   position=await _next_position(db, Service.position, Service.group_id, src.group_id))
    db.add(copy)
    await record_revision(db, user, f"Service '{src.name}' gedupliceerd")
    await db.commit()
    return {"id": copy.id, "name": copy.name}


@router.get("/services/{service_id}")
async def get_service(service_id: int, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    return service_out(await _get(db, Service, service_id))


def _target(type_: str | None, url: str | None, config: dict | None) -> tuple:
    return type_, url, (config or {}).get("url")



@router.patch("/services/{service_id}")
async def update_service(service_id: int, data: ServiceIn, request: Request, sess: Session = Depends(current_session),
                         user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    service = await _get(db, Service, service_id)
    if "api_id" not in data.model_fields_set:
        data.api_id = service.api_id
    await _api_type(db, data)
    moved = _target(data.type, data.url, data.config) != _target(service.type, service.url, service.config)
    # Van buitenaf: een integratie die een ander adres krijgt, ook door ze los te koppelen van haar API (dan haalt de
    # tegel zelf op, bij zijn eigen adres).
    if _fetches(data) and (moved or service.api_id is not None):
        await outside.require(request, db, "acties", sess, user)
    # Bewaarde secrets naar een ander adres of type sturen = ze kunnen weglekken: vraagt een recente 2FA,
    # tenzij alle secrets in hetzelfde verzoek opnieuw ingegeven (of gewist) worden.
    stored = set(decrypt_json(service.secrets)) if moved and service.secrets else set()
    if stored and not stored <= set(data.secrets or {}):
        await recent_auth(sess, user)
        await audit(db, request, user, "service_target_changed", service=service.name, url=data.url,
                    type=data.type, old_url=service.url, old_type=service.type)
    await _check_parent(db, service_id, data.parent_id)
    # Een check pauzeren of zijn meldingen uitzetten is wat iemand met een gestolen sessie als eerste zou doen:
    # dat vraagt een recente 2FA, en je krijgt er een melding van (ook op je gsm). Ook de check onder een ouder hangen
    # die down of in onderhoud is, of naar een groep verplaatsen met gepland onderhoud (nu of later): dan meldt hij
    # zolang niets. Zonder eigen check geldt dat voor wat eronder hangt.
    silenced = (silencing(service.check, data.check)
                or await parent_silencing(db, service, data.check, data.parent_id)
                or await group_silencing(db, service, data.check, data.group_id))
    if silenced:
        await recent_auth(sess, user)
        await audit(db, request, user, "check_silenced", service=service.name, what=silenced)
        notify(db, f"{silenced[:1].upper()}{silenced[1:]}: {service.name}",
               "Was jij dit niet, kijk dan in ⚿ naar de sessies.", level="warn", source="auth", service_id=service.id)
    if identity(service.check, service.url) != identity(data.check, data.url):
        await reset_state(db, service.id)
    restarted = restarts(service.check, data.check)
    if data.group_id != service.group_id:
        await _get(db, Group, data.group_id)
        service.position = await _next_position(db, Service.position, Service.group_id, data.group_id)
    # Notities worden meestal apart bewaard (zie hieronder); zonder veld blijven ze staan.
    skip = {"secrets"} if "notes" in data.model_fields_set else {"secrets", "notes"}
    if data.tags is None:  # ronde 21: zonder tags blijven ze staan
        skip.add("tags")
    for k, v in data.model_dump(exclude=skip).items():
        setattr(service, k, v)
    if restarted:
        service.check_changed_at = datetime.now(timezone.utc)
    if data.secrets is not None:
        _apply_secrets(service, data.secrets)
        await audit(db, request, user, "service_secrets_changed", service=service.name, keys=sorted(data.secrets))
    await record_revision(db, user, f"Service '{service.name}' aangepast")
    await db.commit()
    return {"ok": True}


class NotesIn(BaseModel):
    notes: str | None = Field(default=None, max_length=20000)


@router.put("/services/{service_id}/notes")
async def set_notes(service_id: int, data: NotesIn, user: User = Depends(current_user),
                    db: AsyncSession = Depends(get_db)):
    service = await _get(db, Service, service_id)
    service.notes = (data.notes or "").strip() or None
    await record_revision(db, user, f"Notities van '{service.name}' aangepast")
    await db.commit()
    return {"ok": True, "notes": service.notes}


@router.delete("/services/{service_id}")
async def delete_service(service_id: int, request: Request, sess: Session = Depends(current_session),
                         user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    service = await _get(db, Service, service_id)
    await _guard_removal(db, request, sess, user, [service])
    await db.delete(service)
    await tilestate.purge(db, {service_id})
    await audit(db, request, user, "service_deleted", name=service.name)
    await record_revision(db, user, f"Service '{service.name}' verwijderd")
    await db.commit()
    return {"ok": True}


# --- Volgorde (slepen) ------------------------------------------------------

@router.put("/layout/order")
async def set_order(data: OrderIn, request: Request, sess: Session = Depends(current_session),
                    user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    # Een tegel naar een groep slepen met gepland onderhoud (nu of later), legt zijn check (of wat eronder hangt) dan
    # stil: net als in update_service vraagt dat een recente 2FA en geeft het een melding. Eerst, vóór er iets verandert.
    for group_id, service_ids in (data.services or {}).items():
        for sid in service_ids:
            s = await _get(db, Service, sid)
            if why := await group_silencing(db, s, s.check, group_id):
                await confirm_silence(db, request, sess, user, f"{why[:1].upper()}{why[1:]}: {s.name}",
                                      "check_silenced", service_id=s.id, service=s.name, what=why)
    if data.pages is not None:
        for pos, pid in enumerate(data.pages):
            (await _get(db, Page, pid)).position = pos
    for page_id, group_ids in (data.groups or {}).items():
        await _get(db, Page, page_id)
        for pos, gid in enumerate(group_ids):
            g = await _get(db, Group, gid)
            g.page_id, g.position = page_id, pos
    for group_id, service_ids in (data.services or {}).items():
        await _get(db, Group, group_id)
        for pos, sid in enumerate(service_ids):
            s = await _get(db, Service, sid)
            s.group_id, s.position = group_id, pos
    await record_revision(db, user, "Volgorde aangepast")
    await db.commit()
    return {"ok": True}


# --- Revisies ---------------------------------------------------------------

@router.get("/revisions")
async def list_revisions(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(
        select(Revision.id, Revision.created_at, Revision.summary).order_by(Revision.id.desc()).limit(100)
    )).all()
    return [{"id": r.id, "created_at": r.created_at, "summary": r.summary} for r in rows]


@router.get("/revisions/{revision_id}/diff")
async def revision_diff(revision_id: int, tegen: Literal["vorige", "nu"] = "vorige",
                        user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    """Ronde 22 nr. 1: wat deze versie veranderde t.o.v. de vorige (de oudste bewaarde: alles is nieuw). Ronde 23 nr. 2:
    tegen=nu geeft wat terugzetten zou veranderen (van de layout van nu naar deze versie)."""
    rev = await _get(db, Revision, revision_id)
    if tegen == "nu":
        return {"id": rev.id, "previous": None, "changes": layout_diff(snapshot(await load_pages(db)), rev.snapshot)}
    prev = (await db.execute(select(Revision).where(Revision.id < revision_id).order_by(Revision.id.desc())
                             .limit(1))).scalar_one_or_none()
    return {"id": rev.id, "previous": prev.id if prev else None,
            "changes": layout_diff(prev.snapshot if prev else None, rev.snapshot)}


@router.post("/revisions/{revision_id}/restore")
async def restore_revision(revision_id: int, request: Request, sess: Session = Depends(current_session),
                           user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    rev = await _get(db, Revision, revision_id)
    label = f"Teruggezet naar versie van {rev.created_at:%d/%m %H:%M}"
    silenced = await restore_snapshot(db, rev.snapshot)
    if silenced:
        # Een oude versie terugzetten mag geen achterdeur zijn om checks stil te leggen.
        await recent_auth(sess, user)
        notify(db, f"Checks stil door een oude versie: {', '.join(silenced[:5])}"[:200],
               "Gepauzeerd, meldingen uit, of stil door een afhankelijkheid of gepland onderhoud in hun groep. Was jij "
               "dit niet, kijk dan in ⚿ naar de sessies.", level="warn", source="auth")
    await audit(db, request, user, "revision_restored", revision=revision_id)
    await record_revision(db, user, label)
    await db.commit()
    return {"ok": True}
