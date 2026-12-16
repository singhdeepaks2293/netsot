"""Lansweeper adapter (Data API, GraphQL). Group C, docs_synthetic,
experimental (matches registry state), READ-ONLY.

Official Lansweeper developer docs crawled 2026-12-16
(developer.lansweeper.com Data API quickstart + "Get data" guide;
docs.lansweeper.com "Get started with the Lansweeper API") confirm:
- single GraphQL endpoint POST https://api.lansweeper.com/api/v2/graphql
  (config.base_url = https://api.lansweeper.com);
- auth: personal access token as "Authorization: Token <pat>", or OAuth
  access token as "Authorization: Bearer <token>";
- authorizedSites { sites { id name } } lists sites the API client can see;
- assets via site(id:).assetResources(assetPagination: {limit, page: FIRST},
  fields: ["assetBasicInfo.name", ...]) { total pagination { limit current
  next page } items } — path-building field selection, max 30 paths,
  cursor pagination (send pagination.next back with page: NEXT);
- item shape {key, assetBasicInfo: {name, description, ...}, url}.

The exact pagination input field name for the cursor and any asset
mutation shapes were not confirmed in the crawled pages, so: cursor is
sent as `cursor:` (flagged assumption in docs/vendors/group-c.md) and the
adapter is read-only — create/update/delete refuse honestly instead of
fabricating GraphQL mutations. config.options["site_id"] is required for
asset entities (no silent pick of the first authorized site).

Entities: device + configurationitem + ipaddress are projections of
assetResources; site = authorizedSites. Normalization: YAML engine only,
over the flattened assetBasicInfo dict.
"""
from __future__ import annotations

import json
import re
from typing import Any

from ..capabilities import (ConsistencyModel, ImplementationState,
                            UpdateSemantics, VerificationTier)
from ..errors import NotFound, NotSupported, ValidationError
from ..models import CanonicalModel, Completeness, ListResult
from ._common import VendorAdapter

GRAPHQL_PATH = "api/v2/graphql"
_SITE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,63}$")

# assetBasicInfo paths requested (documented path-building; <= 30)
ASSET_FIELDS = [
    "assetBasicInfo.name",
    "assetBasicInfo.description",
    "assetBasicInfo.type",
    "assetBasicInfo.subType",
    "assetBasicInfo.typeGroup",
    "assetBasicInfo.ipAddress",
    "assetBasicInfo.mac",
    "assetBasicInfo.fqdn",
    "assetBasicInfo.userDomain",
    "url",
]


class LansweeperAdapter(VendorAdapter):
    registry_id = "lansweeper"
    product = "Lansweeper"
    transport_name = "graphql"
    profiles = ("core", "cmdb")
    version_range = "docs_synthetic (Data API v2 GraphQL; see docs/vendors/group-c.md)"
    verification_tier = VerificationTier.DOCS_SYNTHETIC
    implementation_state = ImplementationState.EXPERIMENTAL
    docs_url = "https://docs.lansweeper.com/"
    read_only = True
    update_semantics = UpdateSemantics.NONE
    consistency = ConsistencyModel.UNKNOWN
    pagination_style = "cursor"        # assetPagination FIRST/NEXT + cursor
    notes = (
        "read-only: asset mutation shapes not confirmed in official docs",
        "config.options['site_id'] required for asset entities",
        "PAT auth 'Authorization: Token <pat>'; OAuth via "
        "config.auth_scheme='Bearer'",
        "pagination cursor input field name is a flagged assumption",
    )
    ENTITY_PATHS = {e: GRAPHQL_PATH
                    for e in ("device", "configurationitem", "ipaddress",
                              "site")}
    DEFAULT_MAPPING = {
        "mapping_version": 1,
        "adapter": "lansweeper",
        "entities": {
            "device": {
                "fields": {
                    "name": "name",
                    "description": "description",
                },
                "extensions_allowlist": ["type", "subType", "typeGroup",
                                         "ipAddress", "mac", "fqdn",
                                         "userDomain"],
            },
            "configurationitem": {
                "fields": {
                    "name": "name",
                    "type": {"canonical": "ci_class", "read_only": True},
                    "description": "description",
                },
                "extensions_allowlist": ["subType", "typeGroup", "ipAddress",
                                         "mac", "fqdn"],
            },
            "ipaddress": {
                "fields": {
                    "ipAddress": {"canonical": "address", "read_only": True},
                    "fqdn": {"canonical": "dns_name", "read_only": True},
                },
                "extensions_allowlist": ["name", "mac", "type"],
            },
            "site": {
                "fields": {"name": "name"},
            },
        },
    }

    # -- GraphQL plumbing -------------------------------------------------------
    def auth_headers(self) -> dict[str, str]:
        token = self.config.resolve_token()
        if not token:
            return {}
        scheme = self.config.auth_scheme
        if scheme not in ("Token", "Bearer"):
            scheme = "Token"           # PAT default per quickstart
        return {"Authorization": f"{scheme} {token}"}

    async def _graphql(self, query: str) -> dict:
        data = await self.http.request_json(
            "POST", GRAPHQL_PATH, json={"query": query},
            headers=self.auth_headers(), idempotent=True) or {}
        if data.get("errors"):
            raise ValidationError(
                f"lansweeper GraphQL errors: {data['errors']}")
        return data.get("data") or {}

    @property
    def _site_id(self) -> str:
        site_id = str(self.config.options.get("site_id") or "")
        if not site_id:
            raise ValidationError(
                "config.options['site_id'] is required for Lansweeper asset "
                "entities (see authorizedSites); refusing to guess a site")
        if not _SITE_ID_RE.match(site_id):
            raise ValidationError(f"invalid Lansweeper site_id {site_id!r}")
        return site_id

    async def health(self) -> dict[str, Any]:
        data = await self._graphql(
            "{ authorizedSites { sites { id name } } }")
        sites = (data.get("authorizedSites") or {}).get("sites") or []
        return {"product": self.registry_id, "version": None,
                "authorized_sites": [s.get("id") for s in sites],
                "verification_tier": self.verification_tier.value,
                "live_verified": False}

    # -- reads ---------------------------------------------------------------------
    def _from_asset(self, entity_type: str, item: dict) -> CanonicalModel:
        basic = dict(item.get("assetBasicInfo") or {})
        basic = {k: v for k, v in basic.items() if v not in ("", None)}
        obj = self.from_vendor(entity_type, basic, "key")
        obj.external_id = str(item["key"]) if item.get("key") else None
        if item.get("url"):
            obj.extensions = {**obj.extensions, "lansweeper.url": item["url"]}
        return obj

    async def _list_assets(self, entity_type: str,
                           limit: int) -> ListResult:
        site_id = self._site_id
        fields = ", ".join(json.dumps(f) for f in ASSET_FIELDS)
        items: list[CanonicalModel] = []
        total: int | None = None
        page, cursor = "FIRST", None
        while True:
            pagination = f"{{ limit: {int(limit)}, page: {page}"
            if cursor:
                pagination += f", cursor: {json.dumps(cursor)}"
            pagination += " }"
            query = (
                "query getAssetResources { "
                f'site(id: {json.dumps(site_id)}) {{ '
                f"assetResources(assetPagination: {pagination}, "
                f"fields: [{fields}]) {{ total "
                "pagination { limit current next page } items } } }")
            data = await self._graphql(query)
            block = ((data.get("site") or {}).get("assetResources") or {})
            if block.get("total") is not None:
                total = int(block["total"])
            rows = block.get("items") or []
            for row in rows:
                if entity_type == "ipaddress" and not (
                        (row.get("assetBasicInfo") or {}).get("ipAddress")):
                    continue           # projection: only assets with an IP
                items.append(self._from_asset(entity_type, row))
            nxt = (block.get("pagination") or {}).get("next")
            if not rows or not nxt or nxt == cursor:
                break
            if total is not None and len(items) >= total:
                break
            page, cursor = "NEXT", nxt
        complete = total is None or len(items) >= total \
            or entity_type == "ipaddress"   # projection count != asset total
        return ListResult(items=items,
                          total_count=total if entity_type != "ipaddress"
                          else None,
                          completeness=Completeness.COMPLETE if complete
                          else Completeness.PARTIAL)

    async def _list_sites(self) -> ListResult:
        data = await self._graphql(
            "{ authorizedSites { sites { id name } } }")
        sites = (data.get("authorizedSites") or {}).get("sites") or []
        items = []
        for site in sites:
            obj = self.from_vendor("site", {"name": site.get("name")}, "id")
            obj.external_id = str(site["id"]) if site.get("id") else None
            items.append(obj)
        return ListResult(items=items, total_count=len(items),
                          completeness=Completeness.COMPLETE)

    async def list(self, entity_type: str,
                   filters: dict | None = None) -> ListResult:
        self._guard_entity(entity_type)
        if entity_type == "site":
            return await self._list_sites()
        limit = int((filters or {}).get("limit", self.config.page_size))
        return await self._list_assets(entity_type, limit)

    async def get(self, entity_type: str, external_id: str) -> CanonicalModel:
        self._guard_entity(entity_type)
        result = await self.list(entity_type)
        for item in result.items:
            if item.external_id == str(external_id):
                return item
        raise NotFound(f"lansweeper: {entity_type} {external_id} not found")

    # -- writes: refused (read-only) ------------------------------------------------
    async def create(self, entity_type: str, entity: CanonicalModel):
        self._guard_entity(entity_type)
        self._guard_write("create")    # raises: read-only
        raise NotSupported("lansweeper adapter is read-only")

    async def update(self, entity_type: str, external_id: str,
                     patch: CanonicalModel):
        self._guard_entity(entity_type)
        self._guard_write("update")
        raise NotSupported("lansweeper adapter is read-only")

    async def delete(self, entity_type: str, external_id: str, *,
                     confirm: bool = False, dry_run: bool = False):
        self._guard_entity(entity_type)
        self._guard_write("delete")
        raise NotSupported("lansweeper adapter is read-only")
