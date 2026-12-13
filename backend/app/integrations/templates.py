"""Sjablonen voor API-beheer: bekende apps met hun aanmelding en een paar nuttige calls, zodat een API voor
Radarr of Jellyfin alleen nog een sleutel nodig heeft. Ingebouwde integraties (Proxmox, ...) staan er ook in.

Een sjabloon wordt gekoppeld aan tegels waarvan de naam, het icoon of de eerste naam van het adres overeenkomt
met een van de "match"-woorden.
"""

import json
import re
from urllib.parse import urlsplit

CATEGORIES = ("Proxmox en back-up", "Netwerk", "Media", "Downloads", "Smart home", "Monitoring",
              "Bestanden en foto's", "Docker", "Cloud", "Overig")

H = {"type": "header", "name": "X-Api-Key"}
JSON = {"Accept": "application/json"}


def f(label, path, fmt="auto", **kw):
    return {"label": label, "path": path, "format": fmt, **kw}


def c(name, path, fields=(), show="tile", **kw):
    return {"name": name, "method": kw.pop("method", "GET"), "path": path, "show": show, "fields": list(fields), **kw}


def _arr(v: str, search: str) -> list[dict]:
    """Sonarr, Radarr, Lidarr, Readarr: dezelfde API, andere versie."""
    return [
        c("wachtrij", f"/api/{v}/queue?pageSize=1", [f("wachtrij", "totalRecords")]),
        c("ontbrekend", f"/api/{v}/wanted/missing?pageSize=1", [f("ontbrekend", "totalRecords")]),
        c("gezondheid", f"/api/{v}/health", [f("meldingen", "*.type", "count", warn=1)]),
        c("wachtrij (lijst)", f"/api/{v}/queue?pageSize=25", show="detail",
          table={"path": "records", "columns": [f("titel", "title"), f("status", "status"), f("resterend", "sizeleft", "bytes"),
                                                  f("klaar", "estimatedCompletionTime", "date")]}),
        c("systeem", f"/api/{v}/system/status", [f("versie", "version"), f("gestart", "startTime", "date")], show="detail"),
        c("zoek ontbrekende", f"/api/{v}/command", method="POST", show="action",
          body='{"name": "' + search + '"}'),
    ]


def gql(query: str) -> str:
    """De body van een GraphQL-query. Schrijf { met een spatie erna: {woord} zonder spatie is een variabele."""
    return json.dumps({"query": " ".join(query.split())})


# Cloudflare GraphQL (plugin Cloud-apps): het gratis plan heeft 100.000 Workers-verzoeken per dag, 100.000 KV-lezingen
# en 1.000 KV-schrijfacties per dag. De drempels staan op 80 % (oranje) en 95 % (rood).
_CF_ZONE = gql("""query { viewer { zones(filter: { zoneTag: "{zone_id}" }) {
  dag: httpRequests1dGroups(limit: 1, filter: { date_geq: "{today}" }) { sum { requests cachedRequests threats bytes } }
  week: httpRequests1dGroups(limit: 7, filter: { date_geq: "{week_ago}" }) { sum { requests threats } } } } }""")
_CF_ACCOUNT = gql("""query { viewer { accounts(filter: { accountTag: "{account}" }) {
  workers: workersInvocationsAdaptive(limit: 1000, filter: { datetime_geq: "{today}T00:00:00Z" }) {
    sum { requests errors subrequests } dimensions { scriptName } }
  kvlezen: kvOperationsAdaptiveGroups(limit: 100, filter: { date_geq: "{today}", actionType: "read" }) { sum { requests } }
  kvschrijven: kvOperationsAdaptiveGroups(limit: 100, filter: { date_geq: "{today}", actionType: "write" }) { sum { requests } }
} } }""")
_ZONE = "data.viewer.zones.0"
_ACC = "data.viewer.accounts.0"


TEMPLATES: dict[str, dict] = {
    # --- ingebouwd -------------------------------------------------------------
    "proxmox": {"label": "Proxmox VE", "category": "Proxmox en back-up", "kind": "proxmox", "match": ["proxmox", "pve"],
                "config": {"insecure": True}, "hint": "Adres: https://<IP van een node>:8006, token zoals in de handleiding."},
    "pbs": {"label": "Proxmox Backup Server", "category": "Proxmox en back-up", "kind": "proxmoxbackupserver",
            "match": ["pbs", "backupserver"], "config": {"insecure": True}, "hint": "Adres: https://<IP>:8007."},
    "adguard": {"label": "AdGuard Home", "category": "Netwerk", "kind": "adguard", "match": ["adguard"]},
    "npm": {"label": "Nginx Proxy Manager", "category": "Netwerk", "kind": "npm", "match": ["npm", "nginxproxymanager"],
            "hint": "Adres: de beheerpoort, bv. http://192.168.40.245:81."},
    "opnsense": {"label": "OPNsense", "category": "Netwerk", "kind": "opnsense", "match": ["opnsense", "firewall"],
                 "config": {"insecure": True}},
    "portainer": {"label": "Portainer", "category": "Docker", "kind": "portainer", "match": ["portainer"]},
    "homeassistant": {"label": "Home Assistant", "category": "Smart home", "kind": "homeassistant",
                      "match": ["homeassistant", "hass", "ha"]},
    "zabbix": {"label": "Zabbix", "category": "Monitoring", "kind": "zabbix", "match": ["zabbix"],
               "hint": "Adres: de webinterface, bv. https://zabbix.example.com. Token: Gebruikers → API-tokens."},
    "clusterforge": {"label": "ClusterForge", "category": "Monitoring", "kind": "clusterforge",
                     "match": ["clusterforge"],
                     "hint": "Adres: het adres waarop je ClusterForge opent (zonder /api), bv. https://clusterforge.<jouw domein> "
                             "of http://<IP van ClusterForge>:8080. Token: in ClusterForge bij Instellingen → "
                             "Dashboard-API (homepage) → Token maken (cfa_…)."},
    "authentik": {"label": "Authentik", "category": "Overig", "kind": "authentik", "match": ["authentik"],
                  "hint": "Adres: het adres van Authentik zonder /api, bv. https://auth.example.com of http://<IP>:9000. "
                          "Token: in Authentik Directory → Tokens and App passwords → Create, soort API Token, van een "
                          "account dat gebruikers, gebeurtenissen en outposts mag zien."},
    "vaultx": {"label": "VaultX", "category": "Overig", "kind": "vaultx", "match": ["vaultx"],
               "hint": "Adres: rechtstreeks op IP, bv. http://192.168.40.50 (Debian-container, poort 80) of :8080 met Docker, "
                       "zonder /api. Sleutel: in VaultX je account → API-sleutels voor je dashboard → Sleutel aanmaken (vxk_…)."},
    "projectstatus": {"label": "Projectstatus (GitHub)", "category": "Overig", "kind": "projectstatus",
                      "match": ["github", "projectstatus"], "url": "https://api.github.com",
                      "hint": "Instelling repos: eigenaar/naam, gescheiden door komma's (bv. Jonasz1996/homepage, "
                              "acme/vaultx). Token: een read-only fine-grained token van GitHub (Settings → Developer "
                              "settings → Fine-grained tokens) met leesrecht op Metadata, Contents, Pull requests, "
                              "Deployments en Actions."},
    "agenda": {"label": "Agenda (ICS)", "category": "Overig", "kind": "ics", "match": ["agenda", "calendar", "kalender", "ics"],
               "hint": "Adres: de ICS-feed, bv. https://agenda.example.com/ics (webcal:// mag ook). Een sleutel in de url "
                       "(?token=...) blijft staan. Config: days (dagen vooruit, 14), refresh (minuten, 15), tz."},
    "cloudflared": {"label": "Cloudflare Tunnel", "category": "Netwerk", "kind": "cloudflared", "match": ["cloudflare", "cloudflared"],
                    "url": "https://api.cloudflare.com/client/v4",
                    "hint": "Instelling account: je account-id. Token met Account → Cloudflare Tunnel → Read; voor Netwerk › "
                            "publiek ook Zone → Zone → Read, Zone → DNS → Read en Account → Access: Apps and Policies → "
                            "Read, met Zone Resources → je zone (handleiding)."},
    "cloudflare": {"label": "Cloudflare DNS", "category": "Netwerk", "kind": "cloudflare", "match": ["cloudflaredns"],
                   "url": "https://api.cloudflare.com/client/v4",
                   "hint": "Config: zone = example.com (account alleen bij een tunnel)."},
    # --- media -------------------------------------------------------------------
    "jellyfin": {"label": "Jellyfin / Emby", "category": "Media", "match": ["jellyfin", "emby"],
                 "auth": {"type": "header", "name": "X-Emby-Token"}, "secret": "API-sleutel (Dashboard → API-sleutels)",
                 "calls": [c("nu bezig", "/Sessions", [f("speelt nu", "*.NowPlayingItem", "count")]),
                           c("bibliotheek", "/Items/Counts", [f("films", "MovieCount"), f("series", "SeriesCount"),
                                                               f("afleveringen", "EpisodeCount")]),
                           c("sessies", "/Sessions", show="detail",
                             table={"path": "", "columns": [f("gebruiker", "UserName"), f("toestel", "DeviceName"),
                                                            f("speelt", "NowPlayingItem.Name"), f("laatst", "LastActivityDate", "date")]})]},
    "plex": {"label": "Plex", "category": "Media", "match": ["plex"], "auth": {"type": "query", "name": "X-Plex-Token"},
             "headers": JSON, "secret": "X-Plex-Token",
             "calls": [c("streams", "/status/sessions", [f("streams", "MediaContainer.size")]),
                       c("bibliotheken", "/library/sections", [f("bibliotheken", "MediaContainer.size")], show="detail",
                         table={"path": "MediaContainer.Directory", "columns": [f("naam", "title"), f("soort", "type"),
                                                                                 f("bijgewerkt", "updatedAt", "date")]})]},
    "tautulli": {"label": "Tautulli", "category": "Media", "match": ["tautulli"], "auth": {"type": "query", "name": "apikey"},
                 "secret": "API-sleutel (Settings → Web Interface)",
                 "calls": [c("activiteit", "/api/v2?cmd=get_activity", [
                     f("streams", "response.data.stream_count"), f("transcode", "response.data.stream_count_transcode"),
                     f("bandbreedte", "response.data.total_bandwidth", suffix=" kbps")])]},
    "overseerr": {"label": "Overseerr / Jellyseerr", "category": "Media", "match": ["overseerr", "jellyseerr", "seerr"],
                  "auth": H, "secret": "API-sleutel (Settings → General)",
                  "calls": [c("aanvragen", "/api/v1/request/count", [f("wachtend", "pending", warn=5), f("bezig", "processing"),
                                                                       f("beschikbaar", "available")])]},
    "audiobookshelf": {"label": "Audiobookshelf", "category": "Media", "match": ["audiobookshelf"],
                       "auth": {"type": "bearer"}, "secret": "API-token (Settings → Users → jouw gebruiker)",
                       "calls": [c("bibliotheken", "/api/libraries", [f("bibliotheken", "libraries", "count")])]},
    # --- downloads -----------------------------------------------------------------
    "sonarr": {"label": "Sonarr", "category": "Downloads", "match": ["sonarr"], "auth": H,
               "secret": "API-sleutel (Settings → General)", "calls": _arr("v3", "MissingEpisodeSearch")},
    "radarr": {"label": "Radarr", "category": "Downloads", "match": ["radarr"], "auth": H,
               "secret": "API-sleutel (Settings → General)", "calls": _arr("v3", "MissingMoviesSearch")},
    "lidarr": {"label": "Lidarr", "category": "Downloads", "match": ["lidarr"], "auth": H,
               "secret": "API-sleutel (Settings → General)", "calls": _arr("v1", "MissingAlbumSearch")},
    "readarr": {"label": "Readarr", "category": "Downloads", "match": ["readarr"], "auth": H,
                "secret": "API-sleutel (Settings → General)", "calls": _arr("v1", "MissingBookSearch")},
    "prowlarr": {"label": "Prowlarr", "category": "Downloads", "match": ["prowlarr"], "auth": H,
                 "secret": "API-sleutel (Settings → General)",
                 "calls": [c("indexers", "/api/v1/indexer", [f("indexers", "", "count")]),
                           c("gezondheid", "/api/v1/health", [f("meldingen", "*.type", "count", warn=1)])]},
    "bazarr": {"label": "Bazarr", "category": "Downloads", "match": ["bazarr"], "auth": {"type": "header", "name": "X-API-KEY"},
               "secret": "API-sleutel (Settings → General)",
               "calls": [c("ondertitels", "/api/badges", [f("afleveringen", "episodes"), f("films", "movies"),
                                                          f("providers", "providers", warn=1)])]},
    "sabnzbd": {"label": "SABnzbd", "category": "Downloads", "match": ["sabnzbd", "sab"], "auth": {"type": "query", "name": "apikey"},
                "secret": "API-sleutel (Config → General)",
                "calls": [c("wachtrij", "/api?mode=queue&output=json", [f("snelheid", "queue.speed", suffix="B/s"),
                                                                         f("resterend", "queue.sizeleft"),
                                                                         f("items", "queue.noofslots")])]},
    "qbittorrent": {"label": "qBittorrent", "category": "Downloads", "match": ["qbittorrent", "qbit", "torrent"],
                    "auth": {"type": "none"},
                    "hint": "De Web API vraagt een login met cookie; zet in qBittorrent Opties → Web UI 'Authenticatie "
                            "overslaan voor clients in IP-subnetten op de whitelist' aan met het IP van de homepage.",
                    "calls": [c("overdracht", "/api/v2/transfer/info", [f("↓ per s", "dl_info_speed", "bytes"),
                                                                       f("↑ per s", "up_info_speed", "bytes")]),
                              c("actief", "/api/v2/torrents/info?filter=downloading", [f("downloads", "", "count")]),
                              c("torrents", "/api/v2/torrents/info?filter=active", show="detail",
                                table={"path": "", "columns": [f("naam", "name"), f("status", "state"),
                                                               f("per s", "dlspeed", "bytes"),
                                                               f("resterend", "amount_left", "bytes")]})]},
    "transmission": {"label": "Transmission", "category": "Downloads", "kind": "transmission", "match": ["transmission"],
                     "hint": "Adres: de web-poort, bv. http://192.168.40.50:9091. Gebruiker en wachtwoord alleen als "
                             "rpc-authentication-required aan staat; zet het IP van de homepage in rpc-whitelist."},
    "nzbget": {"label": "NZBGet", "category": "Downloads", "match": ["nzbget"], "auth": {"type": "basic"},
               "secret": "gebruiker en wachtwoord (Settings → Security, ControlUsername/ControlPassword)",
               "calls": [c("status", "/jsonrpc/status", [f("per s", "result.DownloadRate", "bytes"),
                                                        f("resterend MB", "result.RemainingSizeMB"),
                                                        f("gepauzeerd", "result.DownloadPaused", "bool", warn=True)]),
                         c("wachtrij", "/jsonrpc/listgroups", [f("in wachtrij", "result", "count")])]},
    "pyload": {"label": "pyLoad", "category": "Downloads", "match": ["pyload"], "auth": {"type": "basic"},
               "secret": "gebruiker en wachtwoord van pyLoad (pyload-ng: HTTP basic auth op /api)",
               "calls": [c("status", "/api/status_server", [f("actief", "active"), f("wachtrij", "queue"),
                                                            f("per s", "speed", "bytes")])]},
    # --- netwerk ---------------------------------------------------------------------
    "pihole": {"label": "Pi-hole (v5)", "category": "Netwerk", "match": ["pihole"], "auth": {"type": "query", "name": "auth"},
               "secret": "API-token (Settings → API)",
               "calls": [c("samenvatting", "/admin/api.php?summaryRaw", [f("verzoeken", "dns_queries_today"),
                                                                        f("geblokkeerd", "ads_percentage_today", "percent"),
                                                                        f("status", "status")])]},
    "traefik": {"label": "Traefik", "category": "Netwerk", "match": ["traefik"], "auth": {"type": "none"},
                "calls": [c("overzicht", "/api/overview", [f("routers", "http.routers.total"),
                                                           f("fouten", "http.routers.errors", warn=1),
                                                           f("services", "http.services.total")])]},
    # --- monitoring ------------------------------------------------------------------
    "prometheus": {"label": "Prometheus", "category": "Monitoring", "match": ["prometheus"], "auth": {"type": "none"},
                   "calls": [c("targets", "/api/v1/targets?state=active", [
                       f("targets", "data.activeTargets", "count"),
                       f("down", "data.activeTargets.*.health", "count", equals="down", warn=1, err=3)])]},
    "grafana": {"label": "Grafana", "category": "Monitoring", "match": ["grafana"], "auth": {"type": "bearer"},
                "secret": "service account token (optioneel voor de health-check)",
                "calls": [c("gezondheid", "/api/health", [f("database", "database"), f("versie", "version")])]},
    "glances": {"label": "Glances", "category": "Monitoring", "match": ["glances"], "auth": {"type": "none"},
                "calls": [c("snel", "/api/4/quicklook", [f("cpu", "cpu", "percent", warn=80, err=95),
                                                         f("ram", "mem", "percent", warn=85, err=95),
                                                         f("swap", "swap", "percent", warn=50)])]},
    "healthchecks": {"label": "Healthchecks", "category": "Monitoring", "match": ["healthchecks", "hc"], "auth": H,
                     "secret": "API-sleutel (alleen lezen mag)",
                     "calls": [c("checks", "/api/v3/checks/", [f("checks", "checks", "count"),
                                                               f("down", "checks.*.status", "count", equals="down", err=1)])]},
    "changedetection": {"label": "changedetection.io", "category": "Monitoring", "match": ["changedetection"],
                        "auth": {"type": "header", "name": "x-api-key"}, "secret": "API-sleutel (Settings → API)",
                        "calls": [c("systeem", "/api/v1/systeminfo", [f("pagina's", "watch_count"), f("wachtrij", "queue_size")])]},
    "frigate": {"label": "Frigate", "category": "Smart home", "match": ["frigate"], "auth": {"type": "none"},
                "calls": [c("stats", "/api/stats", [f("detectie", "detection_fps", suffix=" fps"),
                                                    f("uptime", "service.uptime", "duration"),
                                                    f("versie", "service.version")])]},
    # --- bestanden en foto's -----------------------------------------------------------
    "immich": {"label": "Immich", "category": "Bestanden en foto's", "match": ["immich"],
               "auth": {"type": "header", "name": "x-api-key"}, "secret": "API-sleutel (Account → API Keys)",
               "calls": [c("statistieken", "/api/server/statistics", [f("foto's", "photos"), f("video's", "videos"),
                                                                      f("gebruikt", "usage", "bytes")])]},
    "nextcloud": {"label": "Nextcloud", "category": "Bestanden en foto's", "match": ["nextcloud"],
                  "auth": {"type": "basic"}, "headers": {"OCS-APIRequest": "true"},
                  "secret": "beheerder en een app-wachtwoord", "secrets": ["username", "password"],
                  "calls": [c("serverinfo", "/ocs/v2.php/apps/serverinfo/api/v1/info?format=json", [
                      f("vrij", "ocs.data.nextcloud.system.freespace", "bytes"),
                      f("actief 24u", "ocs.data.activeUsers.last24hours"),
                      f("bestanden", "ocs.data.nextcloud.storage.num_files")])]},
    "paperless": {"label": "Paperless-ngx", "category": "Bestanden en foto's", "match": ["paperless"],
                  "auth": {"type": "header", "name": "Authorization", "prefix": "Token "}, "secret": "API-token (profiel)",
                  "calls": [c("statistieken", "/api/statistics/", [f("documenten", "documents_total"),
                                                                   f("inbox", "documents_inbox", warn=10)])]},
    "syncthing": {"label": "Syncthing", "category": "Bestanden en foto's", "match": ["syncthing"],
                  "auth": {"type": "header", "name": "X-API-Key"}, "secret": "API-sleutel (Acties → Instellingen)",
                  "calls": [c("status", "/rest/system/status", [f("uptime", "uptime", "duration")]),
                            c("versie", "/rest/system/version", [f("versie", "version")], show="detail")]},
    # --- ronde 10 nr. 5 -----------------------------------------------------------------
    "speedtest": {"label": "Speedtest Tracker", "category": "Netwerk", "match": ["speedtest", "speedtesttracker"],
                  "auth": {"type": "bearer"}, "secret": "API-token (Settings → API Tokens, met lezen)",
                  "calls": [c("laatste meting", "/api/v1/results/latest",
                              [f("down", "data.download_bits_human", "text"), f("up", "data.upload_bits_human", "text"),
                               f("ping", "data.ping", "number", suffix=" ms", warn=50, err=150),
                               f("gemeten", "data.created_at", "date")])]},
    "gitea": {"label": "Gitea / Forgejo", "category": "Overig", "match": ["gitea", "forgejo"],
              "auth": {"type": "header", "name": "Authorization", "prefix": "token "},
              "secret": "toegangstoken (Instellingen → Toepassingen, met read:repository)",
              "calls": [c("repo's", "/api/v1/user/repos?limit=50", [f("repo's", "", "count"),
                                                                     f("open issues", "*.open_issues_count", "sum")]),
                        c("versie", "/api/v1/version", [f("versie", "version")], show="detail")]},
    "vaultwarden": {"label": "Vaultwarden", "category": "Overig", "match": ["vaultwarden", "bitwarden"],
                    "auth": {"type": "none"},
                    "calls": [c("leeft", "/alive", [f("antwoordt", "", "date")]),
                              c("versie", "/api/version", [f("versie", "")], show="detail")]},
    # --- leeg --------------------------------------------------------------------------
    "rest": {"label": "Eigen API (leeg)", "category": "Overig", "match": [], "auth": {"type": "header", "name": "X-Api-Key"}},
    # --- cloud (plugin Cloud-apps, Jonas 2026-12-07): alleen read-only sleutels -------------------------------------
    "cloudflarestats": {
        "label": "Cloudflare: CrowdSec-worker, verkeer, Workers, KV en DNS", "category": "Cloud",
        "match": ["cloudflarestats"],
        "url": "https://api.cloudflare.com/client/v4", "auth": {"type": "bearer"}, "headers": JSON,
        "secret": "API-token dat alleen leest (zie docs/cloudapps.md voor de rechten)",
        "config": {"interval": 15},
        "hint": "Config: account (account-id), zone_id (Overview van je domein) en kv_namespace (id van de KV-namespace "
                "van de CrowdSec-worker). Elke 15 minuten. Gratis plan: 100.000 Workers-verzoeken en KV-lezingen, 1.000 "
                "KV-schrijfacties per dag; oranje vanaf 80 %, rood vanaf 95 %.",
        "calls": [
            # De CrowdSec-worker (bouncer) zet elke beslissing als sleutel in zijn KV-namespace: het aantal sleutels is
            # het aantal geblokkeerde IP's en reeksen (tot 1.000 per pagina).
            c("crowdsec", "/accounts/{account}/storage/kv/namespaces/{kv_namespace}/keys?limit=1000",
              [f("geblokkeerd", "result", "count")]),
            c("workers en kv", "/graphql", [f("workers", f"{_ACC}.workers.*.sum.requests", "sum", warn=80000, err=95000),
                                            f("fouten", f"{_ACC}.workers.*.sum.errors", "sum", warn=100, err=1000),
                                            f("kv lezen", f"{_ACC}.kvlezen.*.sum.requests", "sum", warn=80000, err=95000),
                                            f("kv schrijven", f"{_ACC}.kvschrijven.*.sum.requests", "sum", warn=800, err=950)],
              method="POST", body=_CF_ACCOUNT),
            c("verkeer", "/graphql", [f("verzoeken vandaag", f"{_ZONE}.dag.0.sum.requests"),
                                      f("bedreigingen", f"{_ZONE}.dag.0.sum.threats", warn=100, err=1000),
                                      f("bedreigingen 7 d", f"{_ZONE}.week.*.sum.threats", "sum")],
              method="POST", body=_CF_ZONE),
            c("per worker (vandaag)", "/graphql", show="detail", method="POST", body=_CF_ACCOUNT,
              table={"path": f"{_ACC}.workers", "columns": [f("worker", "dimensions.scriptName"), f("verzoeken", "sum.requests"),
                                                             f("fouten", "sum.errors")]}),
            c("geblokkeerde IP's", "/accounts/{account}/storage/kv/namespaces/{kv_namespace}/keys?limit=100", show="detail",
              table={"path": "result", "columns": [f("IP of reeks", "name", "text"), f("verloopt", "expiration", "date")]}),
            c("worker-routes", "/zones/{zone_id}/workers/routes", show="detail",
              table={"path": "result", "columns": [f("route", "pattern", "text"), f("worker", "script", "text")]}),
            c("workers", "/accounts/{account}/workers/scripts", show="detail",
              table={"path": "result", "columns": [f("worker", "id", "text"), f("gewijzigd", "modified_on", "date")]}),
            c("turnstile", "/accounts/{account}/challenges/widgets", show="detail",
              table={"path": "result", "columns": [f("widget", "name", "text"), f("modus", "mode", "text"),
                                                  f("domeinen", "domains", "count")]}),
            c("dns", "/zones/{zone_id}/dns_records?per_page=1", show="detail",
              fields=[f("DNS-records", "result_info.total_count")]),
        ]},
    "brevo": {
        "label": "Brevo (e-mail)", "category": "Cloud", "match": ["brevo", "sendinblue"],
        "url": "https://api.brevo.com/v3", "auth": {"type": "header", "name": "api-key"}, "headers": JSON,
        "secret": "API-sleutel (SMTP & API → API-sleutels)", "config": {"interval": 30},
        "hint": "Het gratis plan: 300 mails per dag. Brevo heeft geen sleutel die alleen leest: maak er een apart voor "
                "het dashboard en zet de IP-beperking in Brevo op je eigen adres.",
        "calls": [
            c("quotum", "/account", [f("mails over", "plan.0.credits", warn=50, err=10), f("plan", "plan.0.type", "text")]),
            c("vandaag", "/smtp/statistics/aggregatedReport?startDate={today}&endDate={today}",
              [f("verzonden", "requests"), f("afgeleverd", "delivered"), f("hard bounces", "hardBounces", warn=1, err=5),
               f("soft bounces", "softBounces", warn=5, err=20), f("geblokkeerd", "blocked", warn=1, err=5)]),
            c("7 dagen", "/smtp/statistics/aggregatedReport?days=7", show="detail",
              fields=[f("verzonden", "requests"), f("afgeleverd", "delivered"), f("bounces", "hardBounces"),
                      f("spam", "spamReports")]),
        ]},
    "crowdsec": {
        "label": "CrowdSec Console", "category": "Cloud", "match": ["crowdsec"],
        "url": "https://admin.api.crowdsec.net/v1", "auth": {"type": "header", "name": "x-api-key"}, "headers": JSON,
        "secret": "Service API-sleutel (Console → Settings → Service API Keys), alleen lezen", "config": {"interval": 30},
        "hint": "De Service API van de CrowdSec Console. Velden die niet kloppen met jouw account pas je aan met ▶ probeer.",
        "calls": [
            c("blocklists", "/blocklists?page=1&size=50", [f("blocklists", "items", "count"), f("totaal", "total")]),
            c("integraties", "/integrations?page=1&size=50", [f("integraties", "items", "count")]),
            c("blocklists (lijst)", "/blocklists?page=1&size=50", show="detail",
              table={"path": "items", "columns": [f("naam", "name"), f("items", "stats.content_stats.total_seen"),
                                                  f("bijgewerkt", "updated_at", "date")]}),
        ]},
}


def norm(text: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def words_of(service) -> set[str]:
    """Waarop een tegel herkend wordt: de naam, het icoon en de eerste naam van het adres."""
    host = (urlsplit(service.url or "").hostname or "").split(".")[0]
    icon = re.sub(r"\.(png|svg|webp)$", "", (service.icon or "").lower()).removeprefix("sh-").removeprefix("mdi-")
    return {w for w in (norm(service.name), norm(host), norm(icon)) if w}


def match(service) -> str | None:
    """Het sjabloon dat bij een tegel past, of None. Een exacte naam gaat voor een deel van de naam."""
    words = words_of(service)
    best = None
    for key, t in TEMPLATES.items():
        for m in t["match"]:
            if m in words:
                return key
            if len(m) >= 3 and any(m in w for w in words) and best is None:
                best = key
    return best


def public() -> list[dict]:
    """Voor de browser: wat nodig is om een sjabloon te kiezen en in te vullen."""
    from . import REGISTRY

    out = []
    for key, t in TEMPLATES.items():
        kind = t.get("kind", "rest")
        cls = REGISTRY[kind]
        secrets = t.get("secrets") or (list(cls.secret_help) if kind != "rest" else
                                       [] if (t.get("auth") or {}).get("type") == "none" else
                                       ["username", "password"] if (t.get("auth") or {}).get("type") == "basic" else ["token"])
        out.append({"key": key, "label": t["label"], "category": t["category"], "kind": kind, "hint": t.get("hint"),
                    "secret": t.get("secret"), "secrets": secrets, "secret_help": cls.secret_help if kind != "rest" else {},
                    "calls": len(t.get("calls") or []), "url": t.get("url")})
    return out
