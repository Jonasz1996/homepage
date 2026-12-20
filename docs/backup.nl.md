# Back-up

Wat je nodig hebt om het dashboard terug te zetten: de **database** en **`secret.key`** (zonder die sleutel zijn de
bewaarde API-sleutels en wachtwoorden niet te ontcijferen).

## Debian-installatie

- **Elke nacht om 03:30** (`homepage-backup`): een dump van de database in `/var/backups/homepage`, zonder de
  logregels. De 5 nieuwste blijven.
- **Elke 1e van de maand om 04:15** (`homepage-backuptest`): de nieuwste dump wordt teruggezet in een tijdelijke
  database en nagekeken. Meteen testen: `systemctl start homepage-backuptest`. Het resultaat staat onder
  *Infrastructuur → Gezondheid*.
- **Een kopie buiten de container**: koppel een NAS-share, PBS-opslag of USB-schijf aan `/mnt/homepage-backup`, en de
  worker zet er elk uur de nieuwste dumps neer, met `secret.key` versleuteld met een wachtzin die je zelf kiest. Voor
  een Proxmox-container:

  ```sh
  pct set <id> -mp0 /mnt/nas/homepage,mp=/mnt/homepage-backup   # op de Proxmox-node
  chown homepage: /mnt/homepage-backup                            # in de container
  systemctl restart homepage-worker
  ```

  Hoe je terugzet, staat in `LEESMIJ.txt` in die map.
- **Voor elke update** maakt de installer een extra dump (`voor-update-*.dump`); `homepage-terugzetten` zet de vorige
  versie terug samen met die dump.

## Docker

- **Elke nacht na 03:30** maakt de worker een dump van de database in het volume `backups` (`/var/backups/homepage`
  in de containers), zonder de logregels, met hetzelfde script als op Debian. De 5 nieuwste blijven. *Infrastructuur →
  Gezondheid → homepage zelf* toont de nieuwste.
- **Bewaar `secret.key` op een veilige plek**, één keer: zonder dat bestand zijn de bewaarde API-sleutels en
  wachtwoorden onleesbaar.
- **Een kopie buiten de machine** regel je zelf, bv. vanuit cron op de host:

```bash
cd /opt/homepage    # Windows: cd $env:USERPROFILE\homepage (of je HOMEPAGE_DIR)
docker compose cp api:/etc/homepage/secret.key ./secret.key                      # één keer, en goed bewaren
docker compose cp worker:/var/backups/homepage ./backups                          # de nachtelijke dumps
docker compose exec -T db pg_dump -U homepage -Fc homepage > homepage-$(date +%F).dump   # of nu meteen een dump
```

Terugzetten (dezelfde of een nieuwe machine, na het installatiecommando; databasenaam, gebruiker en versie van
TimescaleDB blijven gelijk):

```bash
cd /opt/homepage
docker compose stop api worker syslog web
docker compose exec -T db dropdb -U homepage --force --if-exists homepage
docker compose exec -T db createdb -U homepage -T template0 homepage
docker compose exec -T db psql -X -U homepage -d homepage -c "CREATE EXTENSION IF NOT EXISTS timescaledb" -c "SELECT timescaledb_pre_restore()"
docker compose exec -T db pg_restore -U homepage -d homepage --no-owner < homepage-2026-12-01.dump
docker compose exec -T db psql -X -U homepage -d homepage -c "SELECT timescaledb_post_restore()"
# secret.key in het config-volume, eigendom van de gebruiker van de app-containers (uid 1000):
docker compose run --rm --no-deps --user 0 -v "$PWD/secret.key:/tmp/secret.key:ro" --entrypoint install api \
  -o 1000 -g 1000 -m 600 /tmp/secret.key /etc/homepage/secret.key
docker compose up -d
```

De API voert de databasemigraties zelf uit bij het starten. Loopt er daarna iets mis: *Beheer → Crashlog* toont de
fouten van de API en de worker.

## Je andere systemen

Het dashboard maakt zelf geen back-ups van je VM's en containers; het kijkt na of Proxmox en Proxmox Backup Server dat
doen: welke gast in welke job zit, op hoeveel PBS'en, hoe oud de nieuwste back-up is, en één keer per maand een echte
hersteltest van een container. Zie *Infrastructuur → Hardware → Back-ups* en de
[uitgebreide uitleg](https://github.com/jbogaert-labs/homepage/blob/main/docs/backups.md).
