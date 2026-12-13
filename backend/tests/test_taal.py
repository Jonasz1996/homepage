"""Meertaligheid (Jonas, 2026-12-13): talen uit de vertaalbestanden, een taal per gebruiker en een standaardtaal per
installatie (Engels tenzij ingesteld)."""

from app.config import get_settings
from app.routers import taal


def test_talen_uit_de_vertaalbestanden():
    t = taal.talen()
    assert t["en"] == "English" and t["nl"] == "Nederlands"


async def test_standaard_engels_zonder_login(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "taal", "")
    r = await client.get("/api/taal")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["taal"] == "en" and d["standaard"] == "en" and d["eigen"] is None
    assert {x["code"] for x in d["talen"]} >= {"en", "nl"}


async def test_env_standaard(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "taal", "NL")
    assert (await client.get("/api/taal")).json()["taal"] == "nl"
    monkeypatch.setattr(get_settings(), "taal", "xx")
    assert (await client.get("/api/taal")).json()["taal"] == "en"


async def test_eigen_taal_en_standaard(authed, monkeypatch):
    monkeypatch.setattr(get_settings(), "taal", "en")
    r = await authed.put("/api/taal", json={"taal": "nl"})
    assert r.status_code == 200 and r.json()["taal"] == "nl" and r.json()["eigen"] == "nl"
    assert (await authed.get("/api/taal")).json()["taal"] == "nl"
    assert (await authed.put("/api/taal", json={"taal": "xx"})).status_code == 422
    # Terug naar de standaard van de installatie.
    r = await authed.put("/api/taal", json={"taal": None})
    assert r.json()["taal"] == "en" and r.json()["eigen"] is None
    r = await authed.put("/api/taal/standaard", json={"taal": "nl"})
    assert r.status_code == 200 and r.json()["standaard"] == "nl" and r.json()["taal"] == "nl"
    assert (await authed.put("/api/taal/standaard", json={"taal": "klingon"})).status_code == 422
    # Het loginscherm (zonder sessie) toont de standaard.
    authed.cookies.clear()
    assert (await authed.get("/api/taal")).json()["taal"] == "nl"
