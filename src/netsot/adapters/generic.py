"""Generic REST adapter (EXPERIMENTAL, Plan v2.2).

Safety contract: YAML mapping required (no mapping = no operations),
origin-pinning inherited, docs_synthetic read-only default (writes need
allow_unverified_writes=True), no sync push/mirror, entity paths are
explicit server configuration (config.options['entity_paths']), never
guessed. Mapping cannot grant authority beyond these gates.
"""
from __future__ import annotations

from ..capabilities import ImplementationState
from ..errors import NotSupported, ValidationError
from ._common import RestCollectionAdapter


class GenericRestAdapter(RestCollectionAdapter):
    registry_id = "generic.rest"
    product = "Generic REST (YAML mapping)"
    transport_name = "rest"
    profiles = ("core", "dcim", "ddi", "cmdb")
    version_range = "experimental; vendor version pinned in YAML mapping"
    implementation_state = ImplementationState.EXPERIMENTAL
    notes = ("experimental generic adapter; YAML mapping required",
             "entity paths from config.options['entity_paths'] only")

    def __init__(self, config, *, transport=None, mapping=None):
        super().__init__(config, transport=transport, mapping=mapping)
        paths = (config.options or {}).get("entity_paths")
        if not isinstance(paths, dict) or not paths:
            raise ValidationError(
                "generic.rest requires config.options['entity_paths'] "
                "{entity_type: path} — paths are never guessed")
        self.ENTITY_PATHS = dict(paths)
        self.ID_FIELD = (config.options or {}).get("id_field", "id")
        if self.mapping is None:
            raise ValidationError(
                "generic.rest requires a YAML mapping "
                "(config.mapping_yaml or mapping=MappingSet)")

    def _guard_entity(self, entity_type: str):
        super()._guard_entity(entity_type)
        if self.mapping.entity(entity_type) is None:
            raise NotSupported(
                f"generic.rest: no YAML mapping for entity {entity_type!r}")
