"""De Docker-bestanden: compose, Dockerfile, entrypoints en de installer van één regel."""
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def test_compose_diensten():
    c = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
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
    inst = (ROOT / "deploy" / "docker" / "install.sh").read_text()
    assert "openssl rand" in inst and "docker compose pull" in inst and ".env exists, kept" in inst
    env = (ROOT / "deploy" / "docker" / "env.example").read_text()
    assert "POSTGRES_PASSWORD=\n" in env


def test_ghcr_workflow():
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "docker.yml").read_text())
    assert wf["permissions"]["packages"] == "write"
    stappen = wf["jobs"]["image"]["steps"]
    push = next(s for s in stappen if s.get("uses", "").startswith("docker/build-push-action"))
    assert "pull_request" in push["with"]["push"]
