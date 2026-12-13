"""Testronde 30/11: Proxmox-tegels van Z2mini en ultra7plus toonden "nodes 0/1, CPU —" terwijl ze draaiden."""

import httpx

from app.integrations.proxmox import Proxmox


def _px(resources, status=None, calls=None):
    def handler(req: httpx.Request) -> httpx.Response:
        if calls is not None:
            calls.append(req.url.path)
        if req.url.path == "/api2/json/cluster/resources":
            return httpx.Response(200, json={"data": resources})
        node = req.url.path.removeprefix("/api2/json/nodes/").removesuffix("/status")
        if status and node in status:
            return httpx.Response(200, json={"data": status[node]})
        return httpx.Response(595, text="no route to host")
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return Proxmox("https://192.168.40.50:8006", {"node": "z2mini"}, {"username": "h@pve!d", "password": "x"}, client)


def _fields(out):
    return {f["label"]: f["value"] for f in out}


async def test_node_unknown_maar_status_antwoordt():
    res = [{"type": "node", "node": "z2mini", "status": "unknown"},
           {"type": "lxc", "vmid": 105, "node": "z2mini", "status": "running"}]
    status = {"z2mini": {"uptime": 86400, "cpu": 0.12, "cpuinfo": {"cpus": 8},
                         "memory": {"used": 8e9, "total": 32e9}}}
    got = _fields(await _px(res, status).summary())
    assert "nodes" not in got
    assert got["CPU"] == "12%" and got["RAM"] == "25%"
    nodes = (await _px(res, status).detail())["sections"][0]
    assert nodes["title"] == "nodes"
    assert "online" in str(nodes["rows"][0]) and "12%" in str(nodes["rows"][0])


async def test_status_onbereikbaar_maar_gasten_draaien():
    res = [{"type": "node", "node": "z2mini", "status": "unknown", "cpu": 0.3},
           {"type": "qemu", "vmid": 100, "node": "z2mini", "status": "running"}]
    got = _fields(await _px(res).summary())
    assert "nodes" not in got
    assert got["CPU"] == "30%"  # geen maxcpu: het gemiddelde


async def test_echt_offline_blijft_offline():
    calls = []
    res = [{"type": "node", "node": "z2mini", "status": "offline"},
           {"type": "lxc", "vmid": 105, "node": "z2mini", "status": "stopped"}]
    got = _fields(await _px(res, calls=calls).summary())
    assert got["nodes"] == "0/1" and got["CPU"] == "—"
    assert "/api2/json/nodes/z2mini/status" in calls


async def test_online_node_geen_extra_call():
    calls = []
    res = [{"type": "node", "node": "z2mini", "status": "online", "cpu": 0.5, "maxcpu": 4, "mem": 1, "maxmem": 4}]
    got = _fields(await _px(res, calls=calls).summary())
    assert got["CPU"] == "50%"
    assert calls == ["/api2/json/cluster/resources"]
