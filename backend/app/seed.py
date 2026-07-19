from __future__ import annotations

from decimal import Decimal

from app.container import Container

LANDLORD_ID = "landlord-1"

SEED_RENTERS = [
    ("renter-1", Decimal("1850.00")),
    ("renter-2", Decimal("2100.00")),
    ("renter-3", Decimal("1600.00")),
]


def seed_demo_data(container: Container) -> None:
    """1 landlord, 3 renters, 3 RentRequests — sized specifically to make
    the graceful-degradation NFR demonstrable live: fail one renter via its
    per-request chaos toggle, advance the cycle, and show the other two
    reach DISBURSED/RECONCILED unaffected."""
    with container.uow_factory() as uow:
        if uow.rent_requests.list_all():
            return  # already seeded

    for renter_id, amount in SEED_RENTERS:
        container.landlord_service.create_rent_request(LANDLORD_ID, renter_id, amount)
