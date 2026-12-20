# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions follow
[Semantic Versioning](https://semver.org/spec/v2.0.0.html):

- **MAJOR** for changes that need manual action or break compatibility (configuration, API),
- **MINOR** for new features and plugins,
- **PATCH** for fixes.

Each release is published by hand in the GitHub web interface with `docs/releases/vX.Y.Z.md` (or else its section in
this file) as notes; `.github/workflows/release.yml` checks them when the release is published. The dashboard shows them under
*Manage → About & updates*. A detailed per-feature history (in Dutch) is shown in the app under *What's new*.

## [Unreleased]

## [0.11.0] - 2026-12-19

Release notes: [docs/releases/v0.11.0.md](docs/releases/v0.11.0.md).

### Added
- *Manage → Crash log*: every error with a traceback from the API, the worker and the syslog receiver in one place,
  masked. Export as JSON (the secrets the dashboard knows are removed too), clear, switch off and choose how many to
  keep. One click opens a bug report on GitHub with the version, the installation and the kind of error filled in.
- *About & updates*: installed and latest version side by side, a live update log while the self-update runs, a clear
  warning for ClusterForge clusters and a link to the crash log.
- Docker: a nightly backup of the database in the `backups` volume (the 5 newest are kept), made by the worker with
  the same script as on Debian, and a healthcheck for the worker on its heartbeat.
- A CI workflow on every push and pull request (ruff, frontend tests, svelte-check, build, docs, scripts, images) and
  Dependabot.

### Changed
- The installers download `compose.yaml` of the release that matches the images (the version pinned in `.env`, else
  the latest release) instead of `main`, and keep the previous file as `compose.yaml.previous`.
- "Your own public IP counts as home" is off by default; existing installations keep their setting.
- The self-signed certificate of the Docker installer is valid 825 days (Apple devices refuse longer ones) and is
  renewed by the installer when it is about to expire.
- Docker images know their own repository, so *About & updates* finds the releases.
- Without `TZ` in `.env`, compose uses UTC instead of Europe/Brussels.

### Fixed
- A webhook with an unexpected JSON body (a `heartbeat` or `monitor` that is not an object) gave an error and the
  alert was lost.
- *Can't sign in?* showed a command that does not exist in Docker; it now shows `docker compose exec api python -m
  app.beheer`.
- *What's new* pointed Docker users to `homepage-terugzetten`.
- The Docker restore steps in *Backup* were incomplete (the `api` container did not exist yet, and `secret.key` ended up
  owned by root).
- A few texts were still Dutch only.
- The self-update, bootstrap and rollback scripts no longer add a `safe.directory` line to root's `.gitconfig` on every
  run.

### Security
- A request whose real source is unknown counts as outside: the Docker gateway address (an IPv6 connection to a
  container without IPv6, or Docker Desktop) and a trusted reverse proxy that did not pass on `X-Forwarded-For`.
- Names, addresses and paths in translated texts with markup are escaped (`tHtml`); a test keeps it that way.
- The release check also refuses Tailscale/CGNAT addresses, IPv6 ULA and internal host names in release notes.

## [0.10.2] - 2026-12-19

Release notes: [docs/releases/v0.10.2.md](docs/releases/v0.10.2.md).

### Fixed
- Very long alert texts (from a webhook, a syslog line or a service's error message) could keep the API and the worker
  busy for seconds to minutes on installations that are not in Dutch. Translation of backend text is now bounded, and
  alerts from webhooks and syslog are shown as they were received.
- Docker images are now also tagged with the release tag including the `v` (`v0.10.2` next to `0.10.2`), as the docs,
  `.env` and *About & updates* already told you to pin.
- Badges and the Atom feed of the status page follow the language (`?taal=` or the default language) instead of being
  Dutch only.
- The notifications panel and the "Reconnect" button of the file editor were still Dutch only.
- Docs: the Docker commands in *Updating* and *Backup* use `/opt/homepage` (the installer's directory), the FAQ no
  longer says that not every window is translated, and two links that only worked for the maintainer are gone.

### Security
- Turning ntfy off, sending it to another server or topic, raising its threshold, turning security alerts off or
  changing the quiet hours now asks for a fresh 2FA code and leaves an alert, like turning a webhook off. The same
  goes for turning WAN alerts off or pointing them at another IP.
- The cooldown of a log rule now counts per sender IP instead of per host name in the message, so a sender cannot
  bypass it by changing names. When a host name arrives from a different IP than before, the alert shows that IP.

### Changed
- A release now requires `ruff check` to pass. The backend passes it again.
- The ntfy plugin description no longer assumes ClusterForge.
- New `CONTRIBUTING.md` with the development setup, the checks and the language conventions.

## [0.10.1] - 2026-12-17

Release notes: [docs/releases/v0.10.1.md](docs/releases/v0.10.1.md).

### Changed
- The whole interface is now bilingual (English and Dutch), including the welcome screen after installation or a
  factory reset, the terminal and file browser, updates, health, security and audit log, API management, the tile
  editor, the search bar, exposure, the check from outside, logs, timeline and weekly report, appearance and the
  remaining settings windows. The note "not every window is translated yet" is gone.
- The SSH terminal opens its websocket with the page language, so its messages follow the chosen language.

### Fixed
- Self-healing marked a failed attempt red only when the server answered in Dutch.
- Cancelling the 2FA confirmation was not recognised in the emergency plan and cron job windows when the page was in
  English.
- The status page settings used a local variable that hid the translation function.

## [0.10.0] - 2026-12-16

Release notes: [docs/releases/v0.10.0.md](docs/releases/v0.10.0.md).

### Added
- Installer v2 (`curl -fsSL https://docs.jbogaert.be/homepage/install.sh | bash`): requirements table, port checks for
  the web interface and syslog, a choice of default language, optional HTTPS with a self-signed certificate
  (`--https`, `--renew-cert`), and restoring an account that cannot sign in (`--reset-admin`).
- The `web` image serves https on port 443 when a certificate is mounted in `/etc/homepage-tls`.
- Backend translations: error messages, Attention, the setup check, exposure, the emergency plan, terminal messages,
  `homepage-beheer` and alerts to ntfy and web push follow the language of the page (or the default language).
  Catalogue in `backend/app/vertalingen/en.json`; `backend/scripts/i18n_backend.py` lists missing texts.

### Changed
- Dates and times follow the chosen language instead of always Belgian Dutch.
- About 70 more windows of the web interface are translated (English and Dutch). The remaining ones follow in the
  next release.

## [0.9.0] - 2026-12-14

First public release. Release notes: [docs/releases/v0.9.0.md](docs/releases/v0.9.0.md). Everything built before
this version (dashboard, monitoring, integrations, operations, alerts, security; see the README) is part of it; the
lists below are what changed while preparing the public release.

### Added
- About & updates plugin: running version, GitHub releases with notes, one-click self-update with backup, health
  check and automatic rollback; ClusterForge installations get exact update steps instead.
- Multilingual interface (English and Dutch) with translation files, a language per user and a default per
  installation.
- Public README, Dutch README, SECURITY.md, issue templates and this changelog.
- License: GNU AGPL v3.0 (`LICENSE`).
- Sponsor and Buy me a coffee buttons under *Manage → About & updates*; an "Experimental" label on plugins that
  are not stable yet.
- Publication to jbogaert-labs/homepage as one clean release commit (`.github/workflows/publiceer.yml`, dry run by
  default), with `.publicignore`, `.release-allow` and the public `release.yml` (images to GHCR, docs to Pages).
- New README landing page (English and Dutch) with screenshots from demo data in `docs/assets/screenshots/`.
- Docker Compose installation with images on GHCR (`homepage` and `homepage-web`, amd64 and arm64), a one-line
  installers for Linux and Windows (`curl -fsSL https://docs.jbogaert.be/homepage/install.sh | bash`,
  `irm https://docs.jbogaert.be/homepage/install.ps1 | iex`) that check the requirements, create `.env` with random
  secrets and update when run again, and a workflow that publishes images for `main` and every `v*` tag. About &
  updates shows the `docker compose pull` command on Docker installations.
- Demo data (`python -m app.demo`) and `e2e/demo/run.sh`, which makes the README screenshots and the demo GIF from it.
- The start screen (greeting, date, status line, search, notifications, page buttons) is translated.
- Documentation site in English and Dutch (`docs/`, MkDocs, `page.md` + `page.nl.md`): installation, configuration,
  backup, updating, security and FAQ; published centrally, no Pages workflow in this repository.

### Changed
- No personal domains, IP addresses or homelab defaults in the code; examples use `example.com`. The ntfy server, the
  calendar (ICS) address and the certificate-monitoring domain are now configuration.
- The full Dutch manual moved from README.md to docs/handleiding.md.

### Fixed
- Fresh installations require sign-in with 2FA by default, also on the LAN; existing installations that never chose
  keep "no login at home".
- The installer no longer writes a default reverse-proxy address: `HOMEPAGE_NPM_IP` stays empty unless you give one.
- The Debian install command fetches `main` instead of the stale `nieuwste` branch.
- The dashboard no longer sends `Strict-Transport-Security` itself: the reverse proxy sets it for all apps, so the
  header is never sent twice.
- Sign-in screen (first account, 2FA enrolment, account recovery), confirmation and 2FA prompts and close buttons are
  translated.
- Proxmox API tokens with trailing whitespace no longer fail with `LocalProtocolError`; invalid headers get a clear
  message.
- Health: one malformed disk report no longer hides the whole node; nodes without a confirmed SSH host key are listed.
- Capacity: shared storage (PBS, NFS, ...) is listed once instead of once per node.
- ClusterForge app tiles without a cluster reference take the node count from the cluster with the same name.
- After an update the dashboard offers to reload; the service-worker cache name carries the app version.
- Authentik redirect URI stays https behind a reverse proxy on the LAN (also without the bundled nginx); new
  *Base URL* field and `HOMEPAGE_PUBLIC_URL`.
- Sessions and the audit log show the visitor's address instead of the proxy's (`HOMEPAGE_NPM_IP`,
  `HOMEPAGE_TRUSTED_PROXIES`); *Attention* warns when an unknown proxy forwards requests.
- Daily Authentik client-secret check retries once and no longer alarms without a known redirect URI.
- ClusterForge: requests are shared, cached for 10 s, limited to 3 at a time and back off on HTTP 429; app tiles take
  the node count from their cluster and hide placeholder versions such as `local`.
- A tile that is down while its API reports healthy shows both, each with its source.
- *What's new* no longer comes back after a reload or a language switch.
- More of the dashboard follows the language (tiles, greeting line, connection banners, *What's new*).
- A worker slot held by an idle database session with no worker alive is released (ClusterForge); *Attention* and
  `/api/healthz` say when the worker waits for it.
- *Attention* warns when the reverse proxy does not pass the visitor's address; `HOMEPAGE_NPM_IP` accepts a list.
- The running version comes from the code on every node, also without `/etc/homepage/versie`.

### Security
- `Cross-Origin-Opener-Policy: same-origin`; no version in the `Server` header (nginx and uvicorn). Security headers
  are set only by the dashboard: don't add them again on the reverse proxy.
- The API can refuse direct (non-proxy) access over plain http (`HOMEPAGE_ALLEEN_VIA_PROXY=1`); *Attention* warns
  when the dashboard is opened directly without TLS while a proxy is configured.
- `/.well-known/security.txt` (RFC 9116) with the repository's private advisory form or `HOMEPAGE_SECURITY_CONTACT`.
- Syslog over TCP closes connections from senders outside `HOMEPAGE_SYSLOG_ALLOW` immediately (they used to stay
  open), and accepts at most 512 at a time.
- Unsafe API requests that a browser marks as `Sec-Fetch-Site: cross-site` are refused, on top of the existing
  custom-header check.

[Unreleased]: https://github.com/jbogaert-labs/homepage/compare/v0.11.0...HEAD
[0.11.0]: https://github.com/jbogaert-labs/homepage/compare/v0.10.2...v0.11.0
[0.10.2]: https://github.com/jbogaert-labs/homepage/compare/v0.10.1...v0.10.2
[0.10.1]: https://github.com/jbogaert-labs/homepage/compare/v0.10.0...v0.10.1
[0.10.0]: https://github.com/jbogaert-labs/homepage/compare/v0.9.0...v0.10.0
[0.9.0]: https://github.com/jbogaert-labs/homepage/releases/tag/v0.9.0
