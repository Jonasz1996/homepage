"""Webhooks: een eigen adres per bron (Proxmox, PBS, Uptime Kuma, Home Assistant, ...). Wat daar binnenkomt,
wordt een melding in het meldingencentrum, met de juiste ernst en gekoppeld aan een service.

Het adres zelf is het geheim (32 willekeurige bytes): POST /api/hooks/<token>, zonder login.
"""

import hashlib
import json
import secrets
import time
from collections import deque
from datetime import datetime, timezone
from urllib.parse import parse_qs

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_db
from ..deps import audit, confirm_silence, current_session, current_user, notify
from ..models import Service, Session, User, WebhookSource
from ..security import decrypt, encrypt

router = APIRouter(prefix="/api", tags=["hooks"])

KINDS = ("proxmox", "pbs", "uptimekuma", "homeassistant", "generic")
MAX_BODY = 64 * 1024
PER_MINUTE = 60
LEVELS = {"info": "info", "notice": "info", "debug": "info", "ok": "ok", "success": "ok", "up": "ok",
          "resolved": "ok", "warning": "warn", "warn": "warn", "unknown": "warn", "down": "err", "error": "err",
          "err": "err", "critical": "err", "crit": "err", "fatal": "err", "alert": "err", "emergency": "err"}
_recent: dict[int, deque] = {}


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _text(v) -> str | None:
    if v is None:
        return None
    if isinstance(v, (dict, list)):
        return json.dumps(v, ensure_ascii=False)[:2000]
    s = str(v).strip()
    return s or None


def parse(kind: str, raw: bytes, content_type: str) -> tuple[str, str | None, str]:
    """(titel, tekst, ernst) uit wat een tool stuurt: JSON, een formulier of gewone tekst."""
    text = raw.decode("utf-8", "replace")
    data = None
    if "json" in content_type or text.lstrip().startswith(("{", "[")):
        try:
            data = json.loads(text)
        except (ValueError, RecursionError):  # RecursionError: diep geneste JSON ([[[[...), anders een 500
            data = None
    elif "form" in content_type:
        data = {k: v[0] for k, v in parse_qs(text).items()}
    if not isinstance(data, dict):
        first, _, rest = text.strip().partition("\n")
        return (first[:200] or "(lege melding)", rest.strip() or None, "info")
    if kind == "uptimekuma" or "heartbeat" in data:
        # Alleen objecten en een getal of tekst als status: een vreemde body mag geen 500 geven (dan ging de melding
        # verloren).
        hb, mon = data.get("heartbeat"), data.get("monitor")
        hb = hb if isinstance(hb, dict) else {}
        mon = mon if isinstance(mon, dict) else {}
        st = hb.get("status")
        st = st if isinstance(st, (int, str)) and not isinstance(st, bool) else None
        level = {0: "err", 1: "ok", 2: "warn", 3: "info"}.get(st, "info")
        name = _text(mon.get("name")) or "Uptime Kuma"
        state = {0: "down", 1: "weer up", 2: "wacht", 3: "in onderhoud"}.get(st)
        title = f"{name} {state}" if state else _text(data.get("msg")) or "testbericht"
        return title, _text(hb.get("msg")) or _text(data.get("msg")), level
    title = next((_text(data[k]) for k in ("title", "subject", "summary", "name", "event") if data.get(k)), None)
    body = next((_text(data[k]) for k in ("message", "body", "text", "msg", "description", "details") if data.get(k)), None)
    sev = next((str(data[k]).lower() for k in ("severity", "level", "priority", "status", "state") if data.get(k)), "")
    level = LEVELS.get(sev, "info")
    if not title:
        title = (body or "melding").split("\n", 1)[0]
    return title[:200], body, level


@router.post("/hooks/{token}", status_code=status.HTTP_202_ACCEPTED)
async def receive(token: str, request: Request, db: AsyncSession = Depends(get_db)):
    if len(token) < 20 or len(token) > 100:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Onbekend adres")
    src = (await db.execute(select(WebhookSource).where(WebhookSource.token_hash == _hash(token)))).scalar_one_or_none()
    if src is None or not src.enabled:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Onbekend adres")
    q = _recent.setdefault(src.id, deque())
    now = time.monotonic()
    while q and now - q[0] > 60:
        q.popleft()
    if len(q) >= PER_MINUTE:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Te veel meldingen")
    q.append(now)
    raw = b""
    async for chunk in request.stream():
        raw += chunk
        if len(raw) > MAX_BODY:
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "Te groot")
    title, body, level = parse(src.kind, raw, request.headers.get("content-type", ""))
    notify(db, f"{src.name}: {title}"[:200], (body or "")[:4000] or None, level=level, source="webhook",
           service_id=src.service_id)
    src.count += 1
    src.last_at = datetime.now(timezone.utc)
    await db.commit()
    return {"ok": True}


# --- beheer ------------------------------------------------------------------------------------------

def _out(s: WebhookSource) -> dict:
    return {"id": s.id, "name": s.name, "kind": s.kind, "token": decrypt(s.token), "service_id": s.service_id,
            "enabled": s.enabled, "count": s.count, "last_at": s.last_at, "created_at": s.created_at}


class SourceIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    kind: str = Field(default="generic", pattern="^(" + "|".join(KINDS) + ")$")
    service_id: int | None = None
    enabled: bool = True


@router.get("/webhooks")
async def list_sources(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(WebhookSource).order_by(WebhookSource.name))).scalars()
    return [_out(s) for s in rows]


async def _check_service(db: AsyncSession, sid: int | None) -> None:
    if sid is not None and await db.get(Service, sid) is None:
        raise HTTPException(422, "Service niet gevonden")


@router.post("/webhooks", status_code=status.HTTP_201_CREATED)
async def create_source(body: SourceIn, request: Request, user: User = Depends(current_user),
                        db: AsyncSession = Depends(get_db)):
    await _check_service(db, body.service_id)
    token = secrets.token_urlsafe(32)
    s = WebhookSource(name=body.name.strip(), kind=body.kind, service_id=body.service_id, enabled=body.enabled,
                      token=encrypt(token), token_hash=_hash(token), count=0)
    db.add(s)
    await audit(db, request, user, "webhook_added", name=s.name, kind=s.kind)
    await db.commit()
    return _out(s)


# Een webhook die aan staat uitzetten, een nieuw adres geven of verwijderen legt de meldingen van die bron stil
# (Proxmox, PBS, Kuma sturen naar het oude adres): dat vraagt een recente 2FA en geeft een melding. Zoals een check
# pauzeren. Aanzetten en een webhook die al uit staat, blijven vrij.
@router.patch("/webhooks/{sid}")
async def update_source(sid: int, body: SourceIn, request: Request, sess: Session = Depends(current_session),
                        user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    s = await db.get(WebhookSource, sid)
    if s is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Niet gevonden")
    await _check_service(db, body.service_id)
    if s.enabled and not body.enabled:
        await confirm_silence(db, request, sess, user, f"Webhook uitgezet: {s.name}", "webhook_changed",
                              name=body.name.strip(), enabled=False)
    else:
        await audit(db, request, user, "webhook_changed", name=body.name.strip(), enabled=body.enabled)
    s.name, s.kind, s.service_id, s.enabled = body.name.strip(), body.kind, body.service_id, body.enabled
    await db.commit()
    return _out(s)


@router.post("/webhooks/{sid}/rotate")
async def rotate_source(sid: int, request: Request, sess: Session = Depends(current_session),
                        user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    """Nieuw adres; het oude werkt meteen niet meer."""
    s = await db.get(WebhookSource, sid)
    if s is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Niet gevonden")
    if s.enabled:
        await confirm_silence(db, request, sess, user, f"Nieuw adres voor webhook {s.name}: het oude werkt niet meer",
                              "webhook_rotated", name=s.name)
    else:
        await audit(db, request, user, "webhook_rotated", name=s.name)
    token = secrets.token_urlsafe(32)
    s.token, s.token_hash = encrypt(token), _hash(token)
    await db.commit()
    return _out(s)


@router.delete("/webhooks/{sid}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_source(sid: int, request: Request, sess: Session = Depends(current_session),
                        user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    s = await db.get(WebhookSource, sid)
    if s is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Niet gevonden")
    if s.enabled:
        await confirm_silence(db, request, sess, user, f"Webhook verwijderd: {s.name}", "webhook_deleted", name=s.name)
    else:
        await audit(db, request, user, "webhook_deleted", name=s.name)
    await db.delete(s)
    await db.commit()
