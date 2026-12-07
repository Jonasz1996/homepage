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

De homepage vraagt de gekozen bronnen tegelijk (hoogstens 8 seconden), voegt ze samen (dubbels weg) en toont per bron
of hij antwoordde. Een zoekopdracht blijft 5 minuten bewaard.

## Firewall

De homepage-nodes moeten naar buiten kunnen: `html.duckduckgo.com`, en naargelang je keuze `api.search.brave.com`,
`www.google.com` of je SearXNG.
