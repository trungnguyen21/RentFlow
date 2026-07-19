"""Translates between ORM rows (SQLAlchemy, infrastructure-owned) and domain
dataclasses (framework-free). Keeping this translation in one place is what
lets the domain layer stay ignorant of SQLAlchemy entirely."""
from __future__ import annotations

from app.domain.enums import Account, InstanceState, RequestStatus
from app.domain.models import BankStatementMock, LedgerEntry, RentRequest, RequestInstance

from .db import BankStatementMockRow, LedgerEntryRow, RentRequestRow, RequestInstanceRow


def request_to_domain(row: RentRequestRow) -> RentRequest:
    return RentRequest(
        id=row.id,
        landlord_id=row.landlord_id,
        renter_id=row.renter_id,
        amount=row.amount,
        due_day=row.due_day,
        status=RequestStatus(row.status),
        created_at=row.created_at,
    )


def request_to_row(domain: RentRequest) -> RentRequestRow:
    return RentRequestRow(
        id=domain.id,
        landlord_id=domain.landlord_id,
        renter_id=domain.renter_id,
        amount=domain.amount,
        due_day=domain.due_day,
        status=domain.status.value,
        created_at=domain.created_at,
    )


def instance_to_domain(row: RequestInstanceRow) -> RequestInstance:
    return RequestInstance(
        id=row.id,
        request_id=row.request_id,
        cycle_period=row.cycle_period,
        idempotency_key=row.idempotency_key,
        amount_snapshot=row.amount_snapshot,
        state=InstanceState(row.state),
        retry_count_charge=row.retry_count_charge,
        retry_count_disbursement=row.retry_count_disbursement,
        failure_reason=row.failure_reason,
        needs_review=row.needs_review,
        review_note=row.review_note,
        torn=row.torn,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def apply_instance_to_row(domain: RequestInstance, row: RequestInstanceRow) -> None:
    row.request_id = domain.request_id
    row.cycle_period = domain.cycle_period
    row.idempotency_key = domain.idempotency_key
    row.amount_snapshot = domain.amount_snapshot
    row.state = domain.state.value
    row.retry_count_charge = domain.retry_count_charge
    row.retry_count_disbursement = domain.retry_count_disbursement
    row.failure_reason = domain.failure_reason
    row.needs_review = domain.needs_review
    row.review_note = domain.review_note
    row.torn = domain.torn
    row.updated_at = domain.updated_at


def ledger_to_domain(row: LedgerEntryRow) -> LedgerEntry:
    return LedgerEntry(
        id=row.id,
        instance_id=row.instance_id,
        account=Account(row.account),
        debit=row.debit,
        credit=row.credit,
        note=row.note,
        resulting_state=InstanceState(row.resulting_state),
        timestamp=row.timestamp,
    )


def ledger_to_row(domain: LedgerEntry) -> LedgerEntryRow:
    return LedgerEntryRow(
        id=domain.id,
        instance_id=domain.instance_id,
        account=domain.account.value,
        debit=domain.debit,
        credit=domain.credit,
        note=domain.note,
        resulting_state=domain.resulting_state.value,
        timestamp=domain.timestamp,
    )


def bank_statement_to_domain(row: BankStatementMockRow) -> BankStatementMock:
    return BankStatementMock(
        id=row.id,
        instance_id=row.instance_id,
        amount=row.amount,
        external_ref=row.external_ref,
        timestamp=row.timestamp,
    )


def bank_statement_to_row(domain: BankStatementMock) -> BankStatementMockRow:
    return BankStatementMockRow(
        id=domain.id,
        instance_id=domain.instance_id,
        amount=domain.amount,
        external_ref=domain.external_ref,
        timestamp=domain.timestamp,
    )
