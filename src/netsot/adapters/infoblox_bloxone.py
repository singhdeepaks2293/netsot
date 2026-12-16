"""Infoblox BloxOne DDI / Universal DDI adapter (Group B, DDI).

Docs basis (accessed 2026-12-16, see docs/vendors/group-b.md): BloxOne
DDI API Guide (Infoblox Confluence) — base https://csp.infoblox.com,
``Authorization: Token <api-key>``, paths ``api/ddi/v1/<app>/<object>``
(e.g. ipam/subnet, dhcp/fixed_address confirmed by guide examples) —
and the published Swagger at csp.infoblox.com/apidoc (DnsData service:
dns/record CRUD, _limit/_offset/_filter/_page_token paging params,
{result: ...} / {results: [...]} envelopes, record fields
absolute_name_spec/type/rdata/ttl/zone/comment).

Assumptions flagged in group-b.md: ipam/address_space, ipam/address and
ipam/range collection names and their field names follow the same
Ipamsvc naming as the confirmed ipam/subnet + dhcp/fixed_address; the
Ipamsvc Swagger was not separately crawled. Subnet address+cidr are
split fields in the vendor model, so prefix CIDR is joined/split as
transport shaping around the YAML engine (documented, not hidden).

Auth: config.token = CSP API key, config.auth_scheme="Token" (the
transport default). Writes are docs_synthetic-gated by the base class.
"""
from __future__ import annotations

from typing import Any

from ..capabilities import UpdateSemantics
from ..errors import NetsotError, NotSupported, ValidationError
from ..models import CanonicalModel, Completeness, ListResult
from ._common import RestCollectionAdapter

ENTITY_PATHS = {
    "prefix": "api/ddi/v1/ipam/subnet",
    "vrf": "api/ddi/v1/ipam/address_space",
    "ipaddress": "api/ddi/v1/ipam/address",
    "iprange": "api/ddi/v1/ipam/range",
    "dhcpreservation": "api/ddi/v1/dhcp/fixed_address",
    "dnszone": "api/ddi/v1/dns/auth_zone",
    "dnsrecord": "api/ddi/v1/dns/record",
}


def _entity(fields, allowlist=("tags",)):
    # tags is a dict container; PATCH replace-vs-merge unverified, so
    # replace_dict (fetch-then-merge) is the safe declared semantics.
    return {"dict_merge": "replace_dict", "fields": fields,
            "extensions_allowlist": list(allowlist)}


DEFAULT_MAPPING = {
    "mapping_version": 1,
    "adapter": "infoblox.bloxone",
    "model_version": "0.1.0",
    "vendor_version_range": "Universal DDI api/ddi/v1",
    "entities": {
        "prefix": _entity({
            "address": "prefix",          # joined with cidr in from_vendor
            "comment": {"canonical": "description", "clear_value": ""},
            "space": {"canonical": "vrf", "ref": "vrf"},
        }, allowlist=("tags", "name", "cidr")),
        "vrf": _entity({
            "name": "name",
            "comment": {"canonical": "description", "clear_value": ""},
        }),
        "ipaddress": _entity({
            "address": "address",
            "name": "dns_name",
            "comment": {"canonical": "description", "clear_value": ""},
            "space": {"canonical": "vrf", "ref": "vrf"},
        }),
        "iprange": _entity({
            "start": "start_address",
            "end": "end_address",
            "comment": {"canonical": "description", "clear_value": ""},
            "space": {"canonical": "vrf", "ref": "vrf"},
        }, allowlist=("tags", "name", "subnet")),
        "dhcpreservation": _entity({
            "address": "ip_address",
            "match_value": "mac_address",
            "name": "hostname",
            "comment": {"canonical": "description", "clear_value": ""},
        }, allowlist=("tags", "match_type", "space", "subnet")),
        "dnszone": _entity({
            "fqdn": "name",
            "view": "view",
            "comment": {"canonical": "description", "clear_value": ""},
        }, allowlist=("tags", "primary_type")),
        "dnsrecord": _entity({
            "absolute_name_spec": "name",
            "type": "record_type",
            "rdata.address": "value",     # A/AAAA only; see to_vendor guard
            "ttl": "ttl",
            "zone": {"canonical": "zone", "ref": "dnszone"},
            "comment": {"canonical": "description", "clear_value": ""},
        }, allowlist=("tags", "rdata", "name_in_zone", "view")),
    },
}


class InfobloxBloxOneAdapter(RestCollectionAdapter):
    registry_id = "infoblox.bloxone"
    product = "Infoblox BloxOne DDI"
    transport_name = "rest"
    profiles = ("core", "ddi")
    version_range = "Universal DDI api/ddi/v1 docs_synthetic"
    docs_url = "https://infoblox-docs.atlassian.net/wiki/spaces/BloxOneDDI/pages/186745633/BloxOne+DDI+API+Guide"
    update_semantics = UpdateSemantics.PATCH
    pagination_style = "offset"            # _limit/_offset (+ _page_token)
    ENTITY_PATHS = ENTITY_PATHS
    DEFAULT_MAPPING = DEFAULT_MAPPING
    ID_FIELD = "id"
    notes = (
        "auth: Authorization: Token <CSP API key> (config.token, scheme Token)",
        "prefix CIDR joined/split from vendor address+cidr split fields",
        "dnsrecord value maps rdata.address (A/AAAA only)",
        "dhcpreservation assumes match_type=MAC_ADDRESS on create",
        "ipam/address_space|address|range paths assumed (see group-b.md)",
    )

    # -- transport shaping around the YAML engine --------------------------
    def from_vendor(self, entity_type, payload, id_field=None):
        if entity_type == "prefix" and isinstance(payload, dict):
            address, cidr = payload.get("address"), payload.get("cidr")
            if address and cidr is not None and "/" not in str(address):
                payload = {**payload, "address": f"{address}/{cidr}"}
        return super().from_vendor(entity_type, payload,
                                   id_field or self.ID_FIELD)

    def to_vendor(self, entity_type, entity, *, for_update=False,
                  existing_payload=None):
        if entity_type == "dnsrecord" and entity.value is not None \
                and entity.record_type not in (None, "A", "AAAA"):
            raise NotSupported(
                "infoblox.bloxone dnsrecord value maps rdata.address "
                f"(A/AAAA only); record_type={entity.record_type!r} "
                "needs raw_request with type-specific rdata")
        payload = super().to_vendor(entity_type, entity,
                                    for_update=for_update,
                                    existing_payload=existing_payload)
        if entity_type == "prefix" and isinstance(payload.get("address"), str) \
                and "/" in payload["address"]:
            address, _, cidr = payload["address"].partition("/")
            payload["address"] = address
            payload["cidr"] = int(cidr)
        if entity_type == "dhcpreservation" and not for_update \
                and "match_value" in payload:
            payload.setdefault("match_type", "MAC_ADDRESS")
        return payload

    # -- paging: _limit/_offset until a short page (no total in envelope) --
    async def list(self, entity_type: str,
                   filters: dict | None = None) -> ListResult:
        self._guard_entity(entity_type)
        items: list[CanonicalModel] = []
        offset = 0
        while True:
            params = {"_limit": self.config.page_size, "_offset": offset,
                      **(filters or {})}
            try:
                data = await self.http.request_json(
                    "GET", self.ENTITY_PATHS[entity_type], params=params,
                    headers=self.auth_headers())
            except NetsotError as e:
                if not items or type(e).__name__ in (
                        "OriginViolation", "AuthError", "PermissionDenied"):
                    raise
                return ListResult(items=items,
                                  completeness=Completeness.PARTIAL)
            rows, _total, _next = self.extract_list(data)
            items.extend(self.from_vendor(entity_type, r, self.ID_FIELD)
                         for r in rows)
            if len(rows) < self.config.page_size:
                break
            offset += len(rows)
        return ListResult(items=items, total_count=None,
                          completeness=Completeness.COMPLETE)

    async def search(self, entity_type: str, query: str) -> ListResult:
        escaped = query.replace('"', '\\"')
        return await self.list(entity_type,
                               {"_filter": f'comment~"{escaped}"'})
