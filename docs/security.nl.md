# Beveiliging

## Een kwetsbaarheid melden

Open **geen** publiek issue voor beveiligingsproblemen. Meld ze privé via GitHub: *Security → Report a vulnerability*
op de repository. Vermeld wat er geraakt is (versie, plugin, adres), hoe je het nabootst en wat de gevolgen zijn. Je
krijgt binnen 7 dagen een eerste antwoord.

Alleen de nieuwste release krijgt beveiligingsfixes. Bijwerken doe je via *Beheer → Over & updates* (zie
[Bijwerken](updating.md)).

## Hoe het dashboard zichzelf beschermt

- **Lokaal inloggen werkt altijd**: wachtwoord plus 2FA. Authentik/OIDC is een aanvulling en vervangt het nooit.
- **Buitenmodus**: van buitenaf blijven de terminal, updates, acties en downloads dicht tenzij je ze aanzet, en ze
  vragen altijd een echte login.
- **Geheimen** (API-sleutels, SSH-sleutels, TOTP) zijn versleuteld met `/etc/homepage/secret.key`. Bewaar een kopie
  (zie [Back-up](backup.md)); elke node van een cluster heeft hetzelfde bestand nodig.
- **Zelfupdate** draait als root, maar aanvaardt alleen een releasetag en haalt altijd op van de eigen `origin`.
- **Alleen-lezen API-tokens** voor scripts en andere apps; acties vragen een recente 2FA-bevestiging en komen in het
  auditlog.
- `/.well-known/security.txt` staat er met het contact uit `HOMEPAGE_SECURITY_CONTACT`.

## Achter een reverse proxy

Algemene hardening (TLS, HSTS, cipher-volgorde, firewall) hoort in je reverse proxy of platform, één keer voor alle
apps. Het dashboard stuurt **zelf geen** `Strict-Transport-Security`, zodat de header nooit dubbel staat: zet HSTS aan
in je proxy.

Zeg het dashboard welke proxy het mag vertrouwen, zodat sessies en het auditlog het adres van de bezoeker tonen:

| Instelling | Betekenis |
|---|---|
| `HOMEPAGE_NPM_IP` | Adres(sen) van je reverse proxy, gescheiden door komma's |
| `HOMEPAGE_TRUSTED_PROXIES` | Extra vertrouwde proxy's of netwerken (CIDR) |
| `HOMEPAGE_ALLEEN_VIA_PROXY=1` | Weiger verzoeken die niet via een vertrouwde proxy komen |
| `HOMEPAGE_PUBLIC_URL` | Publieke basis-URL, voor de redirect-URI van Authentik |
