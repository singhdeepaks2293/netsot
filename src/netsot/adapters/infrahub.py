"""Infrahub adapter (GraphQL, EXPERIMENTAL, docs_synthetic — Group A).

Official docs: https://docs.infrahub.app/development-resources/graphql/
queries-and-mutations (accessed 2026-12-16; see docs/vendors/group-a.md).
Mock-contract only, NOT live-verified: writes are read-only by default
and need config.allow_unverified_writes=True.

Infrahub is schema-driven: there is NO fixed vendor data model. The
default kind names below (InfraSite, InfraDevice, InterfacePhysical,
IpamIPAddress, IpamIPPrefix, IpamVLAN) follow Infrahub's demo schema
conventions and will not exist on an instance with a different schema.
Override per instance with config.options["kinds"] = {entity: "KindName"}
and, where attribute names differ, a user YAML mapping
(config.mapping_yaml). That is why this adapter is experimental.

Mechanics (documented): POST /graphql for the default branch,
POST /graphql/{branch} for another branch (config.options["branch"]).
Auth via ``X-INFRAHUB-KEY: <api token>`` header (set config.auth_scheme=""
so the transport does not also send an Authorization header). Each kind
gets a query plus Create/Update/Upsert/Delete mutations; list results are
{count, edges[{node}]}; attributes are {value} objects; cardinality-one
relationships are {node{id,...}}; mutation input goes in ``data`` with
attributes as {value: ...} and relationships as {id: ...} / {hfid: [...]};
mutations return {ok, object}. Read queries are POSTs but idempotent, so
they are sent with idempotent=True for transport retry; mutations never.
Pagination limit/offset arguments and the ``ids`` filter argument are
assumed from the SDK's paging behaviour — the docs page read does not
spell them out (flagged in group-a.md).

The GraphQL selection set is built from the YAML mapping's vendor paths,
so a user mapping automatically changes what is fetched. Kind names and
path segments are validated as GraphQL identifiers before interpolation;
values always travel as variables, never inline.
"""
from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote

from ..capabilities import (ConsistencyModel, ImplementationState,
                            UpdateSemantics)
from ..errors import (AuthError, NetsotError, NotFound, NotSupported,
                      PermissionDenied, ValidationError)
from ..models import CanonicalModel, Completeness, ListResult
from ._common import VendorAdapter

_IDENT = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")

DEFAULT_KINDS = {
    "site": "InfraSite",
    "device": "InfraDevice",
    "interface": "InterfacePhysical",
    "ipaddress": "IpamIPAddress",
    "prefix": "IpamIPPrefix",
    "vlan": "IpamVLAN",
}


def _attr(name: str) -> dict:
    return {"canonical": name}


def _status() -> dict:
    # dropdown values are schema-defined; do not invent an enum
    return {"canonical": "status", "read_only": True}


class InfrahubAdapter(VendorAdapter):
    registry_id = "infrahub"
    product = "Infrahub"
    transport_name = "graphql"
    profiles = ("core", "dcim")
    version_range = "schema-driven (docs_synthetic; see docs/vendors/group-a.md)"
    implementation_state = ImplementationState.EXPERIMENTAL
    docs_url = "https://docs.infrahub.app/"
    update_semantics = UpdateSemantics.PATCH
    consistency = ConsistencyModel.IMMEDIATE
    pagination_style = "offset"
    notes = (
        "EXPERIMENTAL: schema-driven; default kinds follow the demo schema, "
        "override via config.options['kinds'] + user YAML mapping",
        "status read-only (dropdown values are schema-defined)",
        "branch via config.options['branch'] (default: default branch)",
        "custom fields are schema attributes; declare them in user YAML",
    )
    # entity -> GraphQL kind name (not a URL path)
    ENTITY_PATHS = dict(DEFAULT_KINDS)

    DEFAULT_MAPPING = {
        "mapping_version": 1,
        "adapter": "infrahub",
        "model_version": "0.1.0",
        "entities": {
            "site": {"dict_merge": "merge", "fields": {
                "name.value": "name",
                "status.value": _status(),
                "description.value": {"canonical": "description",
                                      "clear_value": ""}}},
            "device": {"dict_merge": "merge", "fields": {
                "name.value": "name",
                "status.value": _status(),
                "serial_number.value": {"canonical": "serial",
                                        "clear_value": ""},
                "site.node.id": {"canonical": "site", "ref": "site"},
                "description.value": {"canonical": "description",
                                      "clear_value": ""}}},
            "interface": {"dict_merge": "merge", "fields": {
                "name.value": "name",
                "mtu.value": "mtu",
                "mac_address.value": "mac_address",
                "device.node.id": {"canonical": "device", "ref": "device"},
                "description.value": {"canonical": "description",
                                      "clear_value": ""}}},
            "ipaddress": {"dict_merge": "merge", "fields": {
                "address.value": "address",
                "status.value": _status(),
                "description.value": {"canonical": "description",
                                      "clear_value": ""}}},
            "prefix": {"dict_merge": "merge", "fields": {
                "prefix.value": "prefix",
                "status.value": _status(),
                "description.value": {"canonical": "description",
                                      "clear_value": ""}}},
            "vlan": {"dict_merge": "merge", "fields": {
                "name.value": "name",
                "vlan_id.value": "vid",
                "status.value": _status(),
                "description.value": {"canonical": "description",
                                      "clear_value": ""}}},
        },
    }

    def __init__(self, config, *, transport=None, mapping=None):
        super().__init__(config, transport=transport, mapping=mapping)
        kinds = dict(DEFAULT_KINDS)
        kinds.update(config.options.get("kinds") or {})
        for entity, kind in kinds.items():
            if not _IDENT.match(str(kind)):
                raise ValidationError(
                    f"infrahub kind for {entity!r} is not a GraphQL "
                    f"identifier: {kind!r}")
        self.ENTITY_PATHS = kinds
        self.branch = config.options.get("branch")

    # -- GraphQL plumbing ----------------------------------------------------
    def _endpoint(self) -> str:
        if self.branch:
            return f"graphql/{quote(str(self.branch), safe='')}"
        return "graphql"

    def _headers(self) -> dict[str, str]:
        token = self.config.resolve_token()
        return {"X-INFRAHUB-KEY": token} if token else {}

    async def _graphql(self, query: str, variables: dict | None = None, *,
                       idempotent: bool) -> dict:
        data = await self.http.request_json(
            "POST", self._endpoint(),
            json={"query": query, "variables": variables or {}},
            headers=self._headers(), idempotent=idempotent)
        if not isinstance(data, dict):
            raise NetsotError("infrahub: unexpected GraphQL response shape")
        errors = data.get("errors")
        if errors:
            msg = "; ".join(str(e.get("message", e)) if isinstance(e, dict)
                            else str(e) for e in errors)
            low = msg.lower()
            if "permission" in low or "forbidden" in low:
                raise PermissionDenied(f"infrahub GraphQL error: {msg}")
            if "auth" in low or "token" in low or "unauthorized" in low:
                raise AuthError(f"infrahub GraphQL error: {msg}")
            raise ValidationError(f"infrahub GraphQL error: {msg}")
        return data.get("data") or {}

    def _selection(self, entity_type: str) -> str:
        """Nested selection set built from mapping vendor paths + id."""
        emap = self.mapping.entity(entity_type) if self.mapping else None
        if emap is None:
            raise NotSupported(
                f"infrahub: no YAML mapping for entity {entity_type!r}")
        tree: dict = {}
        paths = [f.vendor_path for f in emap.fields]
        paths += [c.vendor_field for c in emap.custom_fields]
        for path in paths:
            node = tree
            for seg in path.split("."):
                if not _IDENT.match(seg):
                    raise ValidationError(
                        f"infrahub: mapping path segment {seg!r} is not a "
                        "GraphQL identifier")
                node = node.setdefault(seg, {})
        def render(t: dict) -> str:
            parts = []
            for k in sorted(t):
                parts.append(f"{k} {{ {render(t[k])} }}" if t[k] else k)
            return " ".join(parts)
        return ("id " + render(tree)).strip()

    def _kind(self, entity_type: str) -> str:
        self._guard_entity(entity_type)
        return self.ENTITY_PATHS[entity_type]

    def operations_map(self) -> dict[str, list[str]]:
        ops = super().operations_map()
        for v in ops.values():
            if "search" in v:
                v.remove("search")
        return ops

    async def search(self, entity_type: str, query: str):
        raise NotSupported(
            "infrahub generic search not declared; use list with the "
            "schema's GraphQL filters via raw_request")

    # -- ops -----------------------------------------------------------------
    async def health(self) -> dict[str, Any]:
        # /api/schema answers when the API is up (official troubleshooting
        # docs); it carries no product version, so version stays undetected.
        params = {"branch": self.branch} if self.branch else None
        await self.http.request_json("GET", "api/schema", params=params,
                                     headers=self._headers())
        return {"product": self.registry_id, "version": None,
                "branch": self.branch or "default",
                "note": "schema endpoint reachable; version undetected",
                "verification_tier": self.verification_tier.value,
                "live_verified": False}

    async def list(self, entity_type: str, filters: dict | None = None):
        kind = self._kind(entity_type)
        filters = dict(filters or {})
        limit = int(filters.pop("limit", self.config.page_size))
        offset = int(filters.pop("offset", 0))
        if filters:
            raise NotSupported(
                f"infrahub list filters {sorted(filters)} not declared; "
                "GraphQL filter names are schema-generated")
        selection = self._selection(entity_type)
        query = (f"query NetsotList($limit: Int, $offset: Int) {{ "
                 f"{kind}(limit: $limit, offset: $offset) {{ count "
                 f"edges {{ node {{ {selection} }} }} }} }}")
        items: list[CanonicalModel] = []
        total: int | None = None
        while True:
            data = await self._graphql(
                query, {"limit": limit, "offset": offset}, idempotent=True)
            page = data.get(kind) or {}
            total = page.get("count", total)
            edges = page.get("edges") or []
            items.extend(self.from_vendor(entity_type, e["node"], "id")
                         for e in edges if isinstance(e, dict) and e.get("node"))
            offset += len(edges)
            if not edges or (total is not None and offset >= total) \
                    or len(edges) < limit:
                break
        complete = total is None or len(items) >= total
        return ListResult(items=items, total_count=total,
                          completeness=Completeness.COMPLETE if complete
                          else Completeness.PARTIAL)

    async def get(self, entity_type: str, external_id: str):
        kind = self._kind(entity_type)
        selection = self._selection(entity_type)
        query = (f"query NetsotGet($ids: [ID]) {{ {kind}(ids: $ids) {{ "
                 f"count edges {{ node {{ {selection} }} }} }} }}")
        data = await self._graphql(query, {"ids": [str(external_id)]},
                                   idempotent=True)
        edges = (data.get(kind) or {}).get("edges") or []
        if not edges:
            raise NotFound(f"infrahub {kind} id={external_id} not found")
        return self.from_vendor(entity_type, edges[0]["node"], "id")

    def _mutation_data(self, entity_type: str, entity: CanonicalModel, *,
                       for_update: bool) -> dict:
        """Engine payload {attr:{value}, rel:{node:{id}}} -> mutation data
        {attr:{value}, rel:{id}} (documented relationship input shape)."""
        payload = self.to_vendor(entity_type, entity, for_update=for_update)
        out: dict[str, Any] = {}
        for key, value in payload.items():
            if isinstance(value, dict) and isinstance(value.get("node"), dict) \
                    and set(value) == {"node"}:
                node = value["node"]
                out[key] = {"id": node["id"]} if node.get("id") is not None \
                    else {"hfid": node.get("hfid")}
            else:
                out[key] = value
        return out

    async def _mutate(self, entity_type: str, verb: str, data_in: dict):
        kind = self._kind(entity_type)
        selection = self._selection(entity_type)
        query = (f"mutation Netsot{verb}($data: {kind}{verb}Input!) {{ "
                 f"{kind}{verb}(data: $data) {{ ok object {{ {selection} }} }} }}")
        data = await self._graphql(query, {"data": data_in}, idempotent=False)
        result = data.get(f"{kind}{verb}") or {}
        if result.get("ok") is False:
            raise NetsotError(f"infrahub {kind}{verb} returned ok=false")
        return result

    async def create(self, entity_type: str, entity: CanonicalModel):
        self._guard_entity(entity_type)
        self._guard_write("create")
        result = await self._mutate(
            entity_type, "Create",
            self._mutation_data(entity_type, entity, for_update=False))
        obj = result.get("object") or {}
        if obj.get("id") and len(obj) > 1:
            return self.from_vendor(entity_type, obj, "id")
        if obj.get("id"):
            return await self.get(entity_type, str(obj["id"]))
        raise NetsotError("infrahub create returned no object id")

    async def update(self, entity_type: str, external_id: str,
                     patch: CanonicalModel):
        self._guard_entity(entity_type)
        self._guard_write("update")
        data_in = self._mutation_data(entity_type, patch, for_update=True)
        if not data_in:
            raise ValidationError("empty patch: no fields set")
        data_in = {"id": str(external_id), **data_in}
        result = await self._mutate(entity_type, "Update", data_in)
        obj = result.get("object") or {}
        if obj.get("id") and len(obj) > 1:
            return self.from_vendor(entity_type, obj, "id")
        return await self.get(entity_type, external_id)

    async def delete(self, entity_type: str, external_id: str, *,
                     confirm: bool = False, dry_run: bool = False):
        kind = self._kind(entity_type)
        if dry_run:
            return {"action": "delete", "entity_type": entity_type,
                    "external_id": str(external_id), "dry_run": True,
                    "endpoint": f"{self._endpoint()} {kind}Delete"}
        self._guard_write("delete")
        if not confirm:
            raise ValidationError("delete requires confirm=True (or dry_run=True)")
        query = (f"mutation NetsotDelete($data: {kind}DeleteInput!) {{ "
                 f"{kind}Delete(data: $data) {{ ok }} }}")
        data = await self._graphql(query, {"data": {"id": str(external_id)}},
                                   idempotent=False)
        result = data.get(f"{kind}Delete") or {}
        if result.get("ok") is False:
            raise NetsotError(f"infrahub {kind}Delete returned ok=false")
        return {"deleted": True, "entity_type": entity_type,
                "external_id": str(external_id)}
