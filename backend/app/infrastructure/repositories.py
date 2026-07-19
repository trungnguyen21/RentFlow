from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.domain.enums import InstanceState
from app.domain.models import BankStatementMock, LedgerEntry, RentRequest, RequestInstance
from app.domain.ports import (
    BankStatementRepository,
    LedgerRepository,
    RentRequestRepository,
    RequestInstanceRepository,
)

from .db import BankStatementMockRow, LedgerEntryRow, RentRequestRow, RequestInstanceRow
from .mappers import (
    apply_instance_to_row,
    bank_statement_to_domain,
    bank_statement_to_row,
    instance_to_domain,
    ledger_to_domain,
    ledger_to_row,
    request_to_domain,
    request_to_row,
)


class SqlAlchemyRentRequestRepository(RentRequestRepository):
    def __init__(self, session: Session):
        self._session = session

    def add(self, request: RentRequest) -> None:
        self._session.add(request_to_row(request))
        self._session.commit()

    def get(self, request_id: str) -> RentRequest | None:
        row = self._session.get(RentRequestRow, request_id)
        return request_to_domain(row) if row else None

    def list_active(self) -> list[RentRequest]:
        stmt = select(RentRequestRow).where(RentRequestRow.status == "active")
        rows = self._session.execute(stmt).scalars().all()
        return [request_to_domain(r) for r in rows]

    def list_all(self) -> list[RentRequest]:
        rows = self._session.execute(select(RentRequestRow)).scalars().all()
        return [request_to_domain(r) for r in rows]


class SqlAlchemyRequestInstanceRepository(RequestInstanceRepository):
    def __init__(self, session: Session):
        self._session = session

    def get_or_create(
        self, request_id: str, cycle_period: str, idempotency_key: str, amount_snapshot
    ) -> tuple[RequestInstance, bool]:
        existing = self._session.execute(
            select(RequestInstanceRow).where(
                RequestInstanceRow.idempotency_key == idempotency_key
            )
        ).scalar_one_or_none()
        if existing is not None:
            return instance_to_domain(existing), False

        import uuid

        now = datetime.now(timezone.utc)
        new_row = RequestInstanceRow(
            id=str(uuid.uuid4()),
            request_id=request_id,
            cycle_period=cycle_period,
            idempotency_key=idempotency_key,
            amount_snapshot=amount_snapshot,
            state=InstanceState.SCHEDULED.value,
            retry_count_charge=0,
            retry_count_disbursement=0,
            failure_reason=None,
            needs_review=False,
            review_note=None,
            torn=False,
            created_at=now,
            updated_at=now,
        )
        self._session.add(new_row)
        try:
            self._session.commit()
        except IntegrityError:
            # The UNIQUE constraint on idempotency_key is the real guarantee
            # here: if a concurrent caller won the race and inserted first,
            # this rolls back and returns their row instead of erroring —
            # the caller can't tell "first call" from "lost the race".
            self._session.rollback()
            existing = self._session.execute(
                select(RequestInstanceRow).where(
                    RequestInstanceRow.idempotency_key == idempotency_key
                )
            ).scalar_one()
            return instance_to_domain(existing), False

        return instance_to_domain(new_row), True

    def get(self, instance_id: str) -> RequestInstance | None:
        row = self._session.get(RequestInstanceRow, instance_id)
        return instance_to_domain(row) if row else None

    def save(self, instance: RequestInstance) -> None:
        row = self._session.get(RequestInstanceRow, instance.id)
        if row is None:
            raise ValueError(f"No RequestInstance row with id={instance.id} to update")
        apply_instance_to_row(instance, row)
        self._session.commit()

    def list_for_request(self, request_id: str) -> list[RequestInstance]:
        stmt = select(RequestInstanceRow).where(RequestInstanceRow.request_id == request_id)
        rows = self._session.execute(stmt).scalars().all()
        return [instance_to_domain(r) for r in rows]

    def list_all(self) -> list[RequestInstance]:
        rows = self._session.execute(select(RequestInstanceRow)).scalars().all()
        return [instance_to_domain(r) for r in rows]

    def list_by_state(self, state) -> list[RequestInstance]:
        stmt = select(RequestInstanceRow).where(RequestInstanceRow.state == state.value)
        rows = self._session.execute(stmt).scalars().all()
        return [instance_to_domain(r) for r in rows]


class SqlAlchemyLedgerRepository(LedgerRepository):
    def __init__(self, session: Session):
        self._session = session

    def append(self, entries: list[LedgerEntry]) -> None:
        for entry in entries:
            self._session.add(ledger_to_row(entry))
        self._session.commit()

    def list_for_instance(self, instance_id: str) -> list[LedgerEntry]:
        stmt = select(LedgerEntryRow).where(LedgerEntryRow.instance_id == instance_id)
        rows = self._session.execute(stmt).scalars().all()
        return [ledger_to_domain(r) for r in rows]

    def list_all(self) -> list[LedgerEntry]:
        stmt = select(LedgerEntryRow).order_by(LedgerEntryRow.timestamp)
        rows = self._session.execute(stmt).scalars().all()
        return [ledger_to_domain(r) for r in rows]


class SqlAlchemyBankStatementRepository(BankStatementRepository):
    def __init__(self, session: Session):
        self._session = session

    def add(self, row: BankStatementMock) -> None:
        self._session.add(bank_statement_to_row(row))
        self._session.commit()

    def list_unmatched(self) -> list[BankStatementMock]:
        stmt = select(BankStatementMockRow).where(BankStatementMockRow.instance_id.is_(None))
        rows = self._session.execute(stmt).scalars().all()
        return [bank_statement_to_domain(r) for r in rows]

    def find_for_instance(self, instance_id: str) -> BankStatementMock | None:
        stmt = select(BankStatementMockRow).where(
            BankStatementMockRow.instance_id == instance_id
        )
        row = self._session.execute(stmt).scalar_one_or_none()
        return bank_statement_to_domain(row) if row else None

    def list_all(self) -> list[BankStatementMock]:
        rows = self._session.execute(select(BankStatementMockRow)).scalars().all()
        return [bank_statement_to_domain(r) for r in rows]
