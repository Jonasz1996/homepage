# Cloud-apps monitoren (plugin)

Cloudflare, Brevo, CrowdSec en je eigen gratis API's in één oogopslag: een kaartje **Cloud** in de widgetrij en een
punt in **Aandacht** zodra een quotum of drempel bereikt is. Aan/uit onder Instellingen → Huisstijl (plugin Cloud-apps).

## Instellen

1. API-beheer → nieuwe API → sjabloon (categorie **Cloud**):
   - **Cloudflare: verkeer, Workers en KV**: een API-token dat alleen leest (Account → Account Analytics → Read,
     Zone → Analytics → Read). Config `zone_id` en `account`. De tabel *per worker* toont ook de CrowdSec-worker.
   - **Brevo (e-mail)**: een API-sleutel. Brevo heeft geen sleutel die alleen leest: maak er een apart voor het
     dashboard en beperk ze in Brevo tot je eigen IP.
   - **CrowdSec Console**: een Service API-sleutel die alleen leest.
2. Koppel de API aan een tegel (bewerken → API). De velden komen op de tegel; het kaartje Cloud toont alle tegels op
   een API in de categorie Cloud.

De sleutels staan versleuteld in de database (zoals alle API-sleutels), komen nooit terug naar de browser en staan
nooit in de repo.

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
