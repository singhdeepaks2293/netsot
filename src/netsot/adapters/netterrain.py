"""netTerrain adapter. Group D, docs_synthetic, EXPERIMENTAL.

Official Graphical Networks REST series (2022): base /wapi/v1,
collections {page, per_page, offset, total_pages, items_count,
total_items, _links, _items:[{href,...}], href}, expand=self to inline
resources, name filtering; nodes {name, parent_diagram, node_type,
href}; POST creates (201), PUT updates with href in body to the
collection URL, DELETE on the item href. Auth: Bearer token from
POST /wapi/v1/token (config.token, auth_scheme="Bearer"); Basic is
documented for GET only and writes with Basic are declined upstream.
Full API guide is customer/Swagger-only, so only nodes/vendors are
declared and node_type/parent_diagram ride in extensions: EXPERIMENTAL.
"""
from __future__ import annotations

from typing import Any

from ..capabilities import (ConsistencyModel, ImplementationState,
                            UpdateSemantics, VerificationTier)
from ..errors import NotFound, ValidationError
from ..models import CanonicalModel, Completeness, ListResult
from ._common import VendorAdapter


class NetTerrainAdapter(VendorAdapter):
    registry_id = "netterrain"
    product = "netTerrain"
    transport_name = "rest"
    profiles = ("core", "dcim")
    version_range = "docs_synthetic (wapi/v1; see docs/vendors/group-d.md)"
    verification_tier = VerificationTier.DOCS_SYNTHETIC
    implementation_state = ImplementationState.EXPERIMENTAL
    docs_url = "https://www.graphicalnetworks.com/"
    read_only = False
    update_semantics = UpdateSemantics.REPLACE  # PUT href+fields to collection
    consistency = ConsistencyModel.UNKNOWN
    pagination_style = "page"                   # page/per_page/offset
    notes = (
        "auth: Bearer token (config.token); Basic documented GET-only",
        "only nodes/vendors declared (full guide is customer Swagger)",
        "update is PUT to collection with href in body (official series)",
        "external_id is the trailing segment of the resource href",
    )
    ENTITY_PATHS = {"device": "wapi/v1/nodes",
                    "manufacturer": "wapi/v1/vendors"}
    DEFAULT_MAPPING = {
        "mapping_version": 1,
        "adapter": "netterrain",
        "entities": {
            "device": {
                "fields": {"name": "name"},
                "extensions_allowlist": ["href", "node_type", "parent_diagram"],
            },
            "manufacturer": {
                "fields": {"name": "name"},
                "extensions_allowlist": ["href"],
            },
        },
    }

    def _from(self, entity_type: str, row: dict) -> CanonicalModel:
        row = dict(row)
        href = str(row.get("href") or "")
        if href and "id" not in row:
            row["id"] = href.rstrip("/").rsplit("/", 1)[-1]
        return self.from_vendor(entity_type, row, "id")

    async def health(self) -> dict[str, Any]:
        return {"product": self.registry_id, "version": None,
                "note": "no health endpoint used; version undetected",
                "verification_tier": self.verification_tier.value,
                "live_verified": False}

    async def list(self, entity_type: str, filters: dict | None = None) -> ListResult:
        self._guard_entity(entity_type)
        params = dict(filters or {})
        per_page = int(params.pop("per_page", self.config.page_size))
        page = int(params.pop("page", 1))
        items, total = [], None
        while True:
            data = await self.http.request_json(
                "GET", self.ENTITY_PATHS[entity_type],
                params={**params, "expand": "self", "page": page,
                        "per_page": per_page})
            rows = (data or {}).get("_items") or []
            total = (data or {}).get("total_items", total)
            items.extend(self._from(entity_type, r) for r in rows
                         if isinstance(r, dict) and r.get("name") is not None)
            if not rows or (total is not None and len(items) >= total) \
                    or len(rows) < per_page:
                break
            page += 1
        return ListResult(items=items, total_count=total,
                          completeness=Completeness.COMPLETE
                          if total is None or len(items) >= total
                          else Completeness.PARTIAL)

    async def get(self, entity_type: str, external_id: str) -> CanonicalModel:
        self._guard_entity(entity_type)
        data = await self.http.request_json(
            "GET", f"{self.ENTITY_PATHS[entity_type]}/{external_id}")
        if not isinstance(data, dict) or not data:
            raise NotFound(f"netterrain {entity_type} {external_id!r} not found")
        return self._from(entity_type, data)

    async def create(self, entity_type: str, entity: CanonicalModel) -> CanonicalModel:
        self._guard_entity(entity_type)
        self._guard_write("create")
        body = self.to_vendor(entity_type, entity)
        # node creation requires parent_diagram + node_type hrefs upstream;
        # pass through operator-supplied options, never invent them.
        for key in ("parent_diagram", "node_type"):
            if key in self.config.options:
                body[key] = self.config.options[key]
        data = await self.http.request_json(
            "POST", self.ENTITY_PATHS[entity_type], json=body)
        return self._from(entity_type, data or {})

    async def update(self, entity_type: str, external_id: str,
                     patch: CanonicalModel) -> CanonicalModel:
        self._guard_entity(entity_type)
        self._guard_write("update")
        body = self.to_vendor(entity_type, patch, for_update=True)
        if not body:
            raise ValidationError("empty patch: no fields set")
        base = self.config.base_url.rstrip("/")
        body["href"] = f"{base}/{self.ENTITY_PATHS[entity_type]}/{external_id}"
        for key in ("parent_diagram", "node_type"):
            if key in self.config.options:
                body[key] = self.config.options[key]
        data = await self.http.request_json(
            "PUT", self.ENTITY_PATHS[entity_type], json=body)
        if isinstance(data, dict) and data:
            return self._from(entity_type, data)
        return await self.get(entity_type, external_id)

    async def delete(self, entity_type: str, external_id: str, *,
                     confirm: bool = False, dry_run: bool = False):
        self._guard_entity(entity_type)
        if dry_run:
            return {"action": "delete", "entity_type": entity_type,
                    "external_id": str(external_id), "dry_run": True,
                    "endpoint": f"{self.ENTITY_PATHS[entity_type]}/{external_id}"}
        self._guard_write("delete")
        if not confirm:
            raise ValidationError("delete requires confirm=True (or dry_run=True)")
        await self.http.request(
            "DELETE", f"{self.ENTITY_PATHS[entity_type]}/{external_id}")
        return {"deleted": True, "entity_type": entity_type,
                "external_id": str(external_id)}
