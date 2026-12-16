"""YAML-based normalization + user custom fields (Plan v2.2, provisional DSL).

YAML engine does NORMALIZATION ONLY. Transport/auth/pagination/operations
stay hand-coded per vendor adapter. YAML is shape, not policy: it cannot
grant write authority, bypass field authority, or contain credentials/code.

Security: yaml.safe_load only, size/depth limits, duplicate-key rejection,
strict path grammar, named built-in transforms only (no eval/Jinja/fetch),
trusted startup path only, pins (adapter/model_version) checked at load.

Reverse mapping is PROVEN at load time: writable fields need bijective enums,
invertible transforms (or explicit reverse), single source per canonical
field. Anything unprovable must be read_only or declare explicit reverse.
Defaults are create-only.

Custom fields: unknown vendor CF on read -> extensions; unknown canonical
CF on write -> rejected. Per-key trichotomy. Dict-container vendor fields
(e.g. NetBox custom_fields) declare merge semantics; replace_dict requires
the existing vendor payload so a PATCH cannot wipe sibling keys.
"""
from __future__ import annotations

import copy
import hashlib
import ipaddress
import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable

from .errors import ValidationError
from .models import ENTITY_MODELS, MODEL_VERSION, CanonicalModel, Ref

MAX_YAML_BYTES = 256 * 1024
MAX_DEPTH = 12
_PATH_SEG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
_NAME = re.compile(r"^[a-z][a-z0-9_]*$")


class MappingError(ValidationError):
    """YAML mapping invalid / reverse proof failed / pin mismatch."""


# ---------------------------------------------------------------- transforms
@dataclass(frozen=True)
class Transform:
    name: str
    forward: Callable[[Any], Any]          # vendor -> canonical
    reverse: Callable[[Any], Any] | None   # canonical -> vendor, if invertible
    invertible: bool


def _mac_dash(v): return str(v).replace(":", "-").upper() if v is not None else v
def _mac_colon(v): return str(v).replace("-", ":").upper() if v is not None else v
def _bool_yn(v): return v in (True, "yes", "true", "1", 1)
def _yn_bool(v): return "yes" if v else "no"
def _bool_10(v): return v in (True, "1", 1)
def _10_bool(v): return "1" if v else "0"

TRANSFORMS: dict[str, Transform] = {t.name: t for t in [
    Transform("lower", lambda v: str(v).lower(), None, False),
    Transform("upper", lambda v: str(v).upper(), None, False),
    Transform("strip", lambda v: str(v).strip(), None, False),
    Transform("int", lambda v: int(v), lambda v: str(v), True),
    Transform("str", lambda v: str(v), lambda v: int(v), True),
    Transform("float", lambda v: float(v), lambda v: str(v), True),
    Transform("bool_yn", _bool_yn, _yn_bool, True),
    Transform("bool_10", _bool_10, _10_bool, True),
    Transform("mac_dash", _mac_dash, _mac_colon, True),
    Transform("mac_colon", _mac_colon, _mac_dash, True),
    # strip CIDR prefix-length: information-losing, NOT invertible
    Transform("ip_host", lambda v: str(ipaddress.ip_interface(v).ip), None, False),
    Transform("slugify", lambda v: re.sub(r"[^a-z0-9]+", "-", str(v).lower()).strip("-"),
              None, False),
]}


# ------------------------------------------------------------------- schema
CF_TYPES = {"text", "int", "float", "bool", "date", "datetime", "enum",
            "multi-enum", "ip", "mac", "url", "json"}


@dataclass(frozen=True)
class FieldMap:
    vendor_path: str
    canonical: str
    enum: tuple[tuple[Any, Any], ...] = ()       # (vendor, canonical) pairs
    transform: str | None = None
    reverse_transform: str | None = None
    ref: str | None = None                        # target entity_type
    read_only: bool = False
    default_create_only: Any = None
    has_default: bool = False
    clear_value: Any = None                       # vendor clearing syntax
    has_clear: bool = False
    non_nullable: bool = False


@dataclass(frozen=True)
class CustomFieldDef:
    name: str
    type: str = "text"
    required: bool = False
    default: Any = None
    has_default: bool = False
    choices: tuple = ()
    vendor_field: str = ""          # path in vendor payload, e.g. custom_fields.owner
    read_only: bool = False


@dataclass(frozen=True)
class EntityMap:
    entity_type: str
    fields: tuple[FieldMap, ...] = ()
    custom_fields: tuple[CustomFieldDef, ...] = ()
    ignore: tuple[str, ...] = ()
    extensions_allowlist: tuple[str, ...] = ()
    # merge = vendor merges dict PATCH; replace_dict = full dict required
    dict_merge: str = "replace_dict"


@dataclass(frozen=True)
class MappingSet:
    """Immutable validated mapping snapshot. Activation is atomic: a failed
    load never partially replaces the active mapping."""
    adapter_id: str
    entities: dict[str, EntityMap]
    mapping_version: int = 1
    model_version: str = MODEL_VERSION
    vendor_version_range: str | None = None
    source: str = "<dict>"
    content_hash: str = ""

    def entity(self, entity_type: str) -> EntityMap | None:
        return self.entities.get(entity_type)

    def provenance(self) -> dict:
        return {"adapter": self.adapter_id, "mapping_version": self.mapping_version,
                "model_version": self.model_version,
                "vendor_version_range": self.vendor_version_range,
                "source": self.source, "content_hash": self.content_hash,
                "entities": sorted(self.entities),
                "custom_fields": {e: [c.name for c in m.custom_fields]
                                  for e, m in sorted(self.entities.items())
                                  if m.custom_fields}}


class MappingHolder:
    """Atomic activation: swap only after full validation succeeds."""
    def __init__(self, initial: MappingSet | None = None):
        self._active = initial

    @property
    def active(self) -> MappingSet | None:
        return self._active

    def activate(self, candidate: MappingSet) -> MappingSet:
        if not isinstance(candidate, MappingSet):
            raise MappingError("activate() needs a validated MappingSet")
        self._active = candidate
        return candidate

    def reload_yaml(self, path: str, *, expect_adapter: str | None = None):
        candidate = load_mapping_yaml(path, expect_adapter=expect_adapter)
        return self.activate(candidate)   # only reached if load fully valid


# -------------------------------------------------------------------- loader
def _check_path(path: Any, what: str) -> str:
    if not isinstance(path, str) or not path or len(path) > 200:
        raise MappingError(f"{what}: invalid path {path!r}")
    for seg in path.split("."):
        if not _PATH_SEG.match(seg):
            raise MappingError(
                f"{what}: path segment {seg!r} violates grammar "
                "[A-Za-z0-9][A-Za-z0-9_-]* (no wildcards/brackets/traversal)")
    return path


def _depth(obj: Any, d: int = 0) -> int:
    if d > MAX_DEPTH:
        return d
    if isinstance(obj, dict):
        return max([d] + [_depth(v, d + 1) for v in obj.values()])
    if isinstance(obj, list):
        return max([d] + [_depth(v, d + 1) for v in obj])
    return d


def _safe_yaml_load(text: str) -> Any:
    if len(text.encode()) > MAX_YAML_BYTES:
        raise MappingError(f"mapping YAML exceeds {MAX_YAML_BYTES} bytes")
    try:
        import yaml
    except ImportError as e:
        raise MappingError("PyYAML required for YAML mappings: "
                           "pip install 'netsot[yaml]'") from e

    class StrictLoader(yaml.SafeLoader):
        pass

    def no_dup(loader, node, deep=False):
        keys = [k.value for k, _ in node.value]
        if len(keys) != len(set(keys)):
            raise MappingError(f"duplicate YAML keys: {sorted(keys)}")
        return yaml.SafeLoader.construct_mapping(loader, node, deep=deep)

    StrictLoader.add_constructor(
        yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, no_dup)
    try:
        data = yaml.load(text, Loader=StrictLoader)
    except MappingError:
        raise
    except Exception as e:
        raise MappingError(f"YAML parse failed: {e}") from None
    if _depth(data) > MAX_DEPTH:
        raise MappingError("mapping YAML nesting too deep")
    return data


_TOP_KEYS = {"mapping_version", "adapter", "model_version",
             "vendor_version_range", "entities"}
_ENTITY_KEYS = {"fields", "custom_fields", "ignore", "extensions_allowlist",
                "dict_merge"}
_FIELD_KEYS = {"canonical", "enum", "transform", "reverse_transform", "ref",
               "read_only", "default_create_only", "clear_value", "non_nullable"}
_CF_KEYS = {"name", "type", "required", "default", "choices", "vendor_field",
            "read_only"}


def _reject_unknown(d: dict, allowed: set, what: str):
    extra = set(d) - allowed
    if extra:
        raise MappingError(f"{what}: unknown keys {sorted(extra)} "
                           f"(allowed: {sorted(allowed)})")


def load_mapping_dict(data: Any, *, source: str = "<dict>",
                      expect_adapter: str | None = None) -> MappingSet:
    if not isinstance(data, dict):
        raise MappingError("mapping root must be a mapping")
    _reject_unknown(data, _TOP_KEYS, "mapping")
    if data.get("mapping_version") != 1:
        raise MappingError("mapping_version must be 1")
    adapter_id = data.get("adapter")
    if not adapter_id or not isinstance(adapter_id, str):
        raise MappingError("adapter (registry id pin) is required")
    if expect_adapter and adapter_id != expect_adapter:
        raise MappingError(f"mapping pin adapter={adapter_id!r} != "
                           f"configured adapter {expect_adapter!r}")
    mv = data.get("model_version", MODEL_VERSION)
    if mv != MODEL_VERSION:
        raise MappingError(f"mapping model_version pin {mv!r} != {MODEL_VERSION!r}")
    raw_entities = data.get("entities")
    if not isinstance(raw_entities, dict) or not raw_entities:
        raise MappingError("entities must be a non-empty mapping")

    entities: dict[str, EntityMap] = {}
    for entity_type, raw in raw_entities.items():
        if entity_type not in ENTITY_MODELS:
            raise MappingError(f"unknown canonical entity {entity_type!r}")
        if not isinstance(raw, dict):
            raise MappingError(f"entity {entity_type}: must be a mapping")
        _reject_unknown(raw, _ENTITY_KEYS, f"entity {entity_type}")
        model_fields = set(ENTITY_MODELS[entity_type].model_fields)
        fields: list[FieldMap] = []
        for vendor_path, spec in (raw.get("fields") or {}).items():
            _check_path(vendor_path, f"{entity_type} field")
            if isinstance(spec, str):
                spec = {"canonical": spec}
            if not isinstance(spec, dict):
                raise MappingError(f"{entity_type}.{vendor_path}: bad field spec")
            _reject_unknown(spec, _FIELD_KEYS, f"{entity_type}.{vendor_path}")
            canon = spec.get("canonical")
            if canon not in model_fields or canon in (
                    "custom_fields", "extensions", "provenance", "external_id",
                    "model_version"):
                raise MappingError(
                    f"{entity_type}.{vendor_path}: canonical {canon!r} is not a "
                    "mappable canonical field")
            enum_pairs = tuple((k, v) for k, v in (spec.get("enum") or {}).items())
            tr, rtr = spec.get("transform"), spec.get("reverse_transform")
            for tname in (tr, rtr):
                if tname and tname not in TRANSFORMS:
                    raise MappingError(f"unknown transform {tname!r} "
                                       f"(built-ins: {sorted(TRANSFORMS)})")
            fields.append(FieldMap(
                vendor_path=vendor_path, canonical=canon, enum=enum_pairs,
                transform=tr, reverse_transform=rtr, ref=spec.get("ref"),
                read_only=bool(spec.get("read_only", False)),
                default_create_only=spec.get("default_create_only"),
                has_default="default_create_only" in spec,
                clear_value=spec.get("clear_value"),
                has_clear="clear_value" in spec,
                non_nullable=bool(spec.get("non_nullable", False))))
        cfs: list[CustomFieldDef] = []
        for raw_cf in raw.get("custom_fields") or []:
            if not isinstance(raw_cf, dict):
                raise MappingError(f"{entity_type} custom_field must be a mapping")
            _reject_unknown(raw_cf, _CF_KEYS, f"{entity_type} custom_field")
            name = raw_cf.get("name", "")
            if not _NAME.match(str(name)):
                raise MappingError(f"custom field name {name!r} invalid")
            if name in model_fields:
                raise MappingError(f"custom field {name!r} collides with "
                                   f"canonical field on {entity_type}")
            ctype = raw_cf.get("type", "text")
            if ctype not in CF_TYPES:
                raise MappingError(f"custom field {name}: type {ctype!r} "
                                   f"not in {sorted(CF_TYPES)}")
            vf = raw_cf.get("vendor_field") or f"custom_fields.{name}"
            _check_path(vf, f"custom field {name} vendor_field")
            choices = tuple(raw_cf.get("choices") or ())
            if ctype in ("enum", "multi-enum") and not choices:
                raise MappingError(f"custom field {name}: {ctype} needs choices")
            cfs.append(CustomFieldDef(
                name=name, type=ctype, required=bool(raw_cf.get("required")),
                default=raw_cf.get("default"), has_default="default" in raw_cf,
                choices=choices, vendor_field=vf,
                read_only=bool(raw_cf.get("read_only", False))))
        ignore = tuple(_check_path(p, "ignore") for p in raw.get("ignore") or ())
        ext_allow = tuple(_check_path(p, "extensions_allowlist")
                          for p in raw.get("extensions_allowlist") or ())
        dict_merge = raw.get("dict_merge", "replace_dict")
        if dict_merge not in ("merge", "replace_dict"):
            raise MappingError("dict_merge must be merge|replace_dict")
        emap = EntityMap(entity_type, tuple(fields), tuple(cfs), ignore,
                         ext_allow, dict_merge)
        _prove_reverse(emap)
        entities[entity_type] = emap

    canonical_json = json.dumps(data, sort_keys=True, default=str)
    return MappingSet(
        adapter_id=adapter_id, entities=entities, mapping_version=1,
        model_version=mv, vendor_version_range=data.get("vendor_version_range"),
        source=source,
        content_hash=hashlib.sha256(canonical_json.encode()).hexdigest()[:16])


def _prove_reverse(emap: EntityMap) -> None:
    """Load-time reverse proof + collision detection (ChatGPT P0-B)."""
    by_canonical: dict[str, list[FieldMap]] = {}
    vendor_seen: set[str] = set()
    for f in emap.fields:
        if f.vendor_path in vendor_seen:
            raise MappingError(f"{emap.entity_type}: duplicate vendor path "
                               f"{f.vendor_path!r}")
        vendor_seen.add(f.vendor_path)
        by_canonical.setdefault(f.canonical, []).append(f)
        if f.read_only:
            continue
        if f.enum:
            canon_vals = [c for _, c in f.enum]
            if len(canon_vals) != len(set(map(str, canon_vals))):
                raise MappingError(
                    f"{emap.entity_type}.{f.vendor_path}: enum not bijective "
                    "(two vendor values map to one canonical) — make read_only "
                    "or fix enum")
        if f.transform:
            t = TRANSFORMS[f.transform]
            if not t.invertible and not f.reverse_transform:
                raise MappingError(
                    f"{emap.entity_type}.{f.vendor_path}: transform "
                    f"{f.transform!r} is not invertible — declare "
                    "reverse_transform or read_only: true")
    for canon, sources in by_canonical.items():
        writable = [s for s in sources if not s.read_only]
        if len(writable) > 1:
            raise MappingError(
                f"{emap.entity_type}: canonical field {canon!r} has "
                f"{len(writable)} writable sources (collision) — single "
                "source required, others read_only")
    cf_vendor = [c.vendor_field for c in emap.custom_fields]
    if len(cf_vendor) != len(set(cf_vendor)):
        raise MappingError(f"{emap.entity_type}: custom field vendor_field collision")
    cf_names = [c.name for c in emap.custom_fields]
    if len(cf_names) != len(set(cf_names)):
        raise MappingError(f"{emap.entity_type}: duplicate custom field name")
    overlap = vendor_seen & set(cf_vendor)
    if overlap:
        raise MappingError(f"{emap.entity_type}: vendor path mapped as both "
                           f"field and custom field: {sorted(overlap)}")


def load_mapping_yaml(path: str, *, expect_adapter: str | None = None) -> MappingSet:
    p = Path(path)
    if not p.is_file():
        raise MappingError(f"mapping YAML not found: {path}")
    text = p.read_text(encoding="utf-8")
    return load_mapping_dict(_safe_yaml_load(text), source=str(p),
                             expect_adapter=expect_adapter)


def load_mapping_text(text: str, *, expect_adapter: str | None = None) -> MappingSet:
    return load_mapping_dict(_safe_yaml_load(text), source="<text>",
                             expect_adapter=expect_adapter)


# ---------------------------------------------------------------- path utils
def get_path(payload: dict, path: str, default=None):
    cur: Any = payload
    for seg in path.split("."):
        if not isinstance(cur, dict) or seg not in cur:
            return default
        cur = cur[seg]
    return cur


def has_path(payload: dict, path: str) -> bool:
    cur: Any = payload
    for seg in path.split("."):
        if not isinstance(cur, dict) or seg not in cur:
            return False
        cur = cur[seg]
    return True


def set_path(payload: dict, path: str, value: Any) -> None:
    segs = path.split(".")
    cur = payload
    for seg in segs[:-1]:
        nxt = cur.get(seg)
        if not isinstance(nxt, dict):
            nxt = {}
            cur[seg] = nxt
        cur = nxt
    cur[segs[-1]] = value


# ------------------------------------------------------------ custom fields
def validate_cf_value(cfd: CustomFieldDef, value: Any) -> Any:
    """Type/choice validation. None (clear) handled by caller trichotomy."""
    t = cfd.type
    try:
        if t == "text":
            if not isinstance(value, str): raise ValueError("expected text")
        elif t == "int":
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError("expected int")
        elif t == "float":
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError("expected float")
            value = float(value)
        elif t == "bool":
            if not isinstance(value, bool): raise ValueError("expected bool")
        elif t == "date":
            date.fromisoformat(str(value)); value = str(value)
        elif t == "datetime":
            datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            value = str(value)
        elif t == "enum":
            if value not in cfd.choices:
                raise ValueError(f"must be one of {list(cfd.choices)}")
        elif t == "multi-enum":
            if not isinstance(value, (list, tuple, set)):
                raise ValueError("expected list")
            bad = set(value) - set(cfd.choices)
            if bad: raise ValueError(f"choices not allowed: {sorted(bad)}")
            value = sorted(set(value))       # set semantics, stable order
        elif t == "ip":
            ipaddress.ip_address(str(value)); value = str(value)
        elif t == "mac":
            if not re.fullmatch(r"([0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}", str(value)):
                raise ValueError("invalid MAC")
            value = str(value).upper().replace("-", ":")
        elif t == "url":
            if not re.match(r"^https?://[^\s]+$", str(value)):
                raise ValueError("invalid url")
        elif t == "json":
            json.dumps(value)
    except (ValueError, TypeError) as e:
        raise MappingError(f"custom field {cfd.name!r} ({t}): {e}") from None
    return value


# ------------------------------------------------------------------- engine
class MappingEngine:
    """Normalization only. Adapters hand-code transport/auth/pagination/ops
    and call normalize()/denormalize() for payload translation."""

    def __init__(self, mapping: MappingSet):
        self.mapping = mapping

    # vendor -> canonical kwargs
    def normalize(self, entity_type: str, payload: dict, *,
                  instance_id: str = "") -> dict[str, Any]:
        emap = self.mapping.entity(entity_type)
        if emap is None:
            raise MappingError(f"no YAML mapping for entity {entity_type!r} "
                               f"(adapter {self.mapping.adapter_id})")
        kwargs: dict[str, Any] = {}
        origins: dict[str, str] = {}
        for f in emap.fields:
            if not has_path(payload, f.vendor_path):
                continue
            v = get_path(payload, f.vendor_path)
            if v is None:
                continue
            if f.enum:
                lut = dict(f.enum)
                if v not in lut:
                    raise MappingError(
                        f"{entity_type}.{f.vendor_path}: vendor enum value "
                        f"{v!r} not in mapping")
                v = lut[v]
            if f.transform:
                v = TRANSFORMS[f.transform].forward(v)
            if f.ref:
                if isinstance(v, dict):
                    v = Ref(entity_type=f.ref,
                            external_id=str(v.get("id")) if v.get("id") is not None else None,
                            natural_key=v.get("slug") or v.get("name") or v.get("display"),
                            instance_id=instance_id or None)
                else:
                    v = Ref(entity_type=f.ref, external_id=str(v),
                            instance_id=instance_id or None)
            kwargs[f.canonical] = v
            origins[f.canonical] = f"{self.mapping.adapter_id}:{f.vendor_path}"
        # custom fields: declared -> custom_fields; unknown vendor CF ->
        # extensions (read side), never silently dropped, never replayed.
        cf: dict[str, Any] = {}
        ext: dict[str, Any] = {}
        declared_vendor = set()
        for cfd in emap.custom_fields:
            declared_vendor.add(cfd.vendor_field)
            if has_path(payload, cfd.vendor_field):
                v = get_path(payload, cfd.vendor_field)
                if v is not None:
                    cf[cfd.name] = validate_cf_value(cfd, v)
                    origins[f"custom_fields.{cfd.name}"] = \
                        f"{self.mapping.adapter_id}:{cfd.vendor_field}"
        # scan dict containers holding declared CFs for unknown siblings
        containers = {c.vendor_field.rsplit(".", 1)[0]
                      for c in emap.custom_fields if "." in c.vendor_field}
        for container in containers:
            blob = get_path(payload, container)
            if isinstance(blob, dict):
                for k, v in blob.items():
                    if f"{container}.{k}" not in declared_vendor and v is not None:
                        ext[f"{self.mapping.adapter_id}.{container}.{k}"] = v
        for path in emap.extensions_allowlist:
            if has_path(payload, path):
                ext[f"{self.mapping.adapter_id}.{path}"] = get_path(payload, path)
        if cf:
            kwargs["custom_fields"] = cf
        return {"kwargs": kwargs, "origins": origins, "extensions": ext}

    # canonical -> vendor payload (trichotomy honoured)
    def denormalize(self, entity_type: str, entity: CanonicalModel, *,
                    for_update: bool = False,
                    existing_payload: dict | None = None) -> dict[str, Any]:
        emap = self.mapping.entity(entity_type)
        if emap is None:
            raise MappingError(f"no YAML mapping for entity {entity_type!r}")
        payload: dict[str, Any] = {}
        by_canonical = {f.canonical: f for f in emap.fields}
        for canon in entity.model_fields_set:
            if canon in ("model_version", "external_id", "provenance",
                         "extensions", "custom_fields"):
                continue
            f = by_canonical.get(canon)
            if f is None:
                raise MappingError(
                    f"field {canon!r} has no YAML mapping for {entity_type} "
                    f"(adapter {self.mapping.adapter_id})")
            if f.read_only:
                raise MappingError(f"field {canon!r} is read_only in mapping")
            value = getattr(entity, canon)
            if value is None:                      # clear intent
                if f.non_nullable:
                    raise MappingError(f"cannot clear non-nullable {canon!r}")
                set_path(payload, f.vendor_path,
                         f.clear_value if f.has_clear else None)
                continue
            if f.ref:
                if not isinstance(value, Ref) or value.external_id is None:
                    raise MappingError(f"{canon} ref needs external_id")
                value = value.external_id
                if str(value).isdigit():
                    value = int(value)
            if f.enum:
                lut = {c: v for v, c in f.enum}
                if value not in lut:
                    raise MappingError(f"{canon}: canonical enum {value!r} "
                                       "not in mapping")
                value = lut[value]
            if f.transform:
                t = TRANSFORMS[f.transform]
                if f.reverse_transform:
                    value = TRANSFORMS[f.reverse_transform].forward(value)
                elif t.reverse:
                    value = t.reverse(value)
                else:  # proven impossible at load for writable fields
                    raise MappingError(f"transform {f.transform} not invertible")
            set_path(payload, f.vendor_path, value)
        if not for_update:                          # defaults create-only
            for f in emap.fields:
                if f.has_default and not has_path(payload, f.vendor_path) \
                        and not f.read_only:
                    set_path(payload, f.vendor_path,
                             copy.deepcopy(f.default_create_only))
        self._denormalize_custom_fields(emap, entity, payload,
                                        for_update=for_update,
                                        existing_payload=existing_payload)
        return payload

    def _denormalize_custom_fields(self, emap, entity, payload, *,
                                   for_update, existing_payload):
        declared = {c.name: c for c in emap.custom_fields}
        cf_set = "custom_fields" in entity.model_fields_set
        cf_values: dict[str, Any] = dict(entity.custom_fields or {})
        unknown = set(cf_values) - set(declared)
        if unknown:
            raise MappingError(
                f"unknown canonical custom fields {sorted(unknown)} for "
                f"{emap.entity_type} — declare them in YAML mapping first")
        writes: dict[str, Any] = {}
        for name, value in cf_values.items():
            cfd = declared[name]
            if cfd.read_only:
                raise MappingError(f"custom field {name!r} is read_only")
            if value is None:                       # per-key clear
                if cfd.required:
                    raise MappingError(f"cannot clear required custom field {name!r}")
                writes[cfd.vendor_field] = None
            else:
                writes[cfd.vendor_field] = validate_cf_value(cfd, value)
        if not for_update:
            for cfd in emap.custom_fields:
                if cfd.name not in cf_values:
                    if cfd.has_default and not cfd.read_only:
                        writes[cfd.vendor_field] = validate_cf_value(
                            cfd, copy.deepcopy(cfd.default))
                    elif cfd.required:
                        raise MappingError(
                            f"required custom field {cfd.name!r} missing on create")
        if not writes:
            return
        # Dict-container wipe trap: replace_dict vendors replace the whole
        # container on PATCH, so merge into existing full dict or fail.
        containers = {p.rsplit(".", 1)[0] for p in writes if "." in p}
        if for_update and emap.dict_merge == "replace_dict" and containers:
            if existing_payload is None:
                raise MappingError(
                    "custom-field PATCH on replace_dict vendor requires "
                    "existing vendor payload (dict-PATCH wipe preservation); "
                    "fetch-then-update or declare dict_merge: merge")
            for container in containers:
                existing_blob = get_path(existing_payload, container)
                if isinstance(existing_blob, dict):
                    merged = copy.deepcopy(existing_blob)
                    for path, value in list(writes.items()):
                        if path.rsplit(".", 1)[0] == container:
                            merged[path.rsplit(".", 1)[1]] = value
                    set_path(payload, container, merged)
                    writes = {p: v for p, v in writes.items()
                              if p.rsplit(".", 1)[0] != container}
        for path, value in writes.items():
            set_path(payload, path, value)

    def lint_round_trip(self, entity_type: str, vendor_payload: dict, *,
                        instance_id: str = "") -> dict:
        """CI lint for shipped YAML: vendor->canonical->vendor must preserve
        mapped fields (semantic projection). Returns denormalized payload."""
        norm = self.normalize(entity_type, vendor_payload,
                              instance_id=instance_id)
        model = ENTITY_MODELS[entity_type](**norm["kwargs"])
        return self.denormalize(entity_type, model, for_update=True,
                                existing_payload=vendor_payload)
