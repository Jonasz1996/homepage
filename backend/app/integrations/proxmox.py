"""Proxmox VE: nodes, VM's, containers en opslag via de API met een API-token."""

from typing import ClassVar
import asyncio
import re
from urllib.parse import quote

from .base import Integration, IntegrationError, cell, field, level_for, pct

NODE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.-]{0,62}$")
JOB_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
# Geen /: geneste pools past het dashboard niet aan.
POOL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")



def has_priv(perms: dict, priv: str, path: str) -> bool:
    """Mag een token priv op path, volgens het antwoord van /access/permissions ({pad: {recht: propagate}})? Op het pad
    zelf altijd; op een pad erboven alleen als het recht doorgegeven wordt (propagate 1)."""
    path = "/" + path.strip("/")
    for p, v in (perms or {}).items():
        if not isinstance(v, dict) or priv not in v:
            continue
        p = "/" + str(p).strip("/")
        if p == path or (v.get(priv) and (p == "/" or path.startswith(p + "/"))):
            return True
    return False

class Proxmox(Integration):
    name = "proxmox"
    label = "Proxmox VE"
    config_help: ClassVar[dict[str, str]] = {
        "url": "https://pve50.jbogaert.be (of https://192.168.0.50:8006)",
        "node": "optioneel: alleen deze node tonen",
        "insecure": "true bij een zelfondertekend certificaat",
    }
    secret_help: ClassVar[dict[str, str]] = {
        "username": "token-id om te lezen, bv. homepage@pve!dashboard (rol PVEAuditor)",
        "password": "geheim van dat token",
        "action_username": "optioneel, token-id voor acties, snapshots, updates en de hersteltest, bv. homepage-acties@pve!acties",
        "action_password": "geheim van het actietoken",
    }
    call_prefix = "/api2/json"
    actions: ClassVar[set[str]] = {"start", "shutdown", "reboot", "stop"}

    async def call_auth(self) -> dict:
        return {"headers": self.headers()}

    async def write_auth(self) -> dict:
        return {"headers": self.headers(write=True)}

    @property
    def split(self) -> bool:
        """Twee tokens: lezen (monitoring, kaart, capaciteit) en een apart token voor wat iets verandert."""
        return bool(self.secrets.get("action_username") and self.secrets.get("action_password"))

    def token_id(self, write: bool = False) -> str | None:
        """Welk token headers(write) gebruikt, zonder het geheim: voor de proefmodus."""
        return self.secrets.get("action_username" if write and self.split else "username")

    def headers(self, write: bool = False) -> dict:
        # Zonder actietoken doet het ene token alles, zoals vroeger.
        user, secret = self.need(*(("action_username", "action_password") if write and self.split else ("username", "password")))
        return {"Authorization": f"PVEAPIToken={user}={secret}"}

    async def get(self, path: str, write: bool = False):
        data = await self.request("GET", "/api2/json" + path, headers=self.headers(write))
        return (data or {}).get("data") or []

    async def backup_jobs(self) -> list[dict]:
        return await self.get("/cluster/backup")

    async def storages(self) -> list[dict]:
        return await self.get("/storage")

    async def guest(self, vmid: int) -> dict | None:
        """De VM of CT met dit nummer zoals /cluster/resources hem kent (node, type, pool, status, name), of None."""
        for r in await self.get("/cluster/resources?type=vm"):
            if r.get("vmid") is not None and int(r["vmid"]) == int(vmid) and r.get("type") in ("lxc", "qemu"):
                return {"vmid": int(r["vmid"]), "type": r["type"], "node": r.get("node"), "pool": r.get("pool") or None,
                        "status": r.get("status"), "name": r.get("name")}
        return None

    def job_update_request(self, job_id: str, vmids: list[int]) -> tuple[str, str, dict]:
        """Een back-upjob met een lijst van VMID's een nieuwe lijst geven (met het actietoken)."""
        if not isinstance(job_id, str) or not JOB_RE.match(job_id):
            raise IntegrationError("Ongeldige back-upjob")
        ids = sorted({int(v) for v in vmids})
        if not ids:
            raise IntegrationError("Een back-upjob zonder VM's of containers: niet aangepast")
        return "PUT", f"/api2/json/cluster/backup/{job_id}", {"vmid": ",".join(map(str, ids))}

    def pool_update_request(self, pool: str, vmid: int, remove: bool = False) -> tuple[str, str, dict]:
        """Een VM of CT aan een pool toevoegen of eruit halen. Nooit allow-move: een guest uit een andere pool halen
        doet het dashboard niet."""
        if not isinstance(pool, str) or not POOL_RE.match(pool):
            raise IntegrationError("Ongeldige pool")
        body: dict = {"poolid": pool, "vms": str(int(vmid))}
        if remove:
            body["delete"] = 1
        return "PUT", "/api2/json/pools", body

    async def privs_at(self, path: str) -> set[str]:
        """Wat het actietoken mag op precies dit pad (bv. /storage/pbs-pi)."""
        data = await self.request("GET", f"/api2/json/access/permissions?path={quote(path, safe='')}",
                                  headers=self.headers(write=True))
        perms = (data or {}).get("data") or {}
        # {pad: {recht: 0|1}}: de 0/1 is "propagate" (geldt het ook onder dit pad), niet of je het recht hebt. Wat in
        # de lijst staat, mag het token op dat pad.
        return {p for v in perms.values() if isinstance(v, dict) for p in v}

    async def send(self, method: str, path: str, body: dict | None = None):
        """Een call die iets verandert, met het actietoken (form data, zoals de API van Proxmox het wil)."""
        return await self.request(method, path, headers=self.headers(write=True), data=body)

    def resources_request(self) -> tuple[str, str]:
        """De call van resources(): de proefmodus toont precies deze."""
        return "GET", "/api2/json/cluster/resources"

    async def resources(self) -> list[dict]:
        method, path = self.resources_request()
        res = (await self.request(method, path, headers=self.headers()) or {}).get("data") or []
        node = self.config.get("node")
        if node:
            res = [r for r in res if r.get("node") == node]
        return res

    async def _recheck_nodes(self, res: list[dict]) -> list[dict]:
        """Een node die in /cluster/resources niet "online" heet maar wel draait (bv. "unknown" omdat pvestatd even geen
        cijfers doorgaf, of een token zonder Sys.Audit op die node): nog eens rechtstreeks vragen via
        /nodes/<node>/status. Antwoordt die, dan is hij online, met zijn cpu en ram van daar. Antwoordt die niet, maar
        draaien er gasten op, dan is hij ook online (zonder cijfers). Alleen voor nodes die niet online heten, dus
        meestal geen extra call."""
        todo = [r for r in res if r.get("type") == "node" and r.get("status") != "online" and r.get("node")][:8]
        if not todo:
            return res
        busy = {r.get("node") for r in res if r.get("type") in ("qemu", "lxc") and r.get("status") == "running"}

        async def one(n: dict) -> dict:
            try:
                data = (await self.request("GET", f"/api2/json/nodes/{quote(str(n['node']), safe='')}/status",
                                           headers=self.headers()) or {}).get("data") or {}
            except IntegrationError:
                data = {}
            if data.get("uptime") or data.get("cpuinfo"):
                cpus = (data.get("cpuinfo") or {}).get("cpus") or n.get("maxcpu") or 0
                memory = data.get("memory") or {}
                return {**n, "status": "online", "cpu": data.get("cpu", n.get("cpu", 0)), "maxcpu": cpus,
                        "mem": memory.get("used", n.get("mem", 0)), "maxmem": memory.get("total", n.get("maxmem", 0)),
                        "uptime": data.get("uptime", n.get("uptime"))}
            if n["node"] in busy:
                return {**n, "status": "online"}
            return n

        fixed = dict(zip((id(n) for n in todo), await asyncio.gather(*(one(n) for n in todo))))
        return [fixed.get(id(r), r) for r in res]

    async def summary(self) -> list[dict]:
        res = await self._recheck_nodes(await self.resources())
        nodes = [r for r in res if r.get("type") == "node"]
        guests = [r for r in res if r.get("type") in ("qemu", "lxc") and not r.get("template")]
        vms = [g for g in guests if g["type"] == "qemu"]
        cts = [g for g in guests if g["type"] == "lxc"]
        run = lambda xs: sum(1 for x in xs if x.get("status") == "running")  # noqa: E731
        online = [n for n in nodes if n.get("status") == "online"]
        cpu = pct(sum(n.get("cpu", 0) * n.get("maxcpu", 0) for n in online), sum(n.get("maxcpu", 0) for n in online))
        if cpu is None and any(n.get("cpu") is not None for n in online):  # geen maxcpu: gewoon het gemiddelde
            loads = [n["cpu"] for n in online if n.get("cpu") is not None]
            cpu = 100 * sum(loads) / len(loads)
        mem = pct(sum(n.get("mem", 0) for n in online), sum(n.get("maxmem", 0) for n in online))
        out = [
            field("VM", f"{run(vms)}/{len(vms)}"),
            field("LXC", f"{run(cts)}/{len(cts)}"),
            field("CPU", f"{cpu:.0f}%" if cpu is not None else "—", level_for(cpu)),
            field("RAM", f"{mem:.0f}%" if mem is not None else "—", level_for(mem)),
        ]
        if len(online) < len(nodes):
            out.insert(0, field("nodes", f"{len(online)}/{len(nodes)}", "err"))
        return out

    async def detail(self) -> dict:
        res = await self._recheck_nodes(await self.resources())
        nodes = sorted((r for r in res if r.get("type") == "node"), key=lambda r: r.get("node", ""))
        guests = sorted((r for r in res if r.get("type") in ("qemu", "lxc") and not r.get("template")),
                        key=lambda r: r.get("vmid", 0))
        storage = {}
        for s in res:
            if s.get("type") != "storage" or not s.get("maxdisk"):
                continue
            key = s.get("storage") if s.get("shared") else f"{s.get('node')}/{s.get('storage')}"
            storage[key] = s

        node_rows = []
        for n in nodes:
            cpu = round(n.get("cpu", 0) * 100, 1) if n.get("status") == "online" else None
            mem = pct(n.get("mem"), n.get("maxmem"))
            node_rows.append([
                cell(n.get("node")),
                cell(n.get("status"), "ok" if n.get("status") == "online" else "err"),
                cell(f"{cpu:.0f}%" if cpu is not None else "—", level_for(cpu)),
                cell(f"{mem:.0f}%" if mem is not None else "—", level_for(mem)),
                cell({"uptime": n.get("uptime")}),
            ])

        guest_rows = []
        for g in guests:
            running = g.get("status") == "running"
            mem = pct(g.get("mem"), g.get("maxmem")) if running else None
            params = {"node": g.get("node"), "type": g.get("type"), "vmid": g.get("vmid")}
            # Wie de bevestiging leest, moet zien welke CT/VM het is (de knoppen staan in een lange tabel).
            subject = (f"{'VM' if g.get('type') == 'qemu' else 'CT'} {g.get('vmid')}"
                       f"{' ' + str(g.get('name')) if g.get('name') else ''} op {g.get('node')}")
            acts = ([{"id": "shutdown", "label": "afsluiten", "params": params, "confirm": True, "subject": subject},
                     {"id": "reboot", "label": "herstart", "params": params, "confirm": True, "subject": subject},
                     {"id": "stop", "label": "forceer stop", "params": params, "confirm": True, "danger": True,
                      "subject": subject}]
                    if running else
                    [{"id": "start", "label": "start", "params": params, "subject": subject}])
            guest_rows.append({
                "cells": [
                    cell(g.get("vmid")),
                    cell(g.get("name") or "—"),
                    cell("VM" if g.get("type") == "qemu" else "LXC"),
                    cell(g.get("node")),
                    cell(g.get("status"), "ok" if running else "muted"),
                    cell(f"{g.get('cpu', 0) * 100:.0f}%" if running else "—"),
                    cell(f"{mem:.0f}%" if mem is not None else "—", level_for(mem)),
                    cell({"uptime": g.get("uptime")} if running else "—"),
                ],
                "actions": acts,
            })

        return {"sections": [
            {"kind": "table", "title": "nodes", "columns": ["node", "status", "cpu", "ram", "uptime"], "rows": node_rows},
            {"kind": "bars", "title": "opslag", "items": [
                {"label": k, "used": s.get("disk"), "total": s.get("maxdisk"), "unit": "bytes"}
                for k, s in sorted(storage.items())]},
            {"kind": "table", "title": "vm's en containers", "filter": True,
             "columns": ["id", "naam", "type", "node", "status", "cpu", "ram", "uptime"], "rows": guest_rows},
        ]}

    def action_request(self, action: str, params: dict) -> tuple[str, str, dict | None]:
        """Methode, pad en inhoud van de call die action() stuurt (met het actietoken): de proefmodus toont precies deze."""
        if action not in self.actions:
            raise IntegrationError("Onbekende actie")
        node, kind, vmid = params.get("node"), params.get("type"), params.get("vmid")
        if not (isinstance(node, str) and NODE_RE.match(node)) or kind not in ("qemu", "lxc"):
            raise IntegrationError("Ongeldige node of type")
        try:
            vmid = int(vmid)
        except (TypeError, ValueError) as e:
            raise IntegrationError("Ongeldig vmid") from e
        return "POST", f"/api2/json/nodes/{node}/{kind}/{vmid}/status/{action}", None

    async def action(self, action: str, params: dict) -> str:
        method, path, _ = self.action_request(action, params)
        await self.request(method, path, headers=self.headers(write=True))
        return f"{action} gestart voor {int(params['vmid'])} op {params['node']}"
