# homepage

Een self-hosted dashboard voor je homelab: tegels voor al je diensten met live status en grafieken, API-widgets per
dienst, een SSH-terminal in de browser, centrale syslog, back-ups, meldingen en veel meer. Alles stel je in vanuit de
browser; er is geen YAML om bij te houden.

![Dashboard met voorbeeldgegevens](assets/screenshots/dashboard.png)

## Waar begin je

- [Installatie](install.md): Docker Compose in één regel, of een Debian-container of -VM.
- [Configuratie](configuration.md): wat je in de browser instelt, en de paar instellingen in een bestand.
- [Back-up](backup.md): wat er bewaard wordt, waar, en hoe je het terugzet.
- [Bijwerken](updating.md): bijwerken met één klik, Docker, en installaties die ClusterForge beheert.
- [FAQ](faq.md).

## Uitgangspunten

- **Je gegevens blijven thuis.** Geen telemetrie, geen analytics, geen tracking. Het dashboard praat alleen met wat
  je zelf instelt, plus optionele opzoekingen die je kan uitzetten (releases op GitHub, publiek IP, weer,
  beveiligingsfeeds).
- **Lokaal aanmelden werkt altijd.** Een account met wachtwoord en tweestapsverificatie; single sign-on met Authentik
  komt erbij, nooit in de plaats.
- **Engels en Nederlands.** Een taal per gebruiker en een standaardtaal per installatie; een nieuwe taal is één
  vertaalbestand.

De volledige handleiding met elke functie:
[docs/handleiding.md](https://github.com/jbogaert-labs/homepage/blob/main/docs/handleiding.md).

Licentie: [GNU AGPL v3.0](https://github.com/jbogaert-labs/homepage/blob/main/LICENSE).
