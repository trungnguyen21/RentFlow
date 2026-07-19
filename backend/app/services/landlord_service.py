from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Callable

from app.domain.enums import RequestStatus
from app.domain.models import RentRequest, utcnow
from app.domain.ports import UnitOfWork


class LandlordService:
    """The one write path for creating a RentRequest (F1). Due day is fixed
    to the 1st per spec scope, so it's not a caller-supplied parameter."""

    FIXED_DUE_DAY = 1

    def __init__(self, uow_factory: Callable[[], UnitOfWork]):
        self._uow_factory = uow_factory

    def create_rent_request(
        self, landlord_id: str, renter_id: str, amount: Decimal
    ) -> RentRequest:
        request = RentRequest(
            id=str(uuid.uuid4()),
            landlord_id=landlord_id,
            renter_id=renter_id,
            amount=amount,
            due_day=self.FIXED_DUE_DAY,
            status=RequestStatus.ACTIVE,
            created_at=utcnow(),
        )
        with self._uow_factory() as uow:
            uow.rent_requests.add(request)
        return request
