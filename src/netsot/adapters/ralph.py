"""Ralph (Allegro) adapter. Group D, docs_synthetic.

DRF REST API under /api/ (official docs: ralph-ng.readthedocs.io custom
fields page shows /api/data-center-assets/ and /api/assetmodels/{id}/).
Auth: Authorization: Token <token> (config.token, auth_scheme="Token",
the transport default). Pagination: DRF count/next/results.
Writes gated by docs_synthetic tier (allow_unverified_writes opt-in).
Field names hostname/sn/barcode/status/model/rack are documented
assumptions where the public docs do not spell the serializer out;
see docs/vendors/group-d.md.
"""
from __future__ import annotations

from ..capabilities import (ConsistencyModel, ImplementationState,
                            UpdateSemantics, VerificationTier)
from ._common import RestCollectionAdapter


class RalphAdapter(RestCollectionAdapter):
    registry_id = "ralph"
    product = "Ralph"
    transport_name = "rest"
    profiles = ("core", "dcim")
    version_range = "docs_synthetic (Ralph 3 /api/; see docs/vendors/group-d.md)"
    verification_tier = VerificationTier.DOCS_SYNTHETIC
    implementation_state = ImplementationState.IMPLEMENTED
    docs_url = "https://ralph-ng.readthedocs.io/"
    read_only = False
    update_semantics = UpdateSemantics.PATCH
    consistency = ConsistencyModel.UNKNOWN
    pagination_style = "offset"
    notes = (
        "auth: Authorization: Token <token> (config.token)",
        "only endpoints evidenced in official docs are declared: "
        "data-center-assets, assetmodels, virtual-servers",
        "serializer field names beyond hostname/status/model are "
        "documented assumptions (group-d.md)",
    )
    ENTITY_PATHS = {
        "device": "api/data-center-assets/",
        "devicetype": "api/assetmodels/",
        "virtualmachine": "api/virtual-servers/",
    }
    DEFAULT_MAPPING = {
        "mapping_version": 1,
        "adapter": "ralph",
        "entities": {
            "device": {
                "fields": {
                    "hostname": "name",
                    "sn": "serial",
                    "barcode": "asset_tag",
                    "status": "status",
                    "model": {"canonical": "device_type", "ref": "devicetype",
                              "read_only": True},
                    "rack": {"canonical": "rack", "ref": "rack",
                             "read_only": True},
                },
                "extensions_allowlist": ["url", "custom_fields"],
            },
            "devicetype": {
                "fields": {"name": "model"},
                "extensions_allowlist": ["url", "manufacturer", "category"],
            },
            "virtualmachine": {
                "fields": {
                    "hostname": "name",
                    "status": "status",
                    "hypervisor": {"canonical": "cluster", "ref": "device",
                                   "read_only": True},
                },
                "extensions_allowlist": ["url"],
            },
        },
    }

    def item_path(self, entity_type: str, external_id: str) -> str:
        return f"{self.ENTITY_PATHS[entity_type]}{external_id}/"
