from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from .enums import Account, InstanceState, RequestStatus


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class RentRequest:
    id: str
    landlord_id: str
    renter_id: str
    amount: Decimal
    due_day: int
    status: RequestStatus
    created_at: datetime = field(default_factory=utcnow)


@dataclass
class RequestInstance:
    id: str
    request_id: str
    cycle_period: str
    idempotency_key: str
    amount_snapshot: Decimal
    state: InstanceState
    retry_count_charge: int = 0
    retry_count_disbursement: int = 0
    failure_reason: Optional[str] = None
    needs_review: bool = False
    """Set when reconciliation finds a mismatch; instance stays DISBURSED."""
    review_note: Optional[str] = None
    torn: bool = False
    """True when a simulated crash left the ledger ahead of the state field."""
    created_at: datetime = field(default_factory=utcnow)
    updated_at: datetime = field(default_factory=utcnow)


@dataclass
class LedgerEntry:
    id: str
    instance_id: str
    account: Account
    debit: Optional[Decimal]
    credit: Optional[Decimal]
    note: str
    resulting_state: InstanceState
    """The instance state this transition produced — lets crash-recovery
    re-derive state from the append-only ledger without parsing `note`."""
    timestamp: datetime = field(default_factory=utcnow)


@dataclass
class BankStatementMock:
    id: str
    instance_id: Optional[str]
    amount: Decimal
    external_ref: str
    timestamp: datetime = field(default_factory=utcnow)
