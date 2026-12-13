"""Plugin Certificaten en domein (Jonas, 2026-12-08): welke certificaten er voor je domein uitgegeven zijn, volgens de
openbare Certificate Transparency-logs (crt.sh, zonder sleutel), en wanneer het domein verloopt (RDAP).

- crt.sh: GET https://crt.sh/?q=%.<domein>&output=json&exclude=expired. Traag (soms tientallen seconden): de worker
  vraagt het om de 6 uur, met een ruime time-out, en het venster leest uit de cache.
- Een geldig certificaat van een uitgever die niet in je lijst staat (standaard Let's Encrypt, Google Trust Services,
  Cloudflare, ZeroSSL en SSL.com), is een melding (bron beveiliging, rood): iemand kan een certificaat voor je domein
  gekregen hebben. Elk certificaat hoogstens één keer.
- De vervaldatum van het domein komt uit Gezondheid → Domeinen (RDAP via rdap.org, dagelijks, met meldingen 30, 7 en
  1 dag op voorhand). Staat het domein daar nog niet, dan zet deze plugin het erbij."""

from collections import Counter
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from .. import plugins, secapi, viewer
from ..db import ensure_state, get_db
from ..deps import audit, current_user, notify
from ..health import domains as dom
from ..health import scan
from ..models import AppState, User

router = APIRouter(prefix="/api/certdomein", tags=["certdomein"], dependencies=[plugins.guard("certdomein")])

PLUGIN = "certdomein"
TTL = 6 * 3600
DEFAULT = {"domeinen": [], "uitgevers": ["Let's Encrypt", "Google Trust Services", "Cloudflare", "ZeroSSL",
                                                     "SSL.com"], "melden": True}
MAX_NEW = 10


def issuer_org(issuer: str) -> str:
    """'C=US, O=Let's Encrypt, CN=R11' -> "Let's Encrypt" (anders de hele naam)."""
    for part in (issuer or "").split(","):
        k, _, v = part.strip().partition("=")
        if k.strip() == "O" and v.strip():
            return v.strip().strip('"')
    return (issuer or "onbekend").strip()[:120]


def known(org: str, uitgevers: list[str]) -> bool:
    o = org.lower()
    return any(u.strip().lower() in o for u in uitgevers if u.strip())


def summarize(rows: list, uitgevers: list[str]) -> dict:
    certs = {}
    names: set[str] = set()
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict) or r.get("id") is None:
            continue
        certs.setdefault(r["id"], r)  # dubbels (één regel per naam) samen
        for n in str(r.get("name_value") or "").splitlines():
            if n.strip():
                names.add(n.strip().lower())
    per: Counter = Counter()
    vreemd, items = [], []
    for c in certs.values():
        org = issuer_org(str(c.get("issuer_name") or ""))
        per[org] += 1
        item = {"id": c["id"], "naam": str(c.get("common_name") or "")[:200], "uitgever": org,
                "vanaf": str(c.get("not_before") or "")[:10], "tot": str(c.get("not_after") or "")[:10],
                "url": f"https://crt.sh/?id={c['id']}"}
        items.append(item)
        if not known(org, uitgevers):
            vreemd.append(item)
    items.sort(key=lambda x: x["vanaf"], reverse=True)
    return {"aantal": len(certs), "namen": sorted(names)[:500], "aantal_namen": len(names),
            "uitgevers": [{"naam": k, "n": v} for k, v in per.most_common()], "nieuwste": items[:15],
            "vreemd": sorted(vreemd, key=lambda x: x["vanaf"], reverse=True)[:50],
            "eerst_verloopt": min((x for x in items if x["tot"]), key=lambda x: x["tot"], default=None)}


async def collect(db: AsyncSession, domein: str, uitgevers: list[str]) -> dict:
    _, rows = await secapi.fetch(db, "crtsh", "https://crt.sh/",
                                 params={"q": f"%.{domein}", "output": "json", "exclude": "expired"}, timeout=60)
    return summarize(rows, uitgevers)


async def ensure_rdap(db: AsyncSession, domeinen: list[str]) -> None:
    """De domeinen ook in Gezondheid → Domeinen (vervaldatum via RDAP), als ze er nog niet staan."""
    cfg = await scan.settings(db)
    have = {d.get("name") for d in cfg.get("domains") or []}
    missing = [d for d in domeinen if d not in have]
    if missing:
        st = await ensure_state(db, scan.SETTINGS_KEY)
        st.value = {**(st.value or {}), "domains": [*(cfg.get("domains") or []), *({"name": d} for d in missing)]}


async def load(db: AsyncSession) -> dict:
    """Zonder ingestelde domeinen: het domein van de meeste https-tegels (niets vast in de code)."""
    from ..monitoring.buitencheck import default_suffixes

    cfg = await secapi.load_cfg(db, PLUGIN, DEFAULT)
    if not cfg["domeinen"]:
        cfg = {**cfg, "domeinen": await default_suffixes(db)}
    return cfg


async def run(db: AsyncSession, now: datetime | None = None, force: bool = False) -> None:
    if not await plugins.enabled(db, PLUGIN):
        return
    cfg = await load(db)
    for domein in cfg["domeinen"]:
        name = f"crt:{domein}"
        old = await secapi.cached_value(db, name)
        if not force and not secapi.due(old, TTL, now):
            continue
        value = await secapi.refresh(db, name, lambda d=domein: collect(db, d, cfg["uitgevers"]), now)
        data = value.get("data") or {}
        if value.get("fout") or not data:
            continue
        gemeld = set(old.get("gemeld") or [])
        new = [c for c in data["vreemd"] if c["id"] not in gemeld]
        value["gemeld"] = sorted(gemeld | {c["id"] for c in data["vreemd"]})[-2000:]
        # Centraal meldingsysteem (8/12): elke melding is een probleem met een vaste ID (certdomein:<domein>:<crt-id>),
        # en "Opgelost" met dezelfde ID als de uitgever bij de bekende kwam of de certificaten verlopen zijn.
        still = dict(old.get("open") or {})
        today = (now or secapi.now_utc()).date().isoformat()
        for key, certs in list(still.items()):
            if all(known(c["uitgever"], cfg["uitgevers"]) or (c["tot"] and c["tot"] < today) for c in certs):
                notify(db, f"Certificaat voor {certs[0]['naam'] or domein} is in orde"[:200],
                       "De uitgever staat nu bij de bekende uitgevers, of het certificaat is verlopen.", level="ok",
                       source="beveiliging", key=key, recovers="err")
                del still[key]
        if new and cfg.get("melden", True):
            c = new[0]
            key = f"certdomein:{domein}:{c['id']}"
            notify(db, f"Certificaat voor {c['naam'] or domein} van onbekende uitgever {c['uitgever']}"[:200],
                   "\n".join(f"{x['naam']} · {x['uitgever']} · geldig {x['vanaf']} tot {x['tot']} · {x['url']}"
                             for x in new[:MAX_NEW])
                   + "\nWas jij dit niet (of een dienst die je gebruikt), trek het dan in en kijk wie DNS of je server "
                     "kan wijzigen. Staat de uitgever wel goed, zet hem dan bij de bekende uitgevers.",
                   level="err", source="beveiliging", key=key)
            still[key] = [{"naam": x["naam"], "uitgever": x["uitgever"], "tot": x["tot"]} for x in new[:MAX_NEW]]
        value["open"] = dict(list(still.items())[-50:])

async def worker_round(db: AsyncSession) -> None:
    await run(db)


async def _out(db: AsyncSession) -> dict:
    cfg = await load(db)
    st = await db.get(AppState, dom.STATE_KEY)
    rdap = {d["name"]: d for d in ((st.value or {}).get("items") or [])} if st else {}
    out = []
    for domein in cfg["domeinen"]:
        v = secapi.view(await secapi.cached_value(db, f"crt:{domein}"), TTL)
        r = rdap.get(domein) or {}
        out.append({"domein": domein, **v, "rdap": {k: r.get(k) for k in ("expires", "days_left", "registrar",
                                                                          "nameservers", "source", "error")} if r else None})
    return {"domeinen": out, "instellingen": cfg}


@router.get("")
async def read(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    if viewer.is_viewer(user):
        raise HTTPException(403, viewer.DENIED)
    return await _out(db)


_gap = secapi.Gap(120)


@router.post("/vernieuwen")
async def refresh_now(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    if viewer.is_viewer(user):
        raise HTTPException(403, viewer.DENIED)
    if not _gap.ok(PLUGIN):
        raise HTTPException(429, "Net vernieuwd (crt.sh is traag), probeer zo opnieuw")
    await run(db, force=True)
    await db.commit()
    return await _out(db)


class SettingsIn(BaseModel):
    domeinen: list[str] = Field(default_factory=list, max_length=10)
    uitgevers: list[str] = Field(default_factory=list, max_length=30)
    melden: bool = True


@router.put("/settings")
async def write_settings(data: SettingsIn, request: Request, user: User = Depends(current_user),
                         db: AsyncSession = Depends(get_db)):
    if viewer.is_viewer(user):
        raise HTTPException(403, viewer.DENIED)
    domeinen = []
    for d in data.domeinen:
        c = dom.clean(d)
        if not c:
            raise HTTPException(422, f"Geen geldig domein: {d[:60]}")
        domeinen.append(c)
    domeinen = list(dict.fromkeys(domeinen))
    if not domeinen:
        raise HTTPException(422, "Geef minstens één domein")
    uitgevers = list(dict.fromkeys(u.strip()[:80] for u in data.uitgevers if u.strip()))
    await secapi.save_cfg(db, PLUGIN, {"domeinen": domeinen, "uitgevers": uitgevers, "melden": data.melden}, {})
    await ensure_rdap(db, domeinen)
    await audit(db, request, user, "certdomein", domeinen=", ".join(domeinen), uitgevers=", ".join(uitgevers)[:300])
    await db.commit()
    return await _out(db)


async def widget_rows(db: AsyncSession) -> list[dict]:
    if not await plugins.enabled(db, PLUGIN):
        return []
    out = await _out(db)
    rows = []
    for d in out["domeinen"]:
        data = d["data"]
        parts, level = [], "ok"
        if data:
            parts.append(f"{data['aantal']} geldige certificaten")
            if data["vreemd"]:
                parts.append(f"{len(data['vreemd'])} van een onbekende uitgever")
                level = "err"
        elif d["fout"]:
            parts.append(f"crt.sh: {d['fout']}")
            level = "warn"
        if d["verouderd"]:
            parts.append(f"verouderd ({secapi.ago(d['ts'])})")
            level = "warn" if level == "ok" else level
        r = d["rdap"]
        if r and r.get("days_left") is not None:
            parts.append(f"domein verloopt over {r['days_left']} dagen")
            if r["days_left"] <= 30 and level == "ok":
                level = "warn"
        if parts:
            rows.append({"t": d["domein"], "s": " · ".join(parts), "level": level, "w": "certdomein"})
    return rows


secapi.WIDGET_ROWS[PLUGIN] = widget_rows
