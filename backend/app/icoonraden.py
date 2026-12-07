"""Plugin Iconen raden (Jonas, 2026-12-07): een icoon voor tegels die vanzelf komen (nieuwe hosts in NPM, clusters van
ClusterForge) en, op vraag, voor tegels zonder icoon.

Het icoon is een naam uit dashboard-icons (zoals homepage.dev: "plex.png"), of een mdi-icoon voor wat algemeen is. We
raden alleen bij een naam die we kennen; anders geen icoon (de tegel toont dan de eerste letter) in plaats van een
gok die niet bestaat."""

import re

# Wat in een hostnaam, app- of clustertype staat → het icoon. Sleutels zonder streepjes of cijfers (zie _words).
ICONS: dict[str, str] = {
    "proxmox": "proxmox.png", "pve": "proxmox.png", "pbs": "proxmox.png",
    "plex": "plex.png", "jellyfin": "jellyfin.png", "emby": "emby.png",
    "sonarr": "sonarr.png", "radarr": "radarr.png", "lidarr": "lidarr.png", "readarr": "readarr.png",
    "prowlarr": "prowlarr.png", "bazarr": "bazarr.png", "overseerr": "overseerr.png", "jellyseerr": "jellyseerr.png",
    "tautulli": "tautulli.png", "qbittorrent": "qbittorrent.png", "transmission": "transmission.png",
    "sabnzbd": "sabnzbd.png", "nzbget": "nzbget.png",
    "nextcloud": "nextcloud.png", "immich": "immich.png", "paperless": "paperless-ngx.png",
    "homeassistant": "home-assistant.png", "hass": "home-assistant.png", "nodered": "node-red.png",
    "adguard": "adguard-home.png", "pihole": "pi-hole.png", "portainer": "portainer.png", "gitea": "gitea.png",
    "forgejo": "forgejo.png", "gitlab": "gitlab.png", "grafana": "grafana.png", "prometheus": "prometheus.png",
    "kuma": "uptime-kuma.png", "vaultwarden": "vaultwarden.png", "bitwarden": "bitwarden.png",
    "authentik": "authentik.png", "auth": "authentik.png", "npm": "nginx-proxy-manager.png",
    "nginx": "nginx.png", "traefik": "traefik.png", "caddy": "caddy.png",
    "opnsense": "opnsense.png", "pfsense": "pfsense.png", "synology": "synology.png", "dsm": "synology.png",
    "truenas": "truenas.png", "unraid": "unraid.png", "zabbix": "zabbix.png", "ntfy": "ntfy.png",
    "gotify": "gotify.png", "n8n": "n8n.png", "mosquitto": "mosquitto.png", "frigate": "frigate.png",
    "postgres": "postgres.png", "postgresql": "postgres.png", "mariadb": "mariadb.png", "mysql": "mysql.png",
    "redis": "redis.png", "minio": "minio.png", "syncthing": "syncthing.png", "audiobookshelf": "audiobookshelf.png",
    "calibre": "calibre-web.png", "mealie": "mealie.png", "freshrss": "freshrss.png", "miniflux": "miniflux.png",
    "wireguard": "wireguard.png", "wgeasy": "wireguard.png", "unifi": "unifi.png", "docker": "docker.png",
    "influxdb": "influxdb.png", "kibana": "kibana.png", "elasticsearch": "elasticsearch.png",
    "openwebui": "open-webui.png", "ollama": "ollama.png", "homarr": "homarr.png", "dashy": "dashy.png",
    "octoprint": "octoprint.png", "homebridge": "homebridge.png", "duplicati": "duplicati.png",
    "kopia": "kopia.png", "stirling": "stirling-pdf.png", "photoprism": "photoprism.png",
    "cloudflare": "cloudflare.png", "cloudflared": "cloudflare.png", "keycloak": "keycloak.png",
    "clusterforge": "mdi-server-network", "cluster": "mdi-server-network", "homepage": "mdi-view-dashboard",
    "vaultx": "mdi-safe", "ldap": "mdi-account-key", "dns": "mdi-dns", "bind": "mdi-dns", "mail": "mdi-email",
    "backup": "mdi-backup-restore", "nas": "mdi-nas",
}


def _words(text: str) -> list[str]:
    """"Plex-01" → ["plex01", "plex"]; "home-assistant.lan" → ["homeassistant", "home", "assistant"]."""
    t = str(text or "").lower().split("://")[-1].split("/")[0].split(":")[0]
    first = t.split(".")[0]
    joined = re.sub(r"[^a-z0-9]", "", first)
    out = [joined, re.sub(r"\d+$", "", joined)]
    out += [re.sub(r"\d+$", "", w) for w in re.split(r"[^a-z0-9]+", first) if w]
    return [w for w in dict.fromkeys(out) if w]


def guess(*texts: str | None) -> str | None:
    """Het eerste icoon dat past bij een van de teksten (op volgorde: de beste eerst), of None."""
    for text in texts:
        for w in _words(text or ""):
            if w in ICONS:
                return ICONS[w]
    return None
