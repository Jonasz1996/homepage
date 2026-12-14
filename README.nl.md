# homepage (Nederlands)

**[Documentation](https://docs.jbogaert.be/homepage/)**

Een self-hosted homelab-dashboard: tegels voor al je diensten met live status en grafieken, API-widgets per dienst,
een SSH-terminal in de browser, centrale syslog, back-ups, meldingen en veel meer, helemaal vanuit de browser beheerd.

![Dashboard met voorbeeldgegevens](docs/screenshots/dashboard.png)

<details><summary>Korte rondleiding (GIF, 18 s)</summary>

![Rondleiding: tegels, een tweede pagina met een tegel die down is, alleen problemen, zoeken op tag](docs/screenshots/demo.gif)

</details>

- **Volledige handleiding**: [docs/handleiding.md](docs/handleiding.md) (elke functie, installeren, bijwerken,
  draaiboeken).
- **Documentatiesite** (Engels en Nederlands: installeren, configuratie, back-up, bijwerken, beveiliging, FAQ): bron
  in [`docs/`](docs/) (`pagina.md` + `pagina.nl.md`, `mkdocs.yml` in de root), nagekeken met `mkdocs build --strict` en
  centraal gepubliceerd.
- **Snel installeren** op een lege Debian 12/13-container, als root:

  ```bash
  apt update && apt install -y curl && bash <(curl -fsSL https://raw.githubusercontent.com/Jonasz1996/homepage/nieuwste/deploy/bootstrap.sh)
  ```

- **Met Docker** (images op GHCR, amd64 en arm64), op elke host met Docker en de Compose-plugin:

  ```bash
  curl -fsSL https://raw.githubusercontent.com/Jonasz1996/homepage/main/deploy/docker/install.sh | bash
  ```

  Maakt `./homepage` met `docker-compose.yml` en een `.env` met een willekeurig databasewachtwoord, start alles en
  toont het adres en de setup-code. Bijwerken: `docker compose pull && docker compose up -d`.
- **Demodata** om eerst rond te kijken (op een lege installatie): `docker compose exec api python -m app.demo
  --target http://api:8000/api/ping`, of in de container `cd /opt/homepage/backend && sudo -u homepage ../.venv/bin/python -m app.demo`.
  Twee pagina's met verzonnen diensten, een week checks en één tegel die down is.
- **Bijwerken**: Beheer → Over & updates → Bijwerken (eerst een back-up, automatisch terug als de healthcheck faalt).
  Beheerd door ClusterForge: bijwerken in ClusterForge, het venster toont de stappen.
- **Taal**: Engels (standaard) en Nederlands, per gebruiker te kiezen in Instellingen → Weergave → Taal.
- **Privacy**: geen telemetrie, geen analytics, geen tracking. Het dashboard praat alleen met wat je zelf instelt,
  plus optionele opzoekingen die je kan uitzetten (releases op GitHub, publiek IP, weer, beveiligingsfeeds).
- **Beveiliging**: meld een kwetsbaarheid privé, zie [SECURITY.md](SECURITY.md).
- **Wijzigingen**: [CHANGELOG.md](CHANGELOG.md), versies volgens semver.
- **Licentie**: [GNU AGPL v3.0](LICENSE). Je mag de code gebruiken, aanpassen en delen; bied je een aangepaste versie
  als dienst aan voor anderen, dan moet je hen ook de broncode geven.
