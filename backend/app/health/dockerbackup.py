"""Nachtelijke back-up van de database in Docker (review van 0.10.2: in Docker liep er geen enkele back-up).

Op Debian start systemd elke nacht homepage-backup (deploy/homepage-backup.sh) als gebruiker postgres. In Docker is
er geen systemd: de worker voert hetzelfde script uit, met de verbinding uit HOMEPAGE_DATABASE_URL, naar het volume
backups (/var/backups/homepage). Elk uur kijkt hij of de dump van vandaag er al is; de eerste van de dag na 03:30
(of meteen als de laatste ouder is dan 26 uur). De zelfcontrole (selfcheck) kijkt de dumps daarna na zoals op Debian.
"""

import asyncio
import logging
import os
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import unquote, urlsplit

from ..config import get_settings
from .selfcheck import list_dumps

log = logging.getLogger("homepage.dockerbackup")

EVERY = 3600
TIMEOUT = 1800
SCRIPT = Path("/app/deploy/homepage-backup.sh")
AFTER = (3, 30)


def pg_env(url: str) -> dict[str, str]:
    """PGHOST, PGPORT, PGUSER, PGPASSWORD en PGDATABASE uit een SQLAlchemy-URL (postgresql+asyncpg://...)."""
    u = urlsplit(url.replace("postgresql+asyncpg://", "postgresql://", 1))
    env = {"PGDATABASE": unquote(u.path.lstrip("/")) or "homepage"}
    if u.hostname:
        env["PGHOST"] = u.hostname
    if u.port:
        env["PGPORT"] = str(u.port)
    if u.username:
        env["PGUSER"] = unquote(u.username)
    if u.password:
        env["PGPASSWORD"] = unquote(u.password)
    return env


def due(folder: Path, now: datetime) -> bool:
    """Is er een nieuwe dump nodig? now: lokale tijd (HOMEPAGE_TIMEZONE)."""
    dumps = list_dumps(folder)
    names = {d["name"] for d in dumps}
    if f"homepage-{now.date().isoformat()}.dump" in names:
        return False
    try:
        newest = datetime.fromisoformat(dumps[0]["at"]) if dumps else None
    except (KeyError, ValueError):
        newest = None
    if newest is None or now - newest > timedelta(hours=26):
        return True
    return (now.hour, now.minute) >= AFTER


async def run_docker_backup() -> str | None:
    """Een dump maken als het tijd is. Geeft de naam van de nieuwe dump, of None (niet in Docker of niet nodig)."""
    s = get_settings()
    if s.beheerd_door.strip().lower() != "docker":
        return None
    folder = s.backup_dir
    # Bestandssysteem buiten de event loop: een trage NFS-mount mag de checks niet ophouden.
    if not await asyncio.to_thread(SCRIPT.is_file) or not await asyncio.to_thread(due, folder, datetime.now().astimezone()):
        return None
    env = {**os.environ, **pg_env(s.database_url), "BACKUP_DIR": str(folder)}
    proc = await asyncio.create_subprocess_exec("sh", str(SCRIPT), env=env, stdout=asyncio.subprocess.PIPE,
                                                stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await asyncio.wait_for(proc.communicate(), TIMEOUT)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        raise RuntimeError(f"back-up van de database duurde langer dan {TIMEOUT // 60} minuten") from None
    if proc.returncode != 0:
        text = (err or out or b"").decode(errors="replace").strip()[-1500:]
        raise RuntimeError(f"back-up van de database mislukt (code {proc.returncode}): {text}")
    newest = await asyncio.to_thread(list_dumps, folder)
    name = newest[0]["name"] if newest else None
    log.info("back-up van de database gemaakt: %s", name)
    return name
