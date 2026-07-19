from __future__ import annotations

import threading

from app.domain.ports import ChaosControlPort


class InMemoryChaosControl(ChaosControlPort):
    """Per-request, persistent (stays on until explicitly cleared) failure
    toggles. In-memory is fine here: chaos flags are demo/ops state, not
    financial record, so they don't need to survive a process restart."""

    def __init__(self):
        self._lock = threading.Lock()
        self._card_fail: set[str] = set()
        self._disbursement_bounce: set[str] = set()
        self._disbursement_bad_info: set[str] = set()

    def set_card_fail(self, request_id: str, enabled: bool) -> None:
        with self._lock:
            (self._card_fail.add if enabled else self._card_fail.discard)(request_id)

    def is_card_fail(self, request_id: str) -> bool:
        return request_id in self._card_fail

    def set_disbursement_bounce(self, request_id: str, enabled: bool) -> None:
        with self._lock:
            (
                self._disbursement_bounce.add
                if enabled
                else self._disbursement_bounce.discard
            )(request_id)

    def is_disbursement_bounce(self, request_id: str) -> bool:
        return request_id in self._disbursement_bounce

    def set_disbursement_bad_info(self, request_id: str, enabled: bool) -> None:
        with self._lock:
            (
                self._disbursement_bad_info.add
                if enabled
                else self._disbursement_bad_info.discard
            )(request_id)

    def is_disbursement_bad_info(self, request_id: str) -> bool:
        return request_id in self._disbursement_bad_info

    def snapshot(self, request_id: str) -> dict:
        return {
            "card_fail": self.is_card_fail(request_id),
            "disbursement_bounce": self.is_disbursement_bounce(request_id),
            "disbursement_bad_info": self.is_disbursement_bad_info(request_id),
        }
