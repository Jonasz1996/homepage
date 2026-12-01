"""De maandelijkse test van de eigen back-up (deploy/homepage-backuptest.sh), welke fouten van pg_restore tellen
(deploy/herstelfouten.sh) en of een dump TimescaleDB nodig heeft (deploy/dumpinfo.sh): homepage-terugzetten gebruikt
die twee ook.

De scripts lopen hier echt: de dump komt van homepage-backup.sh (zo is dit ook de test van het weglaten van de
logregels, met TimescaleDB in de chunks), het terugzetten gebeurt in een eigen testdatabase, met pg_dump en co. van
dezelfde of een nieuwere versie dan de server. In de CI ontbreken die nooit (HOMEPAGE_TEST_PG_CLIENT=verplicht);
elders slaan de tests zonder hen over.
"""

import os
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import create_async_engine

from app.health import selfcheck as sc

from .conftest import BACKEND, TEST_DB
from .test_migraties_met_gegevens import aparte_database, alembic, bouw, timescale

DEPLOY = BACKEND.parent / "deploy"
TOOLS = ("pg_dump", "pg_restore", "psql", "createdb", "dropdb")
pg = pytest.mark.skipif(TEST_DB.startswith("sqlite"), reason="productie draait op PostgreSQL")


def herstelfouten(tmp_path: Path, log: str) -> tuple[int, list[str]]:
    p = tmp_path / "pg_restore.log"
    p.write_text(log)
    r = subprocess.run(["sh", str(DEPLOY / "herstelfouten.sh"), str(p)], capture_output=True, text=True)
    return r.returncode, r.stdout.splitlines()


EXTENSIE = ('pg_restore: error: could not execute query: ERROR:  extension "timescaledb" already exists\n'
            "Command was: CREATE EXTENSION IF NOT EXISTS timescaledb WITH SCHEMA public;\n\n\n"
            "pg_restore: error: could not execute query: ERROR:  must be owner of extension timescaledb\n"
            "Command was: COMMENT ON EXTENSION timescaledb IS 'Enables scalable inserts and complex queries';\n\n\n"
            "pg_restore: warning: errors ignored on restore: 2\n")


def test_welke_fouten_van_pg_restore_tellen(tmp_path):
    assert herstelfouten(tmp_path, "") == (0, [])
    # Over de extensie zelf: die maakt het terugzetten eerst zelf aan, dus normaal.
    assert herstelfouten(tmp_path, EXTENSIE) == (0, [])
    # De gegevens van een tabel niet teruggezet: telt altijd, ook naast de normale meldingen.
    copy = 'pg_restore: error: COPY failed for table "users": ERROR:  invalid input syntax for type integer\n'
    assert herstelfouten(tmp_path, EXTENSIE + copy) == (1, ['COPY failed for table "users": ERROR:  invalid input '
                                                            'syntax for type integer'])
    assert herstelfouten(tmp_path, 'pg_restore: error: COPY failed for table "hypertable": ERROR:  extension '
                                   '"timescaledb" kapot\n')[0] == 1
    # Iets anders dan de extensie: telt, ook als de fout over timescaledb gaat.
    idx = ('pg_restore: error: could not execute query: ERROR:  relation "ix_users" already exists\n'
           "Command was: CREATE INDEX ix_users ON public.users USING btree (username);\n")
    assert herstelfouten(tmp_path, idx) == (1, ['could not execute query: ERROR:  relation "ix_users" already exists'])
    pre = ('pg_restore: error: could not execute query: ERROR:  extension "timescaledb" must be preloaded\n'
           "Command was: SELECT public.create_hypertable('public.readings', 'ts');\n")
    assert herstelfouten(tmp_path, pre)[0] == 1
    # Een afgebroken dump, en hoe pg_restore van voor PostgreSQL 12 het schreef.
    assert herstelfouten(tmp_path, "pg_restore: error: could not read from input file: end of file\n") == (
        1, ["could not read from input file: end of file"])
    assert herstelfouten(tmp_path, "pg_restore: [archiver (db)] could not execute query: ERROR:  kapot\n"
                                   "Command was: CREATE TABLE x ();\n")[0] == 1
    # Veel fouten: de eerste 20, en hoeveel er nog zijn.
    many = "".join(f'pg_restore: error: could not execute query: ERROR:  relation "t{i}" already exists\n'
                   f"Command was: CREATE TABLE public.t{i} ();\n\n" for i in range(25))
    rc, lines = herstelfouten(tmp_path, many)
    assert rc == 1 and len(lines) == 21 and lines[-1] == "… en nog 5 fouten"


def test_terugzetten_en_installatie_gebruiken_het():
    # homepage-terugzetten keurt het terugzetten af zoals de test van de back-up, niet meer alleen op alembic_version,
    # en beslist net zo of er TimescaleDB nodig is.
    t = (DEPLOY / "terugzetten.sh").read_text()
    assert "HERSTELFOUTEN=/usr/local/sbin/homepage-herstelfouten\n" in t and "LOG=/tmp/homepage-terugzetten.log\n" in t
    assert re.search(r'if ! fouten=\$\("\$HERSTELFOUTEN" "\$LOG"\)', t)
    assert "DUMPINFO=/usr/local/sbin/homepage-dumpinfo\n" in t and 'info=$(pg "$DUMPINFO" "$DUMP")' in t
    b = (DEPLOY / "homepage-backuptest.sh").read_text()
    assert "DI=${DUMPINFO:-/usr/local/sbin/homepage-dumpinfo}" in b and 'if [ "$(sh "$DI" "$D" 2>/dev/null)"' in b
    # Bij elke installatie en update: de scripts, de dienst en de timer (op de 1e van de maand om 04:15).
    i = (DEPLOY / "install.sh").read_text()
    assert '"$APP_DIR/deploy/herstelfouten.sh" /usr/local/sbin/homepage-herstelfouten' in i
    assert '"$APP_DIR/deploy/dumpinfo.sh" /usr/local/sbin/homepage-dumpinfo' in i
    assert '"$APP_DIR/deploy/homepage-backuptest.sh" /usr/local/sbin/homepage-backuptest' in i
    assert re.search(r"systemctl enable --now .*homepage-backuptest\.timer", i)
    assert "OnCalendar=*-*-01 04:15:00" in (DEPLOY / "homepage-backuptest.timer").read_text()
    unit = (DEPLOY / "homepage-backuptest.service").read_text()
    assert "User=postgres" in unit and "ReadWritePaths=/var/backups/homepage\n" in unit


def test_weigert_de_echte_database(tmp_path):
    r = subprocess.run(["sh", str(DEPLOY / "homepage-backuptest.sh")], capture_output=True, text=True,
                       env={**os.environ, "BACKUP_DIR": str(tmp_path), "PGDATABASE": "homepage",
                            "BACKUPTEST_DB": "homepage"})
    assert r.returncode == 2 and "andere" in r.stderr and not (tmp_path / sc.RESTORE_FILE).exists()


# Wat pg_dump zegt als de compressie van TimescaleDB een chunk vervangt tussen zijn lijst en zijn LOCK TABLE (zo in
# de CI gezien, met TimescaleDB 2.30 op PostgreSQL 17).
VERDWENEN = 'pg_dump: error: query failed: ERROR:  relation "_timescaledb_internal._hyper_1_1_chunk" does not exist'


def nep_pg_dump(d: Path, fouten: list[str]) -> Path:
    """Een pg_dump die eerst een half bestand schrijft (na -f) en dan de volgende fout uit de lijst geeft; zijn de
    fouten op, dan een dump. Hoe vaak het liep, staat in d/pg_dump.n."""
    d.mkdir(exist_ok=True)
    (d / "pg_dump.fouten").write_text("".join(f"{f}\n" for f in fouten))
    (d / "pg_dump").write_text(f"""#!/bin/sh
n=$(( $(cat "{d}/pg_dump.n" 2>/dev/null || echo 0) + 1 )); echo "$n" > "{d}/pg_dump.n"
while [ $# -gt 0 ]; do [ "$1" = -f ] && f=$2; shift; done
echo half > "$f"
fout=$(sed -n "${{n}}p" "{d}/pg_dump.fouten")
[ -z "$fout" ] || {{ echo "$fout" >&2; exit 1; }}
echo dump > "$f"
""")
    (d / "pg_dump").chmod(0o755)
    return d


@pytest.mark.parametrize(("fouten", "ok", "keer"), [
    ([VERDWENEN, VERDWENEN], True, 3),
    ([VERDWENEN] * 3, False, 3),
    (["pg_dump: error: could not write to output file: No space left on device"], False, 1),
])
def test_back_up_opnieuw_als_timescaledb_een_chunk_vervangt(tmp_path, fouten, ok, keer):
    """De achtergrondtaken van TimescaleDB lopen door tijdens de nachtelijke dump: een chunk die net verdween is pech
    met het moment (nog eens, tot 3 keer), elke andere fout niet."""
    fake = nep_pg_dump(tmp_path / "bin", fouten)
    (fake / "psql").write_text("#!/bin/sh\nexit 0\n")
    (fake / "systemctl").write_text("#!/bin/sh\necho active\n")
    for f in ("psql", "systemctl"):
        (fake / f).chmod(0o755)
    bk = tmp_path / "bk"
    bk.mkdir()
    r = subprocess.run(["sh", str(DEPLOY / "homepage-backup.sh")], capture_output=True, text=True, timeout=30,
                       env={**os.environ, "PATH": f"{fake}:{os.environ['PATH']}", "BACKUP_DIR": str(bk),
                            "BACKUP_WACHT": "0"})
    assert (r.returncode == 0) == ok, r.stderr
    assert (fake / "pg_dump.n").read_text().strip() == str(keer)
    dumps = list(bk.iterdir())
    if ok:
        assert len(dumps) == 1 and dumps[0].read_text() == "dump\n" and re.fullmatch(r"homepage-[\d-]+\.dump", dumps[0].name)
        assert r.stderr.count("opnieuw") == 2
    else:
        assert dumps == [] and fouten[-1] in r.stderr
        assert r.stderr.count("opnieuw") == keer - 1


# --- met PostgreSQL ---------------------------------------------------------------------------------------------

def _major(exe: Path | str) -> int:
    out = subprocess.run([str(exe), "--version"], capture_output=True, text=True).stdout
    m = re.search(r"\) (\d+)", out)
    return int(m[1]) if m else 0


def _bin(server: int) -> str | None:
    """Map met pg_dump en co. van dezelfde versie als de server (zoals in productie), anders een nieuwere."""
    found = {int(p.parent.parent.name): p.parent for p in Path("/usr/lib/postgresql").glob("*/bin/pg_restore")
             if p.parent.parent.name.isdigit() and all((p.parent / t).exists() for t in TOOLS)}
    for v in sorted(found, key=lambda v: (v != server, v)):
        if v >= server:
            return str(found[v])
    exe = shutil.which("pg_restore")
    if exe and all(shutil.which(t) for t in TOOLS) and _major(exe) >= server:
        return str(Path(exe).parent)
    return None


async def _env(tmp_path: Path, url: URL) -> dict:
    engine = create_async_engine(TEST_DB)
    async with engine.connect() as conn:
        server = int((await conn.execute(text("SHOW server_version_num"))).scalar()) // 10000
    await engine.dispose()
    path = _bin(server)
    if path is None:
        msg = f"pg_dump, pg_restore en co. van PostgreSQL {server} of nieuwer niet gevonden"
        if os.environ.get("HOMEPAGE_TEST_PG_CLIENT") == "verplicht":
            pytest.fail(msg)
        pytest.skip(msg)
    tmp_path.mkdir(exist_ok=True)
    return {**os.environ, "PATH": f"{path}:{os.environ['PATH']}", "PGHOST": url.host or "", "PGPORT": str(url.port or 5432),
            "PGUSER": url.username or "", "PGPASSWORD": url.password or "", "PGDATABASE": url.database,
            "BACKUP_DIR": str(tmp_path), "BACKUPTEST_DB": f"{url.database}_backuptest",
            "HERSTELFOUTEN": str(DEPLOY / "herstelfouten.sh"), "DUMPINFO": str(DEPLOY / "dumpinfo.sh"),
            # De schijf van tmp_path, en niet die van de server (in de CI staat die in een container). Hoe vol de
            # schijf van de testmachine al is, doet hier niet ter zake: de grens zelf komt verderop aan bod.
            "BACKUPTEST_DF_PATH": str(tmp_path), "BACKUPTEST_MAX_PCT": "100"}


def _run(script: str, env: dict) -> dict:
    r = subprocess.run(["sh", str(DEPLOY / script)], env=env, capture_output=True, text=True, timeout=600)
    assert r.returncode == 0, r.stderr
    return sc.read_restore(Path(env["BACKUP_DIR"])) if script == "homepage-backuptest.sh" else {}


async def _databases(url: URL) -> set[str]:
    engine = create_async_engine(TEST_DB)
    async with engine.connect() as conn:
        names = set((await conn.execute(text("SELECT datname FROM pg_database WHERE datname LIKE :p"),
                                        {"p": f"{url.database}%"})).scalars())
    await engine.dispose()
    return names


@pg
async def test_back_up_terugzetten_in_een_testdatabase(tmp_path):
    async with aparte_database("bron") as url:
        # Een echte database: op een oudere versie gevuld (met TimescaleDB gecomprimeerd), dan bijgewerkt.
        counts, _ = await bouw(url)
        alembic(url, "upgrade", "head")
        env = await _env(tmp_path / "bk", url)
        _run("homepage-backup.sh", env)
        dump = next((tmp_path / "bk").glob("homepage-*.dump"))

        # Welke opdrachten psql kreeg: de extensie in de testdatabase in de versie van de echte database.
        fake = tmp_path / "bin"
        fake.mkdir()
        psql_log, real = tmp_path / "psql.log", Path(env["PATH"].split(":")[0]) / "psql"
        (fake / "psql").write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{psql_log}"\nexec "{real}" "$@"\n')
        (fake / "psql").chmod(0o755)
        r = _run("homepage-backuptest.sh", {**env, "PATH": f"{fake}:{env['PATH']}"})
        log = (tmp_path / "bk" / "backuptest.log").read_text()
        assert r["status"] == "ok", (r, log)
        assert r["dump"] == dump.name and r["why"] is None and r["seconds"] is not None
        assert r["alembic"] and r["postgresql"]
        # Alles kwam terug, de logregels niet (ze gaan niet mee in de nachtelijke dump, ook niet uit de chunks).
        t = r["tables"]
        assert t["log_entries"] == 0 and counts["log_entries"] > 0
        for name in ("users", "services", "notifications", "cron_jobs", "app_state", "check_results", "metrics"):
            assert t[name] >= counts[name] > 0, name
        assert t["alembic_version"] == 1
        # De testdatabase is weer weg; de echte staat niet in "restoring" (pre_restore geldt per database).
        assert f"{url.database}_backuptest" not in await _databases(url)
        engine = create_async_engine(url)
        async with engine.connect() as conn:
            if await timescale(conn):
                ext = (await conn.execute(text(
                    "SELECT extversion FROM pg_extension WHERE extname = 'timescaledb'"))).scalar()
                assert r["timescaledb"] == ext
                assert f"CREATE EXTENSION IF NOT EXISTS timescaledb VERSION '{ext}'" in psql_log.read_text()
                assert (await conn.execute(text("SELECT current_setting('timescaledb.restoring')"))).scalar() == "off"
            assert (await conn.execute(text("SELECT count(*) FROM log_entries"))).scalar() > 0
        await engine.dispose()

        # De worker leest het resultaat: in hw → homepage zelf.
        state = sc.restore_state(sc.read_restore(tmp_path / "bk"), {}, datetime.now(timezone.utc))
        assert state["status"] == "ok" and state["last_ok"] == r["at"]


@pg
async def test_back_up_test_mislukt_netjes(tmp_path):
    async with aparte_database("bron2") as url:
        alembic(url, "upgrade", "head")
        bk = tmp_path / "bk"
        env = await _env(bk, url)
        scratch = f"{url.database}_backuptest"

        # Nog geen dump: overgeslagen.
        r = _run("homepage-backuptest.sh", env)
        assert r["status"] == "overgeslagen" and "nog geen nachtelijke dump" in r["why"]

        _run("homepage-backup.sh", env)
        dump = next(bk.glob("homepage-*.dump"))

        # De schijf zou te vol worden (meer dan BACKUPTEST_MAX_PCT): overgeslagen, er wordt niets aangemaakt.
        r = _run("homepage-backuptest.sh", {**env, "BACKUPTEST_MAX_PCT": "0"})
        assert r["status"] == "overgeslagen" and "te weinig plaats" in r["why"] and "MB nodig" in r["why"]
        assert not (bk / "backuptest.log").exists()

        # Afgebroken dump: mislukt, met de reden, en de testdatabase is toch weer weg.
        good = dump.read_bytes()
        dump.write_bytes(good[: len(good) * 2 // 3])
        r = _run("homepage-backuptest.sh", env)
        assert r["status"] == "fout" and r["why"].startswith("pg_restore: "), r
        assert r["log"] is True and (bk / "backuptest.log").read_text()
        assert scratch not in await _databases(url)

        # Mislukt vóór pg_restore (PostgreSQL niet bereikbaar): het log van de vorige keer is weg, log=0.
        r = _run("homepage-backuptest.sh", {**env, "PGPORT": "1"})
        assert r["status"] == "fout" and "PostgreSQL niet bereikbaar" in r["why"], r
        assert r["log"] is False and not (bk / "backuptest.log").exists()

        # Duurt het te lang (hier een pg_restore die blijft hangen): afgebroken na BACKUPTEST_TIMEOUT, weer opgeruimd.
        dump.write_bytes(good)
        fake = tmp_path / "bin"
        fake.mkdir()
        real = Path(env["PATH"].split(":")[0]) / "pg_restore"
        (fake / "pg_restore").write_text(f'#!/bin/sh\n[ "$1" = -l ] && exec "{real}" "$@"\nexec sleep 30\n')
        (fake / "pg_restore").chmod(0o755)
        r = _run("homepage-backuptest.sh", {**env, "PATH": f"{fake}:{env['PATH']}", "BACKUPTEST_TIMEOUT": "2"})
        assert r["status"] == "fout" and r["why"] == "terugzetten duurde langer dan 2 s"
        assert scratch not in await _databases(url)

        # Een testdatabase van een vorige keer die bleef staan: eerst weg, daarna lukt het gewoon.
        admin = create_async_engine(TEST_DB, isolation_level="AUTOCOMMIT")
        async with admin.connect() as conn:
            await conn.execute(text(f'CREATE DATABASE "{scratch}"'))
        await admin.dispose()
        r = _run("homepage-backuptest.sh", env)
        assert r["status"] == "ok", (r, (bk / "backuptest.log").read_text())
        assert scratch not in await _databases(url)


@pg
async def test_nachtelijke_back_up_ruimt_een_achtergebleven_testdatabase_op(tmp_path):
    """Viel de container uit tijdens de maandelijkse test, dan blijft de testdatabase staan. De back-up van de nacht
    erna gooit hem weg, maar alleen als systemd zegt dat de test niet loopt."""
    async with aparte_database("bron3") as url:
        alembic(url, "upgrade", "head")
        env = await _env(tmp_path / "bk", url)
        scratch = f"{url.database}_backuptest"
        fake = tmp_path / "bin"
        fake.mkdir()
        (fake / "systemctl").write_text('#!/bin/sh\n[ "$*" = "is-active homepage-backuptest" ] && echo "$TEST_STATE"\n')
        (fake / "systemctl").chmod(0o755)
        env = {**env, "PATH": f"{fake}:{env['PATH']}"}

        async def admin(sql: str):
            engine = create_async_engine(TEST_DB, isolation_level="AUTOCOMMIT")
            async with engine.connect() as conn:
                await conn.execute(text(sql))
            await engine.dispose()

        # (Een vorige run van deze test die halverwege stopte.)
        await admin(f'DROP DATABASE IF EXISTS "{scratch}" WITH (FORCE)')
        await admin(f'CREATE DATABASE "{scratch}"')
        try:
            # De test loopt nu: blijven staan.
            _run("homepage-backup.sh", {**env, "TEST_STATE": "activating"})
            assert scratch in await _databases(url)
            # De test loopt niet: weg, en de back-up zelf lukt gewoon.
            for f in (tmp_path / "bk").glob("homepage-*.dump"):
                f.unlink()
            _run("homepage-backup.sh", {**env, "TEST_STATE": "inactive"})
            assert scratch not in await _databases(url)
            assert next((tmp_path / "bk").glob("homepage-*.dump"), None) is not None
        finally:
            await admin(f'DROP DATABASE IF EXISTS "{scratch}" WITH (FORCE)')
