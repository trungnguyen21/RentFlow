from __future__ import annotations

import threading
from typing import Callable

from app.domain.enums import EventType, InstanceState
from app.domain.events import Event
from app.domain.models import RequestInstance
from app.domain.ports import UnitOfWork
from app.domain.state_machine import apply_event

from .instance_processor import InstanceProcessor


class PayoutService:
    """Handles the one landlord-facing manual recovery action in the state
    machine: fixing payout info on an instance stuck in HELD_PENDING_INFO,
    which re-triggers the disbursement leg."""

    def __init__(self, uow_factory: Callable[[], UnitOfWork], processor: InstanceProcessor):
        self._uow_factory = uow_factory
        self._processor = processor

    def fix_payout_info(self, instance_id: str) -> RequestInstance:
        with self._uow_factory() as uow:
            instance = uow.instances.get(instance_id)
            if instance is None:
                raise ValueError(f"No RequestInstance with id={instance_id}")
            if instance.state != InstanceState.HELD_PENDING_INFO:
                raise ValueError(
                    f"Cannot fix payout info from state {instance.state}, "
                    "must be HELD_PENDING_INFO"
                )

        with self._uow_factory() as uow:
            instance = uow.instances.get(instance_id)
            result = apply_event(instance, Event(EventType.PAYOUT_INFO_FIXED))
            uow.ledger.append(result.ledger_entries)
            uow.instances.save(result.instance)
            instance = result.instance

        threading.Thread(
            target=self._processor.process_disbursing_leg,
            args=(instance_id,),
            daemon=True,
        ).start()
        return instance
