import asyncio

import pytest
from fastapi.testclient import TestClient

from conftest import MockNetBox, TOKEN, make_adapter
from netsot import make_sync
from netsot.api import create_app


def test_sync_facade_plain():
    adapter = make_adapter(MockNetBox())
    with make_sync(adapter) as sync:
        site = sync.get("site", "1")
        assert site.slug == "pune-dc"
        assert sync.capabilities().product == "netbox"


def test_sync_facade_inside_running_loop():
    adapter = make_adapter(MockNetBox())
    sync = make_sync(adapter)

    async def main():
        # called from inside a running event loop: portal thread must handle it
        return sync.get("site", "1")

    try:
        site = asyncio.run(main())
        assert site.name == "Pune DC"
    finally:
        sync.close()


@pytest.fixture
def client():
    mock = MockNetBox()
    adapter = make_adapter(mock)
    return TestClient(create_app(adapter)), mock


def test_api_health_capabilities_model(client):
    c, _ = client
    h = c.get("/health")
    assert h.status_code == 200 and h.json()["adapter"]["version"] == "4.2.0"
    assert TOKEN not in h.text
    caps = c.get("/capabilities").json()
    assert caps["product"] == "netbox" and caps["live_verified"] is False
    model = c.get("/model").json()
    assert "core" in model["profiles"] and "site" in model["entities"]
    assert "ddi" in model["profiles"]


def test_api_canonical_crud_round_trip_and_trichotomy(client):
    c, mock = client
    r = c.post("/entities/vlan", json={"vid": 40, "name": "iot",
                                       "site": {"entity_type": "site",
                                                "external_id": "1"},
                                       "description": "things"})
    assert r.status_code == 201, r.text
    vid_id = r.json()["external_id"]
    assert c.get(f"/entities/vlan/{vid_id}").json()["vid"] == 40
    # explicit null through API = clear intent -> NetBox "" translation
    r = c.patch(f"/entities/vlan/{vid_id}", json={"description": None})
    assert r.status_code == 200
    patch = [x for x in mock.requests if x[0] == "PATCH"][-1]
    assert patch[2] == {"description": ""}
    # unset fields omitted
    r = c.patch(f"/entities/vlan/{vid_id}", json={"name": "iot2"})
    patch = [x for x in mock.requests if x[0] == "PATCH"][-1]
    assert patch[2] == {"name": "iot2"}
    lst = c.get("/entities/vlan").json()
    assert lst["completeness"] == "complete" and lst["total_count"] >= 2
    assert c.delete(f"/entities/vlan/{vid_id}").status_code == 400  # no confirm
    assert c.delete(f"/entities/vlan/{vid_id}",
                    params={"confirm": "true"}).status_code == 200


def test_api_error_mapping():
    c = TestClient(create_app(make_adapter(MockNetBox(error_status=403))),
                   raise_server_exceptions=False)
    r = c.get("/entities/site/1")
    assert r.status_code == 403 and r.json()["error"] == "PermissionDenied"
    assert TOKEN not in r.text


def test_api_viewer_served(client):
    c, _ = client
    r = c.get("/viewer")
    assert r.status_code == 200
    assert "docs_synthetic" in r.text and "peeringdb" in r.text.lower()
