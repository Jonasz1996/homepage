"""Toestand die bij één tegel hoort en in AppState staat ("net_tunnel:<id>", ...). Verdwijnt de tegel (verwijderd, met
zijn groep of pagina, gearchiveerd door ClusterForge, fabrieksreset), dan moet die toestand mee: een oude "tunnel down"
van een tegel die niet meer bestaat, hield anders voorgoed de tunnelmeldingen stil."""

from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import AppState, Service

TILE_PREFIXES = ("net_gw:", "net_tunnel:", "pbs_problems:")


def tile_id(key: str) -> int | None:
    """De id van de tegel in een sleutel als "net_tunnel:12", anders None."""
    for p in TILE_PREFIXES:
        if key.startswith(p) and key[len(p):].isdigit():
            return int(key[len(p):])
    return None


async def purge(db: AsyncSession, ids: set[int] | None = None) -> int:
    """Haalt de toestand weg van tegels die niet meer bestaan (of precies van ids). Geeft het aantal terug."""
    keys = (await db.execute(select(AppState.key).where(
        or_(*(AppState.key.like(p + "%") for p in TILE_PREFIXES))))).scalars().all()
    alive = set((await db.execute(select(Service.id))).scalars()) if ids is None else set()
    gone = [k for k in keys if (sid := tile_id(k)) is not None and (sid in ids if ids is not None else sid not in alive)]
    if gone:
        await db.execute(delete(AppState).where(AppState.key.in_(gone)))
    return len(gone)
