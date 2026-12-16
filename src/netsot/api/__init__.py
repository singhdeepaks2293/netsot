"""Optional API-as-a-service extra: `pip install netsot[api]`.

Core stays framework-free; this package is the only FastAPI consumer.
Config/credentials come from environment or injected adapter only —
never hardcoded, never returned in any response.

Run:  NETSOT_BASE_URL=https://netbox.example.com NETSOT_TOKEN=... \
      uvicorn netsot.api:app --host 0.0.0.0 --port 8080
Deploy behind your own authentication/TLS; this service holds SoT credentials.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

try:
    from fastapi import Body, FastAPI, Query, Request
    from fastapi.responses import FileResponse, JSONResponse
except ImportError as e:  # import-guard: core works without FastAPI
    raise ImportError(
        "netsot.api requires the api extra: pip install 'netsot[api]'") from e

from ..config import AdapterConfig
from ..errors import NetsotError, NotSupported, OriginViolation, TransportError
from ..models import ENTITY_MODELS, ENTITY_PROFILES, MODEL_VERSION


def adapter_from_env():
    """Explicit adapter selection only (Plan v2.2): NETSOT_ADAPTER is a
    registry id; unknown ids fail loudly, never fall back. Mapping YAML is
    a trusted startup path, validated atomically; never per-request."""
    base_url = os.environ.get("NETSOT_BASE_URL")
    vendor = os.environ.get("NETSOT_ADAPTER", "netbox").lower()
    if not base_url and vendor != "file.csv_yaml":
        return None
    import json as _json
    options = {}
    if os.environ.get("NETSOT_OPTIONS_JSON"):
        options = _json.loads(os.environ["NETSOT_OPTIONS_JSON"])
    if os.environ.get("NETSOT_FILE_ROOT"):
        options.setdefault("root", os.environ["NETSOT_FILE_ROOT"])
    config = AdapterConfig(
        instance_id=os.environ.get("NETSOT_INSTANCE_ID", f"{vendor}-default"),
        base_url=base_url or "https://file.local",
        token=os.environ.get("NETSOT_TOKEN"),
        username=os.environ.get("NETSOT_USERNAME") or None,
        password=os.environ.get("NETSOT_PASSWORD") or None,
        auth_scheme=os.environ.get("NETSOT_AUTH_SCHEME", "Token"),
        additional_origins=tuple(
            o for o in os.environ.get("NETSOT_ADDITIONAL_ORIGINS", "").split(",") if o),
        experimental=os.environ.get("NETSOT_EXPERIMENTAL", "").lower() == "true",
        allow_unverified_writes=(
            os.environ.get("NETSOT_ALLOW_UNVERIFIED_WRITES", "").lower() == "true"),
        mapping_yaml=os.environ.get("NETSOT_MAPPING_YAML") or None,
        options=options,
    )
    from ..registry import create_adapter
    return create_adapter(vendor, config)


def _error_response(e: NetsotError) -> JSONResponse:
    status = e.status or 500
    if isinstance(e, NotSupported):
        status = 501
    elif isinstance(e, (OriginViolation, TransportError)):
        status = 502
    return JSONResponse(status_code=status, content={
        "error": type(e).__name__, "message": e.message, "detail": e.detail})


def _viewer_path() -> Path | None:
    candidates = [os.environ.get("NETSOT_VIEWER_PATH"),
                  Path(__file__).resolve().parents[3] / "viewer" / "index.html",
                  Path.cwd() / "viewer" / "index.html"]
    for c in candidates:
        if c and Path(c).is_file():
            return Path(c)
    return None


def create_app(adapter=None) -> FastAPI:
    app = FastAPI(title="netsot API", version="0.1.0",
                  description="Canonical Network SoT API (adapter-backed). "
                              "Live NetBox unverified yet — see /capabilities.")
    state: dict[str, Any] = {"adapter": adapter}

    def get_adapter():
        if state["adapter"] is None:
            state["adapter"] = adapter_from_env()
        if state["adapter"] is None:
            raise NotSupported(
                "no adapter configured: set NETSOT_BASE_URL (+ NETSOT_TOKEN)")
        return state["adapter"]

    @app.exception_handler(NetsotError)
    async def netsot_error_handler(request: Request, exc: NetsotError):
        return _error_response(exc)

    @app.get("/health")
    async def health():
        try:
            info = await get_adapter().health()
        except NotSupported as e:
            return {"status": "ok", "adapter": None, "note": e.message,
                    "model_version": MODEL_VERSION}
        return {"status": "ok", "adapter": info, "model_version": MODEL_VERSION}

    @app.get("/adapters")
    async def adapters():
        """Capability manifest: every registered product, honest tiers."""
        from ..registry import list_manifests
        return [{"registry_id": m.registry_id, "product": m.product,
                 "transport": m.transport, "profiles": list(m.profiles),
                 "implementation_state": m.implementation_state.value,
                 "verification_tier": m.verification_tier.value,
                 "docs_url": m.docs_url, "notes": m.notes}
                for m in list_manifests()]

    @app.get("/capabilities")
    async def capabilities():
        return get_adapter().capabilities().model_dump(mode="json")

    def _mapping_provenance():
        try:
            adapter = get_adapter()
        except NotSupported:
            return None
        mapping = getattr(adapter, "mapping", None)
        return mapping.provenance() if mapping else None

    @app.get("/model")
    async def model():
        return {
            "model_version": MODEL_VERSION,
            "profiles": ENTITY_PROFILES,
            "entities": {name: sorted(m.model_fields)
                         for name, m in ENTITY_MODELS.items()},
            "patch_trichotomy": "unset=omit/don't touch, explicit null=clear, value=set",
            "mapping": _mapping_provenance(),
        }

    @app.get("/viewer")
    async def viewer():
        p = _viewer_path()
        if p is None:
            return JSONResponse(status_code=404,
                                content={"error": "viewer not found"})
        return FileResponse(p, media_type="text/html")

    def parse(entity_type: str, body: dict):
        model_cls = ENTITY_MODELS.get(entity_type)
        if model_cls is None:
            raise NotSupported(f"unknown entity_type {entity_type!r}")
        # model_validate keeps model_fields_set = keys present in JSON,
        # so explicit null (clear) survives the API boundary intact.
        return model_cls.model_validate(body)

    @app.get("/entities/{entity_type}")
    async def list_entities(entity_type: str, q: str | None = None,
                            limit: int | None = Query(default=None, ge=1, le=1000)):
        filters: dict[str, Any] = {}
        if q:
            filters["q"] = q
        if limit:
            filters["limit"] = limit
        result = await get_adapter().list(entity_type, filters or None)
        return result.model_dump(mode="json")

    @app.get("/entities/{entity_type}/{external_id}")
    async def get_entity(entity_type: str, external_id: str):
        obj = await get_adapter().get(entity_type, external_id)
        return obj.model_dump(mode="json")

    @app.post("/entities/{entity_type}", status_code=201)
    async def create_entity(entity_type: str, body: dict = Body(...)):
        obj = await get_adapter().create(entity_type, parse(entity_type, body))
        return obj.model_dump(mode="json")

    @app.patch("/entities/{entity_type}/{external_id}")
    async def update_entity(entity_type: str, external_id: str,
                            body: dict = Body(...)):
        obj = await get_adapter().update(
            entity_type, external_id, parse(entity_type, body))
        return obj.model_dump(mode="json")

    @app.delete("/entities/{entity_type}/{external_id}")
    async def delete_entity(entity_type: str, external_id: str,
                            confirm: bool = False, dry_run: bool = False):
        return await get_adapter().delete(
            entity_type, external_id, confirm=confirm, dry_run=dry_run)

    return app


# uvicorn entry point: `uvicorn netsot.api:app`
app = create_app()
