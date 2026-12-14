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
from .health import probe
from .health import scan as health_scan
from .models import AppState, CheckResult, Event, Group, Notification, Page, Reading, Service, ServiceState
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
        _extras(db, now, by_name)
        await db.commit()
        return {"pages": len(DEMO), "services": len(services), "checks": len(services) * n}


def _disk(dev: str, model: str, serial: str, size_tb: float, temp: int, hours: int, ssd: bool = False,
          realloc: int = 0, wear: int | None = None) -> dict:
    """Een schijf zoals smartctl --json ze geeft (verzonnen, voor de demo)."""
    attrs = [{"id": 5, "name": "Reallocated_Sector_Ct", "raw": {"value": realloc}}]
    if wear is not None:
        attrs.append({"id": 231, "name": "SSD_Life_Left", "value": 100 - wear, "raw": {"value": 100 - wear}})
    return probe.smart(dev, {"model_name": model, "serial_number": serial,
                             "user_capacity": {"bytes": int(size_tb * 1e12)}, "rotation_rate": 0 if ssd else 7200,
                             "device": {"protocol": "ATA"}, "smart_status": {"passed": True},
                             "power_on_time": {"hours": hours}, "temperature": {"current": temp},
                             "ata_smart_attributes": {"table": attrs}})


def _extras(db, now: datetime, by_name: dict) -> None:
    """Gezondheid (schijven), tijdlijn en CVE-radar voor de screenshots. Alles verzonnen: example-namen, TEST-NET."""
    nodes = [
        {"key": "demo:1", "name": "pve-01", "host": "192.0.2.21", "virt": "none", "model": "Mini PC N100",
         "cpu_temp": 47.0, "disks": [_disk("/dev/nvme0n1", "Example NVMe 1TB", "DEMO0001", 1.0, 41, 8120, ssd=True,
                                           wear=12),
                                     _disk("/dev/sda", "Example HDD 4TB", "DEMO0002", 4.0, 36, 23110)]},
        {"key": "demo:2", "name": "pve-02", "host": "192.0.2.22", "virt": "none", "model": "Tower server",
         "cpu_temp": 52.0, "disks": [_disk("/dev/sda", "Example SSD 500GB", "DEMO0003", 0.5, 39, 30880, ssd=True,
                                           wear=83),
                                     _disk("/dev/sdb", "Example HDD 8TB", "DEMO0004", 8.0, 44, 41870, realloc=8),
                                     _disk("/dev/sdc", "Example HDD 8TB", "DEMO0005", 8.0, 43, 41870)]},
    ]
    for m in nodes:
        health_scan.evaluate(m, now)
        for i in range(36):  # zes uur temperatuur
            ts = now - timedelta(minutes=10 * i)
            db.add(Reading(target=m["key"], sensor="cpu", ts=ts, value=m["cpu_temp"] + math.sin(i / 4) * 3))
    db.add(AppState(key=health_scan.STATE_KEY, value={"checked_at": now.isoformat(), "hosts": nodes}))

    jelly = by_name.get("Jellyfin")
    db.add_all([
        Event(ts=now - timedelta(hours=3), kind="updates", level="ok", title="pve-01: 14 updates installed",
              body="linux-image, openssl, ... (snapshot first, all services came back)"),
        Event(ts=now - timedelta(hours=9), kind="backup", level="ok", title="Nightly backup finished",
              body="12 guests, 38 GB, verified"),
        Event(ts=now - timedelta(hours=20), kind="herstart", level="info", title="Jellyfin restarted",
              service_id=jelly.id if jelly else None),
        Event(ts=now - timedelta(days=3), kind="capaciteit", level="warn", title="pve-02/local-lvm 85% full",
              body="full in about 40 days at this rate"),
        Event(ts=now - timedelta(days=4), kind="updates", level="warn", title="pve-02: 3 security updates waiting"),
    ])

    rows = [
        {"cve": "CVE-2099-0001", "merk": "OpenSSH", "leverancier": "Example", "product": "OpenSSH (demo)",
         "naam": "Demo: remote code execution in an SSH server", "toegevoegd": (now - timedelta(days=2)).date().isoformat(),
         "deadline": (now + timedelta(days=19)).date().isoformat(), "uitleg": "Fictional entry for the demo screenshots.",
         "actie": "Apply the vendor update.", "ransomware": False, "epss": 0.9123, "percentiel": 0.998},
        {"cve": "CVE-2099-0002", "merk": "nginx", "leverancier": "Example", "product": "nginx (demo)",
         "naam": "Demo: request smuggling in a reverse proxy", "toegevoegd": (now - timedelta(days=11)).date().isoformat(),
         "deadline": (now + timedelta(days=10)).date().isoformat(), "uitleg": "Fictional entry for the demo screenshots.",
         "actie": "Apply the vendor update.", "ransomware": False, "epss": 0.4410, "percentiel": 0.971},
        {"cve": "CVE-2099-0003", "merk": "Synology", "leverancier": "Example", "product": "NAS OS (demo)",
         "naam": "Demo: authentication bypass in a NAS web interface",
         "toegevoegd": (now - timedelta(days=25)).date().isoformat(),
         "deadline": (now - timedelta(days=4)).date().isoformat(), "uitleg": "Fictional entry for the demo screenshots.",
         "actie": "Apply the vendor update or disable the web interface.", "ransomware": True, "epss": 0.7302,
         "percentiel": 0.993},
    ]
    db.add(AppState(key="sec:cveradar", value={
        "ts": now.isoformat(), "poging": now.isoformat(), "nulmeting": False,
        "data": {"rijen": rows, "totaal": 1400, "catalogus": "demo", "uitgebracht": now.isoformat(),
                 "epss_fout": None, "merken": ["OpenSSH", "nginx", "Synology"], "nieuw": [],
                 "gezien": [r["cve"] for r in rows]}}))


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
