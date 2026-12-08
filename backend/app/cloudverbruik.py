"""Cloudservices per app (Jonas, 2026-12-08, uitbreiding van de plugin API-sleutels en verbruik).

ClusterForge heeft alle externe diensten per app geïnventariseerd (CATALOGUS hieronder). Het venster toont ze per app,
zodat je ziet welke dienst door welke app gebruikt wordt, met wat de homepage ervan meet:
- de security-diensten via secapi (sec:verbruik), Cloudflare via de tokencontrole, Brave gemaskeerd (zoals in #444);
- acht extra metingen (CHECKS), elk met een eigen cache en time-out, alleen lezen:
  1. OpenSubtitles: via een statusadres van media zonder sleutel (de sleutel blijft in media);
  2. GitHub: GET /rate_limit met het token van projectstatus (telt zelf niet mee in de limiet);
  3. Brevo: GET /v3/account (credits per dag), met een eigen Brevo-sleutel;
  4. Docker Hub: de anonieme pull-limiet van ons publieke IP (HEAD op het manifest van ratelimitpreview/test, telt
     niet als pull);
  5. Let's Encrypt: geen API; de vervaldata van de certificaten die de checks van de tegels al zien (NPM);
  6. CrowdSec CTI: met dezelfde sleutel als AI-verslag delen ze het quotum (instelling crowdsec_gedeeld): dan geldt
     wat CrowdSec zelf als resterend meegeeft;
  7. TMDB: alleen of de sleutel geldig is (GET /3/configuration), geen quotum;
  8. Anthropic: de kosten van deze maand uit cost_report (alleen met een admin-sleutel), tegenover het budget.
Zonder sleutel of adres: "niet ingesteld", en dan vraagt de homepage niets op."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from . import secapi
from .db import ensure_state
from .models import ApiConnection, Service, ServiceState
from .security import decrypt_json

PLUGIN = "sleutels"
SECRETS = ("brevo_key", "tmdb_key", "anthropic_admin_key")
DEFAULT = {"opensubtitles_url": "", "brevo_quotum": 300, "anthropic_budget_usd": 0, "crowdsec_gedeeld": True}
CERT_WARN_DAYS = 14

# --- inventaris van ClusterForge (8/12): dienst -> apps, sleutel, en waar de homepage het meet --------------------
# bron: "sec:<dienst>" = teller van secapi, "cloud:<check>" = CHECKS hieronder, "brave", "cloudflare", None = alleen
# inventaris (de homepage meet het niet).
CATALOGUS: tuple[dict, ...] = (
    {"id": "cloudflare", "naam": "Cloudflare API/Workers", "apps": ["homepage"], "sleutel": "ja", "bron": "cloudflare"},
    {"id": "cloudflare-doh", "naam": "Cloudflare DoH", "apps": ["media", "AI-verslag"], "sleutel": "nee", "bron": None},
    {"id": "brevo", "naam": "Brevo SMTP", "apps": ["Mailrelay", "ClusterForge", "homepage", "media", "cssthema", "VaultX",
                                                "Zabbix"], "sleutel": "ja", "bron": "cloud:brevo"},
    {"id": "letsencrypt", "naam": "Let's Encrypt", "apps": ["NPM", "media"], "sleutel": "nee", "bron": "cloud:letsencrypt"},
    {"id": "github", "naam": "GitHub API", "apps": ["ClusterForge", "homepage", "media", "Home Assistant"], "sleutel": "ja",
     "bron": "cloud:github"},
    {"id": "ghcr", "naam": "GHCR", "apps": ["ClusterForge", "Authentik", "Home Assistant", "Trivy"], "sleutel": "nee",
     "bron": None},
    {"id": "dockerhub", "naam": "Docker Hub / lscr / quay", "apps": ["NPM", "RustDesk", "media", "Authentik", "ClusterForge"],
     "sleutel": "nee", "bron": "cloud:dockerhub"},
    {"id": "crowdsec-cti", "naam": "CrowdSec CTI", "apps": ["homepage", "AI-verslag"], "sleutel": "ja",
     "bron": "sec:crowdsec-cti"},
    {"id": "crowdsec-console", "naam": "CrowdSec Console/Hub/blocklists", "apps": ["ClusterForge", "alle nodes"],
     "sleutel": "enroll-sleutel", "bron": None},
    {"id": "crowdsec-lapi", "naam": "CrowdSec LAPI", "apps": ["homepage"], "sleutel": "ja", "bron": "sec:crowdsec-lapi"},
    {"id": "abuseipdb", "naam": "AbuseIPDB", "apps": ["homepage", "AI-verslag"], "sleutel": "ja", "bron": "sec:abuseipdb"},
    {"id": "greynoise", "naam": "GreyNoise", "apps": ["homepage", "AI-verslag"], "sleutel": "optioneel",
     "bron": "sec:greynoise"},
    {"id": "abusech", "naam": "abuse.ch", "apps": ["homepage", "AI-verslag"], "sleutel": "ja", "bron": "sec:abusech"},
    {"id": "shodan", "naam": "Shodan InternetDB", "apps": ["homepage", "AI-verslag"], "sleutel": "nee",
     "bron": "sec:shodan-internetdb"},
    {"id": "kev", "naam": "CISA KEV", "apps": ["homepage", "AI-verslag", "ClusterForge"], "sleutel": "nee",
     "bron": "sec:cisa-kev"},
    {"id": "epss", "naam": "FIRST EPSS", "apps": ["homepage", "AI-verslag"], "sleutel": "nee", "bron": "sec:first-epss"},
    {"id": "spamhaus", "naam": "Spamhaus DROP", "apps": ["homepage", "AI-verslag", "ClusterForge"], "sleutel": "nee",
     "bron": "sec:spamhaus"},
    {"id": "tor", "naam": "Tor-exitlijst", "apps": ["homepage", "AI-verslag"], "sleutel": "nee", "bron": "sec:torproject"},
    {"id": "crtsh", "naam": "crt.sh", "apps": ["homepage", "AI-verslag"], "sleutel": "nee", "bron": "sec:crtsh"},
    {"id": "rdap", "naam": "RDAP", "apps": ["homepage", "AI-verslag"], "sleutel": "nee", "bron": None},
    {"id": "hibp", "naam": "Have I Been Pwned", "apps": ["AI-verslag"], "sleutel": "nee", "bron": None},
    {"id": "openphish", "naam": "OpenPhish", "apps": ["AI-verslag"], "sleutel": "nee", "bron": None},
    {"id": "phishingarmy", "naam": "Phishing Army", "apps": ["AI-verslag"], "sleutel": "nee", "bron": None},
    {"id": "emergingthreats", "naam": "Emerging Threats", "apps": ["AI-verslag", "ClusterForge"], "sleutel": "nee",
     "bron": None},
    {"id": "exploitdb", "naam": "Exploit-DB", "apps": ["AI-verslag"], "sleutel": "nee", "bron": None},
    {"id": "dbip", "naam": "DB-IP", "apps": ["AI-verslag"], "sleutel": "nee", "bron": None},
    {"id": "iptoasn", "naam": "iptoasn", "apps": ["AI-verslag"], "sleutel": "nee", "bron": None},
    {"id": "telegram", "naam": "Telegram", "apps": ["ClusterForge", "AI-verslag"], "sleutel": "ja", "bron": None},
    {"id": "ntfysh", "naam": "ntfy.sh", "apps": ["Mailrelay"], "sleutel": "nee", "bron": None},
    {"id": "webpush", "naam": "Web Push (FCM/Apple/Mozilla)", "apps": ["homepage"], "sleutel": "VAPID (eigen)", "bron": None},
    {"id": "openmeteo", "naam": "Open-Meteo", "apps": ["homepage", "media"], "sleutel": "nee", "bron": None},
    {"id": "hass-bronnen", "naam": "Met.no, HACS, Radio Browser", "apps": ["Home Assistant"],
     "sleutel": "HACS: GitHub-token", "bron": None},
    {"id": "tmdb", "naam": "TMDB", "apps": ["media"], "sleutel": "ja", "bron": "cloud:tmdb"},
    {"id": "opensubtitles", "naam": "OpenSubtitles", "apps": ["media"], "sleutel": "ja (in media)",
     "bron": "cloud:opensubtitles"},
    {"id": "subdl", "naam": "SubDL", "apps": ["media"], "sleutel": "ja", "bron": None},
    {"id": "media-open", "naam": "MusicBrainz/CAA, Podnapisi, Gestdown, Open Library, apibay, OSM, RainViewer, "
                                  "Meteoalarm, Fost Plus, IEEE, Hugging Face, YouTube",
     "apps": ["media"], "sleutel": "nee", "bron": None},
    {"id": "msgraph", "naam": "Microsoft Graph", "apps": ["media"], "sleutel": "device code (eenmalig)", "bron": None},
    {"id": "brave", "naam": "Brave Search", "apps": ["homepage"], "sleutel": "ja", "bron": "brave"},
    {"id": "anthropic", "naam": "Anthropic API", "apps": ["ClusterForge"], "sleutel": "ja (admin voor kosten)",
     "bron": "cloud:anthropic"},
    {"id": "nodes-scan", "naam": "Debian Security Tracker, ClamAV, Trivy", "apps": ["ClusterForge", "alle nodes"],
     "sleutel": "nee", "bron": None},
    {"id": "meldkanalen", "naam": "Healthchecks.io, Discord, Slack", "apps": ["homepage", "ClusterForge"],
     "sleutel": "URL (indien ingesteld)", "bron": None},
)


class NietIngesteld(Exception):
    """Geen sleutel of adres: dan vraagt de homepage niets op."""


@dataclass
class Check:
    naam: str
    dienst: str  # teller in sec:verbruik
    ttl: int
    run: Callable[[AsyncSession, dict], Awaitable[dict]]
    remote: bool = True  # False: rekent alleen met wat de homepage zelf al weet (geen cache nodig)


def _int(v) -> int | None:
    try:
        return int(str(v).split(";")[0].strip())
    except (TypeError, ValueError):
        return None


def result(*, gebruikt=None, quotum=None, per=None, over=None, geldig=None, tekst="", verloopt=None) -> dict:
    return {"gebruikt": gebruikt, "quotum": quotum, "per": per, "over": over, "geldig": geldig, "tekst": tekst,
            "verloopt": verloopt}


# --- 1. OpenSubtitles via media ---------------------------------------------------------------------------------

async def opensubtitles(db: AsyncSession, cfg: dict) -> dict:
    """Media geeft zonder sleutel {remaining_downloads, allowed_downloads, reset_time_utc} (eventueel onder
    "opensubtitles"), uit zijn eigen GET /api/v1/infos/user. De sleutel van OpenSubtitles komt hier nooit."""
    url = (cfg.get("opensubtitles_url") or "").strip()
    if not url:
        raise NietIngesteld("statusadres van media nog niet ingesteld")
    _, d = await secapi.fetch(db, "opensubtitles", url)
    d = d.get("opensubtitles", d) if isinstance(d, dict) else {}
    d = d.get("data", d) if isinstance(d.get("data"), dict) else d
    left, allowed = _int(d.get("remaining_downloads")), _int(d.get("allowed_downloads")) or 20
    if left is None:
        raise secapi.ApiFout("onverwacht antwoord van media (geen remaining_downloads)")
    reset = str(d.get("reset_time_utc") or d.get("reset_time") or "")[:40]
    return result(gebruikt=max(0, allowed - left), quotum=allowed, per="dag", over=left, geldig=True,
                  tekst=f"nog {left} downloads vandaag" + (f", reset {reset}" if reset else ""))


# --- 2. GitHub ---------------------------------------------------------------------------------------------------

async def _projectstatus_token(db: AsyncSession) -> str | None:
    for c in (await db.execute(select(ApiConnection).where(ApiConnection.kind == "projectstatus")
                               .order_by(ApiConnection.id))).scalars():
        try:
            token = decrypt_json(c.secrets).get("token")
        except Exception:  # noqa: BLE001 - een andere secret.key: dan als niet ingesteld
            token = None
        if token:
            return token
    return None


async def github(db: AsyncSession, cfg: dict) -> dict:
    token = await _projectstatus_token(db)
    if not token:
        raise NietIngesteld("geen projectstatus-token in API-beheer")
    _, d = await secapi.fetch(db, "github", "https://api.github.com/rate_limit",
                              headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                                       "X-GitHub-Api-Version": "2022-11-28"})
    core = ((d or {}).get("resources") or {}).get("core") or {}
    limit, used, left = _int(core.get("limit")), _int(core.get("used")), _int(core.get("remaining"))
    if limit is None:
        raise secapi.ApiFout("onverwacht antwoord (geen resources.core)")
    reset = core.get("reset")
    when = datetime.fromtimestamp(int(reset), timezone.utc).isoformat() if _int(reset) else None
    return result(gebruikt=used if used is not None else (limit - (left or 0)), quotum=limit, per="uur", over=left,
                  geldig=True, tekst=f"{left} van {limit} oproepen over dit uur" + (f" (reset {when[11:16]} UTC)" if when else ""))


# --- 3. Brevo ----------------------------------------------------------------------------------------------------

async def brevo(db: AsyncSession, cfg: dict) -> dict:
    key = secapi.secret(cfg, "brevo_key")
    if not key:
        raise NietIngesteld("Brevo-sleutel nog niet ingesteld")
    _, d = await secapi.fetch(db, "brevo", "https://api.brevo.com/v3/account", headers={"api-key": key,
                                                                                      "accept": "application/json"})
    plans = [p for p in (d or {}).get("plan") or [] if isinstance(p, dict)]
    send = next((p for p in plans if str(p.get("creditsType") or "").lower() == "sendlimit"), plans[0] if plans else {})
    left = _int(send.get("credits"))
    quotum = int(cfg.get("brevo_quotum") or 0) or None
    soort = str(send.get("type") or "")[:20]
    if left is None:
        return result(geldig=True, tekst="geldig, geen credits in het antwoord")
    return result(gebruikt=max(0, quotum - left) if quotum else None, quotum=quotum, per="dag", over=left, geldig=True,
                  tekst=f"nog {left} credits" + (f" ({soort})" if soort else ""))


# --- 4. Docker Hub -----------------------------------------------------------------------------------------------

DOCKER_REPO = "ratelimitpreview/test"


async def dockerhub(db: AsyncSession, cfg: dict) -> dict:
    _, tok = await secapi.fetch(db, "docker-hub", "https://auth.docker.io/token",
                                params={"service": "registry.docker.io", "scope": f"repository:{DOCKER_REPO}:pull"})
    token = (tok or {}).get("token") if isinstance(tok, dict) else None
    if not token:
        raise secapi.ApiFout("geen anoniem token van auth.docker.io")
    # Een HEAD op het manifest telt niet als pull (Docker): alleen de koppen ratelimit-limit/-remaining.
    _, lim = await secapi.fetch(db, "docker-hub", f"https://registry-1.docker.io/v2/{DOCKER_REPO}/manifests/latest",
                                method="HEAD", headers={"Authorization": f"Bearer {token}",
                                                        "Accept": "application/vnd.docker.distribution.manifest.v2+json"})
    limit, left = _int(lim.get("ratelimit-limit")), _int(lim.get("ratelimit-remaining"))
    if limit is None:
        return result(geldig=None, tekst="Docker Hub gaf geen limiet mee (geen limiet voor dit IP)")
    window = str(lim.get("ratelimit-limit") or "")
    hours = None
    if ";w=" in window:
        hours = (_int(window.split(";w=")[1]) or 0) // 3600
    per = f"{hours} uur" if hours else "venster"
    return result(gebruikt=None if left is None else limit - left, quotum=limit, per=per, over=left,
                  tekst=f"anonieme pulls van ons publieke IP: nog {left} van {limit} per {per}")


# --- 5. Let's Encrypt ---------------------------------------------------------------------------------------------

async def letsencrypt(db: AsyncSession, cfg: dict) -> dict:
    rows = (await db.execute(select(Service.name, ServiceState.cert_expires_at)
                             .join(ServiceState, ServiceState.service_id == Service.id)
                             .where(ServiceState.cert_expires_at.is_not(None)))).all()
    if not rows:
        raise NietIngesteld("nog geen certificaten gezien (de checks van de tegels lezen ze)")
    now = secapi.now_utc()
    exp = sorted(((n, e if e.tzinfo else e.replace(tzinfo=timezone.utc)) for n, e in rows), key=lambda x: x[1])
    soon = [n for n, e in exp if e - now < timedelta(days=CERT_WARN_DAYS)]
    first_name, first = exp[0]
    days = int((first - now).total_seconds() // 86400)
    t = f"{len(exp)} certificaten gevolgd; eerst verloopt {first_name} over {days} d"
    if soon:
        t += f"; {len(soon)} binnen {CERT_WARN_DAYS} dagen"
    return result(tekst=t, verloopt=first.isoformat(), geldig=None)


# --- 7. TMDB -----------------------------------------------------------------------------------------------------

async def tmdb(db: AsyncSession, cfg: dict) -> dict:
    key = secapi.secret(cfg, "tmdb_key")
    if not key:
        raise NietIngesteld("TMDB-sleutel nog niet ingesteld")
    # Een v4-leestoken (lang, een JWT) gaat in de kop; een v3-sleutel als api_key (secapi zet nooit een adres in een
    # foutmelding).
    if len(key) > 60:
        await secapi.fetch(db, "tmdb", "https://api.themoviedb.org/3/configuration",
                           headers={"Authorization": f"Bearer {key}", "accept": "application/json"})
    else:
        await secapi.fetch(db, "tmdb", "https://api.themoviedb.org/3/configuration", params={"api_key": key})
    return result(geldig=True, tekst="sleutel geldig (TMDB heeft geen quotum)")


# --- 8. Anthropic ------------------------------------------------------------------------------------------------

def _amount(v) -> float:
    if isinstance(v, dict):
        v = v.get("value")
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


async def anthropic(db: AsyncSession, cfg: dict) -> dict:
    """Kosten van deze maand (UTC) uit cost_report; bedragen zijn decimale strings in cent. cost_report is per dag en
    stopt bij de laatste middernacht UTC: de kosten van vandaag komen er morgen bij."""
    key = secapi.secret(cfg, "anthropic_admin_key")
    if not key:
        raise NietIngesteld("admin-sleutel van Anthropic nog niet ingesteld")
    now = secapi.now_utc()
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    params = {"starting_at": start.strftime("%Y-%m-%dT%H:%M:%SZ"), "bucket_width": "1d", "limit": 31}
    cents, pages = 0.0, 0
    while pages < 5:
        _, d = await secapi.fetch(db, "anthropic", "https://api.anthropic.com/v1/organizations/cost_report",
                                  params=params, headers={"x-api-key": key, "anthropic-version": "2023-06-01"},
                                  timeout=30)
        for bucket in (d or {}).get("data") or []:
            for r in (bucket or {}).get("results") or []:
                cents += _amount((r or {}).get("amount"))
        pages += 1
        if not (d or {}).get("has_more") or not d.get("next_page"):
            break
        params = {**params, "page": d["next_page"]}
    usd = round(cents / 100, 2)
    budget = float(cfg.get("anthropic_budget_usd") or 0) or None
    t = f"${usd:.2f} deze maand" + (f" van ${budget:.0f} budget" if budget else "") + " (tot gisteren)"
    return result(gebruikt=usd, quotum=budget, per="maand", over=round(budget - usd, 2) if budget else None,
                  geldig=True, tekst=t)


CHECKS: dict[str, Check] = {
    "opensubtitles": Check("OpenSubtitles", "opensubtitles", 3600, opensubtitles),
    "github": Check("GitHub API", "github", 1800, github),
    "brevo": Check("Brevo", "brevo", 3600, brevo),
    "dockerhub": Check("Docker Hub", "docker-hub", 3 * 3600, dockerhub),
    "letsencrypt": Check("Let's Encrypt", "", 0, letsencrypt, remote=False),
    "tmdb": Check("TMDB", "tmdb", 6 * 3600, tmdb),
    "anthropic": Check("Anthropic", "anthropic", 6 * 3600, anthropic),
}


def cache_name(key: str) -> str:
    return f"cloud:{key}"


def _status(value: dict, ttl: int, now: datetime | None = None) -> dict:
    if value.get("niet_ingesteld"):
        return {"status": "niet ingesteld", "uitleg": value["niet_ingesteld"]}
    v = secapi.view(value, ttl, now)
    if not v["ts"] and not v["fout"]:
        return {"status": "nog niet opgehaald", **v}
    if v["fout"] and "geweigerd" in v["fout"]:
        return {"status": "geweigerd", **v}
    return {"status": "fout" if v["fout"] else "ok", **v}


async def run_check(db: AsyncSession, key: str, cfg: dict, *, force: bool = False,
                    now: datetime | None = None) -> dict:
    """Eén meting, met cache en "verouderd". Niet ingesteld: niets opvragen en de vorige meting vergeten."""
    c = CHECKS[key]
    if not c.remote:
        try:
            data = await c.run(db, cfg)
        except NietIngesteld as e:
            return {"status": "niet ingesteld", "uitleg": str(e)}
        return _status({"data": data, "ts": (now or secapi.now_utc()).isoformat()}, 3600, now)
    old = await secapi.cached_value(db, cache_name(key))
    if not (force or old.get("niet_ingesteld") or secapi.due(old, c.ttl, now)):
        return _status(old, c.ttl, now)
    try:
        if not _configured(key, cfg):
            raise NietIngesteld("sleutel of adres nog niet ingesteld")

        async def producer():
            return await c.run(db, cfg)
        value = await secapi.refresh(db, cache_name(key), producer, now)
    except NietIngesteld as e:
        st = await ensure_state(db, secapi.cache_key(cache_name(key)))
        value = {"niet_ingesteld": str(e)}
        st.value = value
    return _status(value, c.ttl, now)


async def run_all(db: AsyncSession, cfg: dict, *, force: bool = False, now: datetime | None = None) -> dict:
    return {k: await run_check(db, k, cfg, force=force, now=now) for k in CHECKS}


async def read_all(db: AsyncSession, cfg: dict) -> dict:
    """Voor het venster: uit de cache, zonder iets op te vragen (Let's Encrypt rekent alleen lokaal)."""
    out = {}
    for k, c in CHECKS.items():
        if not c.remote:
            out[k] = await run_check(db, k, cfg)
        elif not _configured(k, cfg):
            out[k] = {"status": "niet ingesteld", "uitleg": "sleutel of adres nog niet ingesteld"}
        else:
            out[k] = _status(await secapi.cached_value(db, cache_name(k)), c.ttl)
    return out


def _configured(key: str, cfg: dict) -> bool:
    return {"opensubtitles": bool((cfg.get("opensubtitles_url") or "").strip()),
            "brevo": bool(cfg.get("brevo_key_enc")), "tmdb": bool(cfg.get("tmdb_key_enc")),
            "anthropic": bool(cfg.get("anthropic_admin_key_enc"))}.get(key, True)
