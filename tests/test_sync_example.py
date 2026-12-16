"""Sync-to-database example: stub adapter, canonical objects, SQLite.

No live NetBox, no credentials — the stub returns canonical models exactly
as a real adapter's list() would.
"""
import importlib.util
import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

from netsot.models import Completeness, Device, ListResult, Ref, Site

_PATH = Path(__file__).parent.parent / "examples" / "sync_netbox_to_database.py"
_spec = importlib.util.spec_from_file_location("sync_netbox_to_database", _PATH)
sync_example = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sync_example)


class StubAdapter:
    """Minimal adapter: config.instance_id + async list(entity_type)."""

    def __init__(self, data, completeness=Completeness.COMPLETE):
        self.config = SimpleNamespace(instance_id="stub-netbox")
        self.data = data                       # entity_type -> [models]
        self.completeness = completeness       # or {entity_type: value}

    async def list(self, entity_type, filters=None):
        completeness = (self.completeness.get(entity_type, Completeness.COMPLETE)
                        if isinstance(self.completeness, dict)
                        else self.completeness)
        items = self.data.get(entity_type, [])
        return ListResult(items=items, completeness=completeness,
                          total_count=len(items))


def site():
    return Site(external_id="1", name="Pune DC", slug="pune-dc",
                status="active")


def device(external_id="10", name="switch01", status="active"):
    return Device(external_id=external_id, name=name, status=status,
                  site=Ref(entity_type="site", external_id="1",
                           natural_key="pune-dc"),
                  custom_fields={"criticality": "high"})


def rows(db, entity_type=None):
    conn = sqlite3.connect(str(db))
    try:
        sql = ("SELECT entity_type, external_id, natural_key, name, status,"
               " data_json FROM sot_objects")
        if entity_type:
            return conn.execute(sql + " WHERE entity_type = ?"
                                " ORDER BY external_id",
                                (entity_type,)).fetchall()
        return conn.execute(sql + " ORDER BY entity_type, external_id").fetchall()
    finally:
        conn.close()


async def test_first_sync_inserts_normalized(tmp_path):
    db = tmp_path / "sot.db"
    adapter = StubAdapter({"site": [site()], "device": [device()]})
    report = await sync_example.sync_adapter(adapter, db, ["site", "device"])
    assert report["totals"] == {"inserted": 2, "updated": 0,
                                "unchanged": 0, "deleted": 0}
    got = rows(db)
    assert [(r[0], r[1], r[3], r[4]) for r in got] == [
        ("device", "10", "switch01", "active"),
        ("site", "1", "Pune DC", "active")]
    device_json = json.loads(got[0][5])
    assert device_json["site"]["external_id"] == "1"
    assert device_json["custom_fields"] == {"criticality": "high"}
    # Relational view over the normalized JSON.
    conn = sqlite3.connect(str(db))
    try:
        assert conn.execute(
            "SELECT name, status, site_external_id, site_natural_key"
            " FROM sot_devices").fetchall() == [
            ("switch01", "active", "1", "pune-dc")]
        assert conn.execute(
            "SELECT status FROM sot_sync_runs").fetchall() == [("ok",)]
    finally:
        conn.close()


async def test_second_sync_unchanged_then_changed_updates(tmp_path):
    db = tmp_path / "sot.db"
    adapter = StubAdapter({"device": [device()]})
    await sync_example.sync_adapter(adapter, db, ["device"])
    report = await sync_example.sync_adapter(adapter, db, ["device"])
    assert report["totals"]["unchanged"] == 1
    assert report["totals"]["inserted"] == report["totals"]["updated"] == 0

    adapter.data = {"device": [device(status="offline")]}
    report = await sync_example.sync_adapter(adapter, db, ["device"])
    assert report["totals"]["updated"] == 1
    assert rows(db, "device")[0][4] == "offline"


async def test_partial_pull_aborts_and_writes_nothing(tmp_path):
    db = tmp_path / "sot.db"
    adapter = StubAdapter(
        {"site": [site()], "device": [device()]},
        completeness={"device": Completeness.PARTIAL})
    with pytest.raises(sync_example.SyncError, match="partial"):
        await sync_example.sync_adapter(adapter, db, ["site", "device"])
    assert rows(db) == []          # not even the complete site was written
    conn = sqlite3.connect(str(db))
    try:
        assert conn.execute(
            "SELECT status FROM sot_sync_runs").fetchall() == [("failed",)]
    finally:
        conn.close()


async def test_mirror_off_keeps_deleted_row(tmp_path):
    db = tmp_path / "sot.db"
    adapter = StubAdapter({"device": [device("10"), device("11", "switch02")]})
    await sync_example.sync_adapter(adapter, db, ["device"])
    adapter.data = {"device": [device("10")]}     # switch02 gone from SoT
    report = await sync_example.sync_adapter(adapter, db, ["device"])
    assert report["totals"]["deleted"] == 0
    assert [r[1] for r in rows(db, "device")] == ["10", "11"]


async def test_mirror_on_deletes_missing_row(tmp_path):
    db = tmp_path / "sot.db"
    devices = [device(str(i), f"switch{i:02d}") for i in range(10, 20)]
    adapter = StubAdapter({"device": devices})
    await sync_example.sync_adapter(adapter, db, ["device"])
    adapter.data = {"device": devices[:-1]}       # 1 of 10 gone = 10%
    report = await sync_example.sync_adapter(
        adapter, db, ["device"], mirror=True)
    assert report["totals"]["deleted"] == 1
    assert len(rows(db, "device")) == 9


async def test_mirror_guard_refuses_mass_delete(tmp_path):
    db = tmp_path / "sot.db"
    adapter = StubAdapter({"device": [device("10"), device("11", "switch02")]})
    await sync_example.sync_adapter(adapter, db, ["device"])
    adapter.data = {"device": [device("10")]}     # 1 of 2 = 50% > 10% guard
    with pytest.raises(sync_example.SyncError, match="mirror would delete"):
        await sync_example.sync_adapter(adapter, db, ["device"], mirror=True)
    assert [r[1] for r in rows(db, "device")] == ["10", "11"]  # nothing lost
