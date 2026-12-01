"""Een webhook per check (ronde 17, zoals Uptime Kuma): elke melding over de tegel (down, nog down, weer bereikbaar,
certificaat) gaat als JSON naar het adres bij de check. Discord leest "content", Slack en Mattermost "text"; de rest
(Home Assistant, n8n, een eigen script) kiest uit de velden.

De worker roept run_hooks elke tick op. Een cursor in app_state onthoudt tot welke melding alles verstuurd is. Lukt
een adres niet, dan staat de fout bij die tegel (hooks_state) en gaat het verder: geen herhaling, het meldingencentrum
heeft het al.
"""

import asyncio
import logging
import zlib
from datetime import datetime, timezone
from urllib.parse import urlsplit

import httpx
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import ensure_state
from ..models import Notification, Service
from ..schemas import blocked_webhook_host, blocked_webhook_ip

log = logging.getLogger("homepage.checkhooks")

STATE_KEY = "check_webhooks"
TIMEOUT = 10.0
# Zoveel meldingen per ronde; de rest in de volgende tick.
BATCH = 100
# Zoveel tegels tegelijk.
PARALLEL = 5
LOCK = zlib.crc32(b"homepage:checkhooks")
STATUS = {"err": "down", "warn": "down", "ok": "up", "info": "info"}


def payload(n: Notification, service: Service) -> dict:
    status = STATUS.get(n.level, "info")
    line = f"{n.title}: {n.body}" if n.body else n.title
    return {"content": line[:1900], "text": line[:3000], "title": n.title, "body": n.body, "level": n.level,
            "status": status, "time": (n.ts if n.ts.tzinfo else n.ts.replace(tzinfo=timezone.utc)).isoformat(),
            "service": {"id": service.id, "name": service.name, "url": service.url}}


async def _blocked(url: str) -> str | None:
    """Ronde 17 nr. 10: ook een naam die naar link-local of het dashboard zelf wijst, niet."""
    host = urlsplit(url).hostname or ""
    if blocked_webhook_host(host):
        return "Webhook naar het dashboard zelf of link-local: geweigerd"
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, None)
    except OSError:
        return None  # dan faalt het versturen zelf, met een duidelijkere fout
    if any(blocked_webhook_ip(str(i[4][0])) for i in infos):
        return f"Webhook: {host} wijst naar het dashboard zelf of link-local: geweigerd"
    return None


async def send(client: httpx.AsyncClient, url: str, body: dict) -> str | None:
    """Eén bericht; de fout, of None als het aankwam."""
    if why := await _blocked(url):
        return why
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
    # Ronde 17 nr. 4: per tegel in volgorde (down vóór weer bereikbaar), de tegels tegelijk: één trage webhook houdt
    # de andere niet op.
    per: dict[int, list[Notification]] = {}
    for n in rows:
        service = services.get(n.service_id)
        if service is not None and (service.check or {}).get("webhook"):
            per.setdefault(service.id, []).append(n)
    errors = dict(value.get("fouten") or {})
    when = (now or datetime.now(timezone.utc)).isoformat()
    gate = asyncio.Semaphore(PARALLEL)

    async def one(sid: int) -> int:
        service, ok = services[sid], 0
        async with gate:
            for n in per[sid]:
                error = await send(client, service.check["webhook"], payload(n, service))
                if error:
                    log.warning("webhook van %s mislukt: %s", service.name, error)
                    old = errors.get(str(sid)) or {}
                    errors[str(sid)] = {"fout": error, "op": when, "sinds": old.get("sinds") or when}
                else:
                    ok += 1
                    errors.pop(str(sid), None)
        return ok
    sent = sum(await asyncio.gather(*(one(sid) for sid in per)))
    value["cursor"] = rows[-1].id
    value["fouten"] = errors
    st.value = value
    await db.commit()
    return sent

