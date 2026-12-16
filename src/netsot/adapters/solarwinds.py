"""SolarWinds Orion adapter (SWIS / SWQL). Group C, docs_synthetic,
experimental (matches registry state).

Official Orion SDK docs (solarwinds.github.io/OrionSDK, crawled 2026-12-16)
confirm: SWIS is the data-access layer with its own SQL-like SWQL; the
query interface is read-only; changes go through the Invoke interface
(entity verbs) or the generic CRUD interface operating on SWIS Uris
(Create returns the new Uri; Read/Update/Delete take Uris). REST shape
(from the SDK wiki as referenced by SolarWinds community, flagged in
docs/vendors/group-c.md): base https://<orion>:17778/SolarWinds/
InformationService/v3/Json/ (17774 on Orion Platform 2023.1+ per
third-party notes — the port is part of config.base_url, never hardcoded),
POST Query with {"query": ..., "parameters": {...}} returning
{"results": [...]}, POST Create/<EntityType>, POST <swis-uri> to update,
DELETE <swis-uri>, POST Invoke/<EntityType>/<Verb> with a JSON array body.
Auth: HTTP Basic with Orion account credentials (transport-attached).

Reads are SWQL POSTs marked idempotent=True so the transport may retry
them; writes are never auto-retried. SWQL is built only from fixed,
allowlisted entity/field tables below plus bound @parameters — caller
filters never interpolate into the query text.

Entities: device=Orion.Nodes, ipaddress=Orion.Nodes IPAddress projection
(read-only view of node IPs; creating an IP means creating a node),
configurationitem=Orion.Nodes as CI. No site entity (Orion has no site
concept in the base schema; groups/containers are not sites).
Creating a node needs monitoring properties (EngineID, ObjectSubType,
pollers...) beyond the canonical model: pass them via
config.options["node_create_defaults"] — nothing is invented here.
Normalization: YAML engine only.
"""
from __future__ import annotations

from typing import Any
from urllib.parse import quote

from ..capabilities import (ConsistencyModel, ImplementationState,
                            UpdateSemantics, VerificationTier)
from ..errors import NotFound, NotSupported, ValidationError
from ..models import CanonicalModel, Completeness, ListResult
from ._common import VendorAdapter

BASE = "SolarWinds/InformationService/v3/Json"

# canonical entity -> (SWIS entity type, SWQL select fields, id field)
ENTITIES: dict[str, tuple[str, tuple[str, ...], str]] = {
    "device": ("Orion.Nodes",
               ("NodeID", "Caption", "IPAddress", "Status", "Vendor",
                "MachineType", "SysName", "Uri"), "NodeID"),
    "configurationitem": ("Orion.Nodes",
                          ("NodeID", "Caption", "IPAddress", "Status",
                           "Vendor", "MachineType", "Uri"), "NodeID"),
    "ipaddress": ("Orion.Nodes",
                  ("NodeID", "Caption", "IPAddress", "Status", "Uri"),
                  "NodeID"),
}


class SolarWindsAdapter(VendorAdapter):
    registry_id = "solarwinds.swis"
    product = "SolarWinds (SWIS/SWQL)"
    transport_name = "swis"
    profiles = ("core",)
    version_range = "docs_synthetic (SWIS v3 Json; see docs/vendors/group-c.md)"
    verification_tier = VerificationTier.DOCS_SYNTHETIC
    implementation_state = ImplementationState.EXPERIMENTAL
    docs_url = "https://github.com/solarwinds/OrionSDK"
    read_only = False
    update_semantics = UpdateSemantics.PATCH
    consistency = ConsistencyModel.UNKNOWN
    pagination_style = "offset"      # SWQL WITH ROWS a TO b WITH TOTALROWS
    notes = (
        "base_url must include the SWIS port (17778 pre-2023.1, 17774 later)",
        "SWQL reads are POST Query with idempotent=True; writes via CRUD "
        "interface on SWIS Uris, Invoke for verbs",
        "ipaddress is a read-only projection of Orion.Nodes; no site entity",
        "node create needs config.options['node_create_defaults'] "
        "(EngineID/ObjectSubType/pollers are site-specific)",
    )
    ENTITY_PATHS = {e: f"{BASE}/Query" for e in ENTITIES}
    DEFAULT_MAPPING = {
        "mapping_version": 1,
        "adapter": "solarwinds.swis",
        "entities": {
            "device": {
                "fields": {
                    "Caption": "name",
                },
                "extensions_allowlist": ["IPAddress", "Status", "Vendor", "MachineType",
                                         "SysName", "Uri"],
            },
            "configurationitem": {
                "fields": {
                    "Caption": "name",
                    "MachineType": {"canonical": "ci_class", "read_only": True},
                },
                "extensions_allowlist": ["IPAddress", "Status", "Vendor", "Uri"],
            },
            "ipaddress": {
                "fields": {
                    "IPAddress": {"canonical": "address", "read_only": True},
                    "Caption": {"canonical": "dns_name", "read_only": True},
                },
                "extensions_allowlist": ["Uri", "Status"],
            },
        },
    }

    def operations_map(self) -> dict[str, list[str]]:
        ops = {}
        for entity in self.ENTITY_PATHS:
            base = ["get", "list", "search"]
            if entity != "ipaddress":
                base += ["create", "update", "delete"]
            ops[entity] = base
        return ops

    # -- SWQL plumbing ---------------------------------------------------------
    async def _query(self, swql: str,
                     parameters: dict | None = None) -> list[dict]:
        data = await self.http.request_json(
            "POST", f"{BASE}/Query",
            json={"query": swql, "parameters": parameters or {}},
            idempotent=True) or {}
        rows = data.get("results")
        if not isinstance(rows, list):
            raise ValidationError("solarwinds: unexpected Query response shape")
        return rows

    def _from_row(self, entity_type: str, row: dict) -> CanonicalModel:
        _, _, id_field = ENTITIES[entity_type]
        clean = {k: v for k, v in row.items() if v not in ("", None)}
        obj = self.from_vendor(entity_type, clean, id_field)
        if entity_type == "device" and row.get("Status") is not None:
            obj.status = str(row["Status"])   # numeric Orion status code
        if entity_type == "ipaddress" and row.get("Status") is not None:
            obj.status = str(row["Status"])
        return obj

    async def health(self) -> dict[str, Any]:
        await self._query("SELECT TOP 1 NodeID FROM Orion.Nodes")
        return {"product": self.registry_id, "version": None,
                "note": "SWIS Query reachable; Orion version not probed",
                "verification_tier": self.verification_tier.value,
                "live_verified": False}

    async def list(self, entity_type: str,
                   filters: dict | None = None) -> ListResult:
        self._guard_entity(entity_type)
        filters = dict(filters or {})
        limit = int(filters.pop("limit", self.config.page_size))
        offset = int(filters.pop("offset", 0))
        swis_type, fields, id_field = ENTITIES[entity_type]
        where, params = "", {}
        if filters.get("q"):
            where = " WHERE Caption LIKE @q"
            params["q"] = f"%{filters['q']}%"
        items: list[CanonicalModel] = []
        total: int | None = None
        while True:
            # SWQL row windows are 1-based: WITH ROWS a TO b WITH TOTALROWS
            swql = (f"SELECT {', '.join(fields)} FROM {swis_type}{where} "
                    f"ORDER BY {id_field} "
                    f"WITH ROWS {offset + 1} TO {offset + limit} "
                    f"WITH TOTALROWS")
            rows = await self._query(swql, params)
            for row in rows:
                if row.get("TotalRows") is not None:
                    total = int(row["TotalRows"])
            items.extend(self._from_row(entity_type, r) for r in rows)
            offset += len(rows)
            if not rows or len(rows) < limit:
                break
            if total is not None and len(items) >= total:
                break
        complete = total is None or len(items) >= total
        return ListResult(items=items, total_count=total,
                          completeness=Completeness.COMPLETE if complete
                          else Completeness.PARTIAL)

    async def get(self, entity_type: str, external_id: str) -> CanonicalModel:
        self._guard_entity(entity_type)
        swis_type, fields, id_field = ENTITIES[entity_type]
        if not str(external_id).isdigit():
            raise ValidationError(
                f"solarwinds NodeID must be numeric, got {external_id!r}")
        rows = await self._query(
            f"SELECT {', '.join(fields)} FROM {swis_type} "
            f"WHERE {id_field} = @id", {"id": int(external_id)})
        if not rows:
            raise NotFound(f"solarwinds: {entity_type} {external_id} not found")
        return self._from_row(entity_type, rows[0])

    async def _uri_for(self, entity_type: str, external_id: str) -> str:
        obj = await self.get(entity_type, external_id)
        uri = obj.extensions.get("solarwinds.swis.Uri")
        if not uri:
            raise ValidationError(
                "solarwinds: node Uri not returned by SWQL; cannot address "
                "CRUD update/delete")
        return str(uri)

    # -- writes (CRUD interface / Invoke) --------------------------------------
    async def create(self, entity_type: str,
                     entity: CanonicalModel) -> CanonicalModel:
        self._guard_entity(entity_type)
        self._guard_write("create")
        if entity_type == "ipaddress":
            raise NotSupported(
                "solarwinds ipaddress is a read-only Orion.Nodes projection; "
                "create a device (node) instead")
        payload = dict(self.config.options.get("node_create_defaults") or {})
        payload.update(self.to_vendor(entity_type, entity))
        if not payload:
            raise ValidationError("empty create payload: no fields set")
        data = await self.http.request_json(
            "POST", f"{BASE}/Create/Orion.Nodes", json=payload)
        # Create returns the new entity Uri (string) per SDK docs.
        uri = data if isinstance(data, str) else (data or {}).get("Uri")
        node_id = None
        if uri and "NodeID=" in str(uri):
            node_id = str(uri).rsplit("NodeID=", 1)[1].split("/")[0]
        if node_id and node_id.isdigit():
            return await self.get(entity_type, node_id)
        out = entity.model_copy(deep=True)
        out.extensions = {**out.extensions, "solarwinds.swis.Uri": uri}
        return out

    async def update(self, entity_type: str, external_id: str,
                     patch: CanonicalModel) -> CanonicalModel:
        self._guard_entity(entity_type)
        self._guard_write("update")
        if entity_type == "ipaddress":
            raise NotSupported(
                "solarwinds ipaddress is a read-only Orion.Nodes projection")
        payload = self.to_vendor(entity_type, patch, for_update=True)
        if not payload:
            raise ValidationError("empty patch: no fields set")
        uri = await self._uri_for(entity_type, external_id)
        await self.http.request_json(
            "POST", f"{BASE}/{quote(uri, safe=':/=')}", json=payload)
        return await self.get(entity_type, external_id)

    async def delete(self, entity_type: str, external_id: str, *,
                     confirm: bool = False, dry_run: bool = False):
        self._guard_entity(entity_type)
        if dry_run:
            return {"action": "delete", "entity_type": entity_type,
                    "external_id": str(external_id), "dry_run": True,
                    "endpoint": f"{BASE}/<swis-uri for NodeID={external_id}>"}
        self._guard_write("delete")
        if entity_type == "ipaddress":
            raise NotSupported(
                "solarwinds ipaddress is a read-only Orion.Nodes projection")
        if not confirm:
            raise ValidationError("delete requires confirm=True (or dry_run=True)")
        uri = await self._uri_for(entity_type, external_id)
        await self.http.request("DELETE", f"{BASE}/{quote(uri, safe=':/=')}")
        return {"deleted": True, "entity_type": entity_type,
                "external_id": str(external_id)}

    async def invoke(self, entity_type_name: str, verb: str,
                     *args: Any) -> Any:
        """SWIS Invoke interface: POST Invoke/<EntityType>/<Verb>, JSON array
        body of verb arguments. Write-gated like any other mutation."""
        self._guard_write(f"invoke {entity_type_name}.{verb}")
        return await self.http.request_json(
            "POST",
            f"{BASE}/Invoke/{quote(entity_type_name, safe='.')}/"
            f"{quote(verb, safe='')}",
            json=list(args))
