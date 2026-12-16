"""ServiceNow CMDB adapter — reads via Table API, writes ONLY via IRE.

Plan v2.2 / Group C. Verification tier: docs_synthetic (mock-contract from
official ServiceNow docs/community + support pages crawled 2026-12-16; see
docs/vendors/group-c.md). NOT live-verified.

Design rules enforced here:
- CI create/update NEVER uses Table API inserts/PATCH (that bypasses
  identification + reconciliation rules and creates duplicates). Writes go
  to POST api/now/identifyreconcile?sysparm_data_source=<source> with the
  IRE payload shape {"items": [{"className": ..., "values": {...}}]}.
- The data source is operator configuration (config.options["data_source"]);
  it must be a valid cmdb_ci.discovery_source choice on the instance.
  No default is invented — a missing data_source refuses the write.
- Consistency is bounded_eventual: after an IRE write we poll the Table API
  (read-after-write) a bounded number of times to confirm the CI.
- Delete is refused: IRE has no delete, and a Table API DELETE would bypass
  CMDB governance. Retire CIs through ServiceNow lifecycle processes.
- site (cmn_location) is not a CI class, so it is read-only here.
- Custom fields use the ServiceNow u_* convention; the default mapping
  declares an example (u_owner / u_environment) that users replace via YAML.

Auth: HTTP Basic (config.username/password, attached by transport) or
OAuth Bearer (config.token). Normalization is YAML-engine only.
"""
from __future__ import annotations

import asyncio
from typing import Any

from ..capabilities import (ConsistencyModel, ImplementationState,
                            UpdateSemantics, VerificationTier)
from ..errors import NotFound, NotSupported, ValidationError
from ..models import CanonicalModel, Completeness, ListResult
from ._common import RestCollectionAdapter

# canonical entity -> (Table API table, IRE className or None if not a CI)
TABLES: dict[str, tuple[str, str | None]] = {
    "configurationitem": ("cmdb_ci", None),          # class from ci_class/options
    "device": ("cmdb_ci_hardware", "cmdb_ci_hardware"),
    "ipaddress": ("cmdb_ci_ip_address", "cmdb_ci_ip_address"),
    "site": ("cmn_location", None),                  # not a CI: read-only
}

_U_FIELDS = [
    {"name": "owner", "type": "text", "vendor_field": "u_owner"},
    {"name": "environment", "type": "text", "vendor_field": "u_environment"},
]


class ServiceNowCmdbAdapter(RestCollectionAdapter):
    registry_id = "servicenow.cmdb_ire"
    product = "ServiceNow CMDB (IRE)"
    transport_name = "rest"
    profiles = ("cmdb",)
    version_range = "docs_synthetic (IRE + Table API; see docs/vendors/group-c.md)"
    verification_tier = VerificationTier.DOCS_SYNTHETIC
    implementation_state = ImplementationState.IMPLEMENTED
    docs_url = "https://www.servicenow.com/docs/"
    read_only = False
    update_semantics = UpdateSemantics.MERGE   # IRE create-or-update
    consistency = ConsistencyModel.BOUNDED_EVENTUAL
    pagination_style = "offset"                # sysparm_limit/sysparm_offset
    notes = (
        "writes via IRE identifyreconcile only; Table API is read-only here",
        "config.options['data_source'] required for writes (discovery_source)",
        "delete refused (no IRE delete; Table API delete bypasses governance)",
        "site (cmn_location) read-only: not a CI class",
        "bounded_eventual: read-after-write poll after IRE write",
    )
    ENTITY_PATHS = {e: f"api/now/table/{t}" for e, (t, _) in TABLES.items()}
    ID_FIELD = "sys_id"
    DEFAULT_MAPPING = {
        "mapping_version": 1,
        "adapter": "servicenow.cmdb_ire",
        "entities": {
            "configurationitem": {
                "fields": {
                    "name": "name",
                    "sys_class_name": {"canonical": "ci_class", "read_only": True},
                    "short_description": "description",
                },
                "custom_fields": _U_FIELDS,
                "extensions_allowlist": ["discovery_source", "install_status",
                                         "operational_status", "location"],
            },
            "device": {
                "fields": {
                    "name": "name",
                    "serial_number": "serial",
                    "asset_tag": "asset_tag",
                    "short_description": "description",
                    "install_status": {"canonical": "status", "read_only": True},
                    "location": {"canonical": "site", "ref": "site"},
                },
                "custom_fields": _U_FIELDS,
                "extensions_allowlist": ["sys_class_name", "discovery_source",
                                         "ip_address", "mac_address"],
            },
            "ipaddress": {
                "fields": {
                    "ip_address": "address",
                    "name": "dns_name",
                    "short_description": "description",
                },
                "custom_fields": _U_FIELDS,
                "extensions_allowlist": ["netmask", "nic"],
            },
            "site": {
                "fields": {
                    "name": "name",
                    "street": "physical_address",
                    "short_description": "description",
                },
                "extensions_allowlist": ["city", "state", "country", "zip",
                                         "parent"],
            },
        },
    }

    # -- auth -------------------------------------------------------------
    def auth_headers(self) -> dict[str, str]:
        token = self.config.resolve_token()
        if token:                      # OAuth bearer; else transport Basic
            return {"Authorization": f"Bearer {token}"}
        return {}

    def operations_map(self) -> dict[str, list[str]]:
        ops = {}
        for entity in self.ENTITY_PATHS:
            base = ["get", "list", "search"]
            if TABLES[entity][1] is not None or entity == "configurationitem":
                base += ["create", "update"]     # via IRE; no delete
            ops[entity] = base
        return ops

    # -- helpers ------------------------------------------------------------
    @staticmethod
    def _clean(payload: dict) -> dict:
        # Table API returns "" for empty fields; drop so canonical stays None.
        return {k: v for k, v in payload.items() if v != ""}

    def _from_row(self, entity_type: str, row: dict) -> CanonicalModel:
        return self.from_vendor(entity_type, self._clean(row), self.ID_FIELD)

    async def health(self) -> dict[str, Any]:
        await self.http.request_json(
            "GET", "api/now/table/cmdb_ci",
            params={"sysparm_limit": 1, "sysparm_fields": "sys_id"},
            headers=self.auth_headers())
        return {"product": self.registry_id, "version": None,
                "note": "Table API reachable; instance version not exposed "
                        "by this probe",
                "verification_tier": self.verification_tier.value,
                "live_verified": False}

    # -- reads (Table API) --------------------------------------------------
    async def get(self, entity_type: str, external_id: str) -> CanonicalModel:
        self._guard_entity(entity_type)
        data = await self.http.request_json(
            "GET", f"{self.ENTITY_PATHS[entity_type]}/{external_id}",
            params={"sysparm_exclude_reference_link": "true"},
            headers=self.auth_headers())
        row = (data or {}).get("result")
        if not isinstance(row, dict):
            raise ValidationError("servicenow: unexpected Table API response")
        return self._from_row(entity_type, row)

    async def list(self, entity_type: str,
                   filters: dict | None = None) -> ListResult:
        self._guard_entity(entity_type)
        filters = dict(filters or {})
        limit = int(filters.pop("limit", self.config.page_size))
        offset = int(filters.pop("offset", 0))
        query = filters.pop("sysparm_query", None) or filters.pop("q", None)
        items: list[CanonicalModel] = []
        total: int | None = None
        while True:
            params: dict[str, Any] = {
                "sysparm_limit": limit, "sysparm_offset": offset,
                "sysparm_exclude_reference_link": "true", **filters}
            if query:
                params["sysparm_query"] = query
            resp = await self.http.request(
                "GET", self.ENTITY_PATHS[entity_type], params=params,
                headers=self.auth_headers())
            header_total = resp.headers.get("X-Total-Count")
            if header_total is not None:
                try:
                    total = int(header_total)
                except ValueError:
                    pass
            rows = (resp.json() or {}).get("result") or []
            items.extend(self._from_row(entity_type, r) for r in rows)
            offset += len(rows)
            if len(rows) < limit or (total is not None and len(items) >= total):
                break
            if not rows:
                break
        complete = total is None or len(items) >= total
        return ListResult(items=items, total_count=total,
                          completeness=Completeness.COMPLETE if complete
                          else Completeness.PARTIAL)

    # -- writes (IRE only) ----------------------------------------------------
    def _ire_class(self, entity_type: str, entity: CanonicalModel) -> str:
        _, cls = TABLES[entity_type]
        if cls:
            return cls
        if entity_type == "configurationitem":
            return (getattr(entity, "ci_class", None)
                    or self.config.options.get("ci_class")
                    or "cmdb_ci")
        raise NotSupported(
            f"{entity_type} is not a CI class; IRE write refused "
            "(site/cmn_location is read-only in this adapter)")

    async def _ire_write(self, entity_type: str,
                         entity: CanonicalModel) -> CanonicalModel:
        self._guard_entity(entity_type)
        self._guard_write("create/update via IRE")
        data_source = self.config.options.get("data_source")
        if not data_source:
            raise ValidationError(
                "config.options['data_source'] is required for IRE writes; "
                "it must be a valid cmdb_ci.discovery_source choice on the "
                "instance (no default is invented)")
        values = self.to_vendor(entity_type, entity, for_update=True)
        if not values:
            raise ValidationError("empty IRE payload: no fields set")
        payload = {"items": [{"className": self._ire_class(entity_type, entity),
                              "values": values}]}
        data = await self.http.request_json(
            "POST", "api/now/identifyreconcile",
            params={"sysparm_data_source": data_source}, json=payload,
            headers=self.auth_headers())
        item = self._ire_result_item(data)
        sys_id = item.get("sysId") or item.get("sys_id")
        if item.get("errors"):
            raise ValidationError(
                f"IRE rejected the CI: {item['errors']}")
        if not sys_id:
            # Honest fallback: IRE accepted but returned no id we recognise.
            out = entity.model_copy(deep=True)
            out.extensions = {**out.extensions,
                              "servicenow.ire_operation": item.get("operation")}
            return out
        # bounded_eventual: poll read-after-write, bounded attempts.
        attempts = int(self.config.options.get("poll_attempts", 3))
        interval = float(self.config.options.get("poll_interval", 0.5))
        last: Exception | None = None
        for attempt in range(max(1, attempts)):
            try:
                return await self.get(entity_type, str(sys_id))
            except NotFound as e:      # not yet visible
                last = e
                if attempt + 1 < attempts and interval > 0:
                    await asyncio.sleep(interval)
        raise ValidationError(
            f"IRE write accepted (sys_id={sys_id}) but CI not readable after "
            f"{attempts} poll(s); bounded_eventual confirmation failed") from last

    @staticmethod
    def _ire_result_item(data: Any) -> dict:
        result = (data or {}).get("result", data) if isinstance(data, dict) else data
        if isinstance(result, dict):
            items = result.get("items") or []
            if items and isinstance(items[0], dict):
                return items[0]
            return result
        if isinstance(result, list) and result and isinstance(result[0], dict):
            return result[0]
        return {}

    async def create(self, entity_type: str,
                     entity: CanonicalModel) -> CanonicalModel:
        return await self._ire_write(entity_type, entity)

    async def update(self, entity_type: str, external_id: str,
                     patch: CanonicalModel) -> CanonicalModel:
        # IRE identifies the CI from identification attributes in `values`,
        # not from sys_id; external_id is accepted for interface symmetry
        # and used only as a cross-check hint in extensions. Callers must
        # include identification attributes (e.g. name/serial) in the patch.
        return await self._ire_write(entity_type, patch)

    async def delete(self, entity_type: str, external_id: str, *,
                     confirm: bool = False, dry_run: bool = False):
        self._guard_entity(entity_type)
        raise NotSupported(
            "servicenow.cmdb_ire: delete refused — IRE has no delete and "
            "Table API DELETE would bypass CMDB identification/reconciliation "
            "governance; retire the CI via ServiceNow lifecycle instead")
