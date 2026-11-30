"""Ronde 10 nr. 5: sjablonen voor Speedtest Tracker, Gitea/Forgejo en Vaultwarden, op echte antwoorden."""
from datetime import datetime, timedelta, timezone

from app.integrations.calls import fields_of
from app.integrations.templates import TEMPLATES, match


def _call(key, name):
    return next(c for c in TEMPLATES[key]["calls"] if c["name"] == name)


def _vals(fields):
    return {f["label"]: f["value"] for f in fields}


def test_speedtest():
    data = {"data": {"id": 9, "ping": 12.4, "download_bits_human": "912.31 Mbps", "upload_bits_human": "48.9 Mbps",
                     "created_at": (datetime.now(timezone.utc) - timedelta(minutes=30)).isoformat()}}
    out = fields_of(data, _call("speedtest", "laatste meting"))
    v = _vals(out)
    assert v["down"] == "912.31 Mbps" and v["up"] == "48.9 Mbps" and v["ping"] == "12.4 ms"
    assert "geleden" in v["gemeten"]
    slow = fields_of({"data": {"ping": 200}}, _call("speedtest", "laatste meting"))
    assert next(f for f in slow if f["label"] == "ping")["level"] == "err"


def test_gitea():
    repos = [{"name": "homepage", "open_issues_count": 3}, {"name": "cssthema", "open_issues_count": 1}]
    assert _vals(fields_of(repos, _call("gitea", "repo's"))) == {"repo's": 2, "open issues": 4}
    assert _vals(fields_of({"version": "1.22.3"}, _call("gitea", "versie"))) == {"versie": "1.22.3"}


def test_vaultwarden():
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    assert "geleden" in _vals(fields_of(now, _call("vaultwarden", "leeft")))["antwoordt"]
    assert _vals(fields_of("1.32.5", _call("vaultwarden", "versie"))) == {"versie": "1.32.5"}


def test_herkend_aan_de_naam():
    class S:
        def __init__(self, name, url):
            self.name, self.url, self.icon, self.type = name, url, None, "link"
    assert match(S("Speedtest", "https://speedtest.jbogaert.be")) == "speedtest"
    assert match(S("Forgejo", "https://git.jbogaert.be")) == "gitea"
    assert match(S("Vaultwarden", "https://vw.jbogaert.be")) == "vaultwarden"
    assert match(S("VaultX", "http://192.168.115.160")) == "vaultx"
