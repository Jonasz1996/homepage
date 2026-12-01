"""Ronde 12 nr. 3: de nodes van een cluster in het mini dashboard van de clustertegel."""
import httpx

from app.integrations.clusterforge import ClusterForge

from .test_clusterforge import BASE, FakeCF, TOKEN

NODES = [
    {"id": "n2", "hostname": "hp2", "cluster_id": None, "online": True},  # cluster_id vult de test in
    {"id": "n1", "hostname": "hp1", "online": False, "status": "offline", "status_label": "Offline", "role": "master",
     "updates_security": 2, "updates": 5, "reboot_required": True, "url": f"{BASE}/nodes/n1"},
    {"id": "n9", "hostname": "elders", "cluster_id": "ander", "online": True},
    {"id": "n3", "hostname": "hp3", "online": True, "maintenance": True},
]


class WithNodes(FakeCF):
    def __init__(self, nodes_status=200):
        super().__init__()
        self.nodes_status = nodes_status
        cid = self.clusters[1]["id"]
        self.nodes = [{**n, "cluster_id": n.get("cluster_id", cid) or cid} for n in NODES]

    def __call__(self, req):
        if req.url.path == "/api/dashboard/v1/nodes":
            if self.nodes_status != 200:
                return httpx.Response(self.nodes_status, json={"message": "stuk"})
            return httpx.Response(200, json=self.nodes)
        return super().__call__(req)


def _cf(fake, cluster="homepage"):
    return ClusterForge(BASE, {"cluster": cluster, "link": "https://cf.example"}, {"token": TOKEN},
                        httpx.AsyncClient(transport=httpx.MockTransport(fake)))


async def test_nodes_van_het_cluster():
    d = await _cf(WithNodes()).detail()
    [t] = [s for s in d["sections"] if s["title"] == "nodes"]
    rows = [[c["v"] for c in r] for r in t["rows"]]
    assert [r[0] for r in rows] == ["hp1", "hp2", "hp3"]  # niet "elders", gesorteerd
    hp1 = t["rows"][0]
    assert hp1[0]["href"] == "https://cf.example/nodes/n1"
    assert (hp1[1]["v"], hp1[1]["level"]) == ("nee", "err")
    assert hp1[4]["level"] == "warn" and (hp1[5]["v"], hp1[5]["level"]) == ("nodig", "warn")
    assert rows[2][1] == "onderhoud" and t["rows"][2][1]["level"] is None


async def test_zonder_nodes_endpoint_of_bij_een_fout_geen_tabel():
    for status in (404, 500):
        d = await _cf(WithNodes(status)).detail()
        assert "nodes" not in [s["title"] for s in d["sections"]]
        assert "VIP's" in [s["title"] for s in d["sections"]]
