"""The single seam all state-transition logic lives behind.

apply_event is a pure function: given a current RequestInstance and an
Event, it returns the next instance state plus the ledger entries that
transition produces. It never touches a database, a clock, or a network
call — every caller (advance-cycle handler, retry handler, chaos/crash
handler, reconciliation handler) goes through this one function, which is
what makes idempotency, retry-scope discipline, and ledger correctness
testable and enforceable in one place instead of scattered across the API
layer.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, replace
from decimal import Decimal
from typing import Callable, Optional

from .enums import MAX_CHARGE_RETRIES, MAX_DISBURSEMENT_RETRIES, Account, EventType, InstanceState
from .events import Event
from .models import LedgerEntry, RequestInstance, utcnow


class IllegalTransitionError(Exception):
    def __init__(self, state: InstanceState, event: EventType):
        super().__init__(f"Event {event} is not valid from state {state}")


@dataclass(frozen=True)
class ApplyResult:
    instance: RequestInstance
    ledger_entries: list[LedgerEntry]


IdFactory = Callable[[], str]


def _default_id_factory() -> str:
    return str(uuid.uuid4())


def _entry(
    instance_id: str,
    account: Account,
    note: str,
    resulting_state: InstanceState,
    *,
    debit: Optional[Decimal] = None,
    credit: Optional[Decimal] = None,
    id_factory: IdFactory = _default_id_factory,
) -> LedgerEntry:
    return LedgerEntry(
        id=id_factory(),
        instance_id=instance_id,
        account=account,
        debit=debit,
        credit=credit,
        note=note,
        resulting_state=resulting_state,
        timestamp=utcnow(),
    )


def apply_event(
    instance: RequestInstance,
    event: Event,
    *,
    id_factory: IdFactory = _default_id_factory,
) -> ApplyResult:
    state = instance.state
    handler = _HANDLERS.get((state, event.type))
    if handler is None:
        raise IllegalTransitionError(state, event.type)
    return handler(instance, event, id_factory)


# --- transition handlers -----------------------------------------------
# Each handler receives (instance, event, id_factory) and returns ApplyResult.
# Handlers never mutate `instance` in place — dataclasses.replace produces a
# new value, keeping apply_event side-effect-free on its inputs.


def _start_charging(instance, event, id_factory) -> ApplyResult:
    target = InstanceState.CHARGING
    new_instance = replace(instance, state=target, updated_at=utcnow())
    entry = _entry(
        instance.id,
        Account.CHEXY_WALLET,
        f"charging started (attempt {instance.retry_count_charge + 1})",
        target,
        id_factory=id_factory,
    )
    return ApplyResult(new_instance, [entry])


def _charge_succeeded(instance, event, id_factory) -> ApplyResult:
    target = InstanceState.HELD
    new_instance = replace(instance, state=target, failure_reason=None, updated_at=utcnow())
    entries = [
        _entry(
            instance.id,
            Account.RENTER_CARD,
            "card charged",
            target,
            debit=instance.amount_snapshot,
            id_factory=id_factory,
        ),
        _entry(
            instance.id,
            Account.CHEXY_WALLET,
            "funds held in wallet",
            target,
            credit=instance.amount_snapshot,
            id_factory=id_factory,
        ),
    ]
    return ApplyResult(new_instance, entries)


def _charge_failed(instance, event, id_factory) -> ApplyResult:
    target = InstanceState.CHARGE_FAILED
    retry_count = instance.retry_count_charge + 1
    reason = f"card charge failed (attempt {retry_count} of {MAX_CHARGE_RETRIES})"
    new_instance = replace(
        instance,
        state=target,
        retry_count_charge=retry_count,
        failure_reason=reason,
        updated_at=utcnow(),
    )
    entry = _entry(instance.id, Account.CHEXY_WALLET, reason, target, id_factory=id_factory)
    return ApplyResult(new_instance, [entry])


def _retry_charge(instance, event, id_factory) -> ApplyResult:
    if instance.retry_count_charge < MAX_CHARGE_RETRIES:
        target = InstanceState.CHARGING
        new_instance = replace(instance, state=target, updated_at=utcnow())
        entry = _entry(
            instance.id,
            Account.CHEXY_WALLET,
            f"retrying charge (attempt {instance.retry_count_charge + 1})",
            target,
            id_factory=id_factory,
        )
        return ApplyResult(new_instance, [entry])

    target = InstanceState.FAILED
    reason = f"card charge failed after {instance.retry_count_charge} attempts; rent not collected this cycle"
    new_instance = replace(instance, state=target, failure_reason=reason, updated_at=utcnow())
    entry = _entry(instance.id, Account.CHEXY_WALLET, reason, target, id_factory=id_factory)
    return ApplyResult(new_instance, [entry])


def _start_disbursing(instance, event, id_factory) -> ApplyResult:
    target = InstanceState.DISBURSING
    new_instance = replace(instance, state=target, updated_at=utcnow())
    entry = _entry(
        instance.id,
        Account.CHEXY_WALLET,
        f"disbursement started (attempt {instance.retry_count_disbursement + 1})",
        target,
        id_factory=id_factory,
    )
    return ApplyResult(new_instance, [entry])


def _disbursement_succeeded(instance, event, id_factory) -> ApplyResult:
    target = InstanceState.DISBURSED
    new_instance = replace(instance, state=target, failure_reason=None, updated_at=utcnow())
    entries = [
        _entry(
            instance.id,
            Account.CHEXY_WALLET,
            "funds released from wallet",
            target,
            debit=instance.amount_snapshot,
            id_factory=id_factory,
        ),
        _entry(
            instance.id,
            Account.LANDLORD_ACCOUNT,
            "disbursed to landlord",
            target,
            credit=instance.amount_snapshot,
            id_factory=id_factory,
        ),
    ]
    return ApplyResult(new_instance, entries)


def _disbursement_bounced(instance, event, id_factory) -> ApplyResult:
    target = InstanceState.DISBURSEMENT_FAILED
    retry_count = instance.retry_count_disbursement + 1
    reason = (
        f"disbursement bounced/timed out (attempt {retry_count} of {MAX_DISBURSEMENT_RETRIES}); "
        "card was NOT re-charged"
    )
    new_instance = replace(
        instance,
        state=target,
        retry_count_disbursement=retry_count,
        failure_reason=reason,
        updated_at=utcnow(),
    )
    entry = _entry(instance.id, Account.CHEXY_WALLET, reason, target, id_factory=id_factory)
    return ApplyResult(new_instance, [entry])


def _disbursement_bad_info(instance, event, id_factory) -> ApplyResult:
    target = InstanceState.HELD_PENDING_INFO
    reason = "invalid payout info detected; funds held pending landlord update"
    new_instance = replace(instance, state=target, failure_reason=reason, updated_at=utcnow())
    entry = _entry(instance.id, Account.CHEXY_WALLET, reason, target, id_factory=id_factory)
    return ApplyResult(new_instance, [entry])


def _retry_disbursement(instance, event, id_factory) -> ApplyResult:
    if instance.retry_count_disbursement < MAX_DISBURSEMENT_RETRIES:
        target = InstanceState.DISBURSING
        new_instance = replace(instance, state=target, updated_at=utcnow())
        entry = _entry(
            instance.id,
            Account.CHEXY_WALLET,
            f"retrying disbursement (attempt {instance.retry_count_disbursement + 1})",
            target,
            id_factory=id_factory,
        )
        return ApplyResult(new_instance, [entry])

    target = InstanceState.HELD_PENDING_INFO
    reason = (
        f"disbursement retries exhausted after {instance.retry_count_disbursement} attempts; "
        "funds held safely pending landlord payout info, not lost"
    )
    new_instance = replace(instance, state=target, failure_reason=reason, updated_at=utcnow())
    entry = _entry(instance.id, Account.CHEXY_WALLET, reason, target, id_factory=id_factory)
    return ApplyResult(new_instance, [entry])


def _payout_info_fixed(instance, event, id_factory) -> ApplyResult:
    target = InstanceState.DISBURSING
    new_instance = replace(
        instance,
        state=target,
        retry_count_disbursement=0,
        failure_reason=None,
        updated_at=utcnow(),
    )
    entry = _entry(
        instance.id,
        Account.CHEXY_WALLET,
        "payout info fixed by landlord; re-triggering disbursement",
        target,
        id_factory=id_factory,
    )
    return ApplyResult(new_instance, [entry])


def _reconcile_matched(instance, event, id_factory) -> ApplyResult:
    target = InstanceState.RECONCILED
    new_instance = replace(
        instance, state=target, needs_review=False, review_note=None, updated_at=utcnow()
    )
    entry = _entry(
        instance.id,
        Account.LANDLORD_ACCOUNT,
        f"reconciled against bank record {event.external_ref}",
        target,
        id_factory=id_factory,
    )
    return ApplyResult(new_instance, [entry])


def _reconcile_mismatch(instance, event, id_factory) -> ApplyResult:
    target = InstanceState.DISBURSED
    note = "reconciliation mismatch: no matching bank record found for this disbursement"
    new_instance = replace(
        instance, state=target, needs_review=True, review_note=note, updated_at=utcnow()
    )
    entry = _entry(instance.id, Account.LANDLORD_ACCOUNT, note, target, id_factory=id_factory)
    return ApplyResult(new_instance, [entry])


_HANDLERS = {
    (InstanceState.SCHEDULED, EventType.START_CHARGING): _start_charging,
    (InstanceState.CHARGING, EventType.CHARGE_SUCCEEDED): _charge_succeeded,
    (InstanceState.CHARGING, EventType.CHARGE_FAILED): _charge_failed,
    (InstanceState.CHARGE_FAILED, EventType.RETRY_CHARGE): _retry_charge,
    (InstanceState.HELD, EventType.START_DISBURSING): _start_disbursing,
    (InstanceState.DISBURSING, EventType.DISBURSEMENT_SUCCEEDED): _disbursement_succeeded,
    (InstanceState.DISBURSING, EventType.DISBURSEMENT_BOUNCED): _disbursement_bounced,
    (InstanceState.DISBURSING, EventType.DISBURSEMENT_BAD_INFO): _disbursement_bad_info,
    (InstanceState.DISBURSEMENT_FAILED, EventType.RETRY_DISBURSEMENT): _retry_disbursement,
    (InstanceState.HELD_PENDING_INFO, EventType.PAYOUT_INFO_FIXED): _payout_info_fixed,
    (InstanceState.DISBURSED, EventType.RECONCILE_MATCHED): _reconcile_matched,
    (InstanceState.DISBURSED, EventType.RECONCILE_MISMATCH): _reconcile_mismatch,
}


def derive_state_from_ledger(
    initial_state: InstanceState, ledger_entries: list[LedgerEntry]
) -> InstanceState:
    """Re-derive the "should be" state from the append-only ledger — the
    source of truth — rather than trusting a possibly-stale instance.state
    column. Used by crash recovery: a simulated crash writes ledger entries
    but is interrupted before instance.state commits, so this recomputes it
    by taking the resulting_state of the most recent ledger entry.
    """
    if not ledger_entries:
        return initial_state
    latest = max(ledger_entries, key=lambda e: e.timestamp)
    return latest.resulting_state
