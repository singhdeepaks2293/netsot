"""Identity: scoped natural keys + mapping store interface (in-memory impl).

Mapping key = (instance_id, entity_type, external_id). Store is optional for
CRUD, required for multi-run sync (SQLite first in Phase 1, Postgres later).
No stable natural key => no automatic upsert.
"""
from __future__ import annotations

from typing import Protocol

from .errors import ValidationError
from .models import CanonicalModel, Ref


def _ref_key(ref: Ref | None, default: str = "global") -> str:
    return ref.key() if ref else default


def scoped_natural_key(entity_type: str, e: CanonicalModel) -> tuple:
    """Return the scoped natural key or raise Validation if scope is missing."""
    g = lambda f: getattr(e, f, None)
    if entity_type == "ipaddress":
        if not g("address"):
            raise ValidationError("ipaddress natural key needs address")
        return ("ipaddress", _ref_key(g("vrf")), g("address"))
    if entity_type == "prefix":
        if not g("prefix"):
            raise ValidationError("prefix natural key needs prefix")
        return ("prefix", _ref_key(g("vrf")), g("prefix"))
    if entity_type == "vlan":
        if g("vid") is None:
            raise ValidationError("vlan natural key needs vid")
        scope = g("vlan_group") or g("site")
        return ("vlan", _ref_key(scope), g("vid"))
    if entity_type == "interface":
        if not g("device") or not g("name"):
            raise ValidationError("interface natural key needs device + name")
        return ("interface", _ref_key(g("device"), ""), g("name"))
    if entity_type == "device":
        if not g("name"):
            raise ValidationError("device natural key needs name")
        return ("device", _ref_key(g("site")), g("name"))
    if entity_type == "dnsrecord":
        if not g("zone") or not g("name"):
            raise ValidationError("dnsrecord natural key needs zone + name")
        return ("dnsrecord", _ref_key(g("zone"), ""), g("name"), g("record_type"))
    if entity_type == "circuit":
        if not g("cid"):
            raise ValidationError("circuit natural key needs cid")
        return ("circuit", _ref_key(g("provider")), g("cid"))
    # slug/name entities
    ident = g("slug") or g("name") or g("model")
    if not ident:
        raise ValidationError(f"{entity_type} natural key needs slug/name")
    return (entity_type, ident)


class IdentityStore(Protocol):
    def get(self, instance_id: str, entity_type: str, external_id: str) -> str | None: ...
    def put(self, instance_id: str, entity_type: str, external_id: str, canonical_id: str) -> None: ...
    def delete(self, instance_id: str, entity_type: str, external_id: str) -> None: ...
    def find_external(self, instance_id: str, entity_type: str, canonical_id: str) -> str | None: ...


class InMemoryIdentityStore:
    def __init__(self):
        self._map: dict[tuple[str, str, str], str] = {}

    def get(self, instance_id, entity_type, external_id):
        return self._map.get((instance_id, entity_type, str(external_id)))

    def put(self, instance_id, entity_type, external_id, canonical_id):
        self._map[(instance_id, entity_type, str(external_id))] = canonical_id

    def delete(self, instance_id, entity_type, external_id):
        self._map.pop((instance_id, entity_type, str(external_id)), None)

    def find_external(self, instance_id, entity_type, canonical_id):
        for (inst, et, ext), cid in self._map.items():
            if inst == instance_id and et == entity_type and cid == canonical_id:
                return ext
        return None
