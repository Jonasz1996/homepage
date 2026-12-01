"""Aanmelden via forward-auth van Authentik in NPM (testronde 30/11: "forward-auth via NPM/Authentik ook op het LAN").

NPM vraagt bij elk verzoek aan Authentik of je aangemeld bent (auth_request, de outpost van Authentik) en geeft je
gebruikersnaam door in X-authentik-username. Het dashboard gelooft die header alleen samen met een geheim dat je in
NPM zet (X-Homepage-Forward-Secret): zonder dat geheim kan iedereen op het LAN die rechtstreeks naar het dashboard gaat
(bv. op het VIP) gewoon zelf een X-authentik-username meesturen.

SSO-principe (Jonas, 2026-12-01): forward-auth is een toevoeging. Een naam van Authentik komt alleen binnen op een
account waaraan hij expliciet gekoppeld is (de lijst naam=account, of een groep); nooit vanzelf op dezelfde naam, en er
wordt nooit een account aangemaakt. Een geweigerde naam verschijnt in de instellingen, met een knop om hem aan je eigen
account te koppelen. Je eigen wachtwoord en 2FA blijven altijd werken.

Klopt het geheim en hoort de naam bij een account met 2FA, dan maakt POST /api/auth/forward een gewone sessie (cookie),
zoals inloggen via Authentik met OIDC: aangemeld, maar de eerste gevaarlijke actie vraagt toch je eigen 2FA-code. Alles
daarna (terminal, van buitenaf, alleen-lezen) werkt zoals met elke andere login.

Wie thuis ook moet aanmelden: zet ⚿ → aanmelden op "altijd". Op een naam via NPM log je dan meteen in via Authentik; op
het IP (zonder NPM) met je eigen wachtwoord en 2FA als noodweg."""

import secrets
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import viewer, zonderlogin
from ..db import get_db
from ..deps import audit, client_ip, current_session, current_user, limit_ip, recent_auth
from ..models import AppState, Session, User
from ..security import decrypt, encrypt, limiter
from .auth import _start_session, first_group_login, revoke_group_sessions

router = APIRouter(prefix="/api/auth/forward", tags=["auth"])

KEY = "forward_auth"
SECRET_HEADER = "x-homepage-forward-secret"  # noqa: S105 (de naam van de header; het geheim zelf staat in de instellingen)
DEFAULT_USER_HEADER = "X-authentik-username"
GROUPS_HEADER = "X-authentik-groups"


async def _settings(db: AsyncSession) -> dict:
    st = await db.get(AppState, KEY)
    return dict(st.value) if st else {}


async def _save(db: AsyncSession, cfg: dict) -> None:
    st = await db.get(AppState, KEY)
    if st is None:
        db.add(AppState(key=KEY, value=cfg))
    else:
        st.value = cfg


def enabled(cfg: dict) -> bool:
    return bool(cfg.get("enabled") and cfg.get("secret"))


def snippet(secret: str, user_header: str = DEFAULT_USER_HEADER) -> str:
    """Wat er in NPM bij de proxy host van het dashboard bij Advanced komt, onder het blok van Authentik."""
    var = "$authentik_username" if user_header.lower() == DEFAULT_USER_HEADER.lower() else "$http_" + \
        user_header.lower().replace("-", "_")
    return (f'proxy_set_header X-Homepage-Forward-Secret "{secret}";\n'
            f"proxy_set_header {user_header} {var};\n"
            f"proxy_set_header {GROUPS_HEADER} $authentik_groups;")


@router.get("/settings")
async def read_settings(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    cfg = await _settings(db)
    return {"enabled": bool(cfg.get("enabled")), "has_secret": bool(cfg.get("secret")),
            "user_header": cfg.get("user_header") or DEFAULT_USER_HEADER, "users": cfg.get("users") or {},
            "groups": cfg.get("groups") or {}, "last": cfg.get("last"), "me": user.username,
            # Een naam die Authentik doorgaf maar aan geen account gekoppeld is (SSO-principe, 2026-12-01).
            "geweigerd": cfg.get("geweigerd")}


class SettingsIn(BaseModel):
    enabled: bool = False
    user_header: str = Field(default=DEFAULT_USER_HEADER, pattern=r"^[A-Za-z0-9-]{1,60}$")
    # Naam bij Authentik → gebruikersnaam in het dashboard. Alleen wie hier (of in een groep) staat, komt binnen.
    users: dict[str, str] = Field(default_factory=dict, max_length=20)
    # Groep bij Authentik → account hier, voor een naam die hier geen account heeft (bv. homepage-kijkers=kijker).
    groups: dict[str, str] = Field(default_factory=dict, max_length=20)
    new_secret: bool = False


@router.put("/settings")
async def put_settings(data: SettingsIn, request: Request, user: User = Depends(recent_auth),
                       sess: Session = Depends(current_session), db: AsyncSession = Depends(get_db)):
    """Aan/uit, welke header de naam draagt, en wie wie is. Met new_secret een nieuw geheim: dat komt één keer terug,
    met het stukje voor NPM (het oude werkt dan niet meer)."""
    await zonderlogin.need_login_outside(request, db, sess)
    cfg = await _settings(db)
    users = {k.strip().lower()[:64]: v.strip()[:64] for k, v in data.users.items() if k.strip() and v.strip()}
    groups = {k.strip()[:100]: v.strip()[:64] for k, v in data.groups.items() if k.strip() and v.strip()}
    known = set((await db.execute(select(func.lower(User.username)))).scalars())
    unknown = sorted({v for v in [*users.values(), *groups.values()] if v.lower() not in known})
    if unknown:
        raise HTTPException(422, f"Onbekend account: {', '.join(unknown)}")
    new = {**cfg, "enabled": data.enabled, "user_header": data.user_header, "users": users, "groups": groups}
    out: dict = {"ok": True}
    if data.new_secret or not cfg.get("secret"):
        plain = secrets.token_urlsafe(32)
        new["secret"] = encrypt(plain)
        out.update(secret=plain, snippet=snippet(plain, data.user_header))
    if data.enabled and not new.get("secret"):
        raise HTTPException(422, "Eerst een geheim maken")
    await _save(db, new)
    revoked = await revoke_group_sessions(db, "forward", cfg.get("groups") or {}, groups)
    if revoked:
        out["sessions_revoked"] = revoked
    await audit(db, request, user, "forward_auth_settings", enabled=data.enabled, new_secret="secret" in out,
                users=sorted(users), groups=sorted(groups), **({"sessions_revoked": revoked} if revoked else {}))
    await db.commit()
    return out


async def _account(db: AsyncSession, username: str) -> User | None:
    return (await db.execute(select(User).where(func.lower(User.username) == username.lower()))).scalars().first()


def groups_of(header: str) -> set[str]:
    """De groepen zoals de outpost van Authentik ze doorgeeft: gescheiden door | (of een komma)."""
    return {g.strip().lower() for g in header.replace(",", "|").split("|") if g.strip()}


async def _target(db: AsyncSession, cfg: dict, name: str, groups: set[str] = frozenset()) -> tuple[User | None, str | None]:
    """Het account voor deze naam: alleen uit de lijst (expliciet gekoppeld), nooit vanzelf op dezelfde naam. Is er
    geen, dan het account van de eerste groep (in de volgorde van de instellingen) waarin Authentik je zet. Geeft ook
    die groep terug."""
    linked = (cfg.get("users") or {}).get(name.lower())
    user = await _account(db, linked) if linked else None
    if user is not None:
        return user, None
    for group, account in (cfg.get("groups") or {}).items():
        if group.lower() in groups:
            return await _account(db, account), group
    return None, None


@router.post("")
async def login(request: Request, response: Response, db: AsyncSession = Depends(get_db)):
    """Aanmelden met wat NPM en Authentik meesturen. Alleen met het juiste geheim; anders 403 (en telt als poging)."""
    cfg = await _settings(db)
    if not enabled(cfg):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Forward-auth staat uit")
    ip_key = f"fwd:{limit_ip(request)}"
    if limiter.blocked(ip_key):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Te veel pogingen, probeer later opnieuw")
    given = request.headers.get(SECRET_HEADER) or ""
    try:
        good = secrets.compare_digest(given.encode(), decrypt(cfg["secret"]).encode()) if given else False
    except Exception:  # noqa: BLE001 - een geheim dat niet meer te lezen is (andere sleutel): niet aanmelden
        good = False
    if not good:
        if given:  # een fout geheim: iemand probeert het. Geen header: gewoon niet via NPM, niets aan de hand.
            limiter.fail(ip_key)
            await audit(db, request, None, "login_failed", method="forward", reason="fout geheim")
            await db.commit()
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Niet via NPM met forward-auth")
    name = (request.headers.get(cfg.get("user_header") or DEFAULT_USER_HEADER) or "").strip()[:64]
    if not name:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "NPM gaf geen gebruikersnaam van Authentik door")
    groups = groups_of(request.headers.get(GROUPS_HEADER) or "")
    user, group = await _target(db, cfg, name, groups)
    # Een beheerder heeft 2FA nodig (de eerste gevaarlijke actie vraagt die code). Een kijker kan niets gevaarlijks:
    # Authentik volstaat.
    if user is None or not (user.totp_enabled or viewer.is_viewer(user)):
        await audit(db, request, None, "login_failed", method="forward", username=name,
                    reason="niet gekoppeld" if user is None else "geen 2FA")
        if user is None:
            await _save(db, {**cfg, "geweigerd": {"at": datetime.now(timezone.utc).isoformat(), "name": name}})
        await db.commit()
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"{name} van Authentik is aan geen account met 2FA gekoppeld. "
                            "Log in met je eigen wachtwoord en 2FA en koppel het onder ⚿ → forward-auth.")
    await first_group_login(db, request, user, group, name, via=" via NPM")
    now = datetime.now(timezone.utc)
    user.last_login_at = now
    user.last_login_ip = client_ip(request) or "?"
    await _start_session(db, request, response, user, mfa_ok=True, fresh=False, method="forward", group=group)
    await _save(db, {**cfg, "last": {"at": now.isoformat(), "name": name, "user": user.username, "group": group}})
    await audit(db, request, user, "login", method="forward", authentik=name, **({"group": group} if group else {}))
    await db.commit()
    return {"ok": True, "username": user.username}
