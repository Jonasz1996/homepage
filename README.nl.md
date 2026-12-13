# homepage (Nederlands)

Een self-hosted homelab-dashboard: tegels voor al je diensten met live status en grafieken, API-widgets per dienst,
een SSH-terminal in de browser, centrale syslog, back-ups, meldingen en veel meer, helemaal vanuit de browser beheerd.

![Dashboard met voorbeeldgegevens](docs/screenshots/dashboard.png)

- **Volledige handleiding**: [docs/handleiding.md](docs/handleiding.md) (elke functie, installeren, bijwerken,
  draaiboeken).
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
- **Bijwerken**: Beheer → Over & updates → Bijwerken (eerst een back-up, automatisch terug als de healthcheck faalt).
  Beheerd door ClusterForge: bijwerken in ClusterForge, het venster toont de stappen.
- **Taal**: Engels (standaard) en Nederlands, per gebruiker te kiezen in Instellingen → Weergave → Taal.
- **Privacy**: geen telemetrie, geen analytics, geen tracking. Het dashboard praat alleen met wat je zelf instelt,
  plus optionele opzoekingen die je kan uitzetten (releases op GitHub, publiek IP, weer, beveiligingsfeeds).
- **Beveiliging**: meld een kwetsbaarheid privé, zie [SECURITY.md](SECURITY.md).
- **Wijzigingen**: [CHANGELOG.md](CHANGELOG.md), versies volgens semver.
