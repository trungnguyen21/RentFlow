from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Optional

from .models import BankStatementMock, LedgerEntry, RentRequest, RequestInstance


class RentRequestRepository(ABC):
    @abstractmethod
    def add(self, request: RentRequest) -> None: ...

    @abstractmethod
    def get(self, request_id: str) -> Optional[RentRequest]: ...

    @abstractmethod
    def list_active(self) -> list[RentRequest]: ...

    @abstractmethod
    def list_all(self) -> list[RentRequest]: ...


class RequestInstanceRepository(ABC):
    @abstractmethod
    def get_or_create(
        self, request_id: str, cycle_period: str, idempotency_key: str, amount_snapshot
    ) -> tuple[RequestInstance, bool]:
        """Insert-or-get keyed on the UNIQUE idempotency_key column.

        Returns (instance, created) — `created` is False when a row already
        existed, which is precisely the double-trigger idempotency case.
        """

    @abstractmethod
    def get(self, instance_id: str) -> Optional[RequestInstance]: ...

    @abstractmethod
    def save(self, instance: RequestInstance) -> None:
        """Persist the full current state of an instance (upsert by id)."""

    @abstractmethod
    def list_for_request(self, request_id: str) -> list[RequestInstance]: ...

    @abstractmethod
    def list_all(self) -> list[RequestInstance]: ...

    @abstractmethod
    def list_by_state(self, state) -> list[RequestInstance]: ...


class LedgerRepository(ABC):
    @abstractmethod
    def append(self, entries: list[LedgerEntry]) -> None:
        """Append-only: entries are never updated or deleted once written."""

    @abstractmethod
    def list_for_instance(self, instance_id: str) -> list[LedgerEntry]: ...

    @abstractmethod
    def list_all(self) -> list[LedgerEntry]: ...


class BankStatementRepository(ABC):
    @abstractmethod
    def add(self, row: BankStatementMock) -> None: ...

    @abstractmethod
    def list_unmatched(self) -> list[BankStatementMock]: ...

    @abstractmethod
    def find_for_instance(self, instance_id: str) -> Optional[BankStatementMock]: ...

    @abstractmethod
    def list_all(self) -> list[BankStatementMock]: ...


class CardProcessorPort(ABC):
    """Mock card-charge rail. Failure behavior is controlled per-request via
    ChaosControlPort, not via arguments here — the port only models the real
    external call surface (charge succeeds or raises)."""

    @abstractmethod
    def charge(self, request_id: str, instance_id: str, amount) -> str:
        """Returns an external charge reference on success; raises CardChargeError on failure."""


class DisbursementRailPort(ABC):
    @abstractmethod
    def disburse(self, request_id: str, instance_id: str, amount) -> str:
        """Returns an external transfer reference on success.

        Raises DisbursementBouncedError for a transient bounce/timeout, or
        DisbursementBadInfoError when payout info is invalid.
        """


class ChaosControlPort(ABC):
    """Per-request, persistent failure-mode toggles for the mock rails."""

    @abstractmethod
    def set_card_fail(self, request_id: str, enabled: bool) -> None: ...

    @abstractmethod
    def is_card_fail(self, request_id: str) -> bool: ...

    @abstractmethod
    def set_disbursement_bounce(self, request_id: str, enabled: bool) -> None: ...

    @abstractmethod
    def is_disbursement_bounce(self, request_id: str) -> bool: ...

    @abstractmethod
    def set_disbursement_bad_info(self, request_id: str, enabled: bool) -> None: ...

    @abstractmethod
    def is_disbursement_bad_info(self, request_id: str) -> bool: ...


class UnitOfWork(ABC):
    """One atomic persistence boundary, bundling the repositories that must
    commit together. Services depend on this abstraction (and a factory
    that produces one per logical step) rather than on SQLAlchemy directly,
    so swapping the persistence layer never touches service code."""

    rent_requests: RentRequestRepository
    instances: RequestInstanceRepository
    ledger: LedgerRepository
    bank_statements: BankStatementRepository

    @abstractmethod
    def __enter__(self) -> "UnitOfWork": ...

    @abstractmethod
    def __exit__(self, exc_type, exc, tb) -> None: ...


class CyclePort(ABC):
    """The fake clock: server-side global cycle counter, advanced manually
    from the ops view instead of real cron/time."""

    @abstractmethod
    def current_cycle(self) -> str:
        """Cycle period string, e.g. '2026-08'."""

    @abstractmethod
    def advance(self) -> str:
        """Moves to the next cycle period and returns it."""


class CardChargeError(Exception):
    pass


class DisbursementBouncedError(Exception):
    pass


class DisbursementBadInfoError(Exception):
    pass
