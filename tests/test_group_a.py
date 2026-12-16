"""Group A adapters (Nautobot, Infrahub, phpIPAM, NIPAP): mock-contract
tests from official-docs shapes. Synthetic fixtures only, no credentials,
no live claims. Each adapter: list+get normalization, create/update with
allow_unverified_writes=True, write refused without opt-in, auth header
shape, 401 -> AuthError."""
import json
import xmlrpc.client

import httpx
import pytest

from netsot import AdapterConfig
from netsot.adapters.infrahub import InfrahubAdapter
from netsot.adapters.nautobot import NautobotAdapter
from netsot.adapters.nipap import NipapAdapter
from netsot.adapters.phpipam import PhpIpamAdapter
from netsot.errors import AuthError, NotSupported
from netsot.models import Device, IPAddress, Prefix, Ref, Site, VLAN, VRF

TOKEN = "synthetic-test-token"


# ------------------------------------------------------------------ Nautobot
LOC_ID = "11111111-1111-4111-8111-111111111111"
DEV_ID = "22222222-2222-4222-8222-222222222222"
LOCATION = {"id": LOC_ID, "name": "Pune DC", "display": "Pune DC",
            "status": {"id": "s1", "name": "Active"},
            "tenant": None, "physical_address": "Pune",
            "description": "primary", "custom_fields": {"owner_team": "netops"}}
DEVICE = {"id": DEV_ID, "name": "switch01",
          "location": {"id": LOC_ID, "name": "Pune DC"},
          "status": {"id": "s1", "name": "Active"},
          "serial": "SYNTH123", "asset_tag": None, "description": "",
          "custom_fields": {"criticality": "high", "owner_team": "netops"}}


class MockNautobot:
    def __init__(self, error_status=None):
        self.error_status = error_status
        self.requests = []
        self.store = {"/api/dcim/locations/": [dict(LOCATION)],
                      "/api/dcim/devices/": [dict(DEVICE)]}

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        self.requests.append((request.method, str(request.url), body,
                              dict(request.headers)))
        if self.error_status:
            return httpx.Response(self.error_status, json={"detail": "no"})
        path = request.url.path
        if path == "/api/status/":
            return httpx.Response(200, json={"nautobot-version": "2.4.0"})
        for coll, items in self.store.items():
            if path == coll:
                if request.method == "GET":
                    return httpx.Response(200, json={
                        "count": len(items), "next": None,
                        "previous": None, "results": items})
                if request.method == "POST":
                    obj = {**body, "id": "33333333-3333-4333-8333-333333333333"}
                    items.append(obj)
                    return httpx.Response(201, json=obj)
            if path.startswith(coll) and path.endswith("/"):
                oid = path[len(coll):-1]
                obj = next((i for i in items if i["id"] == oid), None)
                if obj is None:
                    return httpx.Response(404, json={"detail": "Not found."})
                if request.method == "GET":
                    return httpx.Response(200, json=obj)
                if request.method == "PATCH":
                    obj.update(body)
                    return httpx.Response(200, json=obj)
        return httpx.Response(404, json={"detail": "Not found."})


def make_nautobot(mock, **kw):
    config = AdapterConfig(instance_id="nautobot-test",
                           base_url="https://nautobot.example.com",
                           token=TOKEN, retry_backoff=0.0, **kw)
    return NautobotAdapter(config, transport=httpx.MockTransport(mock.handler))


async def test_nautobot_list_get_and_auth():
    mock = MockNautobot()
    adapter = make_nautobot(mock)
    result = await adapter.list("site")
    assert result.total_count == 1
    site = result.items[0]
    assert site.name == "Pune DC" and site.status == "Active"
    assert site.custom_fields == {"owner_team": "netops"}
    assert site.external_id == LOC_ID
    device = await adapter.get("device", DEV_ID)
    assert device.name == "switch01"
    assert device.site.external_id == LOC_ID
    assert device.custom_fields["criticality"] == "high"
    headers = mock.requests[0][3]
    assert headers["authorization"] == f"Token {TOKEN}"
    assert headers["accept"] == "application/json; version=2.0"
    assert "depth=1" in mock.requests[0][1]
    health = await adapter.health()
    assert health["version"] == "2.4.0" and health["live_verified"] is False
    caps = adapter.capabilities()
    assert caps.registry_id == "nautobot"
    assert caps.verification_tier.value == "docs_synthetic"
    await adapter.aclose()


async def test_nautobot_write_gate_and_create_update():
    mock = MockNautobot()
    adapter = make_nautobot(mock)  # no opt-in: read-only by default
    with pytest.raises(NotSupported):
        await adapter.create("site", Site(name="New DC"))
    assert not [r for r in mock.requests if r[0] == "POST"]
    await adapter.aclose()

    adapter = make_nautobot(mock, allow_unverified_writes=True)
    created = await adapter.create("device", Device(
        name="switch02", site=Ref(entity_type="site", external_id=LOC_ID),
        custom_fields={"criticality": "low"}))
    assert created.name == "switch02"
    post = [r for r in mock.requests if r[0] == "POST"][-1]
    assert post[2]["location"] == LOC_ID
    assert post[2]["custom_fields"] == {"criticality": "low"}
    updated = await adapter.update("device", DEV_ID, Device(description="core"))
    assert updated.description == "core"
    patch = [r for r in mock.requests if r[0] == "PATCH"][-1]
    assert patch[2] == {"description": "core"}
    await adapter.aclose()


async def test_nautobot_401():
    adapter = make_nautobot(MockNautobot(error_status=401))
    with pytest.raises(AuthError):
        await adapter.list("site")
    await adapter.aclose()


# ------------------------------------------------------------------- phpIPAM
SUBNET = {"id": "5", "subnet": "10.20.15.0", "mask": "24",
          "description": "users", "sectionId": "1", "vlanId": "0",
          "vrfId": "2", "isFolder": "0", "state": "1"}
ADDRESS = {"id": "9", "ip": "10.20.15.1", "hostname": "gw.example.com",
           "description": "gateway", "mac": "AA:BB:CC:DD:EE:FF",
           "subnetId": "5", "tag": "2"}


class MockPhpIpam:
    def __init__(self, error_status=None):
        self.error_status = error_status
        self.requests = []
        self.store = {"subnets": [dict(SUBNET)], "addresses": [dict(ADDRESS)],
                      "sections": [{"id": "1", "name": "Customers",
                                    "description": ""}],
                      "vlan": [{"id": "3", "number": "15", "name": "users",
                                "domainId": "1", "description": ""}],
                      "vrf": [{"id": "2", "name": "prod", "rd": "65000:1",
                               "description": ""}],
                      "l2domains": [{"id": "1", "name": "default",
                                     "description": ""}],
                      "devices": [{"id": "4", "hostname": "switch01",
                                   "description": ""}]}

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        self.requests.append((request.method, str(request.url), body,
                              dict(request.headers)))
        if self.error_status:
            return httpx.Response(self.error_status,
                                  json={"code": self.error_status,
                                        "success": False, "message": "no"})
        parts = [p for p in request.url.path.split("/") if p]
        # api/{app_id}/{controller}/[{id}/]
        assert parts[0] == "api" and parts[1] == "myapp"
        controller = parts[2]
        if controller == "user":
            if request.method == "POST":
                return httpx.Response(200, json={"code": 200, "success": True,
                    "data": {"token": "dynamic-token",
                             "expires": "2026-12-17 00:00:00"}})
            return httpx.Response(200, json={"code": 200, "success": True,
                "data": {"expires": "2026-12-17 00:00:00"}})
        items = self.store[controller]
        if len(parts) == 3:
            if request.method == "GET":
                return httpx.Response(200, json={"code": 200, "success": True,
                                                 "data": items})
            if request.method == "POST":
                obj = {**body, "id": "99"}
                items.append(obj)
                return httpx.Response(201, json={"code": 201, "success": True,
                    "id": 99, "data": "created successfully"})
            if request.method == "PATCH":
                obj = next(i for i in items if i["id"] == str(body["id"]))
                obj.update({k: v for k, v in body.items() if k != "id"})
                return httpx.Response(200, json={"code": 200, "success": True,
                    "data": "updated successfully"})
        oid = parts[3]
        obj = next((i for i in items if i["id"] == oid), None)
        if obj is None:
            return httpx.Response(404, json={"code": 404, "success": False,
                                             "message": "not found"})
        if request.method == "GET":
            return httpx.Response(200, json={"code": 200, "success": True,
                                             "data": obj})
        if request.method == "PATCH":
            obj.update(body)
            return httpx.Response(200, json={"code": 200, "success": True,
                                             "data": obj})
        return httpx.Response(404, json={"code": 404, "success": False})


def make_phpipam(mock, **kw):
    kw.setdefault("options", {"app_id": "myapp"})
    config = AdapterConfig(instance_id="phpipam-test",
                           base_url="https://phpipam.example.com",
                           token=TOKEN, auth_scheme="", retry_backoff=0.0, **kw)
    return PhpIpamAdapter(config, transport=httpx.MockTransport(mock.handler))


async def test_phpipam_list_get_and_auth():
    mock = MockPhpIpam()
    adapter = make_phpipam(mock)
    result = await adapter.list("prefix")
    prefix = result.items[0]
    assert prefix.prefix == "10.20.15.0/24"          # subnet+mask composed
    assert prefix.site.external_id == "1"
    assert prefix.vrf.external_id == "2"
    assert prefix.vlan is None                        # vlanId 0 = none
    addr = await adapter.get("ipaddress", "9")
    assert addr.address == "10.20.15.1"
    assert addr.dns_name == "gw.example.com"
    assert addr.extensions["phpipam.mac"] == "AA:BB:CC:DD:EE:FF"
    vlan = (await adapter.list("vlan")).items[0]
    assert vlan.vid == 15                             # string number -> int
    headers = mock.requests[0][3]
    assert headers["phpipam-token"] == TOKEN
    assert "authorization" not in headers
    assert "/api/myapp/subnets/" in mock.requests[0][1]
    health = await adapter.health()
    assert health["token_expires"] == "2026-12-17 00:00:00"
    assert adapter.capabilities().registry_id == "phpipam"
    await adapter.aclose()


async def test_phpipam_write_gate_create_update():
    mock = MockPhpIpam()
    adapter = make_phpipam(mock)
    with pytest.raises(NotSupported):
        await adapter.create("vlan", VLAN(vid=20, name="voice"))
    await adapter.aclose()

    adapter = make_phpipam(mock, allow_unverified_writes=True)
    created = await adapter.create("prefix", Prefix(
        prefix="10.20.16.0/24", description="voice",
        site=Ref(entity_type="site", external_id="1")))
    assert created.prefix == "10.20.16.0/24" and created.external_id == "99"
    post = [r for r in mock.requests if r[0] == "POST"][-1]
    assert post[2]["subnet"] == "10.20.16.0" and post[2]["mask"] == 24
    assert post[2]["sectionId"] == 1
    # subnet PATCH goes to the collection URL with id in the body (docs)
    updated = await adapter.update("prefix", "5", Prefix(description="renamed"))
    assert updated.description == "renamed"
    patch = [r for r in mock.requests if r[0] == "PATCH"][-1]
    assert patch[1].endswith("/api/myapp/subnets/")
    assert patch[2] == {"description": "renamed", "id": 5}
    await adapter.aclose()


async def test_phpipam_dynamic_token_and_401():
    mock = MockPhpIpam()
    config = AdapterConfig(instance_id="phpipam-test",
                           base_url="https://phpipam.example.com",
                           username="apiuser", password="synthetic-password",
                           auth_scheme="", retry_backoff=0.0,
                           options={"app_id": "myapp"})
    adapter = PhpIpamAdapter(config,
                             transport=httpx.MockTransport(mock.handler))
    await adapter.list("vrf")
    assert mock.requests[0][0] == "POST"
    assert mock.requests[0][1].endswith("/api/myapp/user/")
    assert mock.requests[1][3]["phpipam-token"] == "dynamic-token"
    await adapter.aclose()

    adapter = make_phpipam(MockPhpIpam(error_status=401))
    with pytest.raises(AuthError):
        await adapter.list("prefix")
    await adapter.aclose()


# ------------------------------------------------------------------ Infrahub
SITE_NODE = {"id": "site-uuid-1", "name": {"value": "Pune DC"},
             "status": {"value": "active"},
             "description": {"value": "primary"}}
DEVICE_NODE = {"id": "dev-uuid-1", "name": {"value": "switch01"},
               "status": {"value": "active"},
               "serial_number": {"value": "SYNTH123"},
               "site": {"node": {"id": "site-uuid-1"}},
               "description": {"value": ""}}


class MockInfrahub:
    def __init__(self, error_status=None):
        self.error_status = error_status
        self.requests = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        self.requests.append((request.method, str(request.url), body,
                              dict(request.headers)))
        if self.error_status:
            return httpx.Response(self.error_status, json={"detail": "no"})
        if request.url.path == "/api/schema":
            return httpx.Response(200, json={"nodes": [], "generics": []})
        query = (body or {}).get("query", "")
        variables = (body or {}).get("variables", {})
        if "InfraSiteCreate" in query:
            node = {"id": "site-uuid-2",
                    "name": variables["data"]["name"],
                    "status": {"value": "active"},
                    "description": variables["data"].get(
                        "description", {"value": ""})}
            return httpx.Response(200, json={"data": {
                "InfraSiteCreate": {"ok": True, "object": node}}})
        if "InfraDevice" in query:
            return httpx.Response(200, json={"data": {"InfraDevice": {
                "count": 1, "edges": [{"node": DEVICE_NODE}]}}})
        if "InfraSite" in query:
            return httpx.Response(200, json={"data": {"InfraSite": {
                "count": 1, "edges": [{"node": SITE_NODE}]}}})
        return httpx.Response(200, json={"errors": [{"message": "unknown"}]})


def make_infrahub(mock, **kw):
    config = AdapterConfig(instance_id="infrahub-test",
                           base_url="https://infrahub.example.com",
                           token=TOKEN, auth_scheme="", retry_backoff=0.0, **kw)
    return InfrahubAdapter(config, transport=httpx.MockTransport(mock.handler))


async def test_infrahub_list_get_and_auth():
    mock = MockInfrahub()
    adapter = make_infrahub(mock)
    result = await adapter.list("site")
    site = result.items[0]
    assert site.name == "Pune DC" and site.status == "active"
    assert site.external_id == "site-uuid-1"
    device = await adapter.get("device", "dev-uuid-1")
    assert device.serial == "SYNTH123"
    assert device.site.external_id == "site-uuid-1"
    headers = mock.requests[0][3]
    assert headers["x-infrahub-key"] == TOKEN
    assert "authorization" not in headers
    assert mock.requests[0][1].endswith("/graphql")
    # selection set built from the mapping paths
    assert "name { value }" in mock.requests[0][2]["query"]
    assert "site { node { id } }" in mock.requests[1][2]["query"]
    caps = adapter.capabilities()
    assert caps.registry_id == "infrahub"
    assert caps.implementation_state.value == "experimental"
    assert caps.transport == "graphql"
    await adapter.aclose()


async def test_infrahub_write_gate_and_create():
    mock = MockInfrahub()
    adapter = make_infrahub(mock)
    with pytest.raises(NotSupported):
        await adapter.create("site", Site(name="New DC"))
    assert not mock.requests
    await adapter.aclose()

    adapter = make_infrahub(mock, allow_unverified_writes=True)
    created = await adapter.create("site", Site(name="New DC",
                                                description="second"))
    assert created.name == "New DC" and created.external_id == "site-uuid-2"
    mutation = mock.requests[-1][2]
    assert "InfraSiteCreate" in mutation["query"]
    assert mutation["variables"]["data"] == {
        "name": {"value": "New DC"}, "description": {"value": "second"}}
    await adapter.aclose()


async def test_infrahub_401_and_branch():
    adapter = make_infrahub(MockInfrahub(error_status=401))
    with pytest.raises(AuthError):
        await adapter.list("site")
    await adapter.aclose()

    mock = MockInfrahub()
    adapter = make_infrahub(mock, options={"branch": "demo-change"})
    await adapter.list("site")
    assert mock.requests[0][1].endswith("/graphql/demo-change")
    await adapter.aclose()


# --------------------------------------------------------------------- NIPAP
VRF_ROW = {"id": 1, "name": "prod", "rt": "65000:1",
           "description": "production", "tags": ["core"]}
PREFIX_ROW = {"id": 7, "prefix": "10.20.15.0/24", "type": "assignment",
              "vrf_id": 1, "description": "users", "comment": "floor 2",
              "node": "switch01", "tags": []}
HOST_ROW = {"id": 8, "prefix": "10.20.15.1/32", "type": "host",
            "vrf_id": 1, "description": "gateway", "tags": []}


class MockNipap:
    def __init__(self, error_status=None):
        self.error_status = error_status
        self.calls = []       # (method, params, headers)
        self.prefixes = [dict(PREFIX_ROW), dict(HOST_ROW)]

    def handler(self, request: httpx.Request) -> httpx.Response:
        params, method = xmlrpc.client.loads(request.content)
        self.calls.append((method, params, dict(request.headers)))
        if self.error_status:
            return httpx.Response(self.error_status, text="unauthorized")
        auth, args = params[0], params[1:]
        assert auth["authoritative_source"] == "netsot"
        if method == "list_vrf":
            spec = args[0] if args else {}
            rows = [VRF_ROW] if spec.get("id", 1) == 1 else []
            return self._ok(rows)
        if method == "add_vrf":
            return self._ok({**args[0], "id": 2})
        if method == "edit_vrf":
            return self._ok(True)
        if method == "list_prefix":
            spec = args[0] if args else {}
            rows = self.prefixes
            if "id" in spec:
                rows = [r for r in rows if r["id"] == spec["id"]]
            if "type" in spec:
                rows = [r for r in rows if r["type"] == spec["type"]]
            return self._ok(rows)
        if method == "add_prefix":
            row = {**args[0], "id": 99}
            self.prefixes.append(row)
            return self._ok(row)
        if method == "edit_prefix":
            row = next(r for r in self.prefixes if r["id"] == args[0]["id"])
            row.update(args[1])
            return self._ok(True)
        return httpx.Response(500, text="unknown method")

    @staticmethod
    def _ok(value):
        return httpx.Response(
            200, content=xmlrpc.client.dumps((value,), methodresponse=True),
            headers={"Content-Type": "text/xml"})


def make_nipap(mock, **kw):
    config = AdapterConfig(instance_id="nipap-test",
                           base_url="https://nipap.example.com:1337",
                           username="apiuser", password="synthetic-password",
                           auth_scheme="", retry_backoff=0.0, **kw)
    return NipapAdapter(config, transport=httpx.MockTransport(mock.handler))


async def test_nipap_list_get_and_auth():
    mock = MockNipap()
    adapter = make_nipap(mock)
    result = await adapter.list("prefix")
    assert result.total_count == 2
    prefix = result.items[0]
    assert prefix.prefix == "10.20.15.0/24"
    assert prefix.status == "assigned"          # type assignment -> assigned
    assert prefix.vrf.external_id == "1"
    assert prefix.extensions["nipap.comment"] == "floor 2"
    hosts = await adapter.list("ipaddress")
    assert [h.address for h in hosts.items] == ["10.20.15.1/32"]
    assert mock.calls[-1][1][1] == {"type": "host"}   # spec filters hosts
    vrf = await adapter.get("vrf", "1")
    assert vrf.name == "prod" and vrf.rd == "65000:1"
    headers = mock.calls[0][2]
    assert headers["authorization"].startswith("Basic ")
    assert headers["content-type"] == "text/xml"
    health = await adapter.health()
    assert health["vrf_count"] == 1 and health["live_verified"] is False
    caps = adapter.capabilities()
    assert caps.registry_id == "nipap" and caps.transport == "xml-rpc"
    await adapter.aclose()


async def test_nipap_write_gate_create_update():
    mock = MockNipap()
    adapter = make_nipap(mock)
    with pytest.raises(NotSupported):
        await adapter.create("vrf", VRF(name="dev"))
    assert not mock.calls
    await adapter.aclose()

    adapter = make_nipap(mock, allow_unverified_writes=True)
    created = await adapter.create("prefix", Prefix(
        prefix="10.20.16.0/24", description="voice",
        vrf=Ref(entity_type="vrf", external_id="1")))
    assert created.prefix == "10.20.16.0/24" and created.external_id == "99"
    add = [c for c in mock.calls if c[0] == "add_prefix"][-1]
    assert add[1][1]["type"] == "assignment"    # defaulted type
    assert add[1][1]["vrf_id"] == 1
    updated = await adapter.update("prefix", "7",
                                   Prefix(description="renamed"))
    assert updated.description == "renamed"
    edit = [c for c in mock.calls if c[0] == "edit_prefix"][-1]
    assert edit[1][1] == {"id": 7} and edit[1][2] == {"description": "renamed"}
    addr = await adapter.create("ipaddress",
                                IPAddress(address="10.20.15.2/32"))
    assert addr.address == "10.20.15.2/32"
    add = [c for c in mock.calls if c[0] == "add_prefix"][-1]
    assert add[1][1]["type"] == "host"
    await adapter.aclose()


async def test_nipap_401():
    adapter = make_nipap(MockNipap(error_status=401))
    with pytest.raises(AuthError):
        await adapter.list("vrf")
    await adapter.aclose()
