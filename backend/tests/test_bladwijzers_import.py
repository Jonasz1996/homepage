"""Ronde 15 nr. 1: het HTML-bestand met bladwijzers van Firefox, Chrome en Edge importeren."""
import pytest
from fastapi import HTTPException

from app.routers.importexport import is_bookmarks, parse_import

HTML = """<!DOCTYPE NETSCAPE-Bookmark-file-1>
<!-- This is an automatically generated file. -->
<META HTTP-EQUIV="Content-Type" CONTENT="text/html; charset=UTF-8">
<TITLE>Bookmarks</TITLE>
<H1>Bookmarks</H1>
<DL><p>
    <DT><H3 ADD_DATE="1700000000" PERSONAL_TOOLBAR_FOLDER="true">Bladwijzerbalk</H3>
    <DL><p>
        <DT><A HREF="https://proxmox.example.com:8006/" ADD_DATE="1700000000" ICON="data:image/png;base64,AAAA">Proxmox</A>
        <DT><H3>Homelab &amp; co</H3>
        <DL><p>
            <DT><A HREF="https://plex.example/web" ICON_URI="https://plex.example/favicon.ico">Plex</A>
            <DT><A HREF="javascript:alert(1)">Bookmarklet</A>
            <DT><A HREF="place:sort=8">Recent</A>
        </DL><p>
        <DT><A HREF="http://192.168.40.10/">  </A>
    </DL><p>
    <DT><A HREF="https://nieuws.example/">Nieuws</A>
    <DT><H3>Leeg</H3>
    <DL><p>
    </DL><p>
</DL>
"""


def _names(parsed):
    return [(g, [(s["name"], s["url"]) for s in svcs]) for _, groups in parsed for g, svcs in groups]


def test_omzetten():
    assert is_bookmarks(HTML) and not is_bookmarks("- Groep: []") and not is_bookmarks('{"pages": []}')
    parsed = parse_import(HTML)
    assert parsed[0][0] == ""
    assert _names(parsed) == [
        ("Bladwijzerbalk", [("Proxmox", "https://proxmox.example.com:8006/"), ("192.168.40.10", "http://192.168.40.10/")]),
        ("Bladwijzerbalk / Homelab & co", [("Plex", "https://plex.example/web")]),
        ("Bladwijzers", [("Nieuws", "https://nieuws.example/")]),
    ]
    tiles = {s["name"]: s for _, groups in parsed for _, svcs in groups for s in svcs}
    assert tiles["Plex"]["icon"] == "https://plex.example/favicon.ico" and tiles["Proxmox"]["icon"] is None


def test_zonder_bladwijzers():
    with pytest.raises(HTTPException) as e:
        parse_import("<!DOCTYPE NETSCAPE-Bookmark-file-1>\n<DL><p><DT><A HREF='javascript:x'>x</A></DL>")
    assert e.value.status_code == 400 and "bladwijzers" in e.value.detail


async def test_api(authed):
    r = await authed.post("/api/import", json={"yaml": HTML, "page_name": "Bladwijzers"})
    assert r.status_code == 200, r.text
    assert (r.json() | {"page_id": 0}) == {"groups": 3, "services": 4, "page_id": 0}
    page = next(p for p in (await authed.get("/api/layout")).json()["pages"] if p["name"] == "Bladwijzers")
    assert [g["name"] for g in page["groups"]] == ["Bladwijzerbalk", "Bladwijzerbalk / Homelab & co", "Bladwijzers"]
    r = await authed.post("/api/import/preview", json={"yaml": HTML})
    assert r.json()["services"] == 4
