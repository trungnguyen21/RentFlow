from __future__ import annotations

from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, ConfigDict


def _decimal_str(v: Decimal) -> str:
    return format(v, "f")


class CreateRentRequestIn(BaseModel):
    landlord_id: str
    renter_id: str
    amount: Decimal


class RentRequestOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    landlord_id: str
    renter_id: str
    amount: str
    due_day: int
    status: str
    created_at: str

    @staticmethod
    def from_domain(r) -> "RentRequestOut":
        return RentRequestOut(
            id=r.id,
            landlord_id=r.landlord_id,
            renter_id=r.renter_id,
            amount=_decimal_str(r.amount),
            due_day=r.due_day,
            status=r.status.value,
            created_at=r.created_at.isoformat(),
        )


class RequestInstanceOut(BaseModel):
    id: str
    request_id: str
    cycle_period: str
    idempotency_key: str
    amount_snapshot: str
    state: str
    retry_count_charge: int
    retry_count_disbursement: int
    failure_reason: Optional[str]
    needs_review: bool
    review_note: Optional[str]
    torn: bool
    created_at: str
    updated_at: str

    @staticmethod
    def from_domain(i) -> "RequestInstanceOut":
        return RequestInstanceOut(
            id=i.id,
            request_id=i.request_id,
            cycle_period=i.cycle_period,
            idempotency_key=i.idempotency_key,
            amount_snapshot=_decimal_str(i.amount_snapshot),
            state=i.state.value,
            retry_count_charge=i.retry_count_charge,
            retry_count_disbursement=i.retry_count_disbursement,
            failure_reason=i.failure_reason,
            needs_review=i.needs_review,
            review_note=i.review_note,
            torn=i.torn,
            created_at=i.created_at.isoformat(),
            updated_at=i.updated_at.isoformat(),
        )


class LedgerEntryOut(BaseModel):
    id: str
    instance_id: str
    account: str
    debit: Optional[str]
    credit: Optional[str]
    note: str
    resulting_state: str
    timestamp: str

    @staticmethod
    def from_domain(e) -> "LedgerEntryOut":
        return LedgerEntryOut(
            id=e.id,
            instance_id=e.instance_id,
            account=e.account.value,
            debit=_decimal_str(e.debit) if e.debit is not None else None,
            credit=_decimal_str(e.credit) if e.credit is not None else None,
            note=e.note,
            resulting_state=e.resulting_state.value,
            timestamp=e.timestamp.isoformat(),
        )


class BankStatementOut(BaseModel):
    id: str
    instance_id: Optional[str]
    amount: str
    external_ref: str
    timestamp: str

    @staticmethod
    def from_domain(b) -> "BankStatementOut":
        return BankStatementOut(
            id=b.id,
            instance_id=b.instance_id,
            amount=_decimal_str(b.amount),
            external_ref=b.external_ref,
            timestamp=b.timestamp.isoformat(),
        )


class CycleAdvanceOut(BaseModel):
    cycle_period: str
    instances: list[RequestInstanceOut]
    newly_created_instance_ids: list[str]
    failed_request_ids: list[str]


class ChaosToggleIn(BaseModel):
    enabled: bool


class ChaosSnapshotOut(BaseModel):
    request_id: str
    card_fail: bool
    disbursement_bounce: bool
    disbursement_bad_info: bool


class InjectUnmatchedBankRowIn(BaseModel):
    amount: Decimal


class ReconciliationResultOut(BaseModel):
    reconciled_instance_ids: list[str]
    unmatched_bank_row_ids: list[str]
