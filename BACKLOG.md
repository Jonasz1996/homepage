# Backlog

Wat er nog op de plank ligt, belangrijkste eerst. Elk punt wordt een eigen PR (bovenop de vorige) met groene CI;
een afgewerkt punt krijgt [x] en het nummer van zijn PR. Is de lijst op, dan komt er een nieuwe ronde bovenaan.

Bijgehouden door Claude (thread "Bouw zelfstandig verder"). Vragen aan Jonas staan onderaan, gebundeld.

## Ronde 1 (2026-11-30)

1. [ ] **Widgets: tijdslimiet per integratie.** Eén trage API (bv. een node die niet antwoordt) houdt nu heel
   `/api/widgets` op, dus alle mini-dashboards. Per tegel een limiet; wie te laat is, krijgt "te traag" en de rest
   komt meteen.
2. [ ] **Openbare statuspagina (vervanger van de statuspagina van Uptime Kuma).** Opt-in, alleen-lezen, geen
   login: gekozen tegels met up/down, uptime 24 u/7 d en lopend onderhoud. Geen adressen, fouten of notities.
3. [ ] **Statusbadges.** `/api/badge/<sleutel>.svg` per tegel (up/down, uptime), voor een README of wiki, zoals
   Kuma. Alleen voor tegels die op de statuspagina staan.
4. [ ] **Authentik-groepen → rol.** Forward-auth geeft ook `X-authentik-groups` door: een groep (bv.
   `homepage-kijkers`) maakt van een onbekende naam een alleen-lezen login op een gekoppeld kijkersaccount, een
   andere groep beheerder. Zonder groep: zoals nu.
5. [ ] **Afmelden ook bij Authentik.** Na "afmelden" ook de sessie bij Authentik beëindigen (OIDC
   end_session_endpoint), anders ben je via Authentik meteen terug binnen.
6. [ ] **Sessies tonen hoe je aanmeldde.** ⚿ → sessies: wachtwoord, Authentik (OIDC) of forward-auth (NPM), zodat
   een vreemde sessie opvalt.
7. [ ] **ClusterForge: één tegel verbergen.** In de details van een beheerde tegel "verbergen" (zoals opruimen,
   maar voor één tegel), en de verborgen lijst ook in ClusterForge-beheer, met terugzetten.
8. [ ] **e2e-tests voor de nieuwe vensters.** Tegels opruimen (aanvinken, bevestigen, weg) en de gegroepeerde
   meldingen (×N, groep gelezen) in Playwright.
9. [ ] **Handleiding Authentik.** `docs/authentik.md`: OIDC-login, forward-auth in NPM (stap voor stap met het blok
   van Authentik), thuis ook aanmelden, noodweg, en wat te doen als je jezelf buitensluit.
10. [ ] **Waarschuwingen in de tests weg.** `HTTP_422_UNPROCESSABLE_ENTITY` is verouderd in Starlette
    (`HTTP_422_UNPROCESSABLE_CONTENT`), en wat pytest nog meer meldt.

## Vragen aan Jonas (gebundeld)

- Mergen: de stapel #63 → … → #82 en de PR's van deze backlog, in die volgorde (elk bovenop de vorige).
- Na het mergen: in NPM het forward-auth-blok van Authentik zetten voor het dashboard (#82); dat kan ik niet.
