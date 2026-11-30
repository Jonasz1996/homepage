"""Met welke zoekmachine ?vraag in het zoekveld op het web zoekt (BACKLOG ronde 5 nr. 5), zoals homepage.dev.

- GET /api/zoekmachine: de keuze (beheerder; een kijker heeft geen zoekveld).
- PUT /api/zoekmachine: DuckDuckGo (standaard), Google, Startpage, of je eigen SearXNG (adres).

Het dashboard zelf vraagt nooit iets aan de zoekmachine: de browser opent ze pas als je Enter drukt (#122)."""

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from .. import viewer
from ..db import get_db
from ..deps import audit, current_user
from ..models import AppState, User

router = APIRouter(prefix="/api/zoekmachine", tags=["weergave"])

KEY = "zoekmachine"
# De zoekterm komt achteraan, al gecodeerd. SearXNG: het adres van je eigen instantie + /search?q=.
ENGINES = {
    "duckduckgo": ("DuckDuckGo", "https://duckduckgo.com/?q="),
    "google": ("Google", "https://www.google.com/search?q="),
    "startpage": ("Startpage", "https://www.startpage.com/sp/search?query="),
    "searxng": ("SearXNG", None),
}


def _out(soort: str, adres: str) -> dict:
    naam, url = ENGINES.get(soort, ENGINES["duckduckgo"])
    if soort == "searxng":
        url = f"{adres.rstrip('/')}/search?q=" if adres else None
    if url is None:  # SearXNG zonder adres: terug naar de standaard
        soort, (naam, url) = "duckduckgo", ENGINES["duckduckgo"]
    return {"soort": soort, "adres": adres, "naam": naam, "url": url,
            "keuzes": [{"soort": k, "naam": v[0]} for k, v in ENGINES.items()]}


@router.get("")
async def read(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    if viewer.is_viewer(user):
        raise HTTPException(403, viewer.DENIED)
    row = await db.get(AppState, KEY)
    v = dict(row.value or {}) if row else {}
    return _out(v.get("soort") or "duckduckgo", v.get("adres") or "")


class ZoekIn(BaseModel):
    soort: str = Field(default="duckduckgo", pattern=r"^(duckduckgo|google|startpage|searxng)$")
    adres: str = Field(default="", max_length=300)


@router.put("")
async def write(data: ZoekIn, request: Request, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    if viewer.is_viewer(user):
        raise HTTPException(403, viewer.DENIED)
    adres = data.adres.strip()
    if data.soort == "searxng":
        if not adres.lower().startswith(("http://", "https://")) or any(c in adres for c in ' "<>?#'):
            raise HTTPException(422, "Het adres van je SearXNG, met http:// of https://, bv. https://zoek.voorbeeld.be")
    else:
        adres = ""
    value = {"soort": data.soort, "adres": adres}
    row = await db.get(AppState, KEY)
    if row is None:
        db.add(AppState(key=KEY, value=value))
    else:
        row.value = value
    await audit(db, request, user, "zoekmachine", soort=data.soort)
    await db.commit()
    return _out(data.soort, adres)
