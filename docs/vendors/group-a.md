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
