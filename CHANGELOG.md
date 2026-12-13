# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions follow
[Semantic Versioning](https://semver.org/spec/v2.0.0.html):

- **MAJOR** for changes that need manual action or break compatibility (configuration, API),
- **MINOR** for new features and plugins,
- **PATCH** for fixes.

Each release on GitHub copies its section from this file as release notes; the dashboard shows them under
*Manage → About & updates*. A detailed per-feature history (in Dutch) is shown in the app under *What's new*.

## [Unreleased]

### Added
- About & updates plugin: running version, GitHub releases with notes, one-click self-update with backup, health
  check and automatic rollback; ClusterForge installations get exact update steps instead.
- Multilingual interface (English and Dutch) with translation files, a language per user and a default per
  installation.
- Public README, Dutch README, SECURITY.md, issue templates and this changelog.
- Docker Compose installation with images on GHCR (`homepage` and `homepage-web`, amd64 and arm64), a one-line
  installer (`deploy/docker/install.sh`) and a workflow that publishes images for `main` and every `v*` tag. About &
  updates shows the `docker compose pull` command on Docker installations.

### Changed
- No personal domains, IP addresses or homelab defaults in the code; examples use `example.com`. The ntfy server, the
  calendar (ICS) address and the certificate-monitoring domain are now configuration.
- The full Dutch manual moved from README.md to docs/handleiding.md.
