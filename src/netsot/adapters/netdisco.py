"""Netdisco adapter. Group D, READ-ONLY (discovered state).

Official wiki (github.com/netdisco/netdisco/wiki/API): API since 2.45,
read-only data/search/reports; POST /login (Basic) returns an API key
(valid api_token_lifetime, default 1h; permanent tokens optional),
then Authorization: <key> (optionally "Apikey <key>") on
/api/v1/... endpoints. This adapter takes a pre-obtained key as
config.token (auth_scheme="") and does not perform the login flow.
Declared: device search (GET /api/v1/search/device, list of matches
with ip primary key) and device object (GET /api/v1/object/device/{ip}).
Field names beyond ip/dns are not documented on the wiki (structures
wrap DB rows; per-instance /swagger.json is authoritative), so only
dns->name is mapped and the rest rides in extensions. Writes refused
(queue/ARP/MAC submission endpoints are out of scope by design).
"""
from __future__ import annotations

from typing import Any

from ..capabilities import (ConsistencyModel, ImplementationState,
                            UpdateSemantics, VerificationTier)
from ..models import CanonicalModel, Completeness, ListResult
from ._common import VendorAdapter


class NetdiscoAdapter(VendorAdapter):
    registry_id = "netdisco"
    product = "Netdisco"
    transport_name = "rest"
    profiles = ("core",)
    version_range = "docs_synthetic (API since 2.45, /api/v1; group-d.md)"
    verification_tier = VerificationTier.DOCS_SYNTHETIC
    implementation_state = ImplementationState.READ_ONLY
    docs_url = "https://github.com/netdisco/netdisco/wiki/API"
    read_only = True
    update_semantics = UpdateSemantics.NONE
    consistency = ConsistencyModel.UNKNOWN
    pagination_style = "none documented for search"
    notes = (
        "read-only discovered state; writes/queue jobs refused",
        "auth: Authorization: Apikey <key> (config.token, auth_scheme=''); "
        "key from POST /login or netdisco-do getapikey, not fetched here",
        "only device declared; fields beyond ip/dns undocumented on wiki "
        "(per-instance swagger.json authoritative) -> extensions",
    )
    ENTITY_PATHS = {"device": "api/v1/search/device"}
    DEFAULT_MAPPING = {
        "mapping_version": 1,
        "adapter": "netdisco",
        "entities": {
            "device": {
                "fields": {
                    "dns": {"canonical": "name", "read_only": True},
                },
                "extensions_allowlist": ["ip", "name", "location", "vendor",
                                         "model", "serial", "os"],
            },
        },
    }

    def _headers(self) -> dict[str, str]:
        token = self.config.resolve_token()
        return {"Authorization": f"Apikey {token}"} if token else {}

    async def health(self) -> dict[str, Any]:
        return {"product": self.registry_id, "version": None,
                "note": "no health endpoint used; version undetected",
                "verification_tier": self.verification_tier.value,
                "live_verified": False}

    async def list(self, entity_type: str, filters: dict | None = None) -> ListResult:
        self._guard_entity(entity_type)
        data = await self.http.request_json(
            "GET", self.ENTITY_PATHS[entity_type], params=dict(filters or {}),
            headers=self._headers())
        rows = data if isinstance(data, list) else []
        items = [self.from_vendor(entity_type, r, "ip") for r in rows
                 if isinstance(r, dict)]
        return ListResult(items=items, total_count=len(items),
                          completeness=Completeness.UNKNOWN)

    async def get(self, entity_type: str, external_id: str) -> CanonicalModel:
        self._guard_entity(entity_type)
        data = await self.http.request_json(
            "GET", f"api/v1/object/device/{external_id}",
            headers=self._headers())
        return self.from_vendor(entity_type, data, "ip")

    async def create(self, entity_type, entity):
        self._guard_write("create")

    async def update(self, entity_type, external_id, patch):
        self._guard_write("update")

    async def delete(self, entity_type, external_id, *, confirm=False,
                     dry_run=False):
        self._guard_write("delete")
