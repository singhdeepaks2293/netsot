"""TeemIP adapter (iTop REST/JSON). Group D, docs_synthetic, EXPERIMENTAL.

TeemIP is built on iTop; official iTop docs (itophub.io REST/JSON,
API version=1.3) define the transport: POST <root>/webservices/rest.php
form params auth_user/auth_pwd OR auth_token + json_data
{operation: core/get|core/create|core/update|core/delete, class, key,
fields, output_fields, limit, page}; response {objects:
{"Class::id": {key, fields:{...}}}, code, message}. REST Services User
profile required. TeemIP datamodel docs name the IP address/subnet
objects and status values (allocated/released/reserved/unassigned);
the exact attribute codes (ip, mask, status, org_id, fqdn) follow iTop
conventions and are flagged as assumptions in group-d.md — hence
EXPERIMENTAL. Writes gated by docs_synthetic tier.
Auth: config.token -> auth_token, else config.username/password ->
auth_user/auth_pwd (form body, never logged by transport).
"""
from __future__ import annotations

import ipaddress
import json
from typing import Any

from ..capabilities import (ConsistencyModel, ImplementationState,
                            UpdateSemantics, VerificationTier)
from ..errors import NetsotError, NotFound, ValidationError
from ..models import ENTITY_MODELS, CanonicalModel, Completeness, ListResult
from ._common import VendorAdapter

CLASSES = {"prefix": "IPv4Subnet", "ipaddress": "IPv4Address",
           "tenant": "Organization"}


class TeemIpAdapter(VendorAdapter):
    registry_id = "teemip"
    product = "TeemIP"
    transport_name = "rest"
    profiles = ("core", "ddi")
    version_range = "docs_synthetic (iTop REST 1.3; see docs/vendors/group-d.md)"
    verification_tier = VerificationTier.DOCS_SYNTHETIC
    implementation_state = ImplementationState.EXPERIMENTAL
    docs_url = "https://www.teemip.com/"
    read_only = False
    update_semantics = UpdateSemantics.PATCH
    consistency = ConsistencyModel.UNKNOWN
    pagination_style = "page"            # limit + page (core/get)
    notes = (
        "iTop core/* operations over form POST webservices/rest.php?version=1.3",
        "auth_token (config.token) or auth_user/auth_pwd; REST Services "
        "User profile required",
        "TeemIP attribute codes (ip/mask/status/org_id/fqdn) are iTop-"
        "convention assumptions -> experimental (group-d.md)",
    )
    ENTITY_PATHS = dict(CLASSES)
    DEFAULT_MAPPING = {
        "mapping_version": 1,
        "adapter": "teemip",
        "entities": {
            "prefix": {
                "fields": {
                    "prefix_cidr": {"canonical": "prefix", "read_only": True},
                    "status": "status",
                    "org_id": {"canonical": "tenant", "ref": "tenant"},
                },
                "extensions_allowlist": ["ip", "mask", "name"],
            },
            "ipaddress": {
                "fields": {
                    "ip": "address",
                    "status": "status",
                    "fqdn": "dns_name",
                    "org_id": {"canonical": "tenant", "ref": "tenant"},
                },
                "extensions_allowlist": ["subnet_id", "range_id"],
            },
            "tenant": {
                "fields": {"name": "name", "status": {"canonical": "description",
                                                      "read_only": True}},
            },
        },
    }

    async def _call(self, operation: str, entity_type: str, **kw) -> dict:
        payload = {"operation": operation, "class": CLASSES[entity_type],
                   "comment": "netsot", "output_fields": "*", **kw}
        form: dict[str, str] = {"version": "1.3",
                                "json_data": json.dumps(payload)}
        token = self.config.resolve_token()
        if token:
            form["auth_token"] = token
        elif self.config.username and self.config.password:
            form["auth_user"] = self.config.username
            form["auth_pwd"] = self.config.password
        resp = await self.http.request(
            "POST", "webservices/rest.php", data=form,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            idempotent=(operation == "core/get"))
        data = resp.json()
        if isinstance(data, dict) and data.get("code") not in (0, None):
            raise NetsotError(
                f"teemip {operation} failed code={data.get('code')}: "
                f"{str(data.get('message'))[:200]}")
        return data

    def _objects(self, data: dict) -> list[dict]:
        objs = data.get("objects") or {}
        rows = []
        for entry in objs.values():
            fields = dict(entry.get("fields") or {})
            fields.setdefault("id", entry.get("key"))
            rows.append(fields)
        return rows

    def _prepare(self, entity_type: str, row: dict) -> dict:
        row = dict(row)
        if entity_type == "prefix" and row.get("ip") and row.get("mask"):
            try:
                row["prefix_cidr"] = str(ipaddress.ip_network(
                    f"{row['ip']}/{row['mask']}", strict=False))
            except ValueError:
                pass
        return row

    def _from(self, entity_type: str, row: dict) -> CanonicalModel:
        return self.from_vendor(entity_type, self._prepare(entity_type, row), "id")

    async def health(self) -> dict[str, Any]:
        return {"product": self.registry_id, "version": None,
                "note": "iTop REST version pinned to 1.3 in requests; "
                        "server version undetected",
                "verification_tier": self.verification_tier.value,
                "live_verified": False}

    async def list(self, entity_type: str, filters: dict | None = None) -> ListResult:
        self._guard_entity(entity_type)
        key = (filters or {}).get("key", f"SELECT {CLASSES[entity_type]}")
        limit = int((filters or {}).get("limit", self.config.page_size))
        items, page = [], 1
        while True:
            data = await self._call("core/get", entity_type, key=key,
                                    limit=limit, page=page)
            rows = self._objects(data)
            items.extend(self._from(entity_type, r) for r in rows)
            if len(rows) < limit:
                break
            page += 1
        return ListResult(items=items, total_count=len(items),
                          completeness=Completeness.COMPLETE)

    async def get(self, entity_type: str, external_id: str) -> CanonicalModel:
        self._guard_entity(entity_type)
        key: Any = int(external_id) if str(external_id).isdigit() else external_id
        data = await self._call("core/get", entity_type, key=key)
        rows = self._objects(data)
        if not rows:
            raise NotFound(f"teemip {entity_type} {external_id!r} not found")
        return self._from(entity_type, rows[0])

    def _fields(self, entity_type: str, entity: CanonicalModel,
                *, for_update: bool) -> dict:
        prefix_value = entity.prefix if entity_type == "prefix" else None
        if entity_type == "prefix" and "prefix" in entity.model_fields_set:
            # prefix maps read-only (derived from ip+mask); strip it for
            # denormalize and translate it to ip/mask below instead.
            kwargs = {k: getattr(entity, k) for k in entity.model_fields_set
                      if k not in ("prefix", "model_version", "external_id",
                                   "provenance", "extensions")}
            entity = ENTITY_MODELS[entity_type](**kwargs)
        fields = self.to_vendor(entity_type, entity, for_update=for_update)
        if prefix_value:
            net = ipaddress.ip_network(prefix_value, strict=False)
            fields["ip"] = str(net.network_address)
            fields["mask"] = str(net.netmask)
        if entity_type == "ipaddress" and fields.get("ip"):
            fields["ip"] = str(ipaddress.ip_interface(fields["ip"]).ip)
        return fields

    async def create(self, entity_type: str, entity: CanonicalModel) -> CanonicalModel:
        self._guard_entity(entity_type)
        self._guard_write("create")
        data = await self._call("core/create", entity_type,
                                fields=self._fields(entity_type, entity,
                                                    for_update=False))
        rows = self._objects(data)
        if not rows:
            raise ValidationError("teemip create returned no object")
        return self._from(entity_type, rows[0])

    async def update(self, entity_type: str, external_id: str,
                     patch: CanonicalModel) -> CanonicalModel:
        self._guard_entity(entity_type)
        self._guard_write("update")
        fields = self._fields(entity_type, patch, for_update=True)
        if not fields:
            raise ValidationError("empty patch: no fields set")
        key: Any = int(external_id) if str(external_id).isdigit() else external_id
        data = await self._call("core/update", entity_type, key=key,
                                fields=fields)
        rows = self._objects(data)
        if not rows:
            raise NotFound(f"teemip {entity_type} {external_id!r} not found")
        return self._from(entity_type, rows[0])

    async def delete(self, entity_type: str, external_id: str, *,
                     confirm: bool = False, dry_run: bool = False):
        self._guard_entity(entity_type)
        if dry_run:
            return {"action": "delete", "entity_type": entity_type,
                    "external_id": str(external_id), "dry_run": True,
                    "endpoint": "webservices/rest.php core/delete"}
        self._guard_write("delete")
        if not confirm:
            raise ValidationError("delete requires confirm=True (or dry_run=True)")
        key: Any = int(external_id) if str(external_id).isdigit() else external_id
        await self._call("core/delete", entity_type, key=key, simulate=False)
        return {"deleted": True, "entity_type": entity_type,
                "external_id": str(external_id)}
