"""NetBox adapter (REST). Tested version range >=4.0,<5.0 — MOCK-CONTRACT
verified only in Phase 0; live verification on the owner's NetBox is still
owed (see CAPTURE-LOG.md). Untested majors are refused loudly unless
config.experimental=True.

Clear-field translation contract (canonical explicit-None = clear intent):
  text fields (description, dns_name, serial, comments...) -> "" (NetBox
    blank-string fields reject null)
  nullable refs / mtu / mac_address / asset_tag / rd        -> null
  non-nullable (name, slug, vid, address, prefix, status,
    device on interface, site/device_type/role on device)   -> typed Validation
Unset fields are omitted from PATCH entirely (don't touch).
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from ..adapter import BaseAdapter
from ..capabilities import (BulkSemantics, Capabilities, ConsistencyModel,
                            PaginationSemantics, UpdateSemantics)
from ..errors import NetsotError, NotSupported, ValidationError
from ..models import (ENTITY_MODELS, CanonicalModel, Completeness, ListResult,
                      Provenance, Ref)

# entity -> (api path, {canonical_field: (netbox_field, kind)})
# kind: scalar | choice | ref:<entity> | tags
SPECS: dict[str, tuple[str, dict[str, tuple[str, str]]]] = {
    "site": ("api/dcim/sites/", {
        "name": ("name", "scalar"), "slug": ("slug", "scalar"),
        "status": ("status", "choice"), "tenant": ("tenant", "ref:tenant"),
        "physical_address": ("physical_address", "scalar"),
        "description": ("description", "scalar"), "tags": ("tags", "tags")}),
    "location": ("api/dcim/locations/", {
        "name": ("name", "scalar"), "slug": ("slug", "scalar"),
        "site": ("site", "ref:site"), "parent": ("parent", "ref:location"),
        "status": ("status", "choice"),
        "description": ("description", "scalar"), "tags": ("tags", "tags")}),
    "device": ("api/dcim/devices/", {
        "name": ("name", "scalar"), "site": ("site", "ref:site"),
        "location": ("location", "ref:location"),
        "device_type": ("device_type", "ref:devicetype"),
        "role": ("role", "ref:devicerole"), "platform": ("platform", "ref:platform"),
        "rack": ("rack", "ref:rack"), "tenant": ("tenant", "ref:tenant"),
        "status": ("status", "choice"), "serial": ("serial", "scalar"),
        "asset_tag": ("asset_tag", "scalar"),
        "primary_ip": ("primary_ip4", "ref:ipaddress"),
        "description": ("description", "scalar"), "tags": ("tags", "tags")}),
    "interface": ("api/dcim/interfaces/", {
        "name": ("name", "scalar"), "device": ("device", "ref:device"),
        "type": ("type", "choice"), "enabled": ("enabled", "scalar"),
        "mac_address": ("mac_address", "scalar"), "mtu": ("mtu", "scalar"),
        "mode": ("mode", "choice"), "vlan": ("untagged_vlan", "ref:vlan"),
        "parent": ("parent", "ref:interface"),
        "description": ("description", "scalar"), "tags": ("tags", "tags")}),
    "ipaddress": ("api/ipam/ip-addresses/", {
        "address": ("address", "scalar"), "status": ("status", "choice"),
        "role": ("role", "choice"), "dns_name": ("dns_name", "scalar"),
        "vrf": ("vrf", "ref:vrf"), "tenant": ("tenant", "ref:tenant"),
        "description": ("description", "scalar"), "tags": ("tags", "tags")}),
    "prefix": ("api/ipam/prefixes/", {
        "prefix": ("prefix", "scalar"), "status": ("status", "choice"),
        "vrf": ("vrf", "ref:vrf"), "site": ("scope", "ref:site"),
        "vlan": ("vlan", "ref:vlan"), "tenant": ("tenant", "ref:tenant"),
        "is_pool": ("is_pool", "scalar"),
        "description": ("description", "scalar"), "tags": ("tags", "tags")}),
    "iprange": ("api/ipam/ip-ranges/", {
        "start_address": ("start_address", "scalar"),
        "end_address": ("end_address", "scalar"), "status": ("status", "choice"),
        "vrf": ("vrf", "ref:vrf"), "tenant": ("tenant", "ref:tenant"),
        "description": ("description", "scalar"), "tags": ("tags", "tags")}),
    "vlan": ("api/ipam/vlans/", {
        "vid": ("vid", "scalar"), "name": ("name", "scalar"),
        "status": ("status", "choice"), "site": ("site", "ref:site"),
        "vlan_group": ("group", "ref:vlangroup"),
        "tenant": ("tenant", "ref:tenant"),
        "description": ("description", "scalar"), "tags": ("tags", "tags")}),
    "vlangroup": ("api/ipam/vlan-groups/", {
        "name": ("name", "scalar"), "slug": ("slug", "scalar"),
        "description": ("description", "scalar"), "tags": ("tags", "tags")}),
    "vrf": ("api/ipam/vrfs/", {
        "name": ("name", "scalar"), "rd": ("rd", "scalar"),
        "tenant": ("tenant", "ref:tenant"),
        "enforce_unique": ("enforce_unique", "scalar"),
        "description": ("description", "scalar"), "tags": ("tags", "tags")}),
    "tenant": ("api/tenancy/tenants/", {
        "name": ("name", "scalar"), "slug": ("slug", "scalar"),
        "description": ("description", "scalar"), "tags": ("tags", "tags")}),
    "tag": ("api/extras/tags/", {
        "name": ("name", "scalar"), "slug": ("slug", "scalar"),
        "color": ("color", "scalar"), "description": ("description", "scalar")}),
    "provider": ("api/circuits/providers/", {
        "name": ("name", "scalar"), "slug": ("slug", "scalar"),
        "asn": ("asn", "scalar"), "description": ("description", "scalar"),
        "tags": ("tags", "tags")}),
    "circuit": ("api/circuits/circuits/", {
        "cid": ("cid", "scalar"), "provider": ("provider", "ref:provider"),
        "type": ("type", "ref:circuittype"), "status": ("status", "choice"),
        "tenant": ("tenant", "ref:tenant"),
        "description": ("description", "scalar"), "tags": ("tags", "tags")}),
    "manufacturer": ("api/dcim/manufacturers/", {
        "name": ("name", "scalar"), "slug": ("slug", "scalar"),
        "description": ("description", "scalar"), "tags": ("tags", "tags")}),
    "devicetype": ("api/dcim/device-types/", {
        "model": ("model", "scalar"), "slug": ("slug", "scalar"),
        "manufacturer": ("manufacturer", "ref:manufacturer"),
        "part_number": ("part_number", "scalar"),
        "u_height": ("u_height", "scalar"),
        "description": ("description", "scalar"), "tags": ("tags", "tags")}),
    "platform": ("api/dcim/platforms/", {
        "name": ("name", "scalar"), "slug": ("slug", "scalar"),
        "manufacturer": ("manufacturer", "ref:manufacturer"),
        "description": ("description", "scalar"), "tags": ("tags", "tags")}),
    "rack": ("api/dcim/racks/", {
        "name": ("name", "scalar"), "site": ("site", "ref:site"),
        "location": ("location", "ref:location"), "status": ("status", "choice"),
        "serial": ("serial", "scalar"), "asset_tag": ("asset_tag", "scalar"),
        "tenant": ("tenant", "ref:tenant"),
        "description": ("description", "scalar"), "tags": ("tags", "tags")}),
    "cluster": ("api/virtualization/clusters/", {
        "name": ("name", "scalar"), "type": ("type", "ref:clustertype"),
        "status": ("status", "choice"), "site": ("scope", "ref:site"),
        "tenant": ("tenant", "ref:tenant"),
        "description": ("description", "scalar"), "tags": ("tags", "tags")}),
    "virtualmachine": ("api/virtualization/virtual-machines/", {
        "name": ("name", "scalar"), "cluster": ("cluster", "ref:cluster"),
        "site": ("site", "ref:site"), "platform": ("platform", "ref:platform"),
        "tenant": ("tenant", "ref:tenant"), "status": ("status", "choice"),
        "vcpus": ("vcpus", "scalar"), "memory_mb": ("memory", "scalar"),
        "disk_gb": ("disk", "scalar"),
        "description": ("description", "scalar"), "tags": ("tags", "tags")}),
    "inventoryitem": ("api/dcim/inventory-items/", {
        "name": ("name", "scalar"), "device": ("device", "ref:device"),
        "manufacturer": ("manufacturer", "ref:manufacturer"),
        "part_id": ("part_id", "scalar"), "serial": ("serial", "scalar"),
        "asset_tag": ("asset_tag", "scalar"),
        "description": ("description", "scalar"), "tags": ("tags", "tags")}),
}

# canonical clear (explicit None) translation
CLEAR_TO_BLANK = {"description", "dns_name", "serial", "physical_address",
                  "part_number", "part_id", "color"}
NON_NULLABLE = {"name", "slug", "vid", "address", "prefix", "status", "cid",
                "model", "start_address", "end_address", "type", "enabled",
                "is_pool", "enforce_unique"}
NON_NULLABLE_BY_ENTITY = {
    "interface": {"device"}, "device": {"site", "device_type", "role"},
    "location": {"site"}, "rack": {"site"}, "devicetype": {"manufacturer"},
    "circuit": {"provider"}, "inventoryitem": {"device"},
}
REQUIRED_ON_CREATE = {
    "site": ["name", "slug"], "device": ["name", "site", "device_type", "role"],
    "interface": ["name", "device", "type"], "ipaddress": ["address"],
    "prefix": ["prefix"], "vlan": ["vid", "name"], "tenant": ["name", "slug"],
    "vrf": ["name"], "tag": ["name", "slug"],
}
TESTED_RANGE = ">=4.0,<5.0"


class NetBoxAdapter(BaseAdapter):
    registry_id = "netbox"

    def __init__(self, config, *, transport=None, mapping=None):
        super().__init__(config, transport=transport)
        self._detected_version: str | None = None
        self.custom_fields: dict[str, Any] = {}
        # YAML normalization/custom-field layer (Plan v2.2): field specs stay
        # hand-coded; YAML declares custom fields + enum/field overrides are
        # lint-checked via examples. Mapping validated atomically at load.
        if mapping is None and getattr(config, "mapping_yaml", None):
            from ..mapping import load_mapping_yaml
            mapping = load_mapping_yaml(config.mapping_yaml,
                                        expect_adapter="netbox")
        self.mapping = mapping
        self.engine = None
        if mapping is not None:
            from ..mapping import MappingEngine
            self.engine = MappingEngine(mapping)

    # -- health / version / capabilities --------------------------------
    async def health(self) -> dict[str, Any]:
        data = await self.http.request_json("GET", "api/status/")
        version = str((data or {}).get("netbox-version", ""))
        m = re.match(r"(\d+)\.(\d+)", version)
        if not m:
            raise NotSupported(f"cannot parse NetBox version from /api/status/: {version!r}")
        major = int(m.group(1))
        self._detected_version = version
        if major != 4 and not self.config.experimental:
            raise NotSupported(
                f"NetBox {version} is outside tested range {TESTED_RANGE}; "
                "refusing (set config.experimental=True to override loudly)")
        return {"product": "netbox", "version": version,
                "tested_range": TESTED_RANGE, "live_verified": False,
                "experimental": self.config.experimental and major != 4}

    async def connect(self) -> dict[str, Any]:
        """Health + custom-field discovery, fail-fast (P0: discover at connect)."""
        info = await self.health()
        data = await self.http.request_json(
            "GET", "api/extras/custom-fields/", params={"limit": 1000})
        for cf in (data or {}).get("results", []):
            self.custom_fields[cf.get("name")] = cf
        info["custom_fields"] = sorted(k for k in self.custom_fields if k)
        return info

    def capabilities(self) -> Capabilities:
        ops = {e: ["get", "list", "search", "create", "update", "delete",
                   "bulk_create", "bulk_update", "bulk_delete"]
               for e in SPECS}
        return Capabilities(
            transport="rest", product="netbox", version_range=TESTED_RANGE,
            detected_version=self._detected_version, read=True, write=True,
            profiles=["core", "dcim"], operations=ops,
            update_semantics=UpdateSemantics.PATCH,
            pagination=PaginationSemantics(style="offset", max_page_size=1000),
            bulk=BulkSemantics(supported=True, atomic=False, max_batch=100,
                               per_item_results=True,
                               note="NetBox list endpoints; chunked at 100; "
                                    "partial failure leaves earlier chunks applied"),
            consistency=ConsistencyModel.IMMEDIATE, live_verified=False,
            registry_id="netbox",
            docs_url="https://docs.netbox.dev/en/stable/integrations/rest-api/",
            notes=["mock-contract verified only; live NetBox unverified yet",
                   "cables/terminations unsupported in Phase 0 (no half graph)",
                   "replace() unsupported: PATCH semantics only"])

    # -- normalization ---------------------------------------------------
    def _spec(self, entity_type: str):
        if entity_type not in SPECS:
            raise NotSupported(
                f"netbox adapter does not support entity {entity_type!r} "
                f"(supported: {sorted(SPECS)})")
        return SPECS[entity_type]

    def from_vendor(self, entity_type: str, payload: dict) -> CanonicalModel:
        _, fields = self._spec(entity_type)
        model = ENTITY_MODELS[entity_type]
        kwargs: dict[str, Any] = {}
        origins: dict[str, str] = {}
        mapped_vendor = set()
        for canon, (vendor, kind) in fields.items():
            mapped_vendor.add(vendor)
            if vendor not in payload:
                continue
            v = payload[vendor]
            if v is None:
                continue
            if kind == "choice":
                kwargs[canon] = v.get("value") if isinstance(v, dict) else v
            elif kind.startswith("ref:"):
                if isinstance(v, dict):
                    kwargs[canon] = Ref(
                        entity_type=kind[4:], external_id=str(v.get("id")),
                        natural_key=v.get("slug") or v.get("name") or v.get("display"),
                        instance_id=self.config.instance_id)
                else:
                    kwargs[canon] = Ref(entity_type=kind[4:], external_id=str(v),
                                        instance_id=self.config.instance_id)
            elif kind == "tags":
                kwargs[canon] = [t.get("slug") or t.get("name") if isinstance(t, dict) else t
                                 for t in v]
            else:
                kwargs[canon] = v
            origins[canon] = f"netbox:{vendor}"
        if entity_type == "ipaddress":
            if kwargs.get("dns_name"):
                kwargs["dns_names"] = [kwargs["dns_name"]]
            kwargs["address_type"] = "lease" if kwargs.get("status") == "dhcp" else "static"
        # vendor-only fields: read-only extensions, never replayed on write
        ext = {}
        for k, v in payload.items():
            if k in mapped_vendor or k in ("id", "url", "display"):
                continue
            if k == "custom_fields" and v:
                ext["netbox.custom_fields"] = v
            elif k not in ("created", "last_updated"):
                ext[f"netbox.{k}"] = v
        declared_cf = {}
        if self.mapping is not None:
            emap = self.mapping.entity(entity_type)
            if emap and emap.custom_fields:
                from ..mapping import get_path, validate_cf_value
                blob = payload.get("custom_fields") or {}
                for cfd in emap.custom_fields:
                    v = get_path(payload, cfd.vendor_field)
                    if v is not None:
                        declared_cf[cfd.name] = validate_cf_value(cfd, v)
                unknown = {k: v for k, v in blob.items()
                           if k not in declared_cf and v is not None}
                ext.pop("netbox.custom_fields", None)
                for k, v in unknown.items():
                    ext[f"netbox.custom_fields.{k}"] = v
        if declared_cf:
            kwargs["custom_fields"] = declared_cf
        obj = model(**kwargs)
        obj.external_id = str(payload["id"]) if payload.get("id") is not None else None
        obj.extensions = ext
        obj.provenance = Provenance(
            source_instance_id=self.config.instance_id,
            observed_at=datetime.now(timezone.utc), field_origins=origins)
        return obj

    def to_vendor(self, entity_type: str, entity: CanonicalModel, *,
                  for_update: bool = False,
                  existing_payload: dict | None = None) -> dict[str, Any]:
        """Denormalize honouring trichotomy: unset omitted, None=clear, value=set."""
        _, fields = self._spec(entity_type)
        payload: dict[str, Any] = {}
        non_nullable = NON_NULLABLE | NON_NULLABLE_BY_ENTITY.get(entity_type, set())
        for canon in entity.model_fields_set:
            if canon in ("model_version", "external_id", "provenance", "extensions",
                         "custom_fields"):  # custom_fields handled by YAML layer
                continue                      # extensions never replayed
            if entity_type == "ipaddress" and canon in ("dns_names", "address_type"):
                if canon == "dns_names":
                    names = entity.dns_names
                    if names:
                        payload["dns_name"] = names[0]
                    elif names == [] or names is None:
                        payload["dns_name"] = ""
                continue
            if canon not in fields:
                raise ValidationError(
                    f"field {canon!r} has no NetBox mapping for {entity_type}")
            vendor, kind = fields[canon]
            value = getattr(entity, canon)
            if value is None:                 # clear intent
                if canon in non_nullable:
                    raise ValidationError(
                        f"cannot clear non-nullable field {canon!r} on {entity_type}")
                payload[vendor] = "" if canon in CLEAR_TO_BLANK else None
            elif kind.startswith("ref:"):
                if value.external_id is None or not str(value.external_id).isdigit():
                    raise ValidationError(
                        f"{canon} ref needs a numeric NetBox external_id, "
                        f"got {value.external_id!r} (natural-key resolution is Phase 1)")
                payload[vendor] = int(value.external_id)
            elif kind == "tags":
                payload[vendor] = [{"slug": t} for t in value]
            else:
                payload[vendor] = value
        if self.engine is not None and self.mapping.entity(entity_type):
            # YAML custom fields: per-key trichotomy, unknown write rejected,
            # dict-PATCH wipe preservation via existing_payload.
            self.engine._denormalize_custom_fields(
                self.mapping.entity(entity_type), entity, payload,
                for_update=for_update, existing_payload=existing_payload)
        elif entity.custom_fields:
            raise ValidationError(
                "custom_fields set but no YAML mapping configured "
                "(config.mapping_yaml) — declare them first")
        return payload

    def validate_local(self, entity_type: str, entity: CanonicalModel) -> None:
        self._spec(entity_type)
        for req in REQUIRED_ON_CREATE.get(entity_type, []):
            if getattr(entity, req, None) is None:
                raise ValidationError(f"{entity_type}.{req} is required on create")

    # -- CRUD -------------------------------------------------------------
    async def get(self, entity_type: str, external_id: str) -> CanonicalModel:
        path, _ = self._spec(entity_type)
        data = await self.http.request_json("GET", f"{path}{external_id}/")
        return self.from_vendor(entity_type, data)

    async def list(self, entity_type: str, filters: dict | None = None) -> ListResult:
        path, _ = self._spec(entity_type)
        params = dict(filters or {})
        params.setdefault("limit", self.config.page_size)
        items, total, url, first = [], None, path, True
        while url:
            try:
                data = await self.http.request_json(
                    "GET", url, params=params if first else None)
            except NetsotError as e:
                # security/auth failures always propagate, never Partial
                if first or type(e).__name__ in (
                        "OriginViolation", "AuthError", "PermissionDenied"):
                    raise
                return ListResult(items=items, completeness=Completeness.PARTIAL,
                                  total_count=total)
            first = False
            total = data.get("count", total)
            items.extend(self.from_vendor(entity_type, r)
                         for r in data.get("results", []))
            url = data.get("next")            # origin-pinned by transport
        complete = total is None or len(items) >= total
        return ListResult(items=items, total_count=total,
                          completeness=Completeness.COMPLETE if complete
                          else Completeness.PARTIAL)

    async def create(self, entity_type: str, entity: CanonicalModel, *,
                     verify: bool = False) -> CanonicalModel:
        path, _ = self._spec(entity_type)
        self.validate_local(entity_type, entity)
        data = await self.http.request_json(
            "POST", path, json=self.to_vendor(entity_type, entity))
        obj = self.from_vendor(entity_type, data)
        if verify and obj.external_id:
            obj = await self.get(entity_type, obj.external_id)  # read-after-write
        return obj

    async def update(self, entity_type: str, external_id: str,
                     patch: CanonicalModel) -> CanonicalModel:
        path, _ = self._spec(entity_type)
        existing = None
        if patch.custom_fields and self.mapping is not None:
            existing = await self.http.request_json(
                "GET", f"{path}{external_id}/")  # dict-PATCH preservation
        payload = self.to_vendor(entity_type, patch, for_update=True,
                                 existing_payload=existing)
        if not payload:
            raise ValidationError("empty patch: no fields set (trichotomy: all unset)")
        data = await self.http.request_json(
            "PATCH", f"{path}{external_id}/", json=payload)
        return self.from_vendor(entity_type, data)

    async def delete(self, entity_type: str, external_id: str, *,
                     confirm: bool = False, dry_run: bool = False):
        path, _ = self._spec(entity_type)
        if dry_run:
            return {"action": "delete", "entity_type": entity_type,
                    "external_id": str(external_id), "dry_run": True,
                    "endpoint": f"{path}{external_id}/"}
        if not confirm:
            raise ValidationError("delete requires confirm=True (or dry_run=True)")
        await self.http.request("DELETE", f"{path}{external_id}/")
        return {"deleted": True, "entity_type": entity_type,
                "external_id": str(external_id)}

    # -- bulk (declared: non-atomic, chunked 100, per-item results) -------
    async def bulk_create(self, entity_type: str, entities: list[CanonicalModel]):
        path, _ = self._spec(entity_type)
        out = []
        for i in range(0, len(entities), 100):
            chunk = entities[i:i + 100]
            for e in chunk:
                self.validate_local(entity_type, e)
            data = await self.http.request_json(
                "POST", path, json=[self.to_vendor(entity_type, e) for e in chunk])
            out.extend(self.from_vendor(entity_type, r) for r in data)
        return out

    async def bulk_update(self, entity_type: str, patches: list[tuple[str, CanonicalModel]]):
        path, _ = self._spec(entity_type)
        out = []
        for i in range(0, len(patches), 100):
            chunk = patches[i:i + 100]
            payload = []
            for ext_id, patch in chunk:
                p = self.to_vendor(entity_type, patch, for_update=True)
                p["id"] = int(ext_id)
                payload.append(p)
            data = await self.http.request_json("PATCH", path, json=payload)
            out.extend(self.from_vendor(entity_type, r) for r in data)
        return out

    async def bulk_delete(self, entity_type: str, external_ids: list[str], *,
                          confirm: bool = False):
        path, _ = self._spec(entity_type)
        if not confirm:
            raise ValidationError("bulk_delete requires confirm=True")
        for i in range(0, len(external_ids), 100):
            chunk = external_ids[i:i + 100]
            await self.http.request(
                "DELETE", path, json=[{"id": int(x)} for x in chunk])
        return {"deleted": len(external_ids), "entity_type": entity_type}
