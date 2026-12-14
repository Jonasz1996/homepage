from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Instellingen, gelezen uit omgevingsvariabelen met prefix HOMEPAGE_
    (in productie uit /etc/homepage/homepage.env)."""

    model_config = SettingsConfigDict(env_prefix="HOMEPAGE_", env_file=None)

    database_url: str = "postgresql+asyncpg://homepage@/homepage"
    # Maximaal aantal databaseverbindingen per proces. Samen ruim onder max_connections (100) van PostgreSQL, zodat
    # psql, pg_dump en de hersteltest er nog bij kunnen. Uitleg bij pool_max in db.py.
    db_pool_api: int = 20
    db_pool_worker: int = 40
    db_pool_syslog: int = 5
    # Een query die langer loopt dan zoveel seconden breekt PostgreSQL af (0 = geen limiet).
    db_statement_timeout: int = 60
    # Een transactie die zoveel seconden stilligt, sluit PostgreSQL af: een vangnet voor een taak die een
    # transactie vergeet af te sluiten (0 = geen limiet).
    db_idle_in_transaction_timeout: int = 900
    # Fernet-sleutel voor secrets (API-sleutels, TOTP, later SSH-sleutels).
    secret_key_file: Path = Path("/etc/homepage/secret.key")
    # Eenmalige code om het eerste account aan te maken.
    setup_token_file: Path = Path("/etc/homepage/setup-token")
    # "auto": Secure-cookie alleen als het verzoek via HTTPS binnenkwam (achter NPM altijd), zodat
    # testen op http://IP ook werkt. "true" of "false" dwingt het af.
    cookie_secure: str = "auto"
    session_days: int = 14
    # Na zoveel minuten moet je voor gevoelige acties opnieuw bevestigen.
    reauth_minutes: int = 15
    login_max_failures: int = 5
    login_window_minutes: int = 15
    revisions_keep: int = 200
    site_name: str = "homepage"
    # Eén tijdzone voor alles (gepland onderhoud, het noodplan, meldingen, rapporten), los van die van de container.
    timezone: str = "Europe/Brussels"
    # Syslog-ontvanger (fase 6).
    syslog_bind: str = "0.0.0.0"  # noqa: S104 (syslog van alle hosts op het LAN; nginx en de firewall staan ervoor)
    syslog_port: int = 514
    # Alleen berichten van deze netwerken aannemen (komma-gescheiden).
    syslog_allow: str = "192.168.0.0/16,10.0.0.0/8,172.16.0.0/12,127.0.0.0/8"
    # Zonder TimescaleDB: zo lang bewaren. Met TimescaleDB geldt het beleid uit de migratie (30 dagen).
    syslog_keep_days: int = 30
    # IP van deze container zoals de andere machines het zien; install.sh vult dit in.
    syslog_target: str = ""
    # Verlies van de syslog-ontvanger dat bij het stoppen niet meer in de database raakte (database weg), tot de
    # volgende start. De map maakt systemd aan (StateDirectory in homepage-syslog.service).
    syslog_state_file: Path = Path("/var/lib/homepage-syslog/verlies.json")
    # IP van Nginx Proxy Manager (install.sh vraagt het); voor de firewall-lijst in net.
    npm_ip: str = ""
    # Extra reverse proxy's (IP's of netwerken, komma's) waarvan de API X-Forwarded-For/X-Real-IP gelooft, voor wie de
    # API niet achter de nginx van de container draait (zie app/proxy.py). NPM_IP en 127.0.0.1 tellen altijd mee.
    trusted_proxies: str = ""
    # Het adres van het dashboard zoals de browser het ziet (https://dashboard.example.com), voor de redirect-URI van
    # Authentik als de proxy het schema niet meegeeft. Leeg = afleiden uit het verzoek.
    public_url: str = ""
    # Security-bundel 13/12: alleen verzoeken van loopback en de vertrouwde proxy's (HOMEPAGE_NPM_IP,
    # HOMEPAGE_TRUSTED_PROXIES) door de API; van elders alleen /api/healthz, /api/ping, push en webhooks. Voor een API
    # die zelf op het netwerk luistert (ClusterForge); de nginx van install.sh doet dit al (HOMEPAGE_LAN_OPEN=0).
    alleen_via_proxy: bool = False
    # Uitrolbug 13/12: het slot van de checks van ClusterForge (homepage-ctl.sh worker) en of de API een verweesd slot
    # mag vrijgeven (app/werkerslot.py).
    worker_slot_key: int = 7316222
    worker_slot_vrijgeven: bool = True
    # Wat nginx rechtstreeks toelaat (install.sh schrijft het): alleen NPM, of het hele LAN (HOMEPAGE_LAN_OPEN=1).
    nginx_file: Path = Path("/etc/homepage/nginx")
    # Elke 5 minuten het publieke IP opvragen bij Cloudflare (1.1.1.1), melding als het verandert.
    public_ip_check: bool = True
    # Zelfcontrole: waar de dagelijkse pg_dump staat, en een gemounte map (NAS, PBS, USB) voor de kopie buiten de
    # container. De worker mag alleen in die map schrijven (ReadWritePaths in homepage-worker.service).
    backup_dir: Path = Path("/var/backups/homepage")
    # Welke versie er draait (install.sh schrijft het): voor "wat is er nieuw" en homepage-terugzetten.
    version_file: Path = Path("/etc/homepage/versie")
    offsite_dir: Path = Path("/mnt/homepage-backup")
    # Over & updates (plugin overupdates): waar releases gecontroleerd worden (owner/repo of https://github.com/owner/repo,
    # leeg = de origin van de git-repository van de code zelf), de documentatie en een eventuele "Buy me a coffee"-link.
    # Wat in het venster ingesteld wordt, gaat voor. Niets staat vast in de code.
    release_repo: str = ""
    # Security-bundel 13/12: Contact in /.well-known/security.txt (mailto:… of https://…); leeg = de repository.
    security_contact: str = ""
    docs_url: str = ""
    # Steunknoppen in Over & updates (Jonas 14/12); in het venster of homepage.env aan te passen.
    koffie_url: str = "https://buymeacoffee.com/jbogaertlabs"
    sponsor_url: str = "https://github.com/sponsors/Jonasz1996"
    # De zelfupdate (homepage-zelfupdate, als root): de API legt een aanvraag in aanvraag.d, systemd
    # (homepage-zelfupdate.path) start dan de update; status.json en log schrijft alleen root.
    zelfupdate_dir: Path = Path("/var/lib/homepage-zelfupdate")
    # "clusterforge" als deze installatie door ClusterForge bijgewerkt wordt (wordt ook herkend aan /etc/cf-homepage).
    beheerd_door: str = ""
    # Standaardtaal van deze installatie (en, nl, ...: de bestanden in frontend/src/lib/i18n). Weergave → Taal gaat voor.
    taal: str = "en"
    # Waar de worker de API bereikt, om te merken dat die niet meer antwoordt.
    api_url: str = "http://127.0.0.1:8000"
    # De API kijkt elke minuut of de worker leeft (en stuurt dan zelf de meldingen naar de gsm). Uit in de tests.
    watchdog: bool = True


@lru_cache
def get_settings() -> Settings:
    return Settings()


def tzinfo():
    """De ingestelde tijdzone als ZoneInfo (Europe/Brussels als de instelling ongeldig is)."""
    from zoneinfo import ZoneInfo
    try:
        return ZoneInfo((get_settings().timezone or "").strip())
    except (ValueError, KeyError, OSError):
        return ZoneInfo("Europe/Brussels")


def apply_timezone() -> str | None:
    """Zet de tijdzone van het proces (API, worker, syslog) op HOMEPAGE_TIMEZONE: datetime.astimezone() en
    time.localtime() volgen die dan, ook als de container op UTC staat. Geeft de gekozen zone terug (None: ongeldig)."""
    import os
    import time
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
    name = (get_settings().timezone or "").strip()
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return None
    os.environ["TZ"] = name
    time.tzset()
    return name
