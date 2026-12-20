# Bijwerken

Versies volgen [semantic versioning](https://semver.org). Wat er veranderde, staat in de
[changelog](https://github.com/jbogaert-labs/homepage/blob/main/CHANGELOG.md) en in de releasenotes, die het dashboard
ook toont onder *Beheer → Over & updates*.

## Met één klik (Debian-installatie)

*Beheer → Over & updates → Bijwerken naar vX.Y.Z*. De update:

1. maakt een back-up van `/etc/homepage` en de database;
2. haalt de release op uit de repository waar de code vandaan kwam en installeert ze;
3. wacht tot drie minuten op de healthcheck (`/api/healthz`);
4. zet de vorige versie, haar database en de instellingen vanzelf terug als de nieuwe versie niet gezond is.

De knop verschijnt na de eerste update met de installer (`KANAAL=stabiel bash /opt/homepage/deploy/bootstrap.sh`),
die de updatedienst installeert.

## Opdrachtregel (Debian-installatie)

Voer het installatiecommando opnieuw uit, of `bash /opt/homepage/deploy/bootstrap.sh`. `homepage-terugzetten` gaat
terug naar de vorige versie, met de database van vlak voor die update.

## Docker

```bash
cd /opt/homepage    # Windows: cd $env:USERPROFILE\homepage (of je HOMEPAGE_DIR)
docker compose pull && docker compose up -d
```

De database migreert bij het starten. Op een vaste versie blijven: zet `HOMEPAGE_VERSION=v0.10.1` in `.env` (met of zonder `v`). Het
dashboard toont dit commando in plaats van de knop.

## Beheerd door ClusterForge

Draait het dashboard als cluster in ClusterForge, werk dan **niet** bij vanuit het dashboard of met de installer. In
ClusterForge: het homepage-cluster → **Specificatie** → **Wijzigen…** → **Versie van de homepage** (een tag zoals
`v0.9.0`) → **Toepassen**. Herstart daarna op elke node `cf-homepage-api cf-homepage-worker`. *Over & updates* toont
deze stappen met de nieuwste tag ingevuld.
