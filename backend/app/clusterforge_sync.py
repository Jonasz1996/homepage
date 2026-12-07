"""ClusterForge beheert een deel van het dashboard: een groep per cluster en een tegel per cluster en per node.

Aan te zetten in het mini dashboard van een ClusterForge-tegel (overzicht, zonder `cluster`): die tegel is dan de
bron. Elke 5 minuten (en met "nu synchroniseren") vraagt de worker de clusters en nodes aan ClusterForge en zet het
dashboard gelijk:

- per cluster een groep op de gekozen pagina (standaard een eigen pagina "ClusterForge"), nodes zonder cluster in
  "Losse nodes";
- in die groep een tegel voor het cluster (check rood zolang het niet in orde is) en een tegel per node (check rood
  als de node offline of down is, behalve in onderhoud);
- nieuw in ClusterForge = nieuwe tegel, hernoemd of naar een ander cluster = bijgewerkt, weg in ClusterForge = weg
  hier.

Alleen tegels met `cf_beheer` in de instellingen zijn van ClusterForge; met de hand gemaakte tegels (ook in die
groepen) blijven altijd staan. Van een beheerde tegel neemt ClusterForge de naam, de link, de omschrijving en de groep;
icoon, plaats, check, notities en onderhoud blijven wat je zelf zet.

Veiligheid: lukt het ophalen niet, dan verandert er niets. Zou één ronde meer dan de helft van de beheerde tegels
(en meer dan 3) weghalen, dan haalt de worker niets weg en meldt hij het: "nu synchroniseren" doet het dan wel. Kent
ClusterForge /nodes nog niet, dan komen er alleen groepen en clustertegels, en blijven bestaande nodetegels staan.
Elke ronde met wijzigingen is een revisie (terug te zetten zoals elke wijziging van de layout).
"""

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from . import icoonraden, plugins
from .db import ensure_state
from .deps import notify
from .integrations import IntegrationError, build
from .integrations.base import cell
from .integrations.clusterforge import ClusterForge
from .layout import record_revision
from .models import Group, Page, Service
from .schemas import clean_tags

log = logging.getLogger("homepage.clusterforge")

STATE_KEY = "clusterforge_beheer"
EVERY = 300
MARK = "cf_beheer"
LOOSE = "_los"
LOOSE_NAME = "Losse nodes"
PAGE_NAME = "ClusterForge"
CHECK = {"type": "api", "interval": 60}
# Kritiek voor ntfy (ronde 7 nr. 5): het beheer zet "kritiek" op beheerde tegels, en onthoudt met CF_KRITIEK dat het
# dat zelf deed. Zo haalt uitzetten alleen weg wat het beheer zette, niet wat je zelf kritiek noemde.
CF_KRITIEK = "cf_kritiek"
KRITIEK_KEUZES = ("", "clusters", "alles")
# Zoveel namen van tegels die de veiligheidsrem tegenhoudt, tonen we (ronde 7 nr. 2).
HELD_NAMES = 20
# Onderhoud uit ClusterForge op de tegel van een node (ronde 5 nr. 2). In de instellingen van de tegel staat tot wanneer
# het beheer het onderhoud zette; staat er iets anders in maintenance_until, dan zette jij het en blijft het van jou.
# Elke ronde een uur verder: stopt de sync, dan loopt het onderhoud vanzelf af.
CF_ONDERHOUD = "cf_onderhoud"
# Ronde 21 nr. 4: de tags die de sync zet (in de config, om ze bij een volgende sync te kunnen vervangen).
CF_TAG = "clusterforge"
CF_TAGS = "cf_tags"
TAG_HERSTART = "herstart"
TAG_UPDATES = "updates"
ONDERHOUD_VOOR = timedelta(hours=1)


def tile_base(src: Service, integ: ClusterForge) -> dict:
    """Hoe een nieuwe tegel aan ClusterForge hangt: dezelfde API als de bron, of dezelfde url en sleutels."""
    if src.api_id:
        return {"api_id": src.api_id, "config": {}, "secrets": None}
    config = {k: v for k, v in (src.config or {}).items() if k not in ("cluster", "soc", "node", MARK)}
    # De url van de API altijd in de instellingen: de url van de tegel zelf is de link naar ClusterForge.
    return {"api_id": None, "config": {**config, "url": integ.base}, "secrets": src.secrets}


def critical(s: Service, mark: str, want: str) -> None:
    """want: "" (niets), "clusters" (de clustertegels) of "alles" (ook de nodes)."""
    on = want == "alles" or (want == "clusters" and mark.startswith("cluster:"))
    cfg = dict(s.config or {})
    if on and not cfg.get("kritiek"):
        cfg["kritiek"] = True
        cfg[CF_KRITIEK] = True
    elif not on and cfg.get(CF_KRITIEK):
        cfg.pop("kritiek", None)
        cfg.pop(CF_KRITIEK, None)
    s.config = cfg


def cf_tags(slug: str | None, env: str | None = None) -> list[str]:
    """Ronde 21 nr. 4: elke beheerde tegel heeft de tag clusterforge en die van zijn cluster (#clusterforge, #<slug>).
    Ronde 23 nr. 5: en de omgeving van het cluster (prod, test, ...), als ClusterForge die kent."""
    return clean_tags([CF_TAG, slug or "", str(env or "").strip()])


def node_tags(n: dict) -> list[str]:
    """De tags van een node in ClusterForge (een lijst tekst); wat hier geen geldige tag is, valt weg."""
    raw = n.get("tags")
    return clean_tags([t for t in raw if isinstance(t, str)]) if isinstance(raw, list) else []


def state_tags(n: dict) -> list[str]:
    """Ronde 25 nr. 6: #herstart als de node een herstart nodig heeft, #updates als er security-updates wachten. Ze gaan
    weg zodra ClusterForge dat niet meer meldt (zoals de andere tags van de sync)."""
    out = []
    if n.get("reboot_required"):
        out.append(TAG_HERSTART)
    try:
        if int(n.get("updates_security") or 0) > 0:
            out.append(TAG_UPDATES)
    except (TypeError, ValueError):
        pass
    return out


def merge_tags(s: Service, want: list[str]) -> None:
    """De tags van ClusterForge gelijkzetten, eigen tags op de tegel houden. Wat de sync de vorige keer zette (en nu
    niet meer klopt, bv. een node in een andere cluster) gaat weg."""
    before = {t.lower() for t in (s.config or {}).get(CF_TAGS) or []}
    own = [t for t in (s.tags or []) if t.lower() not in before]
    s.tags = clean_tags(want + own)
    s.config = {**(s.config or {}), CF_TAGS: want}


def _desired(integ: ClusterForge, clusters: list[dict], nodes: list[dict] | None,
             raden: bool = False) -> tuple[dict, dict]:
    """(groepen {sleutel: naam}, tegels {merk: {...}}) zoals ClusterForge ze nu ziet."""
    groups: dict[str, str] = {}
    tiles: dict[str, dict] = {}
    slugs: dict[str, str] = {}
    envs: dict[str, str] = {}
    for c in clusters:
        cid = str(c.get("id") or c.get("slug"))
        groups[cid] = str(c.get("name") or c.get("slug"))[:80]
        slugs[cid] = str(c.get("slug") or cid)
        envs[cid] = str(c.get("environment") or "")
        kind = " · ".join(x for x in (c.get("type"), c.get("environment")) if x)
        tiles[f"cluster:{cid}"] = {"group": cid, "name": str(c.get("name") or c.get("slug"))[:80],
                                   "url": integ.link(c.get("url")), "description": f"cluster{' · ' + kind if kind else ''}",
                                   "config": {"cluster": str(c.get("slug") or cid)},
                                   # Plugin Iconen raden: het icoon van wat er draait (postgres, mariadb, ...).
                                   "icon": (icoonraden.guess(c.get("type"), c.get("slug"), c.get("name")) if raden
                                            else None) or "mdi-server-network",
                                   "order": (0, ""), "tags": cf_tags(slugs[cid], envs[cid])}
    for n in nodes or []:
        cid = str(n.get("cluster_id") or "")
        if cid and cid not in groups:
            continue  # cluster niet zichtbaar met dit token
        g = cid or LOOSE
        if g == LOOSE:
            groups[LOOSE] = LOOSE_NAME
        desc = " · ".join(str(x) for x in (n.get("role"), n.get("primary_ip")) if x)
        tiles[f"node:{n['id']}"] = {"group": g, "name": str(n.get("hostname") or n["id"])[:80],
                                    "url": integ.link(n.get("url")), "description": desc[:255] or None,
                                    "config": {"node": str(n["id"])}, "icon": "mdi-server",
                                    "order": (1, str(n.get("hostname") or "").lower()),
                                    "onderhoud": bool(n.get("maintenance")),
                                    # Ronde 22 nr. 4: ook de tags die de node in ClusterForge heeft; ronde 24
                                    # nr. 6: en zijn rol (primary, replica, ...), die na een failover meeverhuist.
                                    "tags": clean_tags(cf_tags(slugs.get(cid), envs.get(cid))
                                                       + [str(n.get("role") or "").strip()] + state_tags(n)
                                                       + node_tags(n))}
    return groups, tiles


def _utc(t: datetime | None) -> datetime | None:
    return t.replace(tzinfo=timezone.utc) if t is not None and t.tzinfo is None else t


def maintenance(s: Service, want: bool, now: datetime) -> bool:
    """Het onderhoud van ClusterForge op de tegel zetten, verlengen of weghalen. Geeft True als het aan- of uitging.
    Eigen onderhoud (met de hand gezet, of door jou veranderd) laat het staan."""
    config = dict(s.config or {})
    ours = config.get(CF_ONDERHOUD)
    until = _utc(s.maintenance_until)
    if ours and (until is None or until.isoformat() != ours):
        config.pop(CF_ONDERHOUD)  # jij veranderde het onderhoud: vanaf nu van jou
        s.config, ours = config, None
    if want:
        if ours is None and until is not None and until > now:
            return False  # eigen onderhoud loopt nog
        new = (now + ONDERHOUD_VOOR).replace(microsecond=0)
        s.maintenance_until = new
        s.config = {**config, CF_ONDERHOUD: new.isoformat()}
        return ours is None
    if ours:
        s.maintenance_until = None
        config.pop(CF_ONDERHOUD)
        s.config = config
        return True
    return False


def node_attention(clusters: list[dict], nodes: list[dict]) -> list[dict]:
    """Nodes met beveiligingsupdates of een herstart nodig, per cluster (ronde 3 nr. 5): Aandacht toont ze. Een node in
    onderhoud of uitgefaseerd telt niet mee."""
    names = {str(c.get("id") or c.get("slug")): str(c.get("name") or c.get("slug")) for c in clusters}
    out: dict[str, dict] = {}
    for n in nodes:
        sec, reboot = int(n.get("updates_security") or 0), bool(n.get("reboot_required"))
        if not (sec or reboot) or n.get("maintenance") or n.get("lifecycle") not in (None, "", "active"):
            continue
        cid = str(n.get("cluster_id") or "")
        c = out.setdefault(cid or LOOSE, {"cluster": cid or LOOSE, "name": names.get(cid, LOOSE_NAME), "nodes": []})
        c["nodes"].append({"host": str(n.get("hostname") or n.get("id"))[:80], "security": sec, "reboot": reboot})
    for c in out.values():
        c["nodes"].sort(key=lambda x: x["host"].lower())
    return sorted(out.values(), key=lambda c: c["name"].lower())


# Ronde 16 nr. 3: open incidenten van deze niveaus komen in Aandacht (laag niet: dat toont de clustertegel).
INCIDENT_WORST = ("critical", "high")


def incident_attention(clusters: list[dict]) -> list[dict]:
    """Clusters met open incidenten van niveau hoog of kritiek, voor Aandacht."""
    out = []
    for c in clusters:
        try:
            n = int(c.get("incidents_open") or 0)
        except (TypeError, ValueError):
            n = 0
        worst = str(c.get("incidents_worst") or "")
        if n > 0 and worst in INCIDENT_WORST:
            out.append({"cluster": str(c.get("id") or c.get("slug") or ""), "name": str(c.get("name") or c.get("slug"))[:80],
                        "open": n, "worst": worst})
    return sorted(out, key=lambda c: c["name"].lower())


SOC_RANK = {"verhoogd": 1, "kritiek": 2}
SOC_NOTE = {0: "ok", 1: "warn", 2: "err"}


def soc_notify(db, prev: dict | None, new: dict | None, service_id: int | None) -> None:
    """Ronde 14 nr. 7: een melding als het beveiligingsniveau stijgt of daalt (verhoogd en kritiek tellen; de rest is
    rustig). Kritiek, of terug uit kritiek, ook op de gsm. Niets als het SOC (nog) niet te zien is."""
    if new is None:
        return
    was = SOC_RANK.get(str((prev or {}).get("level") or ""), 0)
    now = SOC_RANK.get(str(new.get("level") or ""), 0)
    if was == now:
        return
    label = new.get("label") or new.get("level")
    if now > was:
        title = f"ClusterForge: beveiliging {label}"
        body = (new.get("reason") or "geen reden opgegeven") + ". Kijk in ClusterForge bij het beveiligingsoverzicht (SOC)."
    else:
        title = f"ClusterForge: beveiliging terug naar {label}"
        body = new.get("reason") or None
    notify(db, title, body, level=SOC_NOTE[now], source="clusterforge", service_id=service_id,
           push=2 in (was, now), key="cf-soc", recovers=SOC_NOTE[was] if now == 0 else None,
           data={"soc": {"van": (prev or {}).get("level"), "naar": new.get("level")}})


def soc_state(s: dict | None, integ: ClusterForge) -> dict | None:
    """Wat Aandacht van het SOC-overzicht nodig heeft: niveau, label, reden en de link."""
    if not isinstance(s, dict) or not s.get("level"):
        return None
    try:  # ronde 15 nr. 6: nodes zonder bescherming (CrowdSec of firewall)
        unprot = max(0, int(s.get("nodes_unprotected") or 0))
    except (TypeError, ValueError):
        unprot = 0
    return {"level": str(s.get("level"))[:20], "label": str(s.get("level_label") or s.get("level"))[:40],
            "reason": str(s.get("reason") or "")[:300], "url": integ.link(s.get("url")),
            "unprotected": unprot, "protected": str(s.get("protected") or "")[:20]}


def failovers(prev: dict, clusters: list[dict]) -> tuple[dict, list[dict]]:
    """Ronde 9 nr. 6: welke VIP's naar een andere node gingen sinds de vorige ronde.

    Geeft (nieuwe stand {cluster: node}, [{cluster, name, vip, van, naar}]). Een VIP zonder node is een storing, geen
    failover: die toont de check van het cluster al; de vorige node blijft dan onthouden, zodat de wissel erna toch
    gemeld wordt."""
    now: dict[str, str] = {}
    moved: list[dict] = []
    for c in clusters:
        key = str(c.get("id") or c.get("slug") or "")
        if not key or not c.get("vip"):
            continue
        owner = str(c.get("vip_owner") or "")
        old = str((prev or {}).get(key) or "")
        if not owner:
            if old:
                now[key] = old
            continue
        now[key] = owner
        if old and old != owner:
            moved.append({"cluster": key, "slug": str(c.get("slug") or key), "name": str(c.get("name") or key),
                          "vip": str(c.get("vip")), "van": old, "naar": owner})
    return now, moved


FAILOVER_LOG = 50
FAILOVER_SHOWN = 10


def log_failovers(log: list | None, moved: list[dict], at: str) -> list[dict]:
    """Ronde 10 nr. 4: de laatste VIP-wissels, nieuwste eerst, voor het mini dashboard van de clustertegel."""
    return ([{**m, "at": at} for m in moved] + [e for e in (log or []) if isinstance(e, dict)])[:FAILOVER_LOG]


def failover_section(log: list | None, cluster: str) -> dict:
    """De tabel "laatste failovers" voor een cluster (config.cluster van de tegel: slug of id)."""
    rows = [e for e in (log or []) if isinstance(e, dict) and cluster and cluster in (e.get("cluster"), e.get("slug"))]
    return {"kind": "table", "title": "laatste failovers", "columns": ["wanneer", "VIP", "van", "naar"],
            "empty": "Geen failover gezien sinds het beheer loopt.",
            "rows": [[cell(_local(e.get("at"))), cell(e.get("vip")), cell(e.get("van")), cell(e.get("naar"), "warn")]
                     for e in rows[:FAILOVER_SHOWN]]}


def _local(at) -> str:
    from .config import tzinfo
    try:
        return datetime.fromisoformat(str(at)).astimezone(tzinfo()).strftime("%d/%m %H:%M")
    except (TypeError, ValueError):
        return str(at or "—")


async def _page(db: AsyncSession, value: dict) -> Page:
    page = await db.get(Page, value.get("page_id")) if value.get("page_id") else None
    if page is None:
        pos = (await db.execute(select(func.coalesce(func.max(Page.position), -1)))).scalar_one() + 1
        page = Page(name=PAGE_NAME, icon="mdi-server-network", position=pos)
        db.add(page)
        await db.flush()
    return page


async def sync(db: AsyncSession, http, force: bool = False) -> dict:  # noqa: C901
    """Eén ronde. Geeft terug wat er veranderde (of waarom niet)."""
    st = await ensure_state(db, STATE_KEY, {})
    value = dict(st.value or {})
    sid = value.get("service_id")
    if not sid:
        return {"skipped": True}
    now = datetime.now(timezone.utc).isoformat()

    def done(result: dict) -> dict:
        # Sinds wanneer het misloopt en wanneer het laatst lukte: Aandacht toont het na een uur (ronde 2 nr. 8).
        if result.get("error"):
            value.setdefault("failing_since", now)
        else:
            value.pop("failing_since", None)
            value["last_ok"] = now
        st.value = {**value, "last": {"at": now, **result}}
        return result

    src = await db.get(Service, sid)
    if src is None or src.type != "clusterforge":
        return done({"error": "De ClusterForge-tegel van het beheer bestaat niet meer: kies een andere."})
    try:
        integ = build(src, http)
        if not isinstance(integ, ClusterForge):
            raise IntegrationError("Geen ClusterForge-integratie")
        clusters = await integ.clusters()
        nodes = await integ.nodes() if value.get("nodes", True) else []
    except IntegrationError as e:
        return done({"error": str(e)[:300]})
    # Ronde 13 nr. 3: het beveiligingsoverzicht, voor Aandacht. Een token voor enkele clusters ziet het niet: dan weg.
    prev_soc = value.get("soc")
    value["soc"] = soc_state(await integ.soc_or_none(), integ)
    soc_notify(db, prev_soc, value["soc"], value.get("service_id"))

    groups_want, tiles_want = _desired(integ, clusters, nodes, await plugins.enabled(db, "autoicoon"))
    value["incidenten"] = incident_attention(clusters)
    value["vip"], moved = failovers(value.get("vip") or {}, clusters)
    if moved:
        value["failover_log"] = log_failovers(value.get("failover_log"), moved, now)
    if nodes is not None:
        value["aandacht"] = node_attention(clusters, nodes)
    page = await _page(db, value)
    value["page_id"] = page.id

    # Groepen: die van ClusterForge houden (naam en pagina komen van het beheer), ontbrekende maken.
    gmap: dict[str, int] = dict(value.get("groups") or {})
    groups: dict[str, Group] = {}
    for key, name in groups_want.items():
        g = await db.get(Group, gmap.get(key)) if gmap.get(key) else None
        if g is None:
            pos = (await db.execute(select(func.coalesce(func.max(Group.position), -1))
                                    .where(Group.page_id == page.id))).scalar_one() + 1
            g = Group(page_id=page.id, name=name, position=pos)
            db.add(g)
            await db.flush()
        else:
            if g.name != name:
                g.name = name
            if g.page_id != page.id:  # een andere pagina gekozen: de groepen verhuizen mee
                g.page_id = page.id
        groups[key] = g
        gmap[key] = g.id

    every = list((await db.execute(select(Service).where(Service.type == "clusterforge"))).scalars())
    managed = {str((s.config or {}).get(MARK)): s for s in every if (s.config or {}).get(MARK)}
    # Tegels die je al eerder per cluster of node maakte (tegels per cluster): die neemt het beheer over in plaats
    # van er een tweede naast te zetten. De bron zelf nooit.
    loose = {}
    for s in every:
        c = s.config or {}
        if c.get(MARK) or s.id == src.id or c.get("soc"):
            continue
        for k in ("cluster", "node"):
            if c.get(k):
                loose.setdefault((k, str(c[k]).strip().lower()), s)
    by_alias = {}
    for c in clusters:
        for a in (c.get("id"), c.get("slug"), c.get("name")):
            if a:
                by_alias[("cluster", str(a).lower())] = f"cluster:{c.get('id') or c.get('slug')}"
    for n in nodes or []:
        for a in (n.get("id"), n.get("hostname")):
            if a:
                by_alias[("node", str(a).lower())] = f"node:{n['id']}"
    for key, s in loose.items():
        mark = by_alias.get(key)
        if mark and mark not in managed:
            managed[mark] = s
    base = tile_base(src, integ)
    want_critical = value.get("kritiek") if value.get("kritiek") in KRITIEK_KEUZES else ""
    added = changed = removed = onderhoud = 0
    # Welke tegels erbij kwamen of weggingen (ronde 8 nr. 4), voor de melding en het beheer.
    added_names: list[str] = []
    removed_names: list[str] = []
    when = datetime.now(timezone.utc)
    for mark, t in sorted(tiles_want.items(), key=lambda kv: (kv[1]["group"], kv[1]["order"])):
        g = groups[t["group"]]
        s = managed.get(mark)
        config = {**base["config"], **t["config"], MARK: mark}
        if s is None:
            pos = (await db.execute(select(func.coalesce(func.max(Service.position), -1))
                                    .where(Service.group_id == g.id))).scalar_one() + 1
            s = Service(group_id=g.id, name=t["name"], url=(t["url"] or "")[:500] or None, description=t["description"],
                        icon=t["icon"], position=pos, type="clusterforge", config={**config, CF_TAGS: t["tags"]},
                        secrets=base["secrets"], api_id=base["api_id"], parent_id=src.id, check=dict(CHECK),
                        tags=t["tags"])
            if t.get("onderhoud"):
                maintenance(s, True, when)
            critical(s, mark, want_critical)
            db.add(s)
            added += 1
            added_names.append(s.name)
            continue

        def layout(x: Service) -> tuple:
            # Het onderhoud is geen wijziging aan de indeling: geen versie, niet bij "bijgewerkt".
            return (x.name, x.url, x.description, x.group_id,
                    {k: v for k, v in (x.config or {}).items()
                     if k not in (CF_ONDERHOUD, "kritiek", CF_KRITIEK, CF_TAGS)},
                    x.api_id)
        before = layout(s)
        s.name, s.url, s.description, s.group_id = t["name"], (t["url"] or "")[:500] or None, t["description"], g.id
        # Eigen instellingen op de tegel (bv. zabbix) houden; de sleutels van ClusterForge gelijkzetten.
        s.config = {**{k: v for k, v in (s.config or {}).items() if k not in ("cluster", "node")}, **config}
        s.api_id = base["api_id"]
        if not base["api_id"]:
            s.secrets = base["secrets"]
        merge_tags(s, t["tags"])
        critical(s, mark, want_critical)
        if before != layout(s):
            changed += 1
        if mark.startswith("node:") and maintenance(s, bool(t.get("onderhoud")), when):
            onderhoud += 1

    gone = [s for mark, s in managed.items() if mark not in tiles_want
            and not (nodes is None and mark.startswith("node:"))]
    held = 0
    held_names: list[str] = []
    if gone and not force and len(gone) > 3 and len(gone) * 2 > len(managed):
        held = len(gone)  # veiligheidsrem: niets weghalen
        # Welke tegels (ronde 7 nr. 2): zo weet je wat "nu synchroniseren" weghaalt.
        held_names = sorted((s.name for s in gone), key=str.lower)[:HELD_NAMES]
        gone = []
    for s in gone:
        removed_names.append(s.name)
        await db.delete(s)
        removed += 1
    await db.flush()

    # Groepen van ClusterForge die niet meer nodig zijn: weg als er niets meer in staat (met de hand gemaakte tegels
    # houden de groep).
    for key, gid in list(gmap.items()):
        if key in groups_want:
            continue
        g = await db.get(Group, gid)
        left = 0 if g is None else (await db.execute(select(func.count(Service.id))
                                                     .where(Service.group_id == gid))).scalar_one()
        if g is not None and not left:
            await db.delete(g)
        if g is None or not left:
            gmap.pop(key)
    value["groups"] = gmap

    added_names = sorted(added_names, key=str.lower)[:HELD_NAMES]
    removed_names = sorted(removed_names, key=str.lower)[:HELD_NAMES]
    result = {"added": added, "changed": changed, "removed": removed, "held": held, "held_names": held_names,
              "added_names": added_names, "removed_names": removed_names,
              "onderhoud": onderhoud,
              "clusters": len(clusters),
              "nodes": None if nodes is None else len(nodes), "error": None}
    if added or changed or removed:
        summary = f"ClusterForge: {added} tegels nieuw, {changed} bijgewerkt, {removed} weg"
        await record_revision(db, None, summary)
        body = "\n".join(f"{what}: {', '.join(names)}{', ...' if n > len(names) else ''}"
                          for what, names, n in (("Nieuw", added_names, added), ("Weg", removed_names, removed))
                          if names) or None
        notify(db, summary, body, level="info", source="clusterforge", push=False)
    for m in moved:
        tile = managed.get(f"cluster:{m['cluster']}")
        notify(db, f"ClusterForge {m['name']}: failover naar {m['naar']}",
               f"De VIP {m['vip']} van {m['name']} ging van {m['van']} naar {m['naar']}. "
               "Kijk in ClusterForge waarom de vorige node hem losliet.",
               level="warn", source="clusterforge", service_id=tile.id if tile is not None and tile.id else None,
               key=f"cf-failover:{m['cluster']}", data={"failover": m})
    result["failovers"] = moved
    if held:
        notify(db, f"ClusterForge: {held} beheerde tegels zouden weg moeten, niets weggehaald",
               "Meer dan de helft van de tegels van ClusterForge verdween in één keer (token ingetrokken of beperkt?): "
               + ", ".join(held_names) + (", ..." if held > len(held_names) else "") + ". "
               "Klopt het, kies dan in het mini dashboard van de ClusterForge-tegel 'nu synchroniseren'.",
               level="warn", source="clusterforge", key="clusterforge-rem")
    return done(result)


async def run(db: AsyncSession, http) -> dict:
    """Voor de worker: elke 5 minuten, alleen als het beheer aan staat."""
    try:
        return await sync(db, http)
    except Exception:
        log.exception("ClusterForge-beheer mislukt")
        raise
