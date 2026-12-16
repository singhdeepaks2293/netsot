"""Synthetic, redacted NetBox fixtures via httpx.MockTransport. No real data,
no real credentials (token below is a synthetic test string)."""
import copy
import json

import httpx
import pytest

from netsot import AdapterConfig
from netsot.adapters.netbox import NetBoxAdapter

BASE = "https://netbox.example.com"
TOKEN = "synthetic-test-token"

SITE = {"id": 1, "url": f"{BASE}/api/dcim/sites/1/", "display": "Pune DC",
        "name": "Pune DC", "slug": "pune-dc",
        "status": {"value": "active", "label": "Active"},
        "tenant": None, "physical_address": "", "description": "primary",
        "tags": [{"id": 1, "name": "prod", "slug": "prod"}],
        "custom_fields": {"owner": "netops"},
        "created": "2026-01-01T00:00:00Z", "last_updated": "2026-01-02T00:00:00Z"}
DEVICE = {"id": 10, "name": "switch01", "display": "switch01",
          "site": {"id": 1, "name": "Pune DC", "slug": "pune-dc"},
          "location": None,
          "device_type": {"id": 5, "model": "C9300", "display": "Cisco C9300"},
          "role": {"id": 3, "name": "Access Switch", "slug": "access"},
          "platform": {"id": 2, "name": "IOS-XE", "slug": "ios-xe"},
          "rack": None, "tenant": None,
          "status": {"value": "active", "label": "Active"},
          "serial": "SYNTH123", "asset_tag": None, "primary_ip4": None,
          "description": "", "tags": []}
INTERFACE = {"id": 100, "name": "GigabitEthernet1/0/1",
             "device": {"id": 10, "name": "switch01"},
             "type": {"value": "1000base-t", "label": "1000BASE-T"},
             "enabled": True, "mac_address": "AA:BB:CC:DD:EE:FF", "mtu": 1500,
             "mode": None, "untagged_vlan": {"id": 15, "vid": 15, "name": "users"},
             "parent": None, "description": "uplink", "tags": []}
IPADDR = {"id": 50, "address": "10.20.15.1/24",
          "status": {"value": "active", "label": "Active"}, "role": None,
          "dns_name": "gw.example.com", "vrf": None, "tenant": None,
          "description": "", "tags": []}
PREFIX = {"id": 7, "prefix": "10.20.15.0/24",
          "status": {"value": "active", "label": "Active"},
          "vrf": None, "scope": None, "vlan": {"id": 15, "vid": 15, "name": "users"},
          "tenant": None, "is_pool": False, "description": "", "tags": []}
VLAN = {"id": 15, "vid": 15, "name": "users",
        "status": {"value": "active", "label": "Active"},
        "site": {"id": 1, "name": "Pune DC", "slug": "pune-dc"},
        "group": None, "tenant": None, "description": "", "tags": []}

COLLECTIONS = {
    "/api/dcim/sites/": [SITE], "/api/dcim/devices/": [DEVICE],
    "/api/dcim/interfaces/": [INTERFACE], "/api/ipam/ip-addresses/": [IPADDR],
    "/api/ipam/prefixes/": [PREFIX], "/api/ipam/vlans/": [VLAN],
}


class MockNetBox:
    def __init__(self, *, version="4.2.0", cross_origin_next=False,
                 fail_post_status=None, get_fail_times=0, get_fail_status=502,
                 error_status=None, count_override=None, additional_origin_next=False):
        self.version = version
        self.cross_origin_next = cross_origin_next
        self.additional_origin_next = additional_origin_next
        self.fail_post_status = fail_post_status
        self.get_fail_times = get_fail_times
        self.get_fail_status = get_fail_status
        self.error_status = error_status
        self.count_override = count_override
        self.requests = []          # (method, url, json, authorization)
        self.store = {k: copy.deepcopy(v) for k, v in COLLECTIONS.items()}
        self._next_id = 1000

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        self.requests.append((request.method, str(request.url), body,
                              request.headers.get("Authorization")))
        path = request.url.path
        if self.error_status:
            return httpx.Response(self.error_status, json={"detail": "synthetic error"},
                                  headers={"Retry-After": "0"} if self.error_status == 429 else {})
        if path == "/api/status/":
            return httpx.Response(200, json={"netbox-version": self.version})
        if path == "/api/extras/custom-fields/":
            return httpx.Response(200, json={"count": 1, "next": None, "results": [
                {"id": 1, "name": "owner", "type": {"value": "text"}}]})
        if request.method == "GET" and self.get_fail_times > 0:
            self.get_fail_times -= 1
            return httpx.Response(self.get_fail_status, json={"detail": "boom"},
                                  headers={"Retry-After": "0"} if self.get_fail_status == 429 else {})
        if request.method == "POST" and self.fail_post_status:
            return httpx.Response(self.fail_post_status, json={"detail": "boom"})

        for coll, items in self.store.items():
            if path == coll:
                if request.method == "GET":
                    limit = int(request.url.params.get("limit", 100))
                    offset = int(request.url.params.get("offset", 0))
                    page = items[offset:offset + limit]
                    nxt = None
                    if offset + limit < len(items) or \
                            (self.cross_origin_next and offset == 0):
                        if self.cross_origin_next:
                            nxt = "https://evil.example.com/api/dcim/sites/?offset=1"
                        elif self.additional_origin_next:
                            nxt = f"https://netbox-internal.example.com{coll}?offset={offset+limit}&limit={limit}"
                        else:
                            nxt = f"{BASE}{coll}?offset={offset+limit}&limit={limit}"
                    return httpx.Response(200, json={
                        "count": self.count_override if self.count_override is not None else len(items),
                        "next": nxt, "previous": None, "results": page})
                if request.method == "POST":
                    if isinstance(body, list):
                        out = []
                        for b in body:
                            self._next_id += 1
                            obj = {**b, "id": self._next_id}
                            items.append(obj); out.append(obj)
                        return httpx.Response(201, json=out)
                    self._next_id += 1
                    obj = {**body, "id": self._next_id}
                    items.append(obj)
                    return httpx.Response(201, json=obj)
                if request.method == "PATCH" and isinstance(body, list):
                    out = []
                    for b in body:
                        obj = next(i for i in items if i["id"] == b["id"])
                        obj.update({k: v for k, v in b.items() if k != "id"})
                        out.append(obj)
                    return httpx.Response(200, json=out)
                if request.method == "DELETE" and isinstance(body, list):
                    ids = {b["id"] for b in body}
                    self.store[coll] = [i for i in items if i["id"] not in ids]
                    return httpx.Response(204)
            if path.startswith(coll) and path.endswith("/"):
                oid = path[len(coll):-1]
                if oid.isdigit():
                    obj = next((i for i in items if i["id"] == int(oid)), None)
                    if obj is None:
                        return httpx.Response(404, json={"detail": "Not found."})
                    if request.method == "GET":
                        return httpx.Response(200, json=obj)
                    if request.method == "PATCH":
                        obj.update(body)
                        return httpx.Response(200, json=obj)
                    if request.method == "DELETE":
                        self.store[coll] = [i for i in items if i["id"] != int(oid)]
                        return httpx.Response(204)
        return httpx.Response(404, json={"detail": "Not found."})


def make_adapter(mock: MockNetBox, **config_kw) -> NetBoxAdapter:
    config = AdapterConfig(instance_id="netbox-test", base_url=BASE, token=TOKEN,
                           retry_backoff=0.0, **config_kw)
    return NetBoxAdapter(config, transport=httpx.MockTransport(mock.handler))


@pytest.fixture
def mock():
    return MockNetBox()


@pytest.fixture
def adapter(mock):
    return make_adapter(mock)
