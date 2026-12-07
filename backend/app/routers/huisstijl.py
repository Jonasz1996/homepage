"""Plugins Huisstijl en Loginscherm (Jonas, 2026-12-07): een eigen logo, naam en accentkleur. De achtergrond zelf
blijft in Weergave (routers/weergave.py); hier komt erbij wat het dashboard herkenbaar maakt.

- Huisstijl aan: het dashboard toont logo en accentkleur (voor elk toestel; app_state 'huisstijl').
- Loginscherm ook aan: hetzelfde op het loginscherm. Daarvoor is er een route zonder login, die alleen logo, naam en
  kleur geeft (niets anders), begrensd per IP. Aanmelden zelf (eigen wachtwoord en 2FA, de knop van Authentik)
  verandert niet: dat is geen plugin.

Het logo: PNG, JPEG, WebP, GIF of AVIF, herkend aan de eerste bytes. Geen SVG (kan script bevatten)."""

import hashlib
import re
from datetime import datetime, timezone

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import outside, plugins
from ..db import ensure_state, get_db
from ..deps import audit, current_user
from ..models import AppState, HuisstijlLogo, User
from .statuspagina import public_rate
from .weergave import _check_url, sniff

router = APIRouter(tags=["huisstijl"])

STATE_KEY = "huisstijl"
MAX_UPLOAD = 512_000
MAX_URL = 2_000_000
HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
CACHE = {"Cache-Control": "public, max-age=31536000, immutable"}


class HuisstijlIn(BaseModel):
    accent: str | None = Field(default=None, max_length=7)
    titel: str | None = Field(default=None, max_length=40)

    @field_validator("accent")
    @classmethod
    def _hex(cls, v):
        if v in (None, ""):
            return None
        if not HEX.match(v):
            raise ValueError("Een kleur als #rrggbb")
        return v.lower()

    @field_validator("titel")
    @classmethod
    def _titel(cls, v):
        v = re.sub(r"[\x00-\x1f\x7f]", "", v or "").strip()
        return v or None


class UrlIn(BaseModel):
    url: str = Field(min_length=8, max_length=500)


async def _cfg(db: AsyncSession) -> dict:
    st = await db.get(AppState, STATE_KEY)
    v = (st.value or {}) if st else {}
    return {"accent": v.get("accent"), "titel": v.get("titel")}


async def _logo_sha(db: AsyncSession) -> str | None:
    return (await db.execute(select(HuisstijlLogo.sha).limit(1))).scalar_one_or_none()


async def _info(db: AsyncSession) -> dict:
    st = await plugins.states(db)
    cfg = await _cfg(db)
    sha = await _logo_sha(db)
    row = (await db.execute(select(HuisstijlLogo.bron, HuisstijlLogo.mime).limit(1))).first()
    return {"plugins": st, **cfg,
            "logo": {"url": f"/api/huisstijl/logo/{sha}", "bron": row.bron, "mime": row.mime} if sha else None,
            # Wat het dashboard nu toont: niets als de plugin uit staat.
            "actief": st["huisstijl"]}


@router.get("/api/huisstijl")
async def read(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    return await _info(db)


@router.put("/api/huisstijl", dependencies=[plugins.guard("huisstijl")])
async def write(data: HuisstijlIn, request: Request, user: User = Depends(current_user),
                db: AsyncSession = Depends(get_db)):
    st = await ensure_state(db, STATE_KEY)
    st.value = {**(st.value or {}), **data.model_dump()}
    await audit(db, request, user, "huisstijl", accent=data.accent, titel=data.titel)
    await db.commit()
    return await _info(db)


async def _store(db: AsyncSession, request: Request, user: User, data: bytes, bron: str | None) -> dict:
    mime = sniff(data)
    if mime is None:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                            "Geen afbeelding die het dashboard kent: gebruik PNG, JPEG, WebP, GIF of AVIF (geen SVG)")
    await db.execute(delete(HuisstijlLogo))
    db.add(HuisstijlLogo(mime=mime, data=data, sha=hashlib.sha256(data).hexdigest(), bron=bron,
                         updated_at=datetime.now(timezone.utc)))
    await audit(db, request, user, "huisstijl_logo", bron=bron or "upload", bytes=len(data))
    await db.commit()
    return await _info(db)


@router.post("/api/huisstijl/logo", dependencies=[plugins.guard("huisstijl")])
async def upload(request: Request, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > MAX_UPLOAD:
            raise HTTPException(413, "Te groot (meer dan 500 kB): een logo hoeft niet groter dan 512 pixels")
    if not data:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Leeg bestand")
    return await _store(db, request, user, bytes(data), None)


# Ophalen gaat via de container: van buitenaf hoort dat bij "acties", zoals de achtergrond.
@router.post("/api/huisstijl/logo/url", dependencies=[plugins.guard("huisstijl"), outside.guard("acties")])
async def from_url(data: UrlIn, request: Request, user: User = Depends(current_user),
                   db: AsyncSession = Depends(get_db)):
    url = _check_url(data.url)
    try:
        async with httpx.AsyncClient(timeout=15, follow_redirects=True, verify=False,  # noqa: S501 - zie weergave.py
                                     headers={"User-Agent": "homepage-dashboard"}) as client:
            async with client.stream("GET", url) as r:
                if r.status_code >= 400:
                    raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Het adres antwoordde met fout {r.status_code}")
                body = bytearray()
                async for chunk in r.aiter_bytes():
                    body += chunk
                    if len(body) > MAX_URL:
                        raise HTTPException(413, "Te groot (meer dan 2 MB)")
    except httpx.HTTPError as e:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Ophalen lukte niet: {type(e).__name__}") from None
    if not body:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Het adres gaf niets terug")
    return await _store(db, request, user, bytes(body), url[:500])


@router.delete("/api/huisstijl/logo")
async def remove(request: Request, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    await db.execute(delete(HuisstijlLogo))
    await audit(db, request, user, "huisstijl_logo", bron="verwijderd")
    await db.commit()
    return await _info(db)


async def _image(db: AsyncSession, sha: str, cache: dict) -> Response:
    row = (await db.execute(select(HuisstijlLogo).limit(1))).scalar_one_or_none()
    if row is None or row.sha != sha:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Geen logo")
    return Response(row.data, media_type=row.mime, headers={**cache, "X-Content-Type-Options": "nosniff"})


@router.get("/api/huisstijl/logo/{sha}")
async def logo(sha: str, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    return await _image(db, sha, {"Cache-Control": "private, max-age=31536000, immutable"})


# --- Loginscherm: zonder login, alleen als beide plugins aan staan -------------------------------------------------

async def _login_on(db: AsyncSession) -> bool:
    st = await plugins.states(db)
    return st["huisstijl"] and st["loginscherm"]


@router.get("/api/openbaar/huisstijl", dependencies=[Depends(public_rate)])
async def public(db: AsyncSession = Depends(get_db)):
    """Wat het loginscherm toont: kleur, naam en het adres van het logo. Leeg als het plugin Loginscherm uit staat."""
    if not await _login_on(db):
        return {"aan": False, "accent": None, "titel": None, "logo": None}
    cfg = await _cfg(db)
    sha = await _logo_sha(db)
    return {"aan": True, **cfg, "logo": f"/api/openbaar/huisstijl/logo/{sha}" if sha else None}


@router.get("/api/openbaar/huisstijl/logo/{sha}", dependencies=[Depends(public_rate)])
async def public_logo(sha: str, db: AsyncSession = Depends(get_db)):
    if not await _login_on(db):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Geen logo")
    return await _image(db, sha, CACHE)
