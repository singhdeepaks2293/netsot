"""EfficientIP SOLIDserver adapter — DOCS-INSUFFICIENT SCAFFOLD (Group B).

Why scaffold, not implemented (accessed 2026-12-16, group-b.md):
EfficientIP's public official material confirms the transport shape —
REST/JSON over HTTPS, HTTP Basic auth (token auth from SDS 8.0),
``<module>/<object>/<action>`` calls in the newer API package
(SOLIDserver 7.2+ OpenAPI), legacy method names such as ip_site_list —
but the actual API reference / API package is login-gated: EfficientIP's
own "Getting Started with SOLIDserver REST APIs" says to download the
API package "by logging in and clicking on Documentation and
Downloads", and the SOLIDserverRest library docs defer to "the
specific document" for supported methods. Entity field schemas,
edit/delete action names and pagination parameters are therefore NOT
verifiable from public official docs, and inventing them would be
fabricated capability (Plan v2.2 forbids that).

Unblock path: operator supplies the API package/OpenAPI definition
from their SOLIDserver (or EfficientIP support portal access), then
implement prefix/ipaddress/dnszone/dnsrecord/dhcpscope/
dhcpreservation/vlan/vrf against that schema and upgrade the tier to
docs_synthetic with mock-contract tests. Until then every operation
refuses loudly; capabilities report no read/write and no operations.
"""
from __future__ import annotations

from ._common import ScaffoldAdapter


class EfficientIpAdapter(ScaffoldAdapter):
    registry_id = "efficientip.solidserver"
    product = "EfficientIP SOLIDserver"
    transport_name = "rest"
    profiles = ("core", "ddi")
    version_range = "unknown — API reference login-gated (see group-b.md)"
    docs_url = "https://efficientip.com/blog/getting-started-with-solidserver-rest-apis/"
    pagination_style = "offset"
    ENTITY_PATHS = {}
    DEFAULT_MAPPING = None
    scaffold_reason = (
        "official SOLIDserver API reference/API package is login-gated "
        "(EfficientIP: download by logging in to Documentation and "
        "Downloads); public official material confirms REST/JSON + "
        "Basic auth + module/object/action format but not entity field "
        "schemas, edit/delete actions or pagination — refusing to "
        "fabricate endpoints (see docs/vendors/group-b.md)")
    notes = (
        "scaffold: no operations until operator supplies API package/OpenAPI",
        "planned entities once unblocked: prefix, ipaddress, dnszone, "
        "dnsrecord, dhcpscope, dhcpreservation, vlan, vrf",
    )
