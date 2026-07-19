from __future__ import annotations

import threading

from app.domain.ports import CyclePort


class InMemoryCycleClock(CyclePort):
    """A monotonically increasing "YYYY-MM" counter, starting one period
    before `start`. First call to current_cycle() before any advance()
    still returns a stable value so seed data / dashboards have something
    to show before the first live "Advance cycle" click."""

    def __init__(self, start_year: int = 2026, start_month: int = 8):
        self._lock = threading.Lock()
        self._year = start_year
        self._month = start_month

    def current_cycle(self) -> str:
        return f"{self._year:04d}-{self._month:02d}"

    def advance(self) -> str:
        with self._lock:
            self._month += 1
            if self._month > 12:
                self._month = 1
                self._year += 1
            return self.current_cycle()
