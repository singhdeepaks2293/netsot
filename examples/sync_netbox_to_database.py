#!/usr/bin/env python3
"""Sync NetBox (or any netsot SoT) into a database, normalized.

Flow:

    NetBox / Nautobot / Infoblox / ...   (vendor API, vendor shape)
                  |
            netsot adapter               (normalize -> canonical model)
                  |
    Site / Device / Interface / IP ...   (ONE shape for every vendor)
                  |
            this script                  (upsert by identity + hash)
                  |
    SQLite sot_objects                   (normalized rows + JSON)

Run it:

    NETBOX_URL=https://netbox.example.com NETBOX_TOKEN=... \
        python examples/sync_netbox_to_database.py --db sot.db

    # any other SoT, same script, same tables:
    NETBOX_URL=https://nautobot.example.com NETBOX_TOKEN=... \
        python examples/sync_netbox_to_database.py --adapter nautobot --db sot.db

    # mirror deletes (OFF by default, guarded):
    python examples/sync_netbox_to_database.py --db sot.db --mirror \
        --max-delete-percent 10

Tables created:

    sot_objects(instance_id, entity_type, external_id, natural_key, name,
                status, data_json, content_hash, synced_at,
                PRIMARY KEY (instance_id, entity_type, external_id))
    sot_sync_runs(id, instance_id, adapter, started_at, finished_at,
                  status, mirror, entities_json, counts_json, error)

``data_json`` is the full canonical model (``model_dump(mode="json")``), so
custom fields, refs, tags and extensions survive. ``content_hash`` is the
SHA-256 of the canonical JSON (provenance excluded, so a fresh
``observed_at`` timestamp alone never counts as a change) and drives the
inserted / updated / unchanged counts.

Normalized relational views are created for convenient querying, e.g.:

    SELECT name, status, site_external_id, site_natural_key
    FROM sot_devices WHERE status = 'active';

    SELECT entity_type, COUNT(*) FROM sot_objects GROUP BY entity_type;

    -- any canonical field, straight from JSON:
    SELECT name, json_extract(data_json, '$.custom_fields.criticality')
    FROM sot_objects WHERE entity_type = 'device';

Safety rules (Plan v2.2):

* Completeness gate: if a pull is not COMPLETE (partial / unknown /
  failed), that entity sync aborts with a clear error and NOTHING is
  written for it. A permission-filtered or truncated pull must never be
  mistaken for the full inventory. All entities are pulled and checked
  before any row is written.
* Mirror delete is OFF by default: rows that disappeared from the SoT are
  kept. With ``--mirror``, deletes happen only from a COMPLETE pull and
  only if they are at most ``--max-delete-percent`` (default 10) of the
  existing rows for that entity; above that the sync refuses and writes
  nothing. The deletion count is always printed.
* Credentials come from the environment only, never from arguments,
  never logged, never stored in the database.

Postgres note: the same pattern ports directly — ``data_json`` becomes
``JSONB``, upsert becomes ``INSERT ... ON CONFLICT (instance_id,
entity_type, external_id) DO UPDATE``, views use ``data_json->>'name'``
and ``data_json#>>'{site,external_id}'`` instead of ``json_extract``.
Only the driver (psycopg) and placeholders change; the normalized shape,
hash change-detection, completeness gate and mirror guard stay identical.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

# Allow running straight from a repo checkout without installing first.
_SRC = Path(__file__).resolve().parent.parent / "src"
if _SRC.is_dir() and str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from netsot import AdapterConfig, Completeness, create_adapter  # noqa: E402
from netsot.identity import scoped_natural_key  # noqa: E402

DEFAULT_ENTITIES = ("site", "device", "interface", "ipaddress", "prefix", "vlan")

SCHEMA = """
CREATE TABLE IF NOT EXISTS sot_objects (
    instance_id  TEXT NOT NULL,
    entity_type  TEXT NOT NULL,
    external_id  TEXT NOT NULL,
    natural_key  TEXT,
    name         TEXT,
    status       TEXT,
    data_json    TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    synced_at    TEXT NOT NULL,
    PRIMARY KEY (instance_id, entity_type, external_id)
);
CREATE INDEX IF NOT EXISTS idx_sot_objects_entity
    ON sot_objects (instance_id, entity_type);
CREATE TABLE IF NOT EXISTS sot_sync_runs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    instance_id   TEXT NOT NULL,
    adapter       TEXT,
    started_at    TEXT NOT NULL,
    finished_at   TEXT,
    status        TEXT NOT NULL,
    mirror        INTEGER NOT NULL DEFAULT 0,
    entities_json TEXT,
    counts_json   TEXT,
    error         TEXT
);
DROP VIEW IF EXISTS sot_devices;
CREATE VIEW sot_devices AS
SELECT instance_id, external_id, natural_key, name, status,
       json_extract(data_json, '$.site.external_id') AS site_external_id,
       json_extract(data_json, '$.site.natural_key') AS site_natural_key,
       json_extract(data_json, '$.serial')           AS serial,
       synced_at
FROM sot_objects WHERE entity_type = 'device';
DROP VIEW IF EXISTS sot_sites;
CREATE VIEW sot_sites AS
SELECT instance_id, external_id, natural_key, name, status,
       json_extract(data_json, '$.slug') AS slug, synced_at
FROM sot_objects WHERE entity_type = 'site';
"""


class SyncError(RuntimeError):
    """Sync refused/aborted for a safety reason; nothing was written."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _canonical_json(entity) -> tuple[dict, str, str]:
    """Return (data dict, data_json text, content_hash).

    The hash excludes provenance: observed_at changes on every pull and
    must not make every row look updated.
    """
    data = entity.model_dump(mode="json")
    hashable = {k: v for k, v in data.items() if k != "provenance"}
    digest = hashlib.sha256(
        json.dumps(hashable, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return data, json.dumps(data, sort_keys=True), digest


def _natural_key(entity_type: str, entity) -> str | None:
    try:
        return ":".join(str(p) for p in scoped_natural_key(entity_type, entity))
    except Exception:
        return (getattr(entity, "slug", None) or getattr(entity, "name", None)
                or entity.external_id)


def _display_name(entity) -> str | None:
    for field in ("name", "slug", "address", "prefix", "cid"):
        value = getattr(entity, field, None)
        if value:
            return str(value)
    vid = getattr(entity, "vid", None)
    return f"vlan-{vid}" if vid is not None else None


async def sync_adapter(adapter, db_path, entities=DEFAULT_ENTITIES, *,
                       mirror: bool = False,
                       max_delete_percent: float = 10.0) -> dict:
    """Pull canonical entities from ``adapter`` and upsert them into SQLite.

    Returns {"per_entity": {entity: counts}, "totals": counts} where counts
    has inserted/updated/unchanged/deleted. Raises SyncError (writing no
    sot_objects rows) on incomplete pulls or mirror-guard refusal.
    """
    entities = [e.strip() for e in entities if e and e.strip()]
    if not entities:
        raise SyncError("no entities requested")
    config = getattr(adapter, "config", None)
    instance_id = getattr(config, "instance_id", None) or "default"
    adapter_name = type(adapter).__name__

    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(SCHEMA)
        started = _now()
        cur = conn.execute(
            "INSERT INTO sot_sync_runs (instance_id, adapter, started_at,"
            " status, mirror, entities_json) VALUES (?, ?, ?, 'running', ?, ?)",
            (instance_id, adapter_name, started, int(mirror),
             json.dumps(entities)))
        run_id = cur.lastrowid
        conn.commit()
        try:
            # 1) Pull + completeness-check EVERYTHING before writing a row.
            pulled: dict[str, list] = {}
            for entity_type in entities:
                result = await adapter.list(entity_type)
                if result.completeness != Completeness.COMPLETE:
                    raise SyncError(
                        f"{entity_type}: pull completeness is "
                        f"{result.completeness.value!r}, not 'complete' — "
                        "aborting sync, nothing written. A partial pull "
                        "must never reconcile or delete (Plan v2.2).")
                pulled[entity_type] = list(result.items)

            # 2) Plan counts + mirror guard before writing.
            per_entity: dict[str, dict] = {}
            plans = {}
            for entity_type, items in pulled.items():
                existing = {
                    row[0]: row[1] for row in conn.execute(
                        "SELECT external_id, content_hash FROM sot_objects"
                        " WHERE instance_id = ? AND entity_type = ?",
                        (instance_id, entity_type))}
                seen, rows = set(), []
                counts = {"inserted": 0, "updated": 0, "unchanged": 0,
                          "deleted": 0}
                for entity in items:
                    if entity.external_id is None:
                        raise SyncError(
                            f"{entity_type}: canonical object without "
                            "external_id cannot be synced by identity")
                    external_id = str(entity.external_id)
                    seen.add(external_id)
                    data, data_json, digest = _canonical_json(entity)
                    if external_id not in existing:
                        counts["inserted"] += 1
                    elif existing[external_id] != digest:
                        counts["updated"] += 1
                    else:
                        counts["unchanged"] += 1
                    rows.append((external_id, entity, data_json, digest))
                missing = sorted(set(existing) - seen)
                if mirror and missing:
                    percent = 100.0 * len(missing) / max(len(existing), 1)
                    if percent > max_delete_percent:
                        raise SyncError(
                            f"{entity_type}: mirror would delete "
                            f"{len(missing)}/{len(existing)} rows "
                            f"({percent:.1f}% > guard "
                            f"{max_delete_percent}%) — refusing, nothing "
                            "written. Raise --max-delete-percent only if "
                            "this mass deletion is really intended.")
                    counts["deleted"] = len(missing)
                per_entity[entity_type] = counts
                plans[entity_type] = (rows, missing if mirror else [])

            # 3) Apply in one transaction.
            synced_at = _now()
            with conn:
                for entity_type, (rows, missing) in plans.items():
                    for external_id, entity, data_json, digest in rows:
                        conn.execute(
                            "INSERT INTO sot_objects (instance_id,"
                            " entity_type, external_id, natural_key, name,"
                            " status, data_json, content_hash, synced_at)"
                            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)"
                            " ON CONFLICT (instance_id, entity_type,"
                            " external_id) DO UPDATE SET"
                            " natural_key=excluded.natural_key,"
                            " name=excluded.name, status=excluded.status,"
                            " data_json=excluded.data_json,"
                            " content_hash=excluded.content_hash,"
                            " synced_at=excluded.synced_at"
                            " WHERE sot_objects.content_hash !="
                            " excluded.content_hash",
                            (instance_id, entity_type, external_id,
                             _natural_key(entity_type, entity),
                             _display_name(entity),
                             getattr(entity, "status", None),
                             data_json, digest, synced_at))
                    for external_id in missing:
                        conn.execute(
                            "DELETE FROM sot_objects WHERE instance_id = ?"
                            " AND entity_type = ? AND external_id = ?",
                            (instance_id, entity_type, external_id))

            totals = {k: sum(c[k] for c in per_entity.values())
                      for k in ("inserted", "updated", "unchanged", "deleted")}
            conn.execute(
                "UPDATE sot_sync_runs SET finished_at = ?, status = 'ok',"
                " counts_json = ? WHERE id = ?",
                (_now(), json.dumps({"per_entity": per_entity,
                                     "totals": totals}), run_id))
            conn.commit()
            return {"instance_id": instance_id, "per_entity": per_entity,
                    "totals": totals}
        except Exception as exc:
            conn.execute(
                "UPDATE sot_sync_runs SET finished_at = ?,"
                " status = 'failed', error = ? WHERE id = ?",
                (_now(), str(exc), run_id))
            conn.commit()
            raise
    finally:
        conn.close()


def _parse_args(argv=None):
    p = argparse.ArgumentParser(
        description="Sync a SoT (default NetBox) into SQLite, normalized.")
    p.add_argument("--adapter", default="netbox",
                   help="registry id, e.g. netbox, nautobot, infoblox.nios")
    p.add_argument("--db", default="sot.db", help="SQLite database path")
    p.add_argument("--entities", default=",".join(DEFAULT_ENTITIES),
                   help="comma-separated canonical entity types")
    p.add_argument("--instance-id", default=None,
                   help="stable logical name (default: <adapter>-sync)")
    p.add_argument("--url", default=os.environ.get("NETBOX_URL")
                   or os.environ.get("NETSOT_BASE_URL"),
                   help="SoT base URL (or NETBOX_URL / NETSOT_BASE_URL env)")
    p.add_argument("--auth-scheme", default="Token",
                   help="auth scheme per vendor (Token, Bearer, ...)")
    p.add_argument("--mapping-yaml", default=None,
                   help="optional YAML normalization/custom-field mapping")
    p.add_argument("--mirror", action="store_true",
                   help="delete DB rows missing from a COMPLETE pull "
                        "(off by default)")
    p.add_argument("--max-delete-percent", type=float, default=10.0,
                   help="mirror guard: refuse above this %% deleted")
    return p.parse_args(argv)


async def _run(args) -> dict:
    if not args.url:
        raise SyncError("set --url or NETBOX_URL / NETSOT_BASE_URL")
    config = AdapterConfig(
        instance_id=args.instance_id or f"{args.adapter}-sync",
        base_url=args.url,
        token=os.environ.get("NETBOX_TOKEN") or os.environ.get("NETSOT_TOKEN"),
        auth_scheme=args.auth_scheme,
        mapping_yaml=args.mapping_yaml,
    )
    async with create_adapter(args.adapter, config) as adapter:
        return await sync_adapter(
            adapter, args.db,
            [e.strip() for e in args.entities.split(",") if e.strip()],
            mirror=args.mirror,
            max_delete_percent=args.max_delete_percent)


def main(argv=None) -> int:
    args = _parse_args(argv)
    try:
        report = asyncio.run(_run(args))
    except SyncError as exc:
        print(f"sync refused: {exc}", file=sys.stderr)
        return 2
    for entity_type, counts in report["per_entity"].items():
        print(f"{entity_type}: inserted={counts['inserted']} "
              f"updated={counts['updated']} unchanged={counts['unchanged']} "
              f"deleted={counts['deleted']}")
    t = report["totals"]
    print(f"total: inserted={t['inserted']} updated={t['updated']} "
          f"unchanged={t['unchanged']} deleted={t['deleted']} "
          f"-> {args.db}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
