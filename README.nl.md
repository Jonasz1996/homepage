# homepage (Nederlands)

**[Documentation](https://docs.jbogaert.be/homepage/)** · [💬 Vragen & ideeën](https://github.com/orgs/jbogaert-labs/discussions) · [☕ Buy me a coffee](https://buymeacoffee.com/BMC_LINK)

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
  apt update && apt install -y curl && bash <(curl -fsSL https://raw.githubusercontent.com/Jonasz1996/homepage/main/deploy/bootstrap.sh)
  ```

- **Met Docker** (één regel; installeert Docker eerst als het ontbreekt):

  ```bash
  curl -fsSL https://docs.jbogaert.be/homepage/install.sh | bash
  ```

  Windows (Docker Desktop, PowerShell): `irm https://docs.jbogaert.be/homepage/install.ps1 | iex`.
  Zet `compose.yaml` en een `.env` met willekeurige geheimen (chmod 600) in `/opt/homepage`, start alles en toont het
  adres en de setup-code. Bijwerken: hetzelfde commando opnieuw (de `.env` blijft).
- **Vereisten** (gemeten: ~300 MB RAM en 1,8 GB schijf na installeren en inrichten). Zonder optionele onderdelen:
  minimum 1 kern amd64/arm64, 512 MB RAM, 3 GB vrije schijf; aanbevolen 2 kernen, 1 GB RAM, 5 GB. Met alles (alle
  plugins, centrale syslog, maanden geschiedenis): minimum 2 kernen, 1 GB RAM, 10 GB; aanbevolen 4 kernen, 2 GB RAM,
  20 GB. Software: Linux met Docker Engine en Compose v2, of Windows 10/11 met Docker Desktop (WSL 2). De installers
  controleren de eerste waarden; de Debian-installer heeft bij de eerste installatie 2 GB vrij RAM nodig (bouwen).
  Zie [docs/install.nl.md](docs/install.nl.md).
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

## Over dit project

Gebouwd door een sysadmin als homelab-hobby, ontwikkeld met hulp van AI (Claude) en dagelijks getest op een Proxmox-cluster met meerdere nodes.
