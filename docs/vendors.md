# Vendor documentation provenance (Plan v2.2)

Verification tiers per vendor+version+operation: `live` (actually verified
against a real/public instance) | `recorded` (actual vendor interaction
captured) | `docs_synthetic` (mock fixtures shaped from official docs only;
read-only by default, writes need `allow_unverified_writes=True`, sync
push/mirror barred) | `none` (docs-insufficient scaffold, no fabricated ops).

Accessed 2026-12-16 for all entries below unless stated. Error shapes are
assumed from docs where not explicitly documented. Do not mix incompatible
API majors: version ranges are pinned per adapter/mapping.

## NetBox (`netbox`, Group A existing)
- Docs: https://docs.netbox.dev/en/stable/integrations/rest-api/ (REST API,
  token auth `Authorization: Token …`, offset pagination count/next/results)
- Tested range >=4.0,<5.0, tier docs_synthetic; live verification on owner
  NetBox + lab packet capture still owed (CAPTURE-LOG.md).
- Custom fields: `custom_fields.<name>` dict; YAML-declared, dict-PATCH
  wipe preservation via fetch-then-merge.

## Generic REST (`generic.rest`, experimental)
- No vendor docs: YAML mapping + explicit `entity_paths` config required.
- Safety contract in adapters/generic.py docstring. Tier docs_synthetic.

## CSV/YAML file (`file.csv_yaml`)
- Canonical field names; declared CSV types; server-configured root
  containment; atomic writes. Tier docs_synthetic (local file semantics
  unit-tested; no external system).


# Group A vendor adapters — documentation research notes

Plan v2.2. All four adapters below are **docs_synthetic** tier: implemented
from official documentation and verified only against mock-contract tests
(`tests/test_group_a.py`, synthetic fixtures shaped from the docs). Nothing
here is live-verified. Writes are read-only by default and require
`config.allow_unverified_writes=True`; sync push/mirror remains barred by
the shared write gate. NetBox (already existing) is not covered here.

Access date for every source below: **2026-12-16**.

---

## Nautobot (`nautobot`, `NautobotAdapter`)

- **Official sources**
  - REST API overview:
    https://archive.docs.nautobot.com/projects/core/en/v2.4.3/user-guide/platform-functionality/rest-api/overview/
    (sections: Endpoint Hierarchy, Versioning, Serialization; worked
    IP-address JSON example). Registry docs URL:
    https://docs.nautobot.com/projects/core/en/stable/user-guide/platform-functionality/rest-api/
  - REST API authentication (official docs, via demo.nautobot.com static
    docs): token auth, `Authorization: Token <token>`; missing token where
    required returns 403.
  - Custom fields (official docs,
    https://docs.nautobot.com/projects/core/en/ltm-2.4/user-guide/platform-functionality/customfield/):
    values ride in a `custom_fields` dict keyed by field `key` (2.0+);
    nested JSON in POST/PATCH/PUT sets them.
  - pynautobot docs (official project): `status()` returns a dict including
    `nautobot-version`.
- **API version**: adapter targets `>=2.0,<3.0` (matches
  `examples/mappings/nautobot.yaml`), pins REST API version with
  `Accept: application/json; version=2.0`
  (`config.options["api_version"]` overrides). Docs recommend always
  requesting an exact API version; 2.0+ defaults to latest otherwise.
- **Transport**: REST/JSON under `/api/`, divided by app (dcim, ipam,
  tenancy, extras, circuits, virtualization). List view = list+create,
  detail view = retrieve/update/delete, objects referenced by UUID `id`.
  PUT/PATCH modify (PATCH partial — adapter uses PATCH), DELETE deletes.
- **Auth**: `Authorization: Token <token>` (transport default scheme).
- **Pagination**: limit/offset with `count`/`next`/`previous`/`results`
  envelope (DRF style; the shared base follows `next`, origin-pinned).
- **Serialization shape**: related objects default to
  `{id, object_type, url}`; the adapter requests `?depth=1` on list/get so
  `status.name` is present. `custom_fields` is a dict on every object.
- **Health**: `GET api/status/`, version from `nautobot-version` key.
- **Entities mapped** (19): site+location→`dcim/locations` (Nautobot has no
  Site model; locations are one tree of operator-defined location types),
  device, interface, rack, manufacturer, devicetype, platform (`dcim/…`),
  ipaddress, prefix, vlan, vlangroup, vrf (`ipam/…`), tenant
  (`tenancy/tenants`), tag (`extras/tags`), provider, circuit
  (`circuits/…`), cluster, virtualmachine (`virtualization/…`).
  Fields/enum/ref/custom_fields: name/description/serial/asset_tag etc. as
  scalars, refs by UUID, `status.name` read-only (Status is an
  operator-defined object, not an enum — writing needs a UUID lookup),
  example custom fields `owner_team` (text) and device `criticality`
  (enum) under `custom_fields.*`, `dict_merge: replace_dict`.
- **Assumptions / docs-insufficient flags**
  - Exact per-model field lists (e.g. `circuit_type`, `cluster_type`,
    virtualmachine `memory`/`disk`, prefix `vlan`, platform
    `manufacturer`, vrf `rd`) are inferred from the documented model
    families and NetBox heritage; the overview page read does not enumerate
    every serializer field. Verify against a live instance's `/api/docs/`
    before trusting writes. Confidence: endpoints/auth/pagination high,
    individual optional fields medium.
  - `depth=1` expansion shape for `status.name` is assumed from the
    serialization docs; if a deployment caps depth, status reads as unset
    rather than failing.
  - Tags not mapped (vendor returns tag objects; canonical is `list[str]`).
  - Interface `type`/`mode`/`enabled`/VLAN assignment not mapped (choice /
    many-to-many shapes not confirmed in docs read).

## Infrahub (`infrahub`, `InfrahubAdapter`) — EXPERIMENTAL

- **Official sources**
  - Queries & mutations:
    https://docs.infrahub.app/development-resources/graphql/queries-and-mutations
    (query/mutation generation per schema model, `edges{node}` + `count`,
    attribute `{value}`, cardinality-one `{node}`, cardinality-many
    paginated, mutation `data` input, `{ok, object}` return, update/delete
    need `id` or `hfid`, ordering argument).
  - GraphQL endpoint/branch shape (official docs topics page): main branch
    at `https://<host>/graphql`, other branches at
    `https://<host>/graphql/<branch_name>`.
  - Querying data via SDK (official docs): attribute filters
    `attribute__value`, relationship filters; token created under Account
    Settings > Tokens.
  - Troubleshooting (official docs): `/api/schema?branch=…` answers when
    the API is up; GraphQL mutations shown with `X-INFRAHUB-KEY` header.
- **API version**: none pinned — Infrahub is schema-driven; the GraphQL
  schema is generated from the operator's data model. There is no fixed
  vendor model to map, hence experimental.
- **Transport**: GraphQL over HTTP POST. Reads are POSTs but idempotent
  (sent with transport `idempotent=True` so they may retry); mutations are
  never auto-retried.
- **Auth**: API token in `X-INFRAHUB-KEY` header. Set
  `config.auth_scheme=""` so the transport does not also send an
  `Authorization` header. (Username/password login to a bearer token also
  exists; not implemented.)
- **Pagination**: list results are `{count, edges[{node}]}`; adapter pages
  with `limit`/`offset` arguments until `count` is reached.
- **Health**: `GET api/schema` (branch param when configured); no version
  is returned, so detected version stays unset.
- **Entities mapped** (6, demo-schema kinds by default): site→`InfraSite`,
  device→`InfraDevice`, interface→`InterfacePhysical`,
  ipaddress→`IpamIPAddress`, prefix→`IpamIPPrefix`, vlan→`IpamVLAN`.
  Override with `config.options["kinds"]` and a user YAML mapping where
  attribute names differ; the GraphQL selection set is built from the
  mapping's vendor paths. Branch via `config.options["branch"]`.
  Attributes map as `name.value`→name etc.; cardinality-one relationships
  as `site.node.id`→ref (mutation input converted to `{id: …}`);
  `status.value` read-only (dropdown values are schema-defined).
- **Assumptions / docs-insufficient flags**
  - **Default kind and attribute names follow Infrahub's demo schema**
    (`InfraDevice` and `InterfacePhysical` appear in official examples;
    `InfraSite`, `IpamIPAddress`, `IpamIPPrefix`, `IpamVLAN`, `vlan_id`,
    `serial_number`, `mac_address` are conventions, not guarantees). An
    instance with a different schema needs `kinds` + YAML mapping.
    Confidence: GraphQL mechanics high, default schema low-medium.
  - `limit`/`offset` argument names and the `ids` filter argument used by
    `get` are assumed from SDK paging behaviour; the docs page read shows
    `count`/`edges` and the `order` argument but does not spell out
    pagination/filter argument names.
  - Mutation variable input type names (`<Kind>CreateInput` etc.) are
    assumed generated names; not shown in the docs read.
  - GraphQL `errors[]` on HTTP 200 are mapped by message text
    (auth/permission keywords); error-code taxonomy not documented in the
    pages read.
  - No custom fields declared by default: in Infrahub they are ordinary
    schema attributes — declare them in user YAML.

## phpIPAM (`phpipam`, `PhpIpamAdapter`)

- **Official source**: https://phpipam.net/api/api_documentation/
  (sections 1 General information / 1.4 Response handling, 2 Authentication
  and permissions, 3 Controllers incl. 3.1 sections, subnets, addresses,
  VLAN, 3.6 L2 domains, VRF, devices, tools, prefix, search).
  Note the registry URL https://phpipam.net/api/api_documentation/
  redirects to https://www.phpipam.net/api/ .
- **API version**: no version in URL; features are annotated by release in
  the docs (static token auth 1.4+, several `all/` aliases 1.5, search
  1.6). Adapter declares `>=1.5`.
- **Transport**: REST/JSON, URL structure `api/{app_id}/{controller}/…`;
  `config.options["app_id"]` is required. URL rewriting must be enabled on
  the server. Methods: GET read, POST create, PUT/PATCH update (PATCH is
  an alias of PUT), DELETE delete, OPTIONS discovery.
- **Auth**: token in `phpipam-token` (or `token`) header on every request.
  Dynamic: POST `api/{app_id}/user/` with Basic auth returns
  `{data:{token, expires}}` (6 h default expiry, reset per request);
  GET `user/` checks validity, PATCH resets, DELETE revokes. Static:
  app-code token defined for the app (1.4+, SSL required). Adapter supports
  both: `config.token` = static token (set `auth_scheme=""`), or
  username/password = dynamic token fetched on first use (transport keeps
  sending Basic alongside the token; prefer static).
- **Pagination**: none documented; list endpoints return all objects.
  Global params `links`, `filter_by`, `filter_value`, `filter_match`
  exist and can be passed through list filters.
- **Response envelope**: `{code, success, data}` (+ `message` on failure).
  Create returns 201 with top-level `id` and `data` as a message string —
  adapter reads the object back. Field values are largely strings
  (`"id": "92"`, `"mask": "24"`).
- **Health**: GET `api/{app_id}/user/` (token validity + expiry). No
  documented version endpoint.
- **Entities mapped** (7): site→`sections`, prefix→`subnets`,
  ipaddress→`addresses`, vlan→`vlan`, vlangroup→`l2domains`, vrf→`vrf`,
  device→`devices`. A subnet is split `{subnet, mask}` fields; the adapter
  composes/splits a synthetic `prefix_cidr` around the YAML engine.
  Ref fields (`sectionId`, `vlanId`, `vrfId`, `domainId`) use 0 for "none"
  (dropped on read). VLAN `number`→vid via int transform. Address
  `hostname`→dns_name; `mac`/`owner`/`note`/`tag`/`subnetId` preserved
  read-only via extensions allowlist.
- **Assumptions / docs-insufficient flags**
  - Controller naming is inconsistent in the docs: controller list says
    `vlans`/`vrfs`, detailed call tables say `vlan/`/`vrf/`. Adapter uses
    the detailed tables (`vlan`, `vrf`). Confidence medium — verify live.
  - PATCH/DELETE shapes are inconsistent per controller in the docs:
    sections/subnets/vlan/vrf/devices PATCH the collection URL with `id`
    as a parameter; addresses PATCH `addresses/{id}/`; subnets/addresses
    DELETE by item URL, others DELETE the collection. Adapter reproduces
    the tables (id in JSON body for collection calls); whether the server
    wants the id in body vs query is not stated. Confidence medium.
  - L2-domain parameter table in the docs is a copy-paste of the VLAN table
    (`domainId`/`number` on l2domains); adapter maps only name/description.
  - Devices `description` is spelled `descriptuion` in the docs table;
    adapter maps `description` (assumed typo). Confidence medium.
  - Address `tag` / subnet `state` integer codes are installation-defined
    (tag definitions via `addresses/tags/`); not mapped to canonical status.
  - Custom fields exist per controller (`{controller}/custom_fields/`
    lists definitions) but value column naming is installation-specific;
    none declared by default — declare in user YAML with the real
    `vendor_field`.
  - `ipaddress.address` carries no prefix length (vendor stores host IP +
    `subnetId`); canonical validator accepts the bare host address.

## NIPAP (`nipap`, `NipapAdapter`)

- **Official sources**
  - Project site: https://spritelink.github.io/NIPAP/ (XML-RPC middleware,
    pynipap client, native VRF support).
  - NIPAP Documentation, Release 1.0 (2016-11-30), readthedocs PDF:
    chapters "NIPAP API" (VRF, Prefix, Pool, ASN, the 'spec', authorization
    & accounting), "pynipap", "NIPAP XML-RPC", "Authentication library".
    Key statements: a thin XML-RPC layer wraps the backend `Nipap` class;
    `list_prefix(auth, spec=None)` / `list_vrf(auth, spec=None)` return a
    list of dicts; `add_*`/`edit_*`/`remove_*` exist per object type;
    prefix type can change reservation↔assignment only with no children;
    minimum auth option is `authoritative_source`; nipapd listens on
    port 1337 by default; credentials travel in the XML-RPC URI
    (`xmlrpc_uri` in pynipap).
- **API version**: none documented as a wire version; project had not
  reached 1.0 per its own versioning note, so API change risk is real.
  Adapter declares docs_synthetic with no version range claim.
- **Transport**: XML-RPC over HTTP POST (`text/xml`), stdlib
  `xmlrpc.client` encode/decode through the shared transport (origin
  pinning and error mapping still apply). `config.base_url` is the full
  XML-RPC URI; `config.options["rpc_path"]` appends a path if needed.
  `list_*` calls are idempotent reads; writes are never auto-retried.
- **Auth**: HTTP Basic (config.username/password, attached by transport)
  plus an `auth` struct as first argument of every method:
  `{authoritative_source: "netsot"}` by default
  (`config.options["authoritative_source"]`, extra keys via
  `config.options["auth"]`).
- **Pagination**: none; `list_*` returns everything matching the spec.
  List filters are passed through as spec attributes.
- **Health**: no documented health/version method; health calls
  `list_vrf({})` to prove connectivity+auth and reports the VRF count.
- **Entities mapped** (3): vrf (`list_vrf`/`add_vrf`/`edit_vrf`/
  `remove_vrf`; name, `rt`→rd, description, tags via extensions),
  prefix (`*_prefix`; prefix CIDR, `type`→status read-only enum
  reservation→reserved / assignment→assigned / host→host, `vrf_id` ref,
  description; comment/node/tags/external_key/customer_id via extensions),
  ipaddress (host prefixes: list spec forced `type=host`, create defaults
  `type=host`). Prefix create defaults type to
  `config.options["prefix_type"]` (`assignment`).
- **Assumptions / docs-insufficient flags**
  - Exact spec/attr key sets (`id`, `vrf_id`, `rt`, `comment`, `node`,
    `external_key`, `customer_id`) and `add_*`/`edit_*` return shapes are
    only partly spelled out in the docs read. Adapter accepts a dict, an
    id, or a bare success from writes and reads back by id. Confidence:
    method names/auth shape high, attribute keys medium.
  - XML-RPC fault codes are not enumerated in the docs read; faults are
    mapped by message keywords (auth/permission → AuthError, not found →
    NotFound, else NetsotError with the fault code as vendor_code).
  - Pool and ASN objects exist (`add_pool`, `list_asn`, …) but have no
    canonical entity; not mapped. No custom-field mechanism documented;
    tags/external_key preserved read-only via extensions.
  - Generic search not declared (a search method may exist but was not
    confirmed in the docs read); use list with a spec dict.

# Group B (DDI) vendor research — Infoblox NIOS, Infoblox BloxOne, BlueCat, EfficientIP, Micetro

Access date for all sources: **2026-12-16**. All adapters are
`docs_synthetic` (mock-contract from official docs, read-only by
default, writes need `allow_unverified_writes=True`) except
EfficientIP, which is a docs-insufficient **scaffold**. Nothing here is
live-verified. Uncertain items are marked **[assumption]** /
**[unverified]** — never silently invented.

---

## 1. Infoblox NIOS (WAPI) — `infoblox.nios`, `InfobloxNiosAdapter`

- **Sources**
  - Infoblox, *Deployment Guide — Infoblox REST API* (Feb 2022):
    https://www.infoblox.com/wp-content/uploads/infoblox-deployment-infoblox-rest-api.pdf
    — WAPI URL syntax `wapi/v<major.minor>` (2.12 current then),
    object-reference format, POST/GET/PUT/DELETE verbs, extattrs,
    DHCP ranges/fixed addresses, VLAN management chapter.
  - WAPI reference proper is served by each Grid at
    `https://<grid>/wapidoc` (per the deployment guide) — **not public
    web docs**; per-object field lists below are the long-stable WAPI
    names and must be re-checked against the target Grid's wapidoc
    before live use. **[docs-insufficient: public field reference]**
- **Version**: WAPI 2.12 default, `config.options["wapi_version"]` to change.
- **Transport**: REST/JSON over HTTPS, hand-coded `VendorAdapter`
  (WAPI is not collection-shaped: identity is the opaque `_ref`).
- **Auth**: HTTP Basic (`config.username`/`password`,
  `config.auth_scheme=""`). WAPI session-cookie auth exists, not implemented.
- **Pagination**: `_paging=1&_max_results=N` → `{result, next_page_id}`,
  follow `_page_id`; `_return_fields+` adds fields beyond defaults.
- **Update semantics**: PUT to the `_ref` with supplied fields only =
  **merge**, declared as such. Create/modify return the (possibly new)
  `_ref` string → read-after-write GET.
- **Entities**: `prefix`=network, `vrf`=networkview,
  `ipaddress`=ipv4address (**read-only** WAPI object),
  `dnszone`=zone_auth, `dnsrecord`=record:a (**A records only**,
  `record_type="A"` is the object-type constant), `iprange`=range,
  `dhcpreservation`=fixedaddress.
- **Custom fields**: `extattrs` `{name: {value: ...}}` exposed via
  extensions by default; YAML custom fields
  (`vendor_field: extattrs.<Name>.value`) write them. PUT extattrs
  replaces the whole EA set, so update fetch-then-merges siblings.
- **Cuts**: dhcpscope (range exposed as iprange instead), vlan (WAPI
  vlan object fields **[unverified]** from public docs), IPv6 object
  variants (ipv6network/ipv6fixedaddress/…), record types other than A,
  host records, next-available functions, bulk.
- **Assumptions**: `_return_fields+` field lists per object (invalid
  field = WAPI error live); search uses `comment~:=` operator;
  `zone` on record:a is the zone FQDN string.

## 2. Infoblox BloxOne DDI / Universal DDI — `infoblox.bloxone`, `InfobloxBloxOneAdapter`

- **Sources**
  - *BloxOne DDI API Guide* (Infoblox Confluence), sections API Keys /
    Base URL / Example Curl commands:
    https://infoblox-docs.atlassian.net/wiki/spaces/BloxOneDDI/pages/186745633/BloxOne+DDI+API+Guide
    — base `https://csp.infoblox.com`, `Authorization: Token <api-key>`,
    `api/ddi/v1/<app>/<object>`, confirmed examples `ipam/subnet`,
    `dhcp/fixed_address`, `_inherit=full`, Swagger at
    https://csp.infoblox.com/apidoc .
  - DnsData Swagger (official, crawled): https://csp.infoblox.com/apidoc/docs/DnsData
    — `dns/record` CRUD (GET/POST collection, GET/PATCH/DELETE item),
    `_limit`/`_offset`/`_filter`/`_page_token`/`_order_by` params,
    `{result}`/`{results}` envelopes, record fields
    `absolute_name_spec`, `type`, `rdata` (A/AAAA `rdata.address`),
    `ttl`, `zone`, `comment`; create needs `name_in_zone`+`zone` or
    `absolute_name_spec`+`view`.
- **Version**: Universal DDI `api/ddi/v1`.
- **Transport**: REST collections (`RestCollectionAdapter` + paging override).
- **Auth**: `Authorization: Token <CSP API key>`
  (`config.token`, `config.auth_scheme="Token"`).
- **Pagination**: `_limit`/`_offset` until short page (envelope has no
  total); `_page_token` exists but is not used.
- **Entities**: `prefix`=ipam/subnet, `vrf`=ipam/address_space
  **[assumption: collection name]**, `ipaddress`=ipam/address
  **[assumption]**, `iprange`=ipam/range **[assumption]**,
  `dhcpreservation`=dhcp/fixed_address (confirmed path; field names
  `address`/`match_type`/`match_value` **[assumption]**),
  `dnszone`=dns/auth_zone (path seen in DnsData import_keyset;
  fields `fqdn`/`view` **[assumption]**), `dnsrecord`=dns/record
  (Swagger-confirmed).
- **Assumptions**: Ipamsvc Swagger was not separately crawled, so
  ipam/* field names follow the confirmed subnet/fixed_address naming;
  subnet `address`+`cidr` split fields are joined/split around the
  YAML engine; `space` is the IP-space id (mapped to canonical vrf
  ref); fixed-address create defaults `match_type="MAC_ADDRESS"`;
  tags dict PATCH merge-vs-replace unverified → declared
  `replace_dict` (fetch-then-merge, safe side).
- **Cuts**: dhcpscope (a BloxOne subnet *is* the DHCP scope; range is
  iprange), vlan **[unverified]**, address_block, dhcp/lease,
  dnsrecord value for non-A/AAAA types (type-specific rdata needs
  `raw_request`), inheritance (`_inherit`) not requested.

## 3. BlueCat Address Manager — `bluecat.address_manager`, `BlueCatAdapter`

- **Sources**
  - *Address Manager RESTful v2 API Guide* 25.1.0 (BlueCat docs
    portal), Filter page:
    https://docs.bluecatnetworks.com/r/Address-Manager-RESTful-v2-API-Guide/Filter/25.1.0
    — `filter=field:eq('value')` grammar. **The full v2 guide is only
    partly public** (per-appliance `openapi.json` is the complete
    reference). **[docs-insufficient: public field reference]**
  - BlueCat community + `bluecat-libraries` (BlueCat's Python client,
    BAM 9.5/9.6/25.1) confirming: `https://<bam>/api/v2/<collection>`
    global collections (configurations, blocks, networks, addresses,
    views, zones, resourceRecords), subcollections for create
    (blocks/{id}/networks, networks/{id}/addresses|ranges,
    zones/{id}/resourceRecords), `{data: [...]}` envelopes, session
    model POST `api/v2/sessions` {username, password} →
    `{apiToken, basicAuthenticationCredentials}`, Bearer/Basic auth,
    address `state` values (STATIC, DHCP_RESERVED, …), network
    `range` CIDR string, zone/record `absoluteName`, record `type`
    HostRecord with embedded `addresses`.
- **Version**: BAM RESTful v2 (9.5/9.6/25.1 shape).
- **Transport**: REST collections (`RestCollectionAdapter` + session
  auth + paging/create overrides).
- **Auth** (pick one): Bearer apiToken (`config.token`,
  `auth_scheme="Bearer"`); Basic user:apiToken
  (`config.username` + `config.password`=apiToken); or
  `options={"session_login": True}` + real username/password —
  exchanges them at POST `api/v2/sessions`, caches Bearer apiToken,
  and clears `config.password` in memory (transport Basic would
  otherwise override the Bearer header — verified against httpx).
- **Pagination**: `offset`/`limit` params, `{data, count}` envelope
  **[assumption: param names/count field]**.
- **Update**: PATCH **[assumption]** (v2 partial update).
- **Entities**: `prefix`=networks, `ipaddress`=addresses,
  `dhcpreservation`=addresses filtered `state:eq('DHCP_RESERVED')`,
  `iprange`=ranges (vendor `range` "start-end" string split/joined
  around the engine), `dnszone`=zones, `dnsrecord`=resourceRecords
  (**create cut**: vendor type/addresses/rdata payload not derivable
  from canonical model; read/update/delete supported).
- **Create parents**: BAM hierarchy parents are explicit config
  `options["parent_ids"][entity]`; without one, create refuses loudly.
  Create type/state defaults (`IP4Network`, `IPv4Address`/`STATIC`,
  `DHCP_RESERVED`, `DHCP4Range`) are **[assumption]** from v2 examples.
- **Cuts**: vrf (BAM configuration ≠ VRF), vlan **[unverified]**,
  dhcpscope (range is iprange), description (no verified v2 field),
  userDefinedFields write (read via extensions only; UDF wire shape
  **[unverified]**), deployment roles, next-available allocation.

## 4. EfficientIP SOLIDserver — `efficientip.solidserver`, `EfficientIpAdapter` (**SCAFFOLD**)

- **Sources** (official, public):
  - *Getting Started with SOLIDserver REST APIs*:
    https://efficientip.com/blog/getting-started-with-solidserver-rest-apis/
    — REST/JSON, Swagger API package, `<module>/<object>/<action>`
    format; **"download the API package from the EfficientIP website
    by logging in and clicking on Documentation and Downloads"**.
  - *Python Library for SOLIDserver* / *Ruby for SOLIDserver DDI*
    (efficientip.com) — TLS + HTTP Basic auth, legacy method names
    (e.g. `ip_site_list`), SOLIDserver 7.2+ OpenAPI endpoint,
    `where`-clause list filtering, fields like `address_hostaddr`.
  - SOLIDserverRest library docs defer method details to "the
    specific document".
- **Docs-insufficient / paywall flag**: **YES — login-gated.** Entity
  field schemas, edit/delete action names, and pagination parameters
  are not verifiable from public official docs. Per Plan v2.2 the
  adapter is a `ScaffoldAdapter`: registered, honest capabilities
  (no read/write, no operations, tier `none`), every operation
  refuses with the reason. No endpoints were fabricated.
- **Unblock**: operator supplies the API package/OpenAPI definition
  from their SOLIDserver or support-portal access; then implement
  prefix/ipaddress/dnszone/dnsrecord/dhcpscope/dhcpreservation/
  vlan/vrf against that schema. Note: `registry.py` manifest still
  lists this adapter as implemented/docs_synthetic — parent must
  update it to scaffold/none (shared file, not edited here).

## 5. Men&Mice Micetro — `micetro`, `MicetroAdapter`

- **Sources**
  - *JSON-RPC API for Micetro*, Micetro 11.0 docs (25.1 same shape):
    https://docs.menandmice.com/en/11.0/guides/user-manual/json_rpc/
    — JSON-RPC 2.0 envelope `{jsonrpc, method, params}` →
    `{jsonrpc, result}`; `Login(server, username, password)` returns
    a session id usable in place of credentials; `GetDNSZones`
    (filter/offset/limit/sortBy/sortOrder, `totalResults`);
    `GetDNSZone(dnsZoneRef)` → `{dnsZone: {ref, name, dnsViewRef,
    type, authority, customProperties, …}}`;
    `AddDNSRecord(dnsRecord={name, type, data, dnsZoneRef})`;
    `GetDNSRecord(dnsRecordRef)`; universal `SetProperties(ref,
    properties)` modify + `RemoveObject(ref)` delete; resource ref
    format `<resource>/<ID>`. Full operation list at
    https://api.menandmice.com (index crawled; per-version operation
    pages not crawled).
  - Micetro REST API docs (context only; this adapter is JSON-RPC per
    plan): https://docs.menandmice.com/en/11.1/guides/user-manual/rest_api/
- **Version**: Micetro 11.0/25.1 JSON-RPC.
- **Transport**: JSON-RPC 2.0 over HTTPS POST, hand-coded
  `VendorAdapter`. Endpoint path `options["jsonrpc_path"]` default
  `mmws/api/jsonrpc` **[assumption: docs name the mmWS endpoint as
  `<web-server-path>/mmws` but do not print the JSON-RPC path]**.
- **Auth**: `Login` with `config.username`/`password`
  (+ `options["central_server"]` if Central is not co-located), or
  `config.token` = existing session id. Session id passed as
  `params.session` on later calls **[assumption: official
  mmJSONClient "automatically handles" it; wire placement not
  printed]**. JSON-RPC error objects map to typed errors (auth-like
  messages → `AuthError`); HTTP 401 → `AuthError` via transport.
- **Pagination**: offset/limit + `totalResults`.
- **Entities**: `dnszone` (get/list/search/update/delete; **create
  cut** — AddDNSZone **[unverified]**), `dnsrecord` (full CRUD;
  list method `GetDNSRecords` **[assumption by analogy]** with
  GetDNSZones; result list key names handled defensively).
- **Cuts**: prefix/ipaddress/dhcpscope/dhcpreservation/vlan/vrf —
  range/IPAM/DHCP JSON-RPC method names were not verified from
  official docs, so they are cut rather than invented, even though
  the product supports them (REST resources ranges/dhcpScopes/…
  exist). Unblock via api.menandmice.com per-version operation list
  or the appliance's own API docs.

# Group C — CMDB / enterprise adapters: research record

Plan v2.2. All six adapters are **docs_synthetic** (mock-contract fixtures
shaped from the official documentation below; **not live-verified**).
Writes are read-only by default and need `config.allow_unverified_writes=True`.
Normalization is YAML-engine only; transport/auth/pagination/operations are
hand-coded per vendor. Accessed **2026-12-16** for every source below.

Common honesty rules applied: nothing below marked *assumption* was
confirmed in the cited official page; where official docs were insufficient
the adapter refuses the operation instead of fabricating it. No credentials,
no LAN access, no live calls were used.

---

## 1. ServiceNow CMDB — `servicenow.cmdb_ire`
`src/netsot/adapters/servicenow.py` · implemented · consistency
**bounded_eventual** · profiles: cmdb

Sources (official ServiceNow domains):
- https://www.servicenow.com/docs/r/xanadu/it-asset-management/software-asset-management/payload-vmware.html
  — IRE REST endpoint `POST /api/now/identifyreconcile/queryEnhanced?sysparm_data_source=ServiceNow`,
  payload `{items:[{className, values}]}` (Xanadu).
- https://www.servicenow.com/community/blogs/blogarticleprintpage/blog-id/blog/article-id/7689
  — IRE via REST: one Create-or-Update-CI POST, data source must be a valid
  `cmdb_ci.discovery_source` choice, response indicates INSERT vs UPDATE,
  payload items/relations shape.
- https://support.servicenow.com/kb?id=kb_article_view&sysparm_article=KB2979978
  — `/now/identifyreconcile` modifies CMDB records; ACLs are at API level,
  IRE bypasses table ACLs (Xanadu+). *Partially paywalled*: "more content
  available only to authenticated users" — flagged.
- https://support.servicenow.com/kb?id=kb_article_view&sysparm_article=KB0727636
  — Table API pagination: `sysparm_limit` (default 10000), `sysparm_offset`,
  `ORDERBY` in `sysparm_query`.
- https://www.servicenow.com/community/developer-forum/using-rest-api-with-servicenow/m-p/1648727
  — Table API `GET /api/now/v1/table/{table}`, Link header pagination.

Transport/auth: HTTPS REST. Basic (username/password) or OAuth Bearer token.
Pagination: offset via `sysparm_limit`/`sysparm_offset`; total from
`X-Total-Count` header when present.
Entities: configurationitem (`cmdb_ci`), device (`cmdb_ci_hardware`),
ipaddress (`cmdb_ci_ip_address`), site (`cmn_location`, read-only — not a
CI class).
Writes: **IRE only** — `POST api/now/identifyreconcile?sysparm_data_source=<options.data_source>`
with `{items:[{className, values}]}`. Table API is never used for CI
create/update. No default data source is invented; missing
`options["data_source"]` refuses the write. After IRE accepts, the adapter
polls Table API get (bounded attempts/interval via options) — hence
bounded_eventual. Delete refused (no IRE delete; Table DELETE would bypass
identification/reconciliation governance).
Custom fields: default mapping declares example `u_owner`/`u_environment`
(ServiceNow `u_*` convention) — replace via user YAML.
Assumptions: exact IRE success-response field names (`result.items[].sysId`,
`operation`, `errors`) vary by release; parser accepts `sysId`/`sys_id` and
list/dict envelopes, and returns the input entity with an
`servicenow.ire_operation` extension if no id is recognised. Dependent CI
classes (e.g. `cmdb_ci_ip_address`) may need `relations`/`depends_on` in the
payload per identification rules — not generated by this adapter; IRE will
reject with a dependency error, surfaced as ValidationError. Update relies
on identification attributes in the patch (IRE does not key on sys_id).
Version: docs reference Xanadu-era behaviour; no version range claimed.

## 2. Device42 — `device42`
`src/netsot/adapters/device42.py` · implemented · consistency unknown ·
profiles: core, dcim, cmdb

Sources (official):
- https://docs.device42.com/getstarted/using-device42/tutorials/tutorial-loading-data-using-the-api/
  — appliance HTTPS base, Basic auth (`-u user:pass`), `POST /api/1.0/buildings/`
  form parameters (`name` required, `address` optional), object-category
  endpoints (e.g. `/api/1.0/rooms/` GET), self-signed cert note, API
  reference hosted at api.device42.com.
- https://docs.device42.com/auto-discovery/using-apis-for-custom-auto-discovery/
  — REST APIs load devices/IPs (sample scripts).
- https://www.device42.com/blog/?p=3741 — API GET limit (max/default 1000);
  use `total_count` + `offset` to fetch all records (v9.6.0 note).
- https://www.device42.com/blog/?p=1369 — `GET /api/1.0/ips/subnet_id/<id>/`
  retrieval API exists.

Transport/auth: HTTPS REST `api/1.0/…`; Basic, or Bearer token
(*assumption*: token auth seen only in third-party summaries of
api.device42.com).
Pagination: `limit`/`offset`, `total_count` in envelope (*assumption* for
exact envelope keys — adapter takes the first list-valued member, so
`Devices`/`Buildings`/… key names do not matter).
Entities: device + configurationitem (`api/1.0/devices/`), site
(`api/1.0/buildings/`), ipaddress (`api/1.0/ips/`), prefix
(`api/1.0/subnets/` — endpoint name *assumption*).
Writes: form-encoded POST add-or-edit to the collection (update includes
`id`); write response `{"msg":[..., id, ...], "code":0}` (*assumption*
from vendor sample scripts). Get-by-id path `…/id/<id>/` (*assumption* from
Device42's own PowerShell samples repo, not the docs site). Delete =
DELETE item path (*assumption*).
Insufficient/paywall flag: the full API reference at api.device42.com was
not crawlable page-by-page in this pass; per-resource field lists beyond
the tutorial are assumptions to verify against a live appliance.

## 3. BMC Helix CMDB — `bmc.helix_cmdb`
`src/netsot/adapters/bmc_helix.py` · **experimental** · consistency unknown ·
profiles: cmdb

Sources (official):
- https://docs.bmc.com/xwiki/bin/view/Service-Management/IT-Service-Management/BMC-CMDB/ac2002/Developing/Using-BMC-CMDB-functions-in-an-external-application-with-the-REST-API/Endpoints-in-the-REST-API/
  — instance endpoints `/{datasetId}/{namespace}/{className}` and
  `…/{instanceId}`; list params `offset` (default "0"), `limit` (default
  "500"), `qualification`, `attributes`, `sort`, `num_matches`; instance
  object `{instance_id, class_name_key{name,namespace}, dataset_id,
  attributes{}}`; list envelope `{instances:[…], num_matches}`; create
  returns `{instance_ids:[…]}`; update/delete on instance path.
- https://docs.bmc.com/xwiki/bin/view/Helix-Common-Services/iPaaS/BMC-Helix-Integration-Service/INTS/Setting-up-Proactive-Service-Resolution-to-enable-automatic-incident-management/Mapping-complex-queries-to-a-class/
  — CMDB REST base prefix `/cmdb/v1.0/…`, namespace `BMC.CORE`, class
  `BMC_SoftwareServer` example.
- https://docs.helixops.ai/bin/Service-Management/IT-Service-Management/BMC-CMDB/ac2002/Getting-started/Key-concepts/Datasets-to-partition-data/
  — datasets partition data; production dataset `BMC.ASSET`, sandbox
  `BMC.ASSET.SANDBOX`, discovery datasets; reconcile into production.
- https://docs.helixops.ai/bin/Service-Management/IT-Service-Management/BMC-Helix-CMDB/ac263/Managing-the-common-data-model/Common-Data-Model-concepts/
  — CDM namespace+class model (`BMC.CORE:BMC_ComputerSystem`).

Transport/auth: HTTPS REST, base `api/cmdb/v1.0/instances/{dataset}/{namespace}/{class}`.
Auth header **not confirmed** in crawled official pages: adapter sends an
operator-supplied JWT as `Authorization: AR-JWT <token>` (*assumption*,
widely used for Helix/AR REST in third-party sources) and does **not**
invent a login/logout flow. This is the main reason for experimental state.
Pagination: `offset`/`limit` + `num_matches=true`.
Entities: configurationitem (`BMC_BaseElement`, or `ci_class`), device
(`BMC_ComputerSystem`), site (`BMC_PhysicalLocation`), ipaddress
(`BMC_IPEndpoint`) — class choices beyond `BMC_ComputerSystem` are
*assumptions*. CDM attribute names (`Name`, `SerialNumber`, `AssetID`,
`Address`, …) are *assumptions* per class.
Writes: POST create / PATCH update / DELETE on instance endpoints, body
`{instances:[{class_name_key, dataset_id, attributes}]}`. Dataset from
`options["dataset"]` (default `BMC.ASSET`, the documented production
dataset — operators should write to a sandbox/discovery dataset and
reconcile). Version: ac2002 docs; no product version range claimed.

## 4. SolarWinds Orion — `solarwinds.swis`
`src/netsot/adapters/solarwinds.py` · **experimental** · consistency
unknown · profiles: core

Sources (official):
- https://solarwinds.github.io/OrionSDK/docs/about-swis/ — SWIS data-access
  layer, SWQL language; query interface is read-only; Invoke interface for
  entity verbs; generic CRUD interface on SWIS Uris (Create returns Uri;
  Read/Update/Delete take Uris); same credentials as Orion website.
- Registry docs_url https://github.com/solarwinds/OrionSDK (SDK + wiki).

Transport/auth: HTTPS to the SWIS port — part of `config.base_url`, never
hardcoded (17778 pre-2023.1; 17774 on Orion Platform 2023.1+ per
third-party notes, flagged). Basic auth with Orion account.
REST shape `SolarWinds/InformationService/v3/Json/{Query,Create/<type>,
Invoke/<type>/<verb>,<swis-uri>}`, POST Query body
`{query, parameters}` → `{results:[…]}`, Invoke body is a JSON array —
from the SDK wiki as referenced by SolarWinds community posts
(*assumption* grade; wiki pages themselves were not crawled).
Pagination: SWQL `ORDER BY … WITH ROWS a TO b WITH TOTALROWS` (1-based
windows; `TotalRows` read from rows when present).
Reads are POST Query with `idempotent=True` (transport may retry); writes
never auto-retried. SWQL text is built only from fixed allowlisted
entity/field tables; values are bound `@parameters`.
Entities: device + configurationitem (`Orion.Nodes`), ipaddress
(read-only projection of node `IPAddress`). No site entity (no base-schema
site concept). Node create needs monitoring properties beyond the
canonical model (`EngineID`, `ObjectSubType`, pollers) via
`options["node_create_defaults"]` — nothing invented. `Status` is the
numeric Orion status code, surfaced as string.
Insufficient flag: per-entity verb catalogues and required create
properties are installation/module dependent; `invoke()` is exposed
write-gated for operator-chosen verbs.

## 5. ManageEngine OpUtils — `manageengine.oputils`
`src/netsot/adapters/oputils.py` · **experimental** · consistency unknown ·
profiles: core

Sources (official):
- https://www.manageengine.com/products/oputils/help/oputils-api.html —
  API key mandatory per user, REST access must be enabled (TFA note);
  JSON output; GET/POST/PUT/DELETE semantics; IPAM
  `getAllSubnetSummary`/`getAllAddresses` with `rows`/`page` pagination and
  `{total, records, page, rows:[…], status}` envelopes (field names incl.
  `subnetid`, `subnet-address-cidr`, `resource-id`, `ip-address`,
  `status`, `reserved-status`); `addSubnet` POST; `updateIPState` POST
  (`markAs=Reserved/UnReserved/Available/Transient/Used`, `IPADDRESS`);
  `updateIPDetails`; SPM `getAllSwitchesSummary` (rows with `switch-id`,
  `system-name`, `switch-name`, `ip-address`, `switch-type`),
  `getSwitchSummary?switchIP=`, `addSwitch` POST (`switchIP`, `addType`,
  `credentialNames`, `arpDetails`, `sysDetails`, `snmpPingSweepEnable`).
- https://www.manageengine.com/products/oputils/read-me.html — OpUtils
  12.9: apiKey in request parameter deprecated, migrate to apiKey request
  header.

Transport/auth: HTTPS REST (default port 8060/8061 per docs; part of
base_url). `apiKey` **header** by default (keeps secret out of URLs);
`options["api_key_in_query"]=True` for older builds.
Pagination: `rows`/`page`; total from `records`.
Entities: prefix (subnets), ipaddress (IPAM addresses), device +
configurationitem (SPM switches). No site entity (IPAM groups ≠ sites).
Writes only via documented actions: `addSubnet` (prefix create),
`addSwitch` (device/CI create; needs `options["credential_names"]`),
`updateIPState` (ipaddress status update). All other create/update/delete
combinations refuse. Get-by-id is not documented for these collections, so
`get()` scans list pages and matches the id field (bounded, honest).
Version: API help current at access; 12.9 readme for the auth deprecation.

## 6. Lansweeper — `lansweeper`
`src/netsot/adapters/lansweeper.py` · **experimental, read-only** ·
consistency unknown · profiles: core, cmdb

Sources (official):
- https://developer.lansweeper.com/docs/data-api/get-started/quickstart —
  PAT vs OAuth; endpoint `https://api.lansweeper.com/api/v2/graphql`;
  PAT header `Authorization: Token <pat>`; OAuth `Authorization: Bearer`.
- https://developer.lansweeper.com/docs/data-api/guides/getting-data —
  `authorizedSites { sites { id name } }`; path-building field selection
  (max 30 paths, e.g. `assetBasicInfo.name`); `site(id:).assetResources(
  assetPagination:{limit, page:FIRST}, fields:[…]) { total pagination{
  limit current next page } items }`; item shape `{key, assetBasicInfo{…},
  url}`; cursor pagination via `pagination.next` + `page: NEXT`.
- https://docs.lansweeper.com/docs/get-started-with-the-lansweeper-api —
  Data API overview, limits (150 req/min, 30 fields, 4 MB page).

Transport/auth: GraphQL POST `api/v2/graphql` on
`https://api.lansweeper.com`; PAT `Token` scheme default, OAuth `Bearer`
via `config.auth_scheme`. Reads marked idempotent.
Pagination: cursor (`FIRST`/`NEXT`); the pagination **input field name**
for the cursor is sent as `cursor:` (*assumption* — guide documents the
response cursor and NEXT page, not the input argument name in the crawled
text).
Entities: device + configurationitem + ipaddress projections of
assetResources (`assetBasicInfo.*`), site = authorizedSites.
`options["site_id"]` required for assets (no silent first-site pick).
Writes: **refused** — asset mutation shapes were not confirmed in the
crawled official pages, so the adapter is read-only rather than
fabricating GraphQL mutations. `get()` scans asset pages matching `key`
(no documented get-by-key query in crawled pages).

---

## Verification status

- Tests: `tests/test_group_c.py` (MockTransport; synthetic fixtures).
- Live verification: **none** for any Group C vendor. Tier stays
  docs_synthetic until recorded/live evidence exists per vendor+operation.
- Paywall/insufficient flags: ServiceNow support KB partial paywall;
  Device42 full API reference not crawlable page-by-page; BMC auth scheme
  unconfirmed in official pages; SolarWinds REST shapes via SDK-wiki
  references in community posts; Lansweeper cursor input name + mutations
  unconfirmed.

# Group D — long-tail / DCIM / IPAM / CMDB / read-only adapters: research record

Plan v2.2. Accessed **2026-12-16** for every source below. All adapters are
**docs_synthetic** (mock-contract fixtures shaped from the official
documentation below; **not live-verified**) except the single PeeringDB live
read recorded in §10, and openDCIM, which is an honest **scaffold**
(tier `none`). Writes are read-only by default and need
`config.allow_unverified_writes=True`; SuzieQ, Netdisco and PeeringDB are
read-only unconditionally. Normalization is YAML-engine only
(`ENTITY_PATHS` + `DEFAULT_MAPPING` per class); transport/auth/pagination/
operations are hand-coded per vendor. No credentials and no LAN access were
used; the only live request in this group is the one anonymous PeeringDB GET
in §10.

Common honesty rules: anything marked *assumption* was not confirmed in the
cited official page; where official docs were insufficient the adapter
refuses the operation or is scaffolded instead of fabricating it.

| Vendor | Registry id | State | Tier | Entities declared |
|---|---|---|---|---|
| Ralph | `ralph` | implemented | docs_synthetic | device, devicetype, virtualmachine |
| openDCIM | `opendcim` | **scaffold** | none | — |
| TeemIP | `teemip` | experimental | docs_synthetic | prefix, ipaddress, tenant |
| GestióIP | `gestioip` | experimental | docs_synthetic | prefix, ipaddress, vlan |
| OpenText UCMDB | `opentext.ucmdb` | experimental | docs_synthetic | configurationitem |
| Jira Assets | `jira.assets` | implemented | docs_synthetic | configurationitem |
| netTerrain | `netterrain` | experimental | docs_synthetic | device, manufacturer |
| SuzieQ | `suzieq` | read-only | docs_synthetic | device |
| Netdisco | `netdisco` | read-only | docs_synthetic | device |
| PeeringDB | `peeringdb` | read-only | docs_synthetic; **list/get live** | provider, site, tenant |

Note: the registry currently lists openDCIM as implemented; the adapter is a
scaffold for the reasons in §2. The registry is a shared file owned by
another group, so this mismatch is recorded here for the parent to reconcile
rather than edited from Group D.

---

## 1. Ralph — `ralph`
`src/netsot/adapters/ralph.py` · implemented · profiles: core, dcim

Sources (official):
- https://ralph-ng.readthedocs.io/en/stable/user/custom_fields/ — REST API
  under `/api/`; `/api/data-center-assets/?customfield__...` filtering,
  `/api/assetmodels/{id}/customfields/`; custom fields attached read-only as
  a key-value dict.
- Ralph quickstart (same site) — data-center assets, racks/server rooms;
  required model plus barcode or serial number plus service environment.
- Ralph dashboards page (same site) — `/api/graph/`, `/api/graph/{id}/`
  read-only graph endpoints (not declared: no canonical entity).

Version: Ralph 3 (`/api/`), docs "stable" as accessed.
Transport: HTTPS REST (Django REST Framework). Auth:
`Authorization: Token <token>` (`config.token`, transport default scheme).
Pagination: DRF `count`/`next`/`results` (offset continuation).
Entities: `device` = `api/data-center-assets/`,
`devicetype` = `api/assetmodels/`, `virtualmachine` = `api/virtual-servers/`;
item URLs carry a trailing slash. Update is PATCH.
Mapping: `hostname→name`, `sn→serial`, `barcode→asset_tag`,
`status→status`, `model→device_type` ref (read-only),
`rack→rack` ref (read-only); devicetype `name→model`; VM `hostname→name`,
`hypervisor→cluster` ref (read-only).

*Assumptions / insufficient:* the public docs do not spell out the full
serializer; `sn`/`barcode`/`rack` field names and the virtual-servers
endpoint shape are corroborated only by non-official examples
(`hostname`, `hypervisor:{url:.../api/data-center-assets/3/}`,
`status:"in use"`, nested `results[].model.category.name`). Only the three
endpoints above are declared; racks, sites and IPs are **not** declared
because their routes/fields were not evidenced in official docs.

## 2. openDCIM — `opendcim` (SCAFFOLD)
`src/netsot/adapters/opendcim.py` · scaffold · tier none · profiles: dcim

Sources (official):
- https://github.com/opendcim/openDCIM/wiki/API — API added in 4.0.1; from
  20.02 the authoritative specification is the per-instance Swagger at
  `$url/api/docs/`; JSON always; **no pagination**; envelope
  `{error, errorcode, <resultsetname>:[{data}]}` with the result-set name
  varying by route; POST routes modify existing records (only supplied
  properties update); auth via Apache credentials, or LDAP mode (4.2+) with
  case-sensitive `UserID` + `APIKey` headers, minimum Global Read Access;
  base `https://myurl/api/v1`; example list route `/api/v1/device`.
- https://demo.opendcim.org/api/docs/ — returned **401** on 2026-12-16
  (not retried).

Version: API v1 since openDCIM 4.0.
Transport/auth/pagination: as above (known, recorded in the scaffold notes).
Entities: **none declared**.

*Insufficient-docs flag (reason for scaffold):* beyond the single `/device`
example, routes, JSON field names and create/delete verbs exist only in the
per-instance Swagger, which was not publicly readable. Implementing
cabinet/datacenter/device CRUD would fabricate capabilities, so every
operation refuses with `NotSupported` and capabilities report no operations.
Unblock: capture the Swagger/OpenAPI document from a real instance
(recorded tier) and implement against it.

## 3. TeemIP — `teemip`
`src/netsot/adapters/teemip.py` · experimental · profiles: core, ddi

Sources (official):
- https://www.teemip.com/ — documented REST API covering subnets, IPs, DNS,
  equipment, organisations; token auth; JSON/XML. TeemIP is built on iTop.
- https://www.itophub.io/wiki/page?id=3_2_0%3Aadvancedtopics%3Arest_json —
  authoritative transport: POST `<root>/webservices/rest.php?version=1.3`,
  form params `auth_user`/`auth_pwd` or `auth_token` plus `json_data`;
  operations `core/get|core/create|core/update|core/delete`; response
  `{objects:{"Class::key":{key, fields:{...}}}, code, message}`,
  `objects: null` when empty; `core/get` key = id, OQL string or criteria
  dict, `output_fields`, pagination `limit` (0 = no limit) + `page` (≥1)
  since 2.6.1; create/update take `fields` + `comment`; delete takes `key`
  + `simulate:false`; single-object writes; `REST Services User` profile
  required. HTTP Basic also supported; POST+HTTPS recommended.
- TeemIP datamodel pages (teemip.com wiki) — IP address object: Organization
  mandatory, Status ∈ {allocated, released, reserved, unassigned}, Short
  Name, DNS Domain, FQDN, Subnet/Range FKs, Address mandatory; classes
  `IPv4Subnet`, `IPv4Address`; VLAN/VRF attachment mentioned.

Version: iTop REST API 1.3 (pinned in every request).
Transport: form POST, JSON payload in `json_data`. Auth: `auth_token`
(`config.token`, set `auth_scheme=""`) or `auth_user`/`auth_pwd`
(`config.username`/`password`; transport also sends HTTP Basic, which iTop
accepts). Pagination: `limit`/`page` loop until a short page.
Entities: `prefix` = `IPv4Subnet`, `ipaddress` = `IPv4Address`,
`tenant` = `Organization` (`ENTITY_PATHS` values are iTop class names, not
URL paths). Prefix CIDR is derived from `ip`+`mask` (dotted netmask or
prefix length) and written back as `ip` + dotted `mask`; IP write strips any
CIDR suffix. Body `code != 0` raises a typed error.

*Assumptions / insufficient:* TeemIP attribute **codes** (`ip`, `mask`,
`status`, `org_id`, `fqdn`, `name`) follow iTop naming conventions and the
datamodel property names, but were not confirmed against a TeemIP
datamodel export — hence experimental. DNS zone/record, VLAN and VRF
entities are not declared (class/attribute codes unverified).

## 4. GestióIP — `gestioip`
`src/netsot/adapters/gestioip.py` · experimental · profiles: core

Sources (official):
- http://www.gestioip.net/docu/GestioIP_3.5_API_Guide.pdf — API Guide for
  GestióIP 3.5 (guide v29, ©2021): endpoint `gestioip/api/api.cgi`,
  `request_type` + required `client_name` (e.g. `DEFAULT`), form parameters,
  HTTP Basic (`curl -u`), XML default / JSON with `output_type=json`,
  `no_csv=yes` for structured lists, `limit` (1–9999) + `page` (0–9999,
  only with limit) on listHosts/listNetworks. Hosts/networks/VLANs CRUD;
  read-network JSON example
  `{readNetworkResult:{error:"",Network:{descr,IP,BM,site,cat,...}}}`;
  host fields `id,IP,hostname,descr,site,cat,...`; create params use
  `new_*` names (`new_hostname` required for hosts, `new_BM` for networks,
  `new_number` 1–4095 + `new_name` for VLANs); write responses echo `new_*`
  fields; update/delete hosts and networks by IP, VLANs by `vlan_id`;
  `version` request type.
- https://www.gestioip.net/api.html — the API is a commercial feature, not
  in the standard package.

Version: GestióIP 3.5 API guide.
Transport: form POST to `gestioip/api/api.cgi`, JSON output requested.
Auth: HTTP Basic (`config.username`/`password`, `auth_scheme=""`).
`client_name` from `config.options["client_name"]` (default `DEFAULT`).
Pagination: `limit`/`page` (0-based) for hosts/networks.
Entities: `prefix` (networks), `ipaddress` (hosts), `vlan`.
Identifier semantics: hosts and networks are addressed by **IP** upstream,
so `external_id` is the IP / network address (numeric `id` rides in
extensions); `get("prefix", "192.168.22.0/25")` sends `ip` + `BM`. VLAN
identity is `vlan_id`. Prefix CIDR derived from `IP`+`BM`; `hostname`
maps to canonical `dns_name` (closest canonical field).

*Assumptions / insufficient:* full list envelopes
(`{listNetworksResult:{NetworkList:{Network:[...]}}}`) are inferred from
the guide's read/create examples; a single-item list may arrive as a dict
instead of a list (handled). `listVlans` is documented only as CSV rows
(`id,number,name,comment,...`) with no `no_csv`/pagination — CSV rows are
parsed defensively and list completeness is reported UNKNOWN. Hence
experimental.

## 5. OpenText UCMDB — `opentext.ucmdb`
`src/netsot/adapters/ucmdb.py` · experimental · profiles: cmdb

Sources (official):
- https://docs.microfocus.com/UCMDB/2020.11/ucmdb-docs/docs/eng/APIs/UCMDB_RestAPI/index.html
  and https://docs.microfocus.com/doc/205/26.3/restapi — REST API base
  `/rest-api` (classic) or `/ucmdb-server/rest-api` (containerized);
  `POST /authenticate` returns a JWT, then `Authorization: Bearer <token>`;
  Access to SDK permission (granular REST read/create-update/delete in
  newer docs); `GET/PUT/DELETE /dataModel/ci/{id}` (PUT updates only the
  supplied properties; type/id immutable); `GET /dataModel/relatedCI/{id}`;
  `GET /ping`.
- UCMDB 11.0 docs, "Insert Topology" — `POST /dataModel` with
  `{cis:[{ucmdbId, type, properties}], relations:[...]}`, success returns
  `addedCis:[real_id,...]`; type/property names are internal names.
- UCMDB 11.0 docs, "Execute Query By Name" — `POST /topology?chunkSize=n`
  with the saved TQL name as the payload; response either
  `{cis:[{ucmdbId,type,properties}], relations:[...]}` or chunked
  `{numberOfChunks, resultIdToken}` with chunks at
  `GET /topology/result/{token}/{chunk}`.

Version: UCMDB 11.0–2020.11+ REST API (26.3 reference consulted).
Transport: HTTPS REST/JSON; `config.base_url` must include the
`/rest-api` (or `/ucmdb-server/rest-api`) prefix. Auth: Bearer JWT —
either pre-obtained `config.token`, or username/password exchanged at
`/authenticate` (after the exchange the adapter clears the Basic pair on
its config, because the transport's HTTP Basic would otherwise override
the Bearer header). Pagination: topology `chunkSize` + chunk fetching.
Entities: `configurationitem` only; `type→ci_class`,
`properties.name→name`, remaining properties ride in canonical
`attributes`. List requires `config.options["tql_name"]` (saved TQL) and
refuses without it — no list-all-CIs endpoint is documented and none is
fabricated. Relations from topology results are not mapped.

*Assumptions / insufficient:* `AuthenticationDetails` field names
(`username`/`password`, optional `clientContext` via
`options["client_context"]`) and the `/authenticate` response shape
(plain string or `{token|access_token}`) were not spelled out in the
crawled reference; the PUT body `{properties:{...}}` and the
`GET /dataModel/ci/{id}` response wrapper are likewise assumed (bare CI
object or `{cis:[...]}` both handled). Hence experimental.

## 6. Jira Assets — `jira.assets`
`src/netsot/adapters/jira_assets.py` · implemented · profiles: cmdb

Sources (official):
- https://developer.atlassian.com/cloud/assets/rest/api-group-object/ —
  object endpoints: AQL search `POST /object/aql` with `{qlQuery}`, response
  `{startAt, maxResults, total, isLast, values:[{id, label, objectKey,
  objectType:{id,name}, attributes:[{objectTypeAttributeId,
  objectAttributeValues:[{value, displayValue}]}]}],
  objectTypeAttributes:[...]}`; `GET /object/{id}`; `PUT /object/{id}` and
  create with `{objectTypeId, attributes:[{objectTypeAttributeId,
  objectAttributeValues:[{value}]}]}`; `DELETE /object/{id}`.
- Assets introduction/scopes pages (same site) — workspace-scoped base
  `https://api.atlassian.com/jsm/assets/workspace/{workspaceId}/v1`
  (`/ex/jira/{cloudId}/...` for OAuth/Forge); scopes
  `read:cmdb-object:jira`, `write:cmdb-object:jira`,
  `delete:cmdb-object:jira`; Assets is a Premium/Enterprise JSM feature;
  rate limits ~1,000 req/min per endpoint, 10,000/min total.

Version: Assets Cloud API v1.
Transport: HTTPS REST/JSON; `config.base_url` is the full workspace v1
prefix. Auth: Bearer OAuth token (`config.token`, `auth_scheme="Bearer"`)
**or** Basic email + API token (`config.username`/`password`) — choose one;
if both are set the transport's Basic wins. Pagination:
`startAt`/`maxResults`/`total` loop.
Entities: `configurationitem` only; `label→name`, `objectType.name→ci_class`
(both read-only in the mapping), attributes flattened into canonical
`attributes` keyed by attribute-definition name when
`objectTypeAttributes` is present (list), else by numeric attribute id
(get). List requires an AQL (`filters["aql"]` or `options["aql"]`) and
refuses without one rather than inventing a list-all query. Writes require
`options["object_type_id"]` + `options["attribute_ids"]`
(name → `objectTypeAttributeId`) and refuse loudly without them —
schema-specific attribute IDs are never guessed.

*Assumptions / insufficient:* create path `POST /object/create` is
evidenced in Data Center docs/community material rather than the crawled
Cloud reference; `startAt`/`maxResults` are sent as query parameters
(community-evidenced). Attribute-definition names on single-object GET are
not documented, so get-side attribute keys may remain numeric ids.

## 7. netTerrain — `netterrain`
`src/netsot/adapters/netterrain.py` · experimental · profiles: core, dcim

Sources (official, Graphical Networks):
- REST API blog series Parts 1–3 (2022, updated 2023) — base `/wapi/v1`;
  `GET /wapi/v1/vendors`, `GET /wapi/v1/nodes`,
  `GET /wapi/v1/nodes/{internalId}`; enable RESTful API in Admin Console,
  Swagger under Help > REST Guide; collection shape `{page, per_page,
  offset, total_pages, items_count, total_items, _links, _items, href}`,
  `_items` are hrefs by default and expand with `expand=self`; filtering
  by attribute (e.g. `?name=`), `expand=node_property_values|all_children`;
  node create body carries `name`, `parent_diagram`, `node_type` (remove
  `href` on create), POST → 201; update is PUT to the **collection** URL
  with `href` retained in the body; DELETE on the item href → 200,
  subsequent GET → 404; Basic auth works for GET but vendor guidance says
  do not change data with Basic — `POST /wapi/v1/token` returns
  `access_token` for Bearer writes.
- Admin guide 9.9 / SOAP guide 9.7 references (same site) — version context
  only.

Version: wapi/v1 (netTerrain 9.x era).
Transport: HTTPS REST/JSON. Auth: pre-obtained Bearer token
(`config.token`, `auth_scheme="Bearer"`); the token-exchange body is shown
only as an image in the series, so the exchange is not implemented. Basic
username/password would be sent by the transport and is suitable for reads
only per vendor guidance. Pagination: `page`/`per_page` loop against
`total_items`, `expand=self` always requested.
Entities: `device` = `wapi/v1/nodes`, `manufacturer` = `wapi/v1/vendors`;
`name→name`, `href`/`node_type`/`parent_diagram` in extensions;
`external_id` is the trailing segment of the resource `href`. Node create
passes operator-supplied `options["parent_diagram"]` /
`options["node_type"]` hrefs through; they are never invented. Update
builds the body `href` from `base_url` + path + id.

*Assumptions / insufficient:* the full REST guide is per-instance
Swagger/customer material and was not publicly crawlable; vendor fields
beyond `name`/`href`, manufacturer create/update shapes, and the exact
`href` form expected on PUT are assumptions. Only nodes/vendors are
declared. Hence experimental.

## 8. SuzieQ — `suzieq` (READ-ONLY)
`src/netsot/adapters/suzieq.py` · read-only · profiles: core

Sources (official):
- https://suzieq.readthedocs.io/ (REST server page) and SuzieQ Enterprise
  docs (suzieq-enterprise.online) — REST server exposes a table-verb API,
  JSON only; Swagger at `{url}/api/docs`, OpenAPI at `/api/openapi.json`;
  example `GET /api/v2/device/show` with the API key in the `access_token`
  header; strict parameter validation from enterprise v2.11.2; token
  generation in the GUI.
- Tables-description page (same docs) — device table fields `hostname`,
  `namespace`, `model`, `serialNumber`, `status`, `vendor`, `os`,
  `version`, `address`, `pollStatus`.

Version: REST `api/v2` (product version undetected; open-source release
notes seen up to 0.25.0 — not relied on).
Transport: HTTPS REST/JSON. Auth: `access_token` header (`config.token`,
`auth_scheme=""`). Pagination: **none documented** for `show`; list
completeness is reported UNKNOWN and `total_count` is null.
Entities: `device` only (`api/v2/device/show`); `hostname→name`,
`serialNumber→serial`, `status→status` (all read-only), the rest in
extensions. `get` = `device/show?hostname=<id>`. Writes refused
unconditionally (observed state).

*Assumptions / insufficient:* `show` response shape is assumed to be a JSON
list of row objects (dict envelopes `data`/`results`/`items` also handled).
Other tables (interfaces, BGP, routes, …) are **not** declared because
their field names were not verified in the crawled docs.

## 9. Netdisco — `netdisco` (READ-ONLY)
`src/netsot/adapters/netdisco.py` · read-only · profiles: core

Sources (official):
- https://github.com/netdisco/netdisco/wiki/API — API since 2.45,
  read-only data/search/reports (ARP/MAC submission 2.59, queue management
  2.61.1 — out of scope here); categories General/Search/Objects/Reports/
  Queue; structures wrap DB rows, no consistent separate API schema;
  per-instance `/swagger-ui` and `/swagger.json` are authoritative;
  `POST /login` (Basic) returns an API key (lifetime
  `api_token_lifetime`, default 1h; permanent tokens optional), then
  `Authorization: <key>` (optionally `Apikey <key>`) on `/api/v1/...`;
  device search `GET /api/v1/search/device` by `dns` or `q` returning a
  list with `ip` as primary key; device object
  `GET /api/v1/object/device/{ip}` returning the device table row;
  e.g. `GET /api/v1/object/vlan/{id}/nodes` exists (VLAN entity not
  declared).

Version: API since Netdisco 2.45, `/api/v1`.
Transport: HTTPS REST/JSON. Auth: pre-obtained key as
`Authorization: Apikey <key>` (`config.token`, `auth_scheme=""`); the
login flow is not implemented. Pagination: none documented for search;
completeness UNKNOWN.
Entities: `device` only; `dns→name` (read-only), `ip` is the
`external_id`, remaining row fields (`name`, `location`, `vendor`,
`model`, `serial`, `os`) ride in extensions. Writes refused
unconditionally.

*Assumptions / insufficient:* device row field names beyond `ip`/`dns` are
not documented on the wiki (DB-row wrapping; per-instance swagger.json is
authoritative), so they are extension-only and may be absent. No other
entity is declared.

## 10. PeeringDB — `peeringdb` (READ-ONLY, list/get live)
`src/netsot/adapters/peeringdb.py` · read-only · profiles: core

Sources (official):
- https://www.peeringdb.com/apidocs/ — public REST API: `/api/{object}`
  and `/api/{object}/{id}` (objects include `net`, `fac`, `org`),
  `limit`/`skip`/`depth` parameters, guest reads without auth, Basic or
  API-key auth for higher limits; `Authorization: Api-Key <key>`;
  anonymous requests are rate-limited more strictly and contact data is
  hidden from guests.

Version: public API as accessed 2026-12-16.
Transport: HTTPS REST/JSON, envelope `{"data": [...], "meta": {}}`;
`config.base_url` should be `https://www.peeringdb.com`. Auth: none for
guest reads, or `Authorization: Api-Key <key>` (`config.token`,
`auth_scheme=""`). Pagination: `limit`/`skip` loop (default limit =
`config.page_size`).
Entities: `provider` = `api/net` (`name`, `asn`; `status`, `website`,
`org_id`, `policy_general`, `info_type` in extensions), `site` = `api/fac`
(`name`, `address1→physical_address`; `status`, `city`, `country`,
`org_id`, `latitude`, `longitude` in extensions), `tenant` = `api/org`
(`name`; `status`, `website` in extensions). All mappings read-only;
writes refused unconditionally (upstream writes exist for record owners
and are out of scope by design).

### Live verification evidence (single request)
- Date: **2026-12-16**. Request: `GET https://www.peeringdb.com/api/net?limit=1`,
  anonymous, no credentials, one request only (rate limits respected; not
  repeated).
- Result: **HTTP 200**, JSON envelope `{"data":[{...}], "meta":{}}`.
  First record: `id: 1`, `org_id: 8897`, `name: "GTT Communications (AS4436)"`,
  `asn: 4436`, `status: "ok"`, plus website/policy/info fields.
- Tier set accordingly: `capabilities().verification =
  {"list": live, "get": live}`; overall tier remains docs_synthetic and
  `live_verified` remains false — no blanket live claim. Precision note:
  the single request exercised the **list** shape; no separate live
  single-object GET was made, so `get` shares the tier only because it
  parses the same documented envelope (`data[0]`), per the task
  instruction. `fac`/`org` field names beyond `name`/`status`/`org_id`
  (site `address1`/`city`/`country`/`latitude`/`longitude`) were **not**
  live-verified and remain docs_synthetic assumptions.

---

## Tests

`tests/test_group_d.py` — MockTransport only, synthetic fixtures shaped as
above: list+get normalization per implemented/read-only adapter, auth-shape
assertions (Ralph `Token`, TeemIP `auth_token` form, GestióIP Basic, UCMDB
Bearer after `/authenticate`, Jira/netTerrain Bearer, SuzieQ
`access_token`, Netdisco `Apikey`, PeeringDB `Api-Key` and anonymous
no-auth), docs_synthetic write gate refused-by-default + opt-in success
(Ralph, TeemIP, GestióIP, UCMDB, Jira Assets, netTerrain), read-only refusal
even with `allow_unverified_writes=True` (SuzieQ, Netdisco, PeeringDB),
openDCIM scaffold refusal with zero HTTP requests, PeeringDB per-operation
live tier with `live_verified` false.
