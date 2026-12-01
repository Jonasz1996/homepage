"""Lezen, bewaren en terugzetten van de volledige layout (pagina's, groepen, services)."""

from datetime import datetime, timezone

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from .config import get_settings
from .models import ApiConnection, Group, Page, Revision, Service, User
from .schemas import PageOut, ServiceOut, clean_tags
from .security import decrypt_json

SERVICE_FIELDS = ("id", "name", "description", "url", "icon", "position", "type", "check", "config", "secrets",
                  "parent_id", "notes", "api_id", "tags")


async def load_pages(db: AsyncSession) -> list[Page]:
    stmt = (
        select(Page)
        .options(selectinload(Page.groups).selectinload(Group.services))
        .order_by(Page.position, Page.id)
        .execution_options(populate_existing=True)
    )
    return list((await db.execute(stmt)).scalars())


def service_out(s: Service) -> ServiceOut:
    out = ServiceOut.model_validate(s)
    out.secret_keys = sorted(decrypt_json(s.secrets)) if s.secrets else []
    return out


def pages_out(pages: list[Page]) -> list[dict]:
    result = []
    for p in pages:
        page = PageOut.model_validate(p).model_dump()
        for g_out, g in zip(page["groups"], p.groups):
            g_out["services"] = [service_out(s).model_dump() for s in g.services]
        result.append(page)
    return result


def snapshot(pages: list[Page]) -> dict:
    """Volledige kopie inclusief (versleutelde) secrets, om te kunnen terugzetten."""
    return {
        "pages": [
            {
                "id": p.id, "name": p.name, "icon": p.icon, "position": p.position,
                "groups": [
                    {
                        "id": g.id, "name": g.name, "icon": g.icon, "position": g.position,
                        "collapsed": g.collapsed,
                        "services": [{f: getattr(s, f) for f in SERVICE_FIELDS} for s in g.services],
                    }
                    for g in p.groups
                ],
            }
            for p in pages
        ]
    }


async def record_revision(db: AsyncSession, user: User | None, summary: str) -> None:
    await db.flush()
    db.add(Revision(user_id=user.id if user else None, summary=summary[:255],
                    snapshot=snapshot(await load_pages(db))))
    await db.flush()
    keep = get_settings().revisions_keep
    old_ids = (await db.execute(
        select(Revision.id).order_by(Revision.id.desc()).offset(keep)
    )).scalars().all()
    if old_ids:
        await db.execute(delete(Revision).where(Revision.id.in_(old_ids)))


async def restore_snapshot(db: AsyncSession, snap: dict) -> list[str]:
    """Zet de layout terug zonder services te verwijderen die blijven bestaan,
    zodat hun monitoring-historiek bewaard blijft. Geeft de tegels terug waarvan de check daardoor stil valt
    (gepauzeerd, verwijderd, meldingen uit, onder een ouder die down of in onderhoud is, of terug in een groep met
    gepland onderhoud, nu of later; zonder eigen check: wat eronder hangt)."""
    from .monitoring.engine import (active, group_silencing, identity, parent_silencing, reset_state, restarts,
                                    silencing)
    silenced = []
    changed = []
    page_ids, group_ids, service_ids = set(), set(), set()
    for p in snap["pages"]:
        page_ids.add(p["id"])
        await db.merge(Page(id=p["id"], name=p["name"], icon=p.get("icon"), position=p["position"]))
    await db.flush()
    for p in snap["pages"]:
        for g in p["groups"]:
            group_ids.add(g["id"])
            await db.merge(Group(id=g["id"], page_id=p["id"], name=g["name"], icon=g.get("icon"),
                                 position=g["position"], collapsed=g.get("collapsed", False)))
    await db.flush()
    parents = {}
    # Een API die intussen verwijderd is: de tegel wordt weer een gewone snelkoppeling.
    apis = set((await db.execute(select(ApiConnection.id))).scalars())
    # Een nieuwe ouder die nu down of in onderhoud is, legt de check ook stil, net als een andere groep met gepland
    # onderhoud. Eerst, met de afhankelijkheden en groepen van nu: hieronder staan de afhankelijkheden even
    # allemaal op leeg.
    olds = [(g["id"], s) for p in snap["pages"] for g in p["groups"] for s in g["services"]]
    ids = {s["id"] for _, s in olds}
    quiet = set()
    for gid, s in olds:
        now, parent = await db.get(Service, s["id"]), s.get("parent_id")
        if now is not None and ((parent in ids and await parent_silencing(db, now, s.get("check"), parent))
                                or await group_silencing(db, now, s.get("check"), gid)):
            quiet.add(now.id)
    for p in snap["pages"]:
        for g in p["groups"]:
            for s in g["services"]:
                service_ids.add(s["id"])
                parents[s["id"]] = s.get("parent_id")
                fields = {f: s.get(f) for f in SERVICE_FIELDS if f != "parent_id"}
                fields["tags"] = clean_tags(fields.get("tags") or [])  # oudere versies hadden geen tags
                if fields["api_id"] is not None and fields["api_id"] not in apis:
                    fields["api_id"], fields["type"] = None, "link"
                now = await db.get(Service, s["id"])
                if now is not None:
                    if silencing(now.check, fields.get("check")) or now.id in quiet:
                        silenced.append(now.name)
                    if identity(now.check, now.url) != identity(fields.get("check"), fields.get("url")):
                        await reset_state(db, now.id)
                    if restarts(now.check, fields.get("check")):
                        changed.append(now.id)
                await db.merge(Service(group_id=g["id"], parent_id=None, **fields))
    await db.flush()
    stamp = datetime.now(timezone.utc)
    for sid in changed:
        (await db.get(Service, sid)).check_changed_at = stamp
    # Afhankelijkheden pas zetten als alle services bestaan.
    for sid, parent in parents.items():
        if parent in service_ids:
            (await db.get(Service, sid)).parent_id = parent
    # Tegels die de oude versie niet had, verdwijnen: met een lopende check is dat ook de bewaking stilleggen.
    gone = (await db.execute(select(Service.name, Service.check).where(Service.id.not_in(service_ids or {-1})))).all()
    silenced += [name for name, check in gone if active(check)]
    await db.flush()
    # Eerst services, dan groepen, dan pagina's: wat verplaatst werd, hangt al onder de juiste ouder.
    await db.execute(delete(Service).where(Service.id.not_in(service_ids or {-1})))
    await db.execute(delete(Group).where(Group.id.not_in(group_ids or {-1})))
    await db.execute(delete(Page).where(Page.id.not_in(page_ids or {-1})))
    await db.flush()
    return silenced


DIFF_MAX = 60


def _index(snap: dict | None) -> tuple[dict, dict, dict]:
    """(pagina's, groepen, services) per id uit een snapshot; groepen en services met de naam van hun ouder."""
    pages, groups, services = {}, {}, {}
    for p in (snap or {}).get("pages") or []:
        pages[p["id"]] = p
        for g in p.get("groups") or []:
            groups[g["id"]] = {**g, "page": p.get("name")}
            for s in g.get("services") or []:
                services[s["id"]] = {**s, "group": g.get("name"), "_gid": g["id"]}
    return pages, groups, services


def _check_text(c: dict | None) -> str:
    if not c or not c.get("type"):
        return "geen"
    return f"{c['type']} {c.get('target') or ''}".strip() + (" (gepauzeerd)" if c.get("paused") else "")


def layout_diff(old: dict | None, new: dict | None) -> list[str]:
    """Ronde 22 nr. 1: wat er tussen twee versies veranderde, in gewone zinnen (hoogstens DIFF_MAX)."""
    op, og, os_ = _index(old)
    np, ng, ns = _index(new)
    out: list[str] = []
    for kind, a, b in (("pagina", op, np), ("groep", og, ng)):
        out += [f"{kind} {b[i]['name']} erbij" for i in b if i not in a]
        out += [f"{kind} {a[i]['name']} weg" for i in a if i not in b]
        out += [f"{kind} {a[i]['name']} heet nu {b[i]['name']}" for i in b if i in a and a[i]["name"] != b[i]["name"]]
    out += [f"tegel {ns[i]['name']} erbij in {ns[i]['group']}" for i in ns if i not in os_]
    out += [f"tegel {os_[i]['name']} weg uit {os_[i]['group']}" for i in os_ if i not in ns]
    for i in ns:
        if i not in os_:
            continue
        a, b = os_[i], ns[i]
        name = b["name"]
        if a["name"] != b["name"]:
            out.append(f"tegel {a['name']} heet nu {b['name']}")
        if a["_gid"] != b["_gid"]:
            out.append(f"{name} verplaatst van {a['group']} naar {b['group']}")
        if (a.get("url") or "") != (b.get("url") or ""):
            out.append(f"{name}: URL {b.get('url') or 'leeg'}")
        if _check_text(a.get("check")) != _check_text(b.get("check")):
            out.append(f"{name}: check {_check_text(b.get('check'))}")
        ta, tb = a.get("tags") or [], b.get("tags") or []
        if ta != tb:
            plus = [t for t in tb if t not in ta]
            minus = [t for t in ta if t not in tb]
            out.append(f"{name}: tags" + "".join(f" +{t}" for t in plus) + "".join(f" -{t}" for t in minus))
    if len(out) > DIFF_MAX:
        out = [*out[:DIFF_MAX], f"... en nog {len(out) - DIFF_MAX}"]
    return out
