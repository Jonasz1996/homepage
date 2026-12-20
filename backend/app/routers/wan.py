"""Plugin Blootstelling WAN (Jonas, 2026-12-08): wat het internet over je publieke IP weet, via Shodan InternetDB
(https://internetdb.shodan.io/<ip>, zonder sleutel, alleen lezen): open poorten, CVE's, tags, CPE's en hostnamen.

- Eén keer per dag (de worker), of nu met Vernieuwen (hoogstens één keer per minuut).
- Het IP is het publieke IP dat de homepage zelf al opvolgt (Netwerk), of een vast WAN-IP dat je instelt.
- Een nieuwe poort of een nieuwe CVE ten opzichte van de vorige keer (zelfde IP) is een melding (bron beveiliging,
  oranje): die gaat meteen via ntfy als "beveiliging meteen" aan staat. Een poort die dicht ging, is info.
- InternetDB antwoordt 404 als het niets over het IP weet: dat is goed nieuws (niets gezien), geen fout.
- Faalt InternetDB, dan blijft de laatste waarde staan, met "verouderd"."""

import ipaddress
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from .. import plugins, secapi
from ..db import get_db
from ..deps import audit, confirm_silence, current_session, current_user, notify
from ..models import AppState, Session, User

router = APIRouter(prefix="/api/wan", tags=["wan"], dependencies=[plugins.guard("wan")])

PLUGIN = "wan"
NAME = "wan"
DIENST = "shodan-internetdb"
TTL = 24 * 3600
DEFAULT = {"ip": "", "melden": True}
_gap = secapi.Gap(60)


def nvd(cve: str) -> str:
    return f"https://nvd.nist.gov/vuln/detail/{cve}"


def valid_ip(ip: str) -> str:
    """Alleen een publiek IPv4- of IPv6-adres (een privé-adres kent InternetDB toch niet)."""
    try:
        a = ipaddress.ip_address(ip.strip())
    except ValueError:
        raise HTTPException(422, "Geen geldig IP-adres") from None
    if not a.is_global:
        raise HTTPException(422, "Dat is geen publiek IP-adres")
    return str(a)


async def current_ip(db: AsyncSession, cfg: dict) -> tuple[str | None, str]:
    """(ip, waar het vandaan komt)."""
    if cfg.get("ip"):
        return cfg["ip"], "ingesteld"
    st = await db.get(AppState, "public_ip")
    ip = (st.value or {}).get("ip") if st else None
    return (ip, "publiek IP (Netwerk)") if ip else (None, "")


def _norm(d: dict | None, ip: str) -> dict:
    d = d or {}
    return {"ip": ip, "ports": sorted({int(p) for p in d.get("ports") or [] if str(p).isdigit()}),
            "vulns": sorted({str(v)[:40] for v in d.get("vulns") or []}),
            "tags": [str(t)[:40] for t in d.get("tags") or []][:20],
            "cpes": [str(c)[:120] for c in d.get("cpes") or []][:30],
            "hostnames": [str(h)[:200] for h in d.get("hostnames") or []][:30]}


async def lookup(db: AsyncSession, ip: str) -> dict:
    status, data = await secapi.fetch(db, DIENST, f"https://internetdb.shodan.io/{ip}", ok_status=(404,))
    if status == 404:
        return {**_norm(None, ip), "onbekend": True}
    if not isinstance(data, dict):
        raise secapi.ApiFout("onverwacht antwoord")
    return _norm(data, ip)


def changes(prev: dict | None, cur: dict) -> dict:
    """Wat er bij kwam of weg ging, alleen bij hetzelfde IP (een nieuw IP is een nieuwe nulmeting)."""
    if not prev or prev.get("ip") != cur.get("ip"):
        return {"poorten_nieuw": [], "poorten_dicht": [], "cves_nieuw": [], "cves_weg": []}
    return {"poorten_nieuw": sorted(set(cur["ports"]) - set(prev.get("ports") or [])),
            "poorten_dicht": sorted(set(prev.get("ports") or []) - set(cur["ports"])),
            "cves_nieuw": sorted(set(cur["vulns"]) - set(prev.get("vulns") or [])),
            "cves_weg": sorted(set(prev.get("vulns") or []) - set(cur["vulns"]))}


# Zoveel losse meldingen per soort per ronde; de rest staat in de laatste.
MAX_MELDINGEN = 5


def notify_changes(db: AsyncSession, ip: str, ch: dict) -> None:
    """Centraal meldingsysteem (8/12): elke open poort en elke CVE is een eigen probleem met een vaste ID (wan:poort:443,
    wan:cve:CVE-...), en "Opgelost" met dezelfde ID als Shodan hem niet meer ziet."""
    hint = "\nKijk in Beveiliging → Blootstelling WAN of dit de bedoeling is."
    for port in ch["poorten_nieuw"][:MAX_MELDINGEN]:
        notify(db, f"WAN: nieuwe open poort {port}", f"Shodan InternetDB ziet poort {port} open op {ip}." + hint,
               level="warn", source="beveiliging", key=f"wan:poort:{port}", data={"ports": [port]})
    for cve in ch["cves_nieuw"][:MAX_MELDINGEN]:
        notify(db, f"WAN: nieuwe CVE {cve}", f"Shodan InternetDB koppelt {cve} aan {ip}." + hint,
               level="warn", source="beveiliging", key=f"wan:cve:{cve}", data={"cves": [cve]})
    more = ch["poorten_nieuw"][MAX_MELDINGEN:] + ch["cves_nieuw"][MAX_MELDINGEN:]
    if more:
        notify(db, f"WAN: nog {len(more)} nieuwe poorten of CVE's", ", ".join(map(str, more[:30])) + hint,
               level="warn", source="beveiliging", key="wan:meer", data={"meer": more[:50]})
    for port in ch["poorten_dicht"]:
        notify(db, f"WAN: poort {port} is weer dicht", f"Shodan InternetDB ziet poort {port} niet meer open op {ip}.",
               level="ok", source="beveiliging", key=f"wan:poort:{port}", recovers="warn")
    for cve in ch.get("cves_weg") or []:
        notify(db, f"WAN: {cve} is weg", f"Shodan InternetDB koppelt {cve} niet meer aan {ip}.",
               level="ok", source="beveiliging", key=f"wan:cve:{cve}", recovers="warn")


async def run(db: AsyncSession, now: datetime | None = None, force: bool = False) -> dict | None:
    """Eén ronde: ophalen, vergelijken met de vorige keer, en melden wat nieuw is."""
    if not await plugins.enabled(db, PLUGIN):
        return None
    cfg = await secapi.load_cfg(db, PLUGIN, DEFAULT)
    old = await secapi.cached_value(db, NAME)
    ip, _ = await current_ip(db, cfg)
    if not force and not secapi.due(old, TTL, now) and (old.get("data") or {}).get("ip", ip) == ip:
        return old
    if not ip:
        st_value = await secapi.refresh(db, NAME, _no_ip, now)
        return st_value
    prev = old.get("data")
    value = await secapi.refresh(db, NAME, lambda: lookup(db, ip), now)
    if value.get("fout") or not value.get("data"):
        return value
    ch = changes(prev, value["data"])
    value["data"]["wijziging"] = ch
    if cfg.get("melden", True):
        notify_changes(db, ip, ch)
    return value


async def _no_ip():
    raise secapi.ApiFout("publiek IP nog onbekend: stel een WAN-IP in of wacht op Netwerk")


async def worker_round(db: AsyncSession) -> None:
    """Vanuit de worker (elk half uur nagekeken, één keer per dag opgehaald)."""
    await run(db)


async def _out(db: AsyncSession) -> dict:
    cfg = await secapi.load_cfg(db, PLUGIN, DEFAULT)
    ip, bron = await current_ip(db, cfg)
    v = secapi.view(await secapi.cached_value(db, NAME), TTL)
    data = v["data"] or None
    if data:
        data = {**data, "cves": [{"id": c, "url": nvd(c)} for c in data.get("vulns") or []]}
    return {**v, "data": data, "ip": ip, "ip_bron": bron, "instellingen": cfg}


@router.get("")
async def read(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    return await _out(db)


@router.post("/vernieuwen")
async def refresh_now(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    if not _gap.ok("wan"):
        raise HTTPException(429, "Net vernieuwd, probeer zo opnieuw")
    await run(db, force=True)
    await db.commit()
    return await _out(db)


class SettingsIn(BaseModel):
    ip: str = Field(default="", max_length=60)
    melden: bool = True


@router.put("/settings")
async def write_settings(data: SettingsIn, request: Request, sess: Session = Depends(current_session),
                         user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    ip = valid_ip(data.ip) if data.ip.strip() else ""
    old = await secapi.load_cfg(db, PLUGIN, DEFAULT)
    # Melden uitzetten, of een ander IP laten bekijken terwijl melden aan staat, legt de meldingen over je eigen
    # publieke IP stil: net als ntfy of een webhook uitzetten vraagt dat een recente 2FA. Vóór de wijziging.
    if old.get("melden") and not data.melden:
        await confirm_silence(db, request, sess, user, "WAN: meldingen uitgezet", "wan", ip=ip or "automatisch",
                              melden=False)
    elif old.get("melden") and ip != (old.get("ip") or ""):
        await confirm_silence(db, request, sess, user, f"WAN: bekijkt nu {ip or 'het automatische IP'}", "wan",
                              ip=ip or "automatisch", melden=data.melden)
    else:
        await audit(db, request, user, "wan", ip=ip or "automatisch", melden=data.melden)
    await secapi.save_cfg(db, PLUGIN, {"ip": ip, "melden": data.melden}, {})
    await db.commit()
    return await _out(db)


async def widget_rows(db: AsyncSession) -> list[dict]:
    if not await plugins.enabled(db, PLUGIN):
        return []
    v = secapi.view(await secapi.cached_value(db, NAME), TTL)
    d = v["data"]
    if not d:
        # Nog nooit opgehaald: geen regel (zoals een widget die niet ingesteld is); wel als het mislukte.
        return [{"t": "WAN", "s": v["fout"], "level": "warn", "w": "wan"}] if v["fout"] else []
    ports, cves = d.get("ports") or [], d.get("vulns") or []
    s = (f"{len(ports)} open poort{'en' if len(ports) != 1 else ''}" + (f" ({', '.join(map(str, ports[:6]))})" if ports else "")
         + (f", {len(cves)} CVE{'s' if len(cves) != 1 else ''}" if cves else ""))
    if v["verouderd"]:
        s += f" · verouderd ({secapi.ago(v['ts'])})"
    level = "warn" if cves or (d.get("wijziging") or {}).get("poorten_nieuw") or v["verouderd"] else "ok"
    return [{"t": "WAN " + d["ip"], "s": s, "level": level, "w": "wan"}]


secapi.WIDGET_ROWS[PLUGIN] = widget_rows
