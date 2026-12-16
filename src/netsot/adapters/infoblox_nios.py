"""Infoblox NIOS (WAPI) adapter — hand-coded VendorAdapter (Group B, DDI).

Docs basis (accessed 2026-12-16, see docs/vendors/group-b.md): Infoblox
"Deployment Guide — Infoblox REST API" (Feb 2022, WAPI 2.12 current then)
and the WAPI reference served by each Grid at https://<grid>/wapidoc
(object types/fields below are the long-stable WAPI names; the full
per-object field reference is appliance-served, not public web docs, so
field lists are marked docs_synthetic and must be re-checked against the
target Grid's wapidoc before live use).

WAPI specifics honoured here:
- Identity is the opaque ``_ref`` string (e.g.
  ``network/ZG5z...:10.20.15.0%2F24``), never a numeric id. external_id
  is the full _ref; get/update/delete address it directly.
- Create = POST wapi/v<ver>/<objtype>, modify = PUT wapi/v<ver>/<_ref>
  with ONLY the supplied fields (merge semantics, declared as such —
  PUT is not replace), delete = DELETE <_ref>. Create/modify return the
  (possibly new) _ref string, so writes are read-after-write via GET.
- List paging: ``_paging=1&_max_results=N`` returns
  ``{result: [...], next_page_id: ...}``; follow ``_page_id``.
  ``_return_fields+`` adds fields beyond the WAPI defaults.
- Auth: HTTP Basic (config.username/password; set config.auth_scheme=""
  so no token header is added). Session-cookie auth exists in WAPI but
  is not implemented here.
- Extensible attributes: ``extattrs`` dict {name: {value: ...}} is
  exposed read-only via extensions by default; declare user custom
  fields in YAML mapping (vendor_field: extattrs.<Name>.value) to write
  them. dict_merge=replace_dict: a PUT carrying extattrs replaces the
  whole EA set, so updates fetch-then-merge (engine-enforced).

Cuts (honest, see group-b.md): dnsrecord = record:a only (A records;
record_type is the object-type constant "A"); ipaddress = ipv4address
read-only WAPI object (no create/update/delete); dhcpscope/vlan not
mapped (range is exposed as iprange; WAPI vlan fields unverified from
public docs). IPv6 object variants (ipv6network etc.) not mapped.
"""
from __future__ import annotations

from typing import Any

from ..capabilities import UpdateSemantics
from ..errors import NetsotError, NotSupported, ValidationError
from ..models import CanonicalModel, Completeness, ListResult
from ._common import VendorAdapter

# canonical entity -> WAPI object type
ENTITY_PATHS = {
    "prefix": "network",
    "vrf": "networkview",
    "ipaddress": "ipv4address",
    "dnszone": "zone_auth",
    "dnsrecord": "record:a",
    "iprange": "range",
    "dhcpreservation": "fixedaddress",
}

# fields added to WAPI defaults via _return_fields+
RETURN_FIELDS = {
    "prefix": "network,network_view,comment,extattrs",
    "vrf": "name,comment,extattrs",
    "ipaddress": "ip_address,network_view,comment,extattrs,status,types,"
                 "mac_address,names,network",
    "dnszone": "fqdn,view,comment,extattrs",
    "dnsrecord": "name,ipv4addr,ttl,view,zone,comment,extattrs",
    "iprange": "start_addr,end_addr,network,network_view,comment,extattrs",
    "dhcpreservation": "ipv4addr,mac,name,network_view,comment,extattrs",
}

READ_ONLY_ENTITIES = {"ipaddress"}   # ipv4address is a read-only WAPI object


def _entity(fields, allowlist=("extattrs",)):
    return {"dict_merge": "replace_dict", "fields": fields,
            "extensions_allowlist": list(allowlist)}


DEFAULT_MAPPING = {
    "mapping_version": 1,
    "adapter": "infoblox.nios",
    "model_version": "0.1.0",
    "vendor_version_range": "WAPI 2.12 (config.options['wapi_version'])",
    "entities": {
        "prefix": _entity({
            "network": "prefix",
            "comment": {"canonical": "description", "clear_value": ""},
            "network_view": {"canonical": "vrf", "ref": "vrf"},
        }),
        "vrf": _entity({
            "name": "name",
            "comment": {"canonical": "description", "clear_value": ""},
        }),
        "ipaddress": _entity({
            "ip_address": {"canonical": "address", "read_only": True},
            "status": {"canonical": "status", "read_only": True},
            "comment": {"canonical": "description", "read_only": True},
            "network_view": {"canonical": "vrf", "ref": "vrf",
                             "read_only": True},
        }, allowlist=("extattrs", "types", "mac_address", "names", "network")),
        "dnszone": _entity({
            "fqdn": "name",
            "view": "view",
            "comment": {"canonical": "description", "clear_value": ""},
        }),
        "dnsrecord": _entity({
            "name": "name",
            "ipv4addr": "value",
            "ttl": "ttl",
            "zone": {"canonical": "zone", "ref": "dnszone"},
            "comment": {"canonical": "description", "clear_value": ""},
        }, allowlist=("extattrs", "view")),
        "iprange": _entity({
            "start_addr": "start_address",
            "end_addr": "end_address",
            "comment": {"canonical": "description", "clear_value": ""},
            "network_view": {"canonical": "vrf", "ref": "vrf"},
        }, allowlist=("extattrs", "network")),
        "dhcpreservation": _entity({
            "ipv4addr": "ip_address",
            "mac": "mac_address",
            "name": "hostname",
            "comment": {"canonical": "description", "clear_value": ""},
        }, allowlist=("extattrs", "network_view")),
    },
}


class InfobloxNiosAdapter(VendorAdapter):
    registry_id = "infoblox.nios"
    product = "Infoblox NIOS (WAPI)"
    transport_name = "rest"
    profiles = ("core", "ddi")
    version_range = "WAPI 2.12 docs_synthetic (options['wapi_version'] to change)"
    docs_url = "https://www.infoblox.com/wp-content/uploads/infoblox-deployment-infoblox-rest-api.pdf"
    update_semantics = UpdateSemantics.MERGE   # PUT modifies supplied fields only
    pagination_style = "cursor"                # _paging/_page_id
    ENTITY_PATHS = ENTITY_PATHS
    DEFAULT_MAPPING = DEFAULT_MAPPING
    notes = (
        "external_id is the opaque WAPI _ref, not a numeric id",
        "PUT update is merge semantics (supplied fields only), not replace",
        "dnsrecord maps record:a only; ipaddress (ipv4address) is read-only",
        "auth: HTTP Basic via config.username/password, auth_scheme=''",
        "extattrs: extensions by default; YAML custom fields to write",
    )

    @property
    def _wapi(self) -> str:
        version = (self.config.options or {}).get("wapi_version", "2.12")
        return f"wapi/v{version}"

    def operations_map(self) -> dict[str, list[str]]:
        ops = {}
        for entity in self.ENTITY_PATHS:
            if entity in READ_ONLY_ENTITIES:
                ops[entity] = ["get", "list", "search"]
            else:
                ops[entity] = ["get", "list", "search",
                               "create", "update", "delete"]
        return ops

    # -- normalization shaping (object-type constant only) ----------------
    def from_vendor(self, entity_type, payload, id_field="_ref"):
        obj = super().from_vendor(entity_type, payload, id_field)
        if entity_type == "dnsrecord":
            obj.record_type = "A"   # record:a object-type discriminator
        return obj

    def to_vendor(self, entity_type, entity, *, for_update=False,
                  existing_payload=None):
        if entity_type == "dnsrecord" and "record_type" in entity.model_fields_set:
            if entity.record_type not in (None, "A"):
                raise NotSupported(
                    "infoblox.nios dnsrecord maps record:a only; "
                    f"record_type={entity.record_type!r} not supported")
            data = {k: getattr(entity, k) for k in entity.model_fields_set
                    if k != "record_type"}
            entity = type(entity)(**data)
        return super().to_vendor(entity_type, entity, for_update=for_update,
                                 existing_payload=existing_payload)

    def _guard_writable_entity(self, entity_type: str, operation: str):
        if entity_type in READ_ONLY_ENTITIES:
            raise NotSupported(
                f"infoblox.nios {entity_type} ({self.ENTITY_PATHS[entity_type]}) "
                f"is a read-only WAPI object; {operation} refused")

    @staticmethod
    def _ref_of(data: Any) -> str | None:
        if isinstance(data, str):
            return data
        if isinstance(data, dict):
            if isinstance(data.get("_ref"), str):
                return data["_ref"]
            if isinstance(data.get("result"), str):
                return data["result"]
        return None

    # -- CRUD --------------------------------------------------------------
    async def health(self) -> dict[str, Any]:
        await self.http.request_json(
            "GET", f"{self._wapi}/networkview",
            params={"_max_results": 1, "_return_fields": "name"})
        return {"product": self.registry_id,
                "version": (self.config.options or {}).get("wapi_version", "2.12"),
                "version_source": "configured, not detected",
                "verification_tier": self.verification_tier.value,
                "live_verified": False}

    async def get(self, entity_type: str, external_id: str) -> CanonicalModel:
        self._guard_entity(entity_type)
        if "/" not in str(external_id):
            raise ValidationError(
                "infoblox.nios external_id must be the full WAPI _ref "
                f"(e.g. 'network/ZG5z...:10.0.0.0%2F24'), got {external_id!r}")
        data = await self.http.request_json(
            "GET", f"{self._wapi}/{external_id}",
            params={"_return_fields+": RETURN_FIELDS[entity_type]})
        if isinstance(data, dict) and isinstance(data.get("result"), dict):
            data = data["result"]
        return self.from_vendor(entity_type, data)

    async def list(self, entity_type: str,
                   filters: dict | None = None) -> ListResult:
        self._guard_entity(entity_type)
        params = {"_paging": 1, "_max_results": self.config.page_size,
                  "_return_fields+": RETURN_FIELDS[entity_type],
                  **(filters or {})}
        items: list[CanonicalModel] = []
        page_id = None
        first = True
        while first or page_id:
            first = False
            page_params = dict(params)
            if page_id:
                page_params["_page_id"] = page_id
            try:
                data = await self.http.request_json(
                    "GET", f"{self._wapi}/{self.ENTITY_PATHS[entity_type]}",
                    params=page_params)
            except NetsotError as e:
                if not items or type(e).__name__ in (
                        "OriginViolation", "AuthError", "PermissionDenied"):
                    raise
                return ListResult(items=items,
                                  completeness=Completeness.PARTIAL)
            if isinstance(data, dict):
                rows = data.get("result") or []
                page_id = data.get("next_page_id")
            elif isinstance(data, list):
                rows, page_id = data, None
            else:
                rows, page_id = [], None
            items.extend(self.from_vendor(entity_type, r) for r in rows)
            if not rows:
                break
        return ListResult(items=items, total_count=None,
                          completeness=Completeness.COMPLETE)

    async def search(self, entity_type: str, query: str) -> ListResult:
        # WAPI search operator: comment~:=<regex/contains>
        return await self.list(entity_type, {"comment~:": query})

    async def create(self, entity_type: str,
                     entity: CanonicalModel) -> CanonicalModel:
        self._guard_entity(entity_type)
        self._guard_writable_entity(entity_type, "create")
        self._guard_write("create")
        data = await self.http.request_json(
            "POST", f"{self._wapi}/{self.ENTITY_PATHS[entity_type]}",
            json=self.to_vendor(entity_type, entity))
        ref = self._ref_of(data)
        if ref is None:
            raise ValidationError(
                f"infoblox.nios create {entity_type}: no _ref in response")
        return await self.get(entity_type, ref)   # read-after-write

    async def update(self, entity_type: str, external_id: str,
                     patch: CanonicalModel) -> CanonicalModel:
        self._guard_entity(entity_type)
        self._guard_writable_entity(entity_type, "update")
        self._guard_write("update")
        existing = None
        if patch.custom_fields:
            # extattrs PUT replaces the whole EA set: fetch-then-merge
            raw = await self.http.request_json(
                "GET", f"{self._wapi}/{external_id}",
                params={"_return_fields+": RETURN_FIELDS[entity_type]})
            existing = raw.get("result", raw) if isinstance(raw, dict) else raw
        payload = self.to_vendor(entity_type, patch, for_update=True,
                                 existing_payload=existing)
        if existing and isinstance(payload.get("extattrs"), dict):
            # WAPI PUT extattrs replaces the whole EA set (engine merges
            # only inside extattrs.<Name>), so preserve sibling EAs here.
            payload["extattrs"] = {**(existing.get("extattrs") or {}),
                                   **payload["extattrs"]}
        if not payload:
            raise ValidationError("empty patch: no fields set")
        data = await self.http.request_json(
            "PUT", f"{self._wapi}/{external_id}", json=payload)
        # PUT returns the (possibly changed) _ref; read-after-write
        return await self.get(entity_type, self._ref_of(data) or external_id)

    async def delete(self, entity_type: str, external_id: str, *,
                     confirm: bool = False, dry_run: bool = False):
        self._guard_entity(entity_type)
        if dry_run:
            return {"action": "delete", "entity_type": entity_type,
                    "external_id": str(external_id), "dry_run": True,
                    "endpoint": f"{self._wapi}/{external_id}"}
        self._guard_writable_entity(entity_type, "delete")
        self._guard_write("delete")
        if not confirm:
            raise ValidationError("delete requires confirm=True (or dry_run=True)")
        await self.http.request("DELETE", f"{self._wapi}/{external_id}")
        return {"deleted": True, "entity_type": entity_type,
                "external_id": str(external_id)}
