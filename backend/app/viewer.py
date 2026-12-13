"""Alleen-lezen account (verbeterplan ronde 3, stap 4): voor huisgenoten die willen zien of Plex of Home Assistant
werkt, zonder acties, terminal of instellingen.

Een kijker (User.role == "kijker") mag alleen wat hieronder staat: de pagina's en tegels, hun status en hun
geschiedenis, en zijn eigen wachtwoord en sessies. Alles anders geeft 403, ook wat later bijkomt: de lijst is wat mag,
niet wat niet mag. deps.current_user past ze toe op elk verzoek met een sessie.

De tegels krijgt een kijker zonder hun instellingen (adressen van API's, headers, notities): alleen naam, url,
icoon en het soort check.

Per kijker kan de beheerder de pagina's kiezen die hij ziet (ronde 7 nr. 3, AppState PAGES_KEY: {user_id: [page_id]}).
Niets gekozen = alle pagina's. Dan krijgt hij ook alleen de status, de geschiedenis en de favorieten van de tegels op
die pagina's.
"""

import re

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import AppState, Group, Page, Service

ADMIN = "admin"
KIJKER = "kijker"
ROLES = (ADMIN, KIJKER)

# (methode, pad): wat een kijker mag. Paden zonder /api-voorvoegsel worden niet aanvaard.
ALLOWED = [
    ("GET", re.compile(r"^/api/layout$")),
    ("GET", re.compile(r"^/api/overzicht$")),
    ("GET", re.compile(r"^/api/services/\d+/history$")),
    ("GET", re.compile(r"^/api/version$")),
    # Dezelfde achtergrond en hetzelfde thema als de beheerder.
    ("GET", re.compile(r"^/api/achtergrond(/beeld/[0-9a-f]+)?$")),
    ("GET", re.compile(r"^/api/thema$")),
    # Hetzelfde logo en dezelfde accentkleur (plugin Huisstijl).
    ("GET", re.compile(r"^/api/huisstijl(/logo/[0-9a-f]+)?$")),
    ("GET", re.compile(r"^/api/plugins$")),
    ("GET", re.compile(r"^/api/klokweer$")),
    # Zijn eigen taal (niet de standaard van de installatie).
    ("GET", re.compile(r"^/api/taal$")),
    ("PUT", re.compile(r"^/api/taal$")),
    # Eigen favorieten (alleen tegels die hij toch al ziet).
    ("GET", re.compile(r"^/api/favorieten$")),
    ("PUT", re.compile(r"^/api/favorieten$")),
    ("POST", re.compile(r"^/api/version/seen$")),
    ("GET", re.compile(r"^/api/auth/sessions$")),
    ("DELETE", re.compile(r"^/api/auth/sessions/[A-Za-z0-9_-]+$")),
    ("POST", re.compile(r"^/api/auth/sessions/revoke-others$")),
    ("POST", re.compile(r"^/api/auth/password$")),
    ("POST", re.compile(r"^/api/auth/reauth$")),
]
# Zonder current_user (inloggen, 2FA instellen, uitloggen, Authentik koppelen) of zonder sessie (webhooks, push).
ALWAYS = re.compile(r"^/api/(auth/(state|setup|login|logout|herstel|password/nieuw|totp/enroll|totp/enable)"
                    r"|auth/oidc(/start|/callback|/link)?|push/.*|hooks/.*|healthz|openbaar/.*)$")
# Delen van /api/overzicht voor een kijker: alleen de status van de tegels.
DELEN = ("status",)
# tags (ronde 21 nr. 7): om met #tag te zoeken; alleen van de pagina's die de kijker mag zien.
SERVICE_KEYS = ("id", "group_id", "name", "description", "url", "icon", "position", "parent_id", "maintenance_until",
                "tags")
# Wat een kijker van de status van een tegel krijgt: niet de foutmelding, notitie, back-up of check van buitenaf.
STATUS_KEYS = ("status", "since", "last_check", "latency_ms", "uptime_24h", "spark", "maintenance_until", "paused",
               "fail_count", "down_after", "stale")
TAGS_KEY = "kijker_tags"
PAGES_KEY = "kijker_paginas"

DENIED = "Alleen-lezen account: dit kan alleen een beheerder"


def is_viewer(user) -> bool:
    return getattr(user, "role", ADMIN) == KIJKER


def allowed(method: str, path: str) -> bool:
    return any(m == method and rx.fullmatch(path) for m, rx in ALLOWED)


def guard_allows(method: str, path: str) -> bool:
    """Voor de controle op elk verzoek (deps.viewer_guard): de frontend zelf, de loginweg, en wat allowed() toelaat."""
    return not path.startswith("/api") or bool(ALWAYS.fullmatch(path)) or allowed(method, path)


def service(s: dict) -> dict:
    """Een tegel zoals een kijker hem krijgt: geen instellingen, geheimen of notities."""
    out = {k: s.get(k) for k in SERVICE_KEYS}
    out["type"] = "link"
    check = s.get("check") or {}
    out["check"] = {"type": check.get("type")} if check.get("type") else {}
    if check.get("paused"):
        out["check"]["paused"] = True
    out["config"] = {}
    out["secret_keys"] = []
    return out


def pages(pages: list[dict]) -> list[dict]:
    for p in pages:
        for g in p.get("groups") or []:
            g["services"] = [service(s) for s in g.get("services") or []]
    return pages


async def chosen_pages(db: AsyncSession) -> dict[str, list[int]]:
    """{user_id als tekst: [page_id]} zoals de beheerder ze koos."""
    row = await db.get(AppState, PAGES_KEY)
    return dict(row.value or {}) if row else {}


async def page_ids(db: AsyncSession, user) -> set[int] | None:
    """De pagina's die deze kijker ziet; None = alle (een beheerder, of een kijker zonder keuze). Een gekozen pagina
    die intussen weg is, telt niet; is er geen enkele meer, dan ziet hij niets (niet ineens alles)."""
    if not is_viewer(user):
        return None
    ids = (await chosen_pages(db)).get(str(user.id))
    # Ronde 29 nr. 2: een API-token beperkt tot pagina's ziet alleen die, en nooit meer dan het account zelf.
    tok = getattr(user, "token_paginas", None)
    if tok is not None:
        ids = [i for i in tok if not ids or i in ids]
        return set((await db.execute(select(Page.id).where(Page.id.in_(ids)))).scalars()) if ids else set()
    if not ids:
        return None
    return set((await db.execute(select(Page.id).where(Page.id.in_(ids)))).scalars())


async def chosen_tags(db: AsyncSession) -> dict[str, list[str]]:
    """{user_id als tekst: [tag]} (plugin Tegels per groep)."""
    row = await db.get(AppState, TAGS_KEY)
    return dict(row.value or {}) if row else {}


async def tag_filter(db: AsyncSession, user) -> set[str] | None:
    """Plugin Tegels per groep (Jonas, 2026-12-07): de tags die deze kijker ziet (kleine letters), of None = geen
    beperking (een beheerder, de plugin uit, of geen tags gekozen). Een kijker komt van een Authentik-groep (⚿ →
    authentik: groep → account), dus zo ziet elke groep zijn eigen tegels."""
    if not is_viewer(user):
        return None
    from . import plugins

    tags = (await chosen_tags(db)).get(str(user.id))
    if not tags or not await plugins.enabled(db, "groeptegels"):
        return None
    return {t.lower() for t in tags}


def tile_matches(tags: set[str] | None, service_tags) -> bool:
    return tags is None or any(str(t).lower() in tags for t in service_tags or [])


async def service_ids(db: AsyncSession, user) -> set[int] | None:
    pages = await page_ids(db, user)
    tags = await tag_filter(db, user)
    if pages is None and tags is None:
        return None
    q = select(Service.id, Service.tags).join(Group, Service.group_id == Group.id)
    if pages is not None:
        if not pages:
            return set()
        q = q.where(Group.page_id.in_(pages))
    return {sid for sid, stags in (await db.execute(q)).all() if tile_matches(tags, stags)}


async def status(db: AsyncSession, user, out: dict) -> dict:
    """De status zoals een kijker ze krijgt: alleen zijn tegels, en per tegel alleen STATUS_KEYS."""
    ids = await service_ids(db, user)
    return {sid: {k: v[k] for k in STATUS_KEYS if k in v} for sid, v in out.items()
            if ids is None or (sid.isdigit() and int(sid) in ids)}
