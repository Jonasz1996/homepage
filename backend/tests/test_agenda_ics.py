"""Agenda uit een ICS-feed: lezen, herhalingen, tijdzones, cache en de tegel."""

import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx
import pytest

from app.integrations import REGISTRY, IntegrationError
from app.integrations import ics
from app.integrations.ics import IcsAgenda, expand, parse, when

BXL = ZoneInfo("Europe/Brussels")


def window(text, start, days=30):
    s = datetime(*start, tzinfo=BXL)
    return expand(parse(text), s, s + timedelta(days=days), BXL)


def cal(*events: str) -> str:
    body = "\r\n".join(f"BEGIN:VEVENT\r\n{e.strip()}\r\nEND:VEVENT" for e in events)
    return f"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//test//NL\r\n{body}\r\nEND:VCALENDAR\r\n"


def test_eenvoudige_afspraak_met_tijdzone_escape_en_vouwen():
    text = cal("UID:1\r\nSUMMARY:Tandarts\\, controle\r\nLOCATION:Gent\r\n"
               "DESCRIPTION:lijn 1\\nlijn\r\n  2\r\nDTSTART;TZID=Europe/Brussels:20261124T100000\r\n"
               "DTEND;TZID=Europe/Brussels:20261124T110000\r\nBEGIN:VALARM\r\nSUMMARY:niet ik\r\nEND:VALARM")
    [o] = window(text, (2026, 11, 23))
    assert o.summary == "Tandarts, controle"
    assert o.description == "lijn 1\nlijn 2"
    assert o.location == "Gent"
    assert o.start == datetime(2026, 11, 24, 10, tzinfo=BXL)
    assert o.end - o.start == timedelta(hours=1)
    now = datetime(2026, 11, 23, 20, tzinfo=BXL)
    assert when(o, now, BXL) == "morgen 10:00–11:00"


def test_utc_hele_dag_en_meerdaags():
    text = cal("UID:a\r\nSUMMARY:UTC\r\nDTSTART:20261125T090000Z\r\nDURATION:PT30M",
               "UID:b\r\nSUMMARY:Verlof\r\nDTSTART;VALUE=DATE:20261126\r\nDTEND;VALUE=DATE:20261129",
               "UID:c\r\nSUMMARY:Verjaardag\r\nDTSTART;VALUE=DATE:20261127")
    occ = window(text, (2026, 11, 23))
    assert [o.summary for o in occ] == ["UTC", "Verlof", "Verjaardag"]
    assert occ[0].start.astimezone(BXL).hour == 10  # 09:00 UTC = 10:00 in Brussel (wintertijd)
    now = datetime(2026, 11, 23, 12, tzinfo=BXL)
    assert when(occ[1], now, BXL) == "do 26/11 t/m za 28/11"
    assert when(occ[2], now, BXL) == "vr 27/11 (hele dag)"


def test_wekelijks_met_exdate_en_verplaatste_keer():
    text = cal("UID:sport\r\nSUMMARY:Sport\r\nDTSTART;TZID=Europe/Brussels:20261102T190000\r\n"
               "DTEND;TZID=Europe/Brussels:20261102T200000\r\nRRULE:FREQ=WEEKLY;BYDAY=MO,TH\r\n"
               "EXDATE;TZID=Europe/Brussels:20261126T190000",
               "UID:sport\r\nRECURRENCE-ID;TZID=Europe/Brussels:20261130T190000\r\nSUMMARY:Sport (later)\r\n"
               "DTSTART;TZID=Europe/Brussels:20261130T210000\r\nDTEND;TZID=Europe/Brussels:20261130T220000")
    occ = window(text, (2026, 11, 23), days=11)
    got = [(o.start.strftime("%a %d %H"), o.summary) for o in occ]
    assert got == [("Mon 23 19", "Sport"), ("Mon 30 21", "Sport (later)"), ("Thu 03 19", "Sport")]


def test_count_until_interval_en_maandelijks():
    text = cal("UID:x\r\nSUMMARY:Drie keer\r\nDTSTART:20261123T080000Z\r\nRRULE:FREQ=DAILY;COUNT=3",
               "UID:y\r\nSUMMARY:Om de 2 dagen\r\nDTSTART;VALUE=DATE:20261123\r\nRRULE:FREQ=DAILY;INTERVAL=2;UNTIL=20261127",
               "UID:z\r\nSUMMARY:Laatste vrijdag\r\nDTSTART;VALUE=DATE:20261030\r\nRRULE:FREQ=MONTHLY;BYDAY=-1FR",
               "UID:w\r\nSUMMARY:Jaarlijks\r\nDTSTART;VALUE=DATE:20201201\r\nRRULE:FREQ=YEARLY")
    occ = window(text, (2026, 11, 23), days=40)
    days = {}
    for o in occ:
        days.setdefault(o.summary, []).append(o.start.strftime("%m-%d"))
    assert days["Drie keer"] == ["11-23", "11-24", "11-25"]
    assert days["Om de 2 dagen"] == ["11-23", "11-25", "11-27"]
    assert days["Laatste vrijdag"] == ["11-27", "12-25"]
    assert days["Jaarlijks"] == ["12-01"]


def test_geannuleerd_en_kapotte_regels():
    text = cal("UID:1\r\nSUMMARY:Weg\r\nSTATUS:CANCELLED\r\nDTSTART:20261124T100000Z",
               "UID:2\r\nSUMMARY:Kapot\r\nDTSTART:morgen",
               "UID:3\r\nSUMMARY:Onmogelijk\r\nDTSTART;VALUE=DATE:20261123\r\nRRULE:FREQ=YEARLY;BYMONTH=2;BYMONTHDAY=31",
               "UID:4\r\nDTSTART:20261124T100000Z")
    occ = window(text, (2026, 11, 23))
    assert [o.summary for o in occ] == ["Onmogelijk", "(zonder titel)"]  # begin telt altijd


def test_lopende_afspraak_blijft_staan():
    text = cal("UID:1\r\nSUMMARY:Bezig\r\nDTSTART:20261123T090000Z\r\nDTEND:20261123T120000Z")
    s = datetime(2026, 11, 23, 11, tzinfo=timezone.utc)
    assert [o.summary for o in expand(parse(text), s, s + timedelta(days=1), BXL)] == ["Bezig"]
    s = datetime(2026, 11, 23, 13, tzinfo=timezone.utc)
    assert expand(parse(text), s, s + timedelta(days=1), BXL) == []


def _feed_now() -> str:
    now = datetime.now(BXL).replace(minute=0, second=0, microsecond=0)
    fmt = "%Y%m%dT%H%M%S"
    return cal(f"UID:1\r\nSUMMARY:Overleg\r\nDTSTART;TZID=Europe/Brussels:{(now + timedelta(hours=2)):{fmt}}\r\nDURATION:PT1H",
               f"UID:2\r\nSUMMARY:Nu bezig\r\nDTSTART;TZID=Europe/Brussels:{(now - timedelta(hours=1)):{fmt}}\r\n"
               f"DTEND;TZID=Europe/Brussels:{(now + timedelta(hours=1, minutes=59)):{fmt}}\r\nLOCATION:Thuis")


@pytest.fixture(autouse=True)
def _leeg():
    ics._FEEDS.clear()
    ics._PARSED.clear()
    yield
    ics._FEEDS.clear()
    ics._PARSED.clear()


async def test_tegel_haalt_af_en_toe_op_en_houdt_query():
    seen = []
    state = {"ok": True}

    def handler(req: httpx.Request):
        seen.append(req)
        if not state["ok"]:
            return httpx.Response(502)
        return httpx.Response(200, text=_feed_now(), headers={"content-type": "text/calendar"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        i = IcsAgenda("webcal://agenda.example/ics?token=abc", {}, {}, c)
        fields = {f["label"]: f for f in await i.summary()}
        assert str(seen[0].url) == "https://agenda.example/ics?token=abc"
        assert fields["nu"]["value"] == "Nu bezig"
        assert "Overleg" in fields["volgende"]["value"]
        detail = await i.detail()
        rows = detail["sections"][0]["rows"]
        assert [r[1]["v"] for r in rows] == ["Nu bezig", "Overleg"]
        assert rows[0][2]["v"] == "Thuis"
        assert len(seen) == 1  # tweede keer uit de cache

        # Feed even weg: de oude kopie blijft, met een waarschuwing.
        state["ok"] = False
        key, (mono, at, text) = next(iter(ics._FEEDS.items()))
        ics._FEEDS[key] = (mono - 16 * 60, at - 16 * 60, text)  # ouder dan refresh (15 min)
        fields = {f["label"]: f for f in await i.summary()}
        assert fields["feed"]["level"] == "warn"
        with pytest.raises(IntegrationError):
            await i.health()


async def test_geen_ics_en_aanmelding():
    seen = []

    def handler(req: httpx.Request):
        seen.append(req)
        return httpx.Response(200, text="<html><title>Login</title></html>")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        i = IcsAgenda("https://agenda.example/ics", {"days": "7"}, {"token": "geheim"}, c)
        with pytest.raises(IntegrationError, match="Geen ICS-agenda"):
            await i.summary()
        assert seen[0].headers["authorization"] == "Bearer geheim"
        assert i.days == 7


def test_geregistreerd():
    assert REGISTRY["ics"] is IcsAgenda


def test_extra_feeds_lezen():
    assert ics.extra_feeds("Sonarr = https://sonarr.example/Sonarr.ics?apikey=a=b\n\nwebcal://radarr.example/r.ics\nftp://x\nkapot") == [
        ("Sonarr", "https://sonarr.example/Sonarr.ics?apikey=a=b"), ("radarr", "https://radarr.example/r.ics")]
    assert ics.extra_feeds([{"name": "Werk", "url": "https://werk.example/a.ics"}, "https://b.example/b.ics"]) == [
        ("Werk", "https://werk.example/a.ics"), ("b", "https://b.example/b.ics")]
    assert len(ics.extra_feeds("\n".join(f"https://f{i}.example/x.ics" for i in range(20)))) == ics.MAX_FEEDS - 1
    assert ics.extra_feeds(None) == [] and ics.extra_feeds(5) == []


async def test_meerdere_feeds_in_een_tegel():
    now = datetime.now(BXL).replace(minute=0, second=0, microsecond=0)
    fmt = "%Y%m%dT%H%M%S"
    sonarr = cal(f"UID:s1\r\nSUMMARY:Serie S01E01\r\nDTSTART;TZID=Europe/Brussels:{(now + timedelta(hours=1)):{fmt}}\r\n"
                 "DURATION:PT30M")
    seen = []

    def handler(req: httpx.Request):
        seen.append(req)
        if req.url.host == "sonarr.example":
            return httpx.Response(200, text=sonarr)
        if req.url.host == "weg.example":
            return httpx.Response(502)
        return httpx.Response(200, text=_feed_now())

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        cfg = {"name": "Jonas", "feeds": "Sonarr = https://sonarr.example/s.ics?apikey=k\nWeg = https://weg.example/w.ics"}
        i = IcsAgenda("https://agenda.example/ics", cfg, {"token": "geheim"}, c)
        detail = await i.detail()
        table = detail["sections"][0]
        assert table["columns"] == ["wanneer", "wat", "waar", "agenda"]
        assert [(r[1]["v"], r[3]["v"]) for r in table["rows"]] == [
            ("Nu bezig", "Jonas"), ("Serie S01E01", "Sonarr"), ("Overleg", "Jonas")]
        assert table["rows"][0][3]["color"] != table["rows"][1][3]["color"]
        assert all(re.fullmatch(r"#[0-9a-f]{6}", r[3]["color"]) for r in table["rows"])
        # De sleutel van de eerste feed gaat niet mee naar de andere.
        by_host = {r.url.host: r for r in seen}
        assert by_host["agenda.example"].headers["authorization"] == "Bearer geheim"
        assert "authorization" not in by_host["sonarr.example"].headers
        assert str(by_host["sonarr.example"].url) == "https://sonarr.example/s.ics?apikey=k"
        # Een extra feed die niet lukt: een waarschuwing, de rest blijft.
        fields = {f["label"]: f for f in await i.summary()}
        assert fields["feed"]["level"] == "warn" and "Weg:" in fields["feed"]["value"]
        assert "(Sonarr)" in fields["volgende"]["value"]
        with pytest.raises(IntegrationError, match="^Weg: "):
            await i.health()


async def test_eerste_feed_moet_lukken():
    def handler(req: httpx.Request):
        return httpx.Response(200, text="<html></html>") if req.url.host == "agenda.example" else \
            httpx.Response(200, text=_feed_now())

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        i = IcsAgenda("https://agenda.example/ics", {"feeds": ["https://b.example/b.ics"]}, {}, c)
        with pytest.raises(IntegrationError, match="Geen ICS-agenda"):
            await i.summary()


async def test_feed_een_keer_lezen(monkeypatch):
    calls = []
    real = ics.parse
    monkeypatch.setattr(ics, "parse", lambda t: calls.append(1) or real(t))
    text = _feed_now()

    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, text=text))) as c:
        i = IcsAgenda("https://agenda.example/ics", {}, {}, c)
        await i.summary()
        await i.detail()
        await i.health()
        assert len(calls) == 1
    # Een andere tekst wordt wel opnieuw gelezen; er blijven er hoogstens PARSED_MAX bewaard.
    for n in range(ics.PARSED_MAX + 3):
        ics.parse_cached(cal(f"UID:{n}\r\nSUMMARY:x\r\nDTSTART:20261201T100000Z"))
    assert len(ics._PARSED) == ics.PARSED_MAX
