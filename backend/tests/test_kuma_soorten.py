"""Ronde 13 nr. 9 (en ronde 17): elke soort monitor van Uptime Kuma (1.23 en 2.0) door de import. Welke een check worden, welke een
gewone tegel zonder check, en dat er geen enkele monitor verdwijnt."""
import json

import pytest

from app.schemas import clean_check
from app.routers.importexport import parse_import, preview_service

URL = "https://app.example"
# soort in Kuma -> (velden van de monitor, soort check hier of None)
SOORTEN = {
    "http": ({"url": URL}, "http"),
    "keyword": ({"url": URL, "keyword": "ok"}, "http"),
    "json-query": ({"url": URL, "jsonPath": "$.status", "expectedValue": "ok"}, "http"),
    "real-browser": ({"url": URL}, "http"),
    "port": ({"hostname": "10.0.0.5", "port": 22}, "tcp"),
    "ping": ({"hostname": "10.0.0.5"}, "ping"),
    "dns": ({"hostname": "example.com", "dns_resolve_type": "AAAA"}, "dns"),
    "push": ({"pushToken": "x"}, "push"),
    "docker": ({"docker_container": "web", "docker_host": 1}, None),
    "grpc-keyword": ({"grpcUrl": "10.0.0.5:50051", "keyword": "SERVING"}, None),
    "gamedig": ({"hostname": "mc", "port": 25565, "game": "minecraft"}, "minecraft"),
    "steam": ({"hostname": "10.0.0.6", "port": 27015}, None),
    "mqtt": ({"hostname": "10.0.0.7", "port": 1883, "mqttTopic": "t"}, "mqtt"),
    "kafka-producer": ({"kafkaProducerTopic": "t"}, None),
    "sqlserver": ({"databaseConnectionString": "Server=x"}, None),
    "postgres": ({"databaseConnectionString": "postgres://x"}, "postgres"),
    "mysql": ({"databaseConnectionString": "mysql://x"}, "mysql"),
    "mongodb": ({"databaseConnectionString": "mongodb://x"}, "mongodb"),
    "radius": ({"hostname": "10.0.0.8", "port": 1812}, None),
    "redis": ({"databaseConnectionString": "redis://x"}, "redis"),
    "tailscale-ping": ({"hostname": "node"}, None),
    "snmp": ({"hostname": "10.0.0.9", "port": 161}, None),
    "smtp": ({"hostname": "10.0.0.10", "port": 25}, None),
    # Ronde 17: Kuma 2.0 kent ook een websocket-upgrade.
    "websocket-upgrade": ({"url": "wss://ha.example/api/websocket"}, "websocket"),
    "rabbitmq": ({"rabbitmqNodes": ["http://10.0.0.11:15672"]}, None),
}


def _backup():
    mons = [{"id": 1, "name": "Groep", "type": "group"}]
    for i, (kind, (velden, _)) in enumerate(SOORTEN.items(), start=2):
        mons.append({"id": i, "name": f"m-{kind}", "type": kind, "interval": 60, "parent": 1, **velden})
    return json.dumps({"version": "2.0.0", "monitorList": mons})


def _tegels():
    [(page, groups)] = parse_import(_backup())
    assert page == "Uptime Kuma" and [g for g, _ in groups] == ["Groep"]
    return {s["name"].removeprefix("m-"): s for s in groups[0][1]}


def test_geen_enkele_monitor_verdwijnt():
    assert set(_tegels()) == set(SOORTEN)


@pytest.mark.parametrize("kind", list(SOORTEN))
def test_soort(kind):
    s = _tegels()[kind]
    want = SOORTEN[kind][1]
    if want is None:
        assert "check" not in s and s["kuma_type"] == kind
        assert "zonder check" in preview_service(s)["skip"]
        return
    # De check moet ook de echte validatie halen, anders valt hij bij het importeren alsnog weg.
    check = clean_check(s["check"])
    assert check["type"] == want
    assert preview_service(s)["check"].startswith(want) and preview_service(s)["skip"] is None
    if want == "http":
        assert s["url"] == URL and check["target"] == URL
