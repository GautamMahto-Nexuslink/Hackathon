"""Tiny in-process cache for aggregate queries, invalidated on any data mutation."""
from __future__ import annotations

import json
import threading
import time
from typing import Any, Callable

_lock = threading.Lock()
_store: dict[str, tuple[float, Any]] = {}
_version = 0
TTL_SECONDS = 3600


def key(*parts: Any) -> str:
    return json.dumps(parts, sort_keys=True, default=str)


def cached(k: str, fn: Callable[[], Any], ttl: int = TTL_SECONDS) -> Any:
    now = time.time()
    with _lock:
        hit = _store.get(k)
        if hit and now - hit[0] < ttl:
            return hit[1]
    val = fn()
    with _lock:
        _store[k] = (now, val)
        if len(_store) > 2000:   # simple bound
            for old in sorted(_store, key=lambda x: _store[x][0])[:500]:
                _store.pop(old, None)
    return val


def invalidate() -> None:
    """Called after every write (e.g. doctor added/updated/deactivated)."""
    global _version
    with _lock:
        _store.clear()
        _version += 1


def version() -> int:
    return _version
