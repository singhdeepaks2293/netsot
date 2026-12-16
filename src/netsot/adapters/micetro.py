"""Men&Mice Micetro JSON-RPC adapter (Group B, DDI).

Docs basis (accessed 2026-12-16, see docs/vendors/group-b.md): Micetro
11.0/25.1 documentation "JSON-RPC API for Micetro"
(docs.menandmice.com) — JSON-RPC 2.0 envelope {jsonrpc, method, params}
-> {jsonrpc, result}; Login(server, username, password) returns a
session id usable in place of credentials; GetDNSZones(filter/offset/
limit/sortBy/sortOrder) with totalResults; GetDNSZone(dnsZoneRef) ->
{dnsZone: {ref, name, dnsViewRef, type, authority, customProperties}};
AddDNSRecord(dnsRecord={name, type, data, dnsZoneRef});
GetDNSRecord(dnsRecordRef); universal SetProperties(ref, properties)
for modify and RemoveObject(ref) for delete. Full operation list lives
at api.menandmice.com / the appliance's own API docs.

Scope is deliberately narrow: only dnszone + dnsrecord, whose JSON-RPC
methods are documented above. Range/IPAM/DHCP JSON-RPC method names
were NOT verified from official docs, so prefix/ipaddress/dhcpscope/
dhcpreservation are cut rather than invented (group-b.md). dnszone
create is cut for the same reason (AddDNSZone unverified); zone
update/delete use the documented universal commands.

Assumptions flagged in group-b.md: POST endpoint path
options['jsonrpc_path'] default "mmws/api/jsonrpc" (docs name the
mmWS endpoint as <web-server-path>/mmws but do not print the JSON-RPC
path); session id is passed as params.session on later calls (the
official mmJSONClient "automatically handles" it); GetDNSRecords list
method name by analogy with GetDNSZones; result list key names.
Auth: config.username/password for Login (+ options['central_server']
if Central is not co-located with Web Services), or config.token =
existing session id to skip Login. Set config.auth_scheme="".
"""
from __future__ import annotations

import itertools
from typing import Any

from ..capabilities import UpdateSemantics
from ..errors import (AuthError, NetsotError, NotSupported, ValidationError)
from ..models import CanonicalModel, Completeness, ListResult
from ._common import VendorAdapter

# canonical entity -> JSON-RPC list method (ENTITY_PATHS slot)
ENTITY_PATHS = {
    "dnszone": "GetDNSZones",
    "dnsrecord": "GetDNSRecords",   # assumed by analogy; see docstring
}

GET_METHODS = {   # entity -> (method, ref param, result key)
    "dnszone": ("GetDNSZone", "dnsZoneRef", "dnsZone"),
    "dnsrecord": ("GetDNSRecord", "dnsRecordRef", "dnsRecord"),
}
LIST_RESULT_KEYS = {
    "dnszone": ("dnsZones", "dnsZone", "zones", "results"),
    "dnsrecord": ("dnsRecords", "dnsRecord", "records", "results"),
}


def _entity(fields, allowlist=()):
    return {"dict_merge": "replace_dict", "fields": fields,
            "extensions_allowlist": list(allowlist)}


DEFAULT_MAPPING = {
    "mapping_version": 1,
    "adapter": "micetro",
    "model_version": "0.1.0",
    "vendor_version_range": "Micetro 11.0/25.1 JSON-RPC (docs)",
    "entities": {
        "dnszone": _entity({
            "name": "name",
            "dnsViewRef": "view",
        }, allowlist=("type", "authority", "customProperties", "dynamic",
                      "displayName")),
        "dnsrecord": _entity({
            "name": "name",
            "type": "record_type",
            "data": "value",
            "ttl": "ttl",
            "dnsZoneRef": {"canonical": "zone", "ref": "dnszone"},
        }, allowlist=("customProperties",)),
    },
}


class MicetroAdapter(VendorAdapter):
    registry_id = "micetro"
    product = "Men&Mice Micetro"
    transport_name = "json-rpc"
    profiles = ("core", "ddi")
    version_range = "Micetro 11.0/25.1 JSON-RPC docs_synthetic"
    docs_url = "https://docs.menandmice.com/en/11.0/guides/user-manual/json_rpc/"
    update_semantics = UpdateSemantics.MERGE   # SetProperties partial
    pagination_style = "offset"                # offset/limit + totalResults
    ENTITY_PATHS = ENTITY_PATHS
    DEFAULT_MAPPING = DEFAULT_MAPPING
    notes = (
        "JSON-RPC 2.0 POST; Login session id passed as params.session",
        "only dnszone+dnsrecord: other JSON-RPC methods unverified in docs",
        "dnszone create cut (AddDNSZone unverified); SetProperties/RemoveObject used",
        "endpoint path options['jsonrpc_path'] default mmws/api/jsonrpc (assumed)",
    )

    def __init__(self, config, *, transport=None, mapping=None):
        super().__init__(config, transport=transport, mapping=mapping)
        self._session: str | None = config.resolve_token()
        self._ids = itertools.count(1)

    def operations_map(self) -> dict[str, list[str]]:
        return {
            "dnszone": ["get", "list", "search", "update", "delete"],
            "dnsrecord": ["get", "list", "search",
                          "create", "update", "delete"],
        }

    @property
    def _path(self) -> str:
        return (self.config.options or {}).get("jsonrpc_path",
                                               "mmws/api/jsonrpc")

    # -- JSON-RPC plumbing ---------------------------------------------------
    async def _rpc(self, method: str, params: dict | None = None, *,
                   idempotent: bool = False, with_session: bool = True):
        if with_session:
            await self._ensure_session()
        body_params = dict(params or {})
        if with_session and self._session:
            body_params.setdefault("session", self._session)
        data = await self.http.request_json(
            "POST", self._path, idempotent=idempotent,
            json={"jsonrpc": "2.0", "id": next(self._ids),
                  "method": method, "params": body_params})
        if isinstance(data, dict) and data.get("error"):
            err = data["error"] if isinstance(data["error"], dict) else {}
            message = str(err.get("message") or "JSON-RPC error")
            code = err.get("code")
            lowered = message.lower()
            if any(word in lowered for word in
                   ("auth", "login", "session", "credential", "permission")):
                self._session = None
                raise AuthError(f"micetro {method}: {message}",
                                vendor_code=str(code) if code else None)
            raise NetsotError(f"micetro {method}: {message}",
                              vendor_code=str(code) if code else None)
        if isinstance(data, dict):
            return data.get("result", data)
        return data

    async def _ensure_session(self):
        if self._session:
            return
        if not (self.config.username and self.config.password):
            raise ValidationError(
                "micetro needs config.username/password for Login, or "
                "config.token = existing session id")
        params: dict[str, Any] = {"username": self.config.username,
                                  "password": self.config.password}
        central = (self.config.options or {}).get("central_server")
        if central:
            params["server"] = central
        result = await self._rpc("Login", params, with_session=False)
        session = None
        if isinstance(result, str):
            session = result
        elif isinstance(result, dict):
            session = result.get("session") or result.get("sessionid") \
                or result.get("sessionId")
        if not session:
            raise AuthError("micetro Login: no session id in response")
        self._session = str(session)

    # -- CRUD ------------------------------------------------------------------
    async def health(self) -> dict[str, Any]:
        await self._ensure_session()
        return {"product": self.registry_id, "version": None,
                "note": "Login session established; version undetected",
                "verification_tier": self.verification_tier.value,
                "live_verified": False}

    async def get(self, entity_type: str, external_id: str) -> CanonicalModel:
        self._guard_entity(entity_type)
        method, ref_param, result_key = GET_METHODS[entity_type]
        result = await self._rpc(method, {ref_param: external_id},
                                 idempotent=True)
        payload = result.get(result_key, result) \
            if isinstance(result, dict) else result
        if not isinstance(payload, dict):
            raise ValidationError(
                f"micetro {method}: unexpected response shape")
        return self.from_vendor(entity_type, payload, "ref")

    async def list(self, entity_type: str,
                   filters: dict | None = None) -> ListResult:
        self._guard_entity(entity_type)
        params = dict(filters or {})
        items: list[CanonicalModel] = []
        total: int | None = None
        offset = int(params.pop("offset", 0))
        while True:
            page = {**params, "offset": offset,
                    "limit": self.config.page_size}
            try:
                result = await self._rpc(self.ENTITY_PATHS[entity_type],
                                         page, idempotent=True)
            except NetsotError as e:
                if not items or type(e).__name__ in (
                        "OriginViolation", "AuthError", "PermissionDenied"):
                    raise
                return ListResult(items=items, total_count=total,
                                  completeness=Completeness.PARTIAL)
            rows: list[dict] = []
            if isinstance(result, dict):
                total = result.get("totalResults", total)
                for key in LIST_RESULT_KEYS[entity_type]:
                    if isinstance(result.get(key), list):
                        rows = result[key]
                        break
                else:
                    if result.get("ref"):
                        rows = [result]
            elif isinstance(result, list):
                rows = result
            items.extend(self.from_vendor(entity_type, r, "ref") for r in rows)
            if len(rows) < self.config.page_size or \
                    (total is not None and len(items) >= total):
                break
            offset += len(rows)
        complete = total is None or len(items) >= total
        return ListResult(items=items, total_count=total,
                          completeness=Completeness.COMPLETE if complete
                          else Completeness.PARTIAL)

    async def search(self, entity_type: str, query: str) -> ListResult:
        return await self.list(entity_type, {"filter": f"name=^{query}"})

    async def create(self, entity_type: str,
                     entity: CanonicalModel) -> CanonicalModel:
        self._guard_entity(entity_type)
        self._guard_write("create")
        if entity_type != "dnsrecord":
            raise NotSupported(
                f"micetro {entity_type} create is cut: AddDNSZone is not "
                "verified in the official JSON-RPC docs crawled "
                "(see docs/vendors/group-b.md)")
        payload = self.to_vendor(entity_type, entity)
        result = await self._rpc("AddDNSRecord", {"dnsRecord": payload})
        ref = result if isinstance(result, str) else (
            result.get("ref") if isinstance(result, dict) else None)
        if not ref:
            raise ValidationError(
                "micetro AddDNSRecord: no record ref in response")
        return await self.get(entity_type, str(ref))

    async def update(self, entity_type: str, external_id: str,
                     patch: CanonicalModel) -> CanonicalModel:
        self._guard_entity(entity_type)
        self._guard_write("update")
        payload = self.to_vendor(entity_type, patch, for_update=True)
        if not payload:
            raise ValidationError("empty patch: no fields set")
        await self._rpc("SetProperties",
                        {"ref": external_id, "properties": payload})
        return await self.get(entity_type, external_id)

    async def delete(self, entity_type: str, external_id: str, *,
                     confirm: bool = False, dry_run: bool = False):
        self._guard_entity(entity_type)
        if dry_run:
            return {"action": "delete", "entity_type": entity_type,
                    "external_id": str(external_id), "dry_run": True,
                    "endpoint": f"{self._path} RemoveObject"}
        self._guard_write("delete")
        if not confirm:
            raise ValidationError("delete requires confirm=True (or dry_run=True)")
        await self._rpc("RemoveObject", {"ref": external_id})
        return {"deleted": True, "entity_type": entity_type,
                "external_id": str(external_id)}
