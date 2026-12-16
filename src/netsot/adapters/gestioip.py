"""GestióIP adapter. Group D, docs_synthetic, EXPERIMENTAL.

Official API Guide v3.5 (gestioip.net, commercial API feature):
POST gestioip/api/api.cgi, form params request_type + client_name,
Basic auth (curl -u), output_type=json (default XML), no_csv=yes for
structured lists, limit/page pagination on listHosts/listNetworks.
Envelopes: {<op>Result: {error: "", Network|Host|vlan: {...}}} and
lists {listNetworksResult: {NetworkList: {Network: [...]}}}.
Identity: hosts/networks are addressed by IP (get external_id is the
IP / network address; the numeric id is kept in extensions), VLANs by
vlan_id. Write params use new_* names. See docs/vendors/group-d.md.
"""
from __future__ import annotations

import ipaddress
from typing import Any

from ..capabilities import (ConsistencyModel, ImplementationState,
                            UpdateSemantics, VerificationTier)
from ..errors import NetsotError, NotFound, ValidationError
from ..models import ENTITY_MODELS, CanonicalModel, Completeness, ListResult
from ._common import VendorAdapter

# entity -> (read, list, create, update, delete, result object key, list key)
OPS = {
    "prefix": ("readNetwork", "listNetworks", "createNetwork",
               "updateNetwork", "deleteNetwork", "Network", "NetworkList"),
    "ipaddress": ("readHost", "listHosts", "createHost",
                  "updateHost", "deleteHost", "Host", "HostList"),
    "vlan": ("readVlan", "listVlans", "createVlan",
             "updateVlan", "deleteVlan", "vlan", "VlanList"),
}


class GestioIpAdapter(VendorAdapter):
    registry_id = "gestioip"
    product = "GestióIP"
    transport_name = "rest"
    profiles = ("core",)
    version_range = "docs_synthetic (API Guide v3.5; see docs/vendors/group-d.md)"
    verification_tier = VerificationTier.DOCS_SYNTHETIC
    implementation_state = ImplementationState.EXPERIMENTAL
    docs_url = "https://www.gestioip.net/"
    read_only = False
    update_semantics = UpdateSemantics.PATCH
    consistency = ConsistencyModel.UNKNOWN
    pagination_style = "page"            # limit + page (0-based)
    notes = (
        "commercial API feature; form POST gestioip/api/api.cgi, Basic auth",
        "client_name from config.options['client_name'] (default DEFAULT)",
        "host/network identity is the IP address; vlan identity is vlan_id",
        "listVlans has no documented no_csv/pagination: CSV rows parsed, "
        "completeness UNKNOWN",
    )
    ENTITY_PATHS = {e: "gestioip/api/api.cgi" for e in OPS}
    DEFAULT_MAPPING = {
        "mapping_version": 1,
        "adapter": "gestioip",
        "entities": {
            "prefix": {
                "fields": {
                    "prefix_cidr": {"canonical": "prefix", "read_only": True},
                    "descr": "description",
                },
                "extensions_allowlist": ["id", "IP", "BM", "site", "cat",
                                         "comment", "ip_version"],
            },
            "ipaddress": {
                "fields": {
                    "IP": "address",
                    "hostname": "dns_name",
                    "descr": "description",
                },
                "extensions_allowlist": ["id", "site", "cat", "comment",
                                         "alive", "ip_version"],
            },
            "vlan": {
                "fields": {
                    "number": {"canonical": "vid", "transform": "int"},
                    "name": "name",
                    "comment": "description",
                },
                "extensions_allowlist": ["id", "provider"],
            },
        },
    }

    async def _call(self, request_type: str, params: dict,
                    *, idempotent: bool) -> dict:
        form = {"request_type": request_type,
                "client_name": str(self.config.options.get("client_name",
                                                           "DEFAULT")),
                "output_type": "json", **{k: str(v) for k, v in params.items()
                                          if v is not None}}
        resp = await self.http.request(
            "POST", "gestioip/api/api.cgi", data=form,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            idempotent=idempotent)
        data = resp.json()
        if isinstance(data, dict):
            for result in data.values():
                if isinstance(result, dict) and result.get("error"):
                    raise NetsotError(
                        f"gestioip {request_type} error: "
                        f"{str(result['error'])[:200]}")
        return data

    def _result(self, data: dict) -> dict:
        for result in data.values():
            if isinstance(result, dict):
                return result
        return {}

    def _prepare(self, entity_type: str, row: dict) -> dict:
        row = {k: v for k, v in row.items() if v != ""}
        # write responses echo new_* names; normalize to read names
        for k in list(row):
            if k.startswith("new_") and k[4:] not in row:
                row[k[4:]] = row.pop(k)
        if entity_type == "prefix" and row.get("IP") and row.get("BM"):
            row["prefix_cidr"] = f"{row['IP']}/{row['BM']}"
        return row

    def _from(self, entity_type: str, row: dict) -> CanonicalModel:
        row = self._prepare(entity_type, row)
        ext = row.get("id") if entity_type == "vlan" else row.get("IP")
        return self.from_vendor(entity_type, row, "id" if entity_type == "vlan"
                                else "IP") if ext is not None else \
            self.from_vendor(entity_type, row, "id")

    async def health(self) -> dict[str, Any]:
        data = await self._call("version", {}, idempotent=True)
        version = self._result(data).get("version")
        self._detected_version = str(version) if version else None
        return {"product": self.registry_id, "version": self._detected_version,
                "verification_tier": self.verification_tier.value,
                "live_verified": False}

    async def list(self, entity_type: str, filters: dict | None = None) -> ListResult:
        self._guard_entity(entity_type)
        _read, list_op, _c, _u, _d, obj_key, list_key = OPS[entity_type]
        params = dict(filters or {})
        if entity_type == "vlan":
            data = await self._call(list_op, params, idempotent=True)
            rows = self._result(data).get(list_key, {})
            raw = rows.get("Vlan", []) if isinstance(rows, dict) else []
            if isinstance(raw, (str, dict)):
                raw = [raw]
            items = []
            for entry in raw:
                if isinstance(entry, dict):
                    items.append(self._from(entity_type, entry))
                elif isinstance(entry, str):   # CSV: id,number,name,comment,...
                    parts = entry.split(",")
                    row = {"id": parts[0], "number": parts[1],
                           "name": parts[2] if len(parts) > 2 else "",
                           "comment": parts[3] if len(parts) > 3 else ""}
                    items.append(self._from(entity_type, row))
            return ListResult(items=items, total_count=len(items),
                              completeness=Completeness.UNKNOWN)
        limit = int(params.pop("limit", self.config.page_size))
        page = int(params.pop("page", 0))
        items = []
        while True:
            data = await self._call(
                list_op, {**params, "no_csv": "yes", "limit": limit,
                          "page": page}, idempotent=True)
            container = self._result(data).get(list_key, {})
            raw = container.get(obj_key, []) if isinstance(container, dict) else []
            if isinstance(raw, dict):
                raw = [raw]
            items.extend(self._from(entity_type, r) for r in raw
                         if isinstance(r, dict))
            if len(raw) < limit:
                break
            page += 1
        return ListResult(items=items, total_count=len(items),
                          completeness=Completeness.COMPLETE)

    async def get(self, entity_type: str, external_id: str) -> CanonicalModel:
        self._guard_entity(entity_type)
        read_op, _l, _c, _u, _d, obj_key, _lk = OPS[entity_type]
        if entity_type == "vlan":
            params = {"vlan_id": external_id}
        elif entity_type == "prefix":
            net = ipaddress.ip_network(str(external_id), strict=False) \
                if "/" in str(external_id) else None
            params = {"ip": str(net.network_address) if net else external_id}
            if net:
                params["BM"] = net.prefixlen
        else:
            params = {"ip": str(ipaddress.ip_interface(str(external_id)).ip)}
        data = await self._call(read_op, params, idempotent=True)
        row = self._result(data).get(obj_key)
        if not isinstance(row, dict) or not row:
            raise NotFound(f"gestioip {entity_type} {external_id!r} not found")
        return self._from(entity_type, row)

    def _write_params(self, entity_type: str, entity: CanonicalModel,
                      *, for_update: bool) -> dict:
        prefix_value = entity.prefix if entity_type == "prefix" else None
        if entity_type == "prefix" and "prefix" in entity.model_fields_set:
            kwargs = {k: getattr(entity, k) for k in entity.model_fields_set
                      if k not in ("prefix", "model_version", "external_id",
                                   "provenance", "extensions")}
            entity = ENTITY_MODELS[entity_type](**kwargs)
        fields = self.to_vendor(entity_type, entity, for_update=for_update)
        params: dict[str, Any] = {}
        if entity_type == "prefix":
            if prefix_value:
                net = ipaddress.ip_network(prefix_value, strict=False)
                params["ip"] = str(net.network_address)
                params["new_BM"] = net.prefixlen
            if fields.get("descr") is not None:
                params["new_descr"] = fields["descr"]
        elif entity_type == "ipaddress":
            if fields.get("IP"):
                params["ip"] = str(ipaddress.ip_interface(fields["IP"]).ip)
            if fields.get("hostname") is not None:
                params["new_hostname"] = fields["hostname"]
            if fields.get("descr") is not None:
                params["new_descr"] = fields["descr"]
        else:  # vlan
            if fields.get("number") is not None:
                params["new_number"] = fields["number"]
            if fields.get("name") is not None:
                params["new_name"] = fields["name"]
            if fields.get("comment") is not None:
                params["new_comment"] = fields["comment"]
        return params

    async def create(self, entity_type: str, entity: CanonicalModel) -> CanonicalModel:
        self._guard_entity(entity_type)
        self._guard_write("create")
        _r, _l, create_op, _u, _d, obj_key, _lk = OPS[entity_type]
        params = self._write_params(entity_type, entity, for_update=False)
        if entity_type == "ipaddress" and "new_hostname" not in params:
            raise ValidationError("gestioip createHost requires hostname "
                                  "(canonical dns_name)")
        data = await self._call(create_op, params, idempotent=False)
        row = self._result(data).get(obj_key, {})
        return self._from(entity_type, row if isinstance(row, dict) else {})

    async def update(self, entity_type: str, external_id: str,
                     patch: CanonicalModel) -> CanonicalModel:
        self._guard_entity(entity_type)
        self._guard_write("update")
        _r, _l, _c, update_op, _d, obj_key, _lk = OPS[entity_type]
        params = self._write_params(entity_type, patch, for_update=True)
        if entity_type == "vlan":
            params["vlan_id"] = external_id
        elif "ip" not in params:
            params["ip"] = str(external_id).split("/")[0]
        if len(params) <= 1:
            raise ValidationError("empty patch: no fields set")
        data = await self._call(update_op, params, idempotent=False)
        row = self._result(data).get(obj_key, {})
        return self._from(entity_type, row if isinstance(row, dict) else {})

    async def delete(self, entity_type: str, external_id: str, *,
                     confirm: bool = False, dry_run: bool = False):
        self._guard_entity(entity_type)
        if dry_run:
            return {"action": "delete", "entity_type": entity_type,
                    "external_id": str(external_id), "dry_run": True,
                    "endpoint": "gestioip/api/api.cgi"}
        self._guard_write("delete")
        if not confirm:
            raise ValidationError("delete requires confirm=True (or dry_run=True)")
        _r, _l, _c, _u, delete_op, _o, _lk = OPS[entity_type]
        params = {"vlan_id": external_id} if entity_type == "vlan" \
            else {"ip": str(external_id).split("/")[0]}
        await self._call(delete_op, params, idempotent=False)
        return {"deleted": True, "entity_type": entity_type,
                "external_id": str(external_id)}
