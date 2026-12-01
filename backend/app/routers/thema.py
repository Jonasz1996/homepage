"""Thema uit cssthema: het dashboard neemt de kleuren, randen, vormen en het lettertype over van een thema dat cssthema
publiceert (bv. https://css.jbogaert.be/host/homepage.jbogaert.be.css of /alg-var-nord.css), zodat het dezelfde stijl
heeft als de andere apps.

Alleen de tokens: de --alg-*-variabelen uit de :root-blokken. De regels zelf (formulieren, tabellen, frameworks) laadt
het dashboard niet: die zijn voor andere apps geschreven en zouden de tegels en vensters breken. De browser zet de
tokens om naar de eigen variabelen (frontend/src/lib/thema.js).

De container haalt het bestand op (werkt ook met een adres op het LAN, en de browser hoeft cssthema niet te kunnen
bereiken) en bewaart de tokens in app_state 'thema'. Elk uur haalt hij ze opnieuw, zodat een nieuwe versie in cssthema
vanzelf doorkomt. Lukt dat niet, dan blijven de laatste tokens staan."""

import re
from datetime import datetime, timedelta, timezone

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from .. import outside
from ..db import ensure_state, get_db
from ..deps import audit, current_user
from ..models import AppState, User
from .weergave import _check_url

router = APIRouter(prefix="/api/thema", tags=["weergave"])

STATE_KEY = "thema"
DEFAULT = {"aan": False, "adres": "", "tokens": {}, "opgehaald": None, "fout": None}
MAX_CSS = 2_000_000          # algemeen.css is ca. 470 KB; een host-bundel meestal 50 tot 250 KB
MAX_TOKENS = 300
MAX_VALUE = 400
VERS = timedelta(hours=1)

_COMMENT = re.compile(r"/\*.*?\*/", re.S)
_NAME = re.compile(r"^--alg-[a-z0-9-]{1,60}$")
# Een waarde mag niets laden of uitvoeren en niet uit haar declaratie ontsnappen: geen url(), image-set, @import,
# expression(), escapes of haakjes van een blok. Kleuren, gradiënten, schaduwen, maten en lettertypes blijven over.
_BAD = re.compile(r"url\s*\(|image(-set)?\s*\(|expression|javascript:|@import|[\\{}<>;]", re.I)


def tokens(css: str) -> dict[str, str]:
    """De --alg-*-variabelen uit de :root-blokken op het hoogste niveau (niet in @media of @supports), in volgorde: een
    latere waarde wint, zoals in de browser (een kleurvariant laadt als laatste)."""
    css = _COMMENT.sub("", css)
    out: dict[str, str] = {}
    depth = 0
    i = 0
    start = 0
    n = len(css)
    while i < n:
        c = css[i]
        if c == "{":
            if depth == 0:
                selector = css[start:i].strip()
                end = css.find("}", i)
                body_end = end if end != -1 else n
                if not selector.startswith("@") and "{" not in css[i + 1:body_end]:
                    if any(s.strip() in (":root", "html") for s in selector.split(",")):
                        _decls(css[i + 1:body_end], out)
                    i = body_end + 1
                    start = i
                    continue
            depth += 1
        elif c == "}":
            depth = max(0, depth - 1)
            if depth == 0:
                start = i + 1
        elif c == ";" and depth == 0:
            start = i + 1      # @charset "utf-8"; en @import ...; op het hoogste niveau
        i += 1
    return out


def _decls(body: str, out: dict[str, str]) -> None:
    for part in body.split(";"):
        name, sep, value = part.partition(":")
        name, value = name.strip(), value.strip()
        if not sep or not _NAME.match(name):
            continue
        value = re.sub(r"\s*!important\s*$", "", value, flags=re.I).strip()
        if not value or len(value) > MAX_VALUE or _BAD.search(value):
            continue
        if name not in out and len(out) >= MAX_TOKENS:
            continue
        out.pop(name, None)
        out[name] = value


async def fetch(url: str) -> dict[str, str]:
    try:
        # verify=False: cssthema draait vaak op een LAN-adres met een eigen certificaat. Er blijven alleen --alg-*-tokens
        # over (zie parse), dus een vervalst antwoord kan hoogstens kleuren veranderen.
        async with httpx.AsyncClient(timeout=10, follow_redirects=True, verify=False,  # noqa: S501
                                     headers={"User-Agent": "homepage-dashboard", "Accept": "text/css,*/*;q=0.1"}) as client:
            async with client.stream("GET", url) as r:
                if r.status_code >= 400:
                    raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"cssthema antwoordde met fout {r.status_code}")
                body = bytearray()
                async for chunk in r.aiter_bytes():
                    body += chunk
                    if len(body) > MAX_CSS:
                        raise HTTPException(413, "Te groot voor een thema (meer dan 2 MB)")
                ctype = r.headers.get("content-type", "")
    except httpx.HTTPError as e:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Ophalen lukte niet: {type(e).__name__}") from None
    if "html" in ctype:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY,
                            "Dat adres gaf een webpagina, geen CSS (een login van NPM of Authentik ervoor?)")
    found = tokens(body.decode("utf-8", "replace"))
    if not found:
        raise HTTPException(422,
                            "Geen --alg-*-kleuren in dat bestand: kies een thema van cssthema (alg-kern, een "
                            "kleurvariant zoals alg-var-nord, of /host/<naam>.css)")
    return found


class Instellingen(BaseModel):
    aan: bool
    adres: str = Field(default="", max_length=500)


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def _settings(db: AsyncSession) -> dict:
    st = await db.get(AppState, STATE_KEY)
    return {**DEFAULT, **((st.value or {}) if st else {})}


def _public(cfg: dict) -> dict:
    return {k: cfg.get(k) for k in DEFAULT}


async def _refresh(db: AsyncSession, cfg: dict) -> dict:
    """Opnieuw ophalen; mislukt het, dan de oude tokens houden met de fout erbij."""
    try:
        cfg = {**cfg, "tokens": await fetch(cfg["adres"]), "fout": None}
    except HTTPException as e:
        cfg = {**cfg, "fout": e.detail}
    cfg["opgehaald"] = _now().isoformat()
    st = await ensure_state(db, STATE_KEY)
    st.value = cfg
    await db.commit()
    return cfg


@router.get("")
async def get_theme(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    cfg = await _settings(db)
    if cfg["aan"] and cfg["adres"]:
        last = cfg.get("opgehaald")
        if not last or _now() - datetime.fromisoformat(last) > VERS:
            cfg = await _refresh(db, cfg)
    return _public(cfg)


# Een nieuw adres laat de container iets ophalen: van buitenaf hoort dat bij "acties" (zoals de achtergrond).
@router.put("", dependencies=[outside.guard("acties")])
async def put_theme(data: Instellingen, request: Request, user: User = Depends(current_user),
                    db: AsyncSession = Depends(get_db)):
    cfg = await _settings(db)
    adres = data.adres.strip()
    if data.aan and not adres:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Vul het adres van het thema in")
    if adres:
        adres = _check_url(adres)
    if data.aan:
        # Eerst ophalen: een adres dat niets geeft, wordt niet bewaard (en het dashboard verandert niet).
        cfg = {**cfg, "aan": True, "adres": adres, "tokens": await fetch(adres), "fout": None,
               "opgehaald": _now().isoformat()}
    else:
        cfg = {**cfg, "aan": False, "adres": adres}
    st = await ensure_state(db, STATE_KEY)
    st.value = cfg
    await audit(db, request, user, "thema", aan=cfg["aan"], adres=adres)
    await db.commit()
    return _public(cfg)


@router.post("/vernieuwen", dependencies=[outside.guard("acties")])
async def refresh(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    cfg = await _settings(db)
    if not cfg["adres"]:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Nog geen adres")
    return _public(await _refresh(db, cfg))
