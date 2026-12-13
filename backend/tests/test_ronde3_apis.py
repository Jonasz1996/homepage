"""Verbeterplan ronde 3, stap 2: de rechten van Proxmox zoals de echte API ze geeft."""

import httpx

from app.health import security
from app.integrations.proxmox import has_priv

# Zo antwoordt Proxmox op GET /access/permissions: per pad de rechten, met 1 of 0 voor "propagate".
PERMS = {"/vms": {"VM.PowerMgmt": 0, "VM.Audit": 1}, "/vms/105": {"VM.Console": 0}, "/": {"Sys.Audit": 1}}


def test_recht_met_propagate_0_telt_op_het_pad_zelf():
    assert has_priv(PERMS, "VM.PowerMgmt", "/vms")
    assert has_priv(PERMS, "VM.PowerMgmt", "vms/")
    # Propagate 0: niet voor de CT's eronder.
    assert not has_priv(PERMS, "VM.PowerMgmt", "/vms/105")
    assert has_priv(PERMS, "VM.Audit", "/vms/105")
    assert has_priv(PERMS, "Sys.Audit", "/nodes/pve50")
    assert has_priv(PERMS, "VM.Console", "/vms/105") and not has_priv(PERMS, "VM.Console", "/vms")
    assert not has_priv({}, "VM.Audit", "/")
    # Elk recht in de lijst telt, ook met 0.
    assert security._all(PERMS) == {"VM.PowerMgmt", "VM.Audit", "VM.Console", "Sys.Audit"}


class _Px:
    """Een Proxmox-integratie met een lees- en een actietoken, zoals _proxmox_one ze gebruikt."""

    def __init__(self, act):
        self.split = True
        self.secrets = {"username": "lees@pve!r", "password": "x", "action_username": "actie@pve!w",
                        "action_password": "y"}
        self.act = act

    def headers(self):
        return {}

    async def request(self, method, path, headers=None):
        if self.secrets["username"].startswith("actie"):
            return {"data": self.act}
        return {"data": {"/": {"Sys.Audit": 1, "VM.Audit": 1}}}


async def test_actietoken_per_pad():
    # Alleen herstarten op één CT: niet genoeg (vroeger "twee tokens" en groen).
    r = await security._proxmox_one("pve", _Px({"/vms/105": {"VM.PowerMgmt": 1}}))
    assert r["level"] == "warn" and "VM.PowerMgmt op /vms" in r["text"]
    # Op /vms met propagate 1, of hoger: in orde.
    r = await security._proxmox_one("pve", _Px({"/vms": {"VM.PowerMgmt": 1}}))
    assert r["level"] == "ok", r
    r = await security._proxmox_one("pve", _Px({"/": {"VM.PowerMgmt": 1}}))
    assert r["level"] == "ok", r


async def test_privs_at_telt_propagate_0_mee():
    from app.integrations.proxmox import Proxmox

    def handler(req):
        return httpx.Response(200, json={"data": {"/storage/pbs": {"Datastore.AllocateSpace": 0, "Datastore.Audit": 1}}})
    px = Proxmox("https://192.168.40.50:8006", {}, {"username": "a@pve!b", "password": "c",
                                                    "action_username": "d@pve!e", "action_password": "f"},
                 httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    assert await px.privs_at("/storage/pbs") == {"Datastore.AllocateSpace", "Datastore.Audit"}
