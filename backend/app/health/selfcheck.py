"""De homepage bewaakt zichzelf: leeft de worker, is er een recente en leesbare back-up van de database, lukt het
terugzetten ervan (de maandelijkse test, deploy/homepage-backuptest.sh), hoe groot is de database, hoe vol de schijf,
telt de worker de checks nog per uur op, en staat er een kopie van back-up én sleutel buiten de container.

De kopie van secret.key wordt versleuteld met een wachtzin die alleen jij kent (scrypt + AES-GCM); de wachtzin
zelf wordt nergens bewaard. Terugzetten: python -m app.health.selfcheck decrypt secret.key.enc > secret.key
"""

import asyncio
import base64
import hashlib
import json
import logging
import os
import shutil
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import get_settings
from ..db import ensure_state
from ..deps import event, notify
from ..models import AppState
from ..monitoring import rollup
from ..monitoring.checks import kill
from ..syslog import server as rxs

log = logging.getLogger("homepage.health")

SELFCHECK_EVERY = 3600
HEARTBEAT_EVERY = 60
HEARTBEAT_KEY = "worker"
STATE_KEY = "selfcheck"
KEY_STATE = "offsite_key"
WORKER_STALE = timedelta(minutes=5)
BACKUP_STALE = timedelta(hours=36)
# Schijf: oranje vanaf 75% (dan ruimt de schijfbewaker oude logregels op), rood vanaf 90%.
DISK_WARN = 75
DISK_ERR = 90
GUARD_KEY = "diskguard"
# Het percentage is gebruikt/totaal. Op ext4 is 5% voor root gereserveerd: PostgreSQL vindt dan al rond 95% geen
# plaats meer, niet pas bij 100%.
DISK_FULL = ("Raakt de vrije ruimte op, dan stopt PostgreSQL (op ext4 al rond 95%: de rest is voor root). "
             "Ruim op of maak de schijf van de CT groter.")
OFFSITE_KEEP_DAYS = 30
MIN_PASSPHRASE = 12
# Het resultaat van de maandelijkse test van de back-up (deploy/homepage-backuptest.sh schrijft het in de map met
# back-ups). Is de laatste geslaagde test ouder dan RESTORE_STALE, dan loopt de timer niet (of is er nog geen).
RESTORE_FILE = "backuptest"
RESTORE_LOG = "backuptest.log"
RESTORE_STALE = timedelta(days=40)
RESTORE_RUN = "systemctl start homepage-backuptest"
RESTORE_STATUS = {"1": "ok", "0": "fout", "overgeslagen": "overgeslagen"}
KEY_STALE = ("secret.key veranderde nadat je de wachtzin instelde: met de sleutel in de kopie buiten de container zijn "
             "de nieuwe back-ups onleesbaar. Stel de wachtzin opnieuw in (hw → homepage zelf).")
README = """Kopie van de homepage-database, gemaakt door de homepage zelf.

homepage-JJJJ-MM-DD.dump  pg_dump -Fc van de database (dagelijks, {keep} dagen bewaard), zonder de logregels:
                          de tabel log_entries is na het terugzetten leeg
secret.key.enc            de sleutel waarmee wachtwoorden en API-sleutels in de database versleuteld zijn,
                          zelf versleuteld met jouw wachtzin
noodplan.html             het noodplan (wat draait waar, back-ups, terugzetten), elke maandag bijgewerkt: open het
noodplan.md               in een browser en druk het af; noodplan.md is hetzelfde als platte tekst

Bij de laatste kopie: {versions}.

Terugzetten op een nieuwe container, als root, na install.sh (dat zet PostgreSQL, TimescaleDB en de code klaar). Na
een mislukte update in dezelfde container is het homepage-terugzetten.
  cd /opt/homepage/backend
  ../.venv/bin/python -m app.health.selfcheck decrypt /pad/naar/secret.key.enc > /etc/homepage/secret.key
  chown root:homepage /etc/homepage/secret.key && chmod 640 /etc/homepage/secret.key
  systemctl stop homepage-api homepage-worker homepage-syslog
  runuser -u postgres -- dropdb --force --if-exists homepage
  runuser -u postgres -- createdb -T template0 -O homepage homepage
{ts_voor}  runuser -u postgres -- pg_restore -d homepage /pad/naar/homepage-JJJJ-MM-DD.dump 2> /root/pg_restore.log
{ts_na}  homepage-herstelfouten /root/pg_restore.log    # zonder uitvoer: in orde
  # De database bijwerken tot de versie van de code, zoals install.sh dat doet:
  set -a; . /etc/homepage/homepage.env; set +a
  runuser -u homepage -- env HOMEPAGE_DATABASE_URL="$HOMEPAGE_DATABASE_URL" ../.venv/bin/alembic upgrade head
  systemctl start homepage-api homepage-worker homepage-syslog
Loopt er iets mis: homepage-diagnose zet alles samen in één bestand.
"""


# --- worker leeft ---------------------------------------------------------------------------------------------

async def heartbeat(db: AsyncSession, started: datetime) -> None:
    now = datetime.now(timezone.utc).replace(microsecond=0)
    from ..codeversie import STARTED as code

    value = {"at": now.isoformat(), "started": started.isoformat(), "pid": os.getpid(), "code": code}
    st = await db.get(AppState, HEARTBEAT_KEY)
    if st:
        st.value = value
    else:
        db.add(AppState(key=HEARTBEAT_KEY, value=value))
    from .. import nodesleutel

    await nodesleutel.worker_beat(db, now)


def worker_status(value: dict | None, now: datetime) -> dict:
    if not value or not value.get("at"):
        return {"ok": False, "at": None, "started": None, "why": "de worker heeft nog nooit gemeld dat hij draait"}
    at = datetime.fromisoformat(value["at"])
    ok = now - at < WORKER_STALE
    return {"ok": ok, "at": value["at"], "started": value.get("started"),
            "why": None if ok else f"laatste teken van leven {int((now - at).total_seconds() // 60)} min geleden"}


def syslog_status(value: dict | None, now: datetime) -> dict | None:
    """De syslog-ontvanger, uit wat hij elke minuut bewaart (AppState "syslog"): draait hij nog, en wat raakte er
    het laatste etmaal niet in de database (loss, anders None). None als hij zich nog nooit meldde (bv. nog niet
    herstart na de update): dan ook geen alarm."""
    if not value or not value.get("at"):
        return None
    at = datetime.fromisoformat(value["at"])
    ok = now - at < WORKER_STALE
    loss = value.get("loss") or None
    recent = bool(loss and now - datetime.fromisoformat(loss["at"]) < timedelta(hours=rxs.LOSS_HOURS))
    return {**value, "ok": ok, "loss": loss if recent else None,
            "why": None if ok else f"laatste teken van leven {int((now - at).total_seconds() // 60)} min geleden"}


async def check_worker(db: AsyncSession) -> dict:
    """Vanuit de API: de worker kan zijn eigen dood niet melden, dus de API doet dat (één keer)."""
    now = datetime.now(timezone.utc)
    hb = await db.get(AppState, HEARTBEAT_KEY)
    status = worker_status(hb.value if hb else None, now)
    flag = await db.get(AppState, "worker_alert")
    alerted = bool(flag and flag.value.get("down"))
    if hb and not status["ok"] and not alerted:
        notify(db, "De worker van de homepage draait niet",
               f"{status['why']}. Checks, meldingen en back-up-kopieën staan stil.\n"
               "Op de container: systemctl status homepage-worker; journalctl -u homepage-worker -n 50",
               level="err", source="homepage")
        await _set_flag(db, flag, True)
    elif status["ok"] and alerted:
        event(db, "gezondheid", "De worker van de homepage draait weer", level="ok")
        await _set_flag(db, flag, False)
    return status


async def _set_flag(db: AsyncSession, flag: AppState | None, down: bool) -> None:
    # Twee verzoeken tegelijk mogen niet allebei een nieuwe rij proberen toe te voegen.
    flag = flag or await ensure_state(db, "worker_alert")
    flag.value = {"down": down}


# --- back-ups -------------------------------------------------------------------------------------------------

def list_dumps(folder: Path) -> list[dict]:
    try:
        files = [p for p in folder.glob("homepage-*.dump") if p.is_file()]
    except OSError:
        return []
    out = []
    for p in files:
        st = p.stat()
        out.append({"name": p.name, "size": st.st_size,
                    "at": datetime.fromtimestamp(st.st_mtime, timezone.utc).replace(microsecond=0).isoformat()})
    return sorted(out, key=lambda d: d["at"], reverse=True)


def _pg_restore() -> str | Path | None:
    return shutil.which("pg_restore") or next(iter(sorted(Path("/usr/lib/postgresql").glob("*/bin/pg_restore"))), None)


async def verify_dump(path: Path) -> tuple[bool | None, str | None]:
    """pg_restore --list leest de inhoudstafel: een afgebroken of lege dump valt zo op, zonder database nodig."""
    exe = await asyncio.to_thread(_pg_restore)
    if not exe:
        return None, "pg_restore niet gevonden"
    try:
        proc = await asyncio.create_subprocess_exec(str(exe), "--list", str(path), stdout=asyncio.subprocess.PIPE,
                                                    stderr=asyncio.subprocess.PIPE)
    except OSError as e:
        return None, type(e).__name__
    try:
        out, err = await asyncio.wait_for(proc.communicate(), 120)
    except (asyncio.TimeoutError, asyncio.CancelledError) as e:
        await kill(proc)  # anders blijft pg_restore draaien
        if isinstance(e, asyncio.CancelledError):
            raise
        return None, type(e).__name__
    if proc.returncode != 0:
        return False, (err.decode(errors="replace").strip().splitlines() or ["onleesbaar"])[-1][:200]
    tables = sum(1 for line in out.decode(errors="replace").splitlines() if " TABLE DATA " in line)
    return (tables > 0), f"{tables} tabellen"


def read_restore(folder: Path) -> dict | None:
    """Het resultaat van de laatste test van de back-up: regels key=value (deploy/homepage-backuptest.sh). None als de
    test er nog nooit was (of het bestand onleesbaar is)."""
    try:
        raw = (folder / RESTORE_FILE).read_text(errors="replace")
    except OSError:
        return None
    v = {}
    for line in raw.splitlines():
        k, _, x = line.partition("=")
        v[k.strip()] = x.strip()
    try:
        at = datetime.fromisoformat(v.get("at", "")).isoformat()
    except ValueError:
        return None
    tables = {}
    for part in v.get("tabellen", "").split(","):
        name, _, n = part.rpartition(":")
        if name and n.isdigit():
            tables[name[:63]] = int(n)
    secs = v.get("seconden", "")
    return {"at": at, "dump": v.get("dump", "")[:100] or None, "status": RESTORE_STATUS.get(v.get("ok", ""), "fout"),
            "why": v.get("why", "")[:300] or None, "seconds": int(secs) if secs.isdigit() else None,
            "alembic": v.get("alembic", "")[:32] or None, "tables": tables,
            "timescaledb": v.get("timescaledb", "")[:20] or None, "postgresql": v.get("postgresql", "")[:20] or None,
            # pg_restore liep deze keer: dan staat wat het schreef in backuptest.log.
            "log": v.get("log") == "1"}


def restore_state(found: dict | None, prev: dict, now: datetime) -> dict:
    """Wat de zelfcontrole van de test bijhoudt: het laatste resultaat, wanneer de test laatst lukte, en sinds wanneer
    er nog geen is (voor de waarschuwing na RESTORE_STALE)."""
    if found is None:
        return {"status": None, "last_ok": prev.get("last_ok"),
                "missing_since": prev.get("missing_since") or now.isoformat()}
    return {**found, "last_ok": found["at"] if found["status"] == "ok" else prev.get("last_ok")}


def key_sha256(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


# --- database en schijf ---------------------------------------------------------------------------------------

async def db_versions(db: AsyncSession) -> dict:
    """Versies van PostgreSQL en TimescaleDB (die van de extensie in deze database), voor LEESMIJ.txt."""
    if db.bind.dialect.name != "postgresql":
        return {}
    pg = (await db.execute(text("SELECT current_setting('server_version')"))).scalar() or ""
    ts = (await db.execute(text("SELECT extversion FROM pg_extension WHERE extname = 'timescaledb'"))).scalar()
    return {"postgresql": pg.split(" ")[0] or None, "timescaledb": ts}


async def db_size(db: AsyncSession) -> dict:
    if db.bind.dialect.name != "postgresql":
        return {"total": None, "tables": []}
    total = (await db.execute(text("SELECT pg_database_size(current_database())"))).scalar()
    rows = (await db.execute(text(
        "SELECT c.relname, pg_total_relation_size(c.oid) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p')"))).all()
    tables = dict(rows)
    try:
        async with db.begin_nested():
            tables.update((await db.execute(text(
                "SELECT hypertable_name, hypertable_size(format('%I.%I', hypertable_schema, hypertable_name)::regclass) "
                "FROM timescaledb_information.hypertables"))).all())
    except SQLAlchemyError:  # geen TimescaleDB: dan alleen de gewone tabellen
        pass
    top = sorted(({"name": k, "size": v} for k, v in tables.items() if v), key=lambda t: -t["size"])[:10]
    return {"total": total, "tables": top}


def disk(path: Path) -> dict | None:
    try:
        u = shutil.disk_usage(path)
    except OSError:
        return None
    return {"path": str(path), "total": u.total, "used": u.used, "free": u.free, "pct": round(u.used * 100 / u.total, 1)}


def measure_disks(backup_dir: Path) -> list[dict]:
    """De schijf van de container en die van de back-ups (meestal dezelfde: dan één keer)."""
    disks = [d for d in (disk(Path("/")), disk(backup_dir) if backup_dir.exists() else None) if d]
    return list({d["total"]: d for d in disks}.values())


def disk_level(pct: float) -> str | None:
    return "err" if pct >= DISK_ERR else "warn" if pct >= DISK_WARN else None


def disk_alert(value: dict) -> str | None:
    """Ernst van de schijf uit de toestand van de zelfcontrole (vroeger True/False, True was vanaf 90%)."""
    a = (value.get("alerts") or {}).get("disk")
    return "err" if a is True else a or None


# --- versleutelde sleutel -------------------------------------------------------------------------------------

def _kdf(salt: bytes, n: int) -> Scrypt:
    return Scrypt(salt=salt, length=32, n=n, r=8, p=1)


def encrypt_key(secret: bytes, passphrase: str, n: int = 2 ** 15) -> dict:
    salt, nonce = os.urandom(16), os.urandom(12)
    key = _kdf(salt, n).derive(passphrase.encode())
    ct = AESGCM(key).encrypt(nonce, secret, b"homepage-secret-key")
    b = lambda x: base64.b64encode(x).decode()
    return {"v": 1, "kdf": "scrypt", "n": n, "r": 8, "p": 1, "salt": b(salt), "nonce": b(nonce), "ct": b(ct)}


def decrypt_key(blob: dict, passphrase: str) -> bytes:
    d = lambda k: base64.b64decode(blob[k])
    key = _kdf(d("salt"), int(blob["n"])).derive(passphrase.encode())
    return AESGCM(key).decrypt(d("nonce"), d("ct"), b"homepage-secret-key")


# --- kopie buiten de container --------------------------------------------------------------------------------

# De stappen voor TimescaleDB, rond pg_restore: de extensie in de versie van de kopie (en welke er hier klaarstaan).
TS_VOOR = """  # {uitleg} Welke versies hier klaarstaan:
  runuser -u postgres -- psql -X -c "SELECT version FROM pg_available_extension_versions WHERE name = 'timescaledb'"
{pakket}  runuser -u postgres -- psql -X -d homepage -c "CREATE EXTENSION timescaledb VERSION '{ts}'" -c "SELECT timescaledb_pre_restore()"
"""
TS_NA = """  runuser -u postgres -- psql -X -d homepage -c "SELECT timescaledb_post_restore()"
"""


def readme(versions: dict) -> str:
    """LEESMIJ.txt in de standaardtaal van de installatie (app/i18n.py)."""
    from ..i18n import tr
    return tr(_readme(versions))


def _readme(versions: dict) -> str:
    """LEESMIJ.txt bij de kopie buiten de container, met de versies van PostgreSQL en TimescaleDB erin: een dump met
    TimescaleDB zet je terug met dezelfde versie van de extensie, en net die weet je niet meer als de container weg is.
    Dezelfde opdrachten als in homepage-terugzetten (deploy/terugzetten.sh), plus de migraties van install.sh: de code
    op een nieuwe container is meestal nieuwer dan de kopie."""
    pg, ts = versions.get("postgresql"), versions.get("timescaledb")
    if not pg:
        return README.format(keep=OFFSITE_KEEP_DAYS, versions="versies van PostgreSQL en TimescaleDB onbekend",
                             ts_voor=TS_VOOR.format(
                                 uitleg="Heeft de kopie TimescaleDB nodig (homepage-dumpinfo /pad/naar/homepage-JJJJ-"
                                        "MM-DD.dump zegt dan timescaledb),\n  # dan in dezelfde versie als bij de "
                                        "back-up; anders de regels met timescaledb overslaan.",
                                 pakket="", ts="<versie>"),
                             ts_na=TS_NA)
    if not ts:
        return README.format(keep=OFFSITE_KEEP_DAYS, versions=f"PostgreSQL {pg}, zonder TimescaleDB", ts_voor="",
                             ts_na="")
    major = pg.split(".")[0]
    return README.format(
        keep=OFFSITE_KEEP_DAYS, versions=f"PostgreSQL {pg} met TimescaleDB {ts}",
        ts_voor=TS_VOOR.format(
            uitleg=f"TimescaleDB in dezelfde versie als bij de back-up, {ts}.",
            pakket=f"  # Staat {ts} er niet bij: apt install timescaledb-2-{ts}-postgresql-{major} (draait hier een "
                   f"andere versie van\n  # PostgreSQL, zie pg_lsclusters, dan die in plaats van {major}). Elke versie "
                   f"van TimescaleDB werkt maar met een paar\n  # versies van PostgreSQL: neem bij voorkeur ook "
                   f"PostgreSQL {major}.\n",
            ts=ts),
        ts_na=TS_NA)


def offsite_copy(src: Path, dst: Path, key_blob: dict | None, now: datetime, versions: dict | None = None) -> dict:
    """Nieuwste dumps en de versleutelde sleutel naar dst kopiëren. Gooit OSError als het niet lukt."""
    if not dst.is_dir():
        raise OSError(f"map {dst} bestaat niet (koppel er een NAS-share, PBS-opslag of USB-schijf aan)")
    if not os.access(dst, os.W_OK):
        raise OSError(f"geen schrijfrechten op {dst} voor gebruiker homepage")
    copied = []
    for d in list_dumps(src)[:3]:
        target = dst / d["name"]
        if target.exists() and target.stat().st_size == d["size"]:
            continue
        tmp = dst / f".{d['name']}.part"
        shutil.copyfile(src / d["name"], tmp)
        os.replace(tmp, target)
        copied.append(d["name"])
    if key_blob:
        enc = json.dumps(key_blob, indent=1)
        kp = dst / "secret.key.enc"
        if not kp.exists() or kp.read_text() != enc:
            kp.write_text(enc)
            copied.append(kp.name)
    rp = dst / "LEESMIJ.txt"
    content = readme(versions or {})
    if not rp.exists() or rp.read_text() != content:
        rp.write_text(content)
    for d in list_dumps(dst)[1:]:
        if now - datetime.fromisoformat(d["at"]) > timedelta(days=OFFSITE_KEEP_DAYS):
            (dst / d["name"]).unlink(missing_ok=True)
    there = list_dumps(dst)
    return {"copied": copied, "latest": there[0] if there else None, "count": len(there),
            "key": (dst / "secret.key.enc").exists()}


async def _key_stale(db: AsyncSession, key: dict, path: Path) -> bool:
    """Hoort de versleutelde sleutel nog bij secret.key? Bij het instellen van de wachtzin komt de sha256 van
    secret.key ernaast (routers/health.py); verandert secret.key daarna, dan is de kopie buiten de container oud."""
    now_sha = key_sha256(path)
    if now_sha is None:
        return False
    if key.get("sha256"):
        return key["sha256"] != now_sha
    # Ingesteld voor deze controle bestond: de sleutel van nu aannemen (secret.key verandert zo goed als nooit). Met een
    # slot op de rij, en alleen als de wachtzin intussen niet opnieuw ingesteld werd: die nieuwe blijft dan staan.
    row = await db.get(AppState, KEY_STATE, with_for_update=True, populate_existing=True)
    if row and (row.value or {}).get("at") == key.get("at") and not (row.value or {}).get("sha256"):
        row.value = {**row.value, "sha256": now_sha}
    return False


# --- alles samen ----------------------------------------------------------------------------------------------

# Naast de pools van API, worker en syslog: psql, pg_dump, terugzetten.sh en een migratie moeten er nog bij kunnen.
CONN_MARGIN = 10
CONN_BUSY = 0.8


async def db_connections(db: AsyncSession) -> dict | None:
    """Laat PostgreSQL genoeg verbindingen toe voor wat het dashboard kan openen (verbeterplan ronde 3, stap 2)?
    Te weinig geeft bij drukte "too many clients": valse down-meldingen, en zelfherstel kan een gezonde service
    herstarten. {max, reserved, need, used, level, why}; None zonder PostgreSQL of als het niet te lezen is."""
    from ..db import pool_max

    if db.bind.dialect.name != "postgresql":
        return None
    try:
        mx = int((await db.execute(text("SELECT current_setting('max_connections')"))).scalar() or 0)
        reserved = int((await db.execute(text("SELECT current_setting('superuser_reserved_connections')"))).scalar() or 0)
        used = int((await db.execute(text("SELECT count(*) FROM pg_stat_activity WHERE backend_type = 'client backend'")))
                   .scalar() or 0)
    except Exception:  # noqa: BLE001 - zonder rechten op pg_settings: niets zeggen
        return None
    need = sum(pool_max(r) for r in ("api", "worker", "syslog")) + CONN_MARGIN
    room = mx - reserved
    level, why = None, None
    if room < need:
        level = "warn"
        why = (f"PostgreSQL laat {room} verbindingen toe (max_connections {mx}, waarvan {reserved} voor de beheerder), "
               f"het dashboard kan er tot {need - CONN_MARGIN} openen, plus {CONN_MARGIN} marge voor psql en back-ups. "
               f"Zet max_connections op minstens {need + reserved} in postgresql.conf en herstart PostgreSQL, of "
               "verklein HOMEPAGE_DB_POOL_WORKER en HOMEPAGE_DB_POOL_API.")
    elif used >= room * CONN_BUSY:
        level = "warn"
        why = (f"Er zijn nu {used} van de {room} verbindingen in gebruik. Draait er nog iets anders op deze database, "
               "of meer dan één dashboard (ClusterForge-nodes), zet max_connections dan hoger.")
    return {"max": mx, "reserved": reserved, "need": need, "used": used, "level": level, "why": why}


async def run_selfcheck(db: AsyncSession, offsite_on: bool) -> dict:
    s = get_settings()
    now = datetime.now(timezone.utc).replace(microsecond=0)
    state = await db.get(AppState, STATE_KEY)
    prev = state.value if state else {}
    ks = await db.get(AppState, KEY_STATE) if offsite_on else None
    key = dict(ks.value or {}) if ks else {}
    guard = await db.get(AppState, GUARD_KEY)
    hourly = await rollup.lag(db, now)
    conns = await db_connections(db)
    versions = await db_versions(db) if offsite_on else {}
    # Alles gelezen: geen transactie open tijdens het nakijken en kopiëren van de dumps (kan minuten duren). Tot de
    # kopie hieronder dus niets meer lezen: dat opent een nieuwe transactie die tijdens de kopie blijft openstaan.
    await db.commit()
    dumps = list_dumps(s.backup_dir)
    latest = dumps[0] if dumps else None
    verified = prev.get("verified") or {}
    if latest and (verified.get("name") != latest["name"] or verified.get("size") != latest["size"]):
        ok, why = await verify_dump(s.backup_dir / latest["name"])
        verified = {"name": latest["name"], "size": latest["size"], "ok": ok, "why": why}
        if ok is False:
            notify(db, "Back-up van de homepage is onleesbaar", f"{latest['name']}: {why}", level="err",
                   source="homepage")
    stale = latest is None or now - datetime.fromisoformat(latest["at"]) > BACKUP_STALE
    alerts = dict(prev.get("alerts") or {})
    if stale and not alerts.get("stale"):
        notify(db, "Geen recente back-up van de homepage",
               (f"Laatste: {latest['name']}" if latest else f"Geen enkele dump in {s.backup_dir}") +
               "\nKijk na: systemctl status homepage-backup.timer homepage-backup.service", level="err",
               source="homepage")
    alerts["stale"] = stale
    # Melden alleen als de instelling te krap is (blijft zo tot je ze aanpast); druk op een moment staat in Aandacht.
    c = conns or {}
    conn_why = c.get("why") if c and c["max"] - c["reserved"] < c["need"] else None
    if conn_why and not alerts.get("connections"):
        notify(db, "PostgreSQL laat te weinig verbindingen toe", conn_why, level="warn", source="homepage")
    alerts["connections"] = bool(conn_why)

    # De maandelijkse test van de back-up: één melding per mislukte test.
    restore = restore_state(read_restore(s.backup_dir), prev.get("restore") or {}, now)
    if restore["status"] == "fout" and alerts.get("restore") != restore["at"]:
        notify(db, "Back-up van de homepage lukt niet terug te zetten",
               f"{restore['dump'] or 'De nieuwste dump'}: {restore['why'] or 'onbekende fout'}\n" +
               (f"Wat pg_restore schreef: {s.backup_dir / RESTORE_LOG}. " if restore.get("log") else "") +
               f"Opnieuw proberen: {RESTORE_RUN}",
               level="err", source="homepage")
        alerts["restore"] = restore["at"]
    elif restore["status"] == "ok" and alerts.get("restore"):
        event(db, "gezondheid", "Terugzetten van de back-up van de homepage lukt weer", level="ok")
        alerts["restore"] = None

    disks = measure_disks(s.backup_dir)
    d = max(disks, key=lambda d: d["pct"], default=None)
    level = disk_level(d["pct"]) if d else None
    was = disk_alert({"alerts": alerts})
    # Eén melding per keer dat de schijf volloopt, en nog één als het van oranje naar rood gaat. Tussen 75 en 90%
    # meldt de schijfbewaker het al als hij aan het opruimen is (met wat hij opruimde en wat de schijf vult).
    told = level == "warn" and bool(guard and (guard.value or {}).get("since"))
    if level and (was is None or (level, was) == ("err", "warn")) and not told:
        body = f"{d['path']}: nog {d['free'] // 2**20} MB vrij"
        if level == "err":
            body += "\n" + DISK_FULL
        notify(db, f"Schijf van de homepage is {d['pct']:.0f}% vol", body, level=level, source="homepage")
    alerts["disk"] = level

    offsite = {"enabled": offsite_on, "dir": str(s.offsite_dir), "error": None}
    if offsite_on:
        blob = key.get("blob")
        try:
            offsite.update(await asyncio.to_thread(offsite_copy, s.backup_dir, s.offsite_dir, blob, now, versions))
            offsite["at"] = now.isoformat()
            if not blob:
                offsite["error"] = "sleutel nog niet meegekopieerd: stel een wachtzin in"
        except OSError as e:
            offsite["error"] = str(e)[:300]
            offsite["at"] = (prev.get("offsite") or {}).get("at")
        err = offsite["error"] if offsite.get("count") is None else None
        if err and alerts.get("offsite") != err:
            notify(db, "Kopie van de back-up buiten de container mislukt", err, level="warn", source="homepage")
        elif not err and alerts.get("offsite"):
            event(db, "gezondheid", "Kopie van de back-up buiten de container lukt weer", level="ok")
        alerts["offsite"] = err
        offsite["key_stale"] = bool(blob) and await _key_stale(db, key, s.secret_key_file)
        if offsite["key_stale"] and not alerts.get("offsite_key"):
            notify(db, "Sleutel in de kopie buiten de container is verouderd", KEY_STALE, level="warn",
                   source="homepage")
        alerts["offsite_key"] = offsite["key_stale"]

    value = {"checked_at": now.isoformat(), "backups": dumps[:14], "backup_dir": str(s.backup_dir),
             "verified": verified, "stale": stale, "restore": restore, "db": await db_size(db), "disks": disks,
             "offsite": offsite, "rollup": hourly, "connections": conns, "alerts": alerts}
    if state:
        state.value = value
    else:
        db.add(AppState(key=STATE_KEY, value=value))
    return value


def _main(argv: list[str]) -> int:
    import getpass

    if len(argv) != 2 or argv[0] != "decrypt":
        print("gebruik: python -m app.health.selfcheck decrypt secret.key.enc > secret.key", file=sys.stderr)
        return 2
    blob = json.loads(Path(argv[1]).read_text())
    try:
        sys.stdout.write(decrypt_key(blob, getpass.getpass("wachtzin: ")).decode())
    except Exception:  # noqa: BLE001 - commando voor de beheerder: elke fout is "lukt niet"
        print("Verkeerde wachtzin of beschadigd bestand.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
