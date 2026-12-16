"""Shared vendor-adapter base classes (composition, Plan v2.2).

Hand-coded per vendor: transport/auth/pagination/operations.
YAML engine: normalization only (field/enum/transform/ref/custom-field
translation). Vendor classes declare ENTITY_PATHS + DEFAULT_MAPPING (dict
form of the YAML DSL, validated by the same loader) and override hooks
where their API differs. User YAML (config.mapping_yaml) replaces the
default mapping atomically after full validation + reverse proof.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from ..adapter import BaseAdapter
from ..capabilities import (BulkSemantics, Capabilities, ConsistencyModel,
                            ImplementationState, PaginationSemantics,
                            UpdateSemantics, VerificationTier)
from ..errors import NetsotError, NotSupported, ValidationError
from ..mapping import MappingEngine, MappingSet, load_mapping_dict, load_mapping_yaml
from ..models import ENTITY_MODELS, CanonicalModel, Completeness, ListResult, Provenance


class VendorAdapter(BaseAdapter):
    registry_id: str = ""
    product: str = ""
    transport_name: str = "rest"
    profiles: tuple[str, ...] = ()
    version_range: str = "docs_synthetic (see docs/vendors.md)"
    verification_tier: VerificationTier = VerificationTier.DOCS_SYNTHETIC
    implementation_state: ImplementationState = ImplementationState.IMPLEMENTED
    docs_url: str | None = None
    read_only: bool = False
    update_semantics: UpdateSemantics = UpdateSemantics.PATCH
    consistency: ConsistencyModel = ConsistencyModel.UNKNOWN
    pagination_style: str = "offset"
    notes: tuple[str, ...] = ()
    ENTITY_PATHS: dict[str, str] = {}
    DEFAULT_MAPPING: dict | None = None
    # NetBox Phase-0 exemption is NOT inherited: new docs_synthetic adapters
    # are read-only by default (writes need allow_unverified_writes=True).
    write_gate: bool = True

    def __init__(self, config, *, transport=None, mapping: MappingSet | None = None):
        super().__init__(config, transport=transport)
        self._detected_version: str | None = None
        if mapping is None and config.mapping_yaml:
            mapping = load_mapping_yaml(config.mapping_yaml,
                                        expect_adapter=self.registry_id)
        if mapping is None and self.DEFAULT_MAPPING:
            mapping = load_mapping_dict(self.DEFAULT_MAPPING,
                                        source=f"<{self.registry_id} default>",
                                        expect_adapter=self.registry_id)
        self.mapping = mapping
        self.engine = MappingEngine(mapping) if mapping else None

    # -- honesty gates ----------------------------------------------------
    def _guard_write(self, operation: str):
        if self.read_only or self.implementation_state == ImplementationState.READ_ONLY:
            raise NotSupported(f"{self.registry_id} is read-only; {operation} refused")
        if self.implementation_state == ImplementationState.SCAFFOLD:
            raise NotSupported(
                f"{self.registry_id} is a docs-insufficient scaffold; "
                f"{operation} not implemented (no fabricated capabilities)")
        if self.write_gate and self.verification_tier in (
                VerificationTier.DOCS_SYNTHETIC, VerificationTier.NONE) \
                and not self.config.allow_unverified_writes:
            raise NotSupported(
                f"{self.registry_id} verification tier is "
                f"{self.verification_tier.value}: writes are read-only by "
                "default; set config.allow_unverified_writes=True to opt in "
                "(sync push/mirror remains barred)")

    def _guard_entity(self, entity_type: str):
        if entity_type not in self.ENTITY_PATHS:
            raise NotSupported(
                f"{self.registry_id} does not support entity {entity_type!r} "
                f"(supported: {sorted(self.ENTITY_PATHS)})")

    def operations_map(self) -> dict[str, list[str]]:
        if self.implementation_state == ImplementationState.SCAFFOLD:
            return {}
        ops = ["get", "list", "search"]
        if not self.read_only:
            ops += ["create", "update", "delete"]
        return {e: list(ops) for e in self.ENTITY_PATHS}

    def capabilities(self) -> Capabilities:
        return Capabilities(
            transport=self.transport_name, product=self.product,
            version_range=self.version_range,
            detected_version=self._detected_version,
            read=self.implementation_state != ImplementationState.SCAFFOLD,
            write=not self.read_only
                  and self.implementation_state != ImplementationState.SCAFFOLD,
            read_only=self.read_only, profiles=list(self.profiles),
            operations=self.operations_map(),
            update_semantics=self.update_semantics if not self.read_only
                             else UpdateSemantics.NONE,
            pagination=PaginationSemantics(style=self.pagination_style),
            bulk=BulkSemantics(supported=False,
                               note="bulk not declared for this adapter"),
            consistency=self.consistency,
            live_verified=self.verification_tier == VerificationTier.LIVE,
            registry_id=self.registry_id,
            implementation_state=self.implementation_state,
            verification_tier=self.verification_tier,
            docs_url=self.docs_url,
            notes=list(self.notes) + [
                f"verification tier: {self.verification_tier.value} "
                "(mock-contract from official docs; not live)"
                if self.verification_tier == VerificationTier.DOCS_SYNTHETIC
                else f"verification tier: {self.verification_tier.value}"])

    # -- normalization helpers ---------------------------------------------
    def finish_model(self, entity_type: str, norm: dict,
                     external_id: Any) -> CanonicalModel:
        obj = ENTITY_MODELS[entity_type](**norm["kwargs"])
        obj.external_id = str(external_id) if external_id is not None else None
        obj.extensions = norm.get("extensions", {})
        obj.provenance = Provenance(
            source_instance_id=self.config.instance_id,
            observed_at=datetime.now(timezone.utc),
            field_origins=norm.get("origins", {}))
        return obj

    def from_vendor(self, entity_type: str, payload: dict,
                    id_field: str = "id") -> CanonicalModel:
        if self.engine is None:
            raise NotSupported(f"{self.registry_id}: no mapping configured")
        norm = self.engine.normalize(entity_type, payload,
                                     instance_id=self.config.instance_id)
        return self.finish_model(entity_type, norm, payload.get(id_field))

    def to_vendor(self, entity_type: str, entity: CanonicalModel, *,
                  for_update: bool = False,
                  existing_payload: dict | None = None) -> dict:
        if self.engine is None:
            raise NotSupported(f"{self.registry_id}: no mapping configured")
        return self.engine.denormalize(
            entity_type, entity, for_update=for_update,
            existing_payload=existing_payload)


class ScaffoldAdapter(VendorAdapter):
    """Docs-insufficient scaffold: registered, honest, no fabricated ops."""
    implementation_state = ImplementationState.SCAFFOLD
    verification_tier = VerificationTier.NONE
    read_only = True
    scaffold_reason = "official API documentation insufficient/paywalled"

    async def health(self):
        raise NotSupported(f"{self.registry_id} scaffold: {self.scaffold_reason}")

    async def get(self, entity_type, external_id):
        raise NotSupported(f"{self.registry_id} scaffold: {self.scaffold_reason}")

    async def list(self, entity_type, filters=None):
        raise NotSupported(f"{self.registry_id} scaffold: {self.scaffold_reason}")

    async def create(self, entity_type, entity):
        raise NotSupported(f"{self.registry_id} scaffold: {self.scaffold_reason}")

    async def update(self, entity_type, external_id, patch):
        raise NotSupported(f"{self.registry_id} scaffold: {self.scaffold_reason}")

    async def delete(self, entity_type, external_id, *, confirm=False, dry_run=False):
        raise NotSupported(f"{self.registry_id} scaffold: {self.scaffold_reason}")


class RestCollectionAdapter(VendorAdapter):
    """REST collection CRUD. Vendor class sets ENTITY_PATHS/DEFAULT_MAPPING
    and overrides hooks (auth_headers, extract_list, item_path, verbs)
    where its API differs. Normalization via YAML engine only."""
    ID_FIELD = "id"
    HEALTH_PATH: str | None = None
    LIST_KEYS = ("results", "data", "items", "objects")
    CREATE_STATUS_OK = (200, 201)

    def auth_headers(self) -> dict[str, str]:
        return {}          # transport attaches config token/basic by default

    def item_path(self, entity_type: str, external_id: str) -> str:
        return f"{self.ENTITY_PATHS[entity_type].rstrip('/')}/{external_id}"

    def extract_list(self, data: Any) -> tuple[list[dict], int | None, str | None]:
        if isinstance(data, list):
            return data, len(data), None
        if isinstance(data, dict):
            for key in self.LIST_KEYS:
                if isinstance(data.get(key), list):
                    total = data.get("count", data.get("total"))
                    return data[key], total, data.get("next")
            return [data], 1, None
        return [], 0, None

    def extract_one(self, data: Any) -> dict:
        if isinstance(data, dict):
            for key in ("data", "result", "object"):
                if isinstance(data.get(key), dict):
                    return data[key]
            return data
        raise ValidationError(f"{self.registry_id}: unexpected response shape")

    async def health(self) -> dict[str, Any]:
        if self.HEALTH_PATH:
            data = await self.http.request_json(
                "GET", self.HEALTH_PATH, headers=self.auth_headers())
            version = None
            if isinstance(data, dict):
                version = data.get("version") or data.get("api_version")
            self._detected_version = str(version) if version else None
            return {"product": self.registry_id, "version": self._detected_version,
                    "verification_tier": self.verification_tier.value,
                    "live_verified": self.verification_tier == VerificationTier.LIVE}
        return {"product": self.registry_id, "version": None,
                "note": "no documented health endpoint; version undetected",
                "verification_tier": self.verification_tier.value,
                "live_verified": False}

    async def get(self, entity_type: str, external_id: str) -> CanonicalModel:
        self._guard_entity(entity_type)
        data = await self.http.request_json(
            "GET", self.item_path(entity_type, external_id),
            headers=self.auth_headers())
        return self.from_vendor(entity_type, self.extract_one(data), self.ID_FIELD)

    async def list(self, entity_type: str, filters: dict | None = None) -> ListResult:
        self._guard_entity(entity_type)
        params = dict(filters or {})
        url: str | None = self.ENTITY_PATHS[entity_type]
        items: list[CanonicalModel] = []
        total: int | None = None
        first = True
        while url:
            try:
                data = await self.http.request_json(
                    "GET", url, params=params if first else None,
                    headers=self.auth_headers())
            except NetsotError as e:
                if first or type(e).__name__ in (
                        "OriginViolation", "AuthError", "PermissionDenied"):
                    raise
                return ListResult(items=items, completeness=Completeness.PARTIAL,
                                  total_count=total)
            first = False
            rows, total, url = self.extract_list(data)
            items.extend(self.from_vendor(entity_type, r, self.ID_FIELD)
                         for r in rows)
            if url is None and total is not None and len(items) < total:
                # offset-style continuation when vendor gives count but no next
                params = {**params, "offset": len(items),
                          "limit": params.get("limit", self.config.page_size)}
                url = self.ENTITY_PATHS[entity_type]
                first = True
                if not rows:
                    break
        complete = total is None or len(items) >= total
        return ListResult(items=items, total_count=total,
                          completeness=Completeness.COMPLETE if complete
                          else Completeness.PARTIAL)

    async def create(self, entity_type: str, entity: CanonicalModel) -> CanonicalModel:
        self._guard_entity(entity_type)
        self._guard_write("create")
        data = await self.http.request_json(
            "POST", self.ENTITY_PATHS[entity_type],
            json=self.to_vendor(entity_type, entity),
            headers=self.auth_headers())
        return self.from_vendor(entity_type, self.extract_one(data), self.ID_FIELD)

    async def update(self, entity_type: str, external_id: str,
                     patch: CanonicalModel) -> CanonicalModel:
        self._guard_entity(entity_type)
        self._guard_write("update")
        existing = None
        emap = self.mapping.entity(entity_type) if self.mapping else None
        if emap and emap.dict_merge == "replace_dict" and patch.custom_fields:
            raw = await self.http.request_json(
                "GET", self.item_path(entity_type, external_id),
                headers=self.auth_headers())
            existing = self.extract_one(raw)   # dict-PATCH wipe preservation
        payload = self.to_vendor(entity_type, patch, for_update=True,
                                 existing_payload=existing)
        if not payload:
            raise ValidationError("empty patch: no fields set")
        method = "PATCH" if self.update_semantics == UpdateSemantics.PATCH else "PUT"
        data = await self.http.request_json(
            method, self.item_path(entity_type, external_id), json=payload,
            headers=self.auth_headers())
        if data is None:                        # 204: read-after-write
            return await self.get(entity_type, external_id)
        return self.from_vendor(entity_type, self.extract_one(data), self.ID_FIELD)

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
        await self.http.request("DELETE", self.item_path(entity_type, external_id),
                                headers=self.auth_headers())
        return {"deleted": True, "entity_type": entity_type,
                "external_id": str(external_id)}
