"""Plugin Zoeken (Jonas, 2026-12-07): op het web zoeken via de homepage zelf, zoals Whoogle, maar met meerdere bronnen.

Google weigert sinds 2025 zoekopdrachten zonder JavaScript (daardoor breekt Whoogle vaak). Daarom vraagt de homepage
tegelijk aan:
- DuckDuckGo (de HTML-versie, zonder sleutel);
- Brave Search (API met een gratis sleutel die je zelf invult; versleuteld bewaard, komt nooit terug naar de browser);
- je eigen SearXNG (met format=json aan);
- Google (optioneel, zolang het werkt);
- Bing en Mojeek (zonder sleutel).
DuckDuckGo stuurt een server soms een controle (HTTP 202, "anomaly") in plaats van resultaten. Dan probeert de
homepage eerst DuckDuckGo Lite, en levert geen enkele gekozen bron iets op, dan valt hij vanzelf terug op Bing en
daarna Mojeek (instelling "terugval", standaard aan; Jonas 7/12: de eerste echte test gaf 0 resultaten).
De resultaten worden samengevoegd (dubbels weg, trackingparameters uit de links) en als tekst teruggegeven: geen
cookies, geen advertenties, en de browser praat zelf met geen enkele zoekmachine.

- GET /api/zoeken?q=..&pagina=1
- GET /api/zoeken/settings, PUT /api/zoeken/settings (van buitenaf onder "acties": de container haalt het SearXNG-adres op)
"""

import asyncio
import html
import re
import time
from html.parser import HTMLParser
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from .. import outside, plugins, viewer
from ..db import ensure_state, get_db
from ..deps import audit, current_user
from ..models import AppState, User
from ..security import decrypt, encrypt
from .weergave import _check_url

router = APIRouter(prefix="/api/zoeken", tags=["zoeken"], dependencies=[plugins.guard("zoeken")])

STATE_KEY = "zoeken"
BRONNEN = ("duckduckgo", "brave", "searxng", "google", "bing", "mojeek")
NAMEN = {"duckduckgo": "DuckDuckGo", "brave": "Brave", "searxng": "SearXNG", "google": "Google", "bing": "Bing",
         "mojeek": "Mojeek"}
# Zonder sleutel en zonder JavaScript: hierop valt de homepage terug als de gekozen bronnen niets opleveren.
TERUGVAL = ("bing", "mojeek")
DEFAULT = {"bronnen": ["duckduckgo"], "searxng": "", "taal": "nl-BE", "veilig": True, "terugval": True}
UA = "Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0"
TIMEOUT, CACHE_TTL, MAX_Q, MAX_RESULTS = 8.0, 300, 300, 40
_cache: dict[tuple, tuple[float, dict]] = {}
# Wat een link alleen volgt, niet wat hij is.
_TRACKING = re.compile(r"^(utm_\w+|fbclid|gclid|dclid|msclkid|mc_cid|mc_eid|_hsenc|_hsmi|ref_src|yclid|igshid)$", re.I)


class Fout(Exception):
    """Een bron gaf geen resultaten. geblokkeerd = de zoekmachine weigert de server (controle, captcha, quotum): de
    homepage is wel bereikbaar en de firewall is in orde."""

    def __init__(self, msg: str, geblokkeerd: bool = False):
        super().__init__(msg)
        self.geblokkeerd = geblokkeerd


def browser_headers(referer: str) -> dict:
    """Wat een gewone browser meestuurt; zonder Accept/Referer stuurt DuckDuckGo sneller een controle."""
    return {"User-Agent": UA, "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Referer": referer, "Upgrade-Insecure-Requests": "1", "Sec-Fetch-Dest": "document",
            "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Site": "same-origin"}


def clean_url(url: str) -> str | None:
    """Alleen http(s); trackingparameters en het anker eruit."""
    url = html.unescape(str(url or "").strip())
    if url.startswith("//"):
        url = "https:" + url
    p = urlsplit(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        return None
    q = [(k, v) for k, vs in parse_qs(p.query, keep_blank_values=True).items() for v in vs if not _TRACKING.match(k)]
    return urlunsplit((p.scheme, p.netloc, p.path or "/", urlencode(q, doseq=True), ""))


def _key(url: str) -> str:
    p = urlsplit(url)
    host = (p.hostname or "").removeprefix("www.")
    return f"{host}{p.path.rstrip('/')}?{p.query}"


def text(s) -> str:
    s = re.sub(r"<[^>]+>", "", str(s or ""))
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


# --- DuckDuckGo (HTML) ------------------------------------------------------------------------------------------
class _DDG(HTMLParser):
    """html.duckduckgo.com: elk resultaat is <a class="result__a" href="//duckduckgo.com/l/?uddg=..">titel</a> met
    daarna <a class="result__snippet">..</a>. Advertenties (result--ad) slaan we over."""

    def __init__(self):
        super().__init__()
        self.out: list[dict] = []
        self._ad = False
        self._in: str | None = None
        self._buf: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = a.get("class") or ""
        if tag == "div" and "result" in cls.split() or "result--ad" in cls:
            self._ad = "result--ad" in cls
        if tag == "a" and "result__a" in cls.split() and not self._ad:
            href = a.get("href") or ""
            if "uddg=" in href:
                href = parse_qs(urlsplit(href if "://" in href else "https:" + href).query).get("uddg", [""])[0]
            self.out.append({"url": href, "title": "", "snippet": ""})
            self._in, self._buf = "title", []
        elif tag in ("a", "div") and "result__snippet" in cls.split() and self.out and not self._ad:
            self._in, self._buf = "snippet", []

    def handle_endtag(self, tag):
        if self._in and tag in ("a", "div"):
            self.out[-1][self._in] = text("".join(self._buf))
            self._in = None

    def handle_data(self, data):
        if self._in:
            self._buf.append(data)


def parse_ddg(page: str) -> list[dict]:
    p = _DDG()
    p.feed(page)
    return p.out


class _Lite(HTMLParser):
    """lite.duckduckgo.com: <a class="result-link" href="//duckduckgo.com/l/?uddg=..">titel</a> en daarna
    <td class="result-snippet">..</td>. Advertenties staan in een rij met class result-sponsored."""

    def __init__(self):
        super().__init__()
        self.out: list[dict] = []
        self._ad = False
        self._in: str | None = None
        self._buf: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = (a.get("class") or "").split()
        if tag == "tr":
            self._ad = "result-sponsored" in cls
        if tag == "a" and "result-link" in cls and not self._ad:
            href = a.get("href") or ""
            if "uddg=" in href:
                href = parse_qs(urlsplit(href if "://" in href else "https:" + href).query).get("uddg", [""])[0]
            self.out.append({"url": href, "title": "", "snippet": ""})
            self._in, self._buf = "title", []
        elif tag == "td" and "result-snippet" in cls and self.out and not self._ad:
            self._in, self._buf = "snippet", []

    def handle_endtag(self, tag):
        if self._in and tag in ("a", "td"):
            self.out[-1][self._in] = text("".join(self._buf))
            self._in = None

    def handle_data(self, data):
        if self._in:
            self._buf.append(data)


def parse_ddg_lite(page: str) -> list[dict]:
    p = _Lite()
    p.feed(page)
    return p.out


def challenged(r: httpx.Response) -> bool:
    """DuckDuckGo antwoordt een server die hij niet vertrouwt met 202 en een pagina met "anomaly" (een controle)."""
    t = r.text[:20000].lower()
    return r.status_code in (202, 403, 429) or "anomaly" in t or "challenge-form" in t


async def ddg(client: httpx.AsyncClient, q: str, page: int, cfg: dict) -> list[dict]:
    data = {"q": q, "kl": (cfg.get("taal") or "nl-BE").lower().replace("nl-be", "be-nl"),
            "kp": "1" if cfg.get("veilig", True) else "-2"}
    if page > 1:
        data["s"] = str((page - 1) * 30)
        data["dc"] = str((page - 1) * 30 + 1)
    r = await client.post("https://html.duckduckgo.com/html/", data=data,
                          headers={**browser_headers("https://html.duckduckgo.com/"), "Origin": "https://html.duckduckgo.com"})
    if not challenged(r):
        if r.status_code >= 400:
            raise Fout(f"antwoord {r.status_code}")
        return parse_ddg(r.text)
    # Een controle: de Lite-versie (andere pagina, soms nog wel open) voor we opgeven.
    r = await client.post("https://lite.duckduckgo.com/lite/", data=data,
                          headers={**browser_headers("https://lite.duckduckgo.com/"), "Origin": "https://lite.duckduckgo.com"})
    if challenged(r):
        raise Fout("DuckDuckGo weigert zoekopdrachten van deze server (botcontrole)", geblokkeerd=True)
    if r.status_code >= 400:
        raise Fout(f"antwoord {r.status_code}")
    return parse_ddg_lite(r.text)


# --- Brave Search API -------------------------------------------------------------------------------------------
async def brave(client: httpx.AsyncClient, q: str, page: int, cfg: dict) -> list[dict]:
    key = cfg.get("_brave")
    if not key:
        raise Fout("geen sleutel ingesteld")
    r = await client.get("https://api.search.brave.com/res/v1/web/search",
                         params={"q": q, "count": 20, "offset": page - 1,
                                 "safesearch": "moderate" if cfg.get("veilig", True) else "off"},
                         headers={"X-Subscription-Token": key, "Accept": "application/json"})
    if r.status_code in (401, 403):
        raise Fout("sleutel geweigerd")
    if r.status_code == 429:
        raise Fout("quotum op (gratis plan)", geblokkeerd=True)
    if r.status_code >= 400:
        raise Fout(f"antwoord {r.status_code}")
    rows = ((r.json() or {}).get("web") or {}).get("results") or []
    return [{"url": x.get("url"), "title": text(x.get("title")), "snippet": text(x.get("description"))} for x in rows]


# --- SearXNG ----------------------------------------------------------------------------------------------------
async def searxng(client: httpx.AsyncClient, q: str, page: int, cfg: dict) -> list[dict]:
    base = (cfg.get("searxng") or "").rstrip("/")
    if not base:
        raise Fout("geen adres ingesteld")
    r = await client.get(f"{base}/search", params={"q": q, "format": "json", "pageno": page,
                                                    "safesearch": 1 if cfg.get("veilig", True) else 0})
    if r.status_code == 403:
        raise Fout("format=json staat uit in je SearXNG (settings.yml → search.formats)")
    if r.status_code >= 400:
        raise Fout(f"antwoord {r.status_code}")
    rows = (r.json() or {}).get("results") or []
    return [{"url": x.get("url"), "title": text(x.get("title")), "snippet": text(x.get("content"))} for x in rows]


# --- Google (optioneel) -----------------------------------------------------------------------------------------
_G_LINK = re.compile(r'<a[^>]+href="/url\?q=([^"&]+)[^"]*"[^>]*>(.*?)</a>', re.S)


def parse_google(page: str) -> list[dict]:
    out = []
    for m in _G_LINK.finditer(page):
        title = re.search(r"<h3[^>]*>(.*?)</h3>", m.group(2), re.S)
        if title:
            out.append({"url": html.unescape(httpx.URL("http://x/?u=" + m.group(1)).params.get("u", "")),
                        "title": text(title.group(1)), "snippet": ""})
    return out


async def google(client: httpx.AsyncClient, q: str, page: int, cfg: dict) -> list[dict]:
    r = await client.get("https://www.google.com/search",
                         params={"q": q, "hl": (cfg.get("taal") or "nl")[:2], "start": (page - 1) * 10, "gbv": "1",
                                 "safe": "active" if cfg.get("veilig", True) else "off"},
                         headers={"User-Agent": "Lynx/2.9.0 libwww-FM/2.14"})
    if r.status_code == 429 or "/sorry/" in str(r.url):
        raise Fout("Google blokkeert zoekopdrachten van deze server", geblokkeerd=True)
    if r.status_code >= 400:
        raise Fout(f"antwoord {r.status_code}")
    out = parse_google(r.text)
    if not out:
        raise Fout("geen resultaten (Google vraagt JavaScript)", geblokkeerd=True)
    return out


# --- Bing (RSS) -------------------------------------------------------------------------------------------------
_ITEM = re.compile(r"<item>(.*?)</item>", re.S)


def _tag(block: str, name: str) -> str:
    m = re.search(rf"<{name}>(.*?)</{name}>", block, re.S)
    v = m.group(1) if m else ""
    c = re.fullmatch(r"\s*<!\[CDATA\[(.*)\]\]>\s*", v, re.S)
    return c.group(1) if c else html.unescape(v)


def parse_bing(feed: str) -> list[dict]:
    """bing.com/search?format=rss: een gewone RSS-feed (geen JavaScript, geen advertenties)."""
    return [{"url": _tag(b, "link"), "title": text(_tag(b, "title")), "snippet": text(_tag(b, "description"))}
            for b in _ITEM.findall(feed)]


async def bing(client: httpx.AsyncClient, q: str, page: int, cfg: dict) -> list[dict]:
    taal = cfg.get("taal") or "nl-BE"
    r = await client.get("https://www.bing.com/search",
                         params={"q": q, "format": "rss", "first": (page - 1) * 10 + 1, "setlang": taal,
                                 "cc": taal[-2:], "adlt": "moderate" if cfg.get("veilig", True) else "off"},
                         headers={"User-Agent": UA, "Accept": "application/rss+xml,application/xml;q=0.9,*/*;q=0.8"})
    if r.status_code == 429 or "captcha" in r.text[:5000].lower():
        raise Fout("Bing vraagt een controle", geblokkeerd=True)
    if r.status_code >= 400:
        raise Fout(f"antwoord {r.status_code}")
    return parse_bing(r.text)


# --- Mojeek (eigen index, HTML) ---------------------------------------------------------------------------------
class _Mojeek(HTMLParser):
    """mojeek.com: <ul class="results-standard"><li><h2><a class="title" href="..">titel</a></h2><p class="s">..</p>."""

    def __init__(self):
        super().__init__()
        self.out: list[dict] = []
        self._in: str | None = None
        self._buf: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = (a.get("class") or "").split()
        if tag == "a" and "title" in cls and a.get("href"):
            self.out.append({"url": a["href"], "title": "", "snippet": ""})
            self._in, self._buf = "title", []
        elif tag == "p" and "s" in cls and self.out and not self.out[-1]["snippet"]:
            self._in, self._buf = "snippet", []

    def handle_endtag(self, tag):
        if self._in and tag in ("a", "p"):
            self.out[-1][self._in] = text("".join(self._buf))
            self._in = None

    def handle_data(self, data):
        if self._in:
            self._buf.append(data)


def parse_mojeek(page: str) -> list[dict]:
    p = _Mojeek()
    p.feed(page)
    return p.out


async def mojeek(client: httpx.AsyncClient, q: str, page: int, cfg: dict) -> list[dict]:
    params = {"q": q, "safe": "1" if cfg.get("veilig", True) else "0"}
    if page > 1:
        params["s"] = (page - 1) * 10 + 1
    r = await client.get("https://www.mojeek.com/search", params=params, headers=browser_headers("https://www.mojeek.com/"))
    if r.status_code in (403, 429):
        raise Fout("Mojeek weigert zoekopdrachten van deze server", geblokkeerd=True)
    if r.status_code >= 400:
        raise Fout(f"antwoord {r.status_code}")
    return parse_mojeek(r.text)


ZOEKERS = {"duckduckgo": ddg, "brave": brave, "searxng": searxng, "google": google, "bing": bing, "mojeek": mojeek}


def merge(per_bron: dict[str, list[dict]]) -> list[dict]:
    """Om de beurt uit elke bron (de beste eerst), dubbels samen met al hun bronnen."""
    seen: dict[str, dict] = {}
    out: list[dict] = []
    lists = [(b, rows) for b, rows in per_bron.items() if rows]
    for i in range(max((len(r) for _, r in lists), default=0)):
        for bron, rows in lists:
            if i >= len(rows):
                continue
            r = rows[i]
            url = clean_url(r.get("url") or "")
            if not url or not (r.get("title") or "").strip():
                continue
            k = _key(url)
            if k in seen:
                if bron not in seen[k]["bronnen"]:
                    seen[k]["bronnen"].append(bron)
                if not seen[k]["snippet"] and r.get("snippet"):
                    seen[k]["snippet"] = r["snippet"][:400]
                continue
            item = {"url": url, "title": r["title"][:200], "snippet": (r.get("snippet") or "")[:400],
                    "host": (urlsplit(url).hostname or "").removeprefix("www."), "bronnen": [bron]}
            seen[k] = item
            out.append(item)
    return out[:MAX_RESULTS]


async def settings(db) -> dict:
    st = await db.get(AppState, STATE_KEY)
    v = dict(st.value or {}) if st else {}
    return {**DEFAULT, **{k: v[k] for k in DEFAULT if k in v}, "_brave_enc": v.get("brave_enc")}


def public(cfg: dict) -> dict:
    return {"bronnen": cfg["bronnen"], "searxng": cfg["searxng"], "taal": cfg["taal"], "veilig": cfg["veilig"],
            "terugval": cfg["terugval"],
            "brave": bool(cfg.get("_brave_enc")), "keuzes": [{"key": k, "naam": NAMEN[k]} for k in BRONNEN]}


@router.get("")
async def zoek(q: str = Query(min_length=1, max_length=MAX_Q), pagina: int = Query(default=1, ge=1, le=10),
               user: User = Depends(current_user), db=Depends(get_db)):
    if viewer.is_viewer(user):
        raise HTTPException(403, viewer.DENIED)
    q = q.strip()
    if not q:
        raise HTTPException(422, "Typ iets om te zoeken")
    cfg = await settings(db)
    await db.close()  # de zoekmachines kunnen even duren: de verbinding niet vasthouden
    bronnen = [b for b in cfg["bronnen"] if b in ZOEKERS] or ["duckduckgo"]
    key = (q.lower(), pagina, tuple(bronnen), cfg["taal"], cfg["veilig"], cfg["searxng"], cfg["terugval"])
    hit = _cache.get(key)
    if hit and hit[0] > time.monotonic():
        return {**hit[1], "cache": True}
    if "brave" in bronnen and cfg.get("_brave_enc"):
        try:
            cfg["_brave"] = decrypt(cfg["_brave_enc"])
        except Exception:  # noqa: BLE001 - een andere secret.key: dan als zonder sleutel
            cfg["_brave"] = None
    start = time.perf_counter()
    status: list[dict] = []
    per: dict[str, list[dict]] = {}
    # Geen cookies, geen referrer: elke zoekopdracht staat op zichzelf.
    async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=True, headers={"Accept-Language": cfg["taal"]}) as client:
        async def one(b: str, reserve: bool = False):
            t0 = time.perf_counter()
            base = {"bron": b, "naam": NAMEN[b], **({"reserve": True} if reserve else {})}
            try:
                rows = await asyncio.wait_for(ZOEKERS[b](client, q, pagina, cfg), TIMEOUT + 1)
                per[b] = rows
                status.append({**base, "ok": True, "n": len(rows), "ms": round((time.perf_counter() - t0) * 1000)})
            except (Fout, httpx.HTTPError, TimeoutError, ValueError) as e:
                msg = str(e) if isinstance(e, Fout) else "niet bereikbaar" if isinstance(e, httpx.HTTPError | TimeoutError) \
                    else "onverwacht antwoord"
                status.append({**base, "ok": False, "n": 0, "fout": msg,
                               "geblokkeerd": isinstance(e, Fout) and e.geblokkeerd})
        await asyncio.gather(*(one(b) for b in bronnen))
        # Niets gevonden en een bron weigerde (DuckDuckGo-controle, ...)? Dan de bronnen zonder sleutel, één voor één.
        if cfg.get("terugval", True) and not any(per.values()) and any(not s["ok"] for s in status):
            for b in TERUGVAL:
                if b in bronnen:
                    continue
                bronnen.append(b)
                await one(b, reserve=True)
                if per.get(b):
                    break
    status.sort(key=lambda s: bronnen.index(s["bron"]))
    out = {"q": q, "pagina": pagina, "results": merge({b: per.get(b, []) for b in bronnen}), "bronnen": status,
           "ms": round((time.perf_counter() - start) * 1000)}
    if out["results"]:
        _cache[key] = (time.monotonic() + CACHE_TTL, out)
        if len(_cache) > 200:
            for k in sorted(_cache, key=lambda k: _cache[k][0])[:50]:
                _cache.pop(k, None)
    return out


@router.get("/settings")
async def read_settings(user: User = Depends(current_user), db=Depends(get_db)):
    return public(await settings(db))


class SettingsIn(BaseModel):
    bronnen: list[str] = Field(default_factory=lambda: ["duckduckgo"], min_length=1, max_length=len(BRONNEN))
    searxng: str = Field(default="", max_length=300)
    taal: str = Field(default="nl-BE", pattern=r"^[a-z]{2}(-[A-Z]{2})?$")
    veilig: bool = True
    terugval: bool = True
    # None = ongewijzigd, "" = wissen.
    brave_key: str | None = Field(default=None, max_length=200)


@router.put("/settings", dependencies=[outside.guard("acties")])
async def write_settings(data: SettingsIn, request: Request, user: User = Depends(current_user), db=Depends(get_db)):
    if any(b not in BRONNEN for b in data.bronnen):
        raise HTTPException(422, "Onbekende bron")
    searx = _check_url(data.searxng).rstrip("/") if data.searxng.strip() else ""
    if "searxng" in data.bronnen and not searx:
        raise HTTPException(422, "Vul het adres van je SearXNG in")
    st = await ensure_state(db, STATE_KEY)
    old = dict(st.value or {})
    value = {"bronnen": list(dict.fromkeys(data.bronnen)), "searxng": searx, "taal": data.taal, "veilig": data.veilig,
             "terugval": data.terugval, "brave_enc": old.get("brave_enc")}
    if data.brave_key is not None:
        value["brave_enc"] = encrypt(data.brave_key.strip()) if data.brave_key.strip() else None
    if "brave" in value["bronnen"] and not value["brave_enc"]:
        raise HTTPException(422, "Vul je sleutel van Brave Search in")
    st.value = value
    await audit(db, request, user, "zoeken", bronnen=", ".join(value["bronnen"]),
                brave_sleutel="gewijzigd" if data.brave_key is not None else "ongewijzigd")
    await db.commit()
    _cache.clear()
    return public(await settings(db))
