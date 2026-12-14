# FAQ

## Stuurt het iets naar de ontwikkelaar?

Nee. Geen telemetrie, geen analytics, geen crashrapporten. Zie
[Uitgaande verbindingen](configuration.md#uitgaande-verbindingen).

## Kan ik het uitproberen met demodata?

Ja, op een lege installatie:

```bash
docker compose exec api python -m app.demo --target http://api:8000/api/ping          # Docker
cd /opt/homepage/backend && sudo -u homepage ../.venv/bin/python -m app.demo          # Debian
```

Twee pagina's met verzonnen diensten, een week checks en één tegel die down is. Verwijder de pagina's als je klaar
bent.

## Al mijn tegels staan op down

Het dashboard checkt diensten op hun adres. Staan alle tegels tegelijk op down, dan kan het dashboard zelf je netwerk
waarschijnlijk niet bereiken of geen namen opzoeken: kijk de DNS-server van de container na (`pct set <id>
--nameserver <je DNS>`) en *Infrastructuur → Gezondheid*.

## Authenticator-app of wachtwoord kwijt

Als root op de server: `homepage-beheer 2fa-reset` of `homepage-beheer wachtwoord` (`homepage-beheer gebruikers`
toont de accounts). Met Docker: `docker compose exec api python -m app.beheer 2fa-reset`. Op de inlogpagina staat
ook *Wachtwoord vergeten of kan niet inloggen?*, dat een code voor een beheerder geeft.

## Kan ik single sign-on gebruiken?

Ja, met Authentik (OpenID Connect of forward auth). Het lokale aanmelden blijft ernaast werken, zodat je er altijd in
kan als Authentik plat ligt.

## Welke talen zijn er?

Engels en Nederlands. Een nieuwe taal is één bestand in `frontend/src/lib/i18n/`; pull requests zijn welkom. Nog niet
elk venster is vertaald.

## Hoe meld ik een beveiligingsprobleem?

Privé, zoals beschreven in [SECURITY.md](https://github.com/jbogaert-labs/homepage/blob/main/SECURITY.md).
