from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from .schemas import (
    CreateRentRequestIn,
    LedgerEntryOut,
    RentRequestOut,
    RequestInstanceOut,
)

router = APIRouter(prefix="/landlord", tags=["landlord"])


@router.post("/rent-requests", response_model=RentRequestOut)
def create_rent_request(payload: CreateRentRequestIn, request: Request):
    container = request.app.state.container
    created = container.landlord_service.create_rent_request(
        payload.landlord_id, payload.renter_id, payload.amount
    )
    return RentRequestOut.from_domain(created)


@router.get("/rent-requests", response_model=list[RentRequestOut])
def list_rent_requests(request: Request):
    container = request.app.state.container
    with container.uow_factory() as uow:
        requests = uow.rent_requests.list_all()
    return [RentRequestOut.from_domain(r) for r in requests]


@router.get("/rent-requests/{request_id}/instances", response_model=list[RequestInstanceOut])
def list_instances_for_request(request_id: str, request: Request):
    container = request.app.state.container
    with container.uow_factory() as uow:
        instances = uow.instances.list_for_request(request_id)
    return [RequestInstanceOut.from_domain(i) for i in instances]


@router.get("/instances/{instance_id}/ledger", response_model=list[LedgerEntryOut])
def get_instance_ledger(instance_id: str, request: Request):
    container = request.app.state.container
    with container.uow_factory() as uow:
        entries = uow.ledger.list_for_instance(instance_id)
    if not entries:
        with container.uow_factory() as uow:
            if uow.instances.get(instance_id) is None:
                raise HTTPException(404, f"No instance with id={instance_id}")
    return [LedgerEntryOut.from_domain(e) for e in sorted(entries, key=lambda e: e.timestamp)]


@router.post("/instances/{instance_id}/fix-payout-info", response_model=RequestInstanceOut)
def fix_payout_info(instance_id: str, request: Request):
    container = request.app.state.container
    try:
        instance = container.payout_service.fix_payout_info(instance_id)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return RequestInstanceOut.from_domain(instance)
