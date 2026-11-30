"""Runbooks: opslaan, nakijken, uitvoeren en meekijken (zie runbooks.py).

Uitvoeren is zoals de terminal: van buitenaf alleen als "terminal" daar aan staat, en altijd met een verse 2FA.
"""

import asyncio
import logging
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import outside, runbooks as rb
from ..db import get_db
from ..deps import audit, current_user, recent_auth
from ..models import Runbook, RunbookRun, SshHost, User, utcnow
from .nieuweservice import _maker

log = logging.getLogger("homepage.runbooks")
router = APIRouter(prefix="/api/runbooks", tags=["runbooks"], dependencies=[outside.guard("terminal")])
KEEP_RUNS = 20


class StepIn(BaseModel):
    host_id: int
    command: str = Field(min_length=1, max_length=4000)
    timeout: int = Field(default=120, ge=5, le=rb.MAX_TIMEOUT)
    on_error: Literal["stop", "verder"] = "stop"

    @field_validator("command")
    @classmethod
    def _cmd(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("leeg commando")
        return v.strip()


class RunbookIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=2000)
    steps: list[StepIn] = Field(min_length=1, max_length=rb.MAX_STEPS)


async def _get(db: AsyncSession, rid: int) -> Runbook:
    b = await db.get(Runbook, rid)
    if b is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Runbook niet gevonden")
    return b


async def _last(db: AsyncSession, rid: int) -> RunbookRun | None:
    return (await db.execute(select(RunbookRun).where(RunbookRun.runbook_id == rid)
                             .order_by(RunbookRun.id.desc()).limit(1))).scalars().first()


@router.get("")
async def list_runbooks(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    if await rb.interrupted(db):
        await db.commit()
    books = (await db.execute(select(Runbook).order_by(Runbook.name))).scalars().all()
    return {"runbooks": [rb.runbook_out(b, await _last(db, b.id)) for b in books],
            "max_steps": rb.MAX_STEPS, "max_timeout": rb.MAX_TIMEOUT}


@router.post("", status_code=201)
async def create_runbook(data: RunbookIn, request: Request, user: User = Depends(recent_auth),
                         db: AsyncSession = Depends(get_db)):
    b = Runbook(name=data.name.strip(), description=data.description, steps=[s.model_dump() for s in data.steps])
    db.add(b)
    await db.flush()
    await audit(db, request, user, "runbook_created", runbook=b.name, steps=len(b.steps))
    await db.commit()
    return rb.runbook_out(b)


@router.put("/{rid}")
async def update_runbook(rid: int, data: RunbookIn, request: Request, user: User = Depends(recent_auth),
                         db: AsyncSession = Depends(get_db)):
    b = await _get(db, rid)
    b.name, b.description = data.name.strip(), data.description
    b.steps = [s.model_dump() for s in data.steps]
    b.updated_at = utcnow()
    await audit(db, request, user, "runbook_changed", runbook=b.name, steps=len(b.steps))
    await db.commit()
    return rb.runbook_out(b, await _last(db, b.id))


@router.delete("/{rid}")
async def delete_runbook(rid: int, request: Request, user: User = Depends(recent_auth),
                         db: AsyncSession = Depends(get_db)):
    b = await _get(db, rid)
    if any(r.runbook_id == rid for r in await _running(db)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Dit runbook loopt nog: stop het eerst")
    name = b.name
    await db.delete(b)
    await audit(db, request, user, "runbook_deleted", runbook=name)
    await db.commit()
    return {"ok": True}


async def _running(db: AsyncSession) -> list[RunbookRun]:
    return [r for r in (await db.execute(select(RunbookRun).where(RunbookRun.status == "bezig"))).scalars()
            if r.id in rb.running]


@router.get("/{rid}/proef")
async def proef(rid: int, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    """Wat er zou gebeuren, zonder iets uit te voeren: per stap de host en het commando, en wat nog ontbreekt."""
    b = await _get(db, rid)
    names = {h.id: h.name for h in (await db.execute(select(SshHost))).scalars()}
    return {"steps": [{**s, "host": names.get(s["host_id"], "?")} for s in b.steps or []],
            "problems": await rb.check_steps(db, b.steps or [])}


@router.post("/{rid}/run", status_code=202)
async def run_runbook(rid: int, request: Request, user: User = Depends(recent_auth), db: AsyncSession = Depends(get_db)):
    b = await _get(db, rid)
    if problems := await rb.check_steps(db, b.steps or []):
        raise HTTPException(status.HTTP_409_CONFLICT, "; ".join(problems))
    if any(r.runbook_id == rid for r in await _running(db)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Dit runbook loopt al")
    r = RunbookRun(runbook_id=rid, user_id=user.id, status="bezig", results=[])
    db.add(r)
    await db.flush()
    # Oude runs opruimen: de laatste KEEP_RUNS per runbook blijven.
    ids = (await db.execute(select(RunbookRun.id).where(RunbookRun.runbook_id == rid)
                            .order_by(RunbookRun.id.desc()).offset(KEEP_RUNS))).scalars().all()
    for old in ids:
        await db.delete(await db.get(RunbookRun, old))
    await audit(db, request, user, "runbook_run", runbook=b.name, steps=len(b.steps or []))
    await db.commit()
    task = asyncio.create_task(rb.execute(_maker(request), r.id, list(b.steps or [])))
    rb.running[r.id] = task
    task.add_done_callback(lambda t: t.cancelled() or not t.exception() or
                           log.error("runbook: run mislukt", exc_info=t.exception()))
    return rb.run_out(r)


@router.get("/{rid}/runs")
async def list_runs(rid: int, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    """De bewaarde runs van een runbook (de laatste KEEP_RUNS), nieuwste eerst, zonder uitvoer."""
    await _get(db, rid)
    runs = (await db.execute(select(RunbookRun).where(RunbookRun.runbook_id == rid)
                             .order_by(RunbookRun.id.desc()).limit(KEEP_RUNS))).scalars().all()
    return {"runs": [{"id": r.id, "status": r.status, "started_at": r.started_at, "finished_at": r.finished_at,
                      "steps": len(r.results or []), "failed": sum(1 for x in r.results or [] if x.get("status") != "ok")}
                     for r in runs]}


@router.get("/runs/{run_id}")
async def get_run(run_id: int, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    r = await db.get(RunbookRun, run_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Run niet gevonden")
    if r.status == "bezig" and r.id not in rb.running:
        await rb.interrupted(db)
        await db.commit()
    return rb.run_out(r)


@router.post("/runs/{run_id}/stop")
async def stop_run(run_id: int, request: Request, user: User = Depends(current_user),
                   db: AsyncSession = Depends(get_db)):
    """Stoppen na de stap die nu loopt (die wordt afgebroken: de verbinding sluit)."""
    task = rb.running.get(run_id)
    if task is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Deze run loopt niet meer")
    task.cancel()
    await audit(db, request, user, "runbook_stop", run=run_id)
    await db.commit()
    return {"ok": True}
