"""BlueCat Address Manager (BAM) RESTful v2 adapter (Group B, DDI).

Docs basis (accessed 2026-12-16, see docs/vendors/group-b.md): BlueCat
Address Manager RESTful v2 API Guide (docs.bluecatnetworks.com, 25.1.0;
filter grammar page) + BlueCat community/library material confirming
``https://<bam>/api/v2/<collection>`` global collections (networks,
addresses, zones, resourceRecords, ranges), subcollections for create
(blocks/{id}/networks, networks/{id}/addresses|ranges,
zones/{id}/resourceRecords, views/{id}/zones), ``{data: [...]}``
collection envelopes, filter=field:eq('value') grammar, and the session
model: POST api/v2/sessions {username, password} ->
{apiToken, basicAuthenticationCredentials}, then Bearer <apiToken> or
Basic <basicAuthenticationCredentials>. The full v2 guide is only
partly public; field-level details are docs_synthetic (group-b.md).

Auth options (pick one):
1. config.token = apiToken, config.auth_scheme="Bearer".
2. config.username + config.password = apiToken (Basic user:apiToken,
   attached by the transport).
3. options={"session_login": True} + config.username/password = real
   password: first operation POSTs api/v2/sessions, caches the apiToken
   as Bearer, and CLEARS config.password in memory (the transport would
   otherwise keep sending Basic user:password, which overrides the
   Bearer header in httpx — verified). Re-login after a 401 therefore
   needs a fresh config; the cached token is dropped on AuthError.

Create needs a parent object in BAM's hierarchy; the canonical model
carries no block/network/view parent for most entities, so the parent
id is explicit server configuration:
options={"parent_ids": {"prefix": "<block id>", "ipaddress": "<network
id>", "dhcpreservation": ..., "iprange": ..., "dnszone": "<view id>"}}.
Without it create refuses loudly instead of guessing a parent.
dnsrecord create is cut (vendor type/addresses payload cannot be
derived from the canonical model); read/update/delete are supported.
"""
from __future__ import annotations

import ipaddress
from typing import Any

from ..capabilities import UpdateSemantics
from ..errors import AuthError, NetsotError, NotSupported, ValidationError
from ..models import CanonicalModel, Completeness, ListResult
from ._common import RestCollectionAdapter

ENTITY_PATHS = {
    "prefix": "api/v2/networks",
    "ipaddress": "api/v2/addresses",
    "dhcpreservation": "api/v2/addresses",
    "iprange": "api/v2/ranges",
    "dnszone": "api/v2/zones",
    "dnsrecord": "api/v2/resourceRecords",
}

# create subcollections: entity -> (parent collection, child collection)
CREATE_PARENTS = {
    "prefix": "api/v2/blocks/{parent}/networks",
    "ipaddress": "api/v2/networks/{parent}/addresses",
    "dhcpreservation": "api/v2/networks/{parent}/addresses",
    "iprange": "api/v2/networks/{parent}/ranges",
    "dnszone": "api/v2/views/{parent}/zones",
}


def _entity(fields, allowlist=()):
    return {"dict_merge": "replace_dict", "fields": fields,
            "extensions_allowlist": list(allowlist)}


DEFAULT_MAPPING = {
    "mapping_version": 1,
    "adapter": "bluecat.address_manager",
    "model_version": "0.1.0",
    "vendor_version_range": "BAM RESTful v2 (9.5/9.6/25.1)",
    "entities": {
        "prefix": _entity({
            "range": "prefix",
        }, allowlist=("name", "type", "userDefinedFields")),
        "ipaddress": _entity({
            "address": "address",
            "state": {"canonical": "status", "enum": {
                "STATIC": "static", "DHCP_RESERVED": "dhcp_reserved",
                "DHCP_ALLOCATED": "dhcp_allocated", "RESERVED": "reserved",
                "UNASSIGNED": "unassigned", "GATEWAY": "gateway"}},
        }, allowlist=("name", "type", "macAddress", "userDefinedFields")),
        "dhcpreservation": _entity({
            "address": "ip_address",
            # vendor dash MAC -> canonical colon MAC (and back on write)
            "macAddress": {"canonical": "mac_address",
                           "transform": "mac_colon"},
            "name": "hostname",
        }, allowlist=("state", "type", "userDefinedFields")),
        "iprange": _entity({
            # vendor range is one "start-end" string; split/joined as
            # transport shaping in from_vendor/to_vendor
            "range_start": "start_address",
            "range_end": "end_address",
        }, allowlist=("name", "type", "range", "userDefinedFields")),
        "dnszone": _entity({
            "absoluteName": "name",
        }, allowlist=("name", "type", "userDefinedFields")),
        "dnsrecord": _entity({
            "absoluteName": "name",
            "ttl": "ttl",
        }, allowlist=("name", "type", "addresses", "rdata",
                      "userDefinedFields")),
    },
}


class BlueCatAdapter(RestCollectionAdapter):
    registry_id = "bluecat.address_manager"
    product = "BlueCat Address Manager"
    transport_name = "rest"
    profiles = ("core", "ddi")
    version_range = "BAM RESTful v2 docs_synthetic (9.5/9.6/25.1)"
    docs_url = "https://docs.bluecatnetworks.com/r/Address-Manager-RESTful-v2-API-Guide/Filter/25.1.0"
    update_semantics = UpdateSemantics.PATCH   # assumed; see group-b.md
    pagination_style = "offset"                # offset/limit params
    ENTITY_PATHS = ENTITY_PATHS
    DEFAULT_MAPPING = DEFAULT_MAPPING
    ID_FIELD = "id"
    notes = (
        "auth: Bearer apiToken, Basic user:apiToken, or session_login exchange",
        "create needs options['parent_ids'][entity] (BAM hierarchy parent)",
        "dnsrecord create cut (vendor type/addresses not derivable)",
        "dhcpreservation = addresses with state DHCP_RESERVED",
        "PATCH update + offset/limit paging assumed from v2 guide shape",
    )

    def __init__(self, config, *, transport=None, mapping=None):
        super().__init__(config, transport=transport, mapping=mapping)
        self._session_token: str | None = None

    def operations_map(self) -> dict[str, list[str]]:
        ops = super().operations_map()
        if "dnsrecord" in ops:
            ops["dnsrecord"] = [o for o in ops["dnsrecord"] if o != "create"]
        return ops

    # -- session auth -------------------------------------------------------
    def auth_headers(self) -> dict[str, str]:
        if self._session_token:
            return {"Authorization": f"Bearer {self._session_token}"}
        return {}   # transport attaches token/basic from config

    async def _ensure_session(self):
        options = self.config.options or {}
        if self._session_token or not options.get("session_login"):
            return
        if not (self.config.username and self.config.password):
            raise ValidationError(
                "bluecat session_login needs config.username/password")
        data = await self.http.request_json(
            "POST", "api/v2/sessions",
            json={"username": self.config.username,
                  "password": self.config.password})
        token = None
        if isinstance(data, dict):
            token = data.get("apiToken") or data.get("token")
            if not token and isinstance(data.get("data"), dict):
                token = data["data"].get("apiToken")
        if not token:
            raise AuthError("bluecat session login: no apiToken in response")
        self._session_token = str(token)
        # Exchange complete: stop the transport sending Basic
        # user:password (it would override the Bearer header).
        self.config.password = None

    async def _with_session(self, coro_factory):
        await self._ensure_session()
        try:
            return await coro_factory()
        except AuthError:
            self._session_token = None   # next call must re-authenticate
            raise

    # -- transport shaping around the YAML engine ---------------------------
    def from_vendor(self, entity_type, payload, id_field=None):
        if entity_type == "iprange" and isinstance(payload, dict) \
                and isinstance(payload.get("range"), str) \
                and "-" in payload["range"]:
            start, _, end = payload["range"].partition("-")
            payload = {**payload, "range_start": start.strip(),
                       "range_end": end.strip()}
        return super().from_vendor(entity_type, payload,
                                   id_field or self.ID_FIELD)

    def to_vendor(self, entity_type, entity, *, for_update=False,
                  existing_payload=None):
        if entity_type == "dnsrecord" and "record_type" in entity.model_fields_set:
            # vendor type (HostRecord/GenericRecord/...) is not the DNS
            # record type; never write canonical record_type into it.
            data = {k: getattr(entity, k) for k in entity.model_fields_set
                    if k != "record_type"}
            entity = type(entity)(**data)
        payload = super().to_vendor(entity_type, entity,
                                    for_update=for_update,
                                    existing_payload=existing_payload)
        if entity_type == "iprange":
            start = payload.pop("range_start", None)
            end = payload.pop("range_end", None)
            if start and end:
                payload["range"] = f"{start}-{end}"
            elif start or end:
                raise ValidationError(
                    "bluecat iprange update needs both start and end "
                    "(vendor range is a single start-end string)")
        if not for_update:
            if entity_type == "prefix" and payload.get("range"):
                version = ipaddress.ip_network(
                    payload["range"], strict=False).version
                payload.setdefault("type", f"IP{version}Network")
            elif entity_type == "ipaddress":
                payload.setdefault("type", "IPv4Address")
                payload.setdefault("state", "STATIC")
            elif entity_type == "dhcpreservation":
                payload.setdefault("type", "IPv4Address")
                payload.setdefault("state", "DHCP_RESERVED")
            elif entity_type == "iprange":
                payload.setdefault("type", "DHCP4Range")
        return payload

    # -- CRUD (session-wrapped; create via parent subcollection) ------------
    async def health(self) -> dict[str, Any]:
        await self._ensure_session()
        return {"product": self.registry_id, "version": None,
                "note": "no documented health endpoint; session login only",
                "verification_tier": self.verification_tier.value,
                "live_verified": False}

    async def get(self, entity_type, external_id):
        return await self._with_session(
            lambda: super(BlueCatAdapter, self).get(entity_type, external_id))

    async def list(self, entity_type: str,
                   filters: dict | None = None) -> ListResult:
        self._guard_entity(entity_type)
        await self._ensure_session()
        params = dict(filters or {})
        if entity_type == "dhcpreservation":
            params.setdefault("filter", "state:eq('DHCP_RESERVED')")
        items: list[CanonicalModel] = []
        total: int | None = None
        offset = 0
        while True:
            page = {**params, "offset": offset,
                    "limit": self.config.page_size}
            try:
                data = await self.http.request_json(
                    "GET", self.ENTITY_PATHS[entity_type], params=page,
                    headers=self.auth_headers())
            except NetsotError as e:
                if isinstance(e, AuthError):
                    self._session_token = None
                if not items or type(e).__name__ in (
                        "OriginViolation", "AuthError", "PermissionDenied"):
                    raise
                return ListResult(items=items, total_count=total,
                                  completeness=Completeness.PARTIAL)
            rows, total, _next = self.extract_list(data)
            items.extend(self.from_vendor(entity_type, r, self.ID_FIELD)
                         for r in rows)
            if len(rows) < self.config.page_size or \
                    (total is not None and len(items) >= total):
                break
            offset += len(rows)
        complete = total is None or len(items) >= total
        return ListResult(items=items, total_count=total,
                          completeness=Completeness.COMPLETE if complete
                          else Completeness.PARTIAL)

    async def search(self, entity_type: str, query: str) -> ListResult:
        field = "absoluteName" if entity_type in ("dnszone", "dnsrecord") \
            else "name"
        escaped = query.replace("'", "\\'")
        return await self.list(
            entity_type, {"filter": f"{field}:contains('{escaped}')"})

    async def create(self, entity_type: str,
                     entity: CanonicalModel) -> CanonicalModel:
        self._guard_entity(entity_type)
        self._guard_write("create")
        if entity_type == "dnsrecord":
            raise NotSupported(
                "bluecat.address_manager dnsrecord create is cut: vendor "
                "resourceRecords payload (type/addresses/rdata) cannot be "
                "derived from the canonical model; use raw_request")
        parent_ids = (self.config.options or {}).get("parent_ids") or {}
        parent = parent_ids.get(entity_type)
        if parent is None:
            raise ValidationError(
                f"bluecat create {entity_type} needs its BAM parent id in "
                f"config.options['parent_ids'][{entity_type!r}] "
                f"(POST {CREATE_PARENTS[entity_type]}); parents are never guessed")
        await self._ensure_session()
        path = CREATE_PARENTS[entity_type].format(parent=parent)
        try:
            data = await self.http.request_json(
                "POST", path, json=self.to_vendor(entity_type, entity),
                headers=self.auth_headers())
        except AuthError:
            self._session_token = None
            raise
        return self.from_vendor(entity_type, self.extract_one(data),
                                self.ID_FIELD)

    async def update(self, entity_type, external_id, patch):
        return await self._with_session(
            lambda: super(BlueCatAdapter, self).update(
                entity_type, external_id, patch))

    async def delete(self, entity_type, external_id, *,
                     confirm=False, dry_run=False):
        if dry_run:
            return await super().delete(entity_type, external_id,
                                        confirm=confirm, dry_run=True)
        return await self._with_session(
            lambda: super(BlueCatAdapter, self).delete(
                entity_type, external_id, confirm=confirm, dry_run=False))
