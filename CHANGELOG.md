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

[Unreleased]: https://github.com/jbogaert-labs/homepage/compare/v0.9.0...HEAD
[0.9.0]: https://github.com/jbogaert-labs/homepage/releases/tag/v0.9.0
