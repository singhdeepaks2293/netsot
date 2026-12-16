"""Nautobot adapter (REST, docs_synthetic tier — Plan v2.2 Group A).

Official docs: https://docs.nautobot.com/projects/core/en/stable/
user-guide/platform-functionality/rest-api/ (accessed 2026-12-16; see
docs/vendors/group-a.md). Mock-contract only, NOT live-verified: writes are
read-only by default and need config.allow_unverified_writes=True.

Vendor reality notes:
- Nautobot 2.x has no Site model; locations form one tree whose levels are
  operator-defined location types. Canonical ``site`` and ``location`` both
  map to ``api/dcim/locations/`` (site = the location a device sits in).
- Objects are referenced by UUID ``id``. Related objects serialize by
  default as ``{id, object_type, url}``; ``?depth=1`` expands them, which
  is how ``status.name`` below is populated. Status/role are operator
  defined objects, not enums, so canonical ``status`` is read-only here:
  writing it would need a status UUID lookup this adapter does not fake.
- Auth: ``Authorization: Token <token>`` (transport default scheme
  ``Token``). API version pinned via Accept header
  (config.options["api_version"], default "2.0").
"""
from __future__ import annotations

from typing import Any

from ..capabilities import ConsistencyModel, UpdateSemantics
from ._common import RestCollectionAdapter


def _status() -> dict:
    return {"canonical": "status", "read_only": True}


def _desc() -> dict:
    return {"canonical": "description", "clear_value": ""}


def _cf(*names: str) -> list[dict]:
    out = []
    for n in names:
        if n == "criticality":
            out.append({"name": n, "type": "enum",
                        "choices": ["low", "medium", "high", "critical"],
                        "vendor_field": f"custom_fields.{n}"})
        else:
            out.append({"name": n, "type": "text",
                        "vendor_field": f"custom_fields.{n}"})
    return out


class NautobotAdapter(RestCollectionAdapter):
    registry_id = "nautobot"
    product = "Nautobot"
    transport_name = "rest"
    profiles = ("core", "dcim")
    version_range = ">=2.0,<3.0 (docs_synthetic; see docs/vendors/group-a.md)"
    docs_url = ("https://docs.nautobot.com/projects/core/en/stable/"
                "user-guide/platform-functionality/rest-api/")
    update_semantics = UpdateSemantics.PATCH
    consistency = ConsistencyModel.IMMEDIATE
    pagination_style = "offset"
    notes = (
        "site and location both map to dcim/locations (Nautobot has no Site model)",
        "status is read-only (operator-defined Status objects; write needs UUID)",
        "tags not mapped (vendor returns tag objects, canonical is list[str])",
        "depth=1 requested so status.name/related names are present",
    )
    HEALTH_PATH = "api/status/"

    ENTITY_PATHS = {
        "site": "api/dcim/locations/",
        "location": "api/dcim/locations/",
        "device": "api/dcim/devices/",
        "interface": "api/dcim/interfaces/",
        "ipaddress": "api/ipam/ip-addresses/",
        "prefix": "api/ipam/prefixes/",
        "vlan": "api/ipam/vlans/",
        "vlangroup": "api/ipam/vlan-groups/",
        "vrf": "api/ipam/vrfs/",
        "tenant": "api/tenancy/tenants/",
        "tag": "api/extras/tags/",
        "provider": "api/circuits/providers/",
        "circuit": "api/circuits/circuits/",
        "manufacturer": "api/dcim/manufacturers/",
        "devicetype": "api/dcim/device-types/",
        "platform": "api/dcim/platforms/",
        "rack": "api/dcim/racks/",
        "cluster": "api/virtualization/clusters/",
        "virtualmachine": "api/virtualization/virtual-machines/",
    }

    DEFAULT_MAPPING = {
        "mapping_version": 1,
        "adapter": "nautobot",
        "model_version": "0.1.0",
        "vendor_version_range": ">=2.0,<3.0",
        "entities": {
            "site": {"dict_merge": "replace_dict", "fields": {
                "name": "name",
                "status.name": _status(),
                "tenant": {"canonical": "tenant", "ref": "tenant"},
                "physical_address": {"canonical": "physical_address",
                                     "clear_value": ""},
                "description": _desc()},
                "custom_fields": _cf("owner_team")},
            "location": {"dict_merge": "replace_dict", "fields": {
                "name": "name",
                "parent": {"canonical": "parent", "ref": "location"},
                "status.name": _status(),
                "description": _desc()},
                "custom_fields": _cf("owner_team")},
            "device": {"dict_merge": "replace_dict", "fields": {
                "name": "name",
                "location": {"canonical": "site", "ref": "site"},
                "device_type": {"canonical": "device_type", "ref": "devicetype"},
                "role": {"canonical": "role", "ref": "role"},
                "platform": {"canonical": "platform", "ref": "platform"},
                "rack": {"canonical": "rack", "ref": "rack"},
                "tenant": {"canonical": "tenant", "ref": "tenant"},
                "status.name": _status(),
                "serial": {"canonical": "serial", "clear_value": ""},
                "asset_tag": "asset_tag",
                "primary_ip4": {"canonical": "primary_ip", "ref": "ipaddress"},
                "description": _desc()},
                "custom_fields": _cf("criticality", "owner_team")},
            "interface": {"dict_merge": "replace_dict", "fields": {
                "name": "name",
                "device": {"canonical": "device", "ref": "device"},
                "mac_address": "mac_address",
                "mtu": "mtu",
                "description": _desc()},
                "custom_fields": _cf("owner_team")},
            "ipaddress": {"dict_merge": "replace_dict", "fields": {
                "address": "address",
                "status.name": _status(),
                "dns_name": {"canonical": "dns_name", "clear_value": ""},
                "vrf": {"canonical": "vrf", "ref": "vrf"},
                "tenant": {"canonical": "tenant", "ref": "tenant"},
                "description": _desc()},
                "custom_fields": _cf("owner_team")},
            "prefix": {"dict_merge": "replace_dict", "fields": {
                "prefix": "prefix",
                "status.name": _status(),
                "vlan": {"canonical": "vlan", "ref": "vlan"},
                "tenant": {"canonical": "tenant", "ref": "tenant"},
                "description": _desc()},
                "custom_fields": _cf("owner_team")},
            "vlan": {"dict_merge": "replace_dict", "fields": {
                "vid": "vid",
                "name": "name",
                "status.name": _status(),
                "vlan_group": {"canonical": "vlan_group", "ref": "vlangroup"},
                "tenant": {"canonical": "tenant", "ref": "tenant"},
                "description": _desc()},
                "custom_fields": _cf("owner_team")},
            "vlangroup": {"dict_merge": "replace_dict", "fields": {
                "name": "name",
                "description": _desc()}},
            "vrf": {"dict_merge": "replace_dict", "fields": {
                "name": "name",
                "rd": "rd",
                "tenant": {"canonical": "tenant", "ref": "tenant"},
                "description": _desc()},
                "custom_fields": _cf("owner_team")},
            "tenant": {"dict_merge": "replace_dict", "fields": {
                "name": "name",
                "description": _desc()},
                "custom_fields": _cf("owner_team")},
            "tag": {"dict_merge": "replace_dict", "fields": {
                "name": "name",
                "color": {"canonical": "color", "clear_value": ""},
                "description": _desc()}},
            "provider": {"dict_merge": "replace_dict", "fields": {
                "name": "name",
                "asn": "asn",
                "description": _desc()}},
            "circuit": {"dict_merge": "replace_dict", "fields": {
                "cid": "cid",
                "provider": {"canonical": "provider", "ref": "provider"},
                "circuit_type": {"canonical": "type", "ref": "circuittype"},
                "status.name": _status(),
                "tenant": {"canonical": "tenant", "ref": "tenant"},
                "description": _desc()}},
            "manufacturer": {"dict_merge": "replace_dict", "fields": {
                "name": "name",
                "description": _desc()}},
            "devicetype": {"dict_merge": "replace_dict", "fields": {
                "model": "model",
                "manufacturer": {"canonical": "manufacturer",
                                 "ref": "manufacturer"},
                "part_number": {"canonical": "part_number", "clear_value": ""},
                "u_height": "u_height",
                "description": _desc()}},
            "platform": {"dict_merge": "replace_dict", "fields": {
                "name": "name",
                "manufacturer": {"canonical": "manufacturer",
                                 "ref": "manufacturer"},
                "description": _desc()}},
            "rack": {"dict_merge": "replace_dict", "fields": {
                "name": "name",
                "location": {"canonical": "site", "ref": "site"},
                "status.name": _status(),
                "serial": {"canonical": "serial", "clear_value": ""},
                "asset_tag": "asset_tag",
                "tenant": {"canonical": "tenant", "ref": "tenant"},
                "description": _desc()}},
            "cluster": {"dict_merge": "replace_dict", "fields": {
                "name": "name",
                "cluster_type": {"canonical": "type", "ref": "clustertype"},
                "status.name": _status(),
                "tenant": {"canonical": "tenant", "ref": "tenant"},
                "description": _desc()}},
            "virtualmachine": {"dict_merge": "replace_dict", "fields": {
                "name": "name",
                "cluster": {"canonical": "cluster", "ref": "cluster"},
                "platform": {"canonical": "platform", "ref": "platform"},
                "tenant": {"canonical": "tenant", "ref": "tenant"},
                "status.name": _status(),
                "vcpus": "vcpus",
                "memory": "memory_mb",
                "disk": "disk_gb",
                "description": _desc()}},
        },
    }

    # -- vendor hooks ------------------------------------------------------
    def auth_headers(self) -> dict[str, str]:
        # Authorization: Token <token> is attached by the transport from
        # config.token/auth_scheme; pin the REST API version here.
        version = str(self.config.options.get("api_version", "2.0"))
        return {"Accept": f"application/json; version={version}"}

    def item_path(self, entity_type: str, external_id: str) -> str:
        return f"{self.ENTITY_PATHS[entity_type].rstrip('/')}/{external_id}/"

    async def health(self) -> dict[str, Any]:
        data = await self.http.request_json(
            "GET", self.HEALTH_PATH, headers=self.auth_headers())
        version = None
        if isinstance(data, dict):
            version = data.get("nautobot-version") or data.get("version")
        self._detected_version = str(version) if version else None
        return {"product": self.registry_id, "version": self._detected_version,
                "verification_tier": self.verification_tier.value,
                "live_verified": False}

    async def get(self, entity_type: str, external_id: str):
        self._guard_entity(entity_type)
        data = await self.http.request_json(
            "GET", self.item_path(entity_type, external_id),
            params={"depth": 1}, headers=self.auth_headers())
        return self.from_vendor(entity_type, self.extract_one(data), self.ID_FIELD)

    async def list(self, entity_type: str, filters: dict | None = None):
        # depth=1 expands related objects so status.name is present; the
        # vendor `next` URL carries the query string forward.
        merged = {"depth": 1, **(filters or {})}
        return await super().list(entity_type, merged)
