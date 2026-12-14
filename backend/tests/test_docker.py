"""De Docker-bestanden: compose, Dockerfile, entrypoints en de installer van één regel."""
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]


def test_compose_diensten():
    c = yaml.safe_load((ROOT / "compose.yaml").read_text())
    assert set(c["services"]) == {"db", "api", "worker", "syslog", "web"}
    assert c["services"]["db"]["environment"]["TIMESCALEDB_TELEMETRY"] == "off"
    assert c["services"]["worker"]["command"] == "worker" and c["services"]["worker"]["healthcheck"]["disable"]
    assert "ghcr.io/" in c["services"]["api"]["image"] and "ghcr.io/" in c["services"]["web"]["image"]
    # Geen standaardwachtwoord: zonder POSTGRES_PASSWORD start compose niet.
    assert ":?" in c["services"]["db"]["environment"]["POSTGRES_PASSWORD"]


def test_dockerfile_doelen_en_gebruiker():
    df = (ROOT / "Dockerfile").read_text()
    for stage in ("AS frontend", "AS app", "AS web"):
        assert stage in df
    assert "USER homepage" in df and "HOMEPAGE_BEHEERD_DOOR=docker" in df


def test_entrypoints():
    app = (ROOT / "deploy" / "docker" / "app-entrypoint.sh").read_text()
    assert "alembic upgrade head" in app and "app.monitoring.worker" in app and "app.syslog.server" in app
    web = (ROOT / "deploy" / "docker" / "web-entrypoint.sh").read_text()
    assert "api:8000" in web


def test_installer_een_regel():
    """Vaste regel (Jonas 14/12): docs/install.sh en docs/install.ps1, op docs.jbogaert.be/<repo>/."""
    sh = (ROOT / "docs" / "install.sh").read_text()
    assert sh.startswith("#!/usr/bin/env bash") and "set -euo pipefail" in sh
    for need in ("get.docker.com", "/dev/tty", "NONINTERACTIVE", "compose version", "compose.yaml",
                 "/opt/${REPO}", "install -m 600", "compose pull", "compose up -d", "jbogaert-labs"):
        assert need in sh, need
    assert "if [ -f .env ]" in sh  # een bestaande .env nooit overschrijven
    ps = (ROOT / "docs" / "install.ps1").read_text()
    for need in ("RandomNumberGenerator", "winget install -e --id Docker.DockerDesktop", "Test-Path $envFile",
                 "USERPROFILE", "compose.yaml", "docker compose pull", "Start-Process"):
        assert need in ps, need
    env = (ROOT / "deploy" / "docker" / "env.example").read_text()
    assert "POSTGRES_PASSWORD=\n" in env
    # Alleen docs.jbogaert.be van het eigen domein, geen interne adressen.
    for text in (sh, ps):
        assert not re.search(r"192\.168\.|(?<![\d.])10\.\d+\.\d+\.\d+", text)
        assert set(re.findall(r"[a-z0-9.-]*jbogaert\.be", text)) <= {"docs.jbogaert.be"}


def test_vereisten_zelfde_waarden():
    """De tabel in README.md en docs/install(.nl).md gebruikt dezelfde waarden als de scripts."""
    sh = (ROOT / "docs" / "install.sh").read_text()
    ps = (ROOT / "docs" / "install.ps1").read_text()
    waarden = {k: int(re.search(rf"^{k}=(\d+)", sh, re.M).group(1))
               for k in ("MIN_RAM_MB", "REC_RAM_MB", "MIN_DISK_GB", "REC_DISK_GB")}
    assert f"$MinRamMB = {waarden['MIN_RAM_MB']}; $RecRamMB = {waarden['REC_RAM_MB']}" in ps
    assert f"$MinDiskGB = {waarden['MIN_DISK_GB']}; $RecDiskGB = {waarden['REC_DISK_GB']}" in ps
    def mb(n: int) -> str:
        return f"{n // 1024} GB" if n % 1024 == 0 else f"{n} MB"
    # De eerste tabel (zonder optionele onderdelen) is wat de scripts controleren.
    ram = f"| {mb(waarden['MIN_RAM_MB'])} | {mb(waarden['REC_RAM_MB'])} |"
    schijf = f"| {waarden['MIN_DISK_GB']} GB | {waarden['REC_DISK_GB']} GB |"
    for f in ("README.md", "docs/install.md", "docs/install.nl.md"):
        text = (ROOT / f).read_text()
        eerste = text[text.index("| RAM |"):][:200]
        assert ram in eerste and schijf in eerste, f


@pytest.mark.skipif(not shutil.which("shellcheck"), reason="shellcheck niet geïnstalleerd")
def test_install_sh_shellcheck():
    r = subprocess.run(["shellcheck", "-S", "warning", str(ROOT / "docs" / "install.sh")],
                       capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stdout


def test_ghcr_workflow():
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "docker.yml").read_text())
    assert wf["permissions"]["packages"] == "write"
    stappen = wf["jobs"]["image"]["steps"]
    push = next(s for s in stappen if s.get("uses", "").startswith("docker/build-push-action"))
    assert "pull_request" in push["with"]["push"]
