# Installation

Two ways: Docker Compose on any host, or the installer for an empty Debian container or VM. Both end with a **setup
code** for the first account (user name, password and two-factor authentication).

## Docker Compose

Requirements: Docker with the Compose plugin, amd64 or arm64.

```bash
curl -fsSL https://raw.githubusercontent.com/Jonasz1996/homepage/main/deploy/docker/install.sh | bash
```

The script creates `./homepage` with `docker-compose.yml` and a `.env` file with a random database password, pulls the
images from GHCR, starts them and prints the address and the setup code. Options, set before `bash`:

| Variable | Default | Meaning |
|---|---|---|
| `DIR` | `./homepage` | where the files go |
| `HOMEPAGE_VERSION` | `latest` | image tag, e.g. `v0.9.0` |
| `HTTP_PORT` | `8080` | port of the web interface |
| `HOMEPAGE_TAAL` | `en` | default language (`en`, `nl`) |

By hand: download [`docker-compose.yml`](https://github.com/Jonasz1996/homepage/blob/main/docker-compose.yml) and
[`deploy/docker/env.example`](https://github.com/Jonasz1996/homepage/blob/main/deploy/docker/env.example) as `.env`,
set `POSTGRES_PASSWORD`, then `docker compose up -d`. The setup code is in `docker compose logs api`.

The stack: TimescaleDB (PostgreSQL 17), `api`, `worker` (checks, alerts, scheduled jobs), `syslog` (port 514 udp/tcp)
and `web` (nginx, port 8080). Data lives in the volumes `db`, `config` and `backups`.

## Debian container or VM

Requirements: an empty Debian 12 or 13, for example a Proxmox LXC (unprivileged, `nesting=1`), 2 cores, 4 GB RAM,
32 GB disk. As root:

```bash
apt update && apt install -y curl && bash <(curl -fsSL https://raw.githubusercontent.com/Jonasz1996/homepage/main/deploy/bootstrap.sh)
```

The installer sets up PostgreSQL with TimescaleDB, nginx, the app (in `/opt/homepage`, settings in `/etc/homepage`)
and the nightly backup. It asks which channel you want: `stabiel` (the latest release, recommended) or `nieuwste`
(the newest build). Run the same command again to update.

Useful options: `NPM_IP=<ip>` (the address of your reverse proxy), `KANAAL=stabiel` or `KANAAL=nieuwste`.

## Behind a reverse proxy

Put the dashboard behind your reverse proxy (for example Nginx Proxy Manager) with websockets on, and open it by its
name. Tell the dashboard the proxy's address (`NPM_IP` for the Debian installer, `HOMEPAGE_NPM_IP` in `.env` for
Docker): then only the proxy and your LAN can reach it directly, and it knows which requests come from outside.
From outside, the terminal, updates, actions and downloads stay closed without a full login.

- **Security headers only in the dashboard.** The dashboard's own nginx sets `Content-Security-Policy`,
  `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`, `Cross-Origin-Opener-Policy` and
  `X-Content-Type-Options`. Don't add them again on the proxy host (in NPM: no `add_header` for these under
  *Advanced*): two values give the browser `DENY, SAMEORIGIN` or two CSPs. HSTS is the exception: the dashboard does
  not send it, so switch it on in the proxy (see [Security](security.md)). To hide NPM's own
  `Server: openresty`, put `more_clear_headers Server;` under *Advanced*.
- **Sign-in with Authentik.** Fill *Base URL* in *Security → Authentik* with the address you open
  (`https://homepage.example.com`), or set `HOMEPAGE_PUBLIC_URL`; then the redirect URI is always https.
- **Your own `location /` in NPM.** A custom `location /` under *Advanced* replaces NPM's own proxy headers. Add
  `proxy_set_header X-Real-IP $remote_addr; proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
  proxy_set_header X-Forwarded-Proto $scheme;` to it, or every session shows NPM's address (*Attention* warns).
  `HOMEPAGE_NPM_IP` may list several addresses for an NPM pair (`192.0.2.5,192.0.2.6`).
- **Several proxies** (a load balancer, a second NPM): list them in `HOMEPAGE_TRUSTED_PROXIES`
  (comma-separated IPs or networks) so sessions and the audit log show the visitor's address, not the proxy's.

## First steps

1. Open the address, enter the setup code, choose a user name and password and scan the QR code with an
   authenticator app.
2. Add services: *Manage → Import* (homepage.dev `services.yaml`, Dashy, Homer, Homarr, Glance, Uptime Kuma), or
   the **+** in edit mode.
3. Optional: try the [demo data](faq.md#can-i-try-it-with-demo-data) first.
