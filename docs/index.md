# homepage

A self-hosted dashboard for your homelab: tiles for all your services with live status and latency charts, per-service
API widgets, a browser SSH terminal, central syslog, backups, alerts and much more. Everything is edited in the
browser; there is no YAML to maintain.

![Dashboard with demo data](assets/screenshots/dashboard.png)

## Where to start

- [Installation](install.md): Docker Compose in one line, or a Debian container or VM.
- [Configuration](configuration.md): what you set in the GUI, and the few settings in a file.
- [Backup](backup.md): what is backed up, where, and how to restore it.
- [Updating](updating.md): the one-click update, Docker, and installations managed by ClusterForge.
- [FAQ](faq.md).

## Principles

- **Your data stays home.** No telemetry, no analytics, no tracking. The dashboard only talks to what you configure,
  plus optional lookups you can switch off (GitHub releases, public IP, weather, security feeds).
- **Local login always works.** Account with password and two-factor authentication; single sign-on with Authentik is
  an addition, never a replacement.
- **English and Dutch.** Language per user, a default per installation; a new language is one translation file.

The full manual with every feature is in Dutch for now:
[docs/handleiding.md](https://github.com/jbogaert-labs/homepage/blob/main/docs/handleiding.md).

Licensed under the [GNU AGPL v3.0](https://github.com/jbogaert-labs/homepage/blob/main/LICENSE).
