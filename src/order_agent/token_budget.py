"""Token-budget kill switch: per-key and global budgets, reserve then settle."""

import math
import threading
import time
from dataclasses import dataclass
from typing import Callable, Protocol


@dataclass(frozen=True)
class Reservation:
    key: str
    tokens: int
    id: int


@dataclass(frozen=True)
class BudgetDecision:
    allowed: bool
    scope: str | None  # "key" or "global" when blocked
    retry_after: int
    reservation: Reservation | None


class TokenStore(Protocol):
    def reserve(self, key: str, tokens: int) -> BudgetDecision: ...

    def settle(self, reservation: Reservation, actual_tokens: int) -> None: ...

    def remaining(self, key: str) -> dict: ...


class InMemoryTokenStore:
    def __init__(
        self,
        per_key_limit: int = 6000,
        per_key_window: int = 3600,
        global_limit: int = 50000,
        global_window: int = 86400,
        clock: Callable[[], float] = time.time,
    ):
        self._key_limit = per_key_limit
        self._key_window = per_key_window
        self._global_limit = global_limit
        self._global_window = global_window
        self._clock = clock
        self._entries: dict[int, list] = {}  # id -> [key, timestamp, tokens]
        self._next_id = 1
        self._lock = threading.Lock()

    def _prune(self, now: float) -> None:
        horizon = now - max(self._key_window, self._global_window)
        for rid in [i for i, e in self._entries.items() if e[1] <= horizon]:
            del self._entries[rid]

    def _in_window(self, now: float, window: int, key: str | None):
        cutoff = now - window
        return [
            e
            for e in self._entries.values()
            if e[1] > cutoff and (key is None or e[0] == key)
        ]

    def _used(self, now: float, window: int, key: str | None) -> int:
        return sum(e[2] for e in self._in_window(now, window, key))

    def _retry_after(
        self, now: float, window: int, limit: int, tokens: int, key: str | None
    ) -> int:
        if tokens > limit:
            return window  # can never fit; report a full window
        entries = sorted(self._in_window(now, window, key), key=lambda e: e[1])
        need = sum(e[2] for e in entries) + tokens - limit
        freed = 0
        for e in entries:
            freed += e[2]
            if freed >= need:
                return max(1, math.ceil(e[1] + window - now))
        return window

    def reserve(self, key: str, tokens: int) -> BudgetDecision:
        with self._lock:
            now = self._clock()
            self._prune(now)
            if self._used(now, self._key_window, key) + tokens > self._key_limit:
                retry = self._retry_after(
                    now, self._key_window, self._key_limit, tokens, key
                )
                return BudgetDecision(False, "key", retry, None)
            if self._used(now, self._global_window, None) + tokens > self._global_limit:
                retry = self._retry_after(
                    now, self._global_window, self._global_limit, tokens, None
                )
                return BudgetDecision(False, "global", retry, None)
            rid = self._next_id
            self._next_id += 1
            self._entries[rid] = [key, now, tokens]
            return BudgetDecision(True, None, 0, Reservation(key, tokens, rid))

    def settle(self, reservation: Reservation, actual_tokens: int) -> None:
        with self._lock:
            entry = self._entries.get(reservation.id)
            if entry is not None:
                entry[2] = actual_tokens
            else:  # reservation already aged out; still record real usage
                self._entries[reservation.id] = [
                    reservation.key,
                    self._clock(),
                    actual_tokens,
                ]

    def remaining(self, key: str) -> dict:
        with self._lock:
            now = self._clock()
            self._prune(now)
            return {
                "key_remaining": self._key_limit
                - self._used(now, self._key_window, key),
                "global_remaining": self._global_limit
                - self._used(now, self._global_window, None),
            }
