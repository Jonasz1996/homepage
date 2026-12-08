"""Plugin Actieve bans (Jonas, 2026-12-08): hoeveel IP-adressen CrowdSec nu blokkeert, via de lokale API (LAPI) met een
bouncer-sleutel. Die mag alleen beslissingen lezen: de homepage kan niets bannen of vrijgeven.

- GET <LAPI>/v1/decisions met kop X-Api-Key (maak de sleutel met `cscli bouncers add homepage-dashboard`).
- Je ziet het aantal bans, per herkomst (eigen detectie, console-lijsten, de community-blokkeerlijst), per scenario
  en per type, en de nieuwste eigen bans.
- Landen: een beslissing van een bouncer-sleutel heeft geen land. Alleen bans op een land (scope Country) tellen als
  land; de rest staat onder scenario's.
- Elke 30 minuten door de worker, of nu met Vernieuwen. Faalt de LAPI, dan blijft de laatste telling, met "verouderd"."""

from collections import Counter
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from .. import outside, plugins, secapi, viewer
from ..db import get_db
from ..deps import audit, current_user
from ..models import User
from .weergave import _check_url

router = APIRouter(prefix="/api/bans", tags=["bans"], dependencies=[plugins.guard("bans")])

PLUGIN = "bans"
NAME = "bans"
TTL = 15 * 60
SECRETS = ("bouncer_key",)
DEFAULT = {"lapi": ""}
LOCAL = ("crowdsec", "cscli", "console")
ORIGINS = {"crowdsec": "eigen detectie", "cscli": "met de hand (cscli)", "console": "console", "CAPI": "community",
           "lists": "blokkeerlijsten"}


def summarize(rows) -> dict:
    rows = [r for r in rows or [] if isinstance(r, dict)] if isinstance(rows, list) else []
    bans = [r for r in rows if str(r.get("type") or "ban").lower() == "ban"]
    origins = Counter(str(r.get("origin") or "?") for r in rows)
    scen = Counter(str(r.get("scenario") or "?").split("/")[-1][:80] for r in rows
                   if str(r.get("origin") or "") in LOCAL)
    landen = Counter(str(r.get("value") or "?").upper()[:8] for r in rows if str(r.get("scope") or "").lower() == "country")
    eigen = sorted((r for r in rows if str(r.get("origin") or "") in LOCAL), key=lambda r: r.get("id") or 0, reverse=True)
    return {"aantal": len(rows), "bans": len(bans), "eigen": sum(origins[o] for o in LOCAL),
            "herkomst": [{"naam": ORIGINS.get(k, k), "key": k, "n": v} for k, v in origins.most_common()],
            "scenarios": [{"naam": k, "n": v} for k, v in scen.most_common(8)],
            "landen": [{"naam": k, "n": v} for k, v in landen.most_common(8)],
            "types": dict(Counter(str(r.get("type") or "?") for r in rows)),
            "nieuwste": [{"waarde": str(r.get("value") or "")[:60], "scope": str(r.get("scope") or "")[:20],
                          "scenario": str(r.get("scenario") or "")[:120], "duur": str(r.get("duration") or "")[:20],
                          "type": str(r.get("type") or "")[:20]} for r in eigen[:10]]}


async def collect(db: AsyncSession, cfg: dict) -> dict:
    key = secapi.secret(cfg, "bouncer_key")
    if not cfg.get("lapi") or not key:
        raise secapi.ApiFout("LAPI-adres en bouncer-sleutel nog niet ingesteld")
    _, rows = await secapi.fetch(db, "crowdsec-lapi", cfg["lapi"].rstrip("/") + "/v1/decisions",
                                 headers={"X-Api-Key": key}, timeout=30)
    # Geen beslissingen: de LAPI antwoordt "null".
    return summarize(rows or [])


async def run(db: AsyncSession, now: datetime | None = None, force: bool = False) -> dict | None:
    if not await plugins.enabled(db, PLUGIN):
        return None
    cfg = await secapi.load_cfg(db, PLUGIN, DEFAULT)
    if not cfg.get("lapi"):
        return None  # niet ingesteld: niets vragen, geen fout
    old = await secapi.cached_value(db, NAME)
    if not force and not secapi.due(old, TTL, now):
        return old
    return await secapi.refresh(db, NAME, lambda: collect(db, cfg), now)


async def worker_round(db: AsyncSession) -> None:
    await run(db)


async def _out(db: AsyncSession) -> dict:
    cfg = await secapi.load_cfg(db, PLUGIN, DEFAULT)
    return {**secapi.view(await secapi.cached_value(db, NAME), TTL), "instellingen": secapi.public(cfg, SECRETS)}


@router.get("")
async def read(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    if viewer.is_viewer(user):
        raise HTTPException(403, viewer.DENIED)
    return await _out(db)


_gap = secapi.Gap(30)


@router.post("/vernieuwen", dependencies=[outside.guard("acties")])
async def refresh_now(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    if viewer.is_viewer(user):
        raise HTTPException(403, viewer.DENIED)
    if not _gap.ok(PLUGIN):
        raise HTTPException(429, "Net vernieuwd, probeer zo opnieuw")
    await run(db, force=True)
    await db.commit()
    return await _out(db)


class SettingsIn(BaseModel):
    lapi: str = Field(default="", max_length=300)
    bouncer_key: str | None = Field(default=None, max_length=300)


# Het LAPI-adres haalt de container op: van buitenaf hoort het wijzigen bij "acties".
@router.put("/settings", dependencies=[outside.guard("acties")])
async def write_settings(data: SettingsIn, request: Request, user: User = Depends(current_user),
                         db: AsyncSession = Depends(get_db)):
    if viewer.is_viewer(user):
        raise HTTPException(403, viewer.DENIED)
    lapi = _check_url(data.lapi).rstrip("/") if data.lapi.strip() else ""
    await secapi.save_cfg(db, PLUGIN, {"lapi": lapi}, {"bouncer_key": data.bouncer_key})
    await audit(db, request, user, "bans", lapi=lapi or "leeg",
                sleutel="gewijzigd" if data.bouncer_key is not None else "ongewijzigd")
    await db.commit()
    await run(db, force=True)
    await db.commit()
    return await _out(db)


async def widget_rows(db: AsyncSession) -> list[dict]:
    if not await plugins.enabled(db, PLUGIN):
        return []
    v = secapi.view(await secapi.cached_value(db, NAME), TTL)
    d = v["data"]
    if not d:
        return [{"t": "CrowdSec", "s": v["fout"], "level": "warn", "w": "bans"}] if v["fout"] else []
    s = f"{d['bans']} actieve bans, {d['eigen']} uit eigen detectie"
    if d["scenarios"]:
        s += f" (vooral {d['scenarios'][0]['naam']})"
    if v["verouderd"]:
        s += f" · verouderd ({secapi.ago(v['ts'])})"
    return [{"t": "CrowdSec", "s": s, "level": "warn" if v["verouderd"] else "ok", "w": "bans"}]


secapi.WIDGET_ROWS[PLUGIN] = widget_rows
