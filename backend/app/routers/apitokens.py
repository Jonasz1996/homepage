"""API-tokens beheren (⚿ → API-tokens, BACKLOG ronde 27 nr. 1 en 2). Zie app/apitokens.py."""

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import apitokens, viewer
from ..db import get_db
from ..deps import audit, current_user, notify, recent_auth
from ..models import ApiToken, Page, User
from ..security import token_id

router = APIRouter(prefix="/api/tokens", tags=["api-tokens"])


class TokenIn(BaseModel):
    name: str = Field(min_length=1, max_length=64, pattern=r"^[^\x00-\x1f\x7f]+$")
    # Geldig voor zoveel dagen; leeg = tot je het intrekt.
    dagen: int | None = Field(default=None, ge=1, le=3650)
    # Ronde 29 nr. 2: alleen deze pagina's; leeg of weg = alles wat het account ziet.
    paginas: list[int] | None = Field(default=None, max_length=100)


def _out(t: ApiToken, owner: str | None = None) -> dict:
    out = {"id": t.id, "name": t.name, "prefix": t.prefix, "created_at": t.created_at, "expires_at": t.expires_at,
           "last_used_at": t.last_used_at, "last_ip": t.last_ip, "paginas": t.paginas}
    return {**out, "owner": owner} if owner is not None else out


@router.get("")
async def list_tokens(alle: bool = False, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    """Je eigen tokens; ?alle=1 voor een beheerder: die van iedereen, met de eigenaar (ronde 28 nr. 5)."""
    if alle and not viewer.is_viewer(user):
        rows = (await db.execute(select(ApiToken, User.username).join(User, User.id == ApiToken.user_id)
                                 .order_by(User.username, ApiToken.id))).all()
        return [_out(t, owner) for t, owner in rows]
    rows = (await db.execute(select(ApiToken).where(ApiToken.user_id == user.id).order_by(ApiToken.id))).scalars()
    return [_out(t) for t in rows]


@router.post("", status_code=201)
async def create_token(data: TokenIn, request: Request, user: User = Depends(recent_auth),
                       db: AsyncSession = Depends(get_db)):
    n = (await db.execute(select(func.count()).select_from(ApiToken).where(ApiToken.user_id == user.id))).scalar_one()
    if n >= apitokens.MAX_PER_USER:
        raise HTTPException(409, f"Hoogstens {apitokens.MAX_PER_USER} tokens; trek er eerst een in")
    # Ronde 29 nr. 7: twee tokens "firefox" zijn in de lijst, de audit en Aandacht niet uit elkaar te houden.
    naam = data.name.strip()
    dubbel = (await db.execute(select(ApiToken.id).where(ApiToken.user_id == user.id,
                                                         func.lower(ApiToken.name) == naam.lower()))).first()
    if dubbel:
        raise HTTPException(409, f"Je hebt al een token {naam}: kies een andere naam, of vernieuw dat token")
    paginas = None
    if data.paginas:
        paginas = sorted(set(data.paginas))
        found = set((await db.execute(select(Page.id).where(Page.id.in_(paginas)))).scalars())
        if missing := [i for i in paginas if i not in found]:
            raise HTTPException(422, f"Onbekende pagina: {', '.join(map(str, missing))}")
    plain = apitokens.new_token()
    now = datetime.now(timezone.utc)
    t = ApiToken(user_id=user.id, name=data.name.strip(), token_hash=token_id(plain), prefix=plain[:10], created_at=now,
                 expires_at=now + timedelta(days=data.dagen) if data.dagen else None, paginas=paginas)
    db.add(t)
    await db.flush()
    await audit(db, request, user, "api_token_aangemaakt", naam=t.name, prefix=t.prefix,
                **({"paginas": paginas} if paginas else {}))
    notify(db, "API-token aangemaakt", f"{user.username} maakte het token {t.name} ({t.prefix}…), alleen lezen.",
           level="info", source="auth")
    await db.commit()
    return {**_out(t), "token": plain}


@router.post("/{token_id_}/vernieuwen")
async def renew_token(token_id_: int, request: Request, user: User = Depends(recent_auth),
                      db: AsyncSession = Depends(get_db)):
    """Ronde 29 nr. 3: een nieuw geheim voor je eigen token, met dezelfde naam, pagina's en looptijd (vanaf nu). Het
    oude werkt meteen niet meer. Eén keer zichtbaar, zoals bij het maken."""
    t = await db.get(ApiToken, token_id_)
    if t is None or t.user_id != user.id:
        raise HTTPException(404, "Onbekend token")
    now = datetime.now(timezone.utc)
    if t.expires_at is not None:
        created = t.created_at if t.created_at.tzinfo else t.created_at.replace(tzinfo=timezone.utc)
        exp = t.expires_at if t.expires_at.tzinfo else t.expires_at.replace(tzinfo=timezone.utc)
        t.expires_at = now + max(exp - created, timedelta(days=1))
    oud = t.prefix
    plain = apitokens.new_token()
    t.token_hash, t.prefix, t.created_at = token_id(plain), plain[:10], now
    t.last_used_at = t.last_ip = None
    await audit(db, request, user, "api_token_vernieuwd", naam=t.name, prefix=t.prefix, oud=oud)
    await db.commit()
    return {**_out(t), "token": plain}


@router.delete("/{token_id_}")
async def revoke_token(token_id_: int, request: Request, user: User = Depends(current_user),
                       db: AsyncSession = Depends(get_db)):
    t = await db.get(ApiToken, token_id_)
    # Je eigen token, of als beheerder dat van iemand anders (ronde 28 nr. 5): de eigenaar krijgt dan een melding.
    if t is None or (t.user_id != user.id and viewer.is_viewer(user)):
        raise HTTPException(404, "Onbekend token")
    extra = {}
    if t.user_id != user.id:
        owner = await db.get(User, t.user_id)
        extra = {"eigenaar": owner.username if owner else t.user_id}
        notify(db, "API-token ingetrokken", f"{user.username} trok het token {t.name} ({t.prefix}…) van "
               f"{extra['eigenaar']} in.", level="info", source="auth")
    await audit(db, request, user, "api_token_ingetrokken", naam=t.name, prefix=t.prefix, **extra)
    await db.delete(t)
    await db.commit()
    return {"ok": True}
