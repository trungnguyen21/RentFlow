from __future__ import annotations

from app.domain.ports import ChaosControlPort


class ChaosService:
    """Thin, intention-revealing facade over ChaosControlPort for the ops
    API — keeps the router from depending on the raw port's boolean-toggle
    shape directly."""

    def __init__(self, chaos: ChaosControlPort):
        self._chaos = chaos

    def set_card_fail(self, request_id: str, enabled: bool) -> None:
        self._chaos.set_card_fail(request_id, enabled)

    def set_disbursement_bounce(self, request_id: str, enabled: bool) -> None:
        self._chaos.set_disbursement_bounce(request_id, enabled)

    def set_disbursement_bad_info(self, request_id: str, enabled: bool) -> None:
        self._chaos.set_disbursement_bad_info(request_id, enabled)

    def snapshot(self, request_id: str) -> dict:
        return {
            "card_fail": self._chaos.is_card_fail(request_id),
            "disbursement_bounce": self._chaos.is_disbursement_bounce(request_id),
            "disbursement_bad_info": self._chaos.is_disbursement_bad_info(request_id),
        }
