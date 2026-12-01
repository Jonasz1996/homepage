"""Draait het dashboard op meer dan één node (een homepage-cluster van ClusterForge), dan staan de instellingen in één
gedeelde database, maar heeft elke node zijn eigen secret.key. Het client secret van Authentik (en elke API-sleutel)
staat versleuteld in die database: een node met een andere sleutel kan het niet lezen, en aanmelden via Authentik
mislukt dan alleen op die node.

Elke API meldt bij het opstarten (en bij *Authentik nu testen*) in AppState "nodes" welke sleutel hij heeft (een
vingerafdruk, nooit de sleutel zelf) en of hij het client secret kan ontsleutelen. Aandacht en de testknop vergelijken
dat over de nodes heen."""

import hashlib
import os
import shutil
from datetime import datetime, timedelta, timezone

from cryptography.fernet import InvalidToken
from sqlalchemy.ext.asyncio import AsyncSession

from .config import get_settings
from .models import AppState, this_node
from .security import decrypt

KEY = "nodes"
# Een node die zich zo lang niet meldde, telt niet meer mee (weg uit het cluster of hernoemd).
VERGETEN = timedelta(days=14)


def node_name() -> str:
    return this_node()


def key_fingerprint() -> str | None:
    """De eerste 12 tekens van de SHA-256 van secret.key: genoeg om te vergelijken, niets om de sleutel uit te halen."""
    try:
        return hashlib.sha256(get_settings().secret_key_file.read_bytes().strip()).hexdigest()[:12]
    except OSError:
        return None


def _blob_id(cfg: dict) -> str | None:
    blob = cfg.get("client_secret")
    return hashlib.sha256(blob.encode()).hexdigest()[:8] if blob else None


def secret_status(cfg: dict) -> str:
    """"geen", "ok" of "fout": kan deze node het client secret van Authentik ontsleutelen?"""
    blob = cfg.get("client_secret")
    if not blob:
        return "geen"
    try:
        decrypt(blob)
    except (InvalidToken, ValueError, OSError):
        return "fout"
    return "ok"


async def report(db: AsyncSession, now: datetime | None = None) -> dict:
    """Deze node in AppState "nodes" zetten (de caller commit). Geeft de nieuwe stand terug."""
    now = now or datetime.now(timezone.utc)
    oidc = await db.get(AppState, "oidc")
    cfg = dict(oidc.value) if oidc else {}
    # blob: welk opgeslagen secret deze node naging. Na een nieuw secret telt een oude "fout" niet meer mee.
    from . import codeversie as cv

    me = {"key": key_fingerprint(), "oidc": secret_status(cfg), "blob": _blob_id(cfg),
          "at": now.replace(microsecond=0).isoformat(),
          # Ronde 31 nr. 1: welke code draait de API hier, en staat er nieuwere op schijf (nog niet herstart)?
          "code": cv.CONTENT, "started": cv.STARTED_AT, "stale": cv.api_stale()}
    # Ronde 33 nr. 1: hoeveel de klok van deze node afwijkt van die van de database (seconden, + = voor).
    me["skew"] = await clock_skew(db)
    st = await db.get(AppState, KEY)
    nodes = {h: v for h, v in (dict(st.value) if st else {}).items()
             if isinstance(v, dict) and _recent(v.get("at"), now)}
    nodes[node_name()] = me
    if st:
        st.value = nodes
    else:
        db.add(AppState(key=KEY, value=nodes))
    return nodes


async def clock_skew(db: AsyncSession) -> float | None:
    """De klok van deze node min die van de database (één vraag, de helft van de rondreis eraf). Loopt een node
    verkeerd, dan mislukken 2FA-codes en tokens daar (en klopt de tijd in het log niet)."""
    from sqlalchemy import func, select

    try:
        t0 = datetime.now(timezone.utc)
        db_now = (await db.execute(select(func.now()))).scalar()
        t1 = datetime.now(timezone.utc)
    except Exception:  # noqa: BLE001 - een melding mag nooit mislukken op de klok
        return None
    if not isinstance(db_now, datetime):
        return None
    db_now = db_now if db_now.tzinfo else db_now.replace(tzinfo=timezone.utc)
    return round(((t0 + (t1 - t0) / 2) - db_now).total_seconds(), 1)


KLOK_MAX = 30  # seconden; TOTP aanvaardt één stap (30 s) ernaast


def klok_problemen(nodes: dict, now: datetime) -> list[str]:
    """Ronde 33 nr. 1: nodes waarvan de klok meer dan KLOK_MAX seconden afwijkt van de database."""
    bad = sorted((h, v["skew"]) for h, v in nodes.items() if isinstance(v, dict)
                 and isinstance(v.get("skew"), (int, float)) and abs(v["skew"]) > KLOK_MAX
                 and _recent(v.get("at"), now, LEVEND))
    if not bad:
        return []
    return ["De klok van " + ", ".join(f"{h} ({'+' if d > 0 else ''}{d:.0f} s)" for h, d in bad)
            + " wijkt af van de database: 2FA-codes kunnen daar mislukken. Zet NTP (chrony of systemd-timesyncd) aan "
            "op die node."]


def _recent(at: str | None, now: datetime, within: timedelta = VERGETEN) -> bool:
    try:
        return now - datetime.fromisoformat(at) < within
    except (TypeError, ValueError):
        return False


def problems(nodes: dict, now: datetime, cfg: dict) -> list[str]:
    """Wat niet klopt tussen de nodes, in gewone zinnen (leeg = alles in orde of maar één node). cfg: de instellingen
    van Authentik zoals ze nu zijn."""
    live = {h: v for h, v in nodes.items() if isinstance(v, dict) and _recent(v.get("at"), now)}
    out = []
    keys = {v.get("key") for v in live.values() if v.get("key")}
    if len(keys) > 1:
        groups: dict[str, list[str]] = {}
        for h, v in sorted(live.items()):
            groups.setdefault(v.get("key") or "?", []).append(h)
        out.append("De nodes hebben niet dezelfde secret.key (" + " / ".join(", ".join(g) for g in groups.values())
                   + "): wat de ene node versleuteld opslaat, zoals het client secret van Authentik en de API-sleutels, "
                   "kan de andere niet lezen. Zet op elke node dezelfde secret.key en herstart de API.")
    blob = _blob_id(cfg)
    bad = sorted(h for h, v in live.items() if v.get("oidc") == "fout" and blob and v.get("blob") == blob)
    if bad:
        out.append(f"Het client secret van Authentik is niet te ontsleutelen op {', '.join(bad)}: aanmelden via "
                   "Authentik mislukt daar.")
    return out


# Hoe recent een node zich gemeld moet hebben om mee te tellen voor de versie: de API meldt zich elk uur.
LEVEND = timedelta(hours=2)


def versie_problemen(nodes: dict, now: datetime) -> list[str]:
    """Ronde 31 nr. 1: draaien alle nodes dezelfde code? Na een update via ClusterForge moet de API op elke node
    herstart worden; een vergeten node draait nog de oude versie (en spreekt de nieuwe frontend dan verkeerd aan)."""
    live = {h: v for h, v in nodes.items() if isinstance(v, dict) and v.get("code")
            and _recent(v.get("at"), now, LEVEND)}
    out = []
    stale = sorted(h for h, v in live.items() if v.get("stale"))
    if stale:
        out.append(f"Op {', '.join(stale)} staat nieuwe code, maar de API draait nog de oude: "
                   "systemctl restart cf-homepage-api cf-homepage-worker op die node.")
    codes: dict[str, list[str]] = {}
    for h, v in sorted(live.items()):
        if v["code"] != "?":
            codes.setdefault(v["code"], []).append(h)
    if len(codes) > 1:
        out.append("Niet elke node draait dezelfde code (" + " / ".join(", ".join(g) for g in codes.values())
                   + "): bouw dezelfde versie op elke node (ClusterForge → Toepassen) en herstart de API daar.")
    return out


def vip_houders(beheer: dict | None) -> set[str]:
    """Ronde 33 nr. 4: de nodes die volgens de sync van ClusterForge een VIP hebben (hostname zonder domein)."""
    vip = (beheer or {}).get("vip") if isinstance(beheer, dict) else None
    if not isinstance(vip, dict):
        return set()
    return {str(o).split(".")[0].lower() for o in vip.values() if isinstance(o, str) and o}


def overzicht(nodes: dict, now: datetime, cfg: dict, workers: dict | None = None, res: dict | None = None,
              vip: set[str] | None = None) -> dict:
    """Ronde 31 nr. 2: de nodes voor Gezondheid → homepage zelf en de diagnose. Nooit de sleutel zelf, alleen de
    vingerafdruk; het client secret alleen als leesbaar of niet."""
    me = node_name()
    rows = [{"name": h, "deze": h == me, "code": v.get("code"), "started": v.get("started"), "key": v.get("key"),
             "oidc": v.get("oidc"), "at": v.get("at"), "stale": bool(v.get("stale")),
             "levend": _recent(v.get("at"), now, LEVEND), "skew": v.get("skew"),
             # Ronde 32 nr. 1: wanneer de worker van deze node zich laatst meldde (None: nog nooit of geen worker).
             "worker": (workers or {}).get(h),
             "vip": h.lower() in (vip or set()),
             **_res((res or {}).get(h))}
            for h, v in sorted(nodes.items()) if isinstance(v, dict) and _recent(v.get("at"), now)]
    return {"nodes": rows, "problemen": problems(nodes, now, cfg) + versie_problemen(nodes, now)
            + klok_problemen(nodes, now)}


WORKER_KEY = "worker_nodes"


async def worker_beat(db: AsyncSession, now: datetime | None = None) -> None:
    """Ronde 32 nr. 1: de worker van deze node leeft (bij elke heartbeat). Een eigen sleutel naast "nodes": zo
    overschrijven de API en de worker elkaars melding niet. De caller commit."""
    now = now or datetime.now(timezone.utc)
    st = await db.get(AppState, WORKER_KEY)
    beats = {h: at for h, at in (dict(st.value) if st else {}).items() if _recent(at, now)}
    beats[node_name()] = now.replace(microsecond=0).isoformat()
    if st:
        st.value = beats
    else:
        db.add(AppState(key=WORKER_KEY, value=beats))
    # Ronde 33 nr. 2: vrije schijf en load van deze node, naast de heartbeat (eigen sleutel, zelfde reden).
    rs = await db.get(AppState, RES_KEY)
    res = {h: v for h, v in (dict(rs.value) if rs else {}).items() if isinstance(v, dict) and _recent(v.get("at"), now)}
    res[node_name()] = {**resources(), "at": now.replace(microsecond=0).isoformat()}
    if rs:
        rs.value = res
    else:
        db.add(AppState(key=RES_KEY, value=res))


RES_KEY = "node_bronnen"


def resources(path: str = "/") -> dict:
    """Vrije schijf (de root van de node of container) en load over 1 minuut, per CPU."""
    out: dict = {}
    try:
        du = shutil.disk_usage(path)
        out["disk_free_gb"] = round(du.free / 1e9, 1)
        out["disk_free_pct"] = round(100 * du.free / du.total, 1) if du.total else None
    except OSError:
        pass
    try:
        out["load"] = round(os.getloadavg()[0] / (os.cpu_count() or 1), 2)
    except (OSError, AttributeError):
        pass
    return out


def _res(v) -> dict:
    """Alleen getallen door (ronde 33 nr. 2), de rest wordt None."""
    v = v if isinstance(v, dict) else {}
    num = lambda x: x if isinstance(x, (int, float)) and not isinstance(x, bool) else None
    return {"disk_free_gb": num(v.get("disk_free_gb")), "disk_free_pct": num(v.get("disk_free_pct")),
            "load": num(v.get("load"))}


SCHIJF_PCT, SCHIJF_GB = 10, 2


def schijf_problemen(res: dict, now: datetime) -> list[str]:
    """Ronde 33 nr. 3: nodes met minder dan 10 % of 2 GB vrij (de worker meldt het elke minuut)."""
    bad = []
    for h, v in sorted((res or {}).items()):
        r = _res(v)
        if not (isinstance(v, dict) and _recent(v.get("at"), now, LEVEND)) or r["disk_free_pct"] is None:
            continue
        if r["disk_free_pct"] < SCHIJF_PCT or (r["disk_free_gb"] is not None and r["disk_free_gb"] < SCHIJF_GB):
            bad.append(f"{h} ({r['disk_free_gb']} GB, {r['disk_free_pct']} %)")
    if not bad:
        return []
    return ["Bijna geen schijfruimte meer op " + ", ".join(bad) + ": de database, logs en back-ups lopen daar vast. "
            "Ruim op (journalctl --vacuum-time=14d, oude back-ups) of maak de schijf groter."]


async def klok_hint(db: AsyncSession) -> str:
    """Ronde 33 nr. 6: na een foute 2FA-code (wachtwoord klopte al): loopt de klok van deze node verkeerd volgens de
    laatste melding? Dan een zin erbij, anders leeg."""
    st = await db.get(AppState, KEY)
    me = (st.value or {}).get(node_name()) if st and isinstance(st.value, dict) else None
    skew = me.get("skew") if isinstance(me, dict) else None
    if not isinstance(skew, (int, float)) or isinstance(skew, bool) or abs(skew) <= KLOK_MAX:
        return ""
    return (f" De klok van deze server ({node_name()}) loopt {abs(skew):.0f} s {'voor' if skew > 0 else 'achter'}: "
            "daardoor kan een juiste code geweigerd worden. Zet NTP aan op die node.")
