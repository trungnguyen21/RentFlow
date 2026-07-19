from __future__ import annotations

import time
import uuid
from typing import Callable

from app.domain.enums import MAX_CHARGE_RETRIES, MAX_DISBURSEMENT_RETRIES, EventType, InstanceState
from app.domain.events import Event
from app.domain.models import BankStatementMock, RequestInstance, utcnow
from app.domain.ports import (
    CardChargeError,
    CardProcessorPort,
    ChaosControlPort,
    DisbursementBadInfoError,
    DisbursementBouncedError,
    DisbursementRailPort,
    UnitOfWork,
)
from app.domain.state_machine import apply_event

BACKOFF_SECONDS = [1, 2, 4]
"""Simulated backoff between retry attempts — short enough to stay
demo-able live, still long enough for retry_count to visibly tick up."""

STEP_DELAY_SECONDS = 1.0
"""Pause after every persisted transition (START_CHARGING, CHARGE_SUCCEEDED,
START_DISBURSING, DISBURSEMENT_SUCCEEDED, ...), independent of the retry
backoff above. Without this, a happy-path instance walks SCHEDULED all the
way to DISBURSED in a handful of milliseconds — faster than the ops
dashboard's poll can ever catch a mid-flight state. This is the one knob
that makes each ledger row appear as a distinct, observable step instead of
the whole pipeline resolving in a single poll tick."""


class InstanceProcessor:
    """Drives a single RequestInstance's charging and disbursing legs
    through apply_event, persisting one atomic step at a time. This is the
    only place that calls the mock card/disbursement rails — callers
    (AdvanceCycleService, PayoutInfoService, CrashRecoveryService) never
    touch the rails or the state machine directly, only this orchestrator.

    Each leg is written to resume correctly from a mid-leg state (CHARGING,
    CHARGE_FAILED, DISBURSING, DISBURSEMENT_FAILED) as well as from the
    natural starting state (SCHEDULED, HELD) — this is what makes it safe
    to call after a simulated crash without special-casing recovery.
    """

    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        card_processor: CardProcessorPort,
        disbursement_rail: DisbursementRailPort,
        chaos: ChaosControlPort,
        backoff_seconds: list[int] = BACKOFF_SECONDS,
        step_delay_seconds: float = STEP_DELAY_SECONDS,
    ):
        self._uow_factory = uow_factory
        self._card_processor = card_processor
        self._disbursement_rail = disbursement_rail
        self._chaos = chaos
        self._backoff_seconds = backoff_seconds
        self._step_delay_seconds = step_delay_seconds

    def _get(self, instance_id: str) -> RequestInstance:
        with self._uow_factory() as uow:
            instance = uow.instances.get(instance_id)
        if instance is None:
            raise ValueError(f"No RequestInstance with id={instance_id}")
        return instance

    def _apply_and_persist(self, instance_id: str, event: Event) -> RequestInstance:
        with self._uow_factory() as uow:
            instance = uow.instances.get(instance_id)
            result = apply_event(instance, event)
            uow.ledger.append(result.ledger_entries)
            uow.instances.save(result.instance)
            new_instance = result.instance
        # Every transition (not just retries) pauses here — this is what
        # makes each ledger row land as a distinct, pollable step on the
        # dashboard rather than the whole leg resolving instantly.
        time.sleep(self._step_delay_seconds)
        return new_instance

    def _backoff_delay(self, attempt_number: int) -> float:
        idx = min(attempt_number - 1, len(self._backoff_seconds) - 1)
        return self._backoff_seconds[max(idx, 0)]

    # --- charging leg ----------------------------------------------------

    def process_charging_leg(self, instance_id: str) -> RequestInstance:
        instance = self._get(instance_id)

        if instance.state == InstanceState.SCHEDULED:
            instance = self._apply_and_persist(instance_id, Event(EventType.START_CHARGING))
        elif instance.state == InstanceState.CHARGE_FAILED:
            instance = self._apply_and_persist(instance_id, Event(EventType.RETRY_CHARGE))

        while instance.state == InstanceState.CHARGING:
            try:
                self._card_processor.charge(
                    instance.request_id, instance.id, instance.amount_snapshot
                )
                instance = self._apply_and_persist(instance_id, Event(EventType.CHARGE_SUCCEEDED))
                break
            except CardChargeError:
                instance = self._apply_and_persist(instance_id, Event(EventType.CHARGE_FAILED))
                if instance.retry_count_charge >= MAX_CHARGE_RETRIES:
                    instance = self._apply_and_persist(instance_id, Event(EventType.RETRY_CHARGE))
                    break
                time.sleep(self._backoff_delay(instance.retry_count_charge))
                instance = self._apply_and_persist(instance_id, Event(EventType.RETRY_CHARGE))

        return instance

    # --- disbursing leg ----------------------------------------------------

    def process_disbursing_leg(self, instance_id: str) -> RequestInstance:
        instance = self._get(instance_id)

        if instance.state == InstanceState.HELD:
            instance = self._apply_and_persist(instance_id, Event(EventType.START_DISBURSING))
        elif instance.state == InstanceState.DISBURSEMENT_FAILED:
            instance = self._apply_and_persist(instance_id, Event(EventType.RETRY_DISBURSEMENT))

        while instance.state == InstanceState.DISBURSING:
            try:
                self._disbursement_rail.disburse(
                    instance.request_id, instance.id, instance.amount_snapshot
                )
                instance = self._apply_and_persist(
                    instance_id, Event(EventType.DISBURSEMENT_SUCCEEDED)
                )
                self._record_bank_statement(instance)
                break
            except DisbursementBadInfoError:
                instance = self._apply_and_persist(
                    instance_id, Event(EventType.DISBURSEMENT_BAD_INFO)
                )
                break
            except DisbursementBouncedError:
                instance = self._apply_and_persist(
                    instance_id, Event(EventType.DISBURSEMENT_BOUNCED)
                )
                if instance.retry_count_disbursement >= MAX_DISBURSEMENT_RETRIES:
                    instance = self._apply_and_persist(
                        instance_id, Event(EventType.RETRY_DISBURSEMENT)
                    )
                    break
                time.sleep(self._backoff_delay(instance.retry_count_disbursement))
                instance = self._apply_and_persist(
                    instance_id, Event(EventType.RETRY_DISBURSEMENT)
                )

        return instance

    def _record_bank_statement(self, instance: RequestInstance) -> None:
        """A successful disbursement naturally produces a matching bank
        record — this is what reconciliation matches against later."""
        with self._uow_factory() as uow:
            uow.bank_statements.add(
                BankStatementMock(
                    id=str(uuid.uuid4()),
                    instance_id=instance.id,
                    amount=instance.amount_snapshot,
                    external_ref=f"bank_{instance.id[:8]}",
                    timestamp=utcnow(),
                )
            )

    # --- full pipeline -----------------------------------------------------

    CHARGING_LEG_STATES = frozenset(
        {InstanceState.SCHEDULED, InstanceState.CHARGING, InstanceState.CHARGE_FAILED}
    )
    DISBURSING_LEG_STATES = frozenset(
        {InstanceState.HELD, InstanceState.DISBURSING, InstanceState.DISBURSEMENT_FAILED}
    )

    def process_instance_pipeline(self, instance_id: str) -> RequestInstance:
        """Drives an instance as far forward as it will automatically go.
        Safe to call on a fresh SCHEDULED instance, or on one resumed from a
        simulated crash sitting mid-leg — the leg processors above resume
        from whatever state they find rather than assuming a fresh start.
        """
        instance = self._get(instance_id)

        if instance.state in self.CHARGING_LEG_STATES:
            instance = self.process_charging_leg(instance_id)

        if instance.state in self.DISBURSING_LEG_STATES:
            instance = self.process_disbursing_leg(instance_id)

        return instance
