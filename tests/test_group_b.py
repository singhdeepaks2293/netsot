"""Group B (DDI) adapter tests: synthetic doc-shaped fixtures via
httpx.MockTransport. No real data/credentials (all strings synthetic).
Per adapter: list+get normalization, create/update with
allow_unverified_writes=True, write refused without opt-in, auth shape,
401 mapping. EfficientIP is a docs-insufficient scaffold: refusal tests.
"""
import base64
import copy
import json

import httpx
import pytest

from netsot import AdapterConfig
from netsot.adapters.bluecat import BlueCatAdapter
from netsot.adapters.efficientip import EfficientIpAdapter
from netsot.adapters.infoblox_bloxone import InfobloxBloxOneAdapter
from netsot.adapters.infoblox_nios import DEFAULT_MAPPING as NIOS_MAPPING
from netsot.adapters.infoblox_nios import InfobloxNiosAdapter
from netsot.adapters.micetro import MicetroAdapter
from netsot.capabilities import ImplementationState, VerificationTier
from netsot.errors import AuthError, NotSupported, ValidationError
from netsot.mapping import load_mapping_dict
from netsot.models import DNSRecord, Prefix, Ref
from netsot.registry import create_adapter


def cfg(base, **kw):
    kw.setdefault("retry_backoff", 0.0)
    return AdapterConfig(instance_id="group-b-test", base_url=base, **kw)


def body_of(request):
    return json.loads(request.content) if request.content else None


# --------------------------------------------------------------------- NIOS
NIOS_OBJS = {
    "network/ZG5z:10.20.15.0%2F24": {
        "_ref": "network/ZG5z:10.20.15.0%2F24", "network": "10.20.15.0/24",
        "network_view": "default", "comment": "users",
        "extattrs": {"Owner": {"value": "netops"},
                     "Site": {"value": "pune"}}},
    "networkview/ZG5z:default": {
        "_ref": "networkview/ZG5z:default", "name": "default",
        "comment": "default view", "extattrs": {}},
    "ipv4address/ZG5z:10.20.15.10": {
        "_ref": "ipv4address/ZG5z:10.20.15.10", "ip_address": "10.20.15.10",
        "status": "USED", "types": ["HOST"],
        "mac_address": "aa:bb:cc:dd:ee:ff", "names": ["host.example.com"],
        "network": "10.20.15.0/24", "network_view": "default",
        "comment": "", "extattrs": {}},
    "zone_auth/ZG5z:example.com/default": {
        "_ref": "zone_auth/ZG5z:example.com/default", "fqdn": "example.com",
        "view": "default", "comment": "corp zone", "extattrs": {}},
    "record:a/ZG5z:host.example.com/default": {
        "_ref": "record:a/ZG5z:host.example.com/default",
        "name": "host.example.com", "ipv4addr": "10.20.15.10", "ttl": 3600,
        "view": "default", "zone": "example.com", "comment": "",
        "extattrs": {}},
    "range/ZG5z:10.20.15.100-10.20.15.200/default": {
        "_ref": "range/ZG5z:10.20.15.100-10.20.15.200/default",
        "start_addr": "10.20.15.100", "end_addr": "10.20.15.200",
        "network": "10.20.15.0/24", "network_view": "default",
        "comment": "dhcp pool", "extattrs": {}},
    "fixedaddress/ZG5z:10.20.15.50/default": {
        "_ref": "fixedaddress/ZG5z:10.20.15.50/default",
        "ipv4addr": "10.20.15.50", "mac": "aa:bb:cc:dd:ee:01",
        "name": "printer", "network_view": "default", "comment": "",
        "extattrs": {}},
}
NIOS_TYPES = {"network", "networkview", "ipv4address", "zone_auth",
              "record:a", "range", "fixedaddress"}


class MockNios:
    def __init__(self, error_status=None):
        self.store = copy.deepcopy(NIOS_OBJS)
        self.requests = []
        self.error_status = error_status

    def handler(self, request):
        self.requests.append((request.method, str(request.url),
                              body_of(request),
                              request.headers.get("Authorization")))
        if self.error_status:
            return httpx.Response(self.error_status,
                                  json={"text": "synthetic error"})
        from urllib.parse import unquote
        rest = unquote(request.url.path).removeprefix("/wapi/v2.12/")
        if rest in NIOS_TYPES:
            if request.method == "GET":
                rows = [o for r, o in self.store.items()
                        if r.split("/")[0] == rest]
                limit = int(request.url.params.get("_max_results", 1000))
                offset = int(request.url.params.get("_page_id", 0))
                page = rows[offset:offset + limit]
                out = {"result": page}
                if offset + limit < len(rows):
                    out["next_page_id"] = str(offset + limit)
                return httpx.Response(200, json=out)
            if request.method == "POST":
                obj = dict(body_of(request) or {})
                ref = f"{rest}/NEWREF:created"
                obj["_ref"] = ref
                obj.setdefault("extattrs", {})
                self.store[ref] = obj
                return httpx.Response(200, json=ref)   # WAPI returns _ref
        key = next((r for r in self.store if unquote(r) == rest), None)
        if key is None:
            return httpx.Response(404, json={"text": "not found"})
        obj = self.store[key]
        if request.method == "GET":
            return httpx.Response(200, json=obj)
        if request.method == "PUT":
            obj.update(body_of(request) or {})
            return httpx.Response(200, json=key)
        if request.method == "DELETE":
            del self.store[key]
            return httpx.Response(200, json=key)
        return httpx.Response(405, json={})


def nios_adapter(mock, **kw):
    kw.setdefault("username", "synthetic-user")
    kw.setdefault("password", "synthetic-pass")
    kw.setdefault("auth_scheme", "")
    return InfobloxNiosAdapter(
        cfg("https://grid.example.com", **kw),
        transport=httpx.MockTransport(mock.handler))


async def test_nios_list_get_normalization_and_basic_auth():
    mock = MockNios()
    adapter = nios_adapter(mock)
    result = await adapter.list("prefix")
    assert result.completeness.value == "complete"
    pfx = result.items[0]
    assert pfx.prefix == "10.20.15.0/24" and pfx.description == "users"
    assert pfx.external_id == "network/ZG5z:10.20.15.0%2F24"
    assert pfx.vrf.external_id == "default"
    assert pfx.extensions["infoblox.nios.extattrs"]["Owner"] == {"value": "netops"}

    rec = await adapter.get("dnsrecord", "record:a/ZG5z:host.example.com/default")
    assert (rec.name, rec.record_type, rec.value, rec.ttl) == \
        ("host.example.com", "A", "10.20.15.10", 3600)
    assert rec.zone.external_id == "example.com"

    ip = await adapter.get("ipaddress", "ipv4address/ZG5z:10.20.15.10")
    assert ip.address == "10.20.15.10" and ip.status == "USED"

    expected = "Basic " + base64.b64encode(b"synthetic-user:synthetic-pass").decode()
    assert all(r[3] == expected for r in mock.requests)
    assert "_paging=1" in mock.requests[0][1]
    await adapter.aclose()


async def test_nios_paging_follows_next_page_id():
    mock = MockNios()
    mock.store["network/ZG5z:10.20.16.0%2F24"] = {
        "_ref": "network/ZG5z:10.20.16.0%2F24", "network": "10.20.16.0/24",
        "network_view": "default", "comment": "voice", "extattrs": {}}
    adapter = nios_adapter(mock, page_size=1)
    result = await adapter.list("prefix")
    assert [i.prefix for i in result.items] == ["10.20.15.0/24", "10.20.16.0/24"]
    assert any("_page_id=1" in r[1] for r in mock.requests)
    await adapter.aclose()


async def test_nios_create_update_put_merge_and_write_gate():
    mock = MockNios()
    adapter = nios_adapter(mock)                       # no opt-in
    with pytest.raises(NotSupported, match="allow_unverified_writes"):
        await adapter.create("prefix", Prefix(prefix="10.20.16.0/24"))
    assert not [r for r in mock.requests if r[0] in ("POST", "PUT")]
    await adapter.aclose()

    adapter = nios_adapter(mock, allow_unverified_writes=True)
    created = await adapter.create("prefix", Prefix(
        prefix="10.20.16.0/24", description="voice",
        vrf=Ref(entity_type="vrf", external_id="default")))
    assert created.prefix == "10.20.16.0/24"
    post = [r for r in mock.requests if r[0] == "POST"][-1]
    assert post[2] == {"network": "10.20.16.0/24", "comment": "voice",
                       "network_view": "default"}

    updated = await adapter.update(
        "prefix", "network/ZG5z:10.20.15.0%2F24",
        Prefix(description="users-renamed"))
    assert updated.description == "users-renamed"
    put = [r for r in mock.requests if r[0] == "PUT"][-1]
    assert put[2] == {"comment": "users-renamed"}      # merge: only supplied
    assert adapter.capabilities().update_semantics.value == "merge"

    with pytest.raises(NotSupported, match="read-only WAPI object"):
        await adapter.create("ipaddress", Prefix(prefix="10.0.0.0/24"))
    await adapter.aclose()


async def test_nios_extattrs_custom_field_round_trip():
    mapping = copy.deepcopy(NIOS_MAPPING)
    mapping["entities"]["prefix"]["custom_fields"] = [
        {"name": "owner", "type": "text",
         "vendor_field": "extattrs.Owner.value"}]
    mock = MockNios()
    adapter = InfobloxNiosAdapter(
        cfg("https://grid.example.com", username="u", password="p",
            auth_scheme="", allow_unverified_writes=True),
        transport=httpx.MockTransport(mock.handler),
        mapping=load_mapping_dict(mapping, expect_adapter="infoblox.nios"))
    pfx = await adapter.get("prefix", "network/ZG5z:10.20.15.0%2F24")
    assert pfx.custom_fields == {"owner": "netops"}
    await adapter.update("prefix", pfx.external_id,
                         Prefix(custom_fields={"owner": "platform"}))
    put = [r for r in mock.requests if r[0] == "PUT"][-1]
    # replace_dict preservation: sibling EA Site survives the PUT
    assert put[2]["extattrs"] == {"Owner": {"value": "platform"},
                                  "Site": {"value": "pune"}}
    await adapter.aclose()


async def test_nios_401_maps_to_auth_error():
    adapter = nios_adapter(MockNios(error_status=401))
    with pytest.raises(AuthError):
        await adapter.list("prefix")
    await adapter.aclose()


# ------------------------------------------------------------------ BloxOne
class MockBloxOne:
    COLLECTIONS = {
        "/api/ddi/v1/ipam/subnet": [
            {"id": "subnet-1", "address": "10.20.15.0", "cidr": 24,
             "name": "users", "comment": "users subnet", "space": "space-1",
             "tags": {"owner": "netops"}}],
        "/api/ddi/v1/dns/record": [
            {"id": "rec-1", "absolute_name_spec": "host.example.com",
             "type": "A", "rdata": {"address": "10.20.15.10"}, "ttl": 3600,
             "zone": "zone-1", "comment": "", "tags": {}}],
        "/api/ddi/v1/dhcp/fixed_address": [
            {"id": "fixed-1", "address": "10.20.15.50",
             "match_type": "MAC_ADDRESS", "match_value": "aa:bb:cc:dd:ee:01",
             "name": "printer", "comment": "", "tags": {}}],
    }

    def __init__(self, error_status=None):
        self.store = copy.deepcopy(self.COLLECTIONS)
        self.requests = []
        self.error_status = error_status

    def handler(self, request):
        self.requests.append((request.method, str(request.url),
                              body_of(request),
                              request.headers.get("Authorization")))
        if self.error_status:
            return httpx.Response(self.error_status, json={"error": "synthetic"})
        path = request.url.path
        for coll, items in self.store.items():
            if path == coll:
                if request.method == "GET":
                    limit = int(request.url.params.get("_limit", 100))
                    offset = int(request.url.params.get("_offset", 0))
                    return httpx.Response(
                        200, json={"results": items[offset:offset + limit]})
                if request.method == "POST":
                    obj = {**(body_of(request) or {}), "id": "new-1"}
                    items.append(obj)
                    return httpx.Response(200, json={"result": obj})
            if path.startswith(coll + "/"):
                oid = path[len(coll) + 1:]
                obj = next((i for i in items if i["id"] == oid), None)
                if obj is None:
                    return httpx.Response(404, json={"error": "not found"})
                if request.method == "GET":
                    return httpx.Response(200, json={"result": obj})
                if request.method == "PATCH":
                    obj.update(body_of(request) or {})
                    return httpx.Response(200, json={"result": obj})
                if request.method == "DELETE":
                    items.remove(obj)
                    return httpx.Response(200, json={})
        return httpx.Response(404, json={"error": "not found"})


def bloxone_adapter(mock, **kw):
    kw.setdefault("token", "synthetic-api-key")
    return InfobloxBloxOneAdapter(
        cfg("https://csp.infoblox.com", **kw),
        transport=httpx.MockTransport(mock.handler))


async def test_bloxone_list_get_normalization_and_token_auth():
    mock = MockBloxOne()
    adapter = bloxone_adapter(mock)
    result = await adapter.list("prefix")
    pfx = result.items[0]
    assert pfx.prefix == "10.20.15.0/24"               # address+cidr joined
    assert pfx.vrf.external_id == "space-1"
    assert pfx.extensions["infoblox.bloxone.tags"] == {"owner": "netops"}

    rec = await adapter.get("dnsrecord", "rec-1")
    assert (rec.name, rec.record_type, rec.value, rec.ttl) == \
        ("host.example.com", "A", "10.20.15.10", 3600)
    assert rec.zone.external_id == "zone-1"
    assert all(r[3] == "Token synthetic-api-key" for r in mock.requests)
    await adapter.aclose()


async def test_bloxone_create_update_and_write_gate():
    mock = MockBloxOne()
    adapter = bloxone_adapter(mock)
    with pytest.raises(NotSupported, match="allow_unverified_writes"):
        await adapter.create("prefix", Prefix(prefix="10.20.16.0/24"))
    assert not [r for r in mock.requests if r[0] in ("POST", "PATCH")]
    await adapter.aclose()

    adapter = bloxone_adapter(mock, allow_unverified_writes=True)
    created = await adapter.create("prefix", Prefix(
        prefix="10.20.16.0/24", description="voice",
        vrf=Ref(entity_type="vrf", external_id="space-1")))
    assert created.prefix == "10.20.16.0/24"
    post = [r for r in mock.requests if r[0] == "POST"][-1]
    assert post[2] == {"address": "10.20.16.0", "cidr": 24,
                       "comment": "voice", "space": "space-1"}

    updated = await adapter.update("prefix", "subnet-1",
                                   Prefix(description="renamed"))
    assert updated.description == "renamed"
    patch = [r for r in mock.requests if r[0] == "PATCH"][-1]
    assert patch[2] == {"comment": "renamed"}
    await adapter.aclose()


async def test_bloxone_401_maps_to_auth_error():
    adapter = bloxone_adapter(MockBloxOne(error_status=401))
    with pytest.raises(AuthError):
        await adapter.list("prefix")
    await adapter.aclose()


# ------------------------------------------------------------------ BlueCat
class MockBlueCat:
    COLLECTIONS = {
        "/api/v2/networks": [
            {"id": 7, "name": "users", "type": "IP4Network",
             "range": "10.20.15.0/24",
             "userDefinedFields": {"owner": "netops"}}],
        "/api/v2/addresses": [
            {"id": 11, "type": "IPv4Address", "address": "10.20.15.10",
             "state": "STATIC", "name": "host",
             "macAddress": "AA-BB-CC-DD-EE-FF"},
            {"id": 12, "type": "IPv4Address", "address": "10.20.15.50",
             "state": "DHCP_RESERVED", "name": "printer",
             "macAddress": "AA-BB-CC-DD-EE-01"}],
        "/api/v2/ranges": [
            {"id": 21, "name": "dhcp-pool", "type": "DHCP4Range",
             "range": "10.20.15.100-10.20.15.200"}],
        "/api/v2/zones": [
            {"id": 31, "name": "example.com", "absoluteName": "example.com.",
             "type": "Zone"}],
        "/api/v2/resourceRecords": [
            {"id": 41, "name": "host", "absoluteName": "host.example.com.",
             "type": "HostRecord", "ttl": 3600,
             "addresses": [{"address": "10.20.15.10"}]}],
    }

    def __init__(self, error_status=None):
        self.store = copy.deepcopy(self.COLLECTIONS)
        self.requests = []
        self.error_status = error_status

    def handler(self, request):
        self.requests.append((request.method, str(request.url),
                              body_of(request),
                              request.headers.get("Authorization")))
        if self.error_status:
            return httpx.Response(self.error_status, json={"error": "synthetic"})
        path = request.url.path
        if path == "/api/v2/sessions" and request.method == "POST":
            return httpx.Response(201, json={
                "apiToken": "synthetic-session-token",
                "basicAuthenticationCredentials": "c3ludGhldGlj"})
        if request.method == "POST" and "/blocks/" in path:
            obj = {**(body_of(request) or {}), "id": 99}
            self.store["/api/v2/networks"].append(obj)
            return httpx.Response(201, json=obj)
        for coll, items in self.store.items():
            if path == coll and request.method == "GET":
                rows = items
                if "DHCP_RESERVED" in request.url.params.get("filter", ""):
                    rows = [i for i in rows if i.get("state") == "DHCP_RESERVED"]
                offset = int(request.url.params.get("offset", 0))
                limit = int(request.url.params.get("limit", 100))
                return httpx.Response(200, json={
                    "data": rows[offset:offset + limit], "count": len(rows)})
            if path.startswith(coll + "/"):
                oid = path[len(coll) + 1:]
                if not oid.isdigit():
                    continue
                obj = next((i for i in items if i["id"] == int(oid)), None)
                if obj is None:
                    return httpx.Response(404, json={"error": "not found"})
                if request.method == "GET":
                    return httpx.Response(200, json=obj)
                if request.method == "PATCH":
                    obj.update(body_of(request) or {})
                    return httpx.Response(200, json=obj)
                if request.method == "DELETE":
                    items.remove(obj)
                    return httpx.Response(204)
        return httpx.Response(404, json={"error": "not found"})


def bluecat_adapter(mock, **kw):
    kw.setdefault("token", "synthetic-api-token")
    kw.setdefault("auth_scheme", "Bearer")
    return BlueCatAdapter(cfg("https://bam.example.com", **kw),
                          transport=httpx.MockTransport(mock.handler))


async def test_bluecat_list_get_normalization():
    mock = MockBlueCat()
    adapter = bluecat_adapter(mock)
    pfx = (await adapter.list("prefix")).items[0]
    assert pfx.prefix == "10.20.15.0/24" and pfx.external_id == "7"
    assert pfx.extensions["bluecat.address_manager.name"] == "users"

    reservations = await adapter.list("dhcpreservation")
    assert len(reservations.items) == 1               # state filter applied
    assert reservations.items[0].hostname == "printer"
    assert reservations.items[0].mac_address == "AA:BB:CC:DD:EE:01"

    rng = await adapter.get("iprange", "21")
    assert (rng.start_address, rng.end_address) == \
        ("10.20.15.100", "10.20.15.200")
    zone = await adapter.get("dnszone", "31")
    assert zone.name == "example.com."
    assert all(r[3] == "Bearer synthetic-api-token" for r in mock.requests)
    await adapter.aclose()


async def test_bluecat_session_login_auth_shape():
    mock = MockBlueCat()
    adapter = BlueCatAdapter(
        cfg("https://bam.example.com", username="synthetic-user",
            password="synthetic-pass", auth_scheme="",
            options={"session_login": True}),
        transport=httpx.MockTransport(mock.handler))
    await adapter.list("prefix")
    login = mock.requests[0]
    assert login[0] == "POST" and login[1].endswith("/api/v2/sessions")
    assert login[2] == {"username": "synthetic-user",
                        "password": "synthetic-pass"}
    assert mock.requests[1][3] == "Bearer synthetic-session-token"
    assert adapter.config.password is None   # exchanged, no longer sent
    await adapter.aclose()


async def test_bluecat_create_update_parent_and_write_gate():
    mock = MockBlueCat()
    adapter = bluecat_adapter(mock)
    with pytest.raises(NotSupported, match="allow_unverified_writes"):
        await adapter.create("prefix", Prefix(prefix="10.20.16.0/24"))
    await adapter.aclose()

    adapter = bluecat_adapter(mock, allow_unverified_writes=True)
    with pytest.raises(ValidationError, match="parent_ids"):
        await adapter.create("prefix", Prefix(prefix="10.20.16.0/24"))
    with pytest.raises(NotSupported, match="dnsrecord create is cut"):
        await adapter.create("dnsrecord", DNSRecord(name="x.example.com"))
    await adapter.aclose()

    adapter = bluecat_adapter(
        mock, allow_unverified_writes=True,
        options={"parent_ids": {"prefix": 42}})
    created = await adapter.create("prefix", Prefix(prefix="10.20.16.0/24"))
    assert created.prefix == "10.20.16.0/24"
    post = [r for r in mock.requests if r[0] == "POST"][-1]
    assert "/api/v2/blocks/42/networks" in post[1]
    assert post[2] == {"range": "10.20.16.0/24", "type": "IP4Network"}

    updated = await adapter.update("prefix", "7",
                                   Prefix(prefix="10.20.15.0/25"))
    assert updated.prefix == "10.20.15.0/25"
    patch = [r for r in mock.requests if r[0] == "PATCH"][-1]
    assert patch[2] == {"range": "10.20.15.0/25"}
    await adapter.aclose()


async def test_bluecat_401_maps_to_auth_error():
    adapter = bluecat_adapter(MockBlueCat(error_status=401))
    with pytest.raises(AuthError):
        await adapter.list("prefix")
    await adapter.aclose()


# ------------------------------------------------------------------ Micetro
class MockMicetro:
    def __init__(self, error_status=None, rpc_auth_error=False):
        self.zone = {"ref": "dnsZones/1", "name": "example.com.",
                     "dnsViewRef": "dnsViews/1", "type": "Master",
                     "authority": "ns1.example.com.", "customProperties": []}
        self.record = {"ref": "dnsRecords/9", "name": "host", "type": "A",
                       "data": "10.20.15.10", "ttl": 3600,
                       "dnsZoneRef": "dnsZones/1", "customProperties": []}
        self.calls = []          # (method, params)
        self.error_status = error_status
        self.rpc_auth_error = rpc_auth_error

    def handler(self, request):
        if self.error_status:
            return httpx.Response(self.error_status, json={"error": "synthetic"})
        payload = body_of(request) or {}
        method, params = payload.get("method"), payload.get("params") or {}
        self.calls.append((method, params))
        if self.rpc_auth_error and method != "Login":
            return httpx.Response(200, json={
                "jsonrpc": "2.0", "id": payload.get("id"),
                "error": {"code": -32001, "message": "Invalid session"}})
        result = {
            "Login": {"session": "synthetic-session"},
            "GetDNSZones": {"dnsZones": [self.zone], "totalResults": 1},
            "GetDNSZone": {"dnsZone": self.zone},
            "GetDNSRecords": {"dnsRecords": [self.record], "totalResults": 1},
            "GetDNSRecord": {"dnsRecord": self.record},
            "AddDNSRecord": "dnsRecords/10",
            "SetProperties": {},
            "RemoveObject": {},
        }[method]
        if method == "AddDNSRecord":
            self.record = {**params["dnsRecord"], "ref": "dnsRecords/10"}
        if method == "SetProperties":
            self.record.update(params["properties"])
        return httpx.Response(200, json={"jsonrpc": "2.0",
                                         "id": payload.get("id"),
                                         "result": result})


def micetro_adapter(mock, **kw):
    kw.setdefault("username", "synthetic-user")
    kw.setdefault("password", "synthetic-pass")
    kw.setdefault("auth_scheme", "")
    return MicetroAdapter(cfg("https://micetro.example.com", **kw),
                          transport=httpx.MockTransport(mock.handler))


async def test_micetro_list_get_normalization_and_login_shape():
    mock = MockMicetro()
    adapter = micetro_adapter(mock, options={"central_server": "central.example"})
    zones = await adapter.list("dnszone")
    assert zones.total_count == 1
    assert zones.items[0].name == "example.com."
    assert zones.items[0].external_id == "dnsZones/1"
    assert zones.items[0].view == "dnsViews/1"

    rec = await adapter.get("dnsrecord", "dnsRecords/9")
    assert (rec.name, rec.record_type, rec.value, rec.ttl) == \
        ("host", "A", "10.20.15.10", 3600)
    assert rec.zone.external_id == "dnsZones/1"

    login = mock.calls[0]
    assert login[0] == "Login"
    assert login[1] == {"username": "synthetic-user",
                        "password": "synthetic-pass",
                        "server": "central.example"}
    assert mock.calls[1][1]["session"] == "synthetic-session"
    await adapter.aclose()


async def test_micetro_create_update_and_write_gate():
    mock = MockMicetro()
    adapter = micetro_adapter(mock)
    with pytest.raises(NotSupported, match="allow_unverified_writes"):
        await adapter.create("dnsrecord", DNSRecord(name="x"))
    assert mock.calls == []                            # refused pre-flight
    await adapter.aclose()

    adapter = micetro_adapter(mock, allow_unverified_writes=True)
    created = await adapter.create("dnsrecord", DNSRecord(
        name="host2", record_type="A", value="10.20.15.11", ttl=300,
        zone=Ref(entity_type="dnszone", external_id="dnsZones/1")))
    assert created.external_id == "dnsRecords/10"
    add = [c for c in mock.calls if c[0] == "AddDNSRecord"][-1]
    assert add[1]["dnsRecord"] == {"name": "host2", "type": "A",
                                   "data": "10.20.15.11", "ttl": 300,
                                   "dnsZoneRef": "dnsZones/1"}

    updated = await adapter.update("dnsrecord", "dnsRecords/10",
                                   DNSRecord(value="10.20.15.12"))
    assert updated.value == "10.20.15.12"
    setprops = [c for c in mock.calls if c[0] == "SetProperties"][-1]
    assert setprops[1]["properties"] == {"data": "10.20.15.12"}

    with pytest.raises(NotSupported, match="dnszone create is cut"):
        from netsot.models import DNSZone
        await adapter.create("dnszone", DNSZone(name="new.example.com."))
    await adapter.aclose()


async def test_micetro_401_and_rpc_auth_error_mapping():
    adapter = micetro_adapter(MockMicetro(error_status=401))
    with pytest.raises(AuthError):
        await adapter.list("dnszone")
    await adapter.aclose()

    adapter = micetro_adapter(MockMicetro(rpc_auth_error=True))
    with pytest.raises(AuthError, match="Invalid session"):
        await adapter.list("dnszone")
    await adapter.aclose()


# --------------------------------------------------------------- EfficientIP
async def test_efficientip_scaffold_refuses_everything_honestly():
    adapter = EfficientIpAdapter(
        cfg("https://sds.example.com", allow_unverified_writes=True))
    caps = adapter.capabilities()
    assert caps.implementation_state == ImplementationState.SCAFFOLD
    assert caps.verification_tier == VerificationTier.NONE
    assert caps.read is False and caps.write is False
    assert caps.operations == {} and caps.live_verified is False
    for coro in (adapter.health(),
                 adapter.get("prefix", "1"),
                 adapter.list("prefix"),
                 adapter.create("prefix", Prefix(prefix="10.0.0.0/24")),
                 adapter.update("prefix", "1", Prefix(description="x")),
                 adapter.delete("prefix", "1", confirm=True)):
        with pytest.raises(NotSupported, match="login-gated"):
            await coro
    await adapter.aclose()


# ------------------------------------------------------------------ registry
def test_group_b_registry_and_capabilities():
    expected = {
        "infoblox.nios": (InfobloxNiosAdapter, ImplementationState.IMPLEMENTED),
        "infoblox.bloxone": (InfobloxBloxOneAdapter,
                             ImplementationState.IMPLEMENTED),
        "bluecat.address_manager": (BlueCatAdapter,
                                    ImplementationState.IMPLEMENTED),
        "efficientip.solidserver": (EfficientIpAdapter,
                                    ImplementationState.SCAFFOLD),
        "micetro": (MicetroAdapter, ImplementationState.IMPLEMENTED),
    }
    for registry_id, (cls, state) in expected.items():
        adapter = create_adapter(
            registry_id, cfg("https://example.com", auth_scheme=""))
        assert isinstance(adapter, cls)
        caps = adapter.capabilities()
        assert caps.registry_id == registry_id
        assert caps.implementation_state == state
        assert caps.live_verified is False
        assert caps.profiles == ["core", "ddi"]
        if state == ImplementationState.IMPLEMENTED:
            assert caps.verification_tier == VerificationTier.DOCS_SYNTHETIC
            assert caps.read and caps.write and caps.operations
