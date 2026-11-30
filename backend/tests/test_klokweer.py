"""Ronde 3 nr. 8: klok en weer bovenaan (opt-in), het weer van Open-Meteo, 15 minuten onthouden."""

import httpx
import pytest

from app.routers import klokweer


@pytest.fixture(autouse=True)
def _clean():
    klokweer._cache.clear()
    yield
    klokweer._cache.clear()


async def test_klok_en_weer(authed, monkeypatch):
    calls = []

    async def fake(lat, lon):
        calls.append((lat, lon))
        return {"current": {"temperature_2m": 7.4, "weather_code": 61, "wind_speed_10m": 18.0, "is_day": 0,
                            "time": "2026-11-30T20:00"},
                "daily": {"time": ["2026-11-30"], "temperature_2m_max": [9.1], "temperature_2m_min": [2.3],
                          "precipitation_probability_max": [80]}}
    monkeypatch.setattr(klokweer, "fetch", fake)

    r = (await authed.get("/api/klokweer")).json()
    assert r == {"klok": False, "weer": False, "plaats": "", "lat": None, "lon": None, "nu": None}  # staat uit
    assert (await authed.put("/api/klokweer", json={"klok": True, "weer": True})).status_code == 422  # geen plaats

    r = await authed.put("/api/klokweer", json={"klok": True, "weer": True, "plaats": " Gent ", "lat": 51.05432,
                                                 "lon": 3.71742})
    assert r.status_code == 200, r.text
    nu = r.json()["nu"]
    assert r.json()["plaats"] == "Gent" and nu["temp"] == 7.4 and nu["tekst"] == "regen" and nu["dag"] is False
    assert (nu["min"], nu["max"], nu["regen"]) == (2.3, 9.1, 80)  # ronde 4 nr. 7
    await authed.get("/api/klokweer")
    assert calls == [(51.05, 3.72)]  # afgerond, en de tweede keer uit het geheugen

    # Open-Meteo onbereikbaar: een fout, geen crash; niet meteen opnieuw.
    klokweer._cache.clear()

    async def down(lat, lon):
        calls.append("down")
        raise httpx.ConnectError("weg")
    monkeypatch.setattr(klokweer, "fetch", down)
    assert "niet bereikbaar" in (await authed.get("/api/klokweer")).json()["nu"]["error"]
    await authed.get("/api/klokweer")
    assert calls.count("down") == 1


def test_codes():
    assert klokweer.describe(0) == "helder" and klokweer.describe(95) == "onweer" and klokweer.describe(1234) == "?"


def test_vandaag_ontbreekt():
    assert klokweer.today(None) == {"min": None, "max": None, "regen": None}
    assert klokweer.today({"temperature_2m_max": [], "temperature_2m_min": "x"}) == {"min": None, "max": None,
                                                                                     "regen": None}


async def test_plaats_zoeken(authed, monkeypatch):
    """Ronde 5 nr. 4: een plaats op naam, via de geocoding van Open-Meteo; coördinaten afgerond op ~1 km."""
    asked = []

    async def fake(name):
        asked.append(name)
        return {"results": [{"name": "Gent", "admin1": "Vlaanderen", "country": "België", "latitude": 51.05432,
                             "longitude": 3.71742}, {"name": "zonder plaats"}]}
    monkeypatch.setattr(klokweer, "geocode", fake)
    r = await authed.get("/api/klokweer/zoek", params={"q": " Gent "})
    assert r.status_code == 200 and asked == ["Gent"]
    assert r.json() == [{"naam": "Gent", "streek": "Vlaanderen", "land": "België", "lat": 51.05, "lon": 3.72}]
    assert (await authed.get("/api/klokweer/zoek", params={"q": "G"})).status_code == 422

    async def down(name):
        raise httpx.ConnectError("weg")
    monkeypatch.setattr(klokweer, "geocode", down)
    r = await authed.get("/api/klokweer/zoek", params={"q": "Gent"})
    assert r.status_code == 502 and "niet bereikbaar" in r.json()["detail"]
