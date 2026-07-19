from __future__ import annotations

import threading
from dataclasses import replace
from typing import Callable

from app.domain.enums import EventType, InstanceState
from app.domain.events import Event
from app.domain.models import RequestInstance, utcnow
from app.domain.ports import UnitOfWork
from app.domain.state_machine import apply_event, derive_state_from_ledger

from .instance_processor import InstanceProcessor

# The one transition each starting state can crash on — deliberately just
# the "start the leg" transitions, since those are pure state-machine
# writes with no external side effect yet, making the resulting torn state
# unambiguous to reason about and to resume from.
_CRASHABLE_TRANSITIONS = {
    InstanceState.SCHEDULED: EventType.START_CHARGING,
    InstanceState.HELD: EventType.START_DISBURSING,
}


class CrashSimulationService:
    """Demonstrates the Recoverability NFR without literally killing the
    server process: `simulate_crash` writes the ledger entry a transition
    would produce, then deliberately stops short of persisting the
    instance's new `state` field, leaving the row "torn" (ledger says one
    thing, instance.state column says another — exactly the failure mode a
    real crash between two writes would produce). `resume` recovers by
    trusting the ledger, never the stale state column."""

    def __init__(self, uow_factory: Callable[[], UnitOfWork], processor: InstanceProcessor):
        self._uow_factory = uow_factory
        self._processor = processor

    def simulate_crash(self, instance_id: str) -> RequestInstance:
        with self._uow_factory() as uow:
            instance = uow.instances.get(instance_id)
            if instance is None:
                raise ValueError(f"No RequestInstance with id={instance_id}")

            event_type = _CRASHABLE_TRANSITIONS.get(instance.state)
            if event_type is None:
                raise ValueError(
                    f"Cannot simulate a crash from state {instance.state}; "
                    f"must be one of {list(_CRASHABLE_TRANSITIONS)}"
                )

            result = apply_event(instance, Event(event_type))
            # Ledger commits — this is the "money-relevant fact" that must
            # never be lost, per the Auditability NFR.
            uow.ledger.append(result.ledger_entries)
            # ...but instance.state is deliberately NOT advanced to
            # result.instance.state. We persist the ORIGINAL instance again,
            # only flipping `torn` on, simulating a process that died
            # between the ledger write and the state-column commit.
            torn_instance = replace(instance, torn=True, updated_at=utcnow())
            uow.instances.save(torn_instance)
            return torn_instance

    def resume(self, instance_id: str) -> RequestInstance:
        with self._uow_factory() as uow:
            instance = uow.instances.get(instance_id)
            if instance is None:
                raise ValueError(f"No RequestInstance with id={instance_id}")
            ledger_entries = uow.ledger.list_for_instance(instance_id)
            derived_state = derive_state_from_ledger(instance.state, ledger_entries)
            recovered = replace(
                instance, state=derived_state, torn=False, updated_at=utcnow()
            )
            uow.instances.save(recovered)

        # The crashed transition only ever wrote the "leg started" ledger
        # row — the actual charge/disbursement call never happened — so
        # resuming means continuing the pipeline from the now-correct state.
        # Run it in the background so the API call returns immediately;
        # the dashboard picks up progress via polling, same as advance-cycle.
        threading.Thread(
            target=self._processor.process_instance_pipeline,
            args=(instance_id,),
            daemon=True,
        ).start()
        return recovered
