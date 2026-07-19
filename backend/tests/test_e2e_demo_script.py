"""End-to-end smoke test driving the FastAPI app the same way the live demo
script does (SPECS.md §10): create -> advance -> double-trigger ->
chaos card-fail -> chaos disbursement-bounce -> reconcile -> ledger balance.
Runs against a temp SQLite file via TestClient, no live server needed."""
import os
import tempfile
import time
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client():
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name
    os.environ["RENTFLOW_DB_PATH"] = db_path
    # Import after setting env var so app.main picks it up at module load.
    from app.main import app

    with TestClient(app) as c:
        yield c
    os.remove(db_path)


def _wait_for_state(client, instance_id, target_states, timeout=10):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        resp = client.get("/ops/instances")
        for i in resp.json():
            if i["id"] == instance_id:
                last = i["state"]
                if last in target_states:
                    return i
        time.sleep(0.2)
    raise AssertionError(f"instance {instance_id} never reached {target_states}, last={last}")


def test_full_demo_script_happy_path_and_idempotency(client):
    seeded = client.get("/landlord/rent-requests").json()
    assert len(seeded) == 3  # seed data: 1 landlord, 3 renters

    advance = client.post("/ops/advance-cycle").json()
    assert len(advance["instances"]) == 3
    assert len(advance["newly_created_instance_ids"]) == 3

    for instance in advance["instances"]:
        _wait_for_state(client, instance["id"], ["DISBURSED"])

    # double-trigger the SAME cycle: no new instances, no duplicate charges
    retrigger = client.post("/ops/retrigger-current-cycle").json()
    assert retrigger["newly_created_instance_ids"] == []
    assert retrigger["cycle_period"] == advance["cycle_period"]

    all_instances = client.get("/ops/instances").json()
    assert len(all_instances) == 3  # still exactly 3, not 6


def test_chaos_card_fail_isolates_one_renter_others_unaffected(client):
    """Graceful Degradation NFR: fail one renter, others proceed."""
    requests = client.get("/landlord/rent-requests").json()
    target_request = requests[0]["id"]

    client.post(f"/ops/chaos/{target_request}/card-fail", json={"enabled": True})

    advance = client.post("/ops/advance-cycle").json()
    target_instance = next(
        i for i in advance["instances"] if i["request_id"] == target_request
    )
    other_instances = [
        i for i in advance["instances"] if i["request_id"] != target_request
    ]

    failed = _wait_for_state(client, target_instance["id"], ["FAILED"], timeout=15)
    assert failed["retry_count_charge"] == 3
    assert "rent not collected" in failed["failure_reason"]

    for other in other_instances:
        result = _wait_for_state(client, other["id"], ["DISBURSED"])
        assert result["state"] == "DISBURSED"


def test_disbursement_bounce_holds_funds_without_recharging_card(client):
    requests = client.get("/landlord/rent-requests").json()
    target_request = requests[1]["id"]

    client.post(f"/ops/chaos/{target_request}/disbursement-bounce", json={"enabled": True})

    advance = client.post("/ops/advance-cycle").json()
    target_instance = next(
        i for i in advance["instances"] if i["request_id"] == target_request
    )

    held = _wait_for_state(client, target_instance["id"], ["HELD_PENDING_INFO"], timeout=15)
    assert held["retry_count_disbursement"] == 3
    assert "not lost" in held["failure_reason"]

    # card leg must show HELD was reached without ever re-attempting a charge
    ledger = client.get(f"/landlord/instances/{target_instance['id']}/ledger").json()
    card_charges = [e for e in ledger if e["account"] == "renter_card"]
    assert len(card_charges) == 1  # charged exactly once, never re-charged


def test_reconciliation_sweep_flags_unmatched_bank_row(client):
    client.post("/ops/advance-cycle")
    time.sleep(2)

    client.post(
        "/ops/reconciliation/inject-unmatched-bank-row", json={"amount": "500.00"}
    )
    result = client.post("/ops/reconciliation/run").json()
    assert len(result["unmatched_bank_row_ids"]) == 1


def test_ledger_debits_equal_credits_across_all_scenarios(client):
    requests = client.get("/landlord/rent-requests").json()
    client.post(
        f"/ops/chaos/{requests[0]['id']}/card-fail", json={"enabled": True}
    )
    advance = client.post("/ops/advance-cycle").json()
    for instance in advance["instances"]:
        _wait_for_state(client, instance["id"], ["DISBURSED", "FAILED"], timeout=15)

    ledger = client.get("/ops/ledger").json()
    total_debit = sum(Decimal(e["debit"]) for e in ledger if e["debit"])
    total_credit = sum(Decimal(e["credit"]) for e in ledger if e["credit"])
    assert total_debit == total_credit
