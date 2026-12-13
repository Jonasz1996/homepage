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

The nightly timers do not run in Docker. Back up the database and the config volume yourself, for example from cron:

```bash
cd ~/homepage
docker compose exec -T db pg_dump -U homepage -Fc homepage > homepage-$(date +%F).dump
docker compose cp api:/etc/homepage/secret.key ./secret.key   # once, keep it somewhere safe
```

Restore into a fresh stack:

```bash
docker compose up -d db
docker compose exec -T db pg_restore -U homepage -d homepage --clean --if-exists < homepage-2026-12-01.dump
docker compose cp ./secret.key api:/etc/homepage/secret.key
docker compose up -d
```

## Your other systems

The dashboard does not back up your VMs and containers itself; it checks that Proxmox and Proxmox Backup Server do:
which guest is in which job, on how many PBS servers, how old the newest backup is, and once a month a real restore
test of a container. See *Infrastructure → Hardware → Backups*.
