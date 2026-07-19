from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from .schemas import (
    BankStatementOut,
    ChaosSnapshotOut,
    ChaosToggleIn,
    CycleAdvanceOut,
    InjectUnmatchedBankRowIn,
    LedgerEntryOut,
    ReconciliationResultOut,
    RequestInstanceOut,
)

router = APIRouter(prefix="/ops", tags=["ops"])


# --- cycle / clock -------------------------------------------------------


@router.post("/advance-cycle", response_model=CycleAdvanceOut)
def advance_cycle(request: Request):
    container = request.app.state.container
    result = container.advance_cycle_service.advance_cycle()
    return CycleAdvanceOut(
        cycle_period=result.cycle_period,
        instances=[RequestInstanceOut.from_domain(i) for i in result.instances],
        newly_created_instance_ids=result.newly_created,
        failed_request_ids=result.failed_request_ids,
    )


@router.post("/retrigger-current-cycle", response_model=CycleAdvanceOut)
def retrigger_current_cycle(request: Request):
    """Idempotency demo action: re-runs instance creation for the CURRENT
    cycle period without advancing the clock. Click twice — same instance,
    same idempotency_key, no duplicate charge."""
    container = request.app.state.container
    result = container.advance_cycle_service.retrigger_current_cycle()
    return CycleAdvanceOut(
        cycle_period=result.cycle_period,
        instances=[RequestInstanceOut.from_domain(i) for i in result.instances],
        newly_created_instance_ids=result.newly_created,
        failed_request_ids=result.failed_request_ids,
    )


@router.get("/current-cycle")
def current_cycle(request: Request):
    container = request.app.state.container
    return {"cycle_period": container.advance_cycle_service.current_cycle()}


# --- instances / observability --------------------------------------------


@router.get("/instances", response_model=list[RequestInstanceOut])
def list_all_instances(request: Request):
    container = request.app.state.container
    with container.uow_factory() as uow:
        instances = uow.instances.list_all()
    return [RequestInstanceOut.from_domain(i) for i in instances]


@router.get("/ledger", response_model=list[LedgerEntryOut])
def list_all_ledger_entries(request: Request):
    container = request.app.state.container
    with container.uow_factory() as uow:
        entries = uow.ledger.list_all()
    return [LedgerEntryOut.from_domain(e) for e in entries]


# --- chaos injection --------------------------------------------------------


@router.post("/chaos/{request_id}/card-fail", response_model=ChaosSnapshotOut)
def set_card_fail(request_id: str, payload: ChaosToggleIn, request: Request):
    container = request.app.state.container
    container.chaos_service.set_card_fail(request_id, payload.enabled)
    return ChaosSnapshotOut(request_id=request_id, **container.chaos_service.snapshot(request_id))


@router.post("/chaos/{request_id}/disbursement-bounce", response_model=ChaosSnapshotOut)
def set_disbursement_bounce(request_id: str, payload: ChaosToggleIn, request: Request):
    container = request.app.state.container
    container.chaos_service.set_disbursement_bounce(request_id, payload.enabled)
    return ChaosSnapshotOut(request_id=request_id, **container.chaos_service.snapshot(request_id))


@router.post("/chaos/{request_id}/disbursement-bad-info", response_model=ChaosSnapshotOut)
def set_disbursement_bad_info(request_id: str, payload: ChaosToggleIn, request: Request):
    container = request.app.state.container
    container.chaos_service.set_disbursement_bad_info(request_id, payload.enabled)
    return ChaosSnapshotOut(request_id=request_id, **container.chaos_service.snapshot(request_id))


@router.get("/chaos/{request_id}", response_model=ChaosSnapshotOut)
def get_chaos_snapshot(request_id: str, request: Request):
    container = request.app.state.container
    return ChaosSnapshotOut(request_id=request_id, **container.chaos_service.snapshot(request_id))


# --- crash simulation / recovery -------------------------------------------


@router.post("/instances/{instance_id}/simulate-crash", response_model=RequestInstanceOut)
def simulate_crash(instance_id: str, request: Request):
    container = request.app.state.container
    try:
        instance = container.crash_service.simulate_crash(instance_id)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return RequestInstanceOut.from_domain(instance)


@router.post("/instances/{instance_id}/resume", response_model=RequestInstanceOut)
def resume_from_crash(instance_id: str, request: Request):
    container = request.app.state.container
    try:
        instance = container.crash_service.resume(instance_id)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return RequestInstanceOut.from_domain(instance)


# --- reconciliation ----------------------------------------------------------


@router.post("/reconciliation/run", response_model=ReconciliationResultOut)
def run_reconciliation(request: Request):
    container = request.app.state.container
    result = container.reconciliation_service.run_sweep()
    return ReconciliationResultOut(
        reconciled_instance_ids=result.reconciled,
        unmatched_bank_row_ids=result.unmatched_bank_rows,
    )


@router.post("/reconciliation/inject-unmatched-bank-row")
def inject_unmatched_bank_row(payload: InjectUnmatchedBankRowIn, request: Request):
    container = request.app.state.container
    row = container.reconciliation_service.inject_unmatched_bank_row(payload.amount)
    return BankStatementOut.from_domain(row)
