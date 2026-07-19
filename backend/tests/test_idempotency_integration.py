"""Integration tests against a real SQLite DB — the one place a DB-level
race condition could hide that the pure apply_event tests can't see. Per
the PRD: confirms the UNIQUE constraint on idempotency_key, not just
application-level checking, is what prevents duplicate instances."""
import tempfile
import threading
from decimal import Decimal

import pytest

from app.domain.idempotency import compute_idempotency_key
from app.infrastructure.db import make_engine, make_session_factory
from app.infrastructure.unit_of_work import SqlAlchemyUnitOfWork


@pytest.fixture
def uow_factory():
    with tempfile.NamedTemporaryFile(suffix=".db") as f:
        engine = make_engine(f.name)
        session_factory = make_session_factory(engine)
        yield lambda: SqlAlchemyUnitOfWork(session_factory)


def test_double_advance_creates_exactly_one_instance(uow_factory):
    """Tier A #1: double-trigger of the same cycle -> exactly one instance."""
    key = compute_idempotency_key("req-1", "2026-08")

    with uow_factory() as uow:
        first, created_first = uow.instances.get_or_create(
            "req-1", "2026-08", key, Decimal("1850.00")
        )
    with uow_factory() as uow:
        second, created_second = uow.instances.get_or_create(
            "req-1", "2026-08", key, Decimal("1850.00")
        )

    assert created_first is True
    assert created_second is False
    assert first.id == second.id

    with uow_factory() as uow:
        all_instances = uow.instances.list_for_request("req-1")
    assert len(all_instances) == 1


def test_idempotency_key_deterministic_across_recomputation():
    key_a = compute_idempotency_key("req-1", "2026-08")
    key_b = compute_idempotency_key("req-1", "2026-08")
    key_c = compute_idempotency_key("req-1", "2026-09")
    assert key_a == key_b
    assert key_a != key_c


def test_concurrent_get_or_create_race_still_yields_one_row(uow_factory):
    """Simulates two workers racing to process the same cycle simultaneously
    — the UNIQUE constraint (not application-level locking) must be what
    prevents a duplicate, per the PRD's explicit design rationale."""
    key = compute_idempotency_key("req-race", "2026-08")
    results = []

    def worker():
        with uow_factory() as uow:
            instance, created = uow.instances.get_or_create(
                "req-race", "2026-08", key, Decimal("1000.00")
            )
            results.append((instance.id, created))

    threads = [threading.Thread(target=worker) for _ in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(results) == 5
    ids = {r[0] for r in results}
    assert len(ids) == 1  # every worker resolved to the same instance
    assert sum(1 for _, created in results if created) == 1  # exactly one insert won
