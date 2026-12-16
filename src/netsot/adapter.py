"""Adapter base interface. Adapters do primitives + normalization only;
sync planning lives in a separate layer (Phase 1+), never inside adapters."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from .capabilities import Capabilities
from .config import AdapterConfig
from .errors import NotSupported
from .models import CanonicalModel, ListResult
from .transport import HttpTransport


class BaseAdapter(ABC):
    def __init__(self, config: AdapterConfig, *, transport=None):
        self.config = config
        self.http = HttpTransport(config, transport=transport)

    async def aclose(self):
        await self.http.aclose()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        await self.aclose()

    @abstractmethod
    async def health(self) -> dict[str, Any]: ...

    @abstractmethod
    def capabilities(self) -> Capabilities: ...

    @abstractmethod
    async def get(self, entity_type: str, external_id: str) -> CanonicalModel: ...

    @abstractmethod
    async def list(self, entity_type: str, filters: dict | None = None) -> ListResult: ...

    async def search(self, entity_type: str, query: str) -> ListResult:
        return await self.list(entity_type, {"q": query})

    @abstractmethod
    async def create(self, entity_type: str, entity: CanonicalModel) -> CanonicalModel: ...

    @abstractmethod
    async def update(self, entity_type: str, external_id: str,
                     patch: CanonicalModel) -> CanonicalModel: ...

    @abstractmethod
    async def delete(self, entity_type: str, external_id: str, *,
                     confirm: bool = False, dry_run: bool = False) -> Any: ...

    def validate_local(self, entity_type: str, entity: CanonicalModel) -> None:
        """Local validation only — never a fake server dry-run."""
        return None

    async def replace(self, entity_type: str, external_id: str, entity: CanonicalModel):
        raise NotSupported(
            f"{type(self).__name__} does not offer true replace semantics; "
            "use update() (PATCH). Silent read-modify-write is refused.")

    async def bulk_create(self, entity_type: str, entities: list[CanonicalModel]):
        raise NotSupported(f"bulk_create not supported for {entity_type}")

    async def bulk_update(self, entity_type: str, patches: list[tuple[str, CanonicalModel]]):
        raise NotSupported(f"bulk_update not supported for {entity_type}")

    async def bulk_delete(self, entity_type: str, external_ids: list[str], *,
                          confirm: bool = False):
        raise NotSupported(f"bulk_delete not supported for {entity_type}")

    async def raw_request(self, method: str, path: str, **kw):
        """Escape hatch — still origin-pinned, auth-safe, redacted errors."""
        return await self.http.request_json(method, path, **kw)
