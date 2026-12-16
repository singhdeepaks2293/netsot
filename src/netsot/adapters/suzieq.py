"""SuzieQ adapter. Group D, READ-ONLY (observed network state).

REST server: GET /api/v2/{table}/show (table-verb schema, FastAPI;
official docs suzieq.readthedocs.io / suzieq-enterprise.online rest
server page). Auth: API key in `access_token` header (config.token,
auth_scheme=""). Only the device table is declared: its field names
(hostname, namespace, model, serialNumber, status, vendor, os,
version, address) are documented in the tables-description page.
Other tables' field names were not verified, so they are not declared.
No pagination is documented for show; completeness is therefore
reported UNKNOWN unless the caller filters. Writes refused.
"""
from __future__ import annotations

from typing import Any

from ..capabilities import (ConsistencyModel, ImplementationState,
                            UpdateSemantics, VerificationTier)
from ..errors import NotFound
from ..models import CanonicalModel, Completeness, ListResult
from ._common import VendorAdapter


class SuzieQAdapter(VendorAdapter):
    registry_id = "suzieq"
    product = "SuzieQ"
    transport_name = "rest"
    profiles = ("core",)
    version_range = "docs_synthetic (REST api/v2; see docs/vendors/group-d.md)"
    verification_tier = VerificationTier.DOCS_SYNTHETIC
    implementation_state = ImplementationState.READ_ONLY
    docs_url = "https://suzieq.readthedocs.io/"
    read_only = True
    update_semantics = UpdateSemantics.NONE
    consistency = ConsistencyModel.UNKNOWN
    pagination_style = "none documented"
    notes = (
        "read-only observed state; writes refused",
        "auth: access_token header (config.token, auth_scheme='')",
        "only device table declared (documented fields); get = "
        "device/show?hostname=<id>",
        "no documented pagination: list completeness UNKNOWN",
    )
    ENTITY_PATHS = {"device": "api/v2/device/show"}
    DEFAULT_MAPPING = {
        "mapping_version": 1,
        "adapter": "suzieq",
        "entities": {
            "device": {
                "fields": {
                    "hostname": {"canonical": "name", "read_only": True},
                    "serialNumber": {"canonical": "serial", "read_only": True},
                    "status": {"canonical": "status", "read_only": True},
                },
                "extensions_allowlist": ["namespace", "model", "vendor",
                                         "os", "version", "address",
                                         "pollStatus"],
            },
        },
    }

    def _headers(self) -> dict[str, str]:
        token = self.config.resolve_token()
        return {"access_token": token} if token else {}

    async def health(self) -> dict[str, Any]:
        return {"product": self.registry_id, "version": None,
                "note": "no documented health endpoint used; version undetected",
                "verification_tier": self.verification_tier.value,
                "live_verified": False}

    def _rows(self, data: Any) -> list[dict]:
        if isinstance(data, list):
            return [r for r in data if isinstance(r, dict)]
        if isinstance(data, dict):
            for key in ("data", "results", "items"):
                if isinstance(data.get(key), list):
                    return data[key]
            return [data]
        return []

    async def list(self, entity_type: str, filters: dict | None = None) -> ListResult:
        self._guard_entity(entity_type)
        data = await self.http.request_json(
            "GET", self.ENTITY_PATHS[entity_type], params=dict(filters or {}),
            headers=self._headers())
        items = []
        for row in self._rows(data):
            obj = self.from_vendor(entity_type, row, "hostname")
            items.append(obj)
        return ListResult(items=items, total_count=None,
                          completeness=Completeness.UNKNOWN)

    async def get(self, entity_type: str, external_id: str) -> CanonicalModel:
        self._guard_entity(entity_type)
        result = await self.list(entity_type, {"hostname": external_id})
        for item in result.items:
            if item.external_id == str(external_id) or item.name == external_id:
                return item
        raise NotFound(f"suzieq device {external_id!r} not found")

    async def create(self, entity_type, entity):
        self._guard_write("create")

    async def update(self, entity_type, external_id, patch):
        self._guard_write("update")

    async def delete(self, entity_type, external_id, *, confirm=False,
                     dry_run=False):
        self._guard_write("delete")
