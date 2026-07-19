from __future__ import annotations

import uuid

from app.domain.ports import (
    CardChargeError,
    CardProcessorPort,
    ChaosControlPort,
    DisbursementBadInfoError,
    DisbursementBouncedError,
    DisbursementRailPort,
)


class MockCardProcessor(CardProcessorPort):
    """Simulates a card-charge rail. Failure is driven entirely by the
    per-request ChaosControlPort toggle — the mock never fails on its own,
    which keeps the happy path deterministic for the demo."""

    def __init__(self, chaos: ChaosControlPort):
        self._chaos = chaos

    def charge(self, request_id: str, instance_id: str, amount) -> str:
        if self._chaos.is_card_fail(request_id):
            raise CardChargeError(
                f"mock card processor: charge declined for request={request_id}"
            )
        return f"card_ref_{uuid.uuid4().hex[:12]}"


class MockDisbursementRail(DisbursementRailPort):
    """Simulates an e-transfer disbursement rail. `disbursement_bad_info`
    takes priority over `disbursement_bounce` when both are somehow set,
    since bad info is the more specific/terminal failure mode."""

    def __init__(self, chaos: ChaosControlPort):
        self._chaos = chaos

    def disburse(self, request_id: str, instance_id: str, amount) -> str:
        if self._chaos.is_disbursement_bad_info(request_id):
            raise DisbursementBadInfoError(
                f"mock disbursement rail: invalid payout info for request={request_id}"
            )
        if self._chaos.is_disbursement_bounce(request_id):
            raise DisbursementBouncedError(
                f"mock disbursement rail: transfer bounced/timed out for request={request_id}"
            )
        return f"etransfer_ref_{uuid.uuid4().hex[:12]}"
