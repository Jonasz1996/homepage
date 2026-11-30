"""Klok en weer bovenaan het dashboard (BACKLOG ronde 3 nr. 8), zoals de info-widgets van homepage.dev. Opt-in.

Het weer komt van Open-Meteo (geen sleutel nodig), voor de plaats die je instelt, en wordt 15 minuten onthouden:
hoeveel mensen het dashboard ook open hebben, het vraagt hoogstens 4 keer per uur. Alleen de coördinaten (afgerond op
twee decimalen, ~1 km) gaan naar Open-Meteo.

- GET /api/klokweer: instellingen en het weer van nu (iedereen die ingelogd is, ook een kijker).
- PUT /api/klokweer: aan/uit en plaats (beheerder).
- GET /api/klokweer/zoek?q=Gent: plaatsen met die naam bij de geocoding van Open-Meteo (beheerder, ronde 5 nr. 4):
  alleen de naam gaat naar buiten, en pas als je op zoeken drukt."""

import time

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from .. import viewer
from ..db import get_db
from ..deps import audit, current_user
from ..models import AppState, User

router = APIRouter(prefix="/api/klokweer", tags=["weergave"])

KEY = "klok_weer"
URL = "https://api.open-meteo.com/v1/forecast"
GEO_URL = "https://geocoding-api.open-meteo.com/v1/search"
CACHE_S = 900
_cache: dict[tuple[float, float], tuple[float, dict]] = {}

# WMO-weercodes (Open-Meteo) → korte tekst.
CODES = [((0,), "helder"), ((1,), "vooral helder"), ((2,), "half bewolkt"), ((3,), "bewolkt"), ((45, 48), "mist"),
         ((51, 53, 55, 56, 57), "motregen"), ((61, 63, 65, 66, 67), "regen"), ((71, 73, 75, 77), "sneeuw"),
         ((80, 81, 82), "buien"), ((85, 86), "sneeuwbuien"), ((95, 96, 99), "onweer")]


def describe(code) -> str:
    for codes, text in CODES:
        if code in codes:
            return text
    return "?"


async def settings(db: AsyncSession) -> dict:
    row = await db.get(AppState, KEY)
    v = dict(row.value or {}) if row else {}
    return {"klok": bool(v.get("klok")), "weer": bool(v.get("weer")), "plaats": v.get("plaats") or "",
            "lat": v.get("lat"), "lon": v.get("lon")}


async def fetch(lat: float, lon: float) -> dict:
    """Het weer van nu bij Open-Meteo. Apart zodat de tests het kunnen vervangen."""
    params = {"latitude": lat, "longitude": lon, "current": "temperature_2m,weather_code,wind_speed_10m,is_day",
              "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max", "forecast_days": 1,
              "timezone": "auto"}
    async with httpx.AsyncClient(timeout=6) as c:
        r = await c.get(URL, params=params)
    r.raise_for_status()
    return r.json()


def today(daily) -> dict:
    """Vandaag uit hetzelfde antwoord (ronde 4 nr. 7): min/max en de grootste kans op regen. Ontbreekt iets: None."""
    def first(name):
        v = (daily or {}).get(name) if isinstance(daily, dict) else None
        return v[0] if isinstance(v, list) and v else None
    return {"min": first("temperature_2m_min"), "max": first("temperature_2m_max"),
            "regen": first("precipitation_probability_max")}


async def current(lat: float, lon: float) -> dict:
    key = (round(lat, 2), round(lon, 2))
    hit = _cache.get(key)
    if hit and hit[0] > time.monotonic():
        return hit[1]
    try:
        data = await fetch(*key)
        cur = data.get("current") or {}
        out = {"temp": cur.get("temperature_2m"), "code": cur.get("weather_code"),
               "tekst": describe(cur.get("weather_code")), "wind": cur.get("wind_speed_10m"),
               "dag": bool(cur.get("is_day", 1)), "at": cur.get("time"), "error": None, **today(data.get("daily"))}
    except (httpx.HTTPError, ValueError, AttributeError) as e:
        # Even niet bereikbaar: 5 minuten niet opnieuw proberen.
        out = {"error": f"Open-Meteo niet bereikbaar ({type(e).__name__})"}
        _cache[key] = (time.monotonic() + 300, out)
        return out
    if len(_cache) > 50:
        _cache.clear()
    _cache[key] = (time.monotonic() + CACHE_S, out)
    return out


@router.get("")
async def read(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    cfg = await settings(db)
    await db.commit()  # geen transactie open terwijl Open-Meteo antwoordt
    nu = None
    if cfg["weer"] and cfg["lat"] is not None and cfg["lon"] is not None:
        nu = await current(float(cfg["lat"]), float(cfg["lon"]))
    return {**cfg, "nu": nu}


class SettingsIn(BaseModel):
    klok: bool = False
    weer: bool = False
    plaats: str = Field(default="", max_length=60)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lon: float | None = Field(default=None, ge=-180, le=180)


@router.put("")
async def write(data: SettingsIn, request: Request, user: User = Depends(current_user),
                db: AsyncSession = Depends(get_db)):
    if viewer.is_viewer(user):
        raise HTTPException(403, "Alleen-lezen account")
    if data.weer and (data.lat is None or data.lon is None):
        raise HTTPException(422, "Vul de plaats in (breedte- en lengtegraad) voor het weer")
    value = data.model_dump()
    value["plaats"] = value["plaats"].strip()
    row = await db.get(AppState, KEY)
    if row is None:
        db.add(AppState(key=KEY, value=value))
    else:
        row.value = value
    await audit(db, request, user, "klok_weer", klok=data.klok, weer=data.weer)
    await db.commit()
    return await read(user, db)


async def geocode(name: str) -> dict:
    """Plaatsen met die naam bij Open-Meteo. Apart zodat de tests het kunnen vervangen."""
    params = {"name": name, "count": 6, "language": "nl", "format": "json"}
    async with httpx.AsyncClient(timeout=6) as c:
        r = await c.get(GEO_URL, params=params)
    r.raise_for_status()
    return r.json()


@router.get("/zoek")
async def search(q: str = Query(min_length=2, max_length=60), user: User = Depends(current_user),
                 db: AsyncSession = Depends(get_db)):
    """Een plaats op naam zoeken (ronde 5 nr. 4): naam, streek, land en de coördinaten (afgerond op ~1 km)."""
    if viewer.is_viewer(user):
        raise HTTPException(403, "Alleen-lezen account")
    await db.commit()  # geen transactie open terwijl Open-Meteo antwoordt
    try:
        data = await geocode(q.strip())
    except (httpx.HTTPError, ValueError) as e:
        raise HTTPException(502, f"Open-Meteo niet bereikbaar ({type(e).__name__})") from e
    out = []
    for x in (data.get("results") or []) if isinstance(data, dict) else []:
        if not isinstance(x, dict) or x.get("latitude") is None or x.get("longitude") is None:
            continue
        out.append({"naam": str(x.get("name") or "")[:60], "streek": str(x.get("admin1") or "")[:60],
                    "land": str(x.get("country") or "")[:60], "lat": round(float(x["latitude"]), 2),
                    "lon": round(float(x["longitude"]), 2)})
    return out
