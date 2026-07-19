from __future__ import annotations

import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Callable

from app.domain.enums import EventType, InstanceState
from app.domain.events import Event
from app.domain.models import BankStatementMock, utcnow
from app.domain.ports import UnitOfWork
from app.domain.state_machine import apply_event


@dataclass
class ReconciliationResult:
    reconciled: list[str]
    """Instance IDs newly moved to RECONCILED this sweep."""
    unmatched_bank_rows: list[str]
    """BankStatementMock IDs with no matching instance — flagged, not merged."""


class ReconciliationService:
    """Manual-trigger sweep (an ops-view button, not a background job) that
    compares DISBURSED instances against BankStatementMock rows — the mock
    'external truth' — and either confirms a match or flags a mismatch.
    Never silently drops or auto-merges an unmatched bank row."""

    def __init__(self, uow_factory: Callable[[], UnitOfWork]):
        self._uow_factory = uow_factory

    def run_sweep(self) -> ReconciliationResult:
        reconciled: list[str] = []

        with self._uow_factory() as uow:
            disbursed = uow.instances.list_by_state(InstanceState.DISBURSED)
            matches = {
                stmt.instance_id: stmt
                for stmt in uow.bank_statements.list_all()
                if stmt.instance_id is not None
            }
            unmatched_rows = [row.id for row in uow.bank_statements.list_unmatched()]

        for instance in disbursed:
            stmt = matches.get(instance.id)
            with self._uow_factory() as uow:
                fresh = uow.instances.get(instance.id)
                if stmt is not None:
                    result = apply_event(
                        fresh, Event(EventType.RECONCILE_MATCHED, external_ref=stmt.external_ref)
                    )
                    reconciled.append(fresh.id)
                else:
                    result = apply_event(fresh, Event(EventType.RECONCILE_MISMATCH))
                uow.ledger.append(result.ledger_entries)
                uow.instances.save(result.instance)

        return ReconciliationResult(reconciled=reconciled, unmatched_bank_rows=unmatched_rows)

    def inject_unmatched_bank_row(self, amount: Decimal) -> BankStatementMock:
        """Chaos action: simulates a bank-side duplicate or an out-of-band
        manual payment — a BankStatementMock row with no matching instance,
        the case the reconciliation sweep must flag rather than ignore."""
        row = BankStatementMock(
            id=str(uuid.uuid4()),
            instance_id=None,
            amount=amount,
            external_ref=f"phantom_{uuid.uuid4().hex[:8]}",
            timestamp=utcnow(),
        )
        with self._uow_factory() as uow:
            uow.bank_statements.add(row)
        return row
