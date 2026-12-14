# homepage

A self-hosted homelab dashboard: live status of all your services, API mini dashboards, a browser SSH terminal,
central syslog, backups and alerts, all managed from the browser.

**[Documentation](https://docs.jbogaert.be/homepage/)** · [💬 Questions & ideas](https://github.com/orgs/jbogaert-labs/discussions) · [☕ Buy me a coffee](https://buymeacoffee.com/BMC_LINK)

**Linux** (Docker; installs Docker first if it is missing):

```bash
curl -fsSL https://docs.jbogaert.be/homepage/install.sh | bash
```

**Windows** (Docker Desktop, PowerShell):

```powershell
irm https://docs.jbogaert.be/homepage/install.ps1 | iex
```

Run the same command again to update: your `.env` with its secrets is kept.

## Requirements

Measured on a fresh Debian 13 container after installing and setting up: about 300 MB RAM in use and 1.8 GB disk.

**Without optional components** (tiles, checks, alerts, a few integrations; plugins off):

| | Minimum | Recommended |
|---|---|---|
| CPU | 1 core, amd64 or arm64 | 2 cores |
| RAM | 512 MB | 1 GB |
| Free disk | 3 GB | 5 GB |
| Software | Linux with Docker Engine and Compose v2, or Windows 10/11 with Docker Desktop (WSL 2) | Current Docker version |

**With everything** (all plugins, central syslog from many machines, SSH terminals, months of check and metric
history):

| | Minimum | Recommended |
|---|---|---|
| CPU | 2 cores | 4 cores |
| RAM | 1 GB | 2 GB |
| Free disk | 10 GB | 20 GB |

The installers check CPU, RAM and disk against the first table: below the minimum they stop, below the recommended
value they warn. The native installer for an empty Debian container (below) builds the app during the first
installation: keep 2 GB RAM free for that step. In a ClusterForge cluster each node needs about the same, plus
150-250 MB for PostgreSQL/Patroni.

![Dashboard with demo data](docs/screenshots/dashboard.png)

<details><summary>Short tour (GIF, 18 s)</summary>

![Tour: tiles, a second page with a tile that is down, problems only, search by tag](docs/screenshots/demo.gif)

</details>

*Demo data, no real infrastructure (`python -m app.demo`, see [Demo data](#demo-data)). The interface is available in
English and Dutch; not every window is translated yet (see [Languages](#languages)).*

## Features

- **Dashboard editing in the browser**: pages, groups and tiles with drag and drop; import from homepage.dev,
  Uptime Kuma, Dashy, Homarr, Glance and Homer.
- **Monitoring**: HTTP(S), TCP, TLS, ping, DNS, databases, MQTT, push checks and more, with uptime and latency history
  (PostgreSQL + TimescaleDB), certificate expiry and a public status page with badges.
- **Integrations with mini dashboards**: Proxmox VE, Proxmox Backup Server, Nginx Proxy Manager, AdGuard Home,
  OPNsense, Cloudflare, Home Assistant, Zabbix, Authentik, Portainer, ClusterForge and your own REST/GraphQL calls.
- **Operations**: SSH terminal and file browser, cron jobs across machines, apt updates with rollback, runbooks,
  configuration diffs, central rsyslog with a log viewer, backup coverage and monthly restore tests.
- **Alerts**: notification centre, web push on your phone and ntfy; "Attention" shows everything that is wrong now.
- **Security**: local login with 2FA (always available), optional Authentik (OIDC / forward auth), read-only accounts,
  audit log, "outside" mode that closes the terminal, updates and actions when you connect from the internet.
- **Plugins**: optional features (widgets, security feeds, search, About & updates, ...) that you switch on or off.
- **About & updates**: see the running version, new releases with their notes, and update with one click (backup
  first, automatic rollback if the health check fails).

## Quick start

### Docker Compose

Use the one-line installer above. It puts `compose.yaml` and a `.env` with random secrets (chmod 600) in
`/opt/homepage` (Windows: `%USERPROFILE%\homepage`), pulls the images from GHCR (amd64 and arm64), starts them and
prints the URL and the **setup code** for the first account. Options: `HOMEPAGE_DIR`, `HTTP_PORT`, `HOMEPAGE_TAAL`
(`en`/`nl`) and `NONINTERACTIVE=1` (install Docker without asking). By hand: download `compose.yaml` and
`deploy/docker/env.example` (as `.env`), set `POSTGRES_PASSWORD`, then `docker compose up -d`. Syslog listens on port
514 (udp/tcp), the web UI on 8080.

### Debian container or VM

On an empty Debian 12/13 container or VM (for example a Proxmox LXC: unprivileged, `nesting=1`, 2 cores, 2 GB RAM
for the first installation, 5 GB disk; see [Requirements](#requirements)), as root:

```bash
apt update && apt install -y curl && bash <(curl -fsSL https://raw.githubusercontent.com/Jonasz1996/homepage/main/deploy/bootstrap.sh)
```

The script installs PostgreSQL, TimescaleDB, nginx and the app, and prints a **setup code** for the first account.
Put the dashboard behind your reverse proxy (for example Nginx Proxy Manager with websockets on) and open it by its
name. Pass the IP of your reverse proxy on the first run: `NPM_IP=<ip> bash <(curl ...)`.

## Updating

- **One click**: *Manage → About & updates → Update to vX.Y.Z*. It backs up `/etc/homepage` and the database,
  installs the release, waits for the health check and rolls back automatically if the new version is not healthy.
- **Docker**: `docker compose pull && docker compose up -d` (pin a version with `HOMEPAGE_VERSION` in `.env`); the
  database migrates at start-up. The window shows this command instead of the button.
- **Command line**: run the same bootstrap command again, or `homepage-terugzetten` to go back to the previous version.
- **Managed by ClusterForge**: the button is disabled; update in ClusterForge (cluster → Specification → Change… →
  Homepage version → Apply). The About & updates window shows the exact steps.

Versions follow [semantic versioning](https://semver.org); see [CHANGELOG.md](CHANGELOG.md) and the release notes.

## Languages

English (default) and Dutch. Each user picks a language under *Settings → Appearance → Language*; an administrator sets
the default for the installation there (or `HOMEPAGE_TAAL=nl` in `/etc/homepage/homepage.env`). Adding a language is
one file: copy `frontend/src/lib/i18n/en.json` to `<code>.json` and translate it.

## Documentation

- [Full manual (Dutch)](docs/handleiding.md): every feature, installation, updating and runbooks.
- Topics: [checks](docs/checks.md), [integrations](docs/integraties.md), [notifications](docs/meldingen.md),
  [Authentik](docs/authentik.md), [backups](docs/backups.md), [status page](docs/statuspagina.md),
  [public endpoints and API tokens](docs/api.md), [importing](docs/importeren.md),
  [ClusterForge](docs/clusterforge.md).
- Documentation site in English and Dutch (installation, configuration, backup, updating, security, FAQ): source in
  [`docs/`](docs/) (`page.md` + `page.nl.md`, `mkdocs.yml` in the root), checked with `mkdocs build --strict` and
  published centrally.

## Demo data

Want to look around before adding your own services? On an empty installation:

```bash
docker compose exec api python -m app.demo --target http://api:8000/api/ping     # Docker
cd /opt/homepage/backend && sudo -u homepage ../.venv/bin/python -m app.demo       # Debian container
```

It adds two pages with made-up services (`example.com`), a week of check history and one tile that is down. Delete
the pages when you are done. The screenshots and the GIF above are made from this data with
[`e2e/demo/run.sh`](e2e/demo/run.sh).

## Privacy

No telemetry, no analytics and no tracking. The dashboard only contacts what you configure (your services, APIs and
notification servers) plus a few optional lookups that you can switch off: the GitHub Releases check of *About &
updates* (plugin), your public IP (Cloudflare 1.1.1.1), weather (Open-Meteo) and the security feeds of the security
plugins. Secrets such as API keys are stored encrypted in your own database.

## Security

Please report vulnerabilities privately, see [SECURITY.md](SECURITY.md). Do not open a public issue for them.

## License

[GNU Affero General Public License v3.0](LICENSE) (AGPL-3.0-only). You may use, change and share the code; if you
run a changed version as a service for others, you must offer them its source code too.

## About this project

Built by a sysadmin as a homelab hobby, developed with the help of AI (Claude) and tested daily on a multi-node Proxmox cluster.
