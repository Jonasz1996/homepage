"""AdGuard Home: DNS-verzoeken, blokkades en bescherming aan/uit."""

from typing import ClassVar
from .base import Integration, IntegrationError, cell, field


def _top(items: list) -> list[tuple[str, int]]:
    out = []
    for d in items or []:
        out.extend(d.items())
    return out[:10]


class AdGuard(Integration):
    name = "adguard"
    label = "AdGuard Home"
    config_help: ClassVar[dict[str, str]] = {"url": "https://adguard.jbogaert.be"}
    secret_help: ClassVar[dict[str, str]] = {"username": "gebruikersnaam", "password": "wachtwoord"}
    call_prefix = "/control"
    actions: ClassVar[set[str]] = {"protection"}

    async def call_auth(self) -> dict:
        return {"auth": self.auth()}

    def auth(self):
        return tuple(self.need("username", "password"))

    async def get(self, path: str):
        return await self.request("GET", "/control" + path, auth=self.auth()) or {}

    async def rewrites(self) -> list[dict]:
        """DNS-rewrites: [{domain, answer, enabled}]. Een uitgezette rewrite (enabled false) telt nergens mee."""
        data = await self.request("GET", "/control/rewrite/list", auth=self.auth()) or []
        return [{"domain": str(r.get("domain") or "").lower(), "answer": str(r.get("answer") or ""),
                 "enabled": r.get("enabled") is not False} for r in data if isinstance(r, dict)]

    def rewrite_request(self, add: bool, domain: str, answer: str) -> tuple[str, str, dict]:
        """De call die een rewrite toevoegt of weghaalt: de proefmodus toont precies deze."""
        return "POST", "/control/rewrite/add" if add else "/control/rewrite/delete", {"domain": domain, "answer": answer}

    async def send(self, method: str, path: str, body: dict | None = None) -> str:
        # Sommige versies antwoorden "OK" als platte tekst: geen JSON verwachten.
        return await self.text(method, path, auth=self.auth(), json=body)

    async def summary(self) -> list[dict]:
        stats = await self.get("/stats")
        status = await self.get("/status")
        q = stats.get("num_dns_queries") or 0
        blocked = stats.get("num_blocked_filtering") or 0
        on = status.get("protection_enabled", True)
        return [
            field("verzoeken", q),
            field("geblokkeerd", f"{blocked / q * 100:.1f}%" if q else "0%"),
            field("latency", f"{(stats.get('avg_processing_time') or 0) * 1000:.0f} ms"),
            field("bescherming", "aan" if on else "uit", "ok" if on else "err"),
        ]

    async def detail(self) -> dict:
        stats = await self.get("/stats")
        status = await self.get("/status")
        on = status.get("protection_enabled", True)
        return {"sections": [
            {"kind": "kv", "title": "overzicht", "items": await self.summary(),
             "actions": [{"id": "protection", "label": "bescherming uit" if on else "bescherming aan",
                          "params": {"enabled": not on}, "confirm": on, "danger": on}]},
            {"kind": "table", "title": "meest geblokkeerd", "columns": ["domein", "aantal"],
             "rows": [[cell(d), cell(n)] for d, n in _top(stats.get("top_blocked_domains"))]},
            {"kind": "table", "title": "meest actieve clients", "columns": ["client", "verzoeken"],
             "rows": [[cell(d), cell(n)] for d, n in _top(stats.get("top_clients"))]},
        ]}

    def action_request(self, action: str, params: dict) -> tuple[str, str, dict | None]:
        """Methode, pad en inhoud van de call die action() stuurt: de proefmodus toont precies deze."""
        if action != "protection" or not isinstance(params.get("enabled"), bool):
            raise IntegrationError("Onbekende actie")
        return "POST", "/control/protection", {"enabled": params["enabled"]}

    async def action(self, action: str, params: dict) -> str:
        method, path, body = self.action_request(action, params)
        await self.request(method, path, auth=self.auth(), json=body)
        return "Bescherming " + ("aangezet" if params["enabled"] else "uitgezet")
