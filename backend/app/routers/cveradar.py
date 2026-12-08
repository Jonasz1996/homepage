"""Plugin CVE-radar (Jonas, 2026-12-08): lekken die nu actief misbruikt worden, voor de merken die je gebruikt.

- CISA KEV (Known Exploited Vulnerabilities, JSON, zonder sleutel), twee keer per dag door de worker.
- EPSS van FIRST (kans op misbruik in de komende 30 dagen) voor de CVE's die bij je merken passen, in één oproep.
- Filter op merken die je zelf instelt (leverancier of product bevat de naam, hoofdletters maakt niet uit).
- Een nieuw KEV-lek voor je merken is een melding (bron beveiliging, oranje; ook via ntfy). De eerste keer is een
  nulmeting zonder meldingen.
- Elke CVE linkt naar NVD. Faalt CISA of FIRST, dan blijft de laatste lijst staan, met "verouderd"."""

from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from .. import plugins, secapi
from ..db import get_db
from ..deps import audit, current_user, notify
from ..models import User

router = APIRouter(prefix="/api/cveradar", tags=["cveradar"], dependencies=[plugins.guard("cveradar")])

PLUGIN = "cveradar"
NAME = "cveradar"
TTL = 12 * 3600
KEV_URL = "https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json"
EPSS_URL = "https://api.first.org/data/v1/epss"
DEFAULT = {"merken": ["Linux", "Debian", "OpenSSH", "nginx", "Docker", "PostgreSQL", "Proxmox", "Synology", "Zabbix",
                      "Home Assistant", "Nextcloud", "OPNsense", "Grafana", "Cloudflare"], "melden": True}
MAX_KEEP = 300          # zoveel passende lekken bewaren (de nieuwste)
EPSS_BATCH = 100
_gap = secapi.Gap(60)


def nvd(cve: str) -> str:
    return f"https://nvd.nist.gov/vuln/detail/{cve}"


def matches(v: dict, merken: list[str]) -> str | None:
    hay = f"{v.get('vendorProject') or ''} {v.get('product') or ''}".lower()
    for m in merken:
        if m.strip() and m.strip().lower() in hay:
            return m.strip()
    return None


def pick(kev: dict, merken: list[str]) -> tuple[list[dict], int]:
    rows = []
    vulns = kev.get("vulnerabilities") or []
    for v in vulns:
        if not isinstance(v, dict) or not str(v.get("cveID", "")).startswith("CVE-"):
            continue
        m = matches(v, merken)
        if not m:
            continue
        rows.append({"cve": v["cveID"][:30], "merk": m, "leverancier": str(v.get("vendorProject") or "")[:80],
                     "product": str(v.get("product") or "")[:80], "naam": str(v.get("vulnerabilityName") or "")[:200],
                     "toegevoegd": str(v.get("dateAdded") or "")[:10], "deadline": str(v.get("dueDate") or "")[:10],
                     "uitleg": str(v.get("shortDescription") or "")[:600], "actie": str(v.get("requiredAction") or "")[:300],
                     "ransomware": str(v.get("knownRansomwareCampaignUse") or "").lower() == "known"})
    rows.sort(key=lambda r: (r["toegevoegd"], r["cve"]), reverse=True)
    return rows[:MAX_KEEP], len(vulns)


async def epss(db: AsyncSession, cves: list[str]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for i in range(0, len(cves), EPSS_BATCH):
        part = cves[i:i + EPSS_BATCH]
        _, d = await secapi.fetch(db, "first-epss", EPSS_URL, params={"cve": ",".join(part)})
        for x in (d or {}).get("data") or []:
            try:
                out[x["cve"]] = {"epss": round(float(x["epss"]), 4), "percentiel": round(float(x["percentile"]), 3)}
            except (KeyError, TypeError, ValueError):
                continue
    return out


async def collect(db: AsyncSession, cfg: dict) -> dict:
    _, kev = await secapi.fetch(db, "cisa-kev", KEV_URL, timeout=30)
    if not isinstance(kev, dict):
        raise secapi.ApiFout("onverwacht antwoord van CISA")
    rows, total = pick(kev, cfg.get("merken") or [])
    scores: dict[str, dict] = {}
    try:
        scores = await epss(db, [r["cve"] for r in rows])
    except secapi.ApiFout as e:
        epss_fout = str(e)
    else:
        epss_fout = None
    for r in rows:
        r.update(scores.get(r["cve"]) or {})
    return {"rijen": rows, "totaal": total, "catalogus": str(kev.get("catalogVersion") or "")[:40],
            "uitgebracht": str(kev.get("dateReleased") or "")[:30], "epss_fout": epss_fout,
            "merken": list(cfg.get("merken") or [])}


async def run(db: AsyncSession, now: datetime | None = None, force: bool = False) -> dict | None:
    if not await plugins.enabled(db, PLUGIN):
        return None
    cfg = await secapi.load_cfg(db, PLUGIN, DEFAULT)
    old = await secapi.cached_value(db, NAME)
    if not force and not secapi.due(old, TTL, now):
        return old
    prev = old.get("data") or {}
    baseline = not prev or bool(old.get("nulmeting"))
    value = await secapi.refresh(db, NAME, lambda: collect(db, cfg), now)
    data = value.get("data") or {}
    if value.get("fout") or not data:
        return value
    seen = set(prev.get("gezien") or [r["cve"] for r in prev.get("rijen") or []])
    new = [r for r in data["rijen"] if r["cve"] not in seen]
    # Gezien: alles wat ooit paste (ook als het later uit de bewaarde lijst valt), zodat er niets twee keer gemeld wordt.
    data["gezien"] = sorted(seen | {r["cve"] for r in data["rijen"]})[-5000:]
    value["nulmeting"] = False
    data["nieuw"] = [] if baseline else [r["cve"] for r in new]
    if not baseline and new and cfg.get("melden", True):
        first = new[0]
        title = (f"CVE-radar: {first['cve']} in {first['leverancier']} {first['product']} actief misbruikt"
                 if len(new) == 1 else f"CVE-radar: {len(new)} nieuwe actief misbruikte lekken")
        body = "\n".join(f"{r['cve']} ({r['leverancier']} {r['product']}): {r['naam']}"
                         + (" · ransomware" if r["ransomware"] else "") for r in new[:10])
        notify(db, title[:200], body + "\nBekijk Beveiliging → CVE-radar (CISA KEV).", level="warn",
               source="beveiliging",
               # Vaste probleem-ID per nieuw lek (of per groep): een volgend lek is een nieuw probleem, niet een herhaling.
               key=f"cveradar:{first['cve']}" + (f"+{len(new) - 1}" if len(new) > 1 else ""), data={"cves": [r["cve"] for r in new[:50]]})
    return value


async def worker_round(db: AsyncSession) -> None:
    await run(db)


async def _out(db: AsyncSession) -> dict:
    cfg = await secapi.load_cfg(db, PLUGIN, DEFAULT)
    v = secapi.view(await secapi.cached_value(db, NAME), TTL)
    data = v["data"]
    if data:
        data = {k: x for k, x in data.items() if k != "gezien"}
        data["rijen"] = [{**r, "url": nvd(r["cve"])} for r in data.get("rijen") or []]
    return {**v, "data": data, "instellingen": cfg}


@router.get("")
async def read(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    return await _out(db)


@router.post("/vernieuwen")
async def refresh_now(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    if not _gap.ok(PLUGIN):
        raise HTTPException(429, "Net vernieuwd, probeer zo opnieuw")
    await run(db, force=True)
    await db.commit()
    return await _out(db)


class SettingsIn(BaseModel):
    merken: list[str] = Field(default_factory=list, max_length=60)
    melden: bool = True


@router.put("/settings")
async def write_settings(data: SettingsIn, request: Request, user: User = Depends(current_user),
                         db: AsyncSession = Depends(get_db)):
    merken = list(dict.fromkeys(m.strip()[:60] for m in data.merken if m.strip() and len(m.strip()) >= 2))
    if not merken:
        raise HTTPException(422, "Geef minstens één merk (bv. Proxmox)")
    await secapi.save_cfg(db, PLUGIN, {"merken": merken, "melden": data.melden}, {})
    await audit(db, request, user, "cveradar", merken=", ".join(merken)[:300], melden=data.melden)
    # Andere merken: de volgende ronde meteen, zonder meldingen voor wat er nu bij komt (nulmeting voor die merken).
    st = await secapi.cached_value(db, NAME)
    if st:
        from ..db import ensure_state
        row = await ensure_state(db, secapi.cache_key(NAME))
        row.value = {**st, "poging": None, "ts": None, "nulmeting": True}
    await db.commit()
    return await _out(db)


def recent(rows: list[dict], days: int, today: date | None = None) -> list[dict]:
    today = today or secapi.now_utc().date()
    limit = (today - timedelta(days=days)).isoformat()
    return [r for r in rows if r.get("toegevoegd", "") >= limit]


async def widget_rows(db: AsyncSession) -> list[dict]:
    if not await plugins.enabled(db, PLUGIN):
        return []
    v = secapi.view(await secapi.cached_value(db, NAME), TTL)
    d = v["data"]
    if not d:
        return [{"t": "CVE-radar", "s": v["fout"], "level": "warn", "w": "cveradar"}] if v["fout"] else []
    last30 = recent(d.get("rijen") or [], 30)
    s = f"{len(last30)} actief misbruikt in 30 dagen voor je merken" if last30 else "niets nieuws in 30 dagen voor je merken"
    if v["verouderd"]:
        s += f" · verouderd ({secapi.ago(v['ts'])})"
    return [{"t": "CVE-radar", "s": s, "level": "warn" if recent(last30, 7) or v["verouderd"] else "ok", "w": "cveradar"}]


secapi.WIDGET_ROWS[PLUGIN] = widget_rows
