# netsot — Network Source-of-Truth adapter module

Reusable Python module for any project: vendor-native APIs of Network
Source-of-Truth (SoT) systems, normalized into **one canonical model**
and back. One adapter **class per product**, explicit registry selection,
YAML-based normalization with user custom fields, an optional
API-as-a-service, and a viewing-only HTML dashboard. No fake support claims.

**Status: Plan v2.2 expansion** (3/3 agreed Muse + Qwen4-Max + ChatGPT).
28 registered products. Verification tiers are honest: almost everything
is `docs_synthetic` (mock-contract fixtures shaped from official docs,
read-only by default — writes need `allow_unverified_writes=True`, sync
push/mirror barred). PeeringDB list/get are `live` (public API verified
2026-12-16, one anonymous request). EfficientIP + openDCIM are
docs-insufficient scaffolds (tier `none`, no fabricated operations).
Live NetBox verification + lab packet capture still owed (`CAPTURE-LOG.md`).
Per-vendor documentation provenance: [`docs/vendors.md`](docs/vendors.md).

> **Read this first:** a registered adapter is not necessarily a verified
> adapter. Check `adapter.capabilities()` / the matrix below before
> trusting writes against a production SoT. Test in a lab first.

## What it is / architecture

Your code (or the API service) speaks **canonical entities** —
`site`, `device`, `interface`, `ipaddress`, `prefix`, `vlan`, `vrf`, …
(core profile), DCIM (`rack`, `devicetype`, …), DDI (`dnszone`,
`dnsrecord`, `dhcpscope`, …) and CMDB (`configurationitem`) — and each
vendor adapter class translates to/from that vendor's native API
(REST, GraphQL, JSON-RPC, XML-RPC, SWIS/SWQL, file). Relationships are
`Ref`s (entity type + external id / natural key), never nested vendor blobs.

```text
  Your project  ──import──┐                ┌── NetBoxAdapter ──────► NetBox REST
  (any Python app)        │                ├── NautobotAdapter ────► Nautobot REST
                          ▼                ├── InfobloxNiosAdapter ─► WAPI (PUT=merge)
  API service (optional) ─► canonical      ├── ServiceNowCmdbAdapter ► IRE
  FastAPI, /entities/...    model + YAML   ├── MicetroAdapter ─────► JSON-RPC
                            normalization  ├── PeeringDbAdapter ───► public REST (read-only)
                            + custom       ├── GenericRestAdapter ─► your REST API (YAML)
                              fields       └── FileAdapter ────────► CSV / YAML files
                          ▲
  Viewer (viewing only) ──┘  viewer/index.html, also GET /viewer
```

Design rules that shape everything:

- **Adapters do primitives + normalization only.** Sync planning
  (diff/plan/apply) is a separate layer and is *not* in this release;
  no sync push/mirror merely because adapters exist.
- **YAML engine = normalization only.** Transport, auth, pagination,
  error shapes and operations are hand-coded per vendor class.
- **Explicit selection.** Registry IDs are product identities
  (`infoblox.nios` ≠ `infoblox.bloxone`); unknown IDs fail loudly,
  never guess or fall back.
- **Honest capabilities.** Every adapter declares transport, version
  range, profiles, per-entity operations, update semantics, bulk
  semantics, consistency model and verification tier.

## Capability matrix (generated from code)

| Registry ID | Product | Transport | State | Verification tier | Profiles | Entities |
|---|---|---|---|---|---|---|
| `bluecat.address_manager` | BlueCat Address Manager | rest | implemented | docs_synthetic | core, ddi | dhcpreservation, dnsrecord, dnszone, ipaddress, iprange, prefix |
| `bmc.helix_cmdb` | BMC Helix CMDB | rest | experimental | docs_synthetic | cmdb | configurationitem, device, ipaddress, site |
| `device42` | Device42 | rest | implemented | docs_synthetic | core, dcim, cmdb | configurationitem, device, ipaddress, prefix, site |
| `efficientip.solidserver` | EfficientIP SOLIDserver | rest | scaffold | none | core, ddi | — (scaffold) |
| `file.csv_yaml` | CSV/YAML file | file | implemented | docs_synthetic | core, dcim, ddi, cmdb | circuit, cluster, configurationitem, device, devicetype, dhcplease, dhcpreservation, dhcpscope, dnsrecord, dnszone, interface, inventoryitem, ipaddress, iprange, location, manufacturer, platform, prefix, provider, rack, site, tag, tenant, virtualmachine, vlan, vlangroup, vrf |
| `generic.rest` | Generic REST (YAML mapping) | rest | experimental | docs_synthetic | core, dcim, ddi, cmdb | device |
| `gestioip` | GestióIP | rest | experimental | docs_synthetic | core | ipaddress, prefix, vlan |
| `infoblox.bloxone` | Infoblox BloxOne DDI | rest | implemented | docs_synthetic | core, ddi | dhcpreservation, dnsrecord, dnszone, ipaddress, iprange, prefix, vrf |
| `infoblox.nios` | Infoblox NIOS (WAPI) | rest | implemented | docs_synthetic | core, ddi | dhcpreservation, dnsrecord, dnszone, ipaddress, iprange, prefix, vrf |
| `infrahub` | Infrahub | graphql | experimental | docs_synthetic | core, dcim | device, interface, ipaddress, prefix, site, vlan |
| `jira.assets` | Jira Assets | rest | implemented | docs_synthetic | cmdb | configurationitem |
| `lansweeper` | Lansweeper | graphql | experimental | docs_synthetic | core, cmdb | configurationitem, device, ipaddress, site |
| `manageengine.oputils` | ManageEngine OpUtils | rest | experimental | docs_synthetic | core | configurationitem, device, ipaddress, prefix |
| `micetro` | Men&Mice Micetro | json-rpc | implemented | docs_synthetic | core, ddi | dnsrecord, dnszone |
| `nautobot` | Nautobot | rest | implemented | docs_synthetic | core, dcim | circuit, cluster, device, devicetype, interface, ipaddress, location, manufacturer, platform, prefix, provider, rack, site, tag, tenant, virtualmachine, vlan, vlangroup, vrf |
| `netbox` | NetBox | rest | implemented | docs_synthetic | core, dcim | circuit, cluster, device, devicetype, interface, inventoryitem, ipaddress, iprange, location, manufacturer, platform, prefix, provider, rack, site, tag, tenant, virtualmachine, vlan, vlangroup, vrf |
| `netdisco` | Netdisco | rest | read_only | docs_synthetic | core | device |
| `netterrain` | netTerrain | rest | experimental | docs_synthetic | core, dcim | device, manufacturer |
| `nipap` | NIPAP | xml-rpc | implemented | docs_synthetic | core | ipaddress, prefix, vrf |
| `opendcim` | openDCIM | rest | scaffold | none | dcim | — (scaffold) |
| `opentext.ucmdb` | OpenText UCMDB | rest | experimental | docs_synthetic | cmdb | configurationitem |
| `peeringdb` | PeeringDB | rest | read_only | docs_synthetic (get=live, list=live) | core | provider, site, tenant |
| `phpipam` | phpIPAM | rest | implemented | docs_synthetic | core, ddi | device, ipaddress, prefix, site, vlan, vlangroup, vrf |
| `ralph` | Ralph | rest | implemented | docs_synthetic | core, dcim | device, devicetype, virtualmachine |
| `servicenow.cmdb_ire` | ServiceNow CMDB (IRE) | rest | implemented | docs_synthetic | cmdb | configurationitem, device, ipaddress, site |
| `solarwinds.swis` | SolarWinds (SWIS/SWQL) | swis | experimental | docs_synthetic | core | configurationitem, device, ipaddress |
| `suzieq` | SuzieQ | rest | read_only | docs_synthetic | core | device |
| `teemip` | TeemIP | rest | experimental | docs_synthetic | core, ddi | ipaddress, prefix, tenant |

docs_synthetic = mock-contract fixtures shaped from official docs only; read-only by default. live = actually verified against a real/public instance. See docs/vendors.md.


Regenerate: `python scripts/capability_matrix.py`.


## Install

Requires Python ≥ 3.11. Not on PyPI yet — install from GitHub:

```bash
# core library only (framework-free: pydantic + httpx)
pip install "git+https://github.com/singhdeepaks2293/netsot.git"

# + YAML normalization / custom fields (PyYAML)
pip install "netsot[yaml] @ git+https://github.com/singhdeepaks2293/netsot.git"

# + API-as-a-service (FastAPI + uvicorn)
pip install "netsot[api] @ git+https://github.com/singhdeepaks2293/netsot.git"

# both extras
pip install "netsot[yaml,api] @ git+https://github.com/singhdeepaks2293/netsot.git"
```

From a clone (development / editable):

```bash
git clone https://github.com/singhdeepaks2293/netsot.git
cd netsot
python -m venv .venv
.venv/bin/pip install -e ".[dev,api]"   # dev = pytest etc.; includes yaml
.venv/bin/pytest -q
```

## 5-minute quickstart

```python
import asyncio
import os

from netsot import AdapterConfig, create_adapter, list_manifests

# 1. What products are registered? (explicit selection only)
for m in list_manifests():
    print(m.registry_id, m.product, m.implementation_state.value,
          m.verification_tier.value)

async def main():
    # 2. Configure one instance. Credentials are injected by YOUR code
    #    (env / vault / callable) — never hardcoded, never logged.
    config = AdapterConfig(
        instance_id="netbox-lab",                       # stable logical name
        base_url="https://netbox.example.com",
        token=os.environ["NETBOX_TOKEN"],              # or token=lambda: ...
        # auth_scheme="Token" is the default (NetBox); use "Bearer" etc.
        # per vendor. username=/password= exist for basic-auth vendors.
    )
    # 3. Create the adapter by registry ID and use it as a context manager.
    async with create_adapter("netbox", config) as adapter:
        print(await adapter.health())        # version check, refuses untested majors
        caps = adapter.capabilities()        # honest tier/operations/semantics
        print(caps.verification_tier, caps.update_semantics, caps.operations.keys())

        result = await adapter.list("device")            # canonical objects
        print(result.completeness, result.total_count)   # complete/partial/unknown
        for device in result.items:
            print(device.external_id, device.name, device.status, device.site)

asyncio.run(main())
```

The same shape works for Nautobot — change the registry ID and URL
(`create_adapter("nautobot", config)`; Nautobot 2.x uses
`auth_scheme="Token"` too). Every entity type is a lowercase string
(`"site"`, `"device"`, `"interface"`, `"ipaddress"`, `"prefix"`,
`"vlan"`, … — see `netsot.ENTITY_MODELS` / `GET /model`), and every
result is a canonical Pydantic model (`netsot.models.Site`, `Device`, …)
with `external_id`, `provenance`, `extensions` (read-only vendor data)
and `custom_fields`.

## CRUD in detail

All adapters share one interface (`netsot.adapter.BaseAdapter`).
Not every vendor supports every entity/operation — unsupported calls
raise typed `netsot.NotSupported` with a reason, never fake success.

### GET — list / get / search

```python
result = await adapter.list("site")                      # ListResult
result = await adapter.list("device", {"status": "active"})  # vendor filters
one    = await adapter.get("device", "42")               # by external_id
hits   = await adapter.search("device", "switch01")      # default: list(q=...)
print(result.completeness)   # Completeness.COMPLETE / PARTIAL / UNKNOWN / FAILED
```

Pagination (offset/cursor/link-header) is handled inside the adapter;
`completeness` tells you whether you really saw everything. A partial
read is labelled and must never drive deletions/reconciliation.

### POST — create

```python
from netsot import Ref
from netsot.models import Site, Device

site = await adapter.create("site", Site(name="Pune DC", slug="pune-dc",
                                         status="active"))
device = await adapter.create("device", Device(
    name="switch01", status="active",
    site=Ref(entity_type="site", external_id=site.external_id),
    device_type=Ref(entity_type="devicetype", external_id="3"),
    role=Ref(entity_type="devicerole", external_id="1"),
))
print(device.external_id)
```

Required fields are vendor-specific and validated locally where known
(e.g. NetBox device needs `name`, `site`, `device_type`, `role`) —
`adapter.validate_local(entity_type, entity)` runs that check without
any network call. It is *not* a server dry-run; no such claim is made.

### PATCH — update (the trichotomy)

Exactly three field states, no fourth:

| You pass | Meaning |
|---|---|
| field not set — `Device(description="x")` only | omit: don't touch other fields |
| explicit `None` — `Device(description=None)` | **clear** the field (translated to vendor clear syntax: `""`, `null`, …) |
| a value — `Device(description="core")` | set it |

```python
await adapter.update("device", "42", Device(description="core switch"))  # set
await adapter.update("device", "42", Device(description=None))           # clear
await adapter.update("device", "42", Device(serial="ABC123"))            # others untouched
```

Clearing a non-nullable field (e.g. `Device(name=None)` on NetBox)
raises typed `netsot.ValidationError` instead of corrupting data.
Custom fields follow the same rule **per key**: absent key = don't
touch, `{"owner_team": None}` = clear, `{"owner_team": "netops"}` = set.

### PUT — semantics note

`update()` is PATCH-style partial update. Where a vendor's native
update verb is PUT with merge semantics (e.g. Infoblox WAPI), the
adapter uses PUT internally and declares
`capabilities().update_semantics == "merge"` — it never pretends PUT
is a full replace. True replace is `adapter.replace(...)`, which most
adapters refuse with `NotSupported` rather than silently doing
read-modify-write. Check `capabilities().update_semantics`
(`patch` / `merge` / `replace` / `none`) per adapter.

### DELETE — confirm required

```python
plan = await adapter.delete("device", "42", dry_run=True)   # shows what would happen
await adapter.delete("device", "42", confirm=True)          # actually delete
# delete without confirm=True raises ValidationError — by design.
```

### Bulk (where declared)

```python
created = await adapter.bulk_create("site", [Site(name="A", slug="a"),
                                             Site(name="B", slug="b")])
updated = await adapter.bulk_update("site", [("1", Site(description="x"))])
await adapter.bulk_delete("site", ["1", "2"], confirm=True)
```

Bulk is adapter-declared (`capabilities().bulk`: supported, atomic,
max_batch, per-item results). NetBox bulk is chunked at 100 and
**non-atomic** — a partial failure leaves earlier chunks applied.
Adapters without declared bulk raise `NotSupported`.

### Raw escape hatch

```python
data = await adapter.raw_request("GET", "api/dcim/devices/", params={"limit": 5})
```

Still origin-pinned, auth-safe and error-redacted — but the payload is
vendor-shaped, not canonical. Prefer canonical operations.

### Sync (non-async) facade

For scripts and sync frameworks. Loop-safe portal thread — safe even
inside a running event loop, never `asyncio.run` per call:

```python
from netsot import make_sync

with make_sync(create_adapter("netbox", config)) as sync:
    print(sync.health())
    devices = sync.list("device")
    sync.create("site", Site(name="Pune DC", slug="pune-dc"))
    sync.update("device", "42", Device(description=None))   # clear
    sync.delete("device", "42", confirm=True)
```

(`SyncAdapter` exposes health/capabilities/get/list/search/create/
update/delete; bulk/raw are async-only.)

### Errors

Typed exceptions, credentials never included: `AuthError` (401),
`PermissionDenied` (403), `NotFound`, `Conflict`, `PreconditionFailed`
(412), `ValidationError`, `RateLimit`, `ServerError`, `TransportError`,
`OriginViolation`, `NotSupported` — all under `netsot.NetsotError`.


## YAML normalization + your own custom fields

Normalization is YAML-driven; transport/auth/pagination/operations stay
hand-coded per vendor class. Ready examples:
[`examples/mappings/netbox.yaml`](examples/mappings/netbox.yaml),
[`nautobot.yaml`](examples/mappings/nautobot.yaml),
[`generic.yaml`](examples/mappings/generic.yaml).
Point an adapter at your file with `AdapterConfig(mapping_yaml="path.yaml")`
(or `NETSOT_MAPPING_YAML` for the API service). The file is loaded once
at startup from a trusted server-side path, strictly validated, and
activated atomically — a bad file fails loudly and never half-applies.
Never load mapping YAML from untrusted/per-request input, and never put
credentials in it.

Full example (NetBox device + custom fields):

```yaml
mapping_version: 1
adapter: netbox                 # must match the registry ID you select
model_version: "0.1.0"          # canonical model pin; mismatch is refused
vendor_version_range: ">=4.0,<5.0"
entities:
  device:
    dict_merge: replace_dict    # vendor PATCH replaces custom_fields dict:
                                # adapter fetch-then-merges so sibling
                                # custom fields are never wiped
    fields:
      name: name                                   # vendor -> canonical rename
      site: {canonical: site, ref: site}           # relationship reference
      status.value:                                # dotted vendor path
        canonical: status
        enum: {active: active, offline: inactive, planned: planned}
      serial: {canonical: serial, clear_value: ""} # clear syntax for this field
      description: {canonical: description, clear_value: ""}
    custom_fields:
      - name: criticality
        type: enum
        choices: [low, medium, high, critical]
        vendor_field: custom_fields.criticality
      - name: owner_team
        type: text
        vendor_field: custom_fields.owner_team
```

Field mapping rules:

- Keys are **vendor paths** (dotted, e.g. `status.value`); values are the
  canonical field name or a mapping with `canonical`, plus optional
  `enum` (vendor→canonical value map), `transform` / `reverse_transform`
  (named built-ins only: `lower`, `upper`, `strip`, `int`, `str`,
  `float`, `bool_yn`, `bool_10`, `mac_dash`, `mac_colon`, `ip_host`,
  `slugify` — no eval/Jinja/imports), `ref: <entity_type>`,
  `clear_value`, `read_only: true`, `default` (create-only).
- **Reverse (canonical→vendor) must be provable at load time:**
  single source path + bijective enum + invertible transforms, or you
  declare an explicit reverse / mark the field `read_only`. Lossy
  reverse mappings are rejected instead of silently corrupting names
  on write-back. Collisions (two canonical fields → same vendor field,
  ambiguous enums, duplicate keys) are rejected too.
- YAML describes **shape, not policy**: it cannot grant write authority
  or encode conflict/authority rules.

### Add your own custom field, step by step

1. Create the field in the vendor UI/API first if the vendor requires it
   (e.g. NetBox custom field `criticality`). netsot does **not** create
   vendor custom-field definitions by default — that is a privileged
   schema mutation; YAML only declares the mapping.
2. Add it under the entity's `custom_fields:` in your YAML:

   ```yaml
   custom_fields:
     - name: warranty_end          # your canonical name
       type: date                  # text|int|float|bool|date|datetime|enum|
                                   # multi-enum|ip|mac|url|json
       vendor_field: custom_fields.warranty_end   # where it lives in vendor payload
       # required: true            # optional
       # default: ...              # optional, create-only
       # choices: [...]            # required for enum / multi-enum
   ```

   Vendor locations differ: NetBox/Nautobot `custom_fields.<name>`,
   ServiceNow `u_<name>`, Generic REST whatever path you declare
   (e.g. `attributes.owner_team`).
3. Use it like any canonical field, via the `custom_fields` dict:

   ```python
   from netsot.models import Device

   await adapter.create("device", Device(
       name="switch01", status="active",
       site=Ref(entity_type="site", external_id="1"),
       device_type=Ref(entity_type="devicetype", external_id="3"),
       role=Ref(entity_type="devicerole", external_id="1"),
       custom_fields={"criticality": "high", "owner_team": "netops",
                      "warranty_end": "2027-01-31"},
   ))
   await adapter.update("device", "42",
                        Device(custom_fields={"owner_team": None}))  # clear one key
   ```

   Values are validated against your declaration (type, choices,
   required). Unknown canonical custom field on **write** → rejected.
   Unknown vendor custom field on **read** → preserved in
   `extensions` (read-only), never an error, never replayed on write.

## Generic REST adapter (your own / custom SoT)

Experimental. YAML mapping is required and entity paths are explicit
server configuration — never guessed:

```python
config = AdapterConfig(
    instance_id="my-sot", base_url="https://sot.internal.example.com",
    token=os.environ["MY_SOT_TOKEN"], auth_scheme="Bearer",
    mapping_yaml="examples/mappings/generic.yaml",   # adapter: generic.rest
    options={"entity_paths": {"device": "api/devices"}, "id_field": "id"},
    allow_unverified_writes=True,   # only if you accept docs-synthetic risk
)
async with create_adapter("generic.rest", config) as adapter:
    devices = await adapter.list("device")
```

The example mapping translates `hostname → name`, `state: up/down →
status: active/inactive`, `site_id → site` ref, and an
`attributes.owner_team` custom field. Adapt paths/fields to your API.

## CSV / YAML file adapter (spreadsheet as SoT)

Layout: `<root>/<entity_type>.yaml` (list of canonical dicts) or
`<root>/<entity_type>.csv` (header row, canonical field names, custom
fields as `cf.<name>` columns). Writes are atomic (tmp + rename);
paths are contained under the server-configured root.

```python
config = AdapterConfig(
    instance_id="files", base_url="https://file.local",  # unused placeholder
    options={"root": "/srv/sot-data"},
    allow_unverified_writes=True,
)
async with create_adapter("file.csv_yaml", config) as adapter:
    sites = await adapter.list("site")
    await adapter.create("site", Site(name="Pune DC", slug="pune-dc"))
```

Example `site.yaml`:

```yaml
- external_id: "1"
  name: Pune DC
  slug: pune-dc
  status: active
  custom_fields: {owner_team: netops}
```

Example `site.csv`:

```csv
external_id,name,slug,status,cf.owner_team
1,Pune DC,pune-dc,active,netops
```

CSV types come from the canonical model (declared, not inferred);
empty cells are omitted, not zero-filled.


## Sync NetBox (or any SoT) to a database, normalized

Working example: [`examples/sync_netbox_to_database.py`](examples/sync_netbox_to_database.py).
It pulls canonical objects through an adapter and upserts them into
SQLite — the same script and tables work for every vendor, only
`--adapter` changes:

```bash
NETBOX_URL=https://netbox.example.com NETBOX_TOKEN=... \
    python examples/sync_netbox_to_database.py --db sot.db
# site: inserted=1 updated=0 unchanged=0 deleted=0
# device: inserted=42 updated=0 unchanged=0 deleted=0
# total: inserted=... -> sot.db

# same sync from Nautobot / Infoblox / ServiceNow instead:
NETBOX_URL=https://nautobot.example.com NETBOX_TOKEN=... \
    python examples/sync_netbox_to_database.py --adapter nautobot --db sot.db
```

Flow:

```
NetBox (vendor shape) -> netsot adapter -> canonical Site/Device/IP/...
                      -> upsert by (instance_id, entity_type, external_id)
                      -> SQLite sot_objects (normalized columns + data_json)
```

Default entities: `site,device,interface,ipaddress,prefix,vlan`
(`--entities` to change). Tables:

```sql
sot_objects(instance_id, entity_type, external_id, natural_key, name,
            status, data_json, content_hash, synced_at,
            PRIMARY KEY (instance_id, entity_type, external_id))
sot_sync_runs(id, instance_id, adapter, started_at, finished_at, status,
              mirror, entities_json, counts_json, error)   -- audit
```

`data_json` is the full canonical model, so custom fields, refs and tags
survive; `content_hash` (SHA-256 of canonical JSON, provenance excluded)
drives inserted/updated/unchanged counts. Query it relationally via the
created views or JSON extraction:

```sql
SELECT name, status, site_external_id FROM sot_devices
WHERE status = 'active';
SELECT name, json_extract(data_json, '$.custom_fields.criticality')
FROM sot_objects WHERE entity_type = 'device';
```

Safety rules:

- **Completeness gate:** a pull that is not `complete` (partial/unknown/
  failed) aborts the sync with a clear error and writes nothing — a
  permission-filtered pull is never mistaken for the full inventory.
  All entities are pulled and checked before any row is written.
- **Mirror delete off by default:** rows gone from the SoT are kept.
  `--mirror` deletes only from a complete pull, prints the deletion
  count, and `--max-delete-percent` (default 10) refuses mass deletions.
- Credentials from environment only (`NETBOX_URL`/`NETBOX_TOKEN`, or
  `NETSOT_BASE_URL`/`NETSOT_TOKEN`); never stored in the database.

Postgres: same pattern — `data_json` becomes `JSONB`, upsert becomes
`INSERT ... ON CONFLICT (instance_id, entity_type, external_id) DO
UPDATE`, views use `data_json->>'name'` /
`data_json#>>'{site,external_id}'`. Shape, hash change-detection,
completeness gate and mirror guard stay identical.

## API as a service (optional extra)

The core library is framework-free; the service is a thin FastAPI layer
over one configured adapter. Install `netsot[api]`, configure via
environment, run with uvicorn:

```bash
NETSOT_ADAPTER=netbox \
NETSOT_BASE_URL=https://netbox.example.com \
NETSOT_TOKEN="$NETBOX_TOKEN" \
NETSOT_MAPPING_YAML=examples/mappings/netbox.yaml \
uvicorn netsot.api:app --host 0.0.0.0 --port 8080
```

Deploy behind your own authentication/TLS — this service holds SoT
credentials. Credentials come from env only and are never returned.

### Endpoints + curl examples

```bash
curl localhost:8080/health        # adapter health + detected version + model_version
curl localhost:8080/adapters      # manifest: all 28 products, states, tiers
curl localhost:8080/capabilities  # configured adapter's honest capabilities
curl localhost:8080/model         # canonical entities/profiles + mapping provenance + custom fields
curl localhost:8080/viewer        # viewing-only HTML dashboard

# GET list (optional ?q= search, ?limit=1..1000) and GET one
curl "localhost:8080/entities/device?limit=10"
curl "localhost:8080/entities/device?q=switch01"
curl localhost:8080/entities/device/42

# POST create (canonical JSON; 201 on success)
curl -X POST localhost:8080/entities/site \
  -H 'Content-Type: application/json' \
  -d '{"name": "Pune DC", "slug": "pune-dc", "status": "active",
       "custom_fields": {"owner_team": "netops"}}'

# PATCH update — explicit null clears, omitted fields are untouched
curl -X PATCH localhost:8080/entities/device/42 \
  -H 'Content-Type: application/json' \
  -d '{"description": null, "custom_fields": {"criticality": "high"}}'

# DELETE — confirm is required; dry_run shows the plan first
curl -X DELETE "localhost:8080/entities/device/42?dry_run=true"
curl -X DELETE "localhost:8080/entities/device/42?confirm=true"
```

There is intentionally no PUT endpoint: update is PATCH with the
trichotomy above (vendor PUT-merge, where applicable, is internal to
that adapter). Typed errors map to HTTP status (`NotSupported` → 501,
origin/transport → 502, vendor 4xx passed through as typed errors).

### Environment configuration

| Variable | Default | Meaning |
|---|---|---|
| `NETSOT_ADAPTER` | `netbox` | Registry ID, explicit selection; unknown IDs fail, never fall back |
| `NETSOT_BASE_URL` | — (required except `file.csv_yaml`) | Vendor base URL, e.g. `https://netbox.example.com` |
| `NETSOT_TOKEN` | — | API token (injected, never returned/logged) |
| `NETSOT_USERNAME` / `NETSOT_PASSWORD` | — | Basic-auth vendors |
| `NETSOT_AUTH_SCHEME` | `Token` | Auth header scheme, e.g. `Token`, `Bearer` |
| `NETSOT_INSTANCE_ID` | `<adapter>-default` | Stable logical instance name (identity/provenance) |
| `NETSOT_MAPPING_YAML` | — | Trusted startup path to YAML normalization/custom fields |
| `NETSOT_ALLOW_UNVERIFIED_WRITES` | `false` | `true` opts docs-synthetic adapters into writes |
| `NETSOT_EXPERIMENTAL` | `false` | `true` allows untested product majors (loud) |
| `NETSOT_ADDITIONAL_ORIGINS` | — | Comma-separated extra allowed origins (reverse-proxy hostnames) |
| `NETSOT_OPTIONS_JSON` | — | JSON object of vendor options, e.g. `{"entity_paths": {"device": "api/devices"}}` |
| `NETSOT_FILE_ROOT` | — | Root directory for `file.csv_yaml` (sets `options.root`) |
| `NETSOT_VIEWER_PATH` | repo `viewer/index.html` | Override viewer HTML location |

Library equivalent: every variable above maps to an `AdapterConfig`
field (`instance_id`, `base_url`, `token`, `username`, `password`,
`auth_scheme`, `additional_origins`, `experimental`,
`allow_unverified_writes`, `mapping_yaml`, `options`) plus `timeouts`
(`Timeouts(connect, read, write, pool)`), `verify` (TLS: `True`, CA
bundle path, or `False` as loud opt-in), `proxy`, `concurrency`
(default 4), `max_retries`/`retry_backoff` (idempotent ops only) and
`page_size`.

## Verification tiers — what "supported" means

Per vendor + version + operation, never a blanket claim:

| Tier | Meaning | Writes |
|---|---|---|
| `live` | Verified against a real/public instance | per adapter |
| `recorded` | Fixtures captured from an actual vendor interaction | per adapter |
| `docs_synthetic` | Mock-contract fixtures shaped from official docs only | **read-only by default**; opt in with `allow_unverified_writes=True` / `NETSOT_ALLOW_UNVERIFIED_WRITES=true`; sync push/mirror barred |
| `none` | Docs-insufficient scaffold, no fabricated operations | refused |

Implementation states are separate: `implemented`, `experimental`,
`read_only`, `scaffold`. Today: 26 products are `docs_synthetic`
(PeeringDB list/get additionally `live` via its public API),
EfficientIP + openDCIM are `none` scaffolds because their API
references are login-gated / per-instance. The NetBox adapter predates
the write gate and its writes are available, but it is still
docs-synthetic and live-unverified — lab-test before production use.
Documentation provenance (official URL, section, access date,
assumptions) for every vendor: [`docs/vendors.md`](docs/vendors.md).

## Security rules (enforced, contract-tested)

- **Origin-pinning by default:** every request URL — including vendor
  pagination `next` links and redirects — must stay on the configured
  origin (plus explicit `additional_origins`); auth headers are never
  sent cross-origin.
- Credentials are injected (value or callable), never stored by the
  module, never logged, never in errors or URLs, never returned by the API.
- TLS verification on by default (`verify=True` or a CA bundle path);
  `verify=False` is a loud, warned opt-in. Ambient proxy/CA environment
  is ignored — explicit config only.
- Non-idempotent POST creates are **never auto-retried** (duplicate
  prevention); idempotent retries honour `Retry-After` with a
  client-wide 429 pause.
- Untested product major versions are refused unless
  `experimental=True`.
- Partial reads are labelled (`completeness`) and never eligible for
  deletion/reconciliation. Delete requires `confirm=True`.
- `extensions` (unknown vendor data) are read-only and never replayed
  on write; custom-field dict wipes are prevented by fetch-then-merge.
- YAML mapping: safe-load with size/depth limits, strict schema,
  named transforms only, no credentials, trusted startup path only,
  atomic activation; a mapping change cannot bypass write gates.
- File adapter: server-configured root containment, atomic writes.


## Adding a new adapter class

One class per product; composition over deep inheritance. Most REST
vendors subclass `RestCollectionAdapter` (in
`src/netsot/adapters/_common.py`) and declare metadata + entity paths +
a default mapping; non-CRUD paradigms (IRE, SWQL, JSON-RPC/XML-RPC
envelopes, WAPI `_ref`) override operations by hand.

1. **Research official docs first.** Record URL, section, access date,
   version, auth, pagination and assumptions in `docs/vendors.md`.
   If docs are paywalled/insufficient, ship a scaffold with tier `none`
   and zero fabricated operations — never invent endpoints.
2. **Create `src/netsot/adapters/<vendor>.py`:**

   ```python
   from ..capabilities import ImplementationState
   from ._common import RestCollectionAdapter

   class AcmeSotAdapter(RestCollectionAdapter):
       registry_id = "acme.sot"          # product identity, dotted
       product = "Acme SoT"
       transport_name = "rest"           # rest|graphql|json-rpc|xml-rpc|swis|file
       profiles = ("core",)
       version_range = ">=2.0,<3.0"      # tested/documented range
       implementation_state = ImplementationState.EXPERIMENTAL
       docs_url = "https://docs.acme.example/api/"
       ENTITY_PATHS = {"site": "api/sites", "device": "api/devices"}
       DEFAULT_MAPPING = {               # dict form of the YAML DSL,
           "mapping_version": 1,         # validated by the same loader
           "adapter": "acme.sot",
           "model_version": "0.1.0",
           "entities": {
               "device": {
                   "fields": {
                       "hostname": "name",
                       "state": {"canonical": "status",
                                 "enum": {"up": "active", "down": "inactive"}},
                   },
               },
           },
       }
   ```

   Override `health()` (version detection, refuse untested majors),
   auth/pagination hooks and any non-CRUD operations your vendor needs.
   The write gate, origin-pinning, trichotomy and custom-field handling
   are inherited — do not bypass them.
3. **Register it** in `src/netsot/registry.py` (`MANIFESTS`, honest
   state + verification tier) and add a `netsot.adapters` entry point
   in `pyproject.toml`.
4. **Contract tests** in `tests/` with `httpx.MockTransport` fixtures
   shaped from the official docs (cite the doc section): list/get
   normalization, create/update behind the write gate (refused without
   opt-in, zero requests sent), auth header shape, 401 mapping.
   Label the tier `docs_synthetic` until you have recorded/live evidence.
5. **Regenerate the matrix** (`python scripts/capability_matrix.py`),
   update `viewer/index.html` and `docs/vendors.md`, run the full suite.

## Project layout

```text
src/netsot/
  __init__.py      public API (AdapterConfig, create_adapter, make_sync, errors…)
  models.py        canonical entities (core/DCIM/DDI/CMDB), Ref, ListResult
  adapter.py       BaseAdapter interface (health/capabilities/CRUD/bulk/raw)
  registry.py      28 product manifests, explicit create_adapter() selection
  config.py        AdapterConfig + Timeouts (no hardcoded values)
  capabilities.py  verification tiers, update/bulk/pagination semantics
  mapping.py       YAML normalization engine + custom fields + reverse proof
  transport.py     origin-pinned httpx transport, retry/429 rules
  sync_facade.py   loop-safe make_sync() portal
  identity.py      scoped natural keys + identity-mapping store interface
  errors.py        typed exception tree
  adapters/        one class per product (netbox.py, nautobot.py, …,
                   generic.py, file_adapter.py, _common.py shared bases)
  api/             optional FastAPI service (netsot[api])
examples/mappings/ netbox.yaml · nautobot.yaml · generic.yaml
docs/vendors.md    per-vendor API provenance + assumptions (docs/vendors/ fragments)
viewer/index.html  viewing-only dashboard (also GET /viewer)
scripts/capability_matrix.py   regenerates the matrix above from code
tests/             contract tests per adapter group + mapping/registry/API
CAPTURE-LOG.md     live-verification capture log (owed, see below)
```

## Tests

```bash
python -m venv .venv && .venv/bin/pip install -e ".[dev,api]"
.venv/bin/pytest -q
```

Contract tests cover: normalization round-trips, PATCH trichotomy and
custom-field clearing/wipe-preservation, cross-origin pagination
refusal (auth never leaks), POST no-retry, 401/403/404/412/429 mapping,
pagination completeness, version refusal, YAML validation/reverse
proof/collisions/atomic activation, registry honesty (scaffolds expose
no operations), write gates, sync facade inside a running loop, and
the API service. Mock-contract green ≠ vendor conformance — see tiers.

## Roadmap / limitations (honest)

- **Live verification owed:** NetBox (lab instance + packet-capture
  log in `CAPTURE-LOG.md`), then Nautobot; YAML DSL schema freezes only
  after both validate live. Other vendors upgrade tier only with
  recorded/live evidence.
- **Scaffolds:** EfficientIP SOLIDserver and openDCIM need
  operator-supplied API documentation to implement honestly.
- **Experimental:** Generic REST, Infrahub, BMC Helix, SolarWinds,
  OpUtils, Lansweeper, TeemIP, GestióIP, UCMDB, netTerrain — documented
  endpoints only, assumptions flagged in `docs/vendors.md`.
- **Not in this release:** sync planner (diff/plan/apply/journal),
  mirror/delete reconciliation, cables/termination graph, natural-key
  ref resolution on write (numeric `external_id` refs today),
  PyPI publishing.
- Canonical model is versioned (`model_version 0.1.0`) and provisional
  until a second adapter validates it live.

## License

Proprietary — see `pyproject.toml` (`license = { text = "Proprietary -
see README" }`). No license is granted by publication of this repository
unless the owner adds one; contact the owner for use terms.
