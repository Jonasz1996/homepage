# homepage

A self-hosted homelab dashboard: tiles for all your services with live status and latency charts, per-service API
widgets, a browser SSH terminal, central syslog, backups, alerts and much more, managed entirely from the browser.
Inspired by homepage.dev, but everything is edited in the GUI instead of YAML.

![Dashboard with demo data](docs/screenshots/dashboard.png)

*Demo data, no real infrastructure. The interface is available in English and Dutch; not every window is translated
yet (see [Languages](#languages)).*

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

On an empty Debian 12/13 container or VM (for example a Proxmox LXC: unprivileged, `nesting=1`, 2 cores, 4 GB RAM,
32 GB disk), as root:

```bash
apt update && apt install -y curl && bash <(curl -fsSL https://raw.githubusercontent.com/Jonasz1996/homepage/nieuwste/deploy/bootstrap.sh)
```

The script installs PostgreSQL, TimescaleDB, nginx and the app, and prints a **setup code** for the first account.
Put the dashboard behind your reverse proxy (for example Nginx Proxy Manager with websockets on) and open it by its
name. Pass the IP of your reverse proxy on the first run: `NPM_IP=<ip> bash <(curl ...)`.

A Docker Compose setup with images on GHCR is being prepared.

## Updating

- **One click**: *Manage → About & updates → Update to vX.Y.Z*. It backs up `/etc/homepage` and the database,
  installs the release, waits for the health check and rolls back automatically if the new version is not healthy.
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
- English documentation is being written alongside the translation of the app.

## Privacy

No telemetry, no analytics and no tracking. The dashboard only contacts what you configure (your services, APIs and
notification servers) plus a few optional lookups that you can switch off: the GitHub Releases check of *About &
updates* (plugin), your public IP (Cloudflare 1.1.1.1), weather (Open-Meteo) and the security feeds of the security
plugins. Secrets such as API keys are stored encrypted in your own database.

## Security

Please report vulnerabilities privately, see [SECURITY.md](SECURITY.md). Do not open a public issue for them.

## License

To be decided by the maintainer before the public release.
