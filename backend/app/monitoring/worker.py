"""Achtergrondproces dat de checks uitvoert. Start met: python -m app.monitoring.worker"""

import asyncio
import logging
import random
import time
from datetime import datetime, timezone

from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import async_sessionmaker

from .. import logring
from ..cron.scan import CRON_EVERY, run_scan as cron_scan
from ..db import get_engine
from ..health import dockerbackup
from ..health.diskguard import GUARD_EVERY, run_diskguard
from ..health.domains import DOMAINS_EVERY, run_domains
from ..health.scan import HEALTH_EVERY, run_health, settings as health_settings
from ..health.selfcheck import HEARTBEAT_EVERY, SELFCHECK_EVERY, heartbeat, run_selfcheck
from ..health.snapshots import SNAPSHOTS_EVERY, run_snapshots
from ..models import AppState, Service
from ..ssh_discovery import SYNC_EVERY, auto_sync
from . import watchdog
from .checks import HttpClients, Outcome, check_service
from .engine import active, cleanup, housekeeping, identity, mass_check, record
from .capacity import SAMPLE_EVERY, check_forecasts, sample
from .network import NETWORK_EVERY, PUBLIC_IP_EVERY, sample_power, watch_gateways, watch_public_ip, watch_tunnels
from .report import weekly_notification
from .updates import UPDATES_EVERY, run_updates
from ..routers.oidc import SECRET_CHECK_EVERY, daily_secret_check
from .upgrade import auto_updates, cleanup_snapshots, mark_interrupted
from . import (buitencheck, cluster, clusterforge, configs, containerlogs, coverage, devices, exposure, healing, noodplan, planned,
               restoretest, rollup, routes, tokens, zabbix)
from . import autotegels
from .watchers import watch_docker, watch_npm, watch_pbs
from .. import clusterforge_sync

log = logging.getLogger("homepage.worker")

TICK = 5
MIN_INTERVAL = 15
PARALLEL = 20
PERIODIC = 1800


async def _wan_round(db) -> None:
    """Plugin Blootstelling WAN: één keer per dag Shodan InternetDB (nagekeken elk half uur)."""
    from ..routers import wan
    await wan.worker_round(db)


async def _cve_round(db) -> None:
    """Plugin CVE-radar: twee keer per dag CISA KEV en EPSS (nagekeken elk half uur)."""
    from ..routers import cveradar
    await cveradar.worker_round(db)


async def _feeds_round(db) -> None:
    """Plugin Dreigingsfeeds: elke feed om de 6 uur (nagekeken elk half uur)."""
    from ..routers import dreiging
    await dreiging.worker_round(db)


async def _certs_round(db) -> None:
    """Plugin Certificaten en domein: crt.sh om de 6 uur (nagekeken elk half uur)."""
    from ..routers import certdomein
    await certdomein.worker_round(db)


async def _bans_round(db) -> None:
    """Plugin Actieve bans: de beslissingen van de CrowdSec LAPI (elk half uur)."""
    from ..routers import bans
    await bans.worker_round(db)


async def _keys_round(db) -> None:
    """Plugin API-sleutels en verbruik: melden als een sleutel geweigerd wordt of een quotum bijna op is."""
    from ..routers import sleutels
    await sleutels.worker_round(db)


class Worker:
    def __init__(self, maker: async_sessionmaker) -> None:
        self.maker = maker
        self.next_due: dict[int, float] = {}
        self.running: set[int] = set()
        self.sem = asyncio.Semaphore(PARALLEL)
        self.tasks: set[asyncio.Task] = set()
        self.self_cleanup = True
        self.http = HttpClients()
        self.bad: set[int] = set()
        self.started = datetime.now(timezone.utc).replace(microsecond=0)
        # Periodieke taken per naam: een trage ronde (SSH die hangt) mag niet stapelen met de volgende.
        self.jobs: dict[str, asyncio.Task] = {}

    async def detect_timescale(self) -> None:
        async with self.maker() as db:
            try:
                hyper = (await db.execute(text(
                    "SELECT 1 FROM timescaledb_information.hypertables WHERE hypertable_name = 'check_results'"
                ))).scalar()
            except SQLAlchemyError:  # geen TimescaleDB
                hyper = None
        # TimescaleDB heeft een eigen bewaarbeleid; anders ruimen we zelf op.
        self.self_cleanup = not hyper
        log.info("TimescaleDB %s", "actief" if hyper else "niet actief, worker ruimt zelf op")

    async def due_services(self) -> list[tuple[int, dict, str | None]]:
        async with self.maker() as db:
            rows = (await db.execute(select(Service.id, Service.check, Service.url))).all()
        now = time.monotonic()
        due = []
        seen = set()
        for sid, check, url in rows:
            # Push-checks wachten op een signaal (push.evaluate), gepauzeerde lopen niet.
            if not active(check) or check.get("type") == "push":
                continue
            try:
                interval = max(int(check.get("interval") or 60), MIN_INTERVAL)
            except (TypeError, ValueError):
                # Een oude, kapotte waarde mag de andere checks niet tegenhouden.
                if sid not in self.bad:
                    self.bad.add(sid)
                    log.warning("check van service %s heeft een ongeldig interval: %r", sid, check.get("interval"))
                interval = 60
            seen.add(sid)
            if sid not in self.next_due:
                # Eerste keer: spreiden zodat niet alles tegelijk vertrekt.
                self.next_due[sid] = now + random.uniform(0, min(interval, 30))  # noqa: S311 (spreiding, geen geheim)
            if self.next_due[sid] <= now and sid not in self.running:
                self.next_due[sid] = now + interval
                due.append((sid, check, url))
        for sid in list(self.next_due):
            if sid not in seen:
                del self.next_due[sid]
        return due

    async def run_one(self, sid: int, check: dict, url: str | None) -> None:
        self.running.add(sid)
        try:
            checked = identity(check, url)
            async with self.sem:
                try:
                    outcome = await check_service(self.maker, sid, check, url, self.http)
                except Exception as e:  # telt als mislukte check, anders bevriest de tegel
                    log.exception("check voor service %s mislukt", sid)
                    outcome = Outcome(False, error=f"Interne fout in de check: {type(e).__name__}")
            async with self.maker() as db:
                service = await db.get(Service, sid)
                # Intussen weg, gepauzeerd of naar iets anders gezet: dit resultaat hoort niet meer bij de tegel.
                if service is None or identity(service.check, service.url) != checked:
                    return
                state = await record(db, service, outcome)
                await db.commit()
                retry = (service.check or {}).get("retry_interval")
                if not outcome.ok and state.status != "down" and isinstance(retry, int) and retry >= MIN_INTERVAL:
                    # Twijfel: sneller opnieuw kijken, dan is een echte storing ook sneller bevestigd.
                    self.next_due[sid] = time.monotonic() + retry
            if not outcome.ok:
                await healing.check(self.maker, sid, self.http)
        except Exception:
            log.exception("check voor service %s mislukt", sid)
        finally:
            self.running.discard(sid)

    async def push_beats(self) -> None:
        """Elke tick: push-checks (signalen die binnenkwamen of uitbleven)."""
        from . import push
        try:
            async with self.maker() as db:
                ids = await push.evaluate(db)
                await db.commit()
        except Exception:
            log.exception("push-checks mislukt")
            return
        # Op de achtergrond: een herstelactie (SSH-herstart) duurt minuten, en houdt de andere push-checks anders op.
        for sid in ids:
            self.spawn(healing.check(self.maker, sid, self.http))

    async def outside_round(self) -> None:
        """Elke minuut: de tegels met het oudste resultaat van buitenaf laten bekijken door de Cloudflare Worker."""
        try:
            await buitencheck.run_round(self.maker, self.http)
        except Exception:
            log.exception("check van buitenaf mislukt")

    async def web_push(self) -> None:
        """Elke tick: nieuwe meldingen naar de gsm('s) die het willen."""
        from . import webpush
        try:
            async with self.maker() as db:
                await webpush.run_webpush(db, self.http.get(False))
        except Exception:
            log.exception("web push mislukt")

    async def ntfy_round(self) -> None:
        """Elke tick: kritieke meldingen meteen naar ntfy, en de dagelijkse samenvatting als het tijd is."""
        from . import ntfy
        try:
            async with self.maker() as db:
                await ntfy.run_ntfy(db, self.http.get(False))
        except Exception:
            log.exception("ntfy mislukt")

    async def hooks_round(self) -> None:
        """Elke tick: meldingen naar de webhook van hun check (ronde 17)."""
        from . import checkhooks
        try:
            async with self.maker() as db:
                await checkhooks.run_hooks(db, self.http.get(False))
        except Exception:
            log.exception("webhooks van checks mislukt")

    async def minute(self) -> None:
        """Elke minuut: massastoring voorbij, checks die niet meer lopen, antwoordt de API nog."""
        await self.step("massastoring", mass_check)
        await self.step("vastgelopen checks", lambda db: watchdog.stale_checks(db, running=set(self.running)))
        await self.step("API bereikbaar", lambda db: watchdog.check_api(db, self.http.get(False)))
        await self.step("check van buitenaf loopt", buitencheck.watch_stall)

    async def step(self, name: str, fn) -> None:
        """Eén deelstap in een eigen sessie: een fout rolt alleen deze stap terug, de volgende stappen lopen gewoon."""
        try:
            async with self.maker() as db:
                await fn(db)
                await db.commit()
        except Exception:
            log.exception("%s mislukt", name)

    async def restoretest(self) -> None:
        """De maandelijkse hersteltest, als het zover is (loopt minutenlang, los van de andere taken)."""
        async with self.maker() as db:
            st = await db.get(AppState, restoretest.STATE_KEY)
            value = st.value if st else None
        if restoretest.due(value, datetime.now(timezone.utc)):
            await restoretest.run(self.maker, self.http)

    async def periodic(self) -> None:
        """Trage taken (externe API's) los van de checks, elk half uur."""
        await self.step("NPM bekijken", lambda db: watch_npm(db, self.http))
        await self.step("Docker-labels bekijken", lambda db: watch_docker(db, self.http))
        await self.step("dode tegels archiveren", autotegels.archive_dead)
        await self.step("PBS bekijken", lambda db: watch_pbs(db, self.http))
        await self.step("back-updekking", lambda db: coverage.run_coverage(db, self.http))
        await self.step("weekoverzicht", weekly_notification)
        await self.step("blootstelling WAN", _wan_round)
        await self.step("CVE-radar", _cve_round)
        await self.step("dreigingsfeeds", _feeds_round)
        await self.step("certificaten en domein", _certs_round)
        await self.step("actieve bans", _bans_round)
        await self.step("API-sleutels en verbruik", _keys_round)

    async def network(self, with_ip: bool) -> None:
        """Elke 2 minuten: WAN-gateways en tunnels; elke 5 minuten ook het publieke IP."""
        await self.step("WAN-gateways", lambda db: watch_gateways(db, self.http))
        await self.step("tunnels", lambda db: watch_tunnels(db, self.http))
        if with_ip:
            await self.step("publiek IP", lambda db: watch_public_ip(db, self.http))

    async def updates(self) -> None:
        """Elke 6 uur: openstaande updates op nodes, containers en Docker-images."""
        await self.step("updates bekijken", lambda db: run_updates(db, self.http))
        try:
            await cleanup_snapshots(self.maker, self.http)
        except Exception:
            log.exception("snapshots van updates opruimen mislukt")

    async def auto_updates(self) -> None:
        """Elke minuut kijken of het tijd is voor de nachtelijke beveiligingsupdates. Als proef komt er niets terug:
        dan ook geen nieuwe scan (die logt op elke machine in)."""
        try:
            ran = await auto_updates(self.maker, self.http)
        except Exception:
            log.exception("nachtelijke updates mislukt")
            return
        if ran:
            async with self.maker() as db:
                await run_updates(db, self.http)
                await db.commit()

    async def capacity(self) -> None:
        """Elke 10 minuten: gebruik uit Proxmox bewaren en kijken of er opslag vol dreigt te lopen."""
        await self.step("capaciteit meten", lambda db: sample(db, self.http))
        await self.step("verbruik meten", lambda db: sample_power(db, self.http))
        await self.step("prognoses", check_forecasts)

    async def ssh_sync(self) -> None:
        """Elk half uur, als het aan staat: nieuwe machines uit Proxmox in de terminal en IP's bijwerken."""
        async with self.maker() as db:
            result = await auto_sync(db, self.http)
            await db.commit()
            if result and (result["added"] or result["updated"]):
                log.info("SSH-hosts uit Proxmox: %(added)s nieuw, %(updated)s bijgewerkt", result)

    async def cron(self) -> None:
        """Elk kwartier: cronjobs, timers en Proxmox/PBS-jobs van alle machines, met hun runs."""
        async with self.maker() as db:
            await cron_scan(db)
            await db.commit()

    async def health(self, what: str) -> None:
        """Schijven en temperaturen (10 min), snapshots (6 u), domeinen (dagelijks), de homepage zelf (elk uur)."""
        async with self.maker() as db:
            cfg = await health_settings(db)
            if what == "hardware":
                await run_health(db)
            elif what == "snapshots":
                await run_snapshots(db, self.http, cfg["snapshot_days"])
            elif what == "domains":
                if cfg["domains"]:
                    await run_domains(db, self.http, cfg["domains"])
            elif what == "selfcheck":
                await run_selfcheck(db, cfg["offsite"])
            elif what == "diskguard":
                await run_diskguard(db)
            await db.commit()

    async def lan(self) -> None:
        """Elke 5 minuten: apparaten uit OPNsense, en de poortscans die aan de beurt zijn."""
        await self.step("apparaten ophalen", lambda db: devices.refresh(db, self.http))
        await self.step("poortscans", devices.scan_due)

    async def config_copy(self) -> None:
        """Elke nacht op het ingestelde uur: kopie van de configuratie, met een melding als er iets veranderde."""
        async with self.maker() as db:
            if await configs.due(db):
                await configs.run_configs(db, self.http)
                await db.commit()

    async def noodplan_job(self) -> None:
        """Met de hartslag: is het noodplan van deze week er al (maandag vanaf 6 uur)? Anders nu maken. Niet vlak na de
        start: eerst de back-updekking, de cluster, de apparaten en de routes van NPM."""
        now = datetime.now(timezone.utc)
        if now - self.started < noodplan.START_DELAY:
            return
        async with self.maker() as db:
            st = await db.get(AppState, noodplan.STATE_KEY)
            value = st.value if st else None
        if noodplan.due(value, now):
            await noodplan.run(self.maker, self.http, trigger="week")

    async def beat(self) -> None:
        async with self.maker() as db:
            await heartbeat(db, self.started)
            await db.commit()
        # De laatste logregels voor de diagnose (alleen als er iets bijkwam). Apart van de hartslag: kan een regel
        # niet in de database, dan mag dat de hartslag niet kosten.
        try:
            async with self.maker() as db:
                if await logring.flush(db, "worker"):
                    await db.commit()
        except Exception:
            log.exception("eigen logregels bewaren mislukt")

    async def tidy(self) -> None:
        from . import webpush
        async with self.maker() as db:
            if self.self_cleanup:
                await cleanup(db)
            await housekeeping(db)
            from .. import tilestate
            await tilestate.purge(db)
            now = datetime.now(timezone.utc)
            await webpush.switch_off_failing(db, now)
            await webpush.forget_gone(db, now)
            await db.commit()

    def spawn(self, coro) -> asyncio.Task:
        task = asyncio.create_task(coro)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        task.add_done_callback(lambda t: t.cancelled() or not t.exception() or
                               log.error("achtergrondtaak mislukt", exc_info=t.exception()))
        return task

    def job(self, name: str, make, quiet: bool = False) -> bool:
        """Start make() als taak `name`, tenzij de vorige ronde van die taak nog loopt. Geeft terug of hij startte.
        quiet: voor taken die elke paar seconden aan de beurt zijn (anders staat het log daar vol van)."""
        running = self.jobs.get(name)
        if running and not running.done():
            if not quiet:
                log.info("%s loopt nog van de vorige keer, deze ronde overgeslagen", name)
            return False
        self.jobs[name] = self.spawn(make())
        return True

    async def interrupted(self) -> None:
        """Nachtelijke update-runs die liepen toen de worker stopte, als mislukt markeren."""
        try:
            async with self.maker() as db:
                n = await mark_interrupted(db, ("auto",))
                await db.commit()
            if n:
                log.warning("%s nachtelijke update-run(s) onderbroken door herstart", n)
        except Exception:
            log.exception("onderbroken update-runs opruimen mislukt")

    async def run(self) -> None:  # noqa: C901
        await self.detect_timescale()
        await self.interrupted()
        # Was het dashboard een tijd stil (crash, herstart van de container)? Dat zegt het, anders lijkt de uptime
        # van die periode gewoon 100%.
        await self.step("stilte na herstart", lambda db: watchdog.report_gap(db, self.started))
        last_minute = time.monotonic()
        last_cleanup = 0.0
        # Eerste ronde na een minuut, daarna elk half uur.
        last_periodic = time.monotonic() - PERIODIC + 60
        last_capacity = time.monotonic() - SAMPLE_EVERY + 30
        last_updates = time.monotonic() - UPDATES_EVERY + 300
        # Netwerk en publiek IP meteen bij de start.
        last_network = time.monotonic() - NETWORK_EVERY - 1
        last_ip = time.monotonic() - PUBLIC_IP_EVERY - 1
        last_ssh = time.monotonic() - SYNC_EVERY + 120
        last_cron = time.monotonic() - CRON_EVERY + 180
        start = time.monotonic()
        health = {"hardware": (HEALTH_EVERY, start - HEALTH_EVERY + 240),
                  "snapshots": (SNAPSHOTS_EVERY, start - SNAPSHOTS_EVERY + 300),
                  "domains": (DOMAINS_EVERY, start - DOMAINS_EVERY + 360),
                  "selfcheck": (SELFCHECK_EVERY, start - SELFCHECK_EVERY + 90),
                  "diskguard": (GUARD_EVERY, start - GUARD_EVERY + 60)}
        last_beat = 0.0
        last_lan = start - devices.DEVICES_EVERY + 45
        last_cluster = start - cluster.CLUSTER_EVERY + 20
        last_docker = start - containerlogs.EVERY + 15
        last_zabbix = start - zabbix.EVERY + 10
        last_cf = start - clusterforge_sync.EVERY + 40
        # App-tegels uit ClusterForge (API v2): meteen bij de start, daarna elke minuut (met ETag, dus goedkoop).
        last_cf_apps = start - clusterforge.EVERY + 5
        # Meteen bij de start: daarna gaan de checks rechtstreeks (zonder DNS) naar wat NPM erachter heeft.
        last_routes = start - routes.REFRESH_EVERY + 5
        # Wat publiek is (Netwerk › publiek): elk uur, de eerste keer 2,5 minuten na de start.
        last_exposure = start - exposure.EVERY + 150
        # Uurtotalen pas na 2 minuten: eerst de push-signalen die tijdens de stilstand binnenkwamen (die krijgen het
        # tijdstip van toen), dan pas die uren optellen.
        last_rollup = start - rollup.ROLLUP_EVERY + 120
        # Check van buitenaf: de eerste ronde 90 s na de start.
        last_outside = start - buitencheck.EVERY + 90
        # Vervaldatum van de API-tokens: 10 minuten na de start, dan twee keer per dag.
        last_tokens = start - tokens.EVERY + 600
        # Ronde 31 nr. 4: het client secret van Authentik, 15 minuten na de start en dan elke dag.
        last_secret = start - SECRET_CHECK_EVERY + 900
        # Docker: de nachtelijke back-up van de database (op Debian doet systemd dat), 10 minuten na de start en elk uur.
        last_dbbackup = start - dockerbackup.EVERY + 600
        while True:
            try:
                for sid, check, url in await self.due_services():
                    self.spawn(self.run_one(sid, check, url))
                self.job("push", self.push_beats, quiet=True)
                self.job("webpush", self.web_push, quiet=True)
                self.job("ntfy", self.ntfy_round, quiet=True)
                self.job("checkhooks", self.hooks_round, quiet=True)
                if time.monotonic() - last_minute > 60:
                    last_minute = time.monotonic()
                    # De standaardtaal (Weergave → Taal) voor wat de worker naar buiten stuurt: app/i18n.py.
                    from ..i18n import standaard_taal
                    self.job("taal", standaard_taal, quiet=True)
                    self.job("minute", self.minute)
                if time.monotonic() - last_periodic > PERIODIC:
                    last_periodic = time.monotonic()
                    self.job("periodic", self.periodic)
                if time.monotonic() - last_capacity > SAMPLE_EVERY:
                    last_capacity = time.monotonic()
                    self.job("capacity", self.capacity)
                if time.monotonic() - last_network > NETWORK_EVERY:
                    last_network = time.monotonic()
                    with_ip = last_network - last_ip > PUBLIC_IP_EVERY
                    if with_ip:
                        last_ip = last_network
                    self.job("network", lambda with_ip=with_ip: self.network(with_ip))
                if time.monotonic() - last_dbbackup > dockerbackup.EVERY:
                    last_dbbackup = time.monotonic()
                    self.job("dbbackup", dockerbackup.run_docker_backup)
                if time.monotonic() - last_updates > UPDATES_EVERY:
                    last_updates = time.monotonic()
                    self.job("updates", self.updates)
                if time.monotonic() - last_ssh > SYNC_EVERY:
                    last_ssh = time.monotonic()
                    self.job("ssh_sync", self.ssh_sync)
                if time.monotonic() - last_cron > CRON_EVERY:
                    last_cron = time.monotonic()
                    self.job("cron", self.cron)
                for what, (every, last) in health.items():
                    if time.monotonic() - last > every:
                        health[what] = (every, time.monotonic())
                        self.job(f"health:{what}", lambda what=what: self.health(what))
                if time.monotonic() - last_cluster > cluster.CLUSTER_EVERY:
                    last_cluster = time.monotonic()
                    self.job("cluster", lambda: self.step("clusterstatus", lambda db: cluster.run_cluster(db, self.http)))
                if time.monotonic() - last_docker > containerlogs.EVERY:
                    last_docker = time.monotonic()
                    self.job("containerlogs", lambda: self.step(
                        "containerlogs", lambda db: containerlogs.run_containerlogs(db, self.http)))
                if time.monotonic() - last_zabbix > zabbix.EVERY:
                    last_zabbix = time.monotonic()
                    self.job("zabbix", lambda: self.step("zabbix", lambda db: zabbix.run_zabbix(db, self.http)))
                if time.monotonic() - last_cf_apps > clusterforge.EVERY:
                    last_cf_apps = time.monotonic()
                    self.job("clusterforge-apps", lambda: self.step(
                        "app-tegels uit ClusterForge", lambda db: clusterforge.run_sync(db, self.http)))
                if time.monotonic() - last_cf > clusterforge_sync.EVERY:
                    last_cf = time.monotonic()
                    self.job("clusterforge", lambda: self.step(
                        "ClusterForge-beheer", lambda db: clusterforge_sync.run(db, self.http)))
                if time.monotonic() - last_routes > routes.REFRESH_EVERY:
                    last_routes = time.monotonic()
                    self.job("routes", lambda: self.step("routes via NPM", lambda db: routes.refresh(db, self.http)))
                if time.monotonic() - last_outside > buitencheck.EVERY:
                    last_outside = time.monotonic()
                    # Loopt de vorige ronde nog (een trage Worker), dan deze overslaan: de tegels met het oudste
                    # resultaat gaan de volgende keer, er valt er geen uit.
                    self.job("buitencheck", self.outside_round, quiet=True)
                if time.monotonic() - last_exposure > exposure.EVERY:
                    last_exposure = time.monotonic()
                    self.job("exposure", lambda: self.step("blootstelling", lambda db: exposure.run_exposure(db, self.http)))
                if time.monotonic() - last_secret > SECRET_CHECK_EVERY:
                    last_secret = time.monotonic()
                    self.job("oidc_secret", lambda: self.step("client secret van Authentik", daily_secret_check))
                if time.monotonic() - last_tokens > tokens.EVERY:
                    last_tokens = time.monotonic()
                    self.job("tokens", lambda: self.step("vervaldatum van API-tokens",
                                                         lambda db: tokens.run_tokens(db, self.http)))
                if time.monotonic() - last_lan > devices.DEVICES_EVERY:
                    last_lan = time.monotonic()
                    self.job("lan", self.lan)
                if time.monotonic() - last_beat > HEARTBEAT_EVERY:
                    last_beat = time.monotonic()
                    self.job("beat", self.beat)
                    self.job("planned", lambda: self.step("gepland onderhoud", planned.apply))
                    self.job("restoretest", self.restoretest)
                    self.job("config_copy", self.config_copy)
                    self.job("noodplan", self.noodplan_job)
                    self.job("auto_updates", self.auto_updates)
                if time.monotonic() - last_rollup > rollup.ROLLUP_EVERY:
                    last_rollup = time.monotonic()
                    self.job("rollup", lambda: self.step("uurtotalen", rollup.roll_up))
                if time.monotonic() - last_cleanup > 3600:
                    last_cleanup = time.monotonic()
                    self.job("cleanup", self.tidy)
            except Exception:
                log.exception("fout in de worker-lus")
            await asyncio.sleep(TICK)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format=logring.FORMAT)
    # Ook in het geheugen, voor de diagnose; httpx en asyncssh alleen vanaf WARNING.
    logring.install("worker")
    from ..config import apply_timezone
    apply_timezone()
    maker = async_sessionmaker(get_engine("worker"), expire_on_commit=False)
    asyncio.run(Worker(maker).run())


if __name__ == "__main__":
    main()
