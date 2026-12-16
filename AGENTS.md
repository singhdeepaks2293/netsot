# AGENTS.md — netsot

Guidance for any AI agent or contributor. Keep this file under 200 lines.
Detail lives in `README.md` and `docs/vendors.md` — read them before
changing an adapter, the canonical model, or the capability matrix.

## What netsot is

Reusable Python module (library + optional FastAPI service + viewing-only
HTML dashboard): vendor-native APIs of Network Source-of-Truth systems,
normalized into one canonical model and back (normalise ⇄ denormalise).
One adapter class per product, explicit registry selection, YAML-based
normalization with user custom fields. netsot stores nothing — the vendor
system remains the SoT; the consuming project owns planning and authority.

## Repo map

- `src/netsot/models.py`, `identity.py` — canonical entities and `Ref`s
  (entity type + external id / natural key, never nested vendor blobs).
- `src/netsot/adapter.py`, `capabilities.py`, `registry.py` — adapter base,
  capability declarations, explicit product registry.
- `src/netsot/adapters/` — one class per product (Groups A–D + generic
  REST + file CSV/YAML). Entry points declared in `pyproject.toml`.
- `src/netsot/mapping.py`, `config.py`, `transport.py`, `errors.py` —
  YAML normalization engine, config, transport, error shapes.
- `src/netsot/api/` — optional FastAPI service (`netsot[api]` extra).
- `viewer/index.html` — viewing-only dashboard. Never add writes to it.
- `examples/` — incl. sync-to-database example and mapping YAML.
- `docs/vendors.md`, `docs/vendors/` — per-vendor provenance.
- `CAPTURE-LOG.md` — packet-capture evidence log for live verification.
- `tests/` — mock-contract tests per group plus mapping/registry/transport.

## Build and test

```bash
python -m venv .venv
.venv/bin/pip install -e ".[dev,api]"   # dev = pytest etc.; includes yaml
.venv/bin/pytest -q
python scripts/capability_matrix.py     # regenerate matrix after changes
```

Python >= 3.11. Core deps are pydantic + httpx only; YAML and API are
extras — do not make them mandatory.

## Non-negotiable rules

1. **Registry ≠ implemented ≠ verified ≠ production-auth.** A registered
   adapter is not a verified adapter. Every adapter declares transport,
   version range, profiles, per-entity operations, update/bulk semantics,
   consistency model, and verification tier. No fake support claims.
2. **docs_synthetic is read-only by default.** Mock-contract fixtures
   shaped from official docs do not prove a live system. Writes need
   explicit opt-in (`allow_unverified_writes=True`); sync push/mirror is
   barred for unverified adapters. Dry-run first, always.
3. **Real or honestly labelled.** Simulated/mock behaviour is never
   presented as real. Scaffolds with insufficient docs (tier `none`)
   expose no fabricated operations.
4. **Capability matrix, loud failure.** Unsupported entity/operation/
   field combinations fail loudly with a clear error — never silently
   drop, guess, or fall back to another product/transport. Registry IDs
   are product identities (`infoblox.nios` ≠ `infoblox.bloxone`); unknown
   IDs fail, never guess.
5. **Canonical ⇄ vendor, both directions proven.** Normalization changes
   need reverse-mapping (denormalise) tests. Custom fields are
   source-scoped: unknown fields read-only, write-rejected; dict-valued
   custom fields must survive PATCH round-trips.
6. **Adapters do primitives + normalization only.** Sync planning
   (diff/plan/apply), authority, and tombstone/mass-delete policy belong
   to the consuming project, not this library. The YAML engine does
   normalization only; transport/auth/pagination/errors are hand-coded
   per vendor class.
7. **Secrets by reference only.** Never hardcode, commit, log, or echo a
   credential value. Config carries references (env var names), never
   values. No hardcoded hosts, IDs, or vendor quirks as magic constants —
   data and capability declarations drive behaviour.
8. **YAML is untrusted input.** Safe loading only, atomic writes, no
   arbitrary object construction, validate before apply.

## Workflow

- Plan first; separate "verified" from "to verify" in every plan/report.
- Design changes the owner routes to reviewers need unanimous
  three-reviewer agreement before code.
- Parent verifies (full test suite + matrix regeneration) before push.
  Small logical commits; one change per commit.
- Live verification means a real instance plus packet capture, logged in
  `CAPTURE-LOG.md` (symptom, evidence, root cause, fix, verification
  capture). A green mock-contract suite is not live verification.
- Document finished work step-by-step in simple language so the owner
  can replicate it.
- Update README capability matrix and `docs/vendors.md` provenance in the
  same change as any adapter/capability change.

## Deterministic hooks

Rules that must never break are enforced by `scripts/hooks/check.py`
(stdlib only, no network), not left to prose:

- `--staged` — blocks staged credential material (private keys, tokens,
  hardcoded password/secret assignments) and forbidden files
  (`.env`, `*.pass`, `*.pem`, `*.key`).
- `--docker-copy` — every Dockerfile COPY source must exist; embedded
  `include_str!` files (if any) must be in the COPY set.
- `--agents` — this file stays ≤200 lines; `CLAUDE.md` imports it.
- `--pretooluse` — Claude Code hook (`.claude/settings.json`): blocks
  commands that echo credentials or write `credential.helper` into
  `.git/config`; after edits it re-runs the COPY/AGENTS checks.

Install the git hook once per clone:
`git config core.hooksPath scripts/hooks`. Run manually any time:
`python3 scripts/hooks/check.py --all`.

## Gotchas

- NetBox adapter is a Phase-0 exemption: it does not yet enforce the
  docs_synthetic write gate. Do not copy that pattern into new adapters.
- Live NetBox/Nautobot YAML verification of this package is still owed —
  do not claim it. PeeringDB list/get is the only `live` tier so far.
- Bulk/upsert semantics differ per vendor (e.g. PUT=merge vs replace);
  declare them in capabilities, never assume REST uniformity.
- Partial pulls must abort sync examples; mirror-delete stays off and
  mass-delete guards stay on in examples.
- No mTLS in code today — do not document it as available.
