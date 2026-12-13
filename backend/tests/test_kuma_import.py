"""Ronde 11 nr. 1: een back-up van Uptime Kuma importeren."""
import json

from app.routers.importexport import kuma_check, parse_import

BACKUP = {"version": "1.23.16", "notificationList": [], "monitorList": [
    {"id": 1, "name": "Servers", "type": "group"},
    {"id": 2, "name": "Jellyfin", "type": "http", "url": "https://jelly.example.com", "interval": 60, "maxretries": 2,
     "parent": 1, "accepted_statuscodes": ["200-299"], "ignoreTls": True, "method": "GET", "active": True},
    {"id": 3, "name": "Login", "type": "keyword", "url": "https://auth.example.com", "keyword": "authentik",
     "invertKeyword": True, "interval": 30, "maxretries": 0, "accepted_statuscodes": ["200-299", "302"]},
    {"id": 4, "name": "SSH NAS", "type": "port", "hostname": "192.168.40.20", "port": 22, "interval": 120,
     "maxretries": 1, "parent": 1},
    {"id": 5, "name": "Switch", "type": "ping", "hostname": "192.168.40.2", "interval": 5, "active": False},
    {"id": 6, "name": "MX", "type": "dns", "hostname": "example.com", "dns_resolve_type": "MX",
     "dns_resolve_server": "1.1.1.1, 8.8.8.8"},
    {"id": 7, "name": "Back-up script", "type": "push", "interval": 3600, "pushToken": "geheim"},
    {"id": 8, "name": "Minecraft", "type": "gamedig", "hostname": "mc"},
]}


def test_omzetten():
    [(page, groups)] = parse_import(json.dumps(BACKUP))
    assert page == "Uptime Kuma"
    by = {g: {s["name"]: s for s in svcs} for g, svcs in groups}
    assert set(by) == {"Servers", "Uptime Kuma"}
    jf = by["Servers"]["Jellyfin"]
    assert jf["url"] == "https://jelly.example.com"
    assert jf["check"] == {"type": "http", "target": "https://jelly.example.com", "interval": 60, "down_after": 3,
                           "insecure": True, "method": "GET"}
    login = by["Uptime Kuma"]["Login"]["check"]
    assert login["keyword"] == "authentik" and login["keyword_absent"] and login["accept"] == "302"
    assert by["Servers"]["SSH NAS"]["check"]["target"] == "192.168.40.20:22"
    sw = by["Uptime Kuma"]["Switch"]["check"]
    assert sw["type"] == "ping" and sw["interval"] == 15 and sw["paused"] is True
    mx = by["Uptime Kuma"]["MX"]["check"]
    assert mx["record"] == "MX" and mx["dns_server"] == "1.1.1.1"
    push = by["Uptime Kuma"]["Back-up script"]["check"]
    assert push["type"] == "push" and push["interval"] == 3600 and "geheim" not in json.dumps(push)
    assert "check" not in by["Uptime Kuma"]["Minecraft"]


def test_onbekend_soort():
    assert kuma_check({"type": "radius", "hostname": "x"}) is None


async def test_importeren(authed):
    r = await authed.post("/api/import", json={"yaml": json.dumps(BACKUP)})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["services"] == 7 and out["groups"] == 2
    assert out["checks_skipped"] == ["Minecraft"]
    layout = (await authed.get("/api/layout")).json()
    page = next(p for p in layout["pages"] if p["name"] == "Uptime Kuma")
    checks = {s["name"]: s["check"] for g in page["groups"] for s in g["services"]}
    assert checks["SSH NAS"]["type"] == "tcp" and checks["Back-up script"]["type"] == "push"
    assert checks["Minecraft"] == {}


async def test_lege_backup(authed):
    r = await authed.post("/api/import", json={"yaml": json.dumps({"monitorList": []})})
    assert r.status_code == 400


# Ronde 12 nr. 5: voorvertoning, zonder iets te bewaren.

async def test_voorvertoning_zonder_db():
    from app.routers.importexport import import_preview
    from app.schemas import ImportIn

    class NoTiles:  # een leeg dashboard (ronde 15 nr. 2 vraagt de adressen die er al staan)
        async def execute(self, _q):
            return type("R", (), {"all": lambda self: []})()

    out = await import_preview(ImportIn(yaml=json.dumps(BACKUP)), user=None, db=NoTiles())
    assert (out["services"], out["checks"], out["skipped"], out["truncated"]) == (7, 6, 1, False)
    [page] = out["pages"]
    assert page["name"] == "Uptime Kuma"
    rows = {s["name"]: s for g in page["groups"] for s in g["services"]}
    assert rows["SSH NAS"]["check"] == "tcp 192.168.40.20:22" and rows["SSH NAS"]["skip"] is None
    assert rows["Minecraft"]["check"] is None and "gamedig" in rows["Minecraft"]["skip"]


def test_voorvertoning_ongeldige_check():
    from app.routers.importexport import preview_service

    assert preview_service({"name": "x", "check": {"type": "http", "interval": 1}})["skip"].startswith("ongeldige check")
    assert preview_service({"name": "y", "check": {"target": "z"}})["skip"] == "ongeldige check: alleen een tegel"
    assert preview_service({"name": "z"}) == {"name": "z", "check": None, "skip": None}


async def test_voorvertoning_bewaart_niets(authed):
    before = (await authed.get("/api/layout")).json()
    r = await authed.post("/api/import/preview", json={"yaml": json.dumps(BACKUP)})
    assert r.status_code == 200, r.text
    assert r.json()["skipped"] == 1
    assert (await authed.get("/api/layout")).json() == before


def test_voorvertoning_icoon():
    """Ronde 16 nr. 8: het icoon zoals het bewaard zou worden; een ander schema dan http(s) niet."""
    from app.routers.importexport import preview_service

    assert preview_service({"name": "a", "icon": " mdi-nas "})["icon"] == "mdi-nas"
    assert "icon" not in preview_service({"name": "b", "icon": "javascript:alert(1)"})
    assert preview_service({"name": "c", "icon": "plex.svg", "kuma_type": "x"})["icon"] == "plex.svg"


def test_meldingen_per_monitor():
    """Ronde 17 nr. 6: ntfy wordt "ook meteen via ntfy", een webhook of Discord de webhook van de check."""
    backup = {"notificationList": [
        {"id": 1, "name": "ntfy", "active": True, "config": json.dumps({"type": "ntfy", "ntfyserverurl": "http://n"})},
        {"id": 2, "name": "Discord", "active": True,
         "config": json.dumps({"type": "discord", "discordWebhookUrl": "https://discord.com/api/webhooks/1/x"})},
        {"id": 3, "name": "uit", "active": False, "config": json.dumps({"type": "webhook", "webhookURL": "https://u"})},
        {"id": 4, "name": "meta", "active": True,
         "config": json.dumps({"type": "webhook", "webhookURL": "http://169.254.169.254/x"})},
    ], "monitorList": [
        {"id": 1, "name": "A", "type": "ping", "hostname": "a", "notificationIDList": {"1": True, "2": True}},
        {"id": 2, "name": "B", "type": "ping", "hostname": "b", "notificationIDList": {"3": True, "4": True}},
        {"id": 3, "name": "C", "type": "ping", "hostname": "c", "notificationIDList": {"2": False}},
    ]}
    [(_, groups)] = parse_import(json.dumps(backup))
    checks = {s["name"]: s["check"] for _, svcs in groups for s in svcs}
    assert checks["A"]["notify"] == "ntfy" and checks["A"]["webhook"] == "https://discord.com/api/webhooks/1/x"
    assert "webhook" not in checks["B"] and "notify" not in checks["B"]
    assert "webhook" not in checks["C"]
    from app.schemas import clean_check
    assert clean_check(checks["A"])["webhook"]
