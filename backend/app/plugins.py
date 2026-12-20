"""Plugins (Jonas, 2026-12-07): onderdelen die je aan- en uitzet onder Instellingen → Huisstijl, zonder dat de rest van
het dashboard ervan afhangt. Een plugin heeft een eigen router en een eigen venster; staat hij uit, dan geven zijn
routes 404 en verdwijnt wat hij toont (het dashboard valt terug op de gewone kleuren en het gewone loginscherm).

Nooit een plugin: aanmelden met je eigen wachtwoord en 2FA (SSO-principe). Het loginscherm-plugin verandert alleen
hoe het scherm eruitziet; het formulier en de knop van Authentik (⚿ → authentik) werken met of zonder."""

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from .db import ensure_state, get_db
from .deps import audit, current_user, recent_auth
from .models import AppState, User

STATE_KEY = "plugins"

# key: (naam, wat hij doet, standaard aan)
PLUGINS: dict[str, tuple[str, str, bool]] = {
    "huisstijl": ("Huisstijl", "Een eigen logo en accentkleur voor het dashboard, met een live voorbeeld.", True),
    "loginscherm": ("Loginscherm", "Logo, naam en accentkleur ook op het loginscherm, naast je eigen login en de knop "
                    "van Authentik.", True),
    "widgets": ("Widgets", "Een rij bovenaan: lopende taken van ClusterForge, open alarmen in Zabbix, back-ups, schijf van "
                "de NAS, het weer en je agenda (ICS).", True),
    "livestatus": ("Live status", "Groen of rood op elke tegel via Zabbix of ClusterForge, ook op tegels zonder eigen "
                   "check: zo zie je meteen wat plat ligt.", True),
    "webzoek": ("Webzoeken", "Een eigen zoekbalk voor het web naast het zoekveld (dat zoekt in al je apps, Ctrl+K). De "
                "zoekmachine kies je in Weergave.", True),
    "groeptegels": ("Tegels per groep", "Per alleen-lezen account (en dus per Authentik-groep die erop uitkomt) kies je "
                    "tags: dat account ziet dan alleen de tegels met die tags.", True),
    "autoicoon": ("Iconen raden", "Nieuwe tegels uit NPM en de clusters van ClusterForge krijgen een passend icoon, en in "
                  "Tegels opruimen geef je tegels zonder icoon er in één keer een.", True),
    "pwa": ("App installeren", "Het dashboard als app op je gsm of pc (PWA): Instellingen → App installeren, en op je gsm "
            "een knop bovenaan zolang de app nog niet geïnstalleerd is.", True),
    "cloudapps": ("Cloud-apps", "Cloudflare, Brevo, CrowdSec en je eigen bronnen (API-beheer, categorie Cloud): een "
                  "kaartje Cloud in de widgetrij en Aandacht zodra een quotum of drempel bereikt is.", True),
    "zoeken": ("Zoeken", "Op het web zoeken via de homepage zelf, zoals Whoogle: DuckDuckGo, Brave, SearXNG en "
               "optioneel Google samen, zonder tracking of advertenties, met de resultaten in een eigen venster.", True),
    "ntfy": ("Meldingen (ntfy)", "De eigen meldingen van de homepage (nieuwe poort of CVE, API-sleutel of token, "
             "onbekende certificaatuitgever) naar een ntfy-server en topic naar keuze, met probleem-ID en Opgelost. "
             "Server, topic en token stel je in het venster in, of via ClusterForge (NTFY_URL, NTFY_TOPIC, NTFY_TOKEN).",
             True),
    "wan": ("Blootstelling WAN", "Eén keer per dag wat het internet over je publieke IP weet (Shodan InternetDB, zonder "
            "sleutel): open poorten en CVE's, met een melding (ook via ntfy) bij een nieuwe poort of CVE.", True),
    "ipreputatie": ("IP-reputatie", "Hoe betrouwbaar is een IP-adres volgens CrowdSec CTI, AbuseIPDB en GreyNoise (eigen "
                    "gratis sleutels). Typ een IP in Ctrl+K of open het venster; het quotum staat erbij.", True),
    "cveradar": ("CVE-radar", "Lekken die nu actief misbruikt worden (CISA KEV) voor de merken die je gebruikt, met de kans "
                 "op misbruik (EPSS) en een link naar NVD; een nieuw lek is een melding.", True),
    "dreiging": ("Dreigingsfeeds", "Tellers uit abuse.ch (ThreatFox, URLhaus, Feodo), Spamhaus DROP en de Tor-exitlijst, en "
                 "een melding als je eigen publieke IP op een van die lijsten staat.", True),
    "certdomein": ("Certificaten en domein", "De geldige certificaten voor je domein uit de openbare CT-logs (crt.sh), een "
                   "alarm bij een onbekende uitgever, en de vervaldatum van het domein (RDAP).", True),
    "bans": ("Actieve bans", "Hoeveel IP-adressen CrowdSec nu blokkeert (lokale API met een bouncer-sleutel, alleen lezen): "
             "per herkomst en scenario, met de nieuwste eigen bans.", True),
    "sleutels": ("API-sleutels en verbruik", "Per dienst die de homepage gebruikt de sleutel (alleen de laatste 4 "
                 "tekens), of hij geldig is, het verbruik vandaag en deze maand tegenover het quotum, en de vervaldatum; "
                 "en alle externe diensten per app (inventaris van ClusterForge).",
                 True),
    "overupdates": ("Over & updates", "Beheer → Over & updates: welke versie draait, nieuwe releases met hun notes, "
                    "bijwerken met één knop (met back-up en automatisch terug bij een fout; niet op ClusterForge), de "
                    "documentatie en een instelbare Buy me a coffee-link.", True),
}


async def states(db: AsyncSession) -> dict[str, bool]:
    st = await db.get(AppState, STATE_KEY)
    saved = (st.value or {}) if st else {}
    return {k: bool(saved.get(k, default)) for k, (_, _, default) in PLUGINS.items()}


async def enabled(db: AsyncSession, key: str) -> bool:
    return (await states(db)).get(key, False)


def guard(key: str):
    """Dependency: 404 als de plugin uit staat (alsof de route er niet is)."""
    async def check(db: AsyncSession = Depends(get_db)) -> None:
        if not await enabled(db, key):
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"Plugin {PLUGINS[key][0]} staat uit")
    return Depends(check)


router = APIRouter(prefix="/api/plugins", tags=["plugins"])


class AanIn(BaseModel):
    aan: bool


# Nog niet stabiel (Jonas 14/12: label "Experimental" in de app): de parsers zijn alleen tegen nagebootste antwoorden
# getest, niet tegen de echte API's. Haal een plugin hier weg zodra hij een tijd echt gedraaid heeft.
EXPERIMENTAL = frozenset({"cloudapps", "zoeken", "wan", "ipreputatie", "cveradar", "dreiging", "certdomein", "bans",
                          "sleutels"})


def _list(st: dict[str, bool]) -> list[dict]:
    return [{"key": k, "naam": n, "uitleg": u, "aan": st[k], "experimental": k in EXPERIMENTAL}
            for k, (n, u, _) in PLUGINS.items()]


@router.get("")
async def list_plugins(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    return _list(await states(db))


@router.put("/{key}")
async def set_plugin(key: str, data: AanIn, request: Request, user: User = Depends(recent_auth),
                     db: AsyncSession = Depends(get_db)):
    if key not in PLUGINS:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Onbekende plugin")
    st = await ensure_state(db, STATE_KEY)
    st.value = {**(st.value or {}), key: data.aan}
    await audit(db, request, user, "plugin", plugin=key, aan=data.aan)
    await db.commit()
    return _list(await states(db))
