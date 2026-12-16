"""CSV/YAML file adapter (Plan v2.2 P0-8).

Safety: path is server-configured (config.options['root'] containment —
resolved paths must stay inside root), YAML safe_load, declared CSV types
(from canonical model annotations), atomic writes (tmp + os.replace),
completeness reported honestly. Spreadsheet is a real customer SoT;
this adapter treats it with the same trichotomy/write gates.

Layout: <root>/<entity_type>.yaml  (list of canonical dicts, or
{entity_type: [...]})  or  <root>/<entity_type>.csv (header row,
canonical field names; custom fields as cf.<name> columns).
base_url is unused for files; pass a placeholder https URL in config.
"""
from __future__ import annotations

import csv
import io
import os
import tempfile
from pathlib import Path
from typing import Any

from ..capabilities import UpdateSemantics
from ..errors import NotFound, NotSupported, ValidationError
from ..models import ENTITY_MODELS, CanonicalModel, Completeness, ListResult
from ._common import VendorAdapter


class FileAdapter(VendorAdapter):
    registry_id = "file.csv_yaml"
    product = "CSV/YAML file"
    transport_name = "file"
    profiles = ("core", "dcim", "ddi", "cmdb")
    version_range = "file format v1 (canonical field names)"
    update_semantics = UpdateSemantics.MERGE
    pagination_style = "none"
    notes = ("server-configured root containment; atomic writes",
             "declared CSV types from canonical model")
    ENTITY_PATHS = {e: e for e in ENTITY_MODELS}   # entity -> file stem

    def __init__(self, config, *, transport=None, mapping=None):
        super().__init__(config, transport=transport, mapping=mapping)
        root = (config.options or {}).get("root")
        if not root:
            raise ValidationError(
                "file.csv_yaml requires config.options['root'] "
                "(server-configured directory)")
        self.root = Path(root).resolve()

    def _file_for(self, entity_type: str) -> Path:
        self._guard_entity(entity_type)
        for ext in (".yaml", ".yml", ".csv"):
            p = (self.root / f"{entity_type}{ext}").resolve()
            if self.root not in p.parents and p.parent != self.root:
                raise ValidationError("path escapes configured root")
            if p.is_file():
                return p
        return self.root / f"{entity_type}.yaml"

    def _read_rows(self, entity_type: str) -> list[dict]:
        p = self._file_for(entity_type)
        if not p.is_file():
            return []
        if p.suffix == ".csv":
            rows = []
            for raw in csv.DictReader(io.StringIO(p.read_text(encoding="utf-8"))):
                rows.append(self._csv_row(entity_type, raw))
            return rows
        from ..mapping import _safe_yaml_load
        data = _safe_yaml_load(p.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data = data.get(entity_type, [])
        if not isinstance(data, list) or not all(isinstance(r, dict) for r in data):
            raise ValidationError(f"{p.name}: expected list of mappings")
        return data

    def _csv_row(self, entity_type: str, raw: dict) -> dict:
        model = ENTITY_MODELS[entity_type]
        row: dict[str, Any] = {}
        cf: dict[str, Any] = {}
        for k, v in raw.items():
            if v is None or v == "":
                continue
            if k.startswith("cf."):
                cf[k[3:]] = v
                continue
            ann = str(model.model_fields[k].annotation) if k in model.model_fields else ""
            if "int" in ann and "str" not in ann:
                v = int(v)
            elif "float" in ann:
                v = float(v)
            elif "bool" in ann:
                v = v.lower() in ("true", "1", "yes")
            row[k] = v
        if cf:
            row["custom_fields"] = cf
        return row

    def _write_rows(self, entity_type: str, rows: list[dict]) -> None:
        p = self._file_for(entity_type)
        self.root.mkdir(parents=True, exist_ok=True)
        if p.suffix == ".csv":
            keys: list[str] = []
            flat = []
            for r in rows:
                f = {k: v for k, v in r.items() if k != "custom_fields"}
                for ck, cv in (r.get("custom_fields") or {}).items():
                    f[f"cf.{ck}"] = cv
                flat.append(f)
                keys += [k for k in f if k not in keys]
            buf = io.StringIO()
            w = csv.DictWriter(buf, fieldnames=keys)
            w.writeheader()
            w.writerows(flat)
            text = buf.getvalue()
        else:
            import yaml
            text = yaml.safe_dump(rows, sort_keys=False)
        fd, tmp = tempfile.mkstemp(dir=self.root, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(text)
            os.replace(tmp, p)          # atomic
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    def _to_model(self, entity_type: str, row: dict) -> CanonicalModel:
        obj = ENTITY_MODELS[entity_type].model_validate(row)
        if obj.external_id is None:
            obj.external_id = str(row.get("slug") or row.get("name")
                                  or row.get("cid") or "")
        return obj

    async def health(self):
        return {"product": self.registry_id, "root_exists": self.root.is_dir(),
                "verification_tier": self.verification_tier.value,
                "live_verified": False}

    async def list(self, entity_type, filters=None):
        rows = self._read_rows(entity_type)
        items = [self._to_model(entity_type, r) for r in rows]
        return ListResult(items=items, total_count=len(items),
                          completeness=Completeness.COMPLETE)

    async def get(self, entity_type, external_id):
        for obj in (await self.list(entity_type)).items:
            if obj.external_id == str(external_id):
                return obj
        raise NotFound(f"{entity_type} {external_id!r} not in file")

    async def create(self, entity_type, entity):
        self._guard_write("create")
        rows = self._read_rows(entity_type)
        row = entity.model_dump(mode="json", exclude_unset=True)
        rows.append(row)
        self._write_rows(entity_type, rows)
        return self._to_model(entity_type, row)

    async def update(self, entity_type, external_id, patch):
        self._guard_write("update")
        rows = self._read_rows(entity_type)
        for row in rows:
            ident = str(row.get("external_id") or row.get("slug")
                        or row.get("name") or row.get("cid") or "")
            if ident == str(external_id):
                for k in patch.model_fields_set:
                    if k in ("model_version", "provenance", "extensions"):
                        continue
                    if k == "custom_fields":
                        merged = dict(row.get("custom_fields") or {})
                        for ck, cv in (patch.custom_fields or {}).items():
                            if cv is None:
                                merged.pop(ck, None)   # per-key clear
                            else:
                                merged[ck] = cv
                        row["custom_fields"] = merged
                    else:
                        row[k] = getattr(patch, k)
                self._write_rows(entity_type, rows)
                return self._to_model(entity_type, row)
        raise NotFound(f"{entity_type} {external_id!r} not in file")

    async def delete(self, entity_type, external_id, *, confirm=False, dry_run=False):
        if dry_run:
            return {"action": "delete", "entity_type": entity_type,
                    "external_id": str(external_id), "dry_run": True}
        self._guard_write("delete")
        if not confirm:
            raise ValidationError("delete requires confirm=True")
        rows = self._read_rows(entity_type)
        kept = [r for r in rows
                if str(r.get("external_id") or r.get("slug") or r.get("name")
                       or r.get("cid") or "") != str(external_id)]
        if len(kept) == len(rows):
            raise NotFound(f"{entity_type} {external_id!r} not in file")
        self._write_rows(entity_type, kept)
        return {"deleted": True, "entity_type": entity_type,
                "external_id": str(external_id)}
