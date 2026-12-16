"""Capability declaration: support = product + version range + profile + operations."""
from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field


class UpdateSemantics(str, Enum):
    PATCH = "patch"
    MERGE = "merge"
    REPLACE = "replace"
    NONE = "none"


class VerificationTier(str, Enum):
    """Plan v2.2 honesty tiers, per vendor+version+operation.
    recorded = actual vendor interaction captured; docs_synthetic = mock
    fixtures shaped from official docs only (circularity risk acknowledged,
    read-only by default). Never upgrade a tier without evidence."""
    LIVE = "live"
    RECORDED = "recorded"
    DOCS_SYNTHETIC = "docs_synthetic"
    NONE = "none"


class ImplementationState(str, Enum):
    IMPLEMENTED = "implemented"
    EXPERIMENTAL = "experimental"
    READ_ONLY = "read_only"
    SCAFFOLD = "scaffold"          # registered, docs-insufficient, no fake ops


class ConsistencyModel(str, Enum):
    IMMEDIATE = "immediate"
    BOUNDED_EVENTUAL = "bounded_eventual"   # e.g. ServiceNow IRE: poll to confirm
    UNKNOWN = "unknown"


class BulkSemantics(BaseModel):
    model_config = ConfigDict(extra="forbid")
    supported: bool = False
    atomic: bool = False
    max_batch: int | None = None
    per_item_results: bool = False
    retry: str = "never auto-retry non-idempotent bulk create"
    note: str | None = None


class PaginationSemantics(BaseModel):
    model_config = ConfigDict(extra="forbid")
    style: str = "offset"                   # offset | cursor | link-header | keyset
    max_page_size: int | None = None
    pinned_ordering: bool = False


class Capabilities(BaseModel):
    model_config = ConfigDict(extra="forbid")
    transport: str                          # rest | json-rpc | xml-rpc | soap | swis | file
    product: str
    version_range: str                      # tested range, e.g. ">=4.0,<5.0"
    detected_version: str | None = None
    read: bool = True
    write: bool = False
    read_only: bool = False
    profiles: list[str] = Field(default_factory=list)       # core | dcim | ddi | cmdb
    operations: dict[str, list[str]] = Field(default_factory=dict)  # entity -> ops
    update_semantics: UpdateSemantics = UpdateSemantics.NONE
    pagination: PaginationSemantics = Field(default_factory=PaginationSemantics)
    bulk: BulkSemantics = Field(default_factory=BulkSemantics)
    consistency: ConsistencyModel = ConsistencyModel.UNKNOWN
    live_verified: bool = False             # honest: mock-contract != live
    notes: list[str] = Field(default_factory=list)
    # Plan v2.2 registry/manifest fields
    registry_id: str = ""
    implementation_state: ImplementationState = ImplementationState.IMPLEMENTED
    verification_tier: VerificationTier = VerificationTier.DOCS_SYNTHETIC
    # operation -> tier overrides, e.g. {"list": "live", "create": "docs_synthetic"}
    verification: dict[str, VerificationTier] = Field(default_factory=dict)
    docs_url: str | None = None

    def tier_for(self, operation: str) -> VerificationTier:
        return self.verification.get(operation, self.verification_tier)
