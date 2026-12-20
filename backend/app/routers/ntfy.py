"""Instellingen → Meldingen (ntfy): de eigen, functionele problemen van de homepage naar het topic homepage, met een
vaste probleem-ID en een "Opgelost" (centraal meldingsysteem, 2026-12-08; zie monitoring/ntfy.py). Infra (diensten
up/down en zo) meldt ClusterForge, niet de homepage. Het dagoverzicht is optioneel en staat standaard uit.

Het token komt nooit terug naar de browser (alleen of er een is).

Plugin "ntfy" (2026-12-08): staat de plugin uit, dan geven deze routes 404 en stuurt de worker niets. Zet ClusterForge
NTFY_URL/NTFY_TOKEN/NTFY_TOPIC, dan gaan die voor: server, topic en token zijn dan niet te wijzigen in het venster."""

from datetime import datetime, timedelta, timezone
from typing import Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import plugins
from ..db import get_db
from ..deps import audit, confirm_silence, current_session, current_user
from ..models import Notification, Session, User
from ..monitoring import ntfy
from ..security import encrypt
from .oidc import _base_url

router = APIRouter(prefix="/api/ntfy", tags=["ntfy"], dependencies=[plugins.guard("ntfy")])

# Wat de browser mag zien: geen token, geen cursors.
PUBLIC = ("aan", "url", "topic", "uur", "niveau", "rustig", "beveiliging", "link", "nacht_van", "nacht_tot", "min_prio",
          "dagoverzicht", "bron",
          "laatst_ok", "laatste_fout",
          "laatste_fout_op", "laatste_dag_ok")


def make_client() -> httpx.AsyncClient:
    """Voor de knoppen (tests vervangen dit door een nep-ntfy)."""
    return httpx.AsyncClient(timeout=ntfy.TIMEOUT)


class InstellingenIn(BaseModel):
    aan: bool = False
    url: str = Field(default=ntfy.DEFAULT_URL, max_length=300)
    topic: str = Field(default=ntfy.DEFAULT_TOPIC, max_length=64)
    # None: het bewaarde token blijft; "": het token wissen.
    token: str | None = Field(default=None, max_length=300)
    uur: int = Field(default=8, ge=0, le=23)
    niveau: Literal["info", "warn", "err"] = "warn"
    rustig: bool = False
    beveiliging: bool = True
    link: str = Field(default="", max_length=300)
    # Ronde 26 nr. 1: nachtrust (uur van, uur tot); allebei leeg = geen.
    nacht_van: int | None = Field(default=None, ge=0, le=23)
    nacht_tot: int | None = Field(default=None, ge=0, le=23)
    # Naar ntfy vanaf deze prioriteit (2 ook info, 3 vanaf waarschuwing, 4 alleen rood); de rest blijft in 🔔.
    min_prio: int = Field(default=3, ge=2, le=4)
    # Het dagoverzicht van de eigen problemen (standaard uit: open problemen staan al in ntfy).
    dagoverzicht: bool = False


async def _out(db: AsyncSession) -> dict:
    st = await ntfy.state(db)
    cfg = ntfy.settings(st.value)
    local = datetime.now(timezone.utc).astimezone(ntfy.TZ)
    return {**{k: cfg.get(k) for k in PUBLIC}, "token": bool(cfg.get("token") or cfg.get("_token")),
            "oude_server": bool(ntfy.OLD_URL) and cfg.get("url", "").rstrip("/") == ntfy.OLD_URL,
            "bronnen": [{"bron": k, "uitleg": v} for k, v in ntfy.FUNCTIONEEL.items()],
            "open": ntfy.open_problems(st.value)[:50],
            "volgende": None if not cfg.get("aan") or not cfg.get("dagoverzicht") else
            ("morgen" if cfg.get("laatste_dag") == local.date().isoformat() else "vandaag") + f" om {cfg['uur']}:00"}


@router.get("")
async def get_settings(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    out = await _out(db)
    await db.commit()
    return out


def _minder_bereik(old: dict, new: dict, token_gewijzigd: bool) -> str | None:
    """Wat aan deze wijziging meldingen minder ver laat reiken, of None. ntfy uitzetten, een andere server of topic
    (of token), een hogere drempel, beveiligingsmeldingen uit of een andere nachtrust: dat zou iemand met een gestolen
    sessie als eerste doen, dus net als een webhook uitzetten vraagt het een recente 2FA (confirm_silence)."""
    if not old.get("aan"):
        return None
    if not new.get("aan"):
        return "ntfy uitgezet"
    if (new.get("url"), new.get("topic")) != (old.get("url"), old.get("topic")) or token_gewijzigd:
        return f"ntfy stuurt nu naar {new.get('url')}/{new.get('topic')}"
    if int(new.get("min_prio") or 3) > int(old.get("min_prio") or 3):
        return f"ntfy pas vanaf prioriteit {new.get('min_prio')}"
    if old.get("beveiliging") and not new.get("beveiliging"):
        return "ntfy: beveiligingsmeldingen uitgezet"
    if new.get("nacht_van") is not None and (new.get("nacht_van"), new.get("nacht_tot")) != (old.get("nacht_van"),
                                                                                             old.get("nacht_tot")):
        return f"ntfy: nachtrust van {new['nacht_van']}:00 tot {new['nacht_tot']}:00"
    return None


@router.put("")
async def put_settings(data: InstellingenIn, request: Request, sess: Session = Depends(current_session),
                       user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    env = ntfy.from_env()
    st = await ntfy.state(db)
    if env:
        # Server, topic en token komen van ClusterForge: wat in het venster stond, blijft bewaard maar telt niet.
        data.url, data.topic, data.token = st.value.get("url") or ntfy.DEFAULT_URL, st.value.get("topic") or "", None
    url = data.url.strip().rstrip("/")
    topic = data.topic.strip()
    link = data.link.strip().rstrip("/")
    # Leeg mag zolang ntfy uit staat of ClusterForge de server levert (geen vaste server in de code).
    if (url or (data.aan and not env)) and not ntfy.url_ok(url):
        raise HTTPException(422, "De server moet een http(s)-adres zijn, bv. http://ntfy.example.com")
    if topic and not ntfy.TOPIC_RE.match(topic):
        raise HTTPException(422, "Een topic is 1 tot 64 letters, cijfers, - of _")
    if data.aan and not topic and not env:
        raise HTTPException(422, "Vul eerst een topic in")
    if link and not ntfy.url_ok(link):
        raise HTTPException(422, "De link moet een http(s)-adres zijn")
    if (data.nacht_van is None) != (data.nacht_tot is None) or (data.nacht_van is not None
                                                                 and data.nacht_van == data.nacht_tot):
        raise HTTPException(422, "Nachtrust: geef een beginuur en een ander einduur (of laat allebei leeg)")
    old = ntfy.settings(st.value)
    value = {**st.value, "nacht_van": data.nacht_van, "nacht_tot": data.nacht_tot, "url": url, "topic": topic,
             "uur": data.uur, "niveau": data.niveau, "rustig": data.rustig, "beveiliging": data.beveiliging,
             "link": link, "min_prio": data.min_prio, "dagoverzicht": data.dagoverzicht, "link_auto": _base_url(request).rstrip("/")}
    if env:
        value["env_uit"] = not data.aan
    else:
        value["aan"] = data.aan
    if data.token is not None:
        value["token"] = encrypt(data.token.strip()) if data.token.strip() else None
    detail = {"aan": data.aan, "server": env["url"] if env else url, "topic": env["topic"] if env else topic,
              "uur": data.uur, "min_prio": data.min_prio, "dagoverzicht": data.dagoverzicht,
              "token": "gewijzigd" if data.token is not None else "ongewijzigd"}
    # Vóór de wijziging: zonder recente 2FA verandert er niets.
    if why := _minder_bereik(old, ntfy.settings(value), data.token is not None and not env):
        await confirm_silence(db, request, sess, user, why, "ntfy", **detail)
    else:
        await audit(db, request, user, "ntfy", **detail)
    now = datetime.now(timezone.utc)
    if data.aan and not old.get("aan"):
        value = await ntfy.start_cursors(db, value, now)
    elif data.dagoverzicht and not old.get("dagoverzicht"):
        # Het dagoverzicht aanzetten: vanaf nu, niet alles wat er gebeurde terwijl het uit stond.
        fresh = await ntfy.start_cursors(db, {"uur": data.uur}, now)
        value.update({k: fresh[k] for k in ("cursor_dag", "dag_sinds", "dag_opnieuw", "dag_pogingen")},
                     laatste_dag=fresh.get("laatste_dag"))
    elif data.uur != old.get("uur") and data.aan:
        # Een ander uur: vandaag niet nog eens als het nieuwe uur al voorbij is en er vandaag al een kwam.
        local = now.astimezone(ntfy.TZ)
        if old.get("laatste_dag") != local.date().isoformat() and local.hour >= data.uur:
            value["laatste_dag"] = local.date().isoformat()
    st.value = value
    await db.commit()
    return await _out(db)


@router.post("/test")
async def send_test(request: Request, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    st = await ntfy.state(db)
    st.value = {**st.value, "link_auto": _base_url(request).rstrip("/")}
    cfg = ntfy.settings(st.value)
    async with make_client() as client:
        error = await ntfy.publish(client, cfg, "Homepage: testmelding",
                                   "Als je dit ziet, komen de eigen meldingen van de homepage (beveiliging, "
                                   "API-sleutels, tokens) hier aan. Diensten die plat liggen meldt ClusterForge.",
                                   priority=2, tags=["test_tube", "homepage"], click=ntfy._click(cfg))
    now = datetime.now(timezone.utc).isoformat()
    st.value = {**st.value, **({"laatste_fout": error, "laatste_fout_op": now} if error
                               else {"laatst_ok": now, "laatste_fout": None})}
    await db.commit()
    if error:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, error)
    return {"ok": True}


@router.post("/voorbeeld")
async def send_preview(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    """Het dagoverzicht van de voorbije 24 uur nu sturen, als voorbeeld. Verandert niets aan het echte overzicht."""
    st = await ntfy.state(db)
    cfg = ntfy.settings(st.value)
    since = datetime.now(timezone.utc) - timedelta(hours=24)
    first = (await db.execute(select(Notification.id).where(Notification.ts >= since)
                              .order_by(Notification.id).limit(1))).scalar()
    after = (first - 1) if first else (await db.execute(select(func.coalesce(func.max(Notification.id), 0)))).scalar_one()
    title, message, prio, tags = await ntfy.build_digest(db, cfg, after, None, since)
    async with make_client() as client:
        error = await ntfy.publish(client, cfg, f"{title} (voorbeeld)", message, priority=min(prio, 3), tags=tags,
                                   click=ntfy._click(cfg))
    if error:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, error)
    return {"ok": True, "titel": title, "tekst": message}
