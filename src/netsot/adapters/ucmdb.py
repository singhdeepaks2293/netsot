"""OpenText UCMDB adapter. Group D, docs_synthetic, EXPERIMENTAL.

Official docs (docs.microfocus.com UCMDB REST API): base .../rest-api
(classic) or .../ucmdb-server/rest-api (containerized) — put that prefix
in config.base_url. POST /authenticate returns a JWT; subsequent calls
send Authorization: Bearer <token>. CI shape {ucmdbId, type,
properties:{...}}; POST /dataModel inserts topology {cis, relations}
and returns addedCis; GET/PUT/DELETE /dataModel/ci/{id} (PUT: only the
properties to update; type/id immutable); POST /topology executes a
saved TQL by name with ?chunkSize=, chunked results via
GET /topology/result/{token}/{chunk}. Access to SDK permission needed.
AuthenticationDetails field names and the authenticate response shape
are not spelled out in the crawled reference -> documented assumptions
(group-d.md), hence EXPERIMENTAL. config.token, if set, is used as a
pre-obtained Bearer token and skips /authenticate.
List requires config.options['tql_name'] (saved TQL) — there is no
documented list-all-CIs endpoint, and none is fabricated.
"""
from __future__ import annotations

from typing import Any

from ..capabilities import (ConsistencyModel, ImplementationState,
                            UpdateSemantics, VerificationTier)
from ..errors import NotFound, NotSupported, ValidationError
from ..models import (CanonicalModel, Completeness, ConfigurationItem,
                      ListResult)
from ._common import VendorAdapter


class UcmdbAdapter(VendorAdapter):
    registry_id = "opentext.ucmdb"
    product = "OpenText UCMDB"
    transport_name = "rest"
    profiles = ("cmdb",)
    version_range = "docs_synthetic (UCMDB REST; see docs/vendors/group-d.md)"
    verification_tier = VerificationTier.DOCS_SYNTHETIC
    implementation_state = ImplementationState.EXPERIMENTAL
    docs_url = "https://www.microfocus.com/documentation/ucmdb/"
    read_only = False
    update_semantics = UpdateSemantics.PATCH   # PUT with subset of properties
    consistency = ConsistencyModel.UNKNOWN
    pagination_style = "chunked"               # topology chunkSize/result
    notes = (
        "base_url must include /rest-api (classic) or "
        "/ucmdb-server/rest-api (containerized)",
        "JWT from POST /authenticate (username/password) or pre-obtained "
        "config.token as Bearer; auth payload/response shapes assumed",
        "list needs options['tql_name'] (saved TQL); no list-all endpoint",
        "CI properties beyond name ride in canonical attributes",
    )
    ENTITY_PATHS = {"configurationitem": "dataModel/ci"}
    DEFAULT_MAPPING = {
        "mapping_version": 1,
        "adapter": "opentext.ucmdb",
        "entities": {
            "configurationitem": {
                "fields": {
                    "type": "ci_class",
                    "properties.name": "name",
                },
            },
        },
    }

    def __init__(self, config, *, transport=None, mapping=None):
        super().__init__(config, transport=transport, mapping=mapping)
        self._jwt: str | None = None

    async def _headers(self) -> dict[str, str]:
        token = self.config.resolve_token()
        if token:
            return {"Authorization": f"Bearer {token}"}
        if self._jwt is None:
            if not (self.config.username and self.config.password):
                raise ValidationError(
                    "ucmdb needs config.token (Bearer) or username/password "
                    "for POST /authenticate")
            body: dict[str, Any] = {"username": self.config.username,
                                    "password": self.config.password}
            if "client_context" in self.config.options:
                body["clientContext"] = self.config.options["client_context"]
            data = await self.http.request_json("POST", "authenticate",
                                                json=body)
            if isinstance(data, str):
                self._jwt = data
            elif isinstance(data, dict):
                self._jwt = data.get("token") or data.get("access_token")
            if not self._jwt:
                raise ValidationError(
                    "ucmdb /authenticate response had no token "
                    "(shape is a documented assumption; group-d.md)")
            # Transport attaches HTTP Basic whenever username/password are
            # set, and httpx lets it override the Bearer header. Clear the
            # Basic pair now that the JWT is held (documented behaviour).
            self.config.username = None
            self.config.password = None
        return {"Authorization": f"Bearer {self._jwt}"}

    def _from(self, row: dict) -> CanonicalModel:
        obj = self.from_vendor("configurationitem", row, "ucmdbId")
        props = row.get("properties") or {}
        obj.attributes = {k: v for k, v in props.items() if k != "name"}
        return obj

    async def health(self) -> dict[str, Any]:
        await self.http.request_json("GET", "ping",
                                     headers=await self._headers())
        return {"product": self.registry_id, "version": None,
                "note": "ping ok; version undetected",
                "verification_tier": self.verification_tier.value,
                "live_verified": False}

    async def get(self, entity_type: str, external_id: str) -> CanonicalModel:
        self._guard_entity(entity_type)
        data = await self.http.request_json(
            "GET", f"dataModel/ci/{external_id}", headers=await self._headers())
        row = data
        if isinstance(data, dict) and isinstance(data.get("cis"), list):
            if not data["cis"]:
                raise NotFound(f"ucmdb CI {external_id!r} not found")
            row = data["cis"][0]
        if not isinstance(row, dict) or not row:
            raise NotFound(f"ucmdb CI {external_id!r} not found")
        row.setdefault("ucmdbId", external_id)
        return self._from(row)

    async def list(self, entity_type: str, filters: dict | None = None) -> ListResult:
        self._guard_entity(entity_type)
        tql = (filters or {}).get("tql_name") or \
            self.config.options.get("tql_name")
        if not tql:
            raise NotSupported(
                "ucmdb list requires a saved TQL name: "
                "config.options['tql_name'] (no list-all endpoint documented)")
        chunk = int((filters or {}).get("chunk_size", self.config.page_size))
        headers = await self._headers()
        data = await self.http.request_json(
            "POST", "topology", params={"chunkSize": chunk}, json=tql,
            headers=headers)
        rows: list[dict] = []
        if isinstance(data, dict) and data.get("numberOfChunks"):
            token = data.get("resultIdToken") or data.get("resultId")
            for n in range(1, int(data["numberOfChunks"]) + 1):
                part = await self.http.request_json(
                    "GET", f"topology/result/{token}/{n}", headers=headers)
                rows.extend((part or {}).get("cis", []))
        elif isinstance(data, dict):
            rows = data.get("cis", [])
        items = [self._from(r) for r in rows if isinstance(r, dict)]
        return ListResult(items=items, total_count=len(items),
                          completeness=Completeness.COMPLETE)

    def _properties(self, entity: CanonicalModel, *, for_update: bool) -> dict:
        # attributes ride outside the YAML mapping (free-form CI
        # properties); strip them (and ci_class on update: type is
        # immutable upstream) before denormalize.
        drop = {"attributes", "model_version", "external_id", "provenance",
                "extensions", "custom_fields"}
        if for_update:
            drop.add("ci_class")
        kwargs = {k: getattr(entity, k) for k in entity.model_fields_set
                  if k not in drop}
        fields = self.to_vendor("configurationitem",
                                ConfigurationItem(**kwargs),
                                for_update=for_update)
        props = dict((fields.get("properties") or {}))
        props.update(entity.attributes or {})
        return fields, props

    async def create(self, entity_type: str, entity: CanonicalModel) -> CanonicalModel:
        self._guard_entity(entity_type)
        self._guard_write("create")
        fields, props = self._properties(entity, for_update=False)
        if not fields.get("type"):
            raise ValidationError("ucmdb create requires ci_class (CI type)")
        body = {"cis": [{"ucmdbId": 1, "type": fields["type"],
                         "properties": props}], "relations": []}
        data = await self.http.request_json(
            "POST", "dataModel", json=body, headers=await self._headers())
        added = (data or {}).get("addedCis") or []
        if not added:
            raise ValidationError("ucmdb create returned no addedCis")
        return await self.get(entity_type, str(added[0]))

    async def update(self, entity_type: str, external_id: str,
                     patch: CanonicalModel) -> CanonicalModel:
        self._guard_entity(entity_type)
        self._guard_write("update")
        _fields, props = self._properties(patch, for_update=True)
        if not props:
            raise ValidationError("empty patch: no properties set")
        await self.http.request_json(
            "PUT", f"dataModel/ci/{external_id}",
            json={"properties": props}, headers=await self._headers())
        return await self.get(entity_type, external_id)

    async def delete(self, entity_type: str, external_id: str, *,
                     confirm: bool = False, dry_run: bool = False):
        self._guard_entity(entity_type)
        if dry_run:
            return {"action": "delete", "entity_type": entity_type,
                    "external_id": str(external_id), "dry_run": True,
                    "endpoint": f"dataModel/ci/{external_id}"}
        self._guard_write("delete")
        if not confirm:
            raise ValidationError("delete requires confirm=True (or dry_run=True)")
        await self.http.request("DELETE", f"dataModel/ci/{external_id}",
                                headers=await self._headers())
        return {"deleted": True, "entity_type": entity_type,
                "external_id": str(external_id)}
