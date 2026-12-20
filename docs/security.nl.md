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

## Thuis of van buitenaf

Een paar beveiligingen hangen af van waar een verzoek vandaan komt. **Van buitenaf** is: een verzoek via Cloudflare,
een verzoek met vervalste Cloudflare-headers, of een publiek IP-adres. Al de rest telt als **thuis**: de privé-reeksen
(10/8, 172.16/12, 192.168/16), 100.64.0.0/10 (Tailscale) en IPv6 ULA, plus de netwerken die je toevoegt onder ⚿ →
*Van buitenaf*.

- **Je eigen publieke IP** telt alleen als thuis als je het aanzet (⚿ → *Van buitenaf*). Standaard staat het uit:
  achter CGNAT of een gedeeld adres hebben vreemden hetzelfde publieke IP. Installaties van vóór 0.11 houden hun
  instelling.
- **Een onbekende afzender telt als van buitenaf.** Is het adres van de bezoeker niet bekend, dan behandelt het
  dashboard het verzoek als van buitenaf: het gateway-adres van Docker (een IPv6-verbinding naar een container zonder
  IPv6, of elke verbinding onder Docker Desktop), of een vertrouwde proxy die geen `X-Forwarded-For` meegaf.
- **Thuis zonder login** (⚿ → *Aanmelden*) betekent: elk toestel op je LAN of VPN gebruikt het dashboard als de eerste
  beheerder, terminal en bestanden inbegrepen. Kies het alleen op een netwerk waar je elk toestel vertrouwt.
