# Updating

Versions follow [semantic versioning](https://semver.org). What changed is in the
[changelog](https://github.com/jbogaert-labs/homepage/blob/main/CHANGELOG.md) and in the release notes, which the
dashboard also shows under *Manage → About & updates*.

## One click (Debian installation)

*Manage → About & updates → Update to vX.Y.Z*. The update:

1. backs up `/etc/homepage` and the database;
2. fetches the release from the repository the code came from and installs it;
3. waits up to three minutes for the health check (`/api/healthz`);
4. if the new version is not healthy, puts the previous version, its database and the configuration back by itself.

The button appears after the first update with the installer (`KANAAL=stabiel bash /opt/homepage/deploy/bootstrap.sh`),
which installs the update service.

## Command line (Debian installation)

Run the install command again, or `bash /opt/homepage/deploy/bootstrap.sh`. `homepage-terugzetten` goes back to the
previous version with the database from just before that update.

## Docker

```bash
cd /opt/homepage    # Windows: cd $env:USERPROFILE\homepage (or your HOMEPAGE_DIR)
docker compose pull && docker compose up -d
```

The database migrates at start-up. To stay on a version, set `HOMEPAGE_VERSION=v0.10.1` in `.env` (with or without the `v`). The dashboard shows
this command instead of the button.

## Managed by ClusterForge

When the dashboard runs as a ClusterForge cluster, do **not** update from the dashboard or with the installer. In
ClusterForge: the homepage cluster → **Specification** → **Change…** → **Homepage version** (a tag such as `v0.9.0`)
→ **Apply**. Afterwards restart `cf-homepage-api cf-homepage-worker` on each node. *About & updates* shows these
steps with the newest tag filled in.
