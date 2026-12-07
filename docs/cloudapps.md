# Cloud-apps monitoren (plugin)

Cloudflare, Brevo, CrowdSec en je eigen gratis API's in één oogopslag: een kaartje **Cloud** in de widgetrij en een
punt in **Aandacht** zodra een quotum of drempel bereikt is. Aan/uit onder Instellingen → Huisstijl (plugin Cloud-apps).

## Instellen

1. API-beheer → nieuwe API → sjabloon (categorie **Cloud**):
   - **Cloudflare: CrowdSec-worker, verkeer, Workers, KV en DNS**: config `account`, `zone_id` en `kv_namespace`
     (de id van de KV-namespace van de CrowdSec-worker). Zie hieronder voor het token.
   - **Brevo (e-mail)**: een API-sleutel. Brevo heeft geen sleutel die alleen leest: maak er een apart voor het
     dashboard en beperk ze in Brevo tot je eigen IP.
   - **CrowdSec Console**: een Service API-sleutel die alleen leest.
2. Koppel de API aan een tegel (bewerken → API). De velden komen op de tegel; het kaartje Cloud toont alle tegels op
   een API in de categorie Cloud.

De sleutels staan versleuteld in de database (zoals alle API-sleutels), komen nooit terug naar de browser en staan
nooit in de repo.

## Cloudflare: het token (alleen lezen)

Cloudflare → My Profile → API Tokens → Create Token → **Create Custom Token**:

| Soort | Recht | Waarvoor |
|---|---|---|
| Account | Account Analytics → Read | Workers-verzoeken en KV-gebruik (GraphQL) |
| Account | Workers KV Storage → Read | geblokkeerde IP's van de CrowdSec-worker |
| Account | Workers Scripts → Read | de lijst van je workers |
| Account | Turnstile → Read | je Turnstile-widgets |
| Zone | Analytics → Read | verkeer en bedreigingen |
| Zone | Workers Routes → Read | de routes van de worker |
| Zone | DNS → Read | het aantal DNS-records |
| Zone | Zone → Read | de zone zelf |

Account Resources: *Include → je account*. Zone Resources: *Include → Specific zone → je domein*. Geen enkel recht
"Edit". Op de tegel: geblokkeerd (aantal sleutels in de KV-namespace van de bouncer, tot 1.000), Workers-verzoeken en
fouten van vandaag, KV lezen en schrijven tegen het gratis quotum, en het verkeer. In het mini dashboard: verzoeken per
worker (ook de decisions-sync-worker), de geblokkeerde IP's met hun vervaldatum, worker-routes, workers, Turnstile-widgets
en het aantal DNS-records.

## Eigen bronnen

Elke andere API met een gratis sleutel voeg je zelf toe: API-beheer → nieuwe API, categorie **Cloud**, sjabloon
*eigen API*. Per API kies je:

- het adres, de aanmelding (header, bearer, query of basic) en de sleutel (versleuteld);
- calls met methode, pad, query en headers. Een GraphQL-query (POST naar `…/graphql` zonder `mutation`) mag ook op
  de tegel, want die leest alleen;
- per call de JSON-velden die op de tegel komen, met een drempel voor oranje (`warn`) en rood (`err`). Is `warn`
  groter dan `err`, dan is lager slechter (zoals "mails over");
- `interval` (minuten) in de config van de API: zo vaak wordt hij hoogstens gevraagd, zodat een gratis quotum niet
  elke anderhalve minuut een verzoek kost.

In een pad, query of body kan je `{today}`, `{yesterday}`, `{week_ago}`, `{month_start}` (JJJJ-MM-DD) en `{now}`
gebruiken, naast de instellingen van de API (`{zone_id}`, `{account}`, ...).
