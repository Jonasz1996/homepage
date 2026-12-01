"""API-tokens voor extensies en scripts (BACKLOG ronde 27 nr. 1).

SSO-principe (Jonas, 2026-12-01): aanmelden zonder Authentik moet altijd kunnen, ook voor extensies en API-clients die
geen browser en geen 2FA-app hebben. Daarvoor maakt een beheerder (met een verse 2FA) een token in ⚿ → API-tokens.

- Alleen lezen: met een token ziet een script wat een kijker ziet (viewer.py), en alleen met GET. Geen acties, geen
  instellingen, geen terminal, ook niet met het token van een beheerder.
- Het token staat nergens in de database: alleen de sha256 en de eerste tekens om het te herkennen. Het komt één keer
  terug bij het maken.
- Een fout token telt als mislukte poging per IP (zoals een fout wachtwoord); te veel geeft 429.
- Laatst gebruikt (tijd en IP) wordt bijgehouden, hoogstens om de 5 minuten; een ander IP meteen, met een melding
  (ronde 28 nr. 4), zoals een login vanaf een nieuw IP.

Gebruik: ``Authorization: Bearer hp_...``.
"""

import secrets
import time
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
# Een token dat tussen twee IP's wisselt (gsm thuis en onderweg), meldt hetzelfde IP hoogstens eens per dag.
NEW_IP_QUIET = 24 * 3600.0
_gemeld: dict[tuple[int, str], float] = {}
# Ronde 29 nr. 4: een script in een lus mag het dashboard niet platleggen. Per token (niet per IP: een script achter
# NAT deelt een IP met de rest van het huis) hoogstens zoveel verzoeken per minuut; daarna 429 met Retry-After.
PER_MINUTE = 120
_minuut: dict[int, tuple[int, int]] = {}


def _afremmen(token_id_: int) -> None:
    nu = int(time.monotonic() // 60)
    venster, n = _minuut.get(token_id_, (nu, 0))
    if venster != nu:
        venster, n = nu, 0
    n += 1
    _minuut[token_id_] = (venster, n)
    if n > PER_MINUTE:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                            f"Te veel verzoeken met dit token (hoogstens {PER_MINUTE} per minuut)",
                            headers={"Retry-After": str(60 - int(time.monotonic() % 60))})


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


async def _new_ip(db: AsyncSession, request: Request, user: User, row, ip: str) -> None:
    from .deps import audit, client_country, notify

    await audit(db, request, user, "api_token_nieuw_ip", naam=row.name, prefix=row.prefix, vorig=row.last_ip)
    mono = time.monotonic()
    if _gemeld.get((row.id, ip), 0.0) > mono:
        return
    _gemeld[(row.id, ip)] = mono + NEW_IP_QUIET
    cc = client_country(request)
    notify(db, "API-token vanaf nieuw IP",
           f"Het token {row.name} ({row.prefix}…) van {user.username} werd gebruikt vanaf {ip}{f' ({cc})' if cc else ''}, "
           f"eerder vanaf {row.last_ip}. Niet jij? Trek het in onder ⚿ → API-tokens.", level="warn", source="auth")


def _reader(user: User) -> User:
    """Een kopie van de gebruiker als kijker, alleen voor dit verzoek (nooit in de database): zo past elke filter van
    viewer.py, ook op het token van een beheerder."""
    # Alle gewone velden (created_at, ... : /api/version las anders None), maar zonder geheimen.
    geheim = {"password_hash", "totp_secret", "totp_last_step", "role", "totp_enabled"}
    velden = {c.key: getattr(user, c.key) for c in User.__table__.columns if c.key not in geheim}
    return User(**velden, password_hash="!", role="kijker", totp_enabled=True)  # noqa: S106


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
    _afremmen(row.id)
    user = await db.get(User, row.user_id)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Ongeldig of verlopen API-token")
    seen = _aware(row.last_used_at)
    ip = client_ip(request)
    nieuw_ip = bool(ip and row.last_ip and ip != row.last_ip)
    if seen is None or now - seen > SEEN_EVERY or nieuw_ip:
        tok = await db.get(ApiToken, row.id)
        tok.last_used_at = now
        tok.last_ip = ip or tok.last_ip
        if nieuw_ip:
            await _new_ip(db, request, user, row, ip)
        await db.commit()
    s = Session(id=f"token:{row.id}", user_id=user.id, mfa_ok=True, created_at=now, auth_at=now - timedelta(days=1),
                expires_at=now + timedelta(minutes=1), ip=client_ip(request), user_agent=None, country=None,
                last_seen_at=now, method=METHOD)
    reader = _reader(user)
    if row.paginas is not None:
        reader.token_paginas = [int(i) for i in row.paginas if isinstance(i, int)]
    set_committed_value(s, "user", reader)
    s.api_token = True
    s.vluchtig = True
    return s
