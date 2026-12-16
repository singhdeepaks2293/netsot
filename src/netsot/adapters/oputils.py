"""ManageEngine OpUtils adapter (REST). Group C, docs_synthetic,
experimental (matches registry state).

Official OpUtils API help (manageengine.com/products/oputils/help/
oputils-api.html, crawled 2026-12-16) confirms:
- API key mandatory for every request, unique per user; REST API access
  must be enabled for the user (TFA may apply). The key is documented as
  the apiKey query parameter; the OpUtils 12.9 readme (also official)
  says apiKey-in-request-parameter is being deprecated in favour of the
  apiKey request header — so this adapter sends the header by default
  (keeps the secret out of URLs/logs) and only uses the query parameter
  when config.options["api_key_in_query"]=True for older builds.
- JSON output; GET retrieve / POST create+actions / PUT update / DELETE.
- IPAM: GET api/json/ipam/getAllSubnetSummary?rows=&page= (rows/page
  pagination, {total, records, page, rows:[{subnetid,
  subnet-address-cidr, subnet-name, subnet-description, ...}], status}),
  GET api/json/ipam/getAllAddresses?rows=&page= ({total, records, page,
  rows:[{resource-id, ip-address, status, reserved-status, ip-to-dns,
  ...}]}), POST api/json/ipam/addSubnet, POST updateIPState
  (markAs=Reserved/UnReserved/Available/Transient/Used, IPADDRESS=...),
  POST updateIPDetails.
- Switch Port Mapper: GET api/json/spm/getAllSwitchesSummary
  (rows:[{switch-id, system-name, switch-name, ip-address, ...}]),
  GET api/json/spm/getSwitchSummary?switchIP=, POST api/json/spm/addSwitch.

Entities: prefix=subnets, ipaddress=IPAM addresses, device=SPM switches,
configurationitem=SPM switches as CIs. No site entity (IPAM groups are not
sites). Writes are the documented action endpoints only: addSubnet
(prefix create), addSwitch (device/CI create; needs a credential name from
config.options["credential_names"] — never invented), updateIPState
(ipaddress update of status). Other create/update/delete combinations are
refused rather than fabricated. Field names contain hyphens
("ip-address"); the YAML path grammar allows them.
Normalization: YAML engine only.
"""
from __future__ import annotations

import ipaddress
from typing import Any

from ..capabilities import (ConsistencyModel, ImplementationState,
                            UpdateSemantics, VerificationTier)
from ..errors import NotFound, NotSupported, ValidationError
from ..models import CanonicalModel, Completeness, ListResult
from ._common import RestCollectionAdapter

# canonical entity -> (list endpoint, id field in rows)
ENDPOINTS: dict[str, tuple[str, str]] = {
    "prefix": ("api/json/ipam/getAllSubnetSummary", "subnetid"),
    "ipaddress": ("api/json/ipam/getAllAddresses", "resource-id"),
    "device": ("api/json/spm/getAllSwitchesSummary", "switch-id"),
    "configurationitem": ("api/json/spm/getAllSwitchesSummary", "switch-id"),
}
IP_STATES = {"Reserved", "UnReserved", "Available", "Transient", "Used"}


class OpUtilsAdapter(RestCollectionAdapter):
    registry_id = "manageengine.oputils"
    product = "ManageEngine OpUtils"
    transport_name = "rest"
    profiles = ("core",)
    version_range = "docs_synthetic (OpUtils REST; see docs/vendors/group-c.md)"
    verification_tier = VerificationTier.DOCS_SYNTHETIC
    implementation_state = ImplementationState.EXPERIMENTAL
    docs_url = "https://www.manageengine.com/products/oputils/"
    read_only = False
    update_semantics = UpdateSemantics.MERGE   # action endpoints, partial
    consistency = ConsistencyModel.UNKNOWN
    pagination_style = "offset"                # rows/page
    notes = (
        "apiKey header by default (12.9 deprecates query param); "
        "config.options['api_key_in_query']=True for older builds",
        "writes only via documented actions: addSubnet, addSwitch, "
        "updateIPState; other write combos refused",
        "addSwitch needs config.options['credential_names']",
        "no site entity (IPAM groups are not sites)",
    )
    ENTITY_PATHS = {e: p for e, (p, _) in ENDPOINTS.items()}
    DEFAULT_MAPPING = {
        "mapping_version": 1,
        "adapter": "manageengine.oputils",
        "entities": {
            "prefix": {
                "fields": {
                    "subnet-address-cidr": "prefix",
                    "subnet-description": "description",
                },
                "extensions_allowlist": ["subnet-name", "subnet-mask",
                                         "vlan-name", "group-name",
                                         "scan-status"],
            },
            "ipaddress": {
                "fields": {
                    "ip-address": "address",
                    "status": {"canonical": "status", "read_only": True},
                    "ip-to-dns": "dns_name",
                },
                "extensions_allowlist": ["mac-address", "reserved-status",
                                         "system-name", "device-type",
                                         "subnet-address", "owner"],
            },
            "device": {
                "fields": {
                    "system-name": "name",
                    "system-description": "description",
                    "scan-status": {"canonical": "status", "read_only": True},
                },
                "extensions_allowlist": ["switch-name", "ip-address",
                                         "mac-address", "switch-type",
                                         "system-location"],
            },
            "configurationitem": {
                "fields": {
                    "system-name": "name",
                    "switch-type": {"canonical": "ci_class", "read_only": True},
                    "system-description": "description",
                },
                "extensions_allowlist": ["switch-name", "ip-address",
                                         "mac-address", "scan-status"],
            },
        },
    }

    # -- auth ------------------------------------------------------------------
    def auth_headers(self) -> dict[str, str]:
        token = self.config.resolve_token()
        if token and not self.config.options.get("api_key_in_query"):
            return {"apiKey": token}
        return {}

    def _params(self, extra: dict | None = None) -> dict:
        params = dict(extra or {})
        token = self.config.resolve_token()
        if token and self.config.options.get("api_key_in_query"):
            params["apiKey"] = token
        return params

    def operations_map(self) -> dict[str, list[str]]:
        return {
            "prefix": ["get", "list", "search", "create"],
            "ipaddress": ["get", "list", "search", "update"],
            "device": ["get", "list", "search", "create"],
            "configurationitem": ["get", "list", "search", "create"],
        }

    def _from_row(self, entity_type: str, row: dict) -> CanonicalModel:
        _, id_field = ENDPOINTS[entity_type]
        clean = {k: v for k, v in row.items() if v not in ("", None)}
        return self.from_vendor(entity_type, clean, id_field)

    async def health(self) -> dict[str, Any]:
        await self.http.request_json(
            "GET", ENDPOINTS["prefix"][0],
            params=self._params({"rows": 1, "page": 1}),
            headers=self.auth_headers())
        return {"product": self.registry_id, "version": None,
                "note": "OpUtils REST reachable; version not exposed by probe",
                "verification_tier": self.verification_tier.value,
                "live_verified": False}

    # -- reads -------------------------------------------------------------------
    async def list(self, entity_type: str,
                   filters: dict | None = None) -> ListResult:
        self._guard_entity(entity_type)
        filters = dict(filters or {})
        rows_per_page = int(filters.pop("limit", self.config.page_size))
        page = int(filters.pop("page", 1))
        items: list[CanonicalModel] = []
        total: int | None = None
        while True:
            data = await self.http.request_json(
                "GET", ENDPOINTS[entity_type][0],
                params=self._params({**filters, "rows": rows_per_page,
                                     "page": page}),
                headers=self.auth_headers()) or {}
            if data.get("status") not in (None, "Success"):
                raise ValidationError(
                    f"oputils list failed: status={data.get('status')!r}")
            rows = data.get("rows") or []
            if data.get("records") is not None:
                try:
                    total = int(data["records"])
                except (TypeError, ValueError):
                    pass
            items.extend(self._from_row(entity_type, r) for r in rows)
            page += 1
            if not rows or len(rows) < rows_per_page:
                break
            if total is not None and len(items) >= total:
                break
        complete = total is None or len(items) >= total
        return ListResult(items=items, total_count=total,
                          completeness=Completeness.COMPLETE if complete
                          else Completeness.PARTIAL)

    async def get(self, entity_type: str, external_id: str) -> CanonicalModel:
        """No documented get-by-id for these collections; scan list pages
        (bounded by the list implementation) and match the id field."""
        self._guard_entity(entity_type)
        result = await self.list(entity_type)
        for item in result.items:
            if item.external_id == str(external_id):
                return item
        raise NotFound(f"oputils: {entity_type} {external_id} not found")

    # -- writes (documented actions only) -----------------------------------------
    async def create(self, entity_type: str,
                     entity: CanonicalModel) -> CanonicalModel:
        self._guard_entity(entity_type)
        self._guard_write("create")
        if entity_type == "prefix":
            if not entity.prefix:
                raise ValidationError("prefix.prefix is required for addSubnet")
            net = ipaddress.ip_network(entity.prefix, strict=False)
            params = {"addType": "manual",
                      "subnetAddress": str(net.network_address),
                      "subnetMask": str(net.netmask)}
            if entity.description:
                params["desc"] = entity.description
            data = await self.http.request_json(
                "POST", "api/json/ipam/addSubnet", params=self._params(params),
                headers=self.auth_headers()) or {}
            self._check_status(data, "addSubnet")
            # Re-read to return the server-side record (id assignment).
            result = await self.list("prefix")
            for item in result.items:
                if item.prefix and ipaddress.ip_network(
                        item.prefix, strict=False) == net:
                    return item
            out = entity.model_copy(deep=True)
            return out
        if entity_type in ("device", "configurationitem"):
            switch_ip = (entity.extensions or {}).get(
                "manageengine.oputils.ip-address") or entity.name
            if not switch_ip:
                raise ValidationError(
                    "addSwitch needs a switch IP/DNS: set name or "
                    "extensions['manageengine.oputils.ip-address']")
            credential = self.config.options.get("credential_names")
            if not credential:
                raise ValidationError(
                    "config.options['credential_names'] is required for "
                    "addSwitch (SNMP credential name; never invented)")
            params = {"switchIP": switch_ip, "addType": "manual",
                      "credentialNames": credential,
                      "arpDetails": "true", "sysDetails": "true",
                      "snmpPingSweepEnable": "false"}
            data = await self.http.request_json(
                "POST", "api/json/spm/addSwitch", params=self._params(params),
                headers=self.auth_headers()) or {}
            self._check_status(data, "addSwitch")
            out = entity.model_copy(deep=True)
            return out
        raise NotSupported(
            f"oputils create for {entity_type} has no documented action "
            "endpoint; refused rather than fabricated")

    async def update(self, entity_type: str, external_id: str,
                     patch: CanonicalModel) -> CanonicalModel:
        self._guard_entity(entity_type)
        self._guard_write("update")
        if entity_type != "ipaddress":
            raise NotSupported(
                f"oputils update for {entity_type} has no documented action "
                "endpoint in this adapter; refused rather than fabricated")
        current = await self.get("ipaddress", external_id)
        state = patch.status
        if not state:
            raise ValidationError(
                "ipaddress update via updateIPState needs status "
                f"(one of {sorted(IP_STATES)})")
        mark_as = next((s for s in IP_STATES
                        if s.lower() == str(state).lower()), None)
        if not mark_as:
            raise ValidationError(
                f"status {state!r} is not an OpUtils IP state "
                f"{sorted(IP_STATES)}")
        if not current.address:
            raise ValidationError("current IP record has no address")
        ip = str(ipaddress.ip_interface(current.address).ip)
        data = await self.http.request_json(
            "POST", "api/json/ipam/updateIPState",
            params=self._params({"markAs": mark_as, "IPADDRESS": ip}),
            headers=self.auth_headers()) or {}
        self._check_status(data, "updateIPState")
        return await self.get("ipaddress", external_id)

    async def delete(self, entity_type: str, external_id: str, *,
                     confirm: bool = False, dry_run: bool = False):
        self._guard_entity(entity_type)
        raise NotSupported(
            "oputils delete is not implemented: documented delete actions "
            "(deleteSubnets etc.) need live verification of their parameter "
            "shapes before they can be offered safely")

    @staticmethod
    def _check_status(data: dict, action: str):
        if isinstance(data, dict) and data.get("status") not in (None, "Success"):
            raise ValidationError(
                f"oputils {action} failed: status={data.get('status')!r}")
