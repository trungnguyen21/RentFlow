"""Composition root: the one place concrete infrastructure classes are
instantiated and wired to the abstract ports/services that depend on them.
Nothing outside this module should import from app.infrastructure directly
— routers and services depend only on app.domain.ports and app.services."""
from __future__ import annotations

from dataclasses import dataclass

from app.domain.ports import CardProcessorPort, ChaosControlPort, CyclePort, DisbursementRailPort
from app.infrastructure.chaos_control import InMemoryChaosControl
from app.infrastructure.clock import InMemoryCycleClock
from app.infrastructure.db import make_engine, make_session_factory
from app.infrastructure.mock_rails import MockCardProcessor, MockDisbursementRail
from app.infrastructure.unit_of_work import SqlAlchemyUnitOfWork
from app.services.chaos_service import ChaosService
from app.services.crash_service import CrashSimulationService
from app.services.cycle_service import AdvanceCycleService
from app.services.instance_processor import InstanceProcessor
from app.services.landlord_service import LandlordService
from app.services.payout_service import PayoutService
from app.services.reconciliation_service import ReconciliationService


@dataclass
class Container:
    uow_factory: callable
    cycle: CyclePort
    chaos: ChaosControlPort
    card_processor: CardProcessorPort
    disbursement_rail: DisbursementRailPort
    processor: InstanceProcessor
    advance_cycle_service: AdvanceCycleService
    chaos_service: ChaosService
    payout_service: PayoutService
    crash_service: CrashSimulationService
    reconciliation_service: ReconciliationService
    landlord_service: LandlordService


def build_container(db_path: str) -> Container:
    engine = make_engine(db_path)
    session_factory = make_session_factory(engine)
    uow_factory = lambda: SqlAlchemyUnitOfWork(session_factory)  # noqa: E731

    cycle = InMemoryCycleClock()
    chaos = InMemoryChaosControl()
    card_processor = MockCardProcessor(chaos)
    disbursement_rail = MockDisbursementRail(chaos)

    processor = InstanceProcessor(uow_factory, card_processor, disbursement_rail, chaos)

    return Container(
        uow_factory=uow_factory,
        cycle=cycle,
        chaos=chaos,
        card_processor=card_processor,
        disbursement_rail=disbursement_rail,
        processor=processor,
        advance_cycle_service=AdvanceCycleService(uow_factory, cycle, processor),
        chaos_service=ChaosService(chaos),
        payout_service=PayoutService(uow_factory, processor),
        crash_service=CrashSimulationService(uow_factory, processor),
        reconciliation_service=ReconciliationService(uow_factory),
        landlord_service=LandlordService(uow_factory),
    )
