"""BMC Helix CMDB adapter (CMDB REST API). Group C, docs_synthetic,
experimental (matches registry state).

Official BMC docs crawled 2026-12-16 (docs.bmc.com "Endpoints in the REST
API", ac2002; docs.helixops.ai CDM/datasets pages) confirm:
- instance endpoints shaped /{datasetId}/{namespace}/{className} and
  /{datasetId}/{namespace}/{className}/{instanceId} under the CMDB REST
  base (classqueries example shows the /cmdb/v1.0 prefix);
- list query params offset (default "0"), limit (default "500"),
  qualification, attributes, sort, num_matches;
- instance object {instance_id, class_name_key{name,namespace}, dataset_id,
  attributes{...}} and list envelope {instances:[...], num_matches};
- create returns {instance_ids:[...]}; CDM namespace BMC.CORE, classes like
  BMC_ComputerSystem; production dataset BMC.ASSET.

NOT confirmed in the crawled official pages: the exact auth header scheme
for the CMDB REST API (AR-JWT is widely used for Helix/AR REST but was only
seen in third-party sources) and a login/logout flow. This adapter therefore
accepts an operator-supplied JWT via config.token and sends it as
"Authorization: AR-JWT <token>" (flagged assumption in
docs/vendors/group-c.md); it does not invent a login call. Writes go to the
configured dataset (config.options["dataset"], default BMC.ASSET — the
documented production dataset; operators should point writes at a sandbox/
discovery dataset and reconcile, per BMC guidance).

Entity -> CDM class: configurationitem=BMC_BaseElement (or ci_class),
device=BMC_ComputerSystem, site=BMC_PhysicalLocation, ipaddress=
BMC_IPEndpoint. Attribute names (Name, SerialNumber, ...) follow CDM
conventions; unverified per-class attribute sets are an assumption.
Normalization: YAML engine only, over the flattened attributes dict.
"""
from __future__ import annotations

from typing import Any
from urllib.parse import quote

from ..capabilities import (ConsistencyModel, ImplementationState,
                            UpdateSemantics, VerificationTier)
from ..errors import NotFound, ValidationError
from ..models import CanonicalModel, Completeness, ListResult
from ._common import RestCollectionAdapter

CLASSES = {
    "configurationitem": "BMC_BaseElement",
    "device": "BMC_ComputerSystem",
    "site": "BMC_PhysicalLocation",
    "ipaddress": "BMC_IPEndpoint",
}
BASE = "api/cmdb/v1.0/instances"


class BmcHelixAdapter(RestCollectionAdapter):
    registry_id = "bmc.helix_cmdb"
    product = "BMC Helix CMDB"
    transport_name = "rest"
    profiles = ("cmdb",)
    version_range = "docs_synthetic (CMDB REST v1.0; see docs/vendors/group-c.md)"
    verification_tier = VerificationTier.DOCS_SYNTHETIC
    implementation_state = ImplementationState.EXPERIMENTAL
    docs_url = "https://docs.bmc.com/"
    read_only = False
    update_semantics = UpdateSemantics.PATCH
    consistency = ConsistencyModel.UNKNOWN
    pagination_style = "offset"                # offset/limit, num_matches
    notes = (
        "experimental: auth header (AR-JWT) is a flagged assumption; "
        "operator supplies JWT via config.token, no login flow invented",
        "writes target config.options['dataset'] (default BMC.ASSET); "
        "prefer a sandbox/discovery dataset + reconciliation",
        "per-class CDM attribute names are assumptions to verify live",
    )
    ENTITY_PATHS = {e: f"{BASE}/{{dataset}}/BMC.CORE/{c}"
                    for e, c in CLASSES.items()}
    ID_FIELD = "instance_id"
    DEFAULT_MAPPING = {
        "mapping_version": 1,
        "adapter": "bmc.helix_cmdb",
        "entities": {
            "configurationitem": {
                "fields": {
                    "Name": "name",
                    "ShortDescription": "description",
                },
                "extensions_allowlist": ["DatasetId", "ClassId",
                                         "ReconciliationIdentity"],
            },
            "device": {
                "fields": {
                    "Name": "name",
                    "SerialNumber": "serial",
                    "AssetID": "asset_tag",
                    "ShortDescription": "description",
                },
                "extensions_allowlist": ["DatasetId", "HostName", "Domain",
                                         "PrimaryCapability"],
            },
            "site": {
                "fields": {
                    "Name": "name",
                    "Address": "physical_address",
                    "ShortDescription": "description",
                },
                "extensions_allowlist": ["DatasetId", "City", "StateProvince",
                                         "Country"],
            },
            "ipaddress": {
                "fields": {
                    "Address": "address",
                    "Name": "dns_name",
                    "ShortDescription": "description",
                },
                "extensions_allowlist": ["DatasetId", "SubnetMask", "AddressType"],
            },
        },
    }

    # -- config / auth -------------------------------------------------------
    @property
    def _dataset(self) -> str:
        return str(self.config.options.get("dataset", "BMC.ASSET"))

    @property
    def _namespace(self) -> str:
        return str(self.config.options.get("namespace", "BMC.CORE"))

    def _class_for(self, entity_type: str,
                   entity: CanonicalModel | None = None) -> str:
        if entity_type == "configurationitem" and entity is not None:
            ci_class = getattr(entity, "ci_class", None)
            if ci_class:
                return str(ci_class)
        return CLASSES[entity_type]

    def _path(self, entity_type: str,
              entity: CanonicalModel | None = None) -> str:
        return (f"{BASE}/{quote(self._dataset, safe='')}/"
                f"{quote(self._namespace, safe='')}/"
                f"{quote(self._class_for(entity_type, entity), safe='')}")

    def auth_headers(self) -> dict[str, str]:
        token = self.config.resolve_token()
        if token:                      # AR-JWT assumption (see module doc)
            return {"Authorization": f"AR-JWT {token}"}
        return {}                      # else transport Basic, if configured

    # -- normalization over flattened attributes ------------------------------
    def _from_instance(self, entity_type: str, inst: dict) -> CanonicalModel:
        attrs = dict(inst.get("attributes") or {})
        attrs = {k: v for k, v in attrs.items() if v not in ("", None)}
        obj = self.from_vendor(entity_type, attrs, self.ID_FIELD)
        obj.external_id = (str(inst["instance_id"])
                           if inst.get("instance_id") is not None else None)
        key = inst.get("class_name_key") or {}
        if entity_type == "configurationitem" and key.get("name"):
            obj.ci_class = key["name"]
        obj.extensions = {**obj.extensions,
                          "bmc.dataset_id": inst.get("dataset_id"),
                          "bmc.namespace": key.get("namespace")}
        return obj

    async def health(self) -> dict[str, Any]:
        await self.http.request_json(
            "GET", self._path("configurationitem"),
            params={"limit": 1, "offset": 0}, headers=self.auth_headers())
        return {"product": self.registry_id, "version": None,
                "dataset": self._dataset,
                "note": "CMDB REST reachable; version not exposed by probe",
                "verification_tier": self.verification_tier.value,
                "live_verified": False}

    # -- CRUD ------------------------------------------------------------------
    async def list(self, entity_type: str,
                   filters: dict | None = None) -> ListResult:
        self._guard_entity(entity_type)
        filters = dict(filters or {})
        limit = int(filters.pop("limit", self.config.page_size))
        offset = int(filters.pop("offset", 0))
        items: list[CanonicalModel] = []
        total: int | None = None
        while True:
            data = await self.http.request_json(
                "GET", self._path(entity_type),
                params={**filters, "limit": limit, "offset": offset,
                        "num_matches": "true"},
                headers=self.auth_headers()) or {}
            rows = data.get("instances") or []
            if data.get("num_matches") is not None:
                total = int(data["num_matches"])
            items.extend(self._from_instance(entity_type, r) for r in rows)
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
        data = await self.http.request_json(
            "GET", f"{self._path(entity_type)}/{quote(str(external_id), safe='')}",
            headers=self.auth_headers()) or {}
        rows = data.get("instances") or ([data] if data.get("instance_id") else [])
        if not rows:
            raise NotFound(f"bmc.helix_cmdb: {entity_type} {external_id} not found")
        return self._from_instance(entity_type, rows[0])

    def _instance_body(self, entity_type: str, entity: CanonicalModel,
                       *, instance_id: str | None = None,
                       for_update: bool = False) -> dict:
        attributes = self.to_vendor(entity_type, entity, for_update=for_update)
        if not attributes:
            raise ValidationError("empty payload: no fields set")
        inst: dict[str, Any] = {
            "class_name_key": {"name": self._class_for(entity_type, entity),
                               "namespace": self._namespace},
            "dataset_id": self._dataset,
            "attributes": attributes,
        }
        if instance_id is not None:
            inst["instance_id"] = instance_id
        return {"instances": [inst]}

    async def create(self, entity_type: str,
                     entity: CanonicalModel) -> CanonicalModel:
        self._guard_entity(entity_type)
        self._guard_write("create")
        data = await self.http.request_json(
            "POST", self._path(entity_type, entity),
            json=self._instance_body(entity_type, entity),
            headers=self.auth_headers()) or {}
        ids = data.get("instance_ids") or []
        if ids:
            return await self.get(entity_type, str(ids[0]))
        out = entity.model_copy(deep=True)
        return out

    async def update(self, entity_type: str, external_id: str,
                     patch: CanonicalModel) -> CanonicalModel:
        self._guard_entity(entity_type)
        self._guard_write("update")
        await self.http.request_json(
            "PATCH",
            f"{self._path(entity_type, patch)}/{quote(str(external_id), safe='')}",
            json=self._instance_body(entity_type, patch,
                                     instance_id=str(external_id),
                                     for_update=True),
            headers=self.auth_headers())
        return await self.get(entity_type, external_id)

    async def delete(self, entity_type: str, external_id: str, *,
                     confirm: bool = False, dry_run: bool = False):
        self._guard_entity(entity_type)
        path = f"{self._path(entity_type)}/{quote(str(external_id), safe='')}"
        if dry_run:
            return {"action": "delete", "entity_type": entity_type,
                    "external_id": str(external_id), "dry_run": True,
                    "endpoint": path}
        self._guard_write("delete")
        if not confirm:
            raise ValidationError("delete requires confirm=True (or dry_run=True)")
        await self.http.request("DELETE", path, headers=self.auth_headers())
        return {"deleted": True, "entity_type": entity_type,
                "external_id": str(external_id)}
