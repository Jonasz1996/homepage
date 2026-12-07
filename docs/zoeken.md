# Zoeken (plugin): Whoogle in de homepage

De zoekbalk voor het web (en `?vraag` in het zoekveld) zoekt via de homepage zelf. De resultaten komen in een eigen
venster, zonder tracking, advertenties of cookies; een link opent zonder referrer en zonder trackingparameters
(`utm_*`, `fbclid`, `gclid`, ...). Aan/uit onder Instellingen → Huisstijl (plugin Zoeken); uit = de zoekmachine uit
Weergave in een nieuw tabblad, zoals vroeger.

## Bronnen (⚙ in het venster)

| Bron | Nodig | Opmerking |
|---|---|---|
| DuckDuckGo | niets | standaard aan (de HTML-versie) |
| Brave Search | gratis sleutel van api-dashboard.search.brave.com | versleuteld bewaard, komt nooit terug naar de browser |
| SearXNG | adres van je eigen SearXNG | zet `json` aan bij `search.formats` in settings.yml |
| Google | niets | optioneel: Google weigert sinds 2025 vaak zoekopdrachten zonder JavaScript (daardoor breekt Whoogle) |
| Bing | niets | via de RSS-versie van de resultaten; ook de eerste reserve |
| Mojeek | niets | eigen index; de tweede reserve |

### Botcontrole en terugvallen

DuckDuckGo stuurt een server die hij niet vertrouwt soms een controle (HTTP 202, "anomaly") in plaats van resultaten.
Dat is geen firewallprobleem: de homepage kan DuckDuckGo wel bereiken. Dan probeert de homepage eerst DuckDuckGo Lite.
Levert geen enkele gekozen bron iets op en weigerde er een, dan vraagt hij Bing en, als dat ook niets geeft, Mojeek
(⚙ → "terugvallen op Bing/Mojeek", standaard aan). In het venster staan die dan met "(reserve)".

Het venster zegt waarom er niets is: "weigeren zoekopdrachten van deze server (botcontrole)" bij een controle, en
alleen als geen enkele bron bereikbaar was de vraag of de homepage naar buiten kan (firewall). Wil je niet afhangen
van wat zoekmachines toelaten, zet dan Brave (gratis sleutel, 2000 zoekopdrachten per maand) of je eigen SearXNG aan.

De homepage vraagt de gekozen bronnen tegelijk (hoogstens 8 seconden), voegt ze samen (dubbels weg) en toont per bron
of hij antwoordde. Een zoekopdracht blijft 5 minuten bewaard.

## Firewall

De homepage-nodes moeten naar buiten kunnen: `html.duckduckgo.com`, `lite.duckduckgo.com`, `www.bing.com` en
`www.mojeek.com` (de reserves), en naargelang je keuze `api.search.brave.com`, `www.google.com` of je SearXNG.
