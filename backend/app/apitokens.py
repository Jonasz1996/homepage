"""API-tokens voor extensies en scripts (BACKLOG ronde 27 nr. 1).

SSO-principe (Jonas, 2026-12-01): aanmelden zonder Authentik moet altijd kunnen, ook voor extensies en API-clients die
geen browser en geen 2FA-app hebben. Daarvoor maakt een beheerder (met een verse 2FA) een token in ⚿ → API-tokens.

- Alleen lezen: met een token ziet een script wat een kijker ziet (viewer.py), en alleen met GET. Geen acties, geen
  instellingen, geen terminal, ook niet met het token van een beheerder.
- Het token staat nergens in de database: alleen de sha256 en de eerste tekens om het te herkennen. Het komt één keer
  terug bij het maken.
- Een fout token telt als mislukte poging per IP (zoals een fout wachtwoord); te veel geeft 429.
- Laatst gebruikt (tijd en IP) wordt bijgehouden, hoogstens om de 5 minuten.

Gebruik: ``Authorization: Bearer hp_...``.
"""

import secrets
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import set_committed_value

from .models import ApiToken, Session, User
from .security import limiter, token_id

PREFIX = "hp_"
MAX_PER_USER = 10
SEEN_EVERY = timedelta(minutes=5)
METHOD = "token"


def new_token() -> str:
    return PREFIX + secrets.token_urlsafe(32)


def bearer(request: Request) -> str | None:
    h = request.headers.get("authorization") or ""
    scheme, _, value = h.partition(" ")
    value = value.strip()
    if scheme.lower() != "bearer" or not value.startswith(PREFIX):
        return None
    return value[:200]


def _aware(dt: datetime | None) -> datetime | None:
    return dt.replace(tzinfo=dt.tzinfo or timezone.utc) if dt else None


def _reader(user: User) -> User:
    """Een kopie van de gebruiker als kijker, alleen voor dit verzoek (nooit in de database): zo past elke filter van
    viewer.py, ook op het token van een beheerder."""
    u = User(id=user.id, username=user.username, password_hash="!", role="kijker", totp_enabled=True)  # noqa: S106
    return u


async def session_for(request: Request, db: AsyncSession) -> Session | None:
    """De sessie van een verzoek met een API-token, of None zonder token. Een fout of verlopen token: 401."""
    from .deps import client_ip, limit_ip

    token = bearer(request)
    if token is None:
        return None
    key = f"tok:{limit_ip(request)}"
    if limiter.blocked(key):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Te veel foute tokens, probeer later opnieuw")
    row = (await db.execute(
        ApiToken.__table__.select().where(ApiToken.token_hash == token_id(token)))).first()
    now = datetime.now(timezone.utc)
    if row is None or (row.expires_at and _aware(row.expires_at) < now):
        limiter.fail(key)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Ongeldig of verlopen API-token")
    user = await db.get(User, row.user_id)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Ongeldig of verlopen API-token")
    seen = _aware(row.last_used_at)
    if seen is None or now - seen > SEEN_EVERY:
        tok = await db.get(ApiToken, row.id)
        tok.last_used_at = now
        tok.last_ip = client_ip(request) or tok.last_ip
        await db.commit()
    s = Session(id=f"token:{row.id}", user_id=user.id, mfa_ok=True, created_at=now, auth_at=now - timedelta(days=1),
                expires_at=now + timedelta(minutes=1), ip=client_ip(request), user_agent=None, country=None,
                last_seen_at=now, method=METHOD)
    set_committed_value(s, "user", _reader(user))
    s.api_token = True
    s.vluchtig = True
    return s
