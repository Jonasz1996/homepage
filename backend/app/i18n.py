"""Meertaligheid van de backend (Jonas, 2026-12-16).

De teksten in de code blijven Nederlands (de brontaal). Per andere taal staat in app/vertalingen/<code>.json een catalogus
"Nederlandse tekst → vertaling"; teksten uit f-strings staan erin als sjabloon met {0}, {1}, ... (in de volgorde van
de f-string; een vertaling mag ze in een andere volgorde zetten), teksten voor .format() met hun eigen {naam}. De catalogus bijwerken: scripts/i18n_backend.py.

Welke taal:
- per verzoek de taal van de browser (de frontend stuurt X-Taal mee, dezelfde als die van de pagina), anders de
  standaardtaal van de installatie (Weergave → Taal, anders HOMEPAGE_TAAL, anders Engels);
- voor wat de worker naar buiten stuurt (ntfy, push, e-mail): de standaardtaal.

Waar het vertaald wordt:
- foutmeldingen (HTTPException) altijd, in main.py;
- JSON-antwoorden van de API (TaalJSONResponse): tekst die de backend zelf maakt (ook wat al in de database staat,
  zoals meldingen en de tijdlijn). Losse woorden en velden met eigen gegevens van de gebruiker (namen, notities,
  adressen) niet: zo wordt een tegel die "Opslag" heet geen "Storage" (en zo ook niet teruggeschreven);
- tr() waar een tekst buiten een verzoek vertrekt.
Een taal zonder catalogus valt terug op Engels, zoals de frontend."""

import contextvars
import json
import re
import time
from functools import lru_cache
from pathlib import Path

from fastapi.responses import JSONResponse

BRON = "nl"
FALLBACK = "en"
DIR = Path(__file__).with_name("vertalingen")

taal_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("taal", default=None)

# Waarden die de frontend als code vergelijkt: nooit vertalen (de frontend toont er zelf een vertaling voor).
NOOIT = frozenset({
    "ander netwerk", "zelfde netwerk", "zelfondertekend certificaat", "geen sleutel", "niet gemeten", "niet ingesteld",
    "nog niet gebruikt", "nog niet opgehaald", "toegangslijst in NPM", "niet bereikbaar", "bestaat al",
})
# Velden met gegevens van de gebruiker zelf: in JSON-antwoorden niet vertalen.
EIGEN = frozenset({
    "name", "naam", "notes", "notities", "url", "host", "hostname", "address", "adres", "ip", "user", "username",
    "gebruiker", "description", "beschrijving", "tags", "group", "groep", "page", "pagina", "command", "commando",
    "cmd", "path", "pad", "line", "lines", "regel", "message_raw", "raw", "value", "waarde", "config", "inhoud",
    "content", "script", "token", "key", "id", "icon", "icoon", "slug", "email", "markdown", "query", "filter",
    # Zelf getypte tekst die de frontend weer opslaat of publiek toont: de statuspagina (bericht, intro, uitleg per
    # storing, secties), de titel van Huisstijl, de alias van een cronjob, het patroon van een logregel, de
    # API-sjabloon, titels van pull requests en de SOC-stand van ClusterForge. Vertaald kwam die tekst bij het opslaan
    # in het Engels terug ("Plex: storing" werd "Plex: outage").
    "bericht", "intro", "uitleg", "sectie", "titel", "alias", "pattern", "template", "kritiek",
})
# Velden waarvan ook een object of lijst helemaal van de gebruiker is (de uitleg per storing: {sleutel: tekst}).
EIGEN_GEHEEL = frozenset({"uitleg"})
# Lange antwoorden met vooral logregels of meetpunten: niet doorlopen (daar staat geen tekst van de backend in).
OVERSLAAN = ("/api/logs", "/api/metrics", "/api/monitoring/history", "/api/bestanden", "/api/files")
# Sjablonen alleen proberen op tekst tot zo lang. Een sjabloon met meerdere (.*?) na elkaar probeert bij een tekst die
# net niet past alle combinaties: dat groeit met een macht van de lengte (1.000 tekens: seconden, 4.000: minuten) en
# houdt de event loop bezet. Tot 300 tekens is het slechtste geval enkele milliseconden. Langere tekst wordt nog wel
# per zin vertaald (elke zin apart, met dezelfde grens).
SJABLOON_MAX = 300
# Meldingen met tekst van buitenaf (een webhook, een syslog-regel): titel en inhoud niet vertalen. Die tekst komt niet
# van de backend, en wie ze stuurt, bepaalt anders hoeveel rekenwerk de vertaling kost.
EXTERNE_BRONNEN = frozenset({"webhook", "syslog"})


@lru_cache(maxsize=8)
def _catalogus(code: str) -> tuple[dict[str, str], dict[str, list]]:
    """(exacte teksten, sjablonen per eerste 4 tekens van hun vaste begin) voor een taal."""
    try:
        data = json.loads((DIR / f"{code}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    exact: dict[str, str] = {}
    sjablonen: dict[str, list] = {}
    for bron, vert in data.items():
        if bron.startswith("_") or not isinstance(vert, str) or not vert:
            continue
        if not re.search(r"(?<!\{)\{\w+\}(?!\})", bron):
            exact[bron.replace("{{", "{").replace("}}", "}")] = vert.replace("{{", "{").replace("}}", "}")
            continue
        delen = re.split(r"(?<!\{)\{(\w+)\}(?!\})", bron)
        vast = [d.replace("{{", "{").replace("}}", "}") for d in delen[0::2]]
        # Te weinig vaste tekst (bv. "{0} ({1})"): zou ook op gewone gegevens passen.
        if len(re.findall(r"[A-Za-zÀ-ÿ]", "".join(vast))) < 4:
            continue
        rx = ""
        for i in range(len(delen)):
            rx += re.escape(vast[i // 2]) if i % 2 == 0 else "(.*?)"
        nodig = max(vast, key=len)
        patroon = (re.compile(rx + r"\Z", re.S), list(delen[1::2]), vert, nodig)
        sjablonen.setdefault(vast[0][:4], []).append(patroon)
    return exact, sjablonen


def _vertaal(s: str, code: str, diepte: int = 0, delen: bool = True) -> str | None:
    """De vertaling van één tekst, of None als de catalogus ze niet kent."""
    exact, sjablonen = _catalogus(code)
    if s in exact:
        return exact[s]
    if diepte > 3:
        return None
    sleutels = dict.fromkeys((s[:4], s[:3], s[:2], s[:1], "")) if len(s) <= SJABLOON_MAX else ()
    for sleutel in sleutels:
        for rx, nummers, vert, nodig in sjablonen.get(sleutel, ()):
            if nodig not in s:
                continue
            m = rx.match(s)
            if not m:
                continue
            waarden = {n: (_vertaal(g, code, diepte + 1) or g) for n, g in zip(nummers, m.groups())}
            # {1|s}: meervoud in de vertaling ("dag{1}" met "en" → "day{1|s}"): de tekst als {1} niet leeg is.
            uit = re.sub(r"(?<!\{)\{(\w+)\|([^{}]*)\}", lambda x, w=waarden: x.group(2) if w.get(x.group(1)) else "",
                         vert)
            uit = re.sub(r"(?<!\{)\{(\w+)\}(?!\})", lambda x, w=waarden: w.get(x.group(1), x.group(0)), uit)
            return uit.replace("{{", "{").replace("}}", "}")
    # Samengestelde tekst (zinnen achter elkaar, regels, "a · b"): de stukken apart, elk met of zonder het
    # scheidingsteken ervoor of erachter (zo staan zinsdelen als "Laatste fout: {0}. " in de catalogus).
    stukken = re.split(r"((?<=[.;!?])[ ]+|\n+| · | — )", s) if delen else [s]
    if len(stukken) > 1:
        uit: list[str] = []
        raak = False
        i = 0
        while i < len(stukken):
            stuk = stukken[i]
            voor = stukken[i - 1] if i > 0 else ""
            na = stukken[i + 1] if i + 1 < len(stukken) else ""
            gekozen = None
            if stuk:
                for kandidaat, eet_voor, eet_na in ((stuk + na, False, True), (voor + stuk + na, True, True),
                                                     (voor + stuk, True, False), (stuk, False, False)):
                    if (eet_voor and not voor) or (eet_na and not na):
                        continue
                    v = _vertaal(kandidaat, code, diepte + 1, delen=kandidaat == stuk)
                    if v is not None:
                        gekozen = (v, eet_voor, eet_na)
                        break
            if gekozen:
                v, eet_voor, eet_na = gekozen
                if eet_voor and uit and uit[-1] == voor:
                    uit.pop()
                uit.append(v)
                raak = True
                if not eet_na and na:
                    uit.append(na)
            else:
                uit.append(stuk)
                if na:
                    uit.append(na)
            i += 2
        if raak:
            return "".join(uit)
    return None


def huidige() -> str:
    return taal_var.get() or standaard_cached()


def tr(s, taal: str | None = None):
    """De tekst in de taal van dit verzoek (of de gegeven taal). Iets anders dan een str komt ongewijzigd terug."""
    if not isinstance(s, str) or not s:
        return s
    code = taal or huidige()
    if code == BRON or s in NOOIT:
        return s
    return _tr(s, code) if len(s) < 2000 else _tr.__wrapped__(s, code)


@lru_cache(maxsize=20000)
def _tr(s: str, code: str) -> str:
    """Met een geheugen: het dashboard vraagt elke paar seconden dezelfde teksten op."""
    for c in dict.fromkeys((code, FALLBACK)):
        v = _vertaal(s, c)
        if v is not None:
            return v
    return s


def tr_melding(s, bron: str | None, taal: str | None = None):
    """tr() voor de titel of inhoud van een melding: tekst van buitenaf (EXTERNE_BRONNEN) blijft zoals ze is."""
    return s if bron in EXTERNE_BRONNEN else tr(s, taal)


def tr_diep(obj, taal: str | None = None, *, alles: bool = False):
    """Een JSON-structuur met alle tekst van de backend vertaald. Zonder alles: geen losse woorden en geen EIGEN-velden."""
    code = taal or huidige()
    if code == BRON:
        return obj

    def walk(o, veld=None):
        if veld in EIGEN_GEHEEL and not alles:
            return o
        if isinstance(o, str):
            if veld in EIGEN and not alles:
                return o
            if not alles and (" " not in o.strip() or len(o) > 4000):
                return o
            return tr(o, code)
        if isinstance(o, dict):
            if o.get("source") in EXTERNE_BRONNEN:
                return {k: v if k in ("title", "body") else walk(v, k if isinstance(k, str) else None)
                        for k, v in o.items()}
            return {k: walk(v, k if isinstance(k, str) else None) for k, v in o.items()}
        if isinstance(o, (list, tuple)):
            return [walk(v, veld) for v in o]
        return o

    return walk(obj)


class TaalJSONResponse(JSONResponse):
    """Het standaardantwoord van de API: de tekst van de backend in de taal van het verzoek."""

    def render(self, content) -> bytes:
        if huidige() != BRON and not _overslaan.get():
            content = tr_diep(content)
        return super().render(content)


_overslaan: contextvars.ContextVar[bool] = contextvars.ContextVar("i18n_overslaan", default=False)

# De standaardtaal van de installatie, hoogstens een minuut oud (Weergave → Taal zet ze meteen, zie routers/taal.py).
_std: dict = {"code": None, "ts": 0.0}


def standaard_cached() -> str:
    if _std["code"]:
        return _std["code"]
    from .config import get_settings

    return (get_settings().taal or FALLBACK).strip().lower() or FALLBACK


def zet_standaard(code: str) -> None:
    _std.update(code=code, ts=time.monotonic())


async def standaard_taal(db=None) -> str:
    """De standaardtaal van de installatie (voor de worker en voor verzoeken zonder X-Taal)."""
    if _std["code"] and time.monotonic() - _std["ts"] < 60:
        return _std["code"]
    try:
        from .db import get_maker
        from .models import AppState
        from .routers import taal as taal_router

        if db is not None:
            st = await db.get(AppState, taal_router.STATE_KEY)
        else:
            async with get_maker()() as s:
                st = await s.get(AppState, taal_router.STATE_KEY)
        zet_standaard(taal_router.standaard((st.value or {}) if st else {}))
    except Exception:  # noqa: BLE001 - database nog niet klaar: de instelling uit de omgeving
        _std["ts"] = time.monotonic()
        return standaard_cached()
    return _std["code"]


def geldig(code: str | None) -> str | None:
    from .routers.taal import talen

    code = (code or "").strip().lower()[:10]
    return code if code in talen() else None


class TaalMiddleware:
    """Zet de taal van elk verzoek (X-Taal, anders ?taal=, anders de standaardtaal)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        code = None
        for k, v in scope.get("headers") or ():
            if k == b"x-taal":
                code = geldig(v.decode("latin-1"))
                break
        if not code:
            q = (scope.get("query_string") or b"").decode("latin-1")
            m = re.search(r"(?:^|&)taal=([a-z]{2,3})(?:&|$)", q)
            code = geldig(m.group(1)) if m else None
        if not code:
            code = await standaard_taal()
        t1 = taal_var.set(code)
        t2 = _overslaan.set(scope.get("path", "").startswith(OVERSLAAN))
        try:
            await self.app(scope, receive, send)
        finally:
            taal_var.reset(t1)
            _overslaan.reset(t2)
