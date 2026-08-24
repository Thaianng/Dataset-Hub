"""Small process-local caches with strict byte and idle-time bounds."""

import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from typing import Generic, TypeVar

Value = TypeVar("Value")


@dataclass(frozen=True)
class CacheEntry(Generic[Value]):
    value: Value
    size_bytes: int
    accessed_at: float


class BoundedTtlCache(Generic[Value]):
    def __init__(self, capacity_bytes: int, ttl_seconds: float) -> None:
        self._capacity_bytes = capacity_bytes
        self._ttl_seconds = ttl_seconds
        self._size_bytes = 0
        self._entries: OrderedDict[str, CacheEntry[Value]] = OrderedDict()
        self._lock = threading.Lock()

    def _remove(self, key: str) -> None:
        entry = self._entries.pop(key)
        self._size_bytes -= entry.size_bytes

    def _purge_expired(self, now: float) -> None:
        expired = [
            key
            for key, entry in self._entries.items()
            if now - entry.accessed_at >= self._ttl_seconds
        ]
        for key in expired:
            self._remove(key)

    def _expire_if_stale(self, key: str) -> None:
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return
            if time.monotonic() - entry.accessed_at >= self._ttl_seconds:
                self._remove(key)

    def _schedule_expiry(self, key: str) -> None:
        timer = threading.Timer(self._ttl_seconds, self._expire_if_stale, args=(key,))
        timer.daemon = True
        timer.start()

    def get_or_load(
        self,
        key: str,
        loader: Callable[[], Value],
        size_of: Callable[[Value], int],
    ) -> Value:
        now = time.monotonic()
        with self._lock:
            self._purge_expired(now)
            cached = self._entries.get(key)
            if cached is not None:
                self._entries.move_to_end(key)
                self._entries[key] = CacheEntry(cached.value, cached.size_bytes, now)
                self._schedule_expiry(key)
                return cached.value

        value = loader()
        value_size = size_of(value)
        if value_size > self._capacity_bytes:
            return value

        with self._lock:
            now = time.monotonic()
            self._purge_expired(now)
            existing = self._entries.get(key)
            if existing is not None:
                self._entries.move_to_end(key)
                return existing.value
            while self._entries and self._size_bytes + value_size > self._capacity_bytes:
                self._remove(next(iter(self._entries)))
            self._entries[key] = CacheEntry(value, value_size, now)
            self._size_bytes += value_size
            self._entries.move_to_end(key)
            self._schedule_expiry(key)
        return value
