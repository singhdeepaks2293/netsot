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
