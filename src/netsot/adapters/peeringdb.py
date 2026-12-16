"""PeeringDB adapter. Group D, READ-ONLY.

Public REST API: GET /api/{net,fac,org} and /api/{obj}/{id}, envelope
{"data": [...], "meta": {}}, limit/skip pagination, depth expansion.
Guest reads need no auth; optional API key as Authorization: Api-Key.
Writes exist upstream for record owners but are refused here by design.

Verification: ONE live anonymous request on 2026-12-16,
GET https://www.peeringdb.com/api/net?limit=1 -> HTTP 200, data[0]
with id/org_id/name/asn/status fields (evidence in group-d.md).
Per-operation tier: list/get = live; everything else docs_synthetic
and read-only refused. No other live claim is made.
"""
from __future__ import annotations

from typing import Any

from ..capabilities import (Capabilities, ConsistencyModel,
                            ImplementationState, UpdateSemantics,
                            VerificationTier)
from ..errors import ValidationError
from ..models import Completeness, ListResult
from ._common import RestCollectionAdapter


class PeeringDbAdapter(RestCollectionAdapter):
    registry_id = "peeringdb"
    product = "PeeringDB"
    transport_name = "rest"
    profiles = ("core",)
    version_range = "public API (live list verified 2026-12-16; group-d.md)"
    verification_tier = VerificationTier.DOCS_SYNTHETIC
    implementation_state = ImplementationState.READ_ONLY
    docs_url = "https://www.peeringdb.com/apidocs/"
    read_only = True
    update_semantics = UpdateSemantics.NONE
    consistency = ConsistencyModel.UNKNOWN
    pagination_style = "offset"          # limit/skip
    notes = (
        "read-only by design; upstream writes refused",
        "guest reads unauthenticated; optional Authorization: Api-Key "
        "(config.token, auth_scheme='')",
        "live evidence: single GET /api/net?limit=1 on 2026-12-16 -> "
        "200 {data:[{id,org_id,name,asn,status,...}],meta:{}}; "
        "list/get tier=live, no other operation live-verified",
        "base_url should be https://www.peeringdb.com (paths add api/)",
    )
    ENTITY_PATHS = {
        "provider": "api/net",
        "site": "api/fac",
        "tenant": "api/org",
    }
    DEFAULT_MAPPING = {
        "mapping_version": 1,
        "adapter": "peeringdb",
        "entities": {
            "provider": {
                "fields": {
                    "name": {"canonical": "name", "read_only": True},
                    "asn": {"canonical": "asn", "read_only": True},
                },
                "extensions_allowlist": ["status", "website", "org_id",
                                         "policy_general", "info_type"],
            },
            "site": {
                "fields": {
                    "name": {"canonical": "name", "read_only": True},
                    "address1": {"canonical": "physical_address",
                                 "read_only": True},
                },
                "extensions_allowlist": ["status", "city", "country",
                                         "org_id", "latitude", "longitude"],
            },
            "tenant": {
                "fields": {"name": {"canonical": "name", "read_only": True}},
                "extensions_allowlist": ["status", "website"],
            },
        },
    }

    def auth_headers(self) -> dict[str, str]:
        token = self.config.resolve_token()
        return {"Authorization": f"Api-Key {token}"} if token else {}

    def capabilities(self) -> Capabilities:
        caps = super().capabilities()
        caps.verification = {"list": VerificationTier.LIVE,
                             "get": VerificationTier.LIVE}
        return caps

    def extract_one(self, data: Any) -> dict:
        if isinstance(data, dict) and isinstance(data.get("data"), list):
            if not data["data"]:
                raise ValidationError("peeringdb: empty data[] for single get")
            return data["data"][0]
        return super().extract_one(data)

    async def list(self, entity_type: str, filters: dict | None = None) -> ListResult:
        self._guard_entity(entity_type)
        params = dict(filters or {})
        limit = int(params.pop("limit", self.config.page_size))
        skip = int(params.pop("skip", 0))
        items = []
        while True:
            data = await self.http.request_json(
                "GET", self.ENTITY_PATHS[entity_type],
                params={**params, "limit": limit, "skip": skip},
                headers=self.auth_headers())
            rows, _total, _next = self.extract_list(data)
            items.extend(self.from_vendor(entity_type, r, self.ID_FIELD)
                         for r in rows)
            if len(rows) < limit:
                break
            skip += len(rows)
        return ListResult(items=items, total_count=len(items),
                          completeness=Completeness.COMPLETE)
