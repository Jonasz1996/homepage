"""Healthcheck van de worker in Docker: python -m app.health.beat (exit 0 = gezond).

De worker schrijft elke HEARTBEAT_EVERY seconden een hartslag in AppState (selfcheck.heartbeat). Is die ouder dan
MAX_AGE, dan hangt de worker (of hij krijgt de database niet): Docker toont de container dan als unhealthy, zodat een
monitor of autoheal het ziet. Een container die net start, krijgt de start_period van de healthcheck."""

import asyncio
import sys
from datetime import datetime, timezone

from .selfcheck import HEARTBEAT_EVERY, HEARTBEAT_KEY

MAX_AGE = max(180, 3 * HEARTBEAT_EVERY)


async def _age() -> float | None:
    from ..db import get_engine, get_maker
    from ..models import AppState

    get_engine("syslog")  # een kleine pool: dit is één query
    try:
        async with get_maker()() as db:
            st = await db.get(AppState, HEARTBEAT_KEY)
            at = (st.value or {}).get("at") if st else None
    finally:
        await get_engine().dispose()
    if not at:
        return None
    t = datetime.fromisoformat(at)
    return (datetime.now(timezone.utc) - t.replace(tzinfo=t.tzinfo or timezone.utc)).total_seconds()


def main() -> int:
    try:
        age = asyncio.run(asyncio.wait_for(_age(), 20))
    except Exception as e:  # noqa: BLE001 - elke fout (database weg, time-out) is ongezond
        print(f"geen hartslag te lezen: {type(e).__name__}", file=sys.stderr)
        return 1
    if age is None or age > MAX_AGE:
        print(f"hartslag van de worker te oud: {age if age is None else int(age)} s", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
