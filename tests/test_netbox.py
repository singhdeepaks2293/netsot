import pytest

from conftest import MockNetBox, make_adapter
from netsot.errors import NotSupported, ValidationError
from netsot.models import (Completeness, Device, Interface, IPAddress, Prefix,
                           Ref, Site, VLAN)


def semantic(obj):
    """Round-trip semantic-equality projection (ignore provenance/extensions)."""
    d = obj.model_dump(mode="json", exclude={"provenance", "extensions",
                                             "model_version"})
    def norm(v):
        if isinstance(v, dict):
            if "entity_type" in v:   # ref: identity is external_id
                return {"entity_type": v["entity_type"],
                        "external_id": v.get("external_id")}
            return {k: norm(x) for k, x in v.items() if x is not None}
        if isinstance(v, list):
            return [norm(x) for x in v]
        return v
    return {k: norm(v) for k, v in d.items() if v is not None}


async def test_normalize_site_device_interface_ip_prefix_vlan(adapter):
    site = await adapter.get("site", "1")
    assert (site.name, site.slug, site.status) == ("Pune DC", "pune-dc", "active")
    assert site.tags == ["prod"]
    assert site.extensions["netbox.custom_fields"] == {"owner": "netops"}
    assert site.provenance.source_instance_id == "netbox-test"
    assert site.provenance.field_origins["name"] == "netbox:name"

    dev = await adapter.get("device", "10")
    assert dev.site.external_id == "1" and dev.site.natural_key == "pune-dc"
    assert dev.device_type.external_id == "5" and dev.status == "active"

    iface = await adapter.get("interface", "100")
    assert iface.type == "1000base-t" and iface.vlan.external_id == "15"
    assert iface.mac_address == "AA:BB:CC:DD:EE:FF"

    ip = await adapter.get("ipaddress", "50")
    assert ip.address == "10.20.15.1/24" and ip.dns_names == ["gw.example.com"]
    assert ip.address_type == "static"

    pfx = await adapter.get("prefix", "7")
    assert pfx.prefix == "10.20.15.0/24" and pfx.vlan.external_id == "15"

    vlan = await adapter.get("vlan", "15")
    assert vlan.vid == 15 and vlan.site.external_id == "1"
    await adapter.aclose()


async def test_round_trip_semantic_equality(adapter, mock):
    for entity_type, ext_id in [("site", "1"), ("device", "10"),
                                ("interface", "100"), ("ipaddress", "50"),
                                ("prefix", "7"), ("vlan", "15")]:
        obj = await adapter.get(entity_type, ext_id)
        payload = adapter.to_vendor(entity_type, obj)
        # simulate vendor echoing the payload back with same id
        echo = dict(payload, id=int(ext_id))
        # refs come back as nested dicts in real NetBox; expand for echo
        for k, v in list(echo.items()):
            if isinstance(v, int) and not isinstance(v, bool) and k not in ("id", "vid", "mtu", "asn"):
                echo[k] = {"id": v}
        if "status" in echo and isinstance(echo["status"], str):
            echo["status"] = {"value": echo["status"], "label": echo["status"]}
        if "type" in echo and isinstance(echo["type"], str):
            echo["type"] = {"value": echo["type"], "label": echo["type"]}
        again = adapter.from_vendor(entity_type, echo)
        assert semantic(again) == semantic(obj), entity_type
    await adapter.aclose()


async def test_trichotomy_clearing_both_directions(adapter, mock):
    # unset = omitted; explicit None description -> "" ; tenant -> null
    payload = adapter.to_vendor("site", Site(description=None, tenant=None),
                                for_update=True)
    assert payload == {"description": "", "tenant": None}
    # value = set
    assert adapter.to_vendor("site", Site(description="new")) == {"description": "new"}
    # clearing non-nullable raises typed Validation, nothing sent
    with pytest.raises(ValidationError):
        adapter.to_vendor("site", Site(name=None), for_update=True)
    with pytest.raises(ValidationError):
        adapter.to_vendor("vlan", VLAN(vid=None), for_update=True)
    # through the wire: PATCH body contains exactly the clear translation
    await adapter.update("site", "1", Site(description=None))
    patch = [r for r in mock.requests if r[0] == "PATCH"][-1]
    assert patch[2] == {"description": ""}
    await adapter.aclose()


async def test_pagination_completeness(adapter, mock):
    mock.store["/api/dcim/sites/"] = [
        {**mock.store["/api/dcim/sites/"][0], "id": i} for i in range(1, 6)]
    adapter.config.page_size = 2
    result = await adapter.list("site")
    assert len(result.items) == 5
    assert result.completeness == Completeness.COMPLETE
    assert result.total_count == 5
    await adapter.aclose()


async def test_pagination_partial_when_count_mismatch():
    mock = MockNetBox(count_override=99)
    adapter = make_adapter(mock)
    result = await adapter.list("site")
    assert result.completeness == Completeness.PARTIAL
    await adapter.aclose()


async def test_version_refusal_and_experimental_override():
    adapter = make_adapter(MockNetBox(version="5.1.0"))
    with pytest.raises(NotSupported):
        await adapter.health()
    await adapter.aclose()
    adapter = make_adapter(MockNetBox(version="5.1.0"), experimental=True)
    info = await adapter.health()
    assert info["experimental"] is True and info["live_verified"] is False
    await adapter.aclose()


async def test_health_and_custom_field_discovery(adapter):
    info = await adapter.connect()
    assert info["version"] == "4.2.0" and info["custom_fields"] == ["owner"]
    caps = adapter.capabilities()
    assert caps.product == "netbox" and caps.live_verified is False
    assert caps.bulk.supported and not caps.bulk.atomic
    await adapter.aclose()


async def test_create_update_delete_and_delete_safety(adapter, mock):
    created = await adapter.create("vlan", VLAN(vid=20, name="voice",
                                                site=Ref(entity_type="site",
                                                         external_id="1")))
    assert created.external_id is not None
    post = [r for r in mock.requests if r[0] == "POST"][-1]
    assert post[2]["site"] == 1 and post[2]["vid"] == 20

    with pytest.raises(ValidationError):
        await adapter.delete("vlan", created.external_id)          # no confirm
    plan = await adapter.delete("vlan", created.external_id, dry_run=True)
    assert plan["dry_run"] is True
    out = await adapter.delete("vlan", created.external_id, confirm=True)
    assert out["deleted"] is True
    await adapter.aclose()


async def test_bulk_chunked(adapter, mock):
    created = await adapter.bulk_create(
        "vlan", [VLAN(vid=v, name=f"v{v}") for v in (30, 31)])
    assert len(created) == 2
    updated = await adapter.bulk_update(
        "vlan", [(created[0].external_id, VLAN(description="x"))])
    assert updated[0].description == "x"
    out = await adapter.bulk_delete(
        "vlan", [c.external_id for c in created], confirm=True)
    assert out["deleted"] == 2
    await adapter.aclose()


async def test_unsupported_entity_and_replace(adapter):
    with pytest.raises(NotSupported):
        await adapter.get("dnszone", "1")       # DDI not in NetBox adapter
    with pytest.raises(NotSupported):
        await adapter.replace("site", "1", Site(name="x", slug="x"))
    await adapter.aclose()


async def test_validate_local_required_fields(adapter):
    with pytest.raises(ValidationError):
        await adapter.create("device", Device(name="only-name"))
    await adapter.aclose()
