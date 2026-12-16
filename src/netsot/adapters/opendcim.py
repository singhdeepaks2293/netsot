"""openDCIM adapter: SCAFFOLD (docs-insufficient). Group D.

The official wiki (github.com/opendcim/openDCIM/wiki/API) documents the
envelope, auth (Apache basic or UserID/APIKey headers), base URI
/api/v1 and one example route (/device), but explicitly defers the
authoritative route/field/verb specification to the per-instance
Swagger at $url/api/docs/ (demo instance returned 401 on 2026-12-16).
Inventing cabinet/datacenter routes, JSON field names or create/delete
verbs would fabricate capabilities, so this is an honest scaffold:
registered, no operations, every call refused. See group-d.md.
"""
from __future__ import annotations

from ..capabilities import VerificationTier
from ._common import ScaffoldAdapter


class OpenDcimAdapter(ScaffoldAdapter):
    registry_id = "opendcim"
    product = "openDCIM"
    transport_name = "rest"
    profiles = ("dcim",)
    version_range = "scaffold: API v1 since openDCIM 4.0; authoritative " \
                    "spec is per-instance Swagger (see docs/vendors/group-d.md)"
    verification_tier = VerificationTier.NONE
    docs_url = "https://www.opendcim.org/"
    notes = (
        "scaffold: official wiki defers routes/fields/verbs to "
        "per-instance Swagger ($url/api/docs/); demo docs returned 401",
        "known from wiki: JSON envelope, no pagination, Apache basic or "
        "UserID+APIKey headers, base /api/v1, POST modifies existing",
    )
    scaffold_reason = (
        "official API documentation insufficient: wiki defers the "
        "authoritative route/field/verb spec to per-instance Swagger; "
        "no fabricated capabilities")
