<p align="center">
  <img src="docs/assets/logo.svg" alt="Homepage" width="96">
</p>

<h1 align="center">Homepage</h1>

<p align="center">
  <b>Een dashboard voor je homelab: live statustegels voor al je diensten, plus gezondheid, capaciteit, updates en beveiliging in één oogopslag.</b><br>
  <a href="README.md">English</a> · Nederlands
</p>

<p align="center">
  <a href="https://github.com/jbogaert-labs/homepage/releases"><img src="https://img.shields.io/github/v/release/jbogaert-labs/homepage?include_prereleases" alt="Release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/jbogaert-labs/homepage" alt="Licentie"></a>
  <!-- Aan na de beveiligingstestronde:
  <a href="https://scorecard.dev/viewer/?uri=github.com/jbogaert-labs/homepage"><img src="https://api.scorecard.dev/projects/github.com/jbogaert-labs/homepage/badge" alt="OpenSSF Scorecard"></a>
  <a href="https://github.com/jbogaert-labs/homepage/actions/workflows/codeql.yml"><img src="https://github.com/jbogaert-labs/homepage/actions/workflows/codeql.yml/badge.svg" alt="CodeQL"></a>
  <a href="https://www.bestpractices.dev/projects/PROJECT_ID"><img src="https://www.bestpractices.dev/projects/PROJECT_ID/badge" alt="OpenSSF Best Practices"></a>
  -->
</p>

<p align="center">
  <a href="https://docs.jbogaert.be/homepage/nl/"><b>📖 Documentatie</b></a> ·
  <a href="https://github.com/orgs/jbogaert-labs/discussions">💬 Vragen &amp; ideeën</a> ·
  <a href="https://github.com/sponsors/Jonasz1996">💖 Sponsor</a> ·
  <a href="https://buymeacoffee.com/jbogaertlabs">☕ Koop me een koffie</a>
</p>

<p align="center">
  <img src="docs/assets/screenshots/dashboard.png" alt="Homepage-dashboard" width="900">
</p>

<details>
<summary>Meer screenshots</summary>

| | |
|---|---|
| ![Aandacht](docs/assets/screenshots/attention.png) | ![Schijfgezondheid](docs/assets/screenshots/disk-health.png) |
| ![Tijdlijn](docs/assets/screenshots/timeline.png) | ![CVE-radar](docs/assets/screenshots/cve-radar.png) |

</details>

> [!WARNING]
> **Vroeg stadium.** Homepage is elke dag mijn eigen startpagina, maar het is jonge software. Sommige integraties en plugins zijn **experimenteel**. Reken op ingrijpende wijzigingen voor v1.0.

## Belangrijkste functies

- **Live tegels** voor je diensten en servers, met status, versie en kerncijfers uit hun API's.
- **Aandacht**: één lijst met wat down is, verouderd of bijna vol.
- **Gezondheid en capaciteit**: schijfgezondheid (SMART), opslag- en verbruikstrends.
- **Tijdlijn** van updates, storingen en wijzigingen, en een **CVE-radar** voor de software die je draait.
- **Webterminal** en cron-overzicht voor je hosts (optioneel, alleen voor beheerders).
- **Plugins en huisstijl**: thema's, je eigen logo, extra integraties.
- **Installeerbare webapp** met pushmeldingen. Lokaal inloggen met MFA, SSO (OIDC) als optionele extra.
- Engelse en Nederlandse interface, ingebouwd **Over & updates**.

## Snel starten

**Linux** (Debian, Ubuntu, Proxmox LXC, … met of zonder Docker):
```bash
curl -fsSL https://docs.jbogaert.be/homepage/install.sh | bash
```

**Windows** (PowerShell, Docker Desktop):
```powershell
irm https://docs.jbogaert.be/homepage/install.ps1 | iex
```

Het script controleert je systeem, biedt aan Docker te installeren, maakt een `.env` met willekeurige geheimen en start Homepage.
Hetzelfde commando opnieuw draaien werkt het bij; je `.env` wordt nooit overschreven.
Open daarna de URL die het toont en maak het eerste beheerdersaccount aan met de setupcode die het toont.

## Vereisten

| | Minimum | Aanbevolen |
|---|---|---|
| CPU | 1 kern (amd64 of arm64) | 2 kernen |
| RAM | 512 MB | 1 GB |
| Schijf | 3 GB | 5 GB |
| Software | Docker 24+ met Compose v2 |  |

## Andere manieren om te installeren

- **Docker Compose met de hand**: download [`compose.yaml`](compose.yaml) en [`deploy/docker/env.example`](deploy/docker/env.example) (bewaar als `.env`), vul de geheimen in, `docker compose up -d`. Zie [Installatie](https://docs.jbogaert.be/homepage/nl/install/).
- **Hoge beschikbaarheid met ClusterForge**: installeer Homepage als app op een ClusterForge-cluster van 3 nodes. Zie [ClusterForge](https://github.com/jbogaert-labs/clusterforge).

## Documentatie

[Installatie](https://docs.jbogaert.be/homepage/nl/install/) ·
[Configuratie](https://docs.jbogaert.be/homepage/nl/configuration/) ·
[Back-up](https://docs.jbogaert.be/homepage/nl/backup/) ·
[Bijwerken](https://docs.jbogaert.be/homepage/nl/updating/) ·
[Beveiliging](https://docs.jbogaert.be/homepage/nl/security/)

## Beveiliging

Een kwetsbaarheid gevonden? Open er **geen** publieke issue voor. Meld ze privé zoals beschreven in [SECURITY.md](SECURITY.md).

## Steun het project

Homepage is gratis. Heb je er iets aan, dan kun je me [💖 sponsoren op GitHub](https://github.com/sponsors/Jonasz1996) of [☕ een koffie trakteren](https://buymeacoffee.com/jbogaertlabs). Zo blijven de updates komen.

## Over dit project

Gebouwd door een sysadmin als homelabhobby, ontwikkeld met hulp van AI (Claude) en dagelijks getest op een Proxmox-cluster met meerdere nodes.
De code is grotendeels "vibe-coded" met Claude: ik ontwerp, test en draai het, de AI schrijft de meeste code. Bekijk het zoals je elk jong project zou bekijken voor je het belangrijke gegevens toevertrouwt.

## Licentie

[GNU AGPL-3.0](LICENSE). Je mag het gebruiken, aanpassen en delen; bied je een aangepaste versie aan als dienst, dan moet je je wijzigingen ook delen.
