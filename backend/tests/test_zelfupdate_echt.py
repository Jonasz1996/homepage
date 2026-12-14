"""Client-apps-bundel 14/12: deploy/zelfupdate.sh echt uitvoeren (geen nagebootste stappen), in een tijdelijke map.

Echte git (fetch van een tag uit de eigen origin), echte tar-kopie van de configuratie, echte healthcheck-lus (curl op
een file://-adres) en echt terugdraaien. Alleen install.sh en homepage-terugzetten zijn kleine stand-ins: die bouwen en
migreren de hele homepage en zijn elders getest. Draait alleen als root (chgrp, install -o), dus lokaal, niet in CI.
"""

import grp
import json
import os
import pwd
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "deploy" / "zelfupdate.sh"


def _kan():
    if os.geteuid() != 0 or not shutil.which("git") or not shutil.which("curl"):
        return False
    try:
        grp.getgrnam("homepage")
        pwd.getpwnam("postgres")
    except KeyError:
        return False
    return True


pytestmark = pytest.mark.skipif(not _kan(), reason="alleen als root met groep homepage en gebruiker postgres")

# Stand-in voor install.sh in de nieuwe release: schrijft de draaiende versie zoals de echte, en wijzigt de config.
INSTALL = """#!/usr/bin/env bash
set -e
echo "install.sh ($FAKE_MODE)"
echo "door install.sh veranderd" > "$HOMEPAGE_ZU_CONF/homepage.env"
case "$FAKE_MODE" in
  stuk_voor_db) exit 3 ;;
esac
echo "commit=$(git -C "$HOMEPAGE_ZU_APP" rev-parse HEAD)" > "$HOMEPAGE_ZU_CONF/versie"
case "$FAKE_MODE" in
  ok|ongezond) echo '{"ok": '"$([ "$FAKE_MODE" = ok ] && echo true || echo false)"'}' > "$FAKE_HEALTH" ;;
  stuk_na_db) exit 4 ;;
esac
"""

TERUGZETTEN = """#!/usr/bin/env bash
echo "homepage-terugzetten $*" >> "$FAKE_LOG"
echo '{"ok": true}' > "$FAKE_HEALTH"
"""


def _git(*a, cwd):
    subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True,
                   env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
                        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"})


@pytest.fixture
def omgeving(tmp_path):
    origin = tmp_path / "origin"
    (origin / "deploy").mkdir(parents=True)
    _git("init", "-q", "-b", "main", cwd=origin)
    (origin / "deploy" / "install.sh").write_text("#!/bin/sh\nexit 0\n")
    _git("add", ".", cwd=origin)
    _git("commit", "-qm", "v0.9.0", cwd=origin)
    _git("tag", "v0.9.0", cwd=origin)
    (origin / "deploy" / "install.sh").write_text(INSTALL)
    _git("commit", "-qam", "v0.9.1", cwd=origin)
    _git("tag", "v0.9.1", cwd=origin)
    app = tmp_path / "app"
    _git("clone", "-q", str(origin), str(app), cwd=tmp_path)
    _git("checkout", "-q", "--detach", "v0.9.0", cwd=app)
    prev = subprocess.run(["git", "rev-parse", "HEAD"], cwd=app, capture_output=True, text=True).stdout.strip()
    conf = tmp_path / "etc"
    conf.mkdir()
    (conf / "homepage.env").write_text("ORIGINEEL=1\n")
    (conf / "versie").write_text(f"versie=v0.9.0\ncommit={prev}\n")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "homepage-terugzetten").write_text(TERUGZETTEN)
    (bindir / "homepage-terugzetten").chmod(0o755)
    health = tmp_path / "health.json"
    health.write_text('{"ok": false}')
    env = {**os.environ, "PATH": f"{bindir}:{os.environ['PATH']}", "HOME": str(tmp_path),
           "HOMEPAGE_ZU_DIR": str(tmp_path / "zu"), "HOMEPAGE_ZU_APP": str(app), "HOMEPAGE_ZU_CONF": str(conf),
           "HOMEPAGE_ZU_BK": str(tmp_path / "bk"), "HOMEPAGE_ZU_LOCK": str(tmp_path / "zu.lock"),
           "HOMEPAGE_HEALTH_URL": f"file://{health}", "HOMEPAGE_HEALTH_SEC": "2",
           "FAKE_HEALTH": str(health), "FAKE_LOG": str(tmp_path / "fake.log")}

    def run(tag, mode="ok"):
        r = subprocess.run(["bash", str(SCRIPT), "--tag", tag], env={**env, "FAKE_MODE": mode},
                           capture_output=True, text=True, timeout=60)
        status = json.loads((tmp_path / "zu" / "status.json").read_text())
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=app, capture_output=True, text=True).stdout.strip()
        return r, status, head

    return {"run": run, "prev": prev, "conf": conf, "bk": tmp_path / "bk", "log": tmp_path / "fake.log"}


def test_zelfupdate_lukt(omgeving):
    r, st, head = omgeving["run"]("v0.9.1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert st["toestand"] == "klaar" and st["tag"] == "v0.9.1" and st["van"] == "v0.9.0"
    assert head != omgeving["prev"]
    assert (omgeving["conf"] / "kanaal").read_text().strip() == "stabiel"
    kopie = list(omgeving["bk"].glob("config-voor-zelfupdate-*.tar.gz"))
    assert len(kopie) == 1
    lijst = subprocess.run(["tar", "-tzf", str(kopie[0])], capture_output=True, text=True).stdout
    assert "homepage.env" in lijst


def test_ongezond_na_installeren_draait_terug(omgeving):
    r, st, _ = omgeving["run"]("v0.9.1", "ongezond")
    assert r.returncode == 1
    assert st["toestand"] == "teruggezet" and "niet gezond" in st["bericht"]
    assert "homepage-terugzetten --ja" in omgeving["log"].read_text()
    # De configuratie van voor de update staat terug.
    assert (omgeving["conf"] / "homepage.env").read_text() == "ORIGINEEL=1\n"


def test_installeren_mislukt_na_database_draait_terug(omgeving):
    r, st, _ = omgeving["run"]("v0.9.1", "stuk_na_db")
    assert r.returncode == 1 and st["toestand"] == "teruggezet"
    assert "nadat de database" in st["bericht"]
    assert "homepage-terugzetten --ja" in omgeving["log"].read_text()


def test_installeren_mislukt_voor_database_zet_code_terug(omgeving, tmp_path):
    (tmp_path / "health.json").write_text('{"ok": true}')  # de oude versie draait nog
    r, st, head = omgeving["run"]("v0.9.1", "stuk_voor_db")
    assert r.returncode == 1 and st["toestand"] == "teruggezet"
    assert head == omgeving["prev"]
    assert (omgeving["conf"] / "homepage.env").read_text() == "ORIGINEEL=1\n"
    assert not omgeving["log"].exists()  # geen database terugzetten nodig


def test_onbekende_tag_verandert_niets(omgeving):
    r, st, head = omgeving["run"]("v9.9.9")
    assert r.returncode == 1 and st["toestand"] == "mislukt" and st["stap"] == "ophalen"
    assert head == omgeving["prev"]
