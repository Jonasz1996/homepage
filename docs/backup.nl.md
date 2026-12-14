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

De nachtelijke timers draaien niet in Docker. Maak zelf een back-up van de database en het config-volume, bv. vanuit
cron:

```bash
cd ~/homepage
docker compose exec -T db pg_dump -U homepage -Fc homepage > homepage-$(date +%F).dump
docker compose cp api:/etc/homepage/secret.key ./secret.key   # één keer, en goed bewaren
```

Terugzetten in een nieuwe stack:

```bash
docker compose up -d db
docker compose exec -T db pg_restore -U homepage -d homepage --clean --if-exists < homepage-2026-12-01.dump
docker compose cp ./secret.key api:/etc/homepage/secret.key
docker compose up -d
```

## Je andere systemen

Het dashboard maakt zelf geen back-ups van je VM's en containers; het kijkt na of Proxmox en Proxmox Backup Server dat
doen: welke gast in welke job zit, op hoeveel PBS'en, hoe oud de nieuwste back-up is, en één keer per maand een echte
hersteltest van een container. Zie *Infrastructuur → Hardware → Back-ups* en de
[uitgebreide uitleg](https://github.com/jbogaert-labs/homepage/blob/main/docs/backups.md).
