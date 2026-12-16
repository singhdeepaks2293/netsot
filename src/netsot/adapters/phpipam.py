"""phpIPAM adapter (REST, docs_synthetic tier — Plan v2.2 Group A).

Official docs: https://phpipam.net/api/api_documentation/ (accessed
2026-12-16; see docs/vendors/group-a.md). Mock-contract only, NOT
live-verified: writes are read-only by default and need
config.allow_unverified_writes=True.

Vendor reality notes:
- Every URL embeds the API application id: ``api/{app_id}/{controller}/``.
  Set config.options["app_id"] (required). URL rewriting must be enabled
  on the server or the API does not work at all (official docs).
- Auth: a token in the ``phpipam-token`` header. Either supply a static
  app-code token as config.token (docs: static auth since 1.4, SSL
  required; set config.auth_scheme="" so the transport does not also send
  an Authorization header), or supply username/password and the adapter
  obtains a dynamic token via POST api/{app_id}/user/ (Basic auth) on
  first use. Note the transport then keeps sending Basic auth alongside
  the token header; phpIPAM ignores it, but prefer the static token.
- Responses are enveloped: {code, success, data} and creates may return
  data as a message string with the new id at top level — handled with
  read-after-write. No pagination is documented; list returns everything.
- PATCH/DELETE target the collection URL with ``id`` in the body for
  sections/subnets/vlan/vrf/devices per the docs tables, while addresses
  (and subnet delete) use the item URL. That inconsistency is the
  vendor's; it is reproduced here and flagged in group-a.md.
- A subnet is {subnet, mask} split fields; canonical prefix is CIDR. The
  adapter composes/splits a synthetic ``prefix_cidr`` field around the
  YAML engine (normalization itself stays in the engine). Ref fields use
  0 for "none", dropped before normalization.
- Custom fields exist per controller but their column naming is
  installation-specific, so none are declared by default; declare them in
  user YAML with the real vendor_field.
"""
from __future__ import annotations

import ipaddress
from typing import Any

from ..capabilities import ConsistencyModel, UpdateSemantics
from ..errors import NotSupported, ValidationError
from ..models import CanonicalModel
from ._common import RestCollectionAdapter

# canonical entity -> phpIPAM controller (docs use singular vlan/vrf in the
# detailed call tables although the controller list says vlans/vrfs)
CONTROLLERS = {
    "site": "sections",
    "prefix": "subnets",
    "ipaddress": "addresses",
    "vlan": "vlan",
    "vlangroup": "l2domains",
    "vrf": "vrf",
    "device": "devices",
}
# controllers whose PATCH/DELETE go to the collection URL with id in body
_COLLECTION_PATCH = {"site", "prefix", "vlan", "vlangroup", "vrf", "device"}
_COLLECTION_DELETE = {"site", "vlan", "vlangroup", "vrf", "device"}
_REF_FIELDS = ("sectionId", "vlanId", "vrfId", "domainId", "masterSection")


class PhpIpamAdapter(RestCollectionAdapter):
    registry_id = "phpipam"
    product = "phpIPAM"
    transport_name = "rest"
    profiles = ("core", "ddi")
    version_range = ">=1.5 (docs_synthetic; see docs/vendors/group-a.md)"
    docs_url = "https://phpipam.net/api/api_documentation/"
    update_semantics = UpdateSemantics.PATCH
    consistency = ConsistencyModel.IMMEDIATE
    pagination_style = "none (full list; no pagination documented)"
    notes = (
        "site maps to phpIPAM sections; vlangroup maps to l2domains",
        "ipaddress address has no prefix length (vendor stores host IP + subnetId)",
        "address tag/state codes not mapped (values are installation-defined)",
        "custom fields not declared by default (column naming is site-specific)",
    )
    # template; instance ENTITY_PATHS embeds the configured app_id
    ENTITY_PATHS = {e: f"api/{{app_id}}/{c}/" for e, c in CONTROLLERS.items()}

    DEFAULT_MAPPING = {
        "mapping_version": 1,
        "adapter": "phpipam",
        "model_version": "0.1.0",
        "vendor_version_range": ">=1.5",
        "entities": {
            "site": {"dict_merge": "merge", "fields": {
                "name": "name",
                "description": {"canonical": "description", "clear_value": ""}}},
            "prefix": {"dict_merge": "merge", "fields": {
                "prefix_cidr": "prefix",
                "sectionId": {"canonical": "site", "ref": "site"},
                "vlanId": {"canonical": "vlan", "ref": "vlan"},
                "vrfId": {"canonical": "vrf", "ref": "vrf"},
                "description": {"canonical": "description", "clear_value": ""}},
                "extensions_allowlist": ["isFolder", "state", "masterSubnetId"]},
            "ipaddress": {"dict_merge": "merge", "fields": {
                "ip": "address",
                "hostname": {"canonical": "dns_name", "clear_value": ""},
                "description": {"canonical": "description", "clear_value": ""}},
                "extensions_allowlist": ["mac", "owner", "note", "tag",
                                         "subnetId", "deviceId", "port"]},
            "vlan": {"dict_merge": "merge", "fields": {
                "number": {"canonical": "vid", "transform": "int"},
                "name": "name",
                "domainId": {"canonical": "vlan_group", "ref": "vlangroup"},
                "description": {"canonical": "description", "clear_value": ""}}},
            "vlangroup": {"dict_merge": "merge", "fields": {
                "name": "name",
                "description": {"canonical": "description", "clear_value": ""}}},
            "vrf": {"dict_merge": "merge", "fields": {
                "name": "name",
                "rd": {"canonical": "rd", "clear_value": ""},
                "description": {"canonical": "description", "clear_value": ""}}},
            "device": {"dict_merge": "merge", "fields": {
                "hostname": "name",
                "description": {"canonical": "description", "clear_value": ""}},
                "extensions_allowlist": ["ip_addr", "sections", "location"]},
        },
    }

    def __init__(self, config, *, transport=None, mapping=None):
        super().__init__(config, transport=transport, mapping=mapping)
        app_id = config.options.get("app_id")
        if not app_id or not isinstance(app_id, str):
            raise ValidationError(
                "phpipam requires config.options['app_id'] (the API "
                "application id embedded in every URL)")
        self.app_id = app_id
        self.ENTITY_PATHS = {e: f"api/{app_id}/{c}/"
                             for e, c in CONTROLLERS.items()}
        self._dynamic_token: str | None = None

    # -- auth --------------------------------------------------------------
    def auth_headers(self) -> dict[str, str]:
        token = self._dynamic_token or self.config.resolve_token()
        return {"phpipam-token": token} if token else {}

    async def _ensure_token(self):
        if self._dynamic_token or self.config.resolve_token():
            return
        if not (self.config.username and self.config.password):
            raise ValidationError(
                "phpipam needs config.token (static app token) or "
                "username/password (dynamic token via POST user/)")
        data = await self.http.request_json(
            "POST", f"api/{self.app_id}/user/", headers={})
        token = None
        if isinstance(data, dict):
            token = (data.get("data") or {}).get("token") or data.get("token")
        if not token:
            raise ValidationError("phpipam user/ response carried no token")
        self._dynamic_token = str(token)

    # -- envelope / shape glue ---------------------------------------------
    def extract_list(self, data: Any):
        if isinstance(data, dict) and isinstance(data.get("data"), list):
            rows = data["data"]
            return rows, len(rows), None
        return super().extract_list(data)

    def extract_one(self, data: Any) -> dict:
        if isinstance(data, dict) and isinstance(data.get("data"), dict):
            return data["data"]
        return super().extract_one(data)

    def from_vendor(self, entity_type: str, payload: dict,
                    id_field: str = "id") -> CanonicalModel:
        payload = dict(payload)
        for f in _REF_FIELDS:            # 0 means "none" in phpIPAM
            if payload.get(f) in (0, "0", None):
                payload.pop(f, None)
        if entity_type == "prefix" and payload.get("subnet") is not None:
            mask = payload.get("mask")
            payload["prefix_cidr"] = (f"{payload['subnet']}/{mask}"
                                      if mask is not None
                                      else str(payload["subnet"]))
        return super().from_vendor(entity_type, payload, id_field)

    def to_vendor(self, entity_type: str, entity: CanonicalModel, *,
                  for_update: bool = False,
                  existing_payload: dict | None = None) -> dict:
        payload = super().to_vendor(entity_type, entity,
                                    for_update=for_update,
                                    existing_payload=existing_payload)
        if entity_type == "prefix" and "prefix_cidr" in payload:
            cidr = payload.pop("prefix_cidr")
            if cidr is None:
                raise ValidationError("cannot clear prefix on phpipam subnet")
            net = ipaddress.ip_network(cidr, strict=False)
            payload["subnet"] = str(net.network_address)
            payload["mask"] = net.prefixlen
        return payload

    def operations_map(self) -> dict[str, list[str]]:
        ops = super().operations_map()
        for v in ops.values():           # no documented generic search op
            if "search" in v:
                v.remove("search")
        return ops

    async def search(self, entity_type: str, query: str):
        raise NotSupported(
            "phpipam search is controller-specific (addresses/search/{ip}/, "
            "subnets/cidr/{subnet}/); generic search not declared")

    # -- ops (ensure dynamic token first) -----------------------------------
    async def health(self) -> dict[str, Any]:
        await self._ensure_token()
        # GET user/ checks token validity and returns expiry (documented).
        data = await self.http.request_json(
            "GET", f"api/{self.app_id}/user/", headers=self.auth_headers())
        expires = None
        if isinstance(data, dict) and isinstance(data.get("data"), dict):
            expires = data["data"].get("expires")
        return {"product": self.registry_id, "version": None,
                "token_expires": expires,
                "note": "no documented version endpoint; token validity checked",
                "verification_tier": self.verification_tier.value,
                "live_verified": False}

    async def get(self, entity_type: str, external_id: str):
        await self._ensure_token()
        return await super().get(entity_type, external_id)

    async def list(self, entity_type: str, filters: dict | None = None):
        await self._ensure_token()
        return await super().list(entity_type, filters)

    async def create(self, entity_type: str, entity: CanonicalModel):
        self._guard_entity(entity_type)
        self._guard_write("create")
        await self._ensure_token()
        data = await self.http.request_json(
            "POST", self.ENTITY_PATHS[entity_type],
            json=self.to_vendor(entity_type, entity),
            headers=self.auth_headers())
        if isinstance(data, dict) and isinstance(data.get("data"), dict):
            return self.from_vendor(entity_type, data["data"], self.ID_FIELD)
        # documented create shape: {code, success, id, data: "<message>"}
        new_id = data.get("id") if isinstance(data, dict) else None
        if new_id is not None:
            return await self.get(entity_type, str(new_id))
        raise ValidationError(
            f"phpipam create {entity_type}: unexpected response shape")

    async def update(self, entity_type: str, external_id: str,
                     patch: CanonicalModel):
        self._guard_entity(entity_type)
        self._guard_write("update")
        await self._ensure_token()
        payload = self.to_vendor(entity_type, patch, for_update=True)
        if not payload:
            raise ValidationError("empty patch: no fields set")
        if entity_type in _COLLECTION_PATCH:
            payload = {**payload, "id": int(external_id)
                       if str(external_id).isdigit() else external_id}
            url = self.ENTITY_PATHS[entity_type]
        else:
            url = self.item_path(entity_type, external_id)
        data = await self.http.request_json(
            "PATCH", url, json=payload, headers=self.auth_headers())
        if isinstance(data, dict) and isinstance(data.get("data"), dict):
            return self.from_vendor(entity_type, data["data"], self.ID_FIELD)
        return await self.get(entity_type, external_id)  # message-only reply

    async def delete(self, entity_type: str, external_id: str, *,
                     confirm: bool = False, dry_run: bool = False):
        self._guard_entity(entity_type)
        if dry_run:
            return {"action": "delete", "entity_type": entity_type,
                    "external_id": str(external_id), "dry_run": True,
                    "endpoint": self.ENTITY_PATHS[entity_type]
                    if entity_type in _COLLECTION_DELETE
                    else self.item_path(entity_type, external_id)}
        self._guard_write("delete")
        if not confirm:
            raise ValidationError("delete requires confirm=True (or dry_run=True)")
        await self._ensure_token()
        if entity_type in _COLLECTION_DELETE:
            await self.http.request(
                "DELETE", self.ENTITY_PATHS[entity_type],
                json={"id": int(external_id)
                      if str(external_id).isdigit() else external_id},
                headers=self.auth_headers())
        else:
            await self.http.request(
                "DELETE", self.item_path(entity_type, external_id),
                headers=self.auth_headers())
        return {"deleted": True, "entity_type": entity_type,
                "external_id": str(external_id)}
