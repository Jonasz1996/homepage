"""Ronde 13 nr. 9 (en ronde 17 en 18): elke soort monitor van Uptime Kuma (1.23 en 2.0) door de import. Welke een check worden, welke een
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
    "steam": ({"hostname": "10.0.0.6", "port": 27015}, "steam"),
    "mqtt": ({"hostname": "10.0.0.7", "port": 1883, "mqttTopic": "t"}, "mqtt"),
    "kafka-producer": ({"kafkaProducerTopic": "t", "kafkaProducerBrokers": '["10.0.0.12:9092"]'}, "kafka"),
    "sqlserver": ({"databaseConnectionString": "Server=x"}, "sqlserver"),
    "postgres": ({"databaseConnectionString": "postgres://x"}, "postgres"),
    "mysql": ({"databaseConnectionString": "mysql://x"}, "mysql"),
    "mongodb": ({"databaseConnectionString": "mongodb://x"}, "mongodb"),
    "radius": ({"hostname": "10.0.0.8", "port": 1812}, None),
    "redis": ({"databaseConnectionString": "redis://x"}, "redis"),
    "tailscale-ping": ({"hostname": "node"}, None),
    "snmp": ({"hostname": "10.0.0.9", "port": 161}, "snmp"),
    "smtp": ({"hostname": "10.0.0.10", "port": 25}, "tcp"),
    # Ronde 17: Kuma 2.0 kent ook een websocket-upgrade.
    "websocket-upgrade": ({"url": "wss://ha.example/api/websocket"}, "websocket"),
    "rabbitmq": ({"rabbitmqNodes": ["http://10.0.0.11:15672"]}, "rabbitmq"),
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


def test_ronde18_details():
    """Ronde 18 nr. 7: wat er van de nieuwe soorten meekomt."""
    from app.routers.importexport import kuma_check
    assert kuma_check({"type": "sqlserver", "databaseConnectionString":
                       "Data Source=tcp:sql.lan\\SQLEXPRESS,1434;Initial Catalog=x;User Id=sa;Password=geheim"}
                      )["target"] == "sql.lan:1434"
    assert kuma_check({"type": "sqlserver", "databaseConnectionString": "Server=sql.lan;Database=x"})["target"] == "sql.lan"
    assert kuma_check({"type": "sqlserver", "databaseConnectionString": "Password=x"}) is None
    assert kuma_check({"type": "rabbitmq", "rabbitmqNodes": '["https://mq.lan:15671"]'})["target"] == "mq.lan"
    assert kuma_check({"type": "kafka-producer", "kafkaProducerBrokers": ["k1.lan:9093", "k2.lan:9093"]})["target"] == (
        "k1.lan:9093")
    assert kuma_check({"type": "kafka-producer", "kafkaProducerBrokers": ["x y"]}) is None
    snmp = kuma_check({"type": "snmp", "hostname": "sw.lan", "port": 1161, "radiusPassword": "geheim",
                       "snmpOid": "1.3.6.1.2.1.1.5.0", "expectedValue": "core"})
    assert clean_check(snmp) | {} == clean_check({"type": "snmp", "target": "sw.lan:1161", "community": "geheim",
                                                   "oid": "1.3.6.1.2.1.1.5.0", "expect": "core",
                                                   "interval": 60, "down_after": 1})
    smtp = clean_check(kuma_check({"type": "smtp", "hostname": "mail.lan", "port": 587, "smtpSecurity": "starttls"}))
    assert (smtp["target"], smtp["tls"], smtp["starttls"]) == ("mail.lan:587", True, "smtp")
    assert "tls" not in clean_check(kuma_check({"type": "smtp", "hostname": "mail.lan", "smtpSecurity": "nostarttls"}))


@pytest.mark.parametrize(("game", "want"), [("csgo", "steam"), ("Valheim", "steam"), ("rust", "steam"),
                                            ("minecraft", "minecraft"), ("fivem", None)])
def test_gamedig_spellen(game, want):
    """Ronde 19 nr. 5: GameDig met een Source-spel wordt een gameserver-check."""
    from app.routers.importexport import kuma_check
    out = kuma_check({"type": "gamedig", "hostname": "game.lan", "port": 27016, "game": game})
    assert (out or {}).get("type") == want
    if want == "steam":
        assert clean_check(out)["target"] == "game.lan:27016"
