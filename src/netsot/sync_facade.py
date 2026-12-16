"""Loop-safe sync facade: one dedicated background loop thread (portal),
never asyncio.run per call. Safe to call from sync code AND from inside a
running event loop (the coroutine runs on the portal loop, not the caller's).
"""
from __future__ import annotations

import asyncio
import threading
from typing import Any


class SyncPortal:
    def __init__(self):
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(
            target=self._run, name="netsot-sync-portal", daemon=True)
        self._thread.start()

    def _run(self):
        asyncio.set_event_loop(self._loop)
        self._loop.run_forever()

    def run(self, coro) -> Any:
        fut = asyncio.run_coroutine_threadsafe(coro, self._loop)
        return fut.result()

    def close(self):
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(timeout=5)
        self._loop.close()


class SyncAdapter:
    """Synchronous wrapper around any async BaseAdapter."""

    def __init__(self, adapter):
        self._adapter = adapter
        self._portal = SyncPortal()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        try:
            self._portal.run(self._adapter.aclose())
        finally:
            self._portal.close()

    def health(self):
        return self._portal.run(self._adapter.health())

    def capabilities(self):
        return self._adapter.capabilities()

    def get(self, entity_type, external_id):
        return self._portal.run(self._adapter.get(entity_type, external_id))

    def list(self, entity_type, filters=None):
        return self._portal.run(self._adapter.list(entity_type, filters))

    def search(self, entity_type, query):
        return self._portal.run(self._adapter.search(entity_type, query))

    def create(self, entity_type, entity):
        return self._portal.run(self._adapter.create(entity_type, entity))

    def update(self, entity_type, external_id, patch):
        return self._portal.run(self._adapter.update(entity_type, external_id, patch))

    def delete(self, entity_type, external_id, *, confirm=False, dry_run=False):
        return self._portal.run(
            self._adapter.delete(entity_type, external_id,
                                 confirm=confirm, dry_run=dry_run))


def make_sync(adapter) -> SyncAdapter:
    return SyncAdapter(adapter)
