"""Adapter registry + capability manifest (Plan v2.2 P0-A).

Registry IDs are product identities (infoblox.nios != infoblox.bloxone).
Selection is explicit config only — no guessing, no fallback. Scaffold
entries fabricate NO capabilities: operations empty, tier none.
"""
from __future__ import annotations

import importlib
from dataclasses import dataclass

from .capabilities import ImplementationState, VerificationTier
from .errors import NotSupported

DS = VerificationTier.DOCS_SYNTHETIC
NONE = VerificationTier.NONE
IMP = ImplementationState.IMPLEMENTED
EXP = ImplementationState.EXPERIMENTAL
RO = ImplementationState.READ_ONLY
SCAF = ImplementationState.SCAFFOLD


@dataclass(frozen=True)
class AdapterManifest:
    registry_id: str
    product: str
    class_path: str                 # module:Class, lazily imported
    transport: str
    profiles: tuple[str, ...]
    implementation_state: ImplementationState
    verification_tier: VerificationTier
    docs_url: str | None = None
    notes: str = ""


def _m(rid, product, cls, transport, profiles, state, tier, docs=None, notes=""):
    return AdapterManifest(rid, product, cls, transport, tuple(profiles),
                           state, tier, docs, notes)


MANIFESTS: dict[str, AdapterManifest] = {m.registry_id: m for m in [
    _m("netbox", "NetBox", "netsot.adapters.netbox:NetBoxAdapter", "rest",
       ["core", "dcim"], IMP, DS, "https://docs.netbox.dev/en/stable/integrations/rest-api/"),
    _m("nautobot", "Nautobot", "netsot.adapters.nautobot:NautobotAdapter", "rest",
       ["core", "dcim"], IMP, DS, "https://docs.nautobot.com/projects/core/en/stable/user-guide/platform-functionality/rest-api/"),
    _m("infrahub", "Infrahub", "netsot.adapters.infrahub:InfrahubAdapter", "graphql",
       ["core", "dcim"], EXP, DS, "https://docs.infrahub.app/"),
    _m("phpipam", "phpIPAM", "netsot.adapters.phpipam:PhpIpamAdapter", "rest",
       ["core", "ddi"], IMP, DS, "https://phpipam.net/api/api_documentation/"),
    _m("nipap", "NIPAP", "netsot.adapters.nipap:NipapAdapter", "xml-rpc",
       ["core"], IMP, DS, "https://spritelink.github.io/NIPAP/"),
    _m("infoblox.nios", "Infoblox NIOS (WAPI)", "netsot.adapters.infoblox_nios:InfobloxNiosAdapter",
       "rest", ["core", "ddi"], IMP, DS, "https://docs.infoblox.com/space/NAG8"),
    _m("infoblox.bloxone", "Infoblox BloxOne DDI", "netsot.adapters.infoblox_bloxone:InfobloxBloxOneAdapter",
       "rest", ["core", "ddi"], IMP, DS, "https://docs.infoblox.com/space/BloxOneDDI"),
    _m("bluecat.address_manager", "BlueCat Address Manager",
       "netsot.adapters.bluecat:BlueCatAdapter", "rest", ["core", "ddi"], IMP, DS,
       "https://docs.bluecatnetworks.com/"),
    _m("efficientip.solidserver", "EfficientIP SOLIDserver",
       "netsot.adapters.efficientip:EfficientIpAdapter", "rest", ["core", "ddi"],
       SCAF, NONE, "https://www.efficientip.com/",
       "docs-insufficient scaffold: API reference login-gated"),
    _m("micetro", "Men&Mice Micetro", "netsot.adapters.micetro:MicetroAdapter",
       "json-rpc", ["core", "ddi"], IMP, DS, "https://docs.menandmice.com/"),
    _m("servicenow.cmdb_ire", "ServiceNow CMDB (IRE)",
       "netsot.adapters.servicenow:ServiceNowCmdbAdapter", "rest", ["cmdb"],
       IMP, DS, "https://www.servicenow.com/docs/"),
    _m("device42", "Device42", "netsot.adapters.device42:Device42Adapter", "rest",
       ["core", "dcim", "cmdb"], IMP, DS, "https://docs.device42.com/"),
    _m("bmc.helix_cmdb", "BMC Helix CMDB", "netsot.adapters.bmc_helix:BmcHelixAdapter",
       "rest", ["cmdb"], EXP, DS, "https://docs.bmc.com/"),
    _m("solarwinds.swis", "SolarWinds (SWIS/SWQL)",
       "netsot.adapters.solarwinds:SolarWindsAdapter", "swis", ["core"],
       EXP, DS, "https://github.com/solarwinds/OrionSDK"),
    _m("manageengine.oputils", "ManageEngine OpUtils",
       "netsot.adapters.oputils:OpUtilsAdapter", "rest", ["core"], EXP, DS,
       "https://www.manageengine.com/products/oputils/"),
    _m("lansweeper", "Lansweeper", "netsot.adapters.lansweeper:LansweeperAdapter",
       "graphql", ["core", "cmdb"], EXP, DS, "https://docs.lansweeper.com/"),
    _m("ralph", "Ralph", "netsot.adapters.ralph:RalphAdapter", "rest",
       ["core", "dcim"], IMP, DS, "https://ralph-ng.readthedocs.io/"),
    _m("opendcim", "openDCIM", "netsot.adapters.opendcim:OpenDcimAdapter", "rest",
       ["dcim"], SCAF, NONE, "https://www.opendcim.org/",
       "docs-insufficient scaffold: routes deferred to per-instance Swagger"),
    _m("teemip", "TeemIP", "netsot.adapters.teemip:TeemIpAdapter", "rest",
       ["core", "ddi"], EXP, DS, "https://www.teemip.com/"),
    _m("gestioip", "GestióIP", "netsot.adapters.gestioip:GestioIpAdapter", "rest",
       ["core"], EXP, DS, "https://www.gestioip.net/"),
    _m("opentext.ucmdb", "OpenText UCMDB", "netsot.adapters.ucmdb:UcmdbAdapter",
       "rest", ["cmdb"], EXP, DS, "https://www.microfocus.com/documentation/ucmdb/"),
    _m("jira.assets", "Jira Assets", "netsot.adapters.jira_assets:JiraAssetsAdapter",
       "rest", ["cmdb"], IMP, DS, "https://developer.atlassian.com/cloud/assets/"),
    _m("netterrain", "netTerrain", "netsot.adapters.netterrain:NetTerrainAdapter",
       "rest", ["core", "dcim"], EXP, DS, "https://www.graphicalnetworks.com/"),
    _m("suzieq", "SuzieQ", "netsot.adapters.suzieq:SuzieQAdapter", "rest",
       ["core"], RO, DS, "https://suzieq.readthedocs.io/"),
    _m("netdisco", "Netdisco", "netsot.adapters.netdisco:NetdiscoAdapter", "rest",
       ["core"], RO, DS, "https://github.com/netdisco/netdisco/wiki/API"),
    _m("peeringdb", "PeeringDB", "netsot.adapters.peeringdb:PeeringDbAdapter",
       "rest", ["core"], RO, DS, "https://www.peeringdb.com/apidocs/"),
    _m("generic.rest", "Generic REST (YAML mapping)",
       "netsot.adapters.generic:GenericRestAdapter", "rest",
       ["core", "dcim", "ddi", "cmdb"], EXP, DS, None,
       "experimental; YAML mapping required, safety contract applies"),
    _m("file.csv_yaml", "CSV/YAML file", "netsot.adapters.file_adapter:FileAdapter",
       "file", ["core", "dcim", "ddi", "cmdb"], IMP, DS, None,
       "server-configured path containment, atomic writes"),
]}


def list_manifests() -> list[AdapterManifest]:
    return [MANIFESTS[k] for k in sorted(MANIFESTS)]


def get_manifest(registry_id: str) -> AdapterManifest:
    try:
        return MANIFESTS[registry_id]
    except KeyError:
        raise NotSupported(
            f"unknown adapter registry id {registry_id!r}; "
            f"known: {sorted(MANIFESTS)}") from None


def get_adapter_class(registry_id: str):
    manifest = get_manifest(registry_id)
    module_name, class_name = manifest.class_path.split(":")
    module = importlib.import_module(module_name)
    return getattr(module, class_name)


def create_adapter(registry_id: str, config, *, transport=None, mapping=None):
    """Explicit selection only. mapping: validated MappingSet or None
    (config.mapping_yaml loaded by caller/API layer atomically)."""
    cls = get_adapter_class(registry_id)
    try:
        return cls(config, transport=transport, mapping=mapping)
    except TypeError:
        return cls(config, transport=transport)
