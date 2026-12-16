#!/usr/bin/env python3
"""Generate capability matrix (Markdown) from code — never hand-claimed."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from netsot import AdapterConfig
from netsot.registry import create_adapter, list_manifests

def _caps(manifest):
    cfg = AdapterConfig(instance_id="matrix", base_url="https://vendor.example.com",
        options={"entity_paths": {"device": "api/devices"}, "root": "/tmp", "app_id": "netsot", "data_source": "netsot", "site_id": "1", "tql_name": "netsot", "client_name": "netsot"})
    try:
        if manifest.registry_id == "generic.rest":
            from netsot.mapping import load_mapping_yaml
            mapping = load_mapping_yaml(str(Path(__file__).resolve().parents[1] / "examples/mappings/generic.yaml"))
            return create_adapter(manifest.registry_id, cfg, mapping=mapping).capabilities()
        return create_adapter(manifest.registry_id, cfg).capabilities()
    except Exception:
        return None

def main() -> str:
    lines = ["| Registry ID | Product | Transport | State | Verification tier | Profiles | Entities |",
             "|---|---|---|---|---|---|---|"]
    for m in list_manifests():
        caps = _caps(m)
        if caps is not None:
            tier = caps.verification_tier.value
            if caps.verification:
                tier += " (" + ", ".join(f"{k}={v.value}" for k, v in sorted(caps.verification.items())) + ")"
            entities = ", ".join(sorted(caps.operations)) or "— (scaffold)"
            state = caps.implementation_state.value
        else:
            tier, entities, state = m.verification_tier.value, "—", m.implementation_state.value
        lines.append(f"| `{m.registry_id}` | {m.product} | {m.transport} | {state} | {tier} | {', '.join(m.profiles)} | {entities} |")
    lines += ["", "docs_synthetic = mock-contract fixtures shaped from official docs only; read-only by default. live = actually verified against a real/public instance. See docs/vendors.md."]
    return "\n".join(lines)

if __name__ == "__main__":
    print(main())
