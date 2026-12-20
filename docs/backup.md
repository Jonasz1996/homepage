# Backup

What you need to restore the dashboard: the **database** and **`secret.key`** (without it, the stored API keys and
passwords cannot be decrypted).

## Debian installation

- **Every night at 03:30** (`homepage-backup`): a dump of the database in `/var/backups/homepage`, without the log
  lines. The 5 newest are kept.
- **Every 1st of the month at 04:15** (`homepage-backuptest`): the newest dump is restored into a temporary database
  and checked. Test now: `systemctl start homepage-backuptest`. The result is under *Infrastructure → Health*.
- **A copy outside the container**: mount a NAS share, PBS storage or USB disk at `/mnt/homepage-backup` and the
  worker copies the newest dumps there every hour, with `secret.key` encrypted with a passphrase you choose. For a
  Proxmox container:

  ```sh
  pct set <id> -mp0 /mnt/nas/homepage,mp=/mnt/homepage-backup   # on the Proxmox node
  chown homepage: /mnt/homepage-backup                            # in the container
  systemctl restart homepage-worker
  ```

  How to restore is in `LEESMIJ.txt` in that folder.
- **Before every update** the installer makes an extra dump (`voor-update-*.dump`); `homepage-terugzetten` puts back
  the previous version together with that dump.

## Docker

- **Every night after 03:30** the worker makes a dump of the database in the `backups` volume
  (`/var/backups/homepage` in the containers), without the log lines, with the same script as on Debian. The 5 newest
  are kept. *Infrastructure → Health → homepage itself* shows the newest one.
- **Keep `secret.key` somewhere safe**, once: without it the stored API keys and passwords cannot be decrypted.
- **A copy outside the machine** is up to you, for example from cron on the host:

```bash
cd /opt/homepage    # Windows: cd $env:USERPROFILE\homepage (or your HOMEPAGE_DIR)
docker compose cp api:/etc/homepage/secret.key ./secret.key                      # once, keep it safe
docker compose cp worker:/var/backups/homepage ./backups                          # the nightly dumps
docker compose exec -T db pg_dump -U homepage -Fc homepage > homepage-$(date +%F).dump   # or a dump right now
```

Restore (same or new machine, after the install command; the database name, user and TimescaleDB version stay the
same):

```bash
cd /opt/homepage
docker compose stop api worker syslog web
docker compose exec -T db dropdb -U homepage --force --if-exists homepage
docker compose exec -T db createdb -U homepage -T template0 homepage
docker compose exec -T db psql -X -U homepage -d homepage -c "CREATE EXTENSION IF NOT EXISTS timescaledb" -c "SELECT timescaledb_pre_restore()"
docker compose exec -T db pg_restore -U homepage -d homepage --no-owner < homepage-2026-12-01.dump
docker compose exec -T db psql -X -U homepage -d homepage -c "SELECT timescaledb_post_restore()"
# secret.key into the config volume, owned by the user of the app containers (uid 1000):
docker compose run --rm --no-deps --user 0 -v "$PWD/secret.key:/tmp/secret.key:ro" --entrypoint install api \
  -o 1000 -g 1000 -m 600 /tmp/secret.key /etc/homepage/secret.key
docker compose up -d
```

The API runs the database migrations itself when it starts. Something wrong afterwards: *Manage → Crash log* shows the
errors of the API and the worker.

## Your other systems

The dashboard does not back up your VMs and containers itself; it checks that Proxmox and Proxmox Backup Server do:
which guest is in which job, on how many PBS servers, how old the newest backup is, and once a month a real restore
test of a container. See *Infrastructure → Hardware → Backups*.
