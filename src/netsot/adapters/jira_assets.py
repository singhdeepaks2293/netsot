"""Jira Assets (Atlassian Cloud) adapter. Group D, docs_synthetic.

Official docs (developer.atlassian.com/cloud/assets): workspace-scoped
base https://api.atlassian.com/jsm/assets/workspace/{workspaceId}/v1
(or /ex/jira/{cloudId}/... for OAuth apps) — put it in config.base_url.
POST /object/aql {qlQuery} -> {startAt, maxResults, total, isLast,
values:[{id,label,objectKey,objectType:{id,name},attributes:[
{objectTypeAttributeId, objectAttributeValues:[{value,displayValue}]}]}],
objectTypeAttributes:[...]}; GET /object/{id}; PUT /object/{id};
DELETE /object/{id}; create POST /object/create {objectTypeId,
attributes:[{objectTypeAttributeId, objectAttributeValues:[{value}]}]}.
Auth: Bearer OAuth token (config.token, auth_scheme="Bearer") or Basic
email+API-token (config.username/password). Rate limits documented.
Attributes are schema-specific numeric IDs: reads flatten them by
objectTypeAttributes name into canonical attributes; writes require
config.options['object_type_id'] + options['attribute_ids']
{canonical_or_attribute_name: objectTypeAttributeId} and refuse loudly
without them — no attribute ID is ever guessed.
List AQL: filters['aql'] or options['aql']; default 'objectTypeId > 0'
is NOT assumed — without an AQL the list refuses.
"""
from __future__ import annotations

from typing import Any

from ..capabilities import (ConsistencyModel, ImplementationState,
                            UpdateSemantics, VerificationTier)
from ..errors import NotFound, NotSupported, ValidationError
from ..models import CanonicalModel, Completeness, ListResult
from ._common import VendorAdapter


class JiraAssetsAdapter(VendorAdapter):
    registry_id = "jira.assets"
    product = "Jira Assets"
    transport_name = "rest"
    profiles = ("cmdb",)
    version_range = "docs_synthetic (Assets Cloud v1; group-d.md)"
    verification_tier = VerificationTier.DOCS_SYNTHETIC
    implementation_state = ImplementationState.IMPLEMENTED
    docs_url = "https://developer.atlassian.com/cloud/assets/"
    read_only = False
    update_semantics = UpdateSemantics.PATCH   # PUT with changed attributes
    consistency = ConsistencyModel.UNKNOWN
    pagination_style = "offset"                # startAt/maxResults/total
    notes = (
        "base_url = .../jsm/assets/workspace/{workspaceId}/v1",
        "auth: Bearer OAuth (config.token) or Basic email+API token",
        "list requires AQL (filters['aql'] or options['aql'])",
        "writes require options object_type_id + attribute_ids; "
        "attribute IDs are never guessed",
    )
    ENTITY_PATHS = {"configurationitem": "object"}
    DEFAULT_MAPPING = {
        "mapping_version": 1,
        "adapter": "jira.assets",
        "entities": {
            "configurationitem": {
                "fields": {
                    "label": {"canonical": "name", "read_only": True},
                    "objectType.name": {"canonical": "ci_class",
                                        "read_only": True},
                },
                "extensions_allowlist": ["objectKey", "globalId"],
            },
        },
    }

    def _from(self, row: dict, type_attrs: list | None = None) -> CanonicalModel:
        obj = self.from_vendor("configurationitem", row, "id")
        names = {str(a.get("id")): a.get("name")
                 for a in (type_attrs or []) if isinstance(a, dict)}
        attrs: dict[str, Any] = {}
        for attr in row.get("attributes") or []:
            if not isinstance(attr, dict):
                continue
            key = names.get(str(attr.get("objectTypeAttributeId")),
                            str(attr.get("objectTypeAttributeId")))
            values = [v.get("value") for v in
                      attr.get("objectAttributeValues") or []
                      if isinstance(v, dict)]
            attrs[key] = values[0] if len(values) == 1 else values
        obj.attributes = attrs
        return obj

    async def health(self) -> dict[str, Any]:
        return {"product": self.registry_id, "version": None,
                "note": "no health endpoint used; version undetected",
                "verification_tier": self.verification_tier.value,
                "live_verified": False}

    async def list(self, entity_type: str, filters: dict | None = None) -> ListResult:
        self._guard_entity(entity_type)
        aql = (filters or {}).get("aql") or self.config.options.get("aql")
        if not aql:
            raise NotSupported(
                "jira.assets list requires an AQL query: filters['aql'] "
                "or config.options['aql']")
        max_results = int((filters or {}).get("max_results",
                                              self.config.page_size))
        start_at, items, total = 0, [], None
        while True:
            data = await self.http.request_json(
                "POST", "object/aql",
                params={"startAt": start_at, "maxResults": max_results},
                json={"qlQuery": aql, "includeAttributes": True},
                idempotent=True)
            values = (data or {}).get("values") or []
            total = (data or {}).get("total", total)
            items.extend(self._from(r, (data or {}).get("objectTypeAttributes"))
                         for r in values if isinstance(r, dict))
            start_at += len(values)
            if not values or (total is not None and start_at >= total):
                break
        return ListResult(items=items, total_count=total,
                          completeness=Completeness.COMPLETE
                          if total is None or len(items) >= total
                          else Completeness.PARTIAL)

    async def get(self, entity_type: str, external_id: str) -> CanonicalModel:
        self._guard_entity(entity_type)
        data = await self.http.request_json("GET", f"object/{external_id}")
        if not isinstance(data, dict) or not data:
            raise NotFound(f"jira.assets object {external_id!r} not found")
        return self._from(data)

    def _attribute_payload(self, entity: CanonicalModel) -> list[dict]:
        ids = self.config.options.get("attribute_ids") or {}
        values: dict[str, Any] = {}
        if "name" in entity.model_fields_set and entity.name is not None:
            values["name"] = entity.name
        values.update(entity.attributes or {})
        payload = []
        for key, value in values.items():
            if key not in ids:
                raise ValidationError(
                    f"jira.assets write of {key!r} needs "
                    f"config.options['attribute_ids'][{key!r}] "
                    "(schema-specific objectTypeAttributeId; never guessed)")
            vals = value if isinstance(value, list) else [value]
            payload.append({
                "objectTypeAttributeId": ids[key],
                "objectAttributeValues": [{"value": v} for v in vals]})
        return payload

    async def create(self, entity_type: str, entity: CanonicalModel) -> CanonicalModel:
        self._guard_entity(entity_type)
        self._guard_write("create")
        object_type_id = self.config.options.get("object_type_id")
        if not object_type_id:
            raise ValidationError(
                "jira.assets create requires config.options['object_type_id']")
        data = await self.http.request_json(
            "POST", "object/create",
            json={"objectTypeId": object_type_id,
                  "attributes": self._attribute_payload(entity)})
        if not isinstance(data, dict) or not data.get("id"):
            raise ValidationError("jira.assets create returned no object id")
        return self._from(data)

    async def update(self, entity_type: str, external_id: str,
                     patch: CanonicalModel) -> CanonicalModel:
        self._guard_entity(entity_type)
        self._guard_write("update")
        payload = self._attribute_payload(patch)
        if not payload:
            raise ValidationError("empty patch: no attributes set")
        body: dict[str, Any] = {"attributes": payload}
        if self.config.options.get("object_type_id"):
            body["objectTypeId"] = self.config.options["object_type_id"]
        data = await self.http.request_json(
            "PUT", f"object/{external_id}", json=body)
        if isinstance(data, dict) and data.get("id"):
            return self._from(data)
        return await self.get(entity_type, external_id)

    async def delete(self, entity_type: str, external_id: str, *,
                     confirm: bool = False, dry_run: bool = False):
        self._guard_entity(entity_type)
        if dry_run:
            return {"action": "delete", "entity_type": entity_type,
                    "external_id": str(external_id), "dry_run": True,
                    "endpoint": f"object/{external_id}"}
        self._guard_write("delete")
        if not confirm:
            raise ValidationError("delete requires confirm=True (or dry_run=True)")
        await self.http.request("DELETE", f"object/{external_id}")
        return {"deleted": True, "entity_type": entity_type,
                "external_id": str(external_id)}
