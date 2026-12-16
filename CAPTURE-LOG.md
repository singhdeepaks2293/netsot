# Capture Log — netsot

Standing owner rule: test protocol/features with packet capture and document
every capture (symptom, evidence, root-cause reasoning, fix, verification
capture). Lab-only per Plan v2.1: owner's own NetBox, synthetic data,
dedicated test credentials, raw pcap never committed, no tokens in logs,
no production TLS interception, no keylog retention, short retention.

## Live NetBox verification — OWED (not yet done)

- Status: NOT DONE. Phase 0 is mock-contract verified only
  (httpx.MockTransport, synthetic fixtures). No live capture exists yet and
  none is claimed.
- Blocked on: owner server NetBox access via the user's terminal/browser tab
  and a dedicated test token (stored in LightVault, never in this repo).
- Planned live run (namespaced, teardown in finally + janitor):
  1. Create test site/device/interface/IP/prefix/VLAN with run-id prefix + tag.
  2. Read back, PATCH (including clear-field cases), list/paginate, delete.
  3. Capture on the lab host during the run; record here: symptom/goal,
     capture evidence (decoded summary), root-cause reasoning if anything
     fails, fix, and a verification capture after the fix.
  4. HTTPS pcap = network evidence; sanitized HTTP trace = application
     evidence. Redact tokens before anything is saved or shared.
- Until this section has a real entry: **live NetBox unverified**.
