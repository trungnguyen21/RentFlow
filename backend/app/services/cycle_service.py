from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from typing import Callable

from app.domain.idempotency import compute_idempotency_key
from app.domain.models import RequestInstance
from app.domain.ports import CyclePort, UnitOfWork

from .instance_processor import InstanceProcessor

logger = logging.getLogger(__name__)


@dataclass
class CycleAdvanceResult:
    cycle_period: str
    instances: list[RequestInstance]
    newly_created: list[str]
    """Instance IDs that were freshly created this call (vs. already existed
    — the double-trigger idempotency case)."""
    failed_request_ids: list[str] = field(default_factory=list)
    """RentRequest IDs whose instance creation errored this call (e.g. a
    transient DB lock) — never allowed to fail the whole cycle for every
    other request, per the Graceful Degradation NFR."""


class AdvanceCycleService:
    """Owns the fake clock and the fan-out of instance creation across all
    active RentRequests. Processing itself is delegated to InstanceProcessor
    — this service only decides *which* instances need a pipeline kicked
    off, one background thread per instance, so a slow/failing renter never
    blocks another renter's cycle (Graceful Degradation NFR)."""

    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        cycle: CyclePort,
        processor: InstanceProcessor,
    ):
        self._uow_factory = uow_factory
        self._cycle = cycle
        self._processor = processor

    def advance_cycle(self) -> CycleAdvanceResult:
        new_period = self._cycle.advance()
        return self._process_cycle(new_period)

    def retrigger_current_cycle(self) -> CycleAdvanceResult:
        """Re-runs instance creation/processing for the *current* period
        without moving the clock forward — this is the action to click
        twice live to demonstrate idempotency: the second call always
        resolves to the same instance via the UNIQUE idempotency_key."""
        return self._process_cycle(self._cycle.current_cycle())

    def current_cycle(self) -> str:
        return self._cycle.current_cycle()

    def _process_cycle(self, cycle_period: str) -> CycleAdvanceResult:
        with self._uow_factory() as uow:
            active_requests = uow.rent_requests.list_active()

        instances: list[RequestInstance] = []
        newly_created: list[str] = []
        failed_request_ids: list[str] = []

        for request in active_requests:
            # One request's failure (e.g. a transient DB lock) must never
            # stop the loop and strand every OTHER request for this cycle
            # period — that would silently skip rent collection for
            # renters who had nothing to do with the failure.
            try:
                key = compute_idempotency_key(request.id, cycle_period)
                with self._uow_factory() as uow:
                    instance, created = uow.instances.get_or_create(
                        request.id, cycle_period, key, request.amount
                    )
                instances.append(instance)
                if created:
                    newly_created.append(instance.id)
                    threading.Thread(
                        target=self._processor.process_instance_pipeline,
                        args=(instance.id,),
                        daemon=True,
                    ).start()
            except Exception:
                logger.exception(
                    "Failed to create/process instance for request=%s cycle=%s",
                    request.id,
                    cycle_period,
                )
                failed_request_ids.append(request.id)

        return CycleAdvanceResult(cycle_period, instances, newly_created, failed_request_ids)
