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
