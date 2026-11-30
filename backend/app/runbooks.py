"""Runbooks (verbeterplan ronde 3, stap 4): een opgeslagen reeks stappen over meerdere machines, met één knop en de
uitvoer per stap.

Een stap is een commando op een SSH-host uit de terminal (dezelfde login, dezelfde bevestigde hostsleutel). De stappen
lopen na elkaar, in de volgorde van de lijst: zo kan "alles netjes afsluiten" eerst de CT's en dan de nodes doen. Na
elke stap staat het resultaat in de database, zodat het venster meekijkt. Mislukt een stap (exitcode niet 0, time-out
of geen verbinding), dan stopt de run, tenzij de stap op "verder" staat.

De run loopt in de API (zoals Nieuwe service), niet in de worker: herstart de API halverwege, dan staat de run op
"onderbroken" en zie je welke stappen al gelopen zijn.
"""

import asyncio
import logging
import time
from datetime import datetime, timezone

from sqlalchemy import select

from .models import Runbook, RunbookRun, SshHost
from .ssh_exec import SshFail, connect, run as ssh_run
from .ssh_login import login_for

log = logging.getLogger("homepage.runbooks")

MAX_STEPS = 30
MAX_TIMEOUT = 1800
TAIL = 4000
# Runs die in dit proces lopen: run_id -> taak (voor stoppen, en om "onderbroken" te herkennen).
running: dict[int, asyncio.Task] = {}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def tail(s: str, n: int = TAIL) -> str:
    return s if len(s) <= n else "…" + s[-n:]


async def check_steps(db, steps: list[dict]) -> list[str]:
    """Wat ontbreekt om het runbook te kunnen draaien (leeg = in orde): onbekende hosts, hostsleutel nog niet bevestigd."""
    ids = {s["host_id"] for s in steps}
    hosts = {h.id: h for h in (await db.execute(select(SshHost).where(SshHost.id.in_(ids)))).scalars()} if ids else {}
    out = []
    for i, s in enumerate(steps, 1):
        h = hosts.get(s["host_id"])
        if h is None:
            out.append(f"Stap {i}: de SSH-host bestaat niet meer")
        elif not h.host_key:
            out.append(f"Stap {i}: open eerst één keer een terminal naar {h.name} (hostsleutel bevestigen)")
    return out


async def interrupted(db) -> int:
    """Runs die op "bezig" staan maar niet (meer) in dit proces lopen: "onderbroken"."""
    n = 0
    for r in (await db.execute(select(RunbookRun).where(RunbookRun.status == "bezig"))).scalars():
        if r.id not in running:
            r.status, r.finished_at = "onderbroken", r.finished_at or _now()
            n += 1
    return n


async def _step(maker, step: dict) -> dict:
    """Eén stap: verbinden, uitvoeren, resultaat. Geen open transactie tijdens SSH."""
    t0 = time.monotonic()
    res = {"host_id": step["host_id"], "command": step["command"], "started": _now().isoformat()}
    async with maker() as db:
        h = await db.get(SshHost, step["host_id"])
        if h is None:
            return {**res, "status": "fout", "error": "SSH-host bestaat niet meer", "seconds": 0}
        res["host"] = h.name
        login = await login_for(db, h)
        await db.commit()
    try:
        async with connect(h, login) as conn:
            rc, out, err = await ssh_run(conn, step["command"], login, timeout=step.get("timeout") or 120)
        res.update(rc=rc, out=tail(out), err=tail(err), status="ok" if rc == 0 else "fout")
    except SshFail as e:
        res.update(status="fout", error=str(e)[:300])
    res["seconds"] = round(time.monotonic() - t0, 1)
    return res


async def execute(maker, run_id: int, steps: list[dict]) -> None:
    status = "klaar"
    # De resultaten houdt de run zelf bij en schrijft ze telkens volledig weg: niet lezen, aanvullen en terugschrijven,
    # want een lezing die net een stap te vroeg kwam, gooide dan de laatste stap weg.
    results: list[dict] = []
    try:
        for i, step in enumerate(steps):
            res = await _step(maker, step)
            results.append({"step": i + 1, **res})
            async with maker() as db:
                r = await db.get(RunbookRun, run_id)
                r.results = list(results)
                await db.commit()
            if res["status"] != "ok":
                status = "fout"
                if step.get("on_error", "stop") == "stop":
                    break
    except asyncio.CancelledError:
        status = "gestopt"
    except Exception:  # noqa: BLE001 - de run nooit op "bezig" laten staan
        log.exception("runbook %s mislukt", run_id)
        status = "fout"
    finally:
        try:
            async with maker() as db:
                r = await db.get(RunbookRun, run_id)
                if r is not None:
                    r.status, r.finished_at, r.results = status, _now(), list(results)
                    await db.commit()
        finally:
            running.pop(run_id, None)


def run_out(r: RunbookRun) -> dict:
    return {"id": r.id, "runbook_id": r.runbook_id, "status": r.status, "started_at": r.started_at,
            "finished_at": r.finished_at, "results": r.results or []}


def runbook_out(b: Runbook, last: RunbookRun | None = None) -> dict:
    return {"id": b.id, "name": b.name, "description": b.description, "steps": b.steps or [],
            "updated_at": b.updated_at, "last_run": run_out(last) if last else None}
