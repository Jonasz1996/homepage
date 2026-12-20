"""Controle 20/12 van 0.10.0-0.11.0: de Engelse kant van de backend (de rest van de suite draait in het Nederlands, zie
conftest.py) en de fouten die die controle vond."""

from app import i18n
from app.routers import hooks, statuspagina

EN = {"X-Taal": "en"}
NO_CSRF = {"X-Requested-With": ""}


async def test_foutmelding_in_het_engels(authed):
    r = await authed.post("/api/hooks/" + "x" * 30, headers={**NO_CSRF, **EN}, content=b"{}")
    assert r.status_code == 404 and r.json() == {"detail": "Unknown address"}
    r = await authed.post("/api/hooks/" + "x" * 30, headers={**NO_CSRF, "X-Taal": "nl"}, content=b"{}")
    assert r.json() == {"detail": "Onbekend adres"}


async def test_eigen_tekst_van_de_statuspagina_blijft_zoals_getypt(authed):
    """Vertaald kwam het bericht in het Engels terug, en de frontend sloeg het zo weer op."""
    statuspagina._cache.clear()
    tekst = "Plex: storing"
    assert i18n.tr(tekst, "en") != tekst  # zonder de uitzondering zou het vertaald worden
    r = await authed.put("/api/statuspagina", headers=EN, json={
        "enabled": True, "title": "Thuis", "intro": tekst, "tiles": [], "bericht": tekst, "bericht_niveau": "info"})
    assert r.status_code == 200, r.text
    d = (await authed.get("/api/statuspagina", headers=EN)).json()
    assert d["bericht"] == tekst and d["intro"] == tekst
    r = await authed.put("/api/statuspagina/uitleg", headers=EN, json={"key": "1|2026-12-01T10:00:00Z", "tekst": tekst})
    assert r.status_code == 200, r.text
    d = (await authed.get("/api/statuspagina", headers=EN)).json()
    assert d["uitleg"] == {"1|2026-12-01T10:00:00Z": tekst}
    pub = (await authed.get("/api/openbaar/status", headers=EN)).json()
    assert pub["bericht"] == tekst and pub["intro"] == tekst


def test_tekst_van_de_backend_wordt_wel_vertaald():
    assert i18n.tr_diep({"detail": "Onbekend adres"}, "en") == {"detail": "Unknown address"}
    assert i18n.tr_diep({"uitleg": {"k": "Onbekend adres"}, "bericht": "Onbekend adres"}, "en") == {
        "uitleg": {"k": "Onbekend adres"}, "bericht": "Onbekend adres"}


def test_diep_geneste_json_in_een_webhook():
    """[[[[...]]]] gaf een RecursionError en dus een 500: de melding ging verloren."""
    raw = b"[" * 50000 + b"]" * 50000
    title, body, level = hooks.parse("generic", raw, "application/json")
    assert level == "info" and title.startswith("[[[")
    raw = b'{"a":' * 50000 + b"1" + b"}" * 50000
    assert hooks.parse("uptimekuma", raw, "application/json")[2] == "info"


async def test_diep_geneste_json_op_een_pushadres(authed):
    from tests.test_push import _monitor, _service

    path = await _monitor(authed, await _service(authed))
    r = await authed.post(path, headers={**NO_CSRF, "content-type": "application/json"},
                          content=b"[" * 7000 + b"]" * 7000)  # Python 3.11: RecursionError al vanaf ~1000 diep
    assert r.status_code == 200, r.text
