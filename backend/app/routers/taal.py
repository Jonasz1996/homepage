"""Meertaligheid (Jonas, 2026-12-13): welke taal het dashboard toont.

- De talen zijn de vertaalbestanden in frontend/src/lib/i18n/<code>.json (een taal toevoegen = een bestand toevoegen).
- Per gebruiker een eigen keuze (of de standaard volgen), per installatie een standaardtaal: in Weergave, anders
  HOMEPAGE_TAAL, anders Engels (de standaard voor de publieke release).
- GET /api/taal mag zonder login: het loginscherm toont zo de standaardtaal."""

import json
import re
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import get_settings
from ..db import ensure_state, get_db
from ..deps import audit, current_user, optional_session, recent_auth
from ..models import AppState, Session, User

router = APIRouter(prefix="/api/taal", tags=["taal"])

STATE_KEY = "taal"
FALLBACK = "en"
I18N = Path(__file__).resolve().parents[3] / "frontend" / "src" / "lib" / "i18n"


@lru_cache
def talen() -> dict[str, str]:
    """code → naam van de taal in die taal zelf."""
    out = {}
    for f in sorted(I18N.glob("*.json")):
        if not re.fullmatch(r"[a-z]{2,3}", f.stem):
            continue
        try:
            out[f.stem] = str(json.loads(f.read_text(encoding="utf-8")).get("_naam") or f.stem)[:40]
        except (OSError, ValueError):
            continue
    return out or {"en": "English", "nl": "Nederlands"}


def _valid(code: str | None) -> str | None:
    return code if code in talen() else None


async def _state(db: AsyncSession) -> dict:
    st = await db.get(AppState, STATE_KEY)
    return (st.value or {}) if st else {}


def standaard(state: dict) -> str:
    return _valid(state.get("standaard")) or _valid(get_settings().taal.strip().lower()) or FALLBACK


async def voor(db: AsyncSession, user: User | None) -> str:
    """De taal van deze gebruiker (per verzoek volgt de backend de taal van de browser, app/i18n.py)."""
    state = await _state(db)
    eigen = _valid((state.get("gebruikers") or {}).get(str(user.id))) if user else None
    return eigen or standaard(state)


def _out(state: dict, user_id: int | None) -> dict:
    eigen = _valid((state.get("gebruikers") or {}).get(str(user_id))) if user_id is not None else None
    std = standaard(state)
    return {"taal": eigen or std, "eigen": eigen, "standaard": std,
            "talen": [{"code": c, "naam": n} for c, n in talen().items()]}


@router.get("")
async def get_taal(sess: Session | None = Depends(optional_session), db: AsyncSession = Depends(get_db)):
    return _out(await _state(db), sess.user_id if sess else None)


class EigenIn(BaseModel):
    taal: str | None = Field(None, max_length=10)


@router.put("")
async def set_eigen(data: EigenIn, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    if data.taal is not None and not _valid(data.taal):
        raise HTTPException(422, "Onbekende taal")
    st = await ensure_state(db, STATE_KEY, {})
    value = dict(st.value or {})
    gebruikers = dict(value.get("gebruikers") or {})
    if data.taal:
        gebruikers[str(user.id)] = data.taal
    else:
        gebruikers.pop(str(user.id), None)
    value["gebruikers"] = gebruikers
    st.value = value
    await db.commit()
    return _out(value, user.id)


class StandaardIn(BaseModel):
    taal: str = Field(max_length=10)


@router.put("/standaard")
async def set_standaard(data: StandaardIn, request: Request, user: User = Depends(recent_auth),
                        db: AsyncSession = Depends(get_db)):
    if not _valid(data.taal):
        raise HTTPException(422, "Onbekende taal")
    st = await ensure_state(db, STATE_KEY, {})
    value = {**(st.value or {}), "standaard": data.taal}
    st.value = value
    await audit(db, request, user, "taal_standaard", taal=data.taal)
    await db.commit()
    from .. import i18n
    i18n.zet_standaard(standaard(value))
    return _out(value, user.id)
