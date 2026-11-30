"""Thema uit cssthema (Instellingen → Weergave): de --alg-*-tokens uit een gepubliceerd thema.

De testbestanden in data/ zijn kopieën van themes/modules/alg-kern.css en themes/varianten/alg-var-nord.css uit de
repo cssthema."""

from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
from sqlalchemy import update

from app.db import get_db
from app.main import app
from app.models import AppState
from app.routers import thema

from .test_buitenaf import CF

DATA = Path(__file__).parent / "data"
KERN = (DATA / "cssthema-alg-kern.css").read_text()
NORD = (DATA / "cssthema-alg-var-nord.css").read_text()


def test_tokens_uit_alg_kern():
    t = thema.tokens(KERN)
    assert t["--alg-tekst"] == "#ddd" and t["--alg-accent"] == "170, 170, 170"
    assert t["--alg-glas"] == "rgba(16, 16, 16, .78)"
    assert t["--alg-achtergrond"].startswith("radial-gradient(circle, #3a3a3a")
    assert t["--alg-font"].startswith("ui-monospace")
    # Alleen tokens: niet color-scheme, niet de --lightningcss-regels van het tweede :root-blok.
    assert all(k.startswith("--alg-") for k in t)
    assert len(t) > 80


def test_variant_na_kern_wint():
    """Een host-bundel is alg-kern + ... + variant: de variant laadt als laatste en wint, zoals in de browser."""
    t = thema.tokens(KERN + "\n" + NORD)
    assert t["--alg-accent"] == "136, 192, 208" and t["--alg-achtergrond-kleur"] == "#2e3440"
    assert t["--alg-radius"] == "10px"          # niet in de variant: die van alg-kern blijft


def test_gevaarlijke_waarden_en_andere_blokken():
    css = """
    @charset "utf-8";
    @import url(https://evil.example/x.css);
    /* :root { --alg-tekst: red } in commentaar telt niet */
    @media (prefers-color-scheme: light) { :root { --alg-tekst: #000 } }
    .knop { --alg-knop: lime }
    :root {
      --alg-tekst: #eee !important;
      --alg-achtergrond: url(https://evil.example/x.png);
      --alg-glas: image-set("x.png" 1x);
      --alg-rand: expression(alert(1));
      --alg-font: "Fira Code", monospace;
      --ander: 1;
      color: red;
    }
    html, body { --alg-ok: #0f0 }
    """
    assert thema.tokens(css) == {"--alg-tekst": "#eee", "--alg-font": '"Fira Code", monospace', "--alg-ok": "#0f0"}


def _mock(monkeypatch, handler):
    real = httpx.AsyncClient

    def fake(*a, **kw):
        kw.pop("verify", None)
        return real(*a, transport=httpx.MockTransport(handler), **kw)
    monkeypatch.setattr(thema.httpx, "AsyncClient", fake)


async def test_aanzetten_ophalen_en_uit(authed, monkeypatch):
    seen = []

    def handler(request):
        seen.append(request.url.path)
        if request.url.path == "/login.css":
            return httpx.Response(200, text="<html>NPM</html>", headers={"content-type": "text/html"})
        if request.url.path == "/leeg.css":
            return httpx.Response(200, text="body { color: red }", headers={"content-type": "text/css"})
        if request.url.path == "/weg.css":
            return httpx.Response(404)
        return httpx.Response(200, text=KERN + NORD, headers={"content-type": "text/css"})
    _mock(monkeypatch, handler)

    r = (await authed.get("/api/thema")).json()
    assert r["aan"] is False and r["tokens"] == {}

    # Een adres dat geen thema geeft: niets bewaard.
    for path, code in (("/login.css", 502), ("/leeg.css", 422), ("/weg.css", 502)):
        r = await authed.put("/api/thema", json={"aan": True, "adres": f"https://css.example.org{path}"})
        assert r.status_code == code, (path, r.text)
    assert (await authed.get("/api/thema")).json()["aan"] is False
    for bad in ("file:///etc/passwd", "http://127.0.0.1/x.css", ""):
        r = await authed.put("/api/thema", json={"aan": True, "adres": bad})
        assert r.status_code == 400, bad

    url = "https://css.example.org/host/homepage.example.org.css"
    r = await authed.put("/api/thema", json={"aan": True, "adres": url})
    assert r.status_code == 200, r.text
    r = r.json()
    assert r["aan"] is True and r["adres"] == url and r["fout"] is None
    assert r["tokens"]["--alg-accent"] == "136, 192, 208"

    # Van buitenaf: geen nieuw adres (de container zou het ophalen), kijken wel.
    r = await authed.put("/api/thema", json={"aan": True, "adres": "https://elders.example/x.css"}, headers=CF)
    assert r.status_code == 403 and r.json()["detail"] == "buiten:acties"
    assert (await authed.post("/api/thema/vernieuwen", headers=CF)).status_code == 403
    assert (await authed.get("/api/thema", headers=CF)).json()["adres"] == url

    # Na een uur haalt GET het opnieuw; is cssthema dan weg, dan blijven de oude tokens met de fout erbij.
    n = len(seen)
    assert (await authed.get("/api/thema")).json()["fout"] is None and len(seen) == n
    agen = app.dependency_overrides[get_db]()
    db = await agen.__anext__()
    st = await db.get(AppState, thema.STATE_KEY)
    old = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    await db.execute(update(AppState).where(AppState.key == thema.STATE_KEY)
                     .values(value={**st.value, "opgehaald": old, "adres": "https://css.example.org/weg.css"}))
    await db.commit()
    await agen.aclose()
    r = (await authed.get("/api/thema")).json()
    assert len(seen) == n + 1 and r["fout"] and r["tokens"]["--alg-accent"] == "136, 192, 208"

    # Uit: het adres blijft voor later, de tokens gelden niet meer (de browser kijkt naar aan).
    r = (await authed.put("/api/thema", json={"aan": False, "adres": url})).json()
    assert r["aan"] is False and r["adres"] == url
    r = (await authed.post("/api/thema/vernieuwen")).json()
    assert r["fout"] is None
