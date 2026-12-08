"""Plugin API-sleutels en verbruik (Jonas, 2026-12-08): per dienst die de homepage gebruikt de sleutel (alleen de
laatste 4 tekens), of hij geldig is, het verbruik vandaag en deze maand tegenover het quotum, en waar de dienst dat
vertelt de vervaldatum.

Deze plugin vraagt zelf niets op bij de diensten: hij leest wat de andere plugins al bijhouden.
- Security-plugins (WAN, IP-reputatie, CVE-radar, dreigingsfeeds, certificaten, bans): elke oproep telt in
  secapi ("sec:verbruik"), met de limieten uit de antwoordkoppen (X-RateLimit-*). Geldig = de laatste oproep met de
  sleutel werd niet geweigerd (401/403).
- Quotum: CrowdSec CTI per maand en AbuseIPDB per dag, zoals ingesteld bij IP-reputatie.
- API-beheer (Cloudflare en de rest): de sleutels gemaskeerd per veld; geldigheid en vervaldatum uit de tokencontrole
  die de worker twee keer per dag doet (monitoring/tokens.py: Cloudflare /user/tokens/verify, Proxmox, PBS, ...).
- Zoeken: de Brave-sleutel gemaskeerd (het verbruik telt Brave zelf).
Een wachtwoord toont nooit tekens, alleen dat het er is."""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import plugins, secapi, viewer
from ..config import tzinfo
from ..db import ensure_state, get_db
from ..deps import current_user, notify
from ..models import ApiConnection, AppState, User
from ..security import decrypt, decrypt_json

router = APIRouter(prefix="/api/sleutels", tags=["sleutels"], dependencies=[plugins.guard("sleutels")])

PLUGIN = "sleutels"
# (dienst in sec:verbruik, naam, plugin, instelling met de sleutel of None, sleutel verplicht)
DIENSTEN = (
    ("shodan-internetdb", "Shodan InternetDB", "wan", None, False),
    ("crowdsec-cti", "CrowdSec CTI", "ipreputatie", "crowdsec_key", True),
    ("abuseipdb", "AbuseIPDB", "ipreputatie", "abuseipdb_key", True),
    ("greynoise", "GreyNoise", "ipreputatie", "greynoise_key", False),
    ("cisa-kev", "CISA KEV", "cveradar", None, False),
    ("first-epss", "FIRST EPSS", "cveradar", None, False),
    ("abusech", "abuse.ch", "dreiging", "abusech_key", True),
    ("spamhaus", "Spamhaus DROP", "dreiging", None, False),
    ("torproject", "Tor-exitlijst", "dreiging", None, False),
    ("crtsh", "crt.sh", "certdomein", None, False),
    ("crowdsec-lapi", "CrowdSec LAPI", "bans", "bouncer_key", True),
)
# Quotum per dienst uit de instellingen van IP-reputatie: (instelling, per).
QUOTA = {"crowdsec-cti": ("crowdsec_quotum", "maand"), "abuseipdb": ("abuseipdb_quotum", "dag")}
QUOTA_DEFAULT = {"crowdsec_quotum": 30, "abuseipdb_quotum": 1000}
WARN = 0.8
REMAINING = ("x-ratelimit-remaining-day", "x-ratelimit-remaining", "ratelimit-remaining")
EXPIRY_WARN_DAYS = 30


def mask_field(name: str, value) -> str:
    """Een wachtwoord nooit, ook niet de laatste tekens: alleen dat het er is."""
    if not isinstance(value, str) or not value.strip():
        return ""
    return "••••" if "pass" in name.lower() else secapi.mask(value)


def _int(v) -> int | None:
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return None


def status(row: dict) -> str:
    if row["geldig"] is False:
        return "geweigerd"
    if row["sleutel_nodig"] and not row["sleutel"]:
        return "geen sleutel"
    if row["fout"]:
        return "fout"
    if row["laatst_ok"]:
        return "ok"
    return "nog niet gebruikt"


async def security_rows(db: AsyncSession, now: datetime | None = None) -> list[dict]:
    local = (now or secapi.now_utc()).astimezone(tzinfo())
    day, month = local.date().isoformat(), local.strftime("%Y-%m")
    st = await db.get(AppState, secapi.USAGE_KEY)
    use = (st.value or {}) if st else {}
    on = await plugins.states(db)
    cfgs: dict[str, dict] = {}
    out = []
    for dienst, naam, plugin, key, nodig in DIENSTEN:
        if plugin not in cfgs:
            cfgs[plugin] = await secapi.load_cfg(db, plugin, QUOTA_DEFAULT if plugin == "ipreputatie" else {})
        cfg = cfgs[plugin]
        u = use.get(dienst) or {}
        sleutel = secapi.mask(secapi.secret(cfg, key)) if key and cfg.get(f"{key}_enc") else ""
        if not on.get(plugin) and not sleutel and not u:
            continue
        vandaag = int(u.get("n_dag") or 0) if u.get("dag") == day else 0
        maand = int(u.get("n_maand") or 0) if u.get("maand") == month else 0
        quotum, per = None, None
        if dienst in QUOTA:
            name, per = QUOTA[dienst]
            quotum = int(cfg.get(name) or 0) or None
        lim = u.get("limiet") or {}
        if quotum is None:
            # Geen quotum ingesteld: dan wat de dienst zelf meegeeft (X-RateLimit-Limit), per dag als hij het zegt.
            quotum = _int(lim.get("x-ratelimit-limit-day")) or _int(lim.get("x-ratelimit-limit")) \
                or _int(lim.get("ratelimit-limit"))
            per = "dag" if lim.get("x-ratelimit-limit-day") else ("venster" if quotum else None)
        gebruikt = maand if per == "maand" else vandaag
        over = (quotum - gebruikt) if quotum and per in ("dag", "maand") else None
        remaining = next((x for x in (_int(lim.get(h)) for h in REMAINING) if x is not None), None)
        if remaining is not None:
            over = remaining if over is None else min(over, remaining)
        row = {"dienst": dienst, "naam": naam, "plugin": plugin, "plugin_naam": plugins.PLUGINS[plugin][0],
               "aan": bool(on.get(plugin)), "sleutel": sleutel, "sleutel_nodig": nodig,
               "sleutel_mogelijk": key is not None,
               "geldig": u.get("geldig") if (key and sleutel) else None, "vandaag": vandaag, "maand": maand,
               "quotum": quotum, "per": per, "gebruikt": gebruikt, "over": over, "limiet": lim,
               "laatst": u.get("laatst"), "laatst_ok": u.get("laatst_ok"), "fout": u.get("fout"),
               "verloopt": None}
        row["status"] = status(row)
        out.append(row)
    return out


async def brave_row(db: AsyncSession) -> dict | None:
    if not await plugins.enabled(db, "zoeken"):
        return None
    st = await db.get(AppState, "zoeken")
    enc = ((st.value or {}) if st else {}).get("brave_enc")
    if not enc:
        return None
    try:
        sleutel = secapi.mask(decrypt(enc))
    except Exception:  # noqa: BLE001 - een andere secret.key
        sleutel = "onleesbaar (andere secret.key?)"
    return {"dienst": "brave", "naam": "Brave Search", "plugin": "zoeken", "plugin_naam": plugins.PLUGINS["zoeken"][0],
            "sleutel": sleutel, "opmerking": "verbruik: zie het dashboard van Brave"}


def _token_state(entry: dict | None) -> dict:
    """Uit de tokencontrole (monitoring/tokens.py): geldig, vervaldatum, nooit, fout."""
    tokens = (entry or {}).get("tokens") or []
    if not tokens:
        return {"geldig": None, "verloopt": None, "nooit": False, "fout": None, "tokens": []}
    errors = [t.get("error") for t in tokens if t.get("error")]
    refused = any(any(w in str(e).lower() for w in ("401", "403", "ongeldig", "invalid", "geweigerd")) for e in errors)
    exps = sorted(t["expires"] for t in tokens if t.get("expires"))
    return {"geldig": False if refused else (True if len(errors) < len(tokens) else None),
            "verloopt": exps[0] if exps else None, "nooit": not exps and not errors,
            "fout": errors[0][:200] if errors else None,
            "tokens": [{"label": str(t.get("label") or "")[:80], "verloopt": t.get("expires"),
                        "nooit": bool(t.get("never")), "fout": (t.get("error") or None)} for t in tokens]}


async def api_rows(db: AsyncSession) -> list[dict]:
    st = await db.get(AppState, "token_expiry")
    checked = (st.value or {}) if st else {}
    apis = checked.get("apis") or {}
    out = []
    for c in (await db.execute(select(ApiConnection).order_by(ApiConnection.name))).scalars():
        try:
            secrets = decrypt_json(c.secrets)
        except Exception:  # noqa: BLE001 - een andere secret.key
            secrets = None
        if secrets is None:
            keys = [{"naam": "sleutels", "masker": "onleesbaar (andere secret.key?)"}]
        else:
            keys = [{"naam": k, "masker": m} for k, v in sorted(secrets.items()) if (m := mask_field(k, v))]
        if not keys:
            continue
        out.append({"id": c.id, "naam": c.name, "soort": c.kind, "categorie": c.category, "sleutels": keys,
                    **_token_state(apis.get(str(c.id))), "gecontroleerd": checked.get("at")})
    return out


async def overview(db: AsyncSession) -> dict:
    return {"diensten": await security_rows(db), "brave": await brave_row(db), "apis": await api_rows(db)}


@router.get("")
async def read(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    if viewer.is_viewer(user):
        raise HTTPException(403, viewer.DENIED)
    return await overview(db)


def _days(iso: str | None, now: datetime) -> float | None:
    if not iso:
        return None
    try:
        return (datetime.fromisoformat(iso.replace("Z", "+00:00")) - now).total_seconds() / 86400
    except ValueError:
        return None


def problems(o: dict, now: datetime | None = None) -> tuple[list[str], list[str]]:
    """(rood, oranje): geweigerde sleutels, quotum bijna op, tokens die binnen 30 dagen verlopen."""
    now = now or secapi.now_utc()
    err, warn = [], []
    for r in o["diensten"]:
        if r["status"] == "geweigerd":
            err.append(f"{r['naam']} geweigerd")
        elif r["quotum"] and r["per"] in ("dag", "maand") and r["gebruikt"] >= WARN * r["quotum"]:
            warn.append(f"{r['naam']} {r['gebruikt']}/{r['quotum']} per {r['per']}")
    for a in o["apis"]:
        d = _days(a["verloopt"], now)
        if a["geldig"] is False or (d is not None and d < 0):
            err.append(f"{a['naam']} {'verlopen' if d is not None and d < 0 else 'geweigerd'}")
        elif d is not None and d < EXPIRY_WARN_DAYS:
            warn.append(f"{a['naam']} verloopt over {int(d)} d")
    return err, warn


async def widget_rows(db: AsyncSession) -> list[dict]:
    if not await plugins.enabled(db, PLUGIN):
        return []
    o = await overview(db)
    keys = sum(1 for r in o["diensten"] if r["sleutel"]) + len(o["apis"]) + (1 if o["brave"] else 0)
    # Niets ingesteld en nog niets gebruikt (een verse installatie): geen regel.
    if not keys and not any(r["laatst"] for r in o["diensten"]):
        return []
    err, warn = problems(o)
    if err or warn:
        return [{"t": "API-sleutels", "s": ", ".join(err + warn)[:200], "level": "err" if err else "warn", "w": "sleutels"}]
    return [{"t": "API-sleutels", "s": f"{keys} sleutel(s) in orde", "level": "ok", "w": "sleutels"}]


# --- meldingen (centraal meldingsysteem, 2026-12-08) ---------------------------------------------------------

STATE_OPEN = "sec:sleutels:open"


def _key_problems(rows: list[dict]) -> dict[str, tuple[str, str, str]]:
    """{probleem-ID: (niveau, titel, tekst)}: een geweigerde sleutel (rood) of een quotum dat bijna op is (oranje).
    Nooit de sleutel zelf in een melding, ook niet gemaskeerd."""
    out = {}
    for r in rows:
        if r["status"] == "geweigerd":
            out[f"sleutels:geweigerd:{r['dienst']}"] = (
                "err", f"API-sleutel van {r['naam']} geweigerd",
                f"{r['naam']} weigert de sleutel ({r['fout'] or '401/403'}). {r['plugin_naam']} werkt niet tot je een "
                "geldige sleutel invult (Beveiliging → API-sleutels en verbruik).")
        elif r["quotum"] and r["per"] in ("dag", "maand") and r["gebruikt"] >= WARN * r["quotum"]:
            out[f"sleutels:quotum:{r['dienst']}"] = (
                "warn", f"Quotum van {r['naam']} bijna op",
                f"{r['gebruikt']} van {r['quotum']} oproepen deze {r['per']}. Daarna geeft {r['plugin_naam']} "
                "verouderde gegevens tot het quotum terug vrijkomt.")
    return out


async def worker_round(db: AsyncSession, now: datetime | None = None) -> None:
    """Elk half uur: een melding als een sleutel geweigerd wordt of het quotum bijna op is, en "Opgelost" met dezelfde
    probleem-ID als dat voorbij is. Deze plugin roept zelf geen dienst op: hij leest sec:verbruik."""
    if not await plugins.enabled(db, PLUGIN):
        return
    now_problems = _key_problems(await security_rows(db, now))
    st = await ensure_state(db, STATE_OPEN, {})
    was = dict(st.value or {})
    for key, (level, title, body) in now_problems.items():
        if was.get(key) != level:
            notify(db, title, body, level=level, source="beveiliging", key=key)
    for key, level in was.items():
        if key not in now_problems:
            dienst = key.rsplit(":", 1)[-1]
            naam = next((d[1] for d in DIENSTEN if d[0] == dienst), dienst)
            title = f"API-sleutel van {naam} weer in orde" if ":geweigerd:" in key else f"Quotum van {naam} weer vrij"
            notify(db, title, None, level="ok", source="beveiliging", key=key, recovers=level)
    st.value = {k: v[0] for k, v in now_problems.items()}


secapi.WIDGET_ROWS[PLUGIN] = widget_rows
