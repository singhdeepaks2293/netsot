"""NIPAP adapter (XML-RPC, docs_synthetic tier — Plan v2.2 Group A).

Official docs: https://spritelink.github.io/NIPAP/ and the NIPAP
Documentation (Release 1.0, readthedocs) chapters "NIPAP API" /
"NIPAP XML-RPC" (accessed 2026-12-16; see docs/vendors/group-a.md).
Mock-contract only, NOT live-verified: writes are read-only by default
and need config.allow_unverified_writes=True.

Vendor reality notes:
- nipapd exposes a thin XML-RPC layer over the backend Nipap class:
  list_vrf/add_vrf/edit_vrf/remove_vrf, list_prefix/add_prefix/
  edit_prefix/remove_prefix (plus pool/asn, not mapped — no canonical
  entity). Every call takes an ``auth`` struct first (AAA options;
  authoritative_source names the calling system) then a ``spec`` dict of
  attributes to match and/or an ``attr`` dict. list_* return a list of
  dicts. HTTP Basic auth (config.username/password) authenticates to
  nipapd; set config.base_url to the full XML-RPC URI and
  config.options["rpc_path"] if it is not the base URL itself.
- Prefixes have a type: reservation / assignment / host. Canonical
  ``prefix`` covers all of them (status read-only from type); canonical
  ``ipaddress`` is a host prefix. Creating a prefix defaults the type to
  config.options["prefix_type"] ("assignment"); ipaddress always "host".
- Exact spec/attr key sets and add/edit return shapes are only partly
  spelled out in the docs read, so return handling accepts a dict, an id,
  or a bare success and then reads back. Flagged in group-a.md.
- No pagination and no health/version method are documented; list
  returns everything matching the spec, health proves auth+connectivity
  with list_vrf.
"""
from __future__ import annotations

import xmlrpc.client
from typing import Any

from ..capabilities import ConsistencyModel, UpdateSemantics
from ..errors import (AuthError, NetsotError, NotFound, NotSupported,
                      ValidationError)
from ..models import CanonicalModel, Completeness, ListResult
from ._common import VendorAdapter

_METHODS = {
    "vrf": ("list_vrf", "add_vrf", "edit_vrf", "remove_vrf"),
    "prefix": ("list_prefix", "add_prefix", "edit_prefix", "remove_prefix"),
    "ipaddress": ("list_prefix", "add_prefix", "edit_prefix", "remove_prefix"),
}


class NipapAdapter(VendorAdapter):
    registry_id = "nipap"
    product = "NIPAP"
    transport_name = "xml-rpc"
    profiles = ("core",)
    version_range = "docs_synthetic (see docs/vendors/group-a.md)"
    docs_url = "https://spritelink.github.io/NIPAP/"
    update_semantics = UpdateSemantics.PATCH
    consistency = ConsistencyModel.UNKNOWN
    pagination_style = "none (spec match returns all)"
    notes = (
        "ipaddress is a NIPAP host prefix; prefix status derives from type",
        "pool and ASN objects not mapped (no canonical entity)",
        "tags/comment/node preserved read-only via extensions allowlist",
        "no documented health/version method; health calls list_vrf",
    )
    # entity -> XML-RPC list method (not a URL path)
    ENTITY_PATHS = {e: m[0] for e, m in _METHODS.items()}

    DEFAULT_MAPPING = {
        "mapping_version": 1,
        "adapter": "nipap",
        "model_version": "0.1.0",
        "entities": {
            "vrf": {"dict_merge": "merge", "fields": {
                "name": "name",
                "rt": {"canonical": "rd", "clear_value": ""},
                "description": {"canonical": "description", "clear_value": ""}},
                "extensions_allowlist": ["tags"]},
            "prefix": {"dict_merge": "merge", "fields": {
                "prefix": "prefix",
                "type": {"canonical": "status", "read_only": True,
                         "enum": {"reservation": "reserved",
                                  "assignment": "assigned",
                                  "host": "host"}},
                "vrf_id": {"canonical": "vrf", "ref": "vrf"},
                "description": {"canonical": "description", "clear_value": ""}},
                "extensions_allowlist": ["comment", "node", "tags",
                                         "external_key", "customer_id"]},
            "ipaddress": {"dict_merge": "merge", "fields": {
                "prefix": "address",
                "vrf_id": {"canonical": "vrf", "ref": "vrf"},
                "description": {"canonical": "description", "clear_value": ""}},
                "extensions_allowlist": ["comment", "node", "tags",
                                         "external_key", "customer_id"]},
        },
    }

    # -- XML-RPC plumbing ----------------------------------------------------
    def _auth_struct(self) -> dict:
        auth = {"authoritative_source":
                str(self.config.options.get("authoritative_source", "netsot"))}
        extra = self.config.options.get("auth") or {}
        if isinstance(extra, dict):
            auth.update(extra)
        return auth

    async def _call(self, method: str, *args, idempotent: bool):
        body = xmlrpc.client.dumps((self._auth_struct(), *args),
                                   methodname=method, allow_none=True)
        path = str(self.config.options.get("rpc_path", ""))
        resp = await self.http.request(
            "POST", path, content=body.encode(),
            headers={"Content-Type": "text/xml"}, idempotent=idempotent)
        try:
            params, _ = xmlrpc.client.loads(resp.content)
        except xmlrpc.client.Fault as fault:
            msg = fault.faultString or ""
            low = msg.lower()
            if "auth" in low or "permission" in low or "login" in low:
                raise AuthError(f"nipap {method} fault: {msg}",
                                vendor_code=str(fault.faultCode)) from None
            if "not found" in low or "no such" in low:
                raise NotFound(f"nipap {method} fault: {msg}",
                               vendor_code=str(fault.faultCode)) from None
            raise NetsotError(f"nipap {method} fault: {msg}",
                              vendor_code=str(fault.faultCode)) from None
        except Exception as e:  # malformed XML etc; never leak body/creds
            raise NetsotError(
                f"nipap {method}: unparseable XML-RPC response "
                f"({type(e).__name__})") from None
        return params[0] if params else None

    def _spec(self, entity_type: str, external_id: str | None = None,
              filters: dict | None = None) -> dict:
        spec = dict(filters or {})
        if entity_type == "ipaddress":
            spec.setdefault("type", "host")
        if external_id is not None:
            spec["id"] = int(external_id) if str(external_id).isdigit() \
                else external_id
        return spec

    def operations_map(self) -> dict[str, list[str]]:
        ops = super().operations_map()
        for v in ops.values():
            if "search" in v:
                v.remove("search")
        return ops

    async def search(self, entity_type: str, query: str):
        raise NotSupported(
            "nipap generic search not declared; use list with a spec dict")

    # -- ops -----------------------------------------------------------------
    async def health(self) -> dict[str, Any]:
        rows = await self._call("list_vrf", {}, idempotent=True)
        return {"product": self.registry_id, "version": None,
                "vrf_count": len(rows) if isinstance(rows, list) else None,
                "note": "no documented health/version method; list_vrf ok",
                "verification_tier": self.verification_tier.value,
                "live_verified": False}

    async def list(self, entity_type: str, filters: dict | None = None):
        self._guard_entity(entity_type)
        method = _METHODS[entity_type][0]
        rows = await self._call(method, self._spec(entity_type, filters=filters),
                                idempotent=True)
        if not isinstance(rows, list):
            raise NetsotError(f"nipap {method}: expected list of dicts")
        items = [self.from_vendor(entity_type, r, "id") for r in rows
                 if isinstance(r, dict)]
        return ListResult(items=items, total_count=len(items),
                          completeness=Completeness.COMPLETE)

    async def get(self, entity_type: str, external_id: str):
        self._guard_entity(entity_type)
        method = _METHODS[entity_type][0]
        rows = await self._call(
            method, self._spec(entity_type, external_id), idempotent=True)
        if not isinstance(rows, list) or not rows:
            raise NotFound(f"nipap {entity_type} id={external_id} not found")
        return self.from_vendor(entity_type, rows[0], "id")

    def _attr(self, entity_type: str, entity: CanonicalModel, *,
              for_update: bool) -> dict:
        attr = self.to_vendor(entity_type, entity, for_update=for_update)
        if not for_update and entity_type in ("prefix", "ipaddress"):
            attr.setdefault(
                "type", "host" if entity_type == "ipaddress"
                else str(self.config.options.get("prefix_type", "assignment")))
        return attr

    async def _read_back(self, entity_type: str, result: Any,
                         fallback_id: str | None) -> CanonicalModel:
        if isinstance(result, dict) and result.get("id") is not None \
                and len(result) > 1:
            return self.from_vendor(entity_type, result, "id")
        if isinstance(result, bool):     # bare success: read back by id
            new_id = fallback_id
        elif isinstance(result, (int, str)):
            new_id = result
        elif isinstance(result, dict):
            new_id = result.get("id", fallback_id)
        else:
            new_id = fallback_id
        if new_id is not None:
            return await self.get(entity_type, str(new_id))
        raise NetsotError(
            f"nipap {entity_type}: write returned no id to read back")

    async def create(self, entity_type: str, entity: CanonicalModel):
        self._guard_entity(entity_type)
        self._guard_write("create")
        result = await self._call(_METHODS[entity_type][1],
                                  self._attr(entity_type, entity,
                                             for_update=False),
                                  idempotent=False)
        return await self._read_back(entity_type, result, None)

    async def update(self, entity_type: str, external_id: str,
                     patch: CanonicalModel):
        self._guard_entity(entity_type)
        self._guard_write("update")
        attr = self._attr(entity_type, patch, for_update=True)
        if not attr:
            raise ValidationError("empty patch: no fields set")
        result = await self._call(_METHODS[entity_type][2],
                                  self._spec(entity_type, external_id), attr,
                                  idempotent=False)
        return await self._read_back(entity_type, result, external_id)

    async def delete(self, entity_type: str, external_id: str, *,
                     confirm: bool = False, dry_run: bool = False):
        self._guard_entity(entity_type)
        if dry_run:
            return {"action": "delete", "entity_type": entity_type,
                    "external_id": str(external_id), "dry_run": True,
                    "endpoint": _METHODS[entity_type][3]}
        self._guard_write("delete")
        if not confirm:
            raise ValidationError("delete requires confirm=True (or dry_run=True)")
        await self._call(_METHODS[entity_type][3],
                         self._spec(entity_type, external_id),
                         idempotent=False)
        return {"deleted": True, "entity_type": entity_type,
                "external_id": str(external_id)}
