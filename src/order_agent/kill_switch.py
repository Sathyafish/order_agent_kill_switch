"""Request-rate kill switch: sliding window per key, atomic check and record."""

import math
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Callable, Protocol


@dataclass(frozen=True)
class Decision:
    allowed: bool
    count: int
    retry_after: int  # seconds; 0 when allowed


class RateStore(Protocol):
    def check_and_record(self, key: str) -> Decision: ...


class InMemoryRateStore:
    def __init__(
        self,
        limit: int = 5,
        window_seconds: int = 3600,
        clock: Callable[[], float] = time.time,
    ):
        self._limit = limit
        self._window = window_seconds
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def check_and_record(self, key: str) -> Decision:
        with self._lock:
            now = self._clock()
            hits = self._hits.setdefault(key, deque())
            while hits and hits[0] <= now - self._window:
                hits.popleft()
            if len(hits) < self._limit:
                hits.append(now)
                return Decision(True, len(hits), 0)
            retry = max(1, math.ceil(hits[0] + self._window - now))
            return Decision(False, len(hits), retry)
