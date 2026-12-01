"""Ronde 14 nr. 1: een onverwachte fout (een bug) die we opvangen om het dashboard heel te houden, staat toch in de
log, één keer per plek en soort."""
import logging

from app.integrations import base
from app.integrations.base import log_unexpected
from app.monitoring import integrationchecks as ic


def test_een_keer_per_plek(caplog, monkeypatch):
    monkeypatch.setattr(base, "_unexpected", set())
    with caplog.at_level(logging.WARNING, logger="homepage.integrations"):
        for _ in range(3):
            try:
                {}["weg"]
            except KeyError as e:
                log_unexpected("proef", e)
        log_unexpected("andere plek", ValueError("x"))
    msgs = [r.getMessage() for r in caplog.records]
    assert msgs == ["Onverwachte fout in proef: KeyError", "Onverwachte fout in andere plek: ValueError"]
    assert caplog.records[0].exc_info


def test_check_met_bug_in_de_log(caplog, monkeypatch):
    monkeypatch.setattr(base, "_unexpected", set())
    with caplog.at_level(logging.WARNING, logger="homepage.integrations"):
        out = ic._internal(TypeError("kapot"))
    assert not out.ok and "TypeError" in out.error
    assert "Onverwachte fout in check: TypeError" in caplog.text
