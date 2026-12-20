# Configuration

Almost everything is set in the browser: tiles, checks, integrations, alerts, users, appearance and language. Settings
are stored in the database, so they are part of the [backup](backup.md).

## Language

*Settings → Appearance → Language*: your own language, and (for an administrator) the default language of the
installation, which the login screen uses too. A new installation starts in English (`HOMEPAGE_TAAL`).

## Settings in a file

A few settings are read at start-up from the environment: `/etc/homepage/homepage.env` on Debian, `.env` (passed on
in `compose.yaml`) for Docker. Restart the services after a change (`systemctl restart homepage-api
homepage-worker homepage-syslog`, or `docker compose up -d`).

| Variable | Default | Meaning |
|---|---|---|
| `HOMEPAGE_TAAL` | `en` | default language of the installation |
| `HOMEPAGE_TIMEZONE` | `Europe/Brussels` (Docker: `TZ` from `.env`, else `UTC`) | time zone for schedules and reports |
| `HOMEPAGE_NPM_IP` | (empty) | IP of your reverse proxy |
| `HOMEPAGE_TRUSTED_PROXIES` | (empty) | more proxies whose `X-Forwarded-For` counts (IPs or networks, comma-separated) |
| `HOMEPAGE_ALLEEN_VIA_PROXY` | `0` | `1`: the API answers directly only on `/api/healthz`, `/api/ping`, push and webhooks; everything else only via the proxies above (for an API that listens on the network itself, e.g. ClusterForge; the Debian installer's nginx already does this) |
| `HOMEPAGE_SECURITY_CONTACT` | (empty) | `Contact` in `/.well-known/security.txt` (`mailto:` or `https://`); empty = the repository's private advisory form |
| `HOMEPAGE_PUBLIC_URL` | (empty) | the address you open the dashboard on (for the Authentik redirect URI) |
| `HOMEPAGE_LAN_OPEN` | `0` | `1`: the whole LAN may open the dashboard directly |
| `HOMEPAGE_LAN_NETS` | (empty) | extra networks that count as LAN |
| `HOMEPAGE_COOKIE_SECURE` | `auto` | secure cookies: `auto`, `true` or `false` |
| `HOMEPAGE_SESSION_DAYS` | `14` | how long a login lasts |
| `HOMEPAGE_REAUTH_MINUTES` | `15` | how long a 2FA confirmation counts for sensitive actions |
| `HOMEPAGE_SYSLOG_ALLOW` | private ranges | who may send syslog |
| `HOMEPAGE_SYSLOG_KEEP_DAYS` | `30` | how long log lines are kept without TimescaleDB; with TimescaleDB (the Docker image) its own policy of 30 days applies |
| `HOMEPAGE_PUBLIC_IP_CHECK` | `true` | look up the public IP (`false` = never) |
| `HOMEPAGE_RELEASE_REPO` | the code's origin (Docker: the repository the image was built from) | where *About & updates* looks for releases |
| `HOMEPAGE_DOCS_URL` | this site | documentation link in *About & updates* |
| `HOMEPAGE_KOFFIE_URL` | the project's page | "Buy me a coffee" button in *About & updates* (empty = no button) |
| `HOMEPAGE_SPONSOR_URL` | the project's page | "Sponsor on GitHub" button in *About & updates* (empty = no button) |
| `HOMEPAGE_DB_POOL_API` / `_WORKER` / `_SYSLOG` | `20` / `40` / `5` | database connections per service |

## Secrets

API keys and passwords of integrations are encrypted in the database with `secret.key` (in `/etc/homepage`, or the
`config` volume for Docker). Without that file they cannot be read: keep a copy outside the dashboard, see
[Backup](backup.md).

## Outgoing connections

The dashboard only connects to the services you add, plus these optional lookups: GitHub (releases, *About &
updates*), a public IP service, weather (Open-Meteo), security feeds and web push. Each can be switched off; there is
no telemetry.
