# RentFlow

A landlord-initiated, system-fulfilled recurring rent payment engine — a demo built to prove correctness under failure, live: idempotency, independent charge/disbursement legs, crash recovery, and reconciliation, all with injectable chaos and an append-only ledger as the source of truth.

> Full requirements and design rationale live in [`SPECS.md`](./SPECS.md) and [`PRD.md`](./PRD.md). This README covers what was actually built and how to run it.

## Core idea

A `RentRequest` is created once. Every "cycle" (a manually-advanced fake clock, not real cron) the system autonomously charges the renter's card, holds funds in a mock wallet, and disburses to the landlord — with zero human action per cycle on the happy path. Two independent state machines — **charging** and **disbursing** — are chained together, so a failure in one leg never silently re-runs the other (a disbursement bounce never re-charges the card). Every transition writes an immutable ledger row, so the system's current state is always re-derivable from history — including after a simulated mid-transaction crash.

## Architecture

The backend is layered so business logic never depends on a framework or a database — only on abstract ports. This is what makes the state machine independently testable and the persistence layer swappable.

```mermaid
graph TB
    subgraph API["app/api — FastAPI routers"]
        RL["routes_landlord.py"]
        RO["routes_ops.py"]
        SC["schemas.py (Pydantic)"]
    end

    subgraph SVC["app/services — use cases"]
        CS["AdvanceCycleService"]
        IP["InstanceProcessor"]
        CH["ChaosService"]
        PY["PayoutService"]
        CR["CrashSimulationService"]
        RC["ReconciliationService"]
        LS["LandlordService"]
    end

    subgraph DOM["app/domain — framework-free"]
        SM["state_machine.py — apply_event (pure)"]
        MD["models.py — dataclasses"]
        PT["ports.py — abstract interfaces"]
        ID["idempotency.py"]
    end

    subgraph INFRA["app/infrastructure — concrete adapters"]
        REPO["repositories.py (SQLAlchemy)"]
        RAILS["mock_rails.py — card + disbursement"]
        CC["chaos_control.py"]
        CLK["clock.py — fake cycle clock"]
        UOW["unit_of_work.py"]
        DB[("SQLite, WAL mode")]
    end

    CONTAINER["container.py — composition root"]

    API --> SVC
    SVC --> DOM
    SVC -.depends on abstractions only.-> PT
    INFRA -.implements.-> PT
    CONTAINER -->|wires concrete infra to abstract ports| SVC
    CONTAINER --> INFRA
    REPO --> DB
    UOW --> REPO
```

Every state transition — happy path, retry, crash-resume, reconciliation — funnels through one pure function: `apply_event(instance, event) -> (new_state, ledger_entries)` in `app/domain/state_machine.py`. It touches no database, no clock, no network call, which is what makes it exhaustively unit-testable and is the seam the whole test suite is built around.

## State machine

```mermaid
stateDiagram-v2
    [*] --> SCHEDULED: cycle advances,\ninstance created idempotently

    SCHEDULED --> CHARGING: START_CHARGING
    CHARGING --> HELD: charge succeeds
    CHARGING --> CHARGE_FAILED: charge fails
    CHARGE_FAILED --> CHARGING: retry (attempts < 3)
    CHARGE_FAILED --> FAILED: retries exhausted

    HELD --> DISBURSING: START_DISBURSING
    DISBURSING --> DISBURSED: e-transfer confirmed
    DISBURSING --> DISBURSEMENT_FAILED: bounce / timeout
    DISBURSING --> HELD_PENDING_INFO: bad payout info
    DISBURSEMENT_FAILED --> DISBURSING: retry (attempts < 3)
    DISBURSEMENT_FAILED --> HELD_PENDING_INFO: retries exhausted\n(funds never lost)
    HELD_PENDING_INFO --> DISBURSING: landlord fixes payout info

    DISBURSED --> RECONCILED: bank record matched
    DISBURSED --> DISBURSED: bank record unmatched\n(flagged, needs_review)

    FAILED --> [*]
    RECONCILED --> [*]
```

**Key invariant:** the charging leg and disbursing leg are independent state machines chained together. A disbursement bounce never re-triggers a card charge; a card retry never touches disbursement. This is enforced at the type level — `apply_event` has no transition that crosses from a disbursement event into a charging state, or vice versa.

## Request flow — advancing a cycle

```mermaid
sequenceDiagram
    participant UI as Ops/God View
    participant API as FastAPI routes_ops
    participant CS as AdvanceCycleService
    participant IP as InstanceProcessor
    participant SM as apply_event (pure)
    participant DB as SQLite (ledger, append-only)
    participant Rail as Mock card / disbursement rail

    UI->>API: POST /ops/advance-cycle
    API->>CS: advance_cycle()
    CS->>CS: cycle.advance() (in-memory clock)
    loop for each active RentRequest
        CS->>DB: get_or_create(idempotency_key)
        Note over DB: UNIQUE constraint on idempotency_key —<br/>a double-trigger resolves to the same row,<br/>never a duplicate, even under a race
        CS->>IP: spawn background thread: process_instance_pipeline
    end
    CS-->>API: cycle_period, instances, newly_created, failed_request_ids
    API-->>UI: 200 OK (immediately — processing continues async)

    par per-instance, isolated
        IP->>SM: apply_event(SCHEDULED, START_CHARGING)
        SM-->>IP: CHARGING + ledger entry
        IP->>DB: persist (atomic step)
        IP->>Rail: charge(request_id, amount)
        alt success
            IP->>SM: apply_event(CHARGING, CHARGE_SUCCEEDED)
            SM-->>IP: HELD + ledger entries (debit card, credit wallet)
        else fails
            IP->>SM: apply_event(CHARGING, CHARGE_FAILED)
            Note over IP: retry with backoff (1s, 2s, 4s),<br/>max 3 attempts, independent per instance
        end
        IP->>SM: apply_event(HELD, START_DISBURSING)
        IP->>Rail: disburse(request_id, amount)
        SM-->>IP: DISBURSED + ledger entries (debit wallet, credit landlord)
        IP->>DB: persist
    end
```

One renter's failure and retry loop runs in its own thread and never blocks or delays another renter's cycle — this is what makes the graceful-degradation demo (fail one, watch the other two finish unaffected) real rather than staged.

## Data model

```mermaid
erDiagram
    RentRequest ||--o{ RequestInstance : "one per cycle"
    RequestInstance ||--o{ LedgerEntry : "append-only"
    RequestInstance |o--o| BankStatementMock : "matched by instance_id"

    RentRequest {
        string id PK
        string landlord_id
        string renter_id
        decimal amount
        int due_day "fixed to 1"
        enum status "active/paused/cancelled"
    }
    RequestInstance {
        string id PK
        string request_id FK
        string cycle_period "e.g. 2026-08"
        string idempotency_key UK "sha256(request_id:cycle_period)"
        decimal amount_snapshot "immutable at creation"
        enum state
        int retry_count_charge
        int retry_count_disbursement
        string failure_reason
        bool needs_review
        bool torn "crash-simulation marker"
    }
    LedgerEntry {
        string id PK
        string instance_id FK
        enum account "renter_card/chexy_wallet/landlord_account"
        decimal debit
        decimal credit
        string note
        enum resulting_state "for ledger-derived recovery"
        datetime timestamp
    }
    BankStatementMock {
        string id PK
        string instance_id FK "null = unmatched"
        decimal amount
        string external_ref
    }
```

`idempotency_key` is a `UNIQUE` column, not just an application-level check — a race between two concurrent handlers processing the same cycle still can't produce two instances; the database itself rejects the second insert. Verified under a real concurrent-thread test in `tests/test_idempotency_integration.py`.

## What's built vs. scoped out

Maps directly to `SPECS.md`'s priority tiers:

| Tier | Status |
|---|---|
| P0 — core happy path (F1–F6) | ✅ built |
| P1 — failure handling, idempotency, chaos, reconciliation (F7–F14) | ✅ built |
| P2 / Tier B / Tier C (amount versioning, pause/cancel, split rent, chargebacks, missed-scheduler watchdog, ...) | ⛔ deliberately not built — documented in `SPECS.md` §8 as identified and designed for, not omitted by oversight |

## Project layout

```
.
├── SPECS.md              # original requirements
├── PRD.md                # synthesized PRD from the grilling session
├── backend/
│   ├── app/
│   │   ├── domain/       # pure state machine, models, ports — no framework deps
│   │   ├── infrastructure/  # SQLAlchemy repos, mock rails, chaos control, clock
│   │   ├── services/     # use-case orchestrators (one per capability)
│   │   ├── api/          # FastAPI routers + Pydantic schemas
│   │   ├── container.py  # composition root
│   │   ├── seed.py       # 1 landlord, 3 renters, 3 RentRequests
│   │   └── main.py
│   └── tests/            # 20 tests: state-machine unit, idempotency integration, e2e
└── frontend/
    └── src/
        ├── pages/LandlordDashboard.tsx   # create requests, view instances/ledger
        └── pages/OpsView.tsx             # advance cycle, chaos injection, crash/resume, reconciliation
```

## Running it

**Backend**
```bash
cd backend
uv venv .venv --python 3.10 && source .venv/bin/activate
uv pip install -r requirements.txt
uvicorn app.main:app --reload   # http://localhost:8000
```

**Tests**
```bash
cd backend && source .venv/bin/activate
pytest tests/ -v
```

**Frontend**
```bash
cd frontend
npm install
npm run dev   # http://localhost:5173
```

Two views, no auth: **Landlord Dashboard** (create rent requests, watch instance/ledger status, fix payout info) and **Ops / God View** (advance the fake clock, toggle chaos per renter, simulate crashes, run reconciliation).

## Demo script

1. **Happy path** — click *Advance Cycle*: all instances walk `SCHEDULED → HELD → DISBURSED` automatically.
2. **Idempotency** — click *Retrigger Current Cycle* twice: no duplicate instance, no duplicate charge, same `idempotency_key`.
3. **Card failure** — toggle *Card Fail* for one renter, advance: watch retries tick 1→2→3 with visible backoff, landing on `FAILED` with a human-readable reason, while the other two renters finish unaffected.
4. **Disbursement bounce** — toggle *Disb Bounce*: funds land in `HELD_PENDING_INFO`, ledger shows the card was charged exactly once and never re-attempted.
5. **Crash + recovery** — click *Crash* on an in-flight instance, then *Resume*: state is re-derived from the ledger, not trusted from a stale column.
6. **Reconciliation** — *Inject Unmatched Bank Row*, then *Run Reconciliation*: matched instances become `RECONCILED`; the unmatched row is flagged, never silently dropped.
7. **Ledger close** — scroll the Global Ledger panel: debits equal credits across every scenario above.
