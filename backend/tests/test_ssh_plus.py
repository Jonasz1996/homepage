import asyncio
import time

import httpx

from app.monitoring.checks import HttpClients
from app.routers import ssh as ssh_router
from app.ssh_discovery import apply, discover, pick_ipv4

from .test_integrations import _group, _svc
from .test_ssh import WS, _cookie, _db, sshd  # noqa: F401 (fixture)


class Pve:
    """Neppe Proxmox: één node, een draaiende en een gestopte container, een VM met en een zonder agent."""

    def __init__(self):
        self.ct_ip = "192.168.40.105/24"

    def __call__(self, request: httpx.Request) -> httpx.Response:
        p = request.url.path.removeprefix("/api2/json")
        data = {
            "/cluster/resources": [
                {"type": "node", "node": "pve50", "status": "online"},
                {"type": "lxc", "vmid": 105, "node": "pve50", "name": "vaultwarden", "status": "running"},
                {"type": "lxc", "vmid": 106, "node": "pve50", "name": "oud", "status": "stopped"},
                {"type": "qemu", "vmid": 200, "node": "pve50", "name": "opnsense", "status": "running"},
                {"type": "qemu", "vmid": 201, "node": "pve50", "name": "zonder-agent", "status": "running"},
                {"type": "qemu", "vmid": 900, "node": "pve50", "name": "sjabloon", "status": "stopped", "template": 1},
            ],
            "/cluster/status": [{"type": "cluster", "name": "c"}, {"type": "node", "name": "pve50", "ip": "192.168.40.50"}],
            "/nodes/pve50/lxc/105/interfaces": [{"name": "lo", "inet": "127.0.0.1/8"},
                                                {"name": "eth0", "inet": self.ct_ip}],
            "/nodes/pve50/lxc/106/config": {"net0": "name=eth0,bridge=vmbr0,ip=192.168.40.106/24,gw=192.168.40.1"},
            "/nodes/pve50/qemu/200/agent/network-get-interfaces": {"result": [
                {"name": "lo", "ip-addresses": [{"ip-address": "127.0.0.1", "ip-address-type": "ipv4"}]},
                {"name": "docker0", "ip-addresses": [{"ip-address": "172.17.0.1", "ip-address-type": "ipv4"}]},
                {"name": "vtnet0", "ip-addresses": [{"ip-address": "fe80::1", "ip-address-type": "ipv6"},
                                                    {"ip-address": "192.168.40.1", "ip-address-type": "ipv4"}]},
            ]},
        }.get(p)
        if p.endswith("/201/agent/network-get-interfaces"):
            return httpx.Response(500, json={"data": None, "message": "QEMU guest agent is not running"})
        if data is None:
            return httpx.Response(404, json={"data": None})
        return httpx.Response(200, json={"data": data})


def test_pick_ipv4():
    assert pick_ipv4([("lo", "127.0.0.1"), ("docker0", "172.17.0.1"), ("eth0", "10.0.0.5/24")]) == "10.0.0.5"
    assert pick_ipv4([("eth0", "fe80::1"), ("eth0", "169.254.1.1")]) is None


async def test_discover_and_apply(authed):
    g = await _group(authed)
    await _svc(authed, g, "proxmox", "https://pve50.example.com", name="cluster",
               secrets={"username": "homepage@pve!dash", "password": "geheim"})
    # Zelfde node nog eens als losse tegel: geen dubbels.
    await _svc(authed, g, "proxmox", "https://pve50.example.com", name="pve50",
               secrets={"username": "homepage@pve!dash", "password": "geheim"})
    db = await _db()
    fake = Pve()
    clients = HttpClients(httpx.MockTransport(fake))
    found = await discover(db, clients)
    by = {i["name"]: i for i in found["items"]}
    assert set(by) == {"pve50", "vaultwarden", "oud", "opnsense", "zonder-agent"}
    assert by["pve50"]["host"] == "192.168.40.50" and by["pve50"]["kind"] == "node"
    assert by["vaultwarden"]["host"] == "192.168.40.105"
    assert by["oud"]["host"] == "192.168.40.106"  # uit, IP uit de config
    assert by["opnsense"]["host"] == "192.168.40.1"  # geen docker0 of IPv6
    assert by["zonder-agent"]["host"] is None and "agent" in by["zonder-agent"]["why"]
    assert all(i["folder"] == "pve50" for i in found["items"])

    r = await apply(db, found["items"])
    await db.commit()
    assert r == {"added": 4, "updated": 0}
    # Tweede ronde: container kreeg een ander IP.
    fake.ct_ip = "192.168.40.155/24"
    found = await discover(db, clients)
    assert all(i["known"] for i in found["items"] if i["host"])
    assert await apply(db, found["items"]) == {"added": 0, "updated": 1}
    await db.commit()
    hosts = {h["name"]: h for h in (await authed.get("/api/ssh/hosts")).json()}
    assert hosts["vaultwarden"]["host"] == "192.168.40.155"
    assert hosts["vaultwarden"]["uses_defaults"] and hosts["vaultwarden"]["username"] == ""
    assert hosts["vaultwarden"]["folder"] == "pve50"


async def test_discover_and_import_api(authed, monkeypatch):
    g = await _group(authed)
    await _svc(authed, g, "proxmox", "https://pve50.example.com",
               secrets={"username": "homepage@pve!dash", "password": "geheim"})
    monkeypatch.setattr(ssh_router, "clients", HttpClients(httpx.MockTransport(Pve())))
    items = (await authed.post("/api/ssh/discover")).json()["items"]
    pick = [i for i in items if i["name"] in ("pve50", "vaultwarden")]
    r = await authed.post("/api/ssh/import", json=pick)
    assert r.json() == {"added": 2, "updated": 0}
    bad = await authed.post("/api/ssh/import", json=[{**pick[0], "source": "x;rm -rf"}])
    assert bad.status_code == 422
    bad = await authed.post("/api/ssh/import", json=[{**pick[0], "host": "-oProxyCommand=x"}])
    assert bad.status_code == 422


class Traag:
    """De nep-Proxmox op pve50, plus een oude cluster die niet meer antwoordt (pas na een tijd een time-out).
    Telt hoe vaak elk adres /cluster/resources kreeg."""

    def __init__(self, wacht: float = 0.4):
        self.pve, self.wacht, self.calls = Pve(), wacht, {}

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/cluster/resources"):
            key = (request.url.host, request.headers.get("authorization"))
            self.calls[key] = self.calls.get(key, 0) + 1
        if request.url.host == "oud.example":
            await asyncio.sleep(self.wacht)
            raise httpx.ConnectTimeout("geen antwoord", request=request)
        if request.headers.get("authorization", "").endswith("=oud-geheim"):
            return httpx.Response(401, json={"data": None})
        return self.pve(request)


async def test_discover_alles_tegelijk_en_elke_proxmox_een_keer(authed):
    """Na een nieuwe cluster wezen vijf tegels nog naar de oude: ⟳ pve wachtte 5 x 8 s en zei dan "voeg eerst een
    Proxmox-tegel toe". Nu: elke Proxmox één keer, allemaal tegelijk, met het adres in de fout."""
    g = await _group(authed)
    a = {"username": "homepage@pve!dash", "password": "geheim"}
    b = {"username": "homepage@pve!ander", "password": "geheim2"}
    cluster = await _svc(authed, g, "proxmox", "https://pve50.example.com", name="cluster", secrets=a)
    await _svc(authed, g, "proxmox", "https://pve50.example.com", config={"node": "pve50"}, name="pve50", secrets=a)
    await _svc(authed, g, "proxmox", "https://oud.example", name="oud1", secrets=a)
    await _svc(authed, g, "proxmox", "https://oud.example", config={"node": "x"}, name="oud2", secrets=a)
    await _svc(authed, g, "proxmox", "https://oud.example", name="oud3", secrets=b)
    await _svc(authed, g, "proxmox", "https://kali.example.com", name="Kali")
    fake = Traag()
    db = await _db()
    t = time.monotonic()
    found = await discover(db, HttpClients(httpx.MockTransport(fake)))
    took = time.monotonic() - t
    # Na elkaar: 3 x 0,4 s voor de oude cluster alleen.
    assert took < 1.0, took
    assert fake.calls == {("pve50.example.com", "PVEAPIToken=homepage@pve!dash=geheim"): 1,
                          ("oud.example", "PVEAPIToken=homepage@pve!dash=geheim"): 1,
                          ("oud.example", "PVEAPIToken=homepage@pve!ander=geheim2"): 1}
    assert found["asked"] == 3 and found["answered"] == 1 and found["skipped"] == ["Kali"]
    assert {e["kind"] for e in found["errors"]} == {"verbinding"}
    errors = {e["service"]: e["error"] for e in found["errors"]}
    assert set(errors) == {"oud1 (en oud2)", "oud3"}
    assert errors["oud3"].startswith("Time-out: https://oud.example antwoordt niet binnen 8 s")
    # Wat er wel antwoordde, staat er zoals vroeger: van de eerste tegel.
    by = {i["name"]: i for i in found["items"]}
    assert set(by) == {"pve50", "vaultwarden", "oud", "opnsense", "zonder-agent"}
    assert all(i["source"].startswith(f"pve:{cluster}:") for i in found["items"])
    await db.close()


async def test_discover_oud_geheim_sleurt_een_werkende_tegel_niet_mee(authed):
    """Zelfde adres en token-id, maar een oud geheim (of geen insecure) op de tegel met het laagste id: die vraagt
    apart en krijgt zijn eigen fout; de tegel met het goede geheim vindt alles, zoals vroeger."""
    g = await _group(authed)
    oud = await _svc(authed, g, "proxmox", "https://pve50.example.com", name="oud",
                     secrets={"username": "homepage@pve!dash", "password": "oud-geheim"})
    goed = await _svc(authed, g, "proxmox", "https://pve50.example.com", name="goed",
                      secrets={"username": "homepage@pve!dash", "password": "geheim"})
    await _svc(authed, g, "proxmox", "https://pve50.example.com", config={"insecure": True}, name="insecure",
               secrets={"username": "homepage@pve!dash", "password": "geheim"})
    db = await _db()
    found = await discover(db, HttpClients(httpx.MockTransport(Traag())))
    assert found["asked"] == 3 and found["answered"] == 2
    assert [(e["service"], e["error"][:9]) for e in found["errors"]] == [("oud", "Geweigerd")]
    assert found["items"] and all(i["source"].startswith(f"pve:{goed}:") for i in found["items"])
    assert not any(i["source"].startswith(f"pve:{oud}:") for i in found["items"])
    await db.close()


async def test_discover_api_zonder_token_en_node_die_niet_bestaat(authed):
    """Een tegel aan een API zonder token: een fout bij die API (niet "koppel aan je API"). Een tegel met een node die
    niet in de cluster staat (andere nodenamen na een nieuwe cluster): zeggen welke nodes er wel zijn."""
    g = await _group(authed)
    r = await authed.post("/api/apis", json={"name": "Nieuwe cluster", "category": "Proxmox en back-up",
                                             "kind": "proxmox", "url": "https://pve50.example.com", "config": {}})
    assert r.status_code == 201, r.text
    tile = await _svc(authed, g, "link", "https://pve50.example.com", name="cluster")
    assert (await authed.post(f"/api/apis/{r.json()['id']}/tiles", json={"service_ids": [tile]})).json()["changed"] == 1
    await _svc(authed, g, "proxmox", "https://pve50.example.com", config={"node": "pve99"}, name="proxmox99",
               secrets={"username": "homepage@pve!dash", "password": "geheim"})
    db = await _db()
    found = await discover(db, HttpClients(httpx.MockTransport(Traag())))
    assert found["skipped"] == [] and found["items"] == [] and found["answered"] == 1
    errors = {e["service"]: e for e in found["errors"]}
    assert errors["cluster"]["kind"] == "verbinding" and "Nieuwe cluster" in errors["cluster"]["error"]
    assert "heeft nog geen token" in errors["cluster"]["error"]
    assert errors["proxmox99"]["kind"] == "node"
    assert errors["proxmox99"]["error"].startswith("node pve99 staat niet in deze cluster (wel: pve50)")
    await db.close()


async def test_discover_node_tegels_aan_een_api(authed):
    """Node-tegels aan één API uit API-beheer, elk met hun node: één vraag, en elke tegel houdt zijn eigen node."""
    g = await _group(authed)
    r = await authed.post("/api/apis", json={"name": "Cluster", "category": "Proxmox en back-up", "kind": "proxmox",
                                             "url": "https://pve50.example.com", "config": {"insecure": True},
                                             "secrets": {"username": "homepage@pve!dash", "password": "geheim"}})
    assert r.status_code == 201, r.text
    n50 = await _svc(authed, g, "link", "https://pve50.example.com", config={"node": "pve50"}, name="pve50")
    n51 = await _svc(authed, g, "link", "https://pve51.example.com", config={"node": "pve51"}, name="pve51")
    assert (await authed.post(f"/api/apis/{r.json()['id']}/tiles",
                              json={"service_ids": [n50, n51]})).json()["changed"] == 2
    fake = Traag()
    db = await _db()
    found = await discover(db, HttpClients(httpx.MockTransport(fake)))
    assert sum(fake.calls.values()) == 1 and found["asked"] == 1
    # Alles staat op pve50: het komt van de tegel pve50, niets van pve51 (die node kent de nep-cluster niet).
    assert [(e["service"], e["kind"]) for e in found["errors"]] == [("pve51", "node")]
    assert found["items"] and all(i["source"].startswith(f"pve:{n50}:") for i in found["items"])
    await db.close()


async def test_defaults_used_for_login(authed, sshd):  # noqa: F811
    r = await authed.put("/api/ssh/defaults", json={"username": "root", "password": "goed", "auto_sync": True})
    assert r.status_code == 200, r.text
    assert r.json() == {"username": "root", "has_password": True, "key_id": None, "auto_sync": True}
    # Wachtwoord leeg laten = ongewijzigd.
    r = await authed.put("/api/ssh/defaults", json={"username": "root", "auto_sync": True})
    assert r.json()["has_password"]

    r = await authed.post("/api/ssh/hosts", json={"name": "ct", "host": "127.0.0.1", "port": sshd["port"]})
    assert r.status_code == 201, r.text
    assert r.json()["uses_defaults"] and r.json()["username"] == ""
    ws = WS(f"/api/ssh/ws/{r.json()['id']}", _cookie(authed))
    await ws.open()
    await ws.json()
    await ws.json()
    await ws.send_text({"t": "accept"})
    status = await ws.json()
    assert status["t"] == "status" and "root@127.0.0.1" in status["m"]
    assert (await ws.json())["t"] == "ready"
    assert b"welkom root" in await ws.read_until(b"welkom")
    await ws.close()


async def test_snippets(authed):
    assert (await authed.get("/api/ssh/snippets")).json() == []
    body = [{"name": "updates", "command": "apt update && apt list --upgradable", "run": True},
            {"name": "df", "command": "df -h", "run": False}]
    assert (await authed.put("/api/ssh/snippets", json=body)).status_code == 200
    assert (await authed.get("/api/ssh/snippets")).json() == body
    assert (await authed.put("/api/ssh/snippets", json=[{"name": "", "command": "x"}])).status_code == 422
