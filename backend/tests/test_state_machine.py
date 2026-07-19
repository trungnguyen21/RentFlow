"""Unit tests against the apply_event seam — the highest-leverage seam per
the PRD's Testing Decisions: fast, isolated, and each test name maps 1:1 to
an edge case from SPECS.md's Tier A catalog. No DB, no HTTP, no threads."""
from decimal import Decimal

import pytest

from app.domain.enums import Account, EventType, InstanceState
from app.domain.events import Event
from app.domain.models import RequestInstance
from app.domain.state_machine import IllegalTransitionError, apply_event, derive_state_from_ledger


def make_instance(**overrides) -> RequestInstance:
    defaults = dict(
        id="inst-1",
        request_id="req-1",
        cycle_period="2026-08",
        idempotency_key="key-1",
        amount_snapshot=Decimal("1850.00"),
        state=InstanceState.SCHEDULED,
    )
    defaults.update(overrides)
    return RequestInstance(**defaults)


def test_charge_fail_then_retry_succeeds_moves_to_held_once():
    """Tier A #2: card charge fails, then succeeds on retry -> HELD exactly
    once, retry count visible."""
    instance = make_instance()
    r = apply_event(instance, Event(EventType.START_CHARGING))
    assert r.instance.state == InstanceState.CHARGING

    r = apply_event(r.instance, Event(EventType.CHARGE_FAILED))
    assert r.instance.state == InstanceState.CHARGE_FAILED
    assert r.instance.retry_count_charge == 1
    assert r.instance.failure_reason is not None

    r = apply_event(r.instance, Event(EventType.RETRY_CHARGE))
    assert r.instance.state == InstanceState.CHARGING  # retries remain (1 < 3)

    r = apply_event(r.instance, Event(EventType.CHARGE_SUCCEEDED))
    assert r.instance.state == InstanceState.HELD
    assert r.instance.failure_reason is None
    # exactly one HELD-producing ledger entry pair, not duplicated
    held_entries = [e for e in r.ledger_entries if e.resulting_state == InstanceState.HELD]
    assert len(held_entries) == 2  # renter_card debit + chexy_wallet credit
    assert {e.account for e in held_entries} == {Account.RENTER_CARD, Account.CHEXY_WALLET}


def test_charge_retry_exhaustion_moves_to_failed_with_reason():
    """Tier B #5: charge fails 3x -> FAILED, distinct from in-progress state,
    with a human-readable reason (Explainability NFR)."""
    instance = make_instance(state=InstanceState.CHARGE_FAILED, retry_count_charge=3)
    r = apply_event(instance, Event(EventType.RETRY_CHARGE))
    assert r.instance.state == InstanceState.FAILED
    assert "3 attempts" in r.instance.failure_reason


def test_disbursement_failure_never_recharges_card():
    """Key invariant: the charging leg and disbursing leg are independent
    state machines — a disbursement bounce has no valid transition back to
    CHARGING or CHARGE_SUCCEEDED, only within the disbursement leg itself."""
    instance = make_instance(state=InstanceState.DISBURSING, amount_snapshot=Decimal("1850.00"))
    r = apply_event(instance, Event(EventType.DISBURSEMENT_BOUNCED))
    assert r.instance.state == InstanceState.DISBURSEMENT_FAILED
    assert "card was NOT re-charged" in r.instance.failure_reason
    # CHARGE_SUCCEEDED is simply not a legal event from DISBURSEMENT_FAILED
    with pytest.raises(IllegalTransitionError):
        apply_event(r.instance, Event(EventType.CHARGE_SUCCEEDED))


def test_disbursement_bad_info_skips_retry_loop_goes_straight_to_held_pending_info():
    instance = make_instance(state=InstanceState.DISBURSING)
    r = apply_event(instance, Event(EventType.DISBURSEMENT_BAD_INFO))
    assert r.instance.state == InstanceState.HELD_PENDING_INFO
    assert r.instance.retry_count_disbursement == 0  # no retry loop was entered


def test_disbursement_retry_exhaustion_falls_through_to_held_pending_info_not_failed():
    """Funds already charged must never be marked lost — retry exhaustion on
    the disbursement leg lands in HELD_PENDING_INFO, never FAILED."""
    instance = make_instance(
        state=InstanceState.DISBURSEMENT_FAILED, retry_count_disbursement=3
    )
    r = apply_event(instance, Event(EventType.RETRY_DISBURSEMENT))
    assert r.instance.state == InstanceState.HELD_PENDING_INFO
    assert r.instance.state != InstanceState.FAILED


def test_payout_info_fixed_resets_disbursement_retries_and_resumes_disbursing():
    instance = make_instance(
        state=InstanceState.HELD_PENDING_INFO, retry_count_disbursement=3, failure_reason="x"
    )
    r = apply_event(instance, Event(EventType.PAYOUT_INFO_FIXED))
    assert r.instance.state == InstanceState.DISBURSING
    assert r.instance.retry_count_disbursement == 0
    assert r.instance.failure_reason is None


def test_reconciliation_matched_moves_disbursed_to_reconciled():
    instance = make_instance(state=InstanceState.DISBURSED)
    r = apply_event(instance, Event(EventType.RECONCILE_MATCHED, external_ref="bank_abc123"))
    assert r.instance.state == InstanceState.RECONCILED
    assert r.instance.needs_review is False


def test_reconciliation_flags_unmatched_bank_row_stays_disbursed_not_silently_dropped():
    """Tier A #4: an unmatched bank record must be flagged, not silently
    ignored or auto-merged — instance stays DISBURSED with needs_review set."""
    instance = make_instance(state=InstanceState.DISBURSED)
    r = apply_event(instance, Event(EventType.RECONCILE_MISMATCH))
    assert r.instance.state == InstanceState.DISBURSED
    assert r.instance.needs_review is True
    assert r.instance.review_note is not None


def test_illegal_transition_raises_rather_than_silently_no_opping():
    instance = make_instance(state=InstanceState.SCHEDULED)
    with pytest.raises(IllegalTransitionError):
        apply_event(instance, Event(EventType.DISBURSEMENT_SUCCEEDED))


def test_every_transition_produces_at_least_one_ledger_entry():
    """F5: every state transition writes an immutable ledger entry."""
    instance = make_instance()
    r = apply_event(instance, Event(EventType.START_CHARGING))
    assert len(r.ledger_entries) >= 1
    for entry in r.ledger_entries:
        assert entry.resulting_state == r.instance.state


def test_derive_state_from_ledger_recovers_from_torn_state():
    """Crash recovery: even if instance.state is stale (e.g. still
    SCHEDULED after a simulated crash), the ledger — source of truth —
    correctly re-derives CHARGING."""
    instance = make_instance()
    r1 = apply_event(instance, Event(EventType.START_CHARGING))
    # Simulate a crash: ledger committed, but we never persisted r1.instance.
    derived = derive_state_from_ledger(instance.state, r1.ledger_entries)
    assert derived == InstanceState.CHARGING
    assert derived != instance.state  # proves we didn't just echo the stale state


def test_amount_snapshot_is_immutable_across_transitions():
    """Tier B #7 design decision: amount_snapshot captured at instance
    creation never changes, regardless of how many transitions apply."""
    instance = make_instance(amount_snapshot=Decimal("1850.00"))
    r = apply_event(instance, Event(EventType.START_CHARGING))
    r = apply_event(r.instance, Event(EventType.CHARGE_SUCCEEDED))
    r = apply_event(r.instance, Event(EventType.START_DISBURSING))
    r = apply_event(r.instance, Event(EventType.DISBURSEMENT_SUCCEEDED))
    assert r.instance.amount_snapshot == Decimal("1850.00")
