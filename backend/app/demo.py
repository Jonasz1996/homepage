"""Demodata voor screenshots, de demo-GIF en wie het dashboard eerst wil uitproberen.

    python -m app.demo [--target URL] [--force]
    docker compose exec api python -m app.demo --target http://api:8000/api/ping

Maakt twee pagina's met verzonnen diensten (example.com, documentatie-IP's 192.0.2.x), een week aan checks met
grafieken, één tegel die down is, en een paar meldingen. Geen echte namen, adressen of sleutels. De checks gaan naar
--target (standaard de eigen /api/ping), zodat de tegels ook na het zaaien groen blijven. Weigert op een dashboard
dat al tegels heeft, tenzij --force (dan komt de demo erbij, er wordt niets gewist).
"""
from __future__ import annotations

import argparse
import asyncio
import math
import random
import sys
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from .db import get_maker
from .models import CheckResult, Event, Group, Notification, Page, Service, ServiceState
from .monitoring import rollup
from .schemas import clean_check

DEFAULT_TARGET = "http://127.0.0.1:8000/api/ping"
# Een adres dat nooit antwoordt (TEST-NET-1, RFC 5737): de tegel die down is.
DOWN_TARGET = "http://192.0.2.10:8080/"

# (pagina, [(groep, [(naam, omschrijving, url, icoon, tags, gemiddelde latency in ms)])])
DEMO: list[tuple[str, list[tuple[str, list[tuple]]]]] = [
    ("Home", [
        ("Media", [
            ("Jellyfin", "Movies and series", "https://jellyfin.example.com", "jellyfin.png", ["media"], 9),
            ("Sonarr", "Series", "https://sonarr.example.com", "sonarr.png", ["media"], 7),
            ("Radarr", "Movies", "https://radarr.example.com", "radarr.png", ["media"], 8),
            ("Audiobookshelf", "Audiobooks and podcasts", "https://books.example.com", "audiobookshelf.png",
             ["media"], 11),
        ]),
        ("Infrastructure", [
            ("Proxmox", "Virtualisation cluster", "https://pve.example.com", "proxmox.png", ["critical"], 14),
            ("Proxmox Backup", "Nightly backups", "https://pbs.example.com", "proxmox.png", ["backup"], 16),
            ("Nginx Proxy Manager", "Reverse proxy", "https://npm.example.com", "nginx-proxy-manager.png",
             ["critical"], 6),
            ("AdGuard Home", "DNS filtering", "https://dns.example.com", "adguard-home.png", ["critical"], 4),
        ]),
        ("Home", [
            ("Home Assistant", "Smart home", "https://ha.example.com", "home-assistant.png", [], 12),
            ("Nextcloud", "Files and calendar", "https://cloud.example.com", "nextcloud.png", [], 23),
            ("Vaultwarden", "Passwords", "https://vault.example.com", "vaultwarden.png", ["critical"], 8),
            ("Paperless", "Scanned documents", "https://paperless.example.com", "paperless-ngx.png", [], 19),
        ]),
    ]),
    ("Lab", [
        ("Development", [
            ("Gitea", "Git repositories", "https://git.example.com", "gitea.png", ["dev"], 10),
            ("Woodpecker CI", "Builds", "https://ci.example.com", "woodpecker-ci.png", ["dev"], 13),
            ("Portainer", "Containers", "https://portainer.example.com", "portainer.png", ["dev"], 9),
        ]),
        ("Network", [
            ("OPNsense", "Firewall", "https://fw.example.com", "opnsense.png", ["critical"], 3),
            ("UniFi", "Wi-Fi", "https://unifi.example.com", "unifi.png", [], 15),
            ("Old NAS", "Retired storage, powered off", "http://192.0.2.10:8080", "synology.png", [], None),
        ]),
    ]),
]


def _latency(base: float, i: int, rnd: random.Random) -> float:
    """Een rustige grafiek: een dagritme en een beetje ruis, af en toe een piek."""
    day = 1 + 0.25 * math.sin(i / 288 * 2 * math.pi)
    spike = 3 if rnd.random() < 0.01 else 1
    return round(max(1.0, base * day * spike * rnd.uniform(0.85, 1.15)), 1)


async def seed(target: str = DEFAULT_TARGET, force: bool = False, days: int = 7, step_min: int = 5,
               now: datetime | None = None, maker=None) -> dict:
    now = now or datetime.now(timezone.utc)
    rnd = random.Random(42)  # noqa: S311 (demodata, geen geheim)
    async with (maker or get_maker())() as db:
        if not force and (await db.execute(select(func.count(Service.id)))).scalar_one():
            raise SystemExit("There are tiles already; use --force to add the demo anyway.")
        page_pos = (await db.execute(select(func.coalesce(func.max(Page.position), -1)))).scalar_one() + 1
        services: list[tuple[Service, float | None]] = []
        for p_i, (page_name, groups) in enumerate(DEMO):
            page = Page(name=page_name, position=page_pos + p_i)
            db.add(page)
            await db.flush()
            for g_i, (group_name, items) in enumerate(groups):
                group = Group(page_id=page.id, name=group_name, position=g_i)
                db.add(group)
                await db.flush()
                for s_i, (name, desc, url, icon, tags, lat) in enumerate(items):
                    svc = Service(group_id=group.id, position=s_i, name=name, description=desc, url=url, icon=icon,
                                  tags=tags, check=clean_check({"type": "http", "interval": 60,
                                                                "target": target if lat else DOWN_TARGET}),
                                  config={}, created_at=now - timedelta(days=days))
                    db.add(svc)
                    services.append((svc, lat))
        await db.flush()

        start = now - timedelta(days=days)
        n = days * 24 * 60 // step_min
        for svc, lat in services:
            rows = []
            for i in range(n):
                ts = start + timedelta(minutes=i * step_min)
                if lat is None:
                    # Twee dagen geleden uitgevallen.
                    ok = ts < now - timedelta(days=2)
                    rows.append(CheckResult(service_id=svc.id, ts=ts, ok=ok, latency_ms=20.0 if ok else None,
                                            status_code=200 if ok else None,
                                            error=None if ok else "ConnectTimeout"))
                    continue
                # Sonarr had gisteren een korte storing van twintig minuten.
                down = svc.name == "Sonarr" and now - timedelta(hours=27) <= ts < now - timedelta(hours=26, minutes=40)
                rows.append(CheckResult(service_id=svc.id, ts=ts, ok=not down,
                                        latency_ms=None if down else _latency(lat, i, rnd),
                                        status_code=None if down else 200, error="HTTP 502" if down else None))
            db.add_all(rows)
            last = rows[-1]
            db.add(ServiceState(service_id=svc.id, status="up" if last.ok else "down",
                                since=start if last.ok else now - timedelta(days=2), last_check=last.ts,
                                latency_ms=last.latency_ms, fail_count=0 if last.ok else 3,
                                last_error=last.error))
        await db.flush()
        await rollup._roll(db, rollup.floor_hour(start), rollup.floor_hour(now - rollup.LATE))

        by_name = {s.name: s for s, _ in services}
        sonarr, nas = by_name["Sonarr"], by_name["Old NAS"]
        db.add_all([
            Notification(ts=now - timedelta(hours=27), level="err", title="Sonarr is down", body="HTTP 502",
                         source="monitor", service_id=sonarr.id, read_at=now, pushed_at=now),
            Notification(ts=now - timedelta(hours=26, minutes=40), level="ok", title="Sonarr is reachable again",
                         body="Down for 20 minutes", source="monitor", service_id=sonarr.id, pushed_at=now),
            Notification(ts=now - timedelta(days=2), level="err", title="Old NAS is down", body="ConnectTimeout",
                         source="monitor", service_id=nas.id, pushed_at=now),
            Event(ts=now - timedelta(hours=27), kind="storing", level="err", title="Sonarr down",
                  service_id=sonarr.id, data={"down_s": 1200},
                  note="Container restarted after an update; fixed by itself."),
            Event(ts=now - timedelta(days=2), kind="storing", level="err", title="Old NAS down", service_id=nas.id),
        ])
        await db.commit()
        return {"pages": len(DEMO), "services": len(services), "checks": len(services) * n}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m app.demo", description="Fill the dashboard with demo data.")
    ap.add_argument("--target", default=DEFAULT_TARGET, help=f"URL the demo checks call (default {DEFAULT_TARGET})")
    ap.add_argument("--force", action="store_true", help="add the demo even if there are tiles already")
    ap.add_argument("--days", type=int, default=7, help="days of check history (default 7)")
    args = ap.parse_args(argv)
    out = asyncio.run(seed(args.target, args.force, max(1, min(args.days, 30))))
    print(f"Demo ready: {out['pages']} pages, {out['services']} tiles, {out['checks']} checks.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
