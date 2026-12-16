"""Group D adapter tests: MockTransport only, synthetic fixtures shaped
from official docs crawled 2026-12-16 (docs/vendors/group-d.md).
No real credentials, no LAN, no live calls (PeeringDB live evidence is
recorded in group-d.md, not re-run here)."""
import base64
import json

import httpx
import pytest

from netsot import AdapterConfig
from netsot.adapters.gestioip import GestioIpAdapter
from netsot.adapters.jira_assets import JiraAssetsAdapter
from netsot.adapters.netdisco import NetdiscoAdapter
from netsot.adapters.netterrain import NetTerrainAdapter
from netsot.adapters.opendcim import OpenDcimAdapter
from netsot.adapters.peeringdb import PeeringDbAdapter
from netsot.adapters.ralph import RalphAdapter
from netsot.adapters.suzieq import SuzieQAdapter
from netsot.adapters.teemip import TeemIpAdapter
from netsot.adapters.ucmdb import UcmdbAdapter
from netsot.capabilities import VerificationTier
from netsot.errors import NotSupported
from netsot.models import (ConfigurationItem, Device, IPAddress, Prefix,
                           Provider, VLAN)

TOKEN = "synthetic-token"


class Recorder:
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
            "params": dict(request.url.params), "body": body,
            "headers": {k.lower(): v for k, v in request.headers.items()}})
        return self.handler(request)


def make(cls, handler, base="https://vendor.example.com", **kw):
    rec = Recorder(handler)
    config = AdapterConfig(instance_id="group-d-test", base_url=base,
                           retry_backoff=0.0, **kw)
    return cls(config, transport=httpx.MockTransport(rec)), rec


def ok(payload, status=200):
    return lambda request: httpx.Response(status, json=payload)


# ---------------------------------------------------------------- Ralph
RALPH_DEVICE = {"id": 3, "hostname": "switch01", "sn": "SYN123",
                "barcode": "BC1", "status": "in use",
                "model": {"id": 5, "name": "C9300"}, "rack": {"id": 2}}


def ralph_handler(request):
    if request.url.path == "/api/data-center-assets/":
        if request.method == "POST":
            return httpx.Response(201, json={**json.loads(request.content),
                                             "id": 9})
        return httpx.Response(200, json={"count": 1, "next": None,
                                         "results": [RALPH_DEVICE]})
    if request.url.path == "/api/data-center-assets/3/":
        return httpx.Response(200, json=RALPH_DEVICE)
    return httpx.Response(404, json={})


async def test_ralph_list_get_auth_and_write_gate():
    adapter, rec = make(RalphAdapter, ralph_handler, token=TOKEN)
    result = await adapter.list("device")
    assert result.items[0].name == "switch01"
    assert result.items[0].serial == "SYN123"
    assert result.items[0].device_type.external_id == "5"
    got = await adapter.get("device", "3")
    assert got.external_id == "3" and got.asset_tag == "BC1"
    assert rec.requests[0]["headers"]["authorization"] == f"Token {TOKEN}"
    # docs_synthetic write gate: refused by default, no request sent
    n = len(rec.requests)
    with pytest.raises(NotSupported):
        await adapter.create("device", Device(name="new01"))
    assert len(rec.requests) == n


async def test_ralph_create_opt_in():
    adapter, rec = make(RalphAdapter, ralph_handler, token=TOKEN,
                        allow_unverified_writes=True)
    created = await adapter.create("device", Device(name="new01",
                                                    serial="S1"))
    assert created.external_id == "9" and created.name == "new01"
    assert rec.requests[-1]["body"] == {"hostname": "new01", "sn": "S1"}


# ---------------------------------------------------------------- openDCIM
async def test_opendcim_scaffold_refuses_everything():
    adapter, rec = make(OpenDcimAdapter, ok({}))
    caps = adapter.capabilities()
    assert caps.operations == {} and caps.read is False
    assert caps.verification_tier == VerificationTier.NONE
    for call in (adapter.list("device"), adapter.get("device", "1"),
                 adapter.create("device", Device(name="x")),
                 adapter.delete("device", "1", confirm=True),
                 adapter.health()):
        with pytest.raises(NotSupported):
            await call
    assert rec.requests == []


# ---------------------------------------------------------------- TeemIP
def teemip_handler(request):
    form = dict(httpx.QueryParams(request.content.decode()))
    op = json.loads(form["json_data"])
    cls = op["class"]
    if op["operation"] == "core/create":
        fields = {**op["fields"], "id": 77}
        return httpx.Response(200, json={"code": 0, "message": "",
            "objects": {f"{cls}::77": {"key": 77, "fields": fields}}})
    rows = {
        "IPv4Subnet": {"id": 10, "ip": "10.20.15.0",
                       "mask": "255.255.255.0", "status": "allocated",
                       "org_id": 4},
        "IPv4Address": {"id": 11, "ip": "10.20.15.1", "status": "allocated",
                        "fqdn": "gw.example.com", "org_id": 4},
        "Organization": {"id": 4, "name": "Acme", "status": "active"},
    }
    row = rows[cls]
    return httpx.Response(200, json={"code": 0, "message": "Found: 1",
        "objects": {f"{cls}::{row['id']}": {"key": row["id"],
                                            "fields": row}}})


async def test_teemip_list_get_prefix_ip_and_auth():
    adapter, rec = make(TeemIpAdapter, teemip_handler, token=TOKEN,
                        auth_scheme="")
    prefixes = await adapter.list("prefix")
    assert prefixes.items[0].prefix == "10.20.15.0/24"
    assert prefixes.items[0].tenant.external_id == "4"
    ip = await adapter.get("ipaddress", "11")
    assert ip.address == "10.20.15.1" and ip.dns_name == "gw.example.com"
    form = rec.requests[0]["body"]
    assert form["auth_token"] == TOKEN and form["version"] == "1.3"
    assert json.loads(form["json_data"])["operation"] == "core/get"
    assert "authorization" not in rec.requests[0]["headers"]


async def test_teemip_create_gate_and_opt_in():
    adapter, _ = make(TeemIpAdapter, teemip_handler, token=TOKEN,
                      auth_scheme="")
    with pytest.raises(NotSupported):
        await adapter.create("prefix", Prefix(prefix="10.0.0.0/24"))
    adapter2, rec = make(TeemIpAdapter, teemip_handler, token=TOKEN,
                         auth_scheme="", allow_unverified_writes=True)
    created = await adapter2.create(
        "prefix", Prefix(prefix="10.0.0.0/24", status="allocated"))
    assert created.external_id == "77"
    fields = json.loads(rec.requests[-1]["body"]["json_data"])["fields"]
    assert fields == {"status": "allocated", "ip": "10.0.0.0",
                      "mask": "255.255.255.0"}


# ---------------------------------------------------------------- GestióIP
def gestioip_handler(request):
    form = dict(httpx.QueryParams(request.content.decode()))
    rt = form["request_type"]
    net = {"id": "5", "IP": "192.168.22.0", "BM": "25",
           "descr": "Test Network", "site": "NY"}
    host = {"id": "8", "IP": "192.168.22.10", "hostname": "host01",
            "descr": "synthetic"}
    if rt == "listNetworks":
        payload = {"listNetworksResult": {"error": "",
                   "NetworkList": {"Network": [net]}}}
    elif rt == "readNetwork":
        payload = {"readNetworkResult": {"error": "",
                   "Network": {**net, "IP": form["ip"]}}}
    elif rt == "listHosts":
        payload = {"listHostsResult": {"error": "",
                   "HostList": {"Host": host}}}   # single item as dict
    elif rt == "readHost":
        payload = {"readHostResult": {"error": "",
                   "Host": {**host, "IP": form["ip"]}}}
    elif rt == "listVlans":
        payload = {"listVlansResult": {"error": "",
                   "VlanList": {"Vlan": ["2,15,users,prod"]}}}
    elif rt == "readVlan":
        payload = {"readVlanResult": {"error": "", "vlan": {
            "id": form["vlan_id"], "number": "15", "name": "users",
            "comment": "prod"}}}
    elif rt == "createVlan":
        payload = {"createVlanResult": {"error": "", "vlan": {
            "new_id": "9", "new_number": form["new_number"],
            "new_name": form["new_name"]}}}
    else:
        return httpx.Response(404, json={})
    return httpx.Response(200, json=payload)


async def test_gestioip_list_get_and_basic_auth():
    adapter, rec = make(GestioIpAdapter, gestioip_handler,
                        username="apiuser", password="synthetic-pw",
                        auth_scheme="")
    prefixes = await adapter.list("prefix")
    assert prefixes.items[0].prefix == "192.168.22.0/25"
    assert prefixes.items[0].external_id == "192.168.22.0"  # IP identity
    got = await adapter.get("prefix", "192.168.22.0/25")
    assert got.description == "Test Network"
    hosts = await adapter.list("ipaddress")
    assert hosts.items[0].address == "192.168.22.10"
    assert hosts.items[0].dns_name == "host01"
    vlans = await adapter.list("vlan")
    assert vlans.items[0].vid == 15 and vlans.items[0].name == "users"
    vlan = await adapter.get("vlan", "2")
    assert vlan.vid == 15 and vlan.description == "prod"
    expect = "Basic " + base64.b64encode(b"apiuser:synthetic-pw").decode()
    assert rec.requests[0]["headers"]["authorization"] == expect
    assert rec.requests[0]["body"]["client_name"] == "DEFAULT"
    assert rec.requests[0]["body"]["output_type"] == "json"


async def test_gestioip_create_gate_and_opt_in():
    kw = dict(username="apiuser", password="synthetic-pw", auth_scheme="")
    adapter, _ = make(GestioIpAdapter, gestioip_handler, **kw)
    with pytest.raises(NotSupported):
        await adapter.create("vlan", VLAN(vid=20, name="iot"))
    adapter2, rec = make(GestioIpAdapter, gestioip_handler,
                         allow_unverified_writes=True, **kw)
    created = await adapter2.create("vlan", VLAN(vid=20, name="iot"))
    assert created.vid == 20 and created.name == "iot"
    assert rec.requests[-1]["body"]["request_type"] == "createVlan"


# ---------------------------------------------------------------- UCMDB
UCMDB_CI = {"ucmdbId": 42, "type": "node",
            "properties": {"name": "switch01", "os": "IOS-XE"}}


def ucmdb_handler(request):
    path = request.url.path
    if path.endswith("/authenticate"):
        return httpx.Response(200, json={"token": "synthetic-jwt"})
    if path.endswith("/topology"):
        return httpx.Response(200, json={"cis": [UCMDB_CI], "relations": []})
    if path.endswith("/dataModel") and request.method == "POST":
        return httpx.Response(200, json={"addedCis": [42]})
    if "/dataModel/ci/" in path:
        return httpx.Response(200, json=UCMDB_CI)
    return httpx.Response(404, json={})


async def test_ucmdb_list_get_authenticate_flow():
    adapter, rec = make(UcmdbAdapter, ucmdb_handler,
                        base="https://ucmdb.example.com/rest-api",
                        username="admin", password="synthetic-pw",
                        auth_scheme="", options={"tql_name": "AllNodes"})
    result = await adapter.list("configurationitem")
    assert result.items[0].name == "switch01"
    assert result.items[0].ci_class == "node"
    assert result.items[0].attributes == {"os": "IOS-XE"}
    got = await adapter.get("configurationitem", "42")
    assert got.external_id == "42"
    # authenticate first (body shape is a documented assumption), then JWT
    assert rec.requests[0]["path"].endswith("/authenticate")
    assert rec.requests[0]["body"]["username"] == "admin"
    assert rec.requests[1]["headers"]["authorization"] == \
        "Bearer synthetic-jwt"
    assert rec.requests[1]["body"] == "AllNodes"


async def test_ucmdb_list_requires_tql_and_write_gate():
    adapter, _ = make(UcmdbAdapter, ucmdb_handler, token=TOKEN,
                      auth_scheme="Bearer")
    with pytest.raises(NotSupported):
        await adapter.list("configurationitem")
    with pytest.raises(NotSupported):
        await adapter.create("configurationitem",
                             ConfigurationItem(name="x", ci_class="node"))
    adapter2, rec = make(UcmdbAdapter, ucmdb_handler, token=TOKEN,
                         auth_scheme="", allow_unverified_writes=True)
    created = await adapter2.create(
        "configurationitem",
        ConfigurationItem(name="switch01", ci_class="node",
                          attributes={"os": "IOS-XE"}))
    assert created.external_id == "42"
    assert rec.requests[0]["headers"]["authorization"] == f"Bearer {TOKEN}"
    assert rec.requests[0]["body"]["cis"][0]["properties"] == \
        {"name": "switch01", "os": "IOS-XE"}


# ---------------------------------------------------------------- Jira Assets
JIRA_OBJ = {"id": "88", "label": "SYD-1", "name": "SYD-1",
            "objectKey": "ITSM-88",
            "objectType": {"id": "23", "name": "Office"},
            "attributes": [{"objectTypeAttributeId": "135",
                            "objectAttributeValues": [{"value": "SYD-1"}]},
                           {"objectTypeAttributeId": "140",
                            "objectAttributeValues": [{"value": "AU"}]}]}


def jira_handler(request):
    path = request.url.path
    if path.endswith("/object/aql"):
        return httpx.Response(200, json={
            "startAt": 0, "maxResults": 25, "total": 1, "isLast": True,
            "values": [JIRA_OBJ],
            "objectTypeAttributes": [{"id": "135", "name": "Name"},
                                     {"id": "140", "name": "Country"}]})
    if path.endswith("/object/create"):
        return httpx.Response(201, json=JIRA_OBJ)
    if "/object/" in path:
        return httpx.Response(200, json=JIRA_OBJ)
    return httpx.Response(404, json={})


JIRA_BASE = "https://api.atlassian.com/jsm/assets/workspace/ws1/v1"


async def test_jira_assets_list_get_bearer():
    adapter, rec = make(JiraAssetsAdapter, jira_handler, base=JIRA_BASE,
                        token=TOKEN, auth_scheme="Bearer",
                        options={"aql": "objectType = Office"})
    result = await adapter.list("configurationitem")
    item = result.items[0]
    assert item.name == "SYD-1" and item.ci_class == "Office"
    assert item.attributes == {"Name": "SYD-1", "Country": "AU"}
    got = await adapter.get("configurationitem", "88")
    assert got.external_id == "88"
    assert rec.requests[0]["headers"]["authorization"] == f"Bearer {TOKEN}"
    assert rec.requests[0]["body"]["qlQuery"] == "objectType = Office"


async def test_jira_assets_write_gate_and_attribute_ids():
    opts = {"object_type_id": "23", "attribute_ids": {"name": "135"}}
    adapter, _ = make(JiraAssetsAdapter, jira_handler, base=JIRA_BASE,
                      token=TOKEN, auth_scheme="Bearer", options=opts)
    with pytest.raises(NotSupported):
        await adapter.create("configurationitem",
                             ConfigurationItem(name="SYD-2"))
    adapter2, rec = make(JiraAssetsAdapter, jira_handler, base=JIRA_BASE,
                         token=TOKEN, auth_scheme="Bearer", options=opts,
                         allow_unverified_writes=True)
    created = await adapter2.create("configurationitem",
                                    ConfigurationItem(name="SYD-2"))
    assert created.external_id == "88"
    assert rec.requests[-1]["body"] == {
        "objectTypeId": "23",
        "attributes": [{"objectTypeAttributeId": "135",
                        "objectAttributeValues": [{"value": "SYD-2"}]}]}


# ---------------------------------------------------------------- netTerrain
def netterrain_handler(request):
    path = request.url.path
    node = {"name": "switch01", "node_type": "https://nt.example.com/wapi/v1/node_types/1",
            "parent_diagram": "https://nt.example.com/wapi/v1/diagrams/1",
            "href": "https://nt.example.com/wapi/v1/nodes/7"}
    if path.endswith("/wapi/v1/nodes") and request.method == "GET":
        return httpx.Response(200, json={
            "page": 1, "per_page": 100, "total_items": 1, "total_pages": 1,
            "_items": [node], "_links": {}})
    if path.endswith("/wapi/v1/nodes") and request.method == "POST":
        return httpx.Response(201, json={**node, **json.loads(request.content)})
    if path.endswith("/wapi/v1/nodes/7"):
        return httpx.Response(200, json=node)
    return httpx.Response(404, json={})


async def test_netterrain_list_get_bearer():
    adapter, rec = make(NetTerrainAdapter, netterrain_handler,
                        base="https://nt.example.com", token=TOKEN,
                        auth_scheme="Bearer")
    result = await adapter.list("device")
    assert result.items[0].name == "switch01"
    assert result.items[0].external_id == "7"      # href trailing segment
    got = await adapter.get("device", "7")
    assert got.extensions["netterrain.href"].endswith("/nodes/7")
    assert rec.requests[0]["headers"]["authorization"] == f"Bearer {TOKEN}"
    assert rec.requests[0]["params"]["expand"] == "self"


async def test_netterrain_write_gate_and_opt_in():
    adapter, _ = make(NetTerrainAdapter, netterrain_handler,
                      base="https://nt.example.com", token=TOKEN,
                      auth_scheme="Bearer")
    with pytest.raises(NotSupported):
        await adapter.create("device", Device(name="new01"))
    adapter2, _ = make(NetTerrainAdapter, netterrain_handler,
                       base="https://nt.example.com", token=TOKEN,
                       auth_scheme="Bearer", allow_unverified_writes=True)
    created = await adapter2.create("device", Device(name="new01"))
    assert created.name == "new01"


# ---------------------------------------------------------------- SuzieQ (RO)
SUZIEQ_ROW = {"hostname": "switch01", "namespace": "prod",
              "model": "C9300", "serialNumber": "SYN123",
              "status": "alive", "vendor": "Cisco", "os": "iosxe"}


async def test_suzieq_list_get_access_token():
    adapter, rec = make(SuzieQAdapter, ok([SUZIEQ_ROW]), token=TOKEN,
                        auth_scheme="")
    result = await adapter.list("device")
    assert result.items[0].name == "switch01"
    assert result.items[0].serial == "SYN123"
    assert result.completeness.value == "unknown"
    got = await adapter.get("device", "switch01")
    assert got.external_id == "switch01"
    assert rec.requests[0]["headers"]["access_token"] == TOKEN
    assert "authorization" not in rec.requests[0]["headers"]


# ---------------------------------------------------------------- Netdisco (RO)
NETDISCO_ROW = {"ip": "10.0.0.1", "dns": "switch01.example.com",
                "name": "switch01", "vendor": "cisco", "model": "C9300",
                "serial": "SYN123", "os": "iosxe", "location": "Pune"}


def netdisco_handler(request):
    if "/search/device" in request.url.path:
        return httpx.Response(200, json=[NETDISCO_ROW])
    return httpx.Response(200, json=NETDISCO_ROW)


async def test_netdisco_list_get_apikey():
    adapter, rec = make(NetdiscoAdapter, netdisco_handler, token=TOKEN,
                        auth_scheme="")
    result = await adapter.list("device")
    assert result.items[0].name == "switch01.example.com"
    assert result.items[0].external_id == "10.0.0.1"
    got = await adapter.get("device", "10.0.0.1")
    assert got.extensions["netdisco.vendor"] == "cisco"
    assert rec.requests[0]["headers"]["authorization"] == f"Apikey {TOKEN}"


# ---------------------------------------------------------------- PeeringDB (RO)
PEERING_NET = {"id": 1, "org_id": 8897, "name": "Example Net (AS65000)",
               "asn": 65000, "status": "ok", "website": "https://example.com"}


def peeringdb_handler(request):
    skip = int(request.url.params.get("skip", 0))
    data = [PEERING_NET] if skip == 0 else []
    return httpx.Response(200, json={"data": data, "meta": {}})


async def test_peeringdb_list_get_anonymous_and_live_tier():
    adapter, rec = make(PeeringDbAdapter, peeringdb_handler,
                        base="https://www.peeringdb.com", auth_scheme="")
    result = await adapter.list("provider", {"limit": 1})
    assert result.items[0].asn == 65000
    assert result.items[0].external_id == "1"
    got = await adapter.get("provider", "1")
    assert got.name == "Example Net (AS65000)"
    assert "authorization" not in rec.requests[0]["headers"]  # guest read
    caps = adapter.capabilities()
    # live evidence 2026-12-16: single GET /api/net?limit=1 -> 200
    assert caps.verification == {"list": VerificationTier.LIVE,
                                 "get": VerificationTier.LIVE}
    assert caps.live_verified is False      # no blanket live claim
    assert caps.read_only is True


async def test_peeringdb_api_key_header():
    adapter, rec = make(PeeringDbAdapter, peeringdb_handler,
                        base="https://www.peeringdb.com", token=TOKEN,
                        auth_scheme="")
    await adapter.list("provider", {"limit": 1})
    assert rec.requests[0]["headers"]["authorization"] == f"Api-Key {TOKEN}"


# ---------------------------------------------------------------- read-only
@pytest.mark.parametrize("cls,entity,model,handler", [
    (SuzieQAdapter, "device", Device(name="x"), ok([SUZIEQ_ROW])),
    (NetdiscoAdapter, "device", Device(name="x"), netdisco_handler),
    (PeeringDbAdapter, "provider", Provider(name="x"), peeringdb_handler),
])
async def test_read_only_refusal_even_with_opt_in(cls, entity, model, handler):
    adapter, rec = make(cls, handler, token=TOKEN, auth_scheme="",
                        allow_unverified_writes=True)
    with pytest.raises(NotSupported):
        await adapter.create(entity, model)
    with pytest.raises(NotSupported):
        await adapter.update(entity, "1", model)
    with pytest.raises(NotSupported):
        await adapter.delete(entity, "1", confirm=True)
    assert rec.requests == []               # refused before any HTTP
    caps = adapter.capabilities()
    assert caps.read_only is True and caps.write is False
    assert "create" not in caps.operations[entity]
