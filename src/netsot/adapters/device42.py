"""Device42 adapter (REST api/1.0). Group C, docs_synthetic.

Official Device42 docs (docs.device42.com tutorial, crawled 2026-12-16)
confirm: HTTPS appliance base URL, Basic auth (-u user:pass), endpoints
like /api/1.0/buildings/ and /api/1.0/devices/, POST create with form
parameters, name required for buildings. The full API reference lives at
api.device42.com; shapes not confirmed there are flagged as assumptions in
docs/vendors/group-c.md (list envelope keys, get-by-id path, write response
{"msg": [..., id, ...], "code": 0}, limit/offset pagination with
total_count, Bearer token auth).

Writes are form-encoded POSTs (Device42 add-or-edit semantics: POST with an
existing name/id updates). Update therefore POSTs to the collection with
the id included — there is no PATCH. Delete uses DELETE on the item path
(assumption, gated like every write).

Auth: Basic (config.username/password) or Bearer (config.token).
Normalization: YAML engine only.
"""
from __future__ import annotations

from typing import Any

from ..capabilities import (ConsistencyModel, ImplementationState,
                            UpdateSemantics, VerificationTier)
from ..errors import NotFound, ValidationError
from ..models import CanonicalModel, Completeness, ListResult
from ._common import RestCollectionAdapter


class Device42Adapter(RestCollectionAdapter):
    registry_id = "device42"
    product = "Device42"
    transport_name = "rest"
    profiles = ("core", "dcim", "cmdb")
    version_range = "docs_synthetic (api/1.0; see docs/vendors/group-c.md)"
    verification_tier = VerificationTier.DOCS_SYNTHETIC
    implementation_state = ImplementationState.IMPLEMENTED
    docs_url = "https://docs.device42.com/"
    read_only = False
    update_semantics = UpdateSemantics.MERGE   # POST add-or-edit
    consistency = ConsistencyModel.UNKNOWN
    pagination_style = "offset"                # limit/offset + total_count
    notes = (
        "form-encoded POST add-or-edit writes; no PATCH",
        "list envelope/total_count/get-by-id shapes are documented "
        "assumptions (api.device42.com reference not fully crawlable)",
    )
    ENTITY_PATHS = {
        "device": "api/1.0/devices/",
        "configurationitem": "api/1.0/devices/",
        "site": "api/1.0/buildings/",
        "ipaddress": "api/1.0/ips/",
        "prefix": "api/1.0/subnets/",
    }
    ID_FIELD = "id"
    DEFAULT_MAPPING = {
        "mapping_version": 1,
        "adapter": "device42",
        "entities": {
            "device": {
                "fields": {
                    "name": "name",
                    "serial_no": "serial",
                    "asset_no": "asset_tag",
                    "notes": "description",
                    "in_service": {"canonical": "status", "read_only": True},
                },
                "extensions_allowlist": ["type", "building", "room", "rack",
                                         "hardware", "os", "service_level",
                                         "uuid"],
            },
            "configurationitem": {
                "fields": {
                    "name": "name",
                    "type": {"canonical": "ci_class", "read_only": True},
                    "notes": "description",
                },
                "extensions_allowlist": ["building", "room", "rack", "uuid",
                                         "serial_no"],
            },
            "site": {
                "fields": {
                    "name": "name",
                    "address": "physical_address",
                    "notes": "description",
                },
                "extensions_allowlist": ["contact_name", "contact_phone"],
            },
            "ipaddress": {
                "fields": {
                    "ipaddress": "address",
                    "label": "dns_name",
                    "notes": "description",
                    "available": {"canonical": "status", "read_only": True},
                },
                "extensions_allowlist": ["device", "device_id", "subnet",
                                         "macaddress"],
            },
            "prefix": {
                "fields": {
                    "network": "prefix",
                    "name": "description",
                },
                "extensions_allowlist": ["mask_bits", "vlan_id", "parent_subnet"],
            },
        },
    }

    def auth_headers(self) -> dict[str, str]:
        token = self.config.resolve_token()
        if token:                      # Bearer; else transport Basic
            return {"Authorization": f"Bearer {token}"}
        return {}

    @staticmethod
    def _clean(payload: dict) -> dict:
        return {k: v for k, v in payload.items() if v not in ("", None)}

    def _from_row(self, entity_type: str, row: dict) -> CanonicalModel:
        return self.from_vendor(entity_type, self._clean(row), self.ID_FIELD)

    def extract_list(self, data: Any) -> tuple[list[dict], int | None, str | None]:
        # Envelope key varies per resource (Devices/Buildings/IPs/...):
        # take the first list-valued member; total from total_count.
        if isinstance(data, list):
            return data, len(data), None
        if isinstance(data, dict):
            total = data.get("total_count", data.get("total"))
            for value in data.values():
                if isinstance(value, list):
                    return value, int(total) if total is not None else None, None
            return [data], 1, None
        return [], 0, None

    def item_path(self, entity_type: str, external_id: str) -> str:
        # Assumption (vendor sample scripts): /api/1.0/devices/id/<id>/
        return f"{self.ENTITY_PATHS[entity_type].rstrip('/')}/id/{external_id}/"

    async def list(self, entity_type: str,
                   filters: dict | None = None) -> ListResult:
        self._guard_entity(entity_type)
        filters = dict(filters or {})
        limit = int(filters.pop("limit", self.config.page_size))
        offset = int(filters.pop("offset", 0))
        items: list[CanonicalModel] = []
        total: int | None = None
        while True:
            data = await self.http.request_json(
                "GET", self.ENTITY_PATHS[entity_type],
                params={**filters, "limit": limit, "offset": offset},
                headers=self.auth_headers())
            rows, total, _ = self.extract_list(data)
            items.extend(self._from_row(entity_type, r) for r in rows)
            offset += len(rows)
            if not rows or len(rows) < limit:
                break
            if total is not None and len(items) >= total:
                break
        complete = total is None or len(items) >= total
        return ListResult(items=items, total_count=total,
                          completeness=Completeness.COMPLETE if complete
                          else Completeness.PARTIAL)

    async def get(self, entity_type: str, external_id: str) -> CanonicalModel:
        self._guard_entity(entity_type)
        data = await self.http.request_json(
            "GET", self.item_path(entity_type, external_id),
            headers=self.auth_headers())
        row = self.extract_one(data)
        # Some resources wrap the object in a one-item envelope.
        if isinstance(row, dict) and self.ID_FIELD not in row:
            rows, _, _ = self.extract_list(row)
            if rows:
                row = rows[0]
        return self._from_row(entity_type, row)

    async def _post_form(self, entity_type: str, form: dict) -> Any:
        return await self.http.request_json(
            "POST", self.ENTITY_PATHS[entity_type],
            data={k: str(v) for k, v in form.items() if v is not None},
            headers=self.auth_headers())

    @staticmethod
    def _write_id(data: Any) -> str | None:
        # Documented-ish response: {"msg": ["device added or updated", 156,
        # "name", true, true], "code": 0}
        if isinstance(data, dict):
            if data.get("code") not in (0, None):
                raise ValidationError(f"device42 write failed: {data.get('msg')}")
            msg = data.get("msg")
            if isinstance(msg, list) and len(msg) > 1 and msg[1] is not None:
                return str(msg[1])
            if data.get("id") is not None:
                return str(data["id"])
        return None

    async def create(self, entity_type: str,
                     entity: CanonicalModel) -> CanonicalModel:
        self._guard_entity(entity_type)
        self._guard_write("create")
        form = self.to_vendor(entity_type, entity)
        if not form:
            raise ValidationError("empty create payload: no fields set")
        new_id = self._write_id(await self._post_form(entity_type, form))
        if new_id:
            try:
                return await self.get(entity_type, new_id)
            except NotFound:
                pass
        out = entity.model_copy(deep=True)
        out.external_id = new_id
        return out

    async def update(self, entity_type: str, external_id: str,
                     patch: CanonicalModel) -> CanonicalModel:
        self._guard_entity(entity_type)
        self._guard_write("update")
        form = self.to_vendor(entity_type, patch, for_update=True)
        if not form:
            raise ValidationError("empty patch: no fields set")
        form["id"] = external_id       # add-or-edit keyed by id
        self._write_id(await self._post_form(entity_type, form))
        return await self.get(entity_type, external_id)

    async def delete(self, entity_type: str, external_id: str, *,
                     confirm: bool = False, dry_run: bool = False):
        self._guard_entity(entity_type)
        if dry_run:
            return {"action": "delete", "entity_type": entity_type,
                    "external_id": str(external_id), "dry_run": True,
                    "endpoint": self.item_path(entity_type, external_id)}
        self._guard_write("delete")
        if not confirm:
            raise ValidationError("delete requires confirm=True (or dry_run=True)")
        await self.http.request("DELETE",
                                self.item_path(entity_type, external_id),
                                headers=self.auth_headers())
        return {"deleted": True, "entity_type": entity_type,
                "external_id": str(external_id)}
