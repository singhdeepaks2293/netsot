"""Group C (CMDB/enterprise) adapter tests: MockTransport only.

Fixtures are synthetic shapes from official vendor docs crawled 2026-12-16
(see docs/vendors/group-c.md). No real credentials, no LAN, no live calls.
Per vendor: list+get normalization, create/update opt-in or honest refusal,
auth header shape, 401 -> AuthError, docs_synthetic write gate by default.
"""
import json

import httpx
import pytest

from netsot import AdapterConfig
from netsot.adapters.bmc_helix import BmcHelixAdapter
from netsot.adapters.device42 import Device42Adapter
from netsot.adapters.lansweeper import LansweeperAdapter
from netsot.adapters.oputils import OpUtilsAdapter
from netsot.adapters.servicenow import ServiceNowCmdbAdapter
from netsot.adapters.solarwinds import SolarWindsAdapter
from netsot.capabilities import ConsistencyModel, VerificationTier
from netsot.errors import AuthError, NotSupported, ValidationError
from netsot.models import ConfigurationItem, Device, IPAddress, Prefix


class Recorder:
    """Wraps a handler, recording (method, path, params, json, headers)."""

    def __init__(self, handler):
        self.handler = handler
        self.requests = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = None
        if request.content:
            try:
                body = json.loads(request.content)
            except ValueError:
                body = dict(httpx.QueryParams(request.content.decode()))
        self.requests.append({
            "method": request.method, "path": request.url.path,
            "params": dict(request.url.params), "json": body,
            "auth": request.headers.get("Authorization"),
            "apikey": request.headers.get("apiKey")})
        return self.handler(request)


def make(cls, handler, base="https://vendor.example.com", **kw):
    rec = Recorder(handler)
    config = AdapterConfig(instance_id="group-c-test", base_url=base,
                           retry_backoff=0.0, **kw)
    return cls(config, transport=httpx.MockTransport(rec)), rec


def unauthorized(request):
    return httpx.Response(401, json={"error": "synthetic unauthorized"})


# ---------------------------------------------------------------- ServiceNow
SN_CI = {"sys_id": "abc123", "name": "switch01",
         "sys_class_name": "cmdb_ci_hardware", "short_description": "core",
         "serial_number": "SYNTH1", "asset_tag": "AT-1",
         "install_status": "1", "location": "loc1",
         "u_owner": "netops", "u_environment": "prod",
         "discovery_source": "netsot"}


def sn_handler(request):
    path = request.url.path
    if path == "/api/now/identifyreconcile":
        return httpx.Response(200, json={"result": {"items": [
            {"sysId": "abc123", "operation": "INSERT",
             "className": "cmdb_ci_hardware"}]}})
    if path.startswith("/api/now/table/"):
        if path.endswith("/abc123"):
            return httpx.Response(200, json={"result": SN_CI})
        return httpx.Response(200, json={"result": [SN_CI]},
                              headers={"X-Total-Count": "1"})
    return httpx.Response(404, json={})


def sn_adapter(**kw):
    kw.setdefault("username", "svc")
    kw.setdefault("password", "synthetic")
    kw.setdefault("options", {"data_source": "netsot", "poll_interval": 0})
    return make(ServiceNowCmdbAdapter, sn_handler, **kw)


async def test_servicenow_list_get_normalization_and_basic_auth():
    adapter, rec = sn_adapter()
    result = await adapter.list("device")
    assert result.total_count == 1 and len(result.items) == 1
    dev = result.items[0]
    assert (dev.external_id, dev.name, dev.serial) == ("abc123", "switch01",
                                                       "SYNTH1")
    assert dev.site.external_id == "loc1"
    assert dev.custom_fields == {"owner": "netops", "environment": "prod"}
    assert rec.requests[0]["params"]["sysparm_limit"] == "100"
    assert rec.requests[0]["auth"].startswith("Basic ")
    one = await adapter.get("configurationitem", "abc123")
    assert one.ci_class == "cmdb_ci_hardware" and one.name == "switch01"
    caps = adapter.capabilities()
    assert caps.consistency == ConsistencyModel.BOUNDED_EVENTUAL
    assert caps.verification_tier == VerificationTier.DOCS_SYNTHETIC
    assert "delete" not in caps.operations["device"]
    assert caps.operations["site"] == ["get", "list", "search"]


async def test_servicenow_write_gate_then_ire_create():
    adapter, rec = sn_adapter()
    with pytest.raises(NotSupported, match="allow_unverified_writes"):
        await adapter.create("device", Device(name="switch01"))
    adapter2, rec2 = sn_adapter(allow_unverified_writes=True)
    created = await adapter2.create(
        "device", Device(name="switch01", serial="SYNTH1",
                         custom_fields={"owner": "netops"}))
    assert created.external_id == "abc123"
    ire = next(r for r in rec2.requests
               if r["path"] == "/api/now/identifyreconcile")
    assert ire["method"] == "POST"
    assert ire["params"]["sysparm_data_source"] == "netsot"
    item = ire["json"]["items"][0]
    assert item["className"] == "cmdb_ci_hardware"
    assert item["values"]["name"] == "switch01"
    assert item["values"]["serial_number"] == "SYNTH1"
    assert item["values"]["u_owner"] == "netops"
    # writes never touch the Table API
    assert not any(r["method"] in ("POST", "PATCH", "PUT", "DELETE")
                   and "/table/" in r["path"] for r in rec2.requests)
    with pytest.raises(NotSupported, match="delete refused"):
        await adapter2.delete("device", "abc123", confirm=True)


async def test_servicenow_ire_requires_data_source_and_bearer_auth():
    adapter, _ = make(ServiceNowCmdbAdapter, sn_handler, token="synthetic",
                      allow_unverified_writes=True,
                      options={"poll_interval": 0})
    with pytest.raises(ValidationError, match="data_source"):
        await adapter.create("device", Device(name="x"))
    adapter2, rec2 = make(ServiceNowCmdbAdapter, sn_handler, token="synthetic",
                          options={"data_source": "netsot"})
    await adapter2.list("device")
    assert rec2.requests[0]["auth"] == "Bearer synthetic"


async def test_servicenow_401():
    adapter, _ = make(ServiceNowCmdbAdapter, unauthorized,
                      username="u", password="p")
    with pytest.raises(AuthError):
        await adapter.list("device")


# ------------------------------------------------------------------ Device42
D42_DEVICE = {"id": 10, "name": "switch01", "serial_no": "SYNTH1",
              "asset_no": "AT-1", "notes": "core", "in_service": "yes",
              "type": "physical", "building": "Pune DC", "uuid": "u-1"}


def d42_handler(request):
    path = request.url.path
    if request.method == "POST":
        return httpx.Response(200, json={
            "msg": ["device added or updated", 10, "switch01", True, True],
            "code": 0})
    if path == "/api/1.0/devices/id/10/":
        return httpx.Response(200, json=D42_DEVICE)
    if path == "/api/1.0/devices/":
        return httpx.Response(200, json={"Devices": [D42_DEVICE],
                                         "total_count": 1, "limit": 100,
                                         "offset": 0})
    if path == "/api/1.0/buildings/":
        return httpx.Response(200, json={"Buildings": [
            {"id": 1, "name": "Pune DC", "address": "1 Main St"}],
            "total_count": 1})
    return httpx.Response(404, json={})


async def test_device42_list_get_and_bearer_auth():
    adapter, rec = make(Device42Adapter, d42_handler, token="synthetic")
    result = await adapter.list("device")
    assert result.total_count == 1
    dev = result.items[0]
    assert (dev.external_id, dev.name, dev.serial, dev.status) == \
        ("10", "switch01", "SYNTH1", "yes")
    assert dev.extensions["device42.building"] == "Pune DC"
    assert rec.requests[0]["auth"] == "Bearer synthetic"
    assert rec.requests[0]["params"]["limit"] == "100"
    one = await adapter.get("device", "10")
    assert one.name == "switch01"
    site = (await adapter.list("site")).items[0]
    assert site.physical_address == "1 Main St"


async def test_device42_create_update_opt_in_form_post():
    adapter, _ = make(Device42Adapter, d42_handler,
                      username="u", password="p")
    with pytest.raises(NotSupported, match="allow_unverified_writes"):
        await adapter.create("device", Device(name="switch01"))
    adapter2, rec2 = make(Device42Adapter, d42_handler, username="u",
                          password="p", allow_unverified_writes=True)
    created = await adapter2.create("device", Device(name="switch01",
                                                     serial="SYNTH1"))
    assert created.external_id == "10"
    post = next(r for r in rec2.requests if r["method"] == "POST")
    assert post["json"] == {"name": "switch01", "serial_no": "SYNTH1"}
    assert post["auth"].startswith("Basic ")
    updated = await adapter2.update("device", "10",
                                    Device(description="edge"))
    assert updated.external_id == "10"
    posts = [r for r in rec2.requests if r["method"] == "POST"]
    assert posts[-1]["json"] == {"notes": "edge", "id": "10"}


async def test_device42_401():
    adapter, _ = make(Device42Adapter, unauthorized, token="x")
    with pytest.raises(AuthError):
        await adapter.list("device")


# ----------------------------------------------------------------- BMC Helix
BMC_INST = {"instance_id": "ID001",
            "class_name_key": {"name": "BMC_ComputerSystem",
                               "namespace": "BMC.CORE"},
            "dataset_id": "BMC.ASSET",
            "attributes": {"Name": "switch01", "SerialNumber": "SYNTH1",
                           "AssetID": "AT-1", "ShortDescription": "core"}}


def bmc_handler(request):
    path = request.url.path
    if request.method == "POST":
        return httpx.Response(200, json={"instance_ids": ["ID001"]})
    if request.method == "PATCH":
        return httpx.Response(200, json={})
    if path.endswith("/ID001"):
        return httpx.Response(200, json={"instances": [BMC_INST],
                                         "num_matches": 1})
    if "/instances/" in path:
        return httpx.Response(200, json={"instances": [BMC_INST],
                                         "num_matches": 1})
    return httpx.Response(404, json={})


async def test_bmc_list_get_and_arjwt_auth():
    adapter, rec = make(BmcHelixAdapter, bmc_handler, token="synthetic-jwt")
    result = await adapter.list("device")
    assert result.total_count == 1
    dev = result.items[0]
    assert (dev.external_id, dev.name, dev.serial) == ("ID001", "switch01",
                                                       "SYNTH1")
    assert dev.extensions["bmc.dataset_id"] == "BMC.ASSET"
    assert rec.requests[0]["auth"] == "AR-JWT synthetic-jwt"
    assert "/BMC.ASSET/BMC.CORE/BMC_ComputerSystem" in rec.requests[0]["path"]
    one = await adapter.get("device", "ID001")
    assert one.asset_tag == "AT-1"
    ci = (await adapter.list("configurationitem")).items[0]
    assert ci.ci_class == "BMC_ComputerSystem"


async def test_bmc_create_update_opt_in():
    adapter, _ = make(BmcHelixAdapter, bmc_handler, token="t")
    with pytest.raises(NotSupported, match="allow_unverified_writes"):
        await adapter.create("device", Device(name="switch01"))
    adapter2, rec2 = make(BmcHelixAdapter, bmc_handler, token="t",
                          allow_unverified_writes=True,
                          options={"dataset": "BMC.SANDBOX"})
    created = await adapter2.create("device", Device(name="switch01",
                                                     serial="SYNTH1"))
    assert created.external_id == "ID001"
    post = next(r for r in rec2.requests if r["method"] == "POST")
    assert "/BMC.SANDBOX/" in post["path"]
    inst = post["json"]["instances"][0]
    assert inst["attributes"] == {"Name": "switch01",
                                  "SerialNumber": "SYNTH1"}
    assert inst["class_name_key"]["name"] == "BMC_ComputerSystem"
    updated = await adapter2.update("device", "ID001",
                                    Device(description="edge"))
    assert updated.external_id == "ID001"
    patch = next(r for r in rec2.requests if r["method"] == "PATCH")
    assert patch["json"]["instances"][0]["instance_id"] == "ID001"


async def test_bmc_401():
    adapter, _ = make(BmcHelixAdapter, unauthorized, token="t")
    with pytest.raises(AuthError):
        await adapter.list("device")


# ---------------------------------------------------------------- SolarWinds
SW_NODE = {"NodeID": 7, "Caption": "switch01", "IPAddress": "10.0.0.7",
           "Status": 1, "Vendor": "Cisco", "MachineType": "C9300",
           "SysName": "switch01", "TotalRows": 1,
           "Uri": "swis://orion.example.com/Orion/Orion.Nodes/NodeID=7"}


def sw_handler(request):
    path = request.url.path
    if path.endswith("/Query"):
        return httpx.Response(200, json={"results": [SW_NODE]})
    if "/Create/Orion.Nodes" in path:
        return httpx.Response(
            200, json="swis://orion.example.com/Orion/Orion.Nodes/NodeID=7")
    if "/Invoke/" in path:
        return httpx.Response(200, json=True)
    if "NodeID=7" in path:
        return httpx.Response(200, json={})
    return httpx.Response(404, json={})


def sw_adapter(**kw):
    kw.setdefault("username", "orion-user")
    kw.setdefault("password", "synthetic")
    return make(SolarWindsAdapter, sw_handler,
                base="https://orion.example.com:17778", **kw)


async def test_solarwinds_swql_list_get_basic_auth():
    adapter, rec = sw_adapter()
    result = await adapter.list("device")
    assert result.total_count == 1
    dev = result.items[0]
    assert (dev.external_id, dev.name, dev.status) == ("7", "switch01", "1")
    assert dev.extensions["solarwinds.swis.IPAddress"] == "10.0.0.7"
    query_req = rec.requests[0]
    assert query_req["method"] == "POST"
    assert query_req["path"].endswith(
        "/SolarWinds/InformationService/v3/Json/Query")
    assert "FROM Orion.Nodes" in query_req["json"]["query"]
    assert "WITH ROWS 1 TO 100 WITH TOTALROWS" in query_req["json"]["query"]
    assert query_req["auth"].startswith("Basic ")
    one = await adapter.get("ipaddress", "7")
    assert one.address == "10.0.0.7" and one.dns_name == "switch01"
    get_req = rec.requests[-1]
    assert get_req["json"]["parameters"] == {"id": 7}   # bound, not interpolated


async def test_solarwinds_create_update_invoke_opt_in():
    adapter, _ = sw_adapter()
    with pytest.raises(NotSupported, match="allow_unverified_writes"):
        await adapter.create("device", Device(name="switch01"))
    with pytest.raises(NotSupported, match="allow_unverified_writes"):
        await adapter.invoke("Orion.Nodes", "PollNow", 7)
    adapter2, rec2 = sw_adapter(
        allow_unverified_writes=True,
        options={"node_create_defaults": {"EngineID": 1,
                                          "ObjectSubType": "ICMP"}})
    created = await adapter2.create("device", Device(name="switch01"))
    assert created.external_id == "7"
    create_req = next(r for r in rec2.requests if "/Create/" in r["path"])
    assert create_req["json"]["Caption"] == "switch01"
    assert create_req["json"]["EngineID"] == 1
    updated = await adapter2.update("device", "7", Device(name="switch02"))
    assert updated.external_id == "7"
    assert await adapter2.invoke("Orion.Nodes", "PollNow", 7) is True
    invoke_req = next(r for r in rec2.requests if "/Invoke/" in r["path"])
    assert invoke_req["path"].endswith("/Invoke/Orion.Nodes/PollNow")
    assert invoke_req["json"] == [7]
    with pytest.raises(NotSupported, match="read-only"):
        await adapter2.create("ipaddress", IPAddress(address="10.0.0.9"))


async def test_solarwinds_401():
    adapter, _ = make(SolarWindsAdapter, unauthorized,
                      base="https://orion.example.com:17778",
                      username="u", password="p")
    with pytest.raises(AuthError):
        await adapter.list("device")


# ------------------------------------------------------------------- OpUtils
OP_SUBNET = {"subnetid": "303", "subnet-address-cidr": "10.20.15.0/24",
             "subnet-name": "users", "subnet-description": "user lan",
             "subnet-mask": "255.255.255.0"}
OP_IP = {"resource-id": "763", "ip-address": "10.20.15.1",
         "status": "Used", "ip-to-dns": "gw.example.com",
         "mac-address": "AA:BB:CC:DD:EE:FF", "reserved-status": "Reserved"}
OP_SWITCH = {"switch-id": "4161", "system-name": "switch01",
             "switch-name": "10.20.15.2", "ip-address": "10.20.15.2",
             "switch-type": "Cisco", "scan-status": "Scanned",
             "system-description": "core switch"}


def op_handler(request):
    path = request.url.path
    if path.endswith("getAllSubnetSummary"):
        return httpx.Response(200, json={"total": "1", "records": "1",
                                         "page": "1", "rows": [OP_SUBNET],
                                         "status": "Success"})
    if path.endswith("getAllAddresses"):
        return httpx.Response(200, json={"total": "1", "records": "1",
                                         "page": "1", "rows": [OP_IP],
                                         "status": "Success"})
    if path.endswith("getAllSwitchesSummary"):
        return httpx.Response(200, json={"rows": [OP_SWITCH],
                                         "status": "Success"})
    if request.method == "POST":
        return httpx.Response(200, json={"input": {}, "status": "Success"})
    return httpx.Response(404, json={})


async def test_oputils_list_get_and_apikey_header():
    adapter, rec = make(OpUtilsAdapter, op_handler, token="synthetic-key")
    prefix = (await adapter.list("prefix")).items[0]
    assert (prefix.external_id, prefix.prefix) == ("303", "10.20.15.0/24")
    assert rec.requests[0]["apikey"] == "synthetic-key"
    assert "apiKey" not in rec.requests[0]["params"]   # secret not in URL
    assert rec.requests[0]["params"]["rows"] == "100"
    ip = await adapter.get("ipaddress", "763")
    assert (ip.address, ip.status, ip.dns_name) == \
        ("10.20.15.1", "Used", "gw.example.com")
    dev = (await adapter.list("device")).items[0]
    assert (dev.external_id, dev.name, dev.status) == \
        ("4161", "switch01", "Scanned")


async def test_oputils_create_update_opt_in_and_refusals():
    adapter, _ = make(OpUtilsAdapter, op_handler, token="k")
    with pytest.raises(NotSupported, match="allow_unverified_writes"):
        await adapter.create("prefix", Prefix(prefix="10.20.15.0/24"))
    adapter2, rec2 = make(OpUtilsAdapter, op_handler, token="k",
                          allow_unverified_writes=True,
                          options={"credential_names": "Public"})
    created = await adapter2.create("prefix", Prefix(prefix="10.20.15.0/24"))
    assert created.external_id == "303"
    add = next(r for r in rec2.requests if r["path"].endswith("addSubnet"))
    assert add["params"]["subnetAddress"] == "10.20.15.0"
    assert add["params"]["subnetMask"] == "255.255.255.0"
    updated = await adapter2.update("ipaddress", "763",
                                    IPAddress(status="Reserved"))
    assert updated.external_id == "763"
    upd = next(r for r in rec2.requests if r["path"].endswith("updateIPState"))
    assert upd["params"]["markAs"] == "Reserved"
    assert upd["params"]["IPADDRESS"] == "10.20.15.1"
    with pytest.raises(NotSupported, match="no documented action"):
        await adapter2.update("device", "4161", Device(name="x"))
    with pytest.raises(NotSupported, match="delete is not implemented"):
        await adapter2.delete("prefix", "303", confirm=True)


async def test_oputils_401():
    adapter, _ = make(OpUtilsAdapter, unauthorized, token="k")
    with pytest.raises(AuthError):
        await adapter.list("prefix")


# ---------------------------------------------------------------- Lansweeper
LS_ASSET = {"key": "asset-key-1",
            "assetBasicInfo": {"name": "switch01", "description": "core",
                               "type": "Switch", "subType": "Network",
                               "ipAddress": "10.0.0.7",
                               "mac": "AA:BB:CC:DD:EE:FF",
                               "fqdn": "switch01.example.com"},
            "url": "https://app.lansweeper.com/asset/1"}


def ls_handler(request):
    body = json.loads(request.content)
    query = body["query"]
    if "authorizedSites" in query:
        return httpx.Response(200, json={"data": {"authorizedSites": {
            "sites": [{"id": "site-1", "name": "Pune"}]}}})
    if "page: NEXT" in query:
        return httpx.Response(200, json={"data": {"site": {
            "assetResources": {"total": 2,
                               "pagination": {"limit": 100, "current": "c1",
                                              "next": None, "page": "NEXT"},
                               "items": []}}}})
    return httpx.Response(200, json={"data": {"site": {
        "assetResources": {"total": 2,
                           "pagination": {"limit": 100, "current": "c1",
                                          "next": "cursor-2", "page": "FIRST"},
                           "items": [LS_ASSET]}}}})


async def test_lansweeper_list_get_and_pat_auth():
    adapter, rec = make(LansweeperAdapter, ls_handler, token="synthetic-pat",
                        base="https://api.lansweeper.com",
                        options={"site_id": "site-1"})
    result = await adapter.list("device")
    assert result.total_count == 2 and len(result.items) == 1
    dev = result.items[0]
    assert (dev.external_id, dev.name) == ("asset-key-1", "switch01")
    assert dev.extensions["lansweeper.ipAddress"] == "10.0.0.7"
    assert rec.requests[0]["auth"] == "Token synthetic-pat"
    assert rec.requests[0]["path"] == "/api/v2/graphql"
    assert "assetResources" in rec.requests[0]["json"]["query"]
    # cursor pagination followed
    assert any("page: NEXT" in r["json"]["query"] for r in rec.requests)
    assert any('"cursor-2"' in r["json"]["query"] for r in rec.requests)
    ci = await adapter.get("configurationitem", "asset-key-1")
    assert ci.ci_class == "Switch"
    site = (await adapter.list("site")).items[0]
    assert (site.external_id, site.name) == ("site-1", "Pune")
    ip = (await adapter.list("ipaddress")).items[0]
    assert ip.address == "10.0.0.7"


async def test_lansweeper_read_only_refusal_and_site_id_required():
    adapter, _ = make(LansweeperAdapter, ls_handler, token="pat",
                      base="https://api.lansweeper.com",
                      options={"site_id": "site-1"},
                      allow_unverified_writes=True)
    with pytest.raises(NotSupported, match="read-only"):
        await adapter.create("device", Device(name="x"))
    with pytest.raises(NotSupported, match="read-only"):
        await adapter.update("device", "asset-key-1", Device(name="y"))
    adapter2, _ = make(LansweeperAdapter, ls_handler, token="pat",
                       base="https://api.lansweeper.com")
    with pytest.raises(ValidationError, match="site_id"):
        await adapter2.list("device")
    assert adapter.capabilities().read_only is True


async def test_lansweeper_401():
    adapter, _ = make(LansweeperAdapter, unauthorized, token="pat",
                      base="https://api.lansweeper.com",
                      options={"site_id": "site-1"})
    with pytest.raises(AuthError):
        await adapter.list("device")


# ------------------------------------------------------------- cross-cutting
async def test_group_c_capabilities_honest_tiers():
    cases = [
        (ServiceNowCmdbAdapter, {"options": {"data_source": "netsot"}}),
        (Device42Adapter, {}),
        (BmcHelixAdapter, {}),
        (SolarWindsAdapter, {}),
        (OpUtilsAdapter, {}),
        (LansweeperAdapter, {"options": {"site_id": "site-1"}}),
    ]
    for cls, kw in cases:
        adapter, _ = make(cls, unauthorized, token="t", **kw)
        caps = adapter.capabilities()
        assert caps.verification_tier == VerificationTier.DOCS_SYNTHETIC
        assert caps.live_verified is False
        assert "configurationitem" in caps.operations
        assert caps.operations["configurationitem"]  # no scaffold empties
