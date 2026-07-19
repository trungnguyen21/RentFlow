from __future__ import annotations

from app.domain.ports import UnitOfWork

from .repositories import (
    SqlAlchemyBankStatementRepository,
    SqlAlchemyLedgerRepository,
    SqlAlchemyRentRequestRepository,
    SqlAlchemyRequestInstanceRepository,
)


class SqlAlchemyUnitOfWork(UnitOfWork):
    """Opens one SQLAlchemy session per `with` block and wires the four
    repositories to it. Background processing threads open a fresh UoW per
    atomic step (one apply_event + persist), which is what lets each step
    commit independently — the same property that makes crash recovery
    (NFR: Recoverability) meaningful rather than accidental."""

    def __init__(self, session_factory):
        self._session_factory = session_factory
        self.session = None

    def __enter__(self) -> "SqlAlchemyUnitOfWork":
        self.session = self._session_factory()
        self.rent_requests = SqlAlchemyRentRequestRepository(self.session)
        self.instances = SqlAlchemyRequestInstanceRepository(self.session)
        self.ledger = SqlAlchemyLedgerRepository(self.session)
        self.bank_statements = SqlAlchemyBankStatementRepository(self.session)
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.session.close()
