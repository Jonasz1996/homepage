"""Een webhook per check (ronde 17, zoals Uptime Kuma): elke melding over de tegel (down, nog down, weer bereikbaar,
certificaat) gaat als JSON naar het adres bij de check. Discord leest "content", Slack en Mattermost "text"; de rest
(Home Assistant, n8n, een eigen script) kiest uit de velden.

De worker roept run_hooks elke tick op. Een cursor in app_state onthoudt tot welke melding alles verstuurd is. Lukt
een adres niet, dan staat de fout bij die tegel (hooks_state) en gaat het verder: geen herhaling, het meldingencentrum
heeft het al.
"""

import logging
import zlib
from datetime import datetime, timezone

import httpx
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import ensure_state
from ..models import Notification, Service

log = logging.getLogger("homepage.checkhooks")

STATE_KEY = "check_webhooks"
TIMEOUT = 10.0
# Zoveel meldingen per ronde; de rest in de volgende tick.
BATCH = 100
LOCK = zlib.crc32(b"homepage:checkhooks")
STATUS = {"err": "down", "warn": "down", "ok": "up", "info": "info"}


def payload(n: Notification, service: Service) -> dict:
    status = STATUS.get(n.level, "info")
    line = f"{n.title}: {n.body}" if n.body else n.title
    return {"content": line[:1900], "text": line[:3000], "title": n.title, "body": n.body, "level": n.level,
            "status": status, "time": (n.ts if n.ts.tzinfo else n.ts.replace(tzinfo=timezone.utc)).isoformat(),
            "service": {"id": service.id, "name": service.name, "url": service.url}}


async def send(client: httpx.AsyncClient, url: str, body: dict) -> str | None:
    """Eén bericht; de fout, of None als het aankwam."""
    try:
        r = await client.post(url, json=body, timeout=TIMEOUT, follow_redirects=False)
    except httpx.HTTPError as e:
        return (f"{type(e).__name__}: {e}"[:300]) or type(e).__name__
    if r.status_code >= 300:
        return f"HTTP {r.status_code}"
    return None


async def run_hooks(db: AsyncSession, client: httpx.AsyncClient, now: datetime | None = None) -> int:
    """Nieuwe meldingen naar de webhook van hun check. Geeft terug hoeveel er verstuurd werden. Commit zelf."""
    if db.bind.dialect.name == "postgresql":
        got = (await db.execute(text("SELECT pg_try_advisory_xact_lock(:k)"), {"k": LOCK})).scalar()
        if not got:
            return 0
    st = await ensure_state(db, STATE_KEY, {})
    value = dict(st.value or {})
    if "cursor" not in value:
        # De eerste keer: niet alle oude meldingen nog eens versturen.
        value["cursor"] = int((await db.execute(select(func.max(Notification.id)))).scalar() or 0)
        st.value = value
        await db.commit()
        return 0
    rows = list((await db.execute(select(Notification).where(Notification.id > value["cursor"],
                                                             Notification.service_id.is_not(None))
                                  .order_by(Notification.id).limit(BATCH))).scalars())
    if not rows:
        await db.commit()
        return 0
    ids = {n.service_id for n in rows}
    services = {s.id: s for s in (await db.execute(select(Service).where(Service.id.in_(ids)))).scalars()}
    sent = 0
    errors = dict(value.get("fouten") or {})
    for n in rows:
        service = services.get(n.service_id)
        url = ((service.check or {}).get("webhook") if service else None) or None
        if not url:
            continue
        error = await send(client, url, payload(n, service))
        when = (now or datetime.now(timezone.utc)).isoformat()
        if error:
            log.warning("webhook van %s mislukt: %s", service.name, error)
            errors[str(service.id)] = {"fout": error, "op": when}
        else:
            sent += 1
            errors.pop(str(service.id), None)
    value["cursor"] = rows[-1].id
    value["fouten"] = errors
    st.value = value
    await db.commit()
    return sent

