"""Plan v2.2: YAML DSL, custom fields, registry, generic + file adapters."""
import httpx
import pytest

from netsot import AdapterConfig
from netsot.adapters.file_adapter import FileAdapter
from netsot.adapters.generic import GenericRestAdapter
from netsot.errors import NotSupported, ValidationError
from netsot.mapping import (MappingEngine, MappingError, MappingHolder, load_mapping_dict,
                            load_mapping_text, load_mapping_yaml)
from netsot.models import Device, Site
from netsot.registry import MANIFESTS, get_adapter_class, get_manifest, list_manifests

BASE_MAPPING = {
    "mapping_version": 1, "adapter": "generic.rest",
    "entities": {"device": {
        "dict_merge": "merge",
        "fields": {"hostname": "name",
                   "state": {"canonical": "status",
                             "enum": {"up": "active", "down": "inactive"}}},
        "custom_fields": [{"name": "owner_team", "type": "text",
                           "vendor_field": "attributes.owner_team"},
                          {"name": "criticality", "type": "enum",
                           "choices": ["low", "high"],
                           "vendor_field": "attributes.criticality"}]}}}


def test_registry_all_ids_and_scaffold_honesty():
    expected = {"netbox", "nautobot", "infrahub", "phpipam", "nipap",
                "infoblox.nios", "infoblox.bloxone", "bluecat.address_manager",
                "efficientip.solidserver", "micetro", "servicenow.cmdb_ire",
                "device42", "bmc.helix_cmdb", "solarwinds.swis",
                "manageengine.oputils", "lansweeper", "ralph", "opendcim",
                "teemip", "gestioip", "opentext.ucmdb", "jira.assets",
                "netterrain", "suzieq", "netdisco", "peeringdb",
                "generic.rest", "file.csv_yaml"}
    assert set(MANIFESTS) == expected
    assert len(list_manifests()) == 28
    with pytest.raises(NotSupported):
        get_manifest("nope")
    for m in list_manifests():
        if m.implementation_state.value == "scaffold":
            assert m.verification_tier.value == "none"


def test_yaml_reverse_proof_rejects_nonbijective_enum():
    bad = {"mapping_version": 1, "adapter": "generic.rest", "entities": {
        "device": {"fields": {"state": {"canonical": "status",
                                        "enum": {"up": "active",
                                                 "online": "active"}}}}}}
    with pytest.raises(MappingError, match="bijective"):
        load_mapping_dict(bad)


def test_yaml_reverse_proof_rejects_noninvertible_transform():
    bad = {"mapping_version": 1, "adapter": "generic.rest", "entities": {
        "device": {"fields": {"hostname": {"canonical": "name",
                                           "transform": "lower"}}}}}
    with pytest.raises(MappingError, match="not invertible"):
        load_mapping_dict(bad)
    ok = {"mapping_version": 1, "adapter": "generic.rest", "entities": {
        "device": {"fields": {"hostname": {"canonical": "name",
                                           "transform": "lower",
                                           "read_only": True}}}}}
    load_mapping_dict(ok)


def test_yaml_collision_detection():
    bad = {"mapping_version": 1, "adapter": "generic.rest", "entities": {
        "device": {"fields": {"hostname": "name", "label": "name"}}}}
    with pytest.raises(MappingError, match="collision"):
        load_mapping_dict(bad)


def test_yaml_strict_schema_and_pins():
    with pytest.raises(MappingError, match="unknown keys"):
        load_mapping_dict({**BASE_MAPPING, "evil": 1})
    with pytest.raises(MappingError, match="pin"):
        load_mapping_dict(BASE_MAPPING, expect_adapter="netbox")
    with pytest.raises(MappingError, match="duplicate"):
        load_mapping_text("mapping_version: 1\nmapping_version: 1\n"
                          "adapter: generic.rest\nentities: {device: {fields: {hostname: name}}}\n")
    with pytest.raises(MappingError, match="grammar"):
        load_mapping_dict({"mapping_version": 1, "adapter": "generic.rest",
                           "entities": {"device": {"fields": {"a.*": "name"}}}})


def test_mapping_atomic_activation():
    holder = MappingHolder(load_mapping_dict(BASE_MAPPING))
    before = holder.active
    with pytest.raises(MappingError):
        holder.reload_yaml("/nonexistent/mapping.yaml")
    assert holder.active is before        # failed reload never partial-writes


def test_custom_field_round_trip_and_clear():
    engine = MappingEngine(load_mapping_dict(BASE_MAPPING))
    norm = engine.normalize("device", {
        "hostname": "sw1", "state": "up",
        "attributes": {"owner_team": "netops", "criticality": "high",
                       "mystery": 1}})
    assert norm["kwargs"]["custom_fields"] == {"owner_team": "netops",
                                               "criticality": "high"}
    assert norm["extensions"]["generic.rest.attributes.mystery"] == 1
    dev = Device(name="sw1", status="active",
                 custom_fields={"owner_team": None, "criticality": "low"})
    payload = engine.denormalize("device", dev, for_update=True)
    assert payload == {"hostname": "sw1", "state": "up",
                       "attributes": {"owner_team": None, "criticality": "low"}}
    with pytest.raises(MappingError, match="unknown canonical"):
        engine.denormalize("device", Device(custom_fields={"nope": 1}))
    with pytest.raises(MappingError, match="criticality"):
        engine.denormalize("device", Device(custom_fields={"criticality": "huge"}))


def test_dict_patch_wipe_preservation():
    mapping = load_mapping_dict({
        "mapping_version": 1, "adapter": "netbox", "entities": {"device": {
            "dict_merge": "replace_dict",
            "fields": {"name": "name"},
            "custom_fields": [{"name": "owner_team", "type": "text",
                               "vendor_field": "custom_fields.owner_team"}]}}})
    engine = MappingEngine(mapping)
    patch = Device(custom_fields={"owner_team": "secops"})
    with pytest.raises(MappingError, match="wipe"):
        engine.denormalize("device", patch, for_update=True)
    payload = engine.denormalize(
        "device", patch, for_update=True,
        existing_payload={"custom_fields": {"owner_team": "netops",
                                            "site_code": "PUN"}})
    assert payload["custom_fields"] == {"owner_team": "secops",
                                        "site_code": "PUN"}   # sibling kept


def test_shipped_example_yamls_lint():
    for name in ("netbox", "nautobot", "generic"):
        m = load_mapping_yaml(f"examples/mappings/{name}.yaml")
        assert m.content_hash
    engine = MappingEngine(load_mapping_yaml("examples/mappings/netbox.yaml"))
    out = engine.lint_round_trip("device", {
        "name": "sw1", "site": {"id": 1}, "status": {"value": "offline"},
        "serial": "ABC", "custom_fields": {"criticality": "high",
                                           "other": "keep"}})
    assert out["status"] == {"value": "offline"}
    assert out["custom_fields"]["other"] == "keep"


async def test_generic_adapter_write_gate_and_crud():
    store = [{"id": 1, "hostname": "sw1", "state": "up",
              "attributes": {"owner_team": "netops"}}]
    def handler(request):
        import json
        if request.method == "GET":
            return httpx.Response(200, json={"results": store, "count": 1})
        body = json.loads(request.content)
        store.append({"id": 2, **body})
        return httpx.Response(201, json=store[-1])
    cfg = AdapterConfig(instance_id="gen", base_url="https://sot.example.com",
                        token="t", options={"entity_paths": {"device": "api/devices"}})
    adapter = GenericRestAdapter(cfg, transport=httpx.MockTransport(handler),
                                 mapping=load_mapping_dict(BASE_MAPPING))
    result = await adapter.list("device")
    assert result.items[0].name == "sw1"
    assert result.items[0].custom_fields["owner_team"] == "netops"
    with pytest.raises(NotSupported, match="allow_unverified_writes"):
        await adapter.create("device", Device(name="sw2"))
    cfg2 = AdapterConfig(instance_id="gen", base_url="https://sot.example.com",
                         token="t", allow_unverified_writes=True,
                         options={"entity_paths": {"device": "api/devices"}})
    adapter2 = GenericRestAdapter(cfg2, transport=httpx.MockTransport(handler),
                                  mapping=load_mapping_dict(BASE_MAPPING))
    created = await adapter2.create("device", Device(name="sw2", status="active"))
    assert created.name == "sw2"


async def test_file_adapter_csv_yaml_atomic(tmp_path):
    (tmp_path / "site.yaml").write_text(
        "- name: Pune DC\n  slug: pune-dc\n  status: active\n"
        "  custom_fields: {owner_team: netops}\n")
    (tmp_path / "vlan.csv").write_text("vid,name,status\n15,users,active\n")
    cfg = AdapterConfig(instance_id="file", base_url="https://file.local",
                        allow_unverified_writes=True,
                        options={"root": str(tmp_path)})
    adapter = FileAdapter(cfg)
    sites = await adapter.list("site")
    assert sites.items[0].custom_fields["owner_team"] == "netops"
    vlans = await adapter.list("vlan")
    assert vlans.items[0].vid == 15            # declared CSV type int
    updated = await adapter.update(
        "site", "pune-dc", Site(custom_fields={"owner_team": None}))
    assert "owner_team" not in (updated.custom_fields or {})
    assert not list(tmp_path.glob("*.tmp"))    # atomic write cleaned up
