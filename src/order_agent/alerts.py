"""Alerting: console and log file, with throttling. Never blocks a request."""

import logging
import sys
import threading
import time
from dataclasses import dataclass
from typing import Callable, Protocol

_log = logging.getLogger("order_agent.alerts_internal")


@dataclass(frozen=True)
class AlertEvent:
    kind: str  # "kill_switch", "token_budget" or "role_denied"
    user: str
    role: str
    reason: str
    timestamp: float


class Alerter(Protocol):
    def send(self, event: AlertEvent) -> None: ...


class LogAlerter:
    def __init__(self, log_path: str | None = "alerts.log"):
        self._logger = logging.getLogger(f"order_agent.alerts.{id(self)}")
        self._logger.setLevel(logging.WARNING)
        self._logger.propagate = False
        fmt = logging.Formatter("%(asctime)s ALERT %(message)s")
        console = logging.StreamHandler(sys.stderr)
        console.setFormatter(fmt)
        self._logger.addHandler(console)
        if log_path:
            file_handler = logging.FileHandler(log_path)
            file_handler.setFormatter(fmt)
            self._logger.addHandler(file_handler)

    def send(self, event: AlertEvent) -> None:
        self._logger.warning(
            "kind=%s user=%s role=%s reason=%s",
            event.kind,
            event.user,
            event.role,
            event.reason,
        )


class ThrottledAlerter:
    """Forwards role_denied always; other kinds at most once per window per user."""

    def __init__(
        self,
        inner: Alerter,
        window_seconds: int = 3600,
        clock: Callable[[], float] = time.time,
    ):
        self._inner = inner
        self._window = window_seconds
        self._clock = clock
        self._last: dict[tuple[str, str], float] = {}
        self._lock = threading.Lock()

    def send(self, event: AlertEvent) -> None:
        if event.kind != "role_denied":
            now = self._clock()
            with self._lock:
                last = self._last.get((event.kind, event.user))
                if last is not None and now - last < self._window:
                    return
                self._last[(event.kind, event.user)] = now
        try:
            self._inner.send(event)
        except Exception:
            _log.exception("alert delivery failed")
