# RentFlow — Implementation Report
### A landlord-initiated, system-fulfilled recurring rent payment engine
**Target:** Chexy sponsor track — payment infrastructure, idempotency, reconciliation, reliability
**Build window:** 24 hours

---

## 1. Executive Summary

RentFlow simulates the core mechanic Chexy would need if a landlord could **request** recurring rent instead of a renter **paying** it: a `RentRequest` is created once, and every month Chexy's system autonomously charges the renter's card, holds funds, and disburses to the landlord — with zero human action per cycle.

The demo's job is not to look like a finished product. Its job is to **prove correctness under failure**, live, in front of judges who spend their days fixing exactly these problems. Every design decision below is chosen to make failure injectable and recovery visible.

**Core narrative for judges:** "A missed button click doesn't lose rent money. A crashed server doesn't double-charge a renter. A bounced e-transfer doesn't disappear. Here's how, and here's the proof — I'll break it live."

---

## 2. Scope Decisions

### In scope (build this)
- Full state machine for a recurring payment instance
- Idempotency keyed on `(request_id, cycle_period)`
- Mock card-charge and mock disbursement (e-transfer) services with **injectable failure modes**
- Manual "advance cycle" control instead of real cron/time — you control the clock
- Append-only ledger with double-entry-style rows
- Landlord dashboard + an "ops/god view" for triggering chaos live
- A reconciliation sweep that catches and resolves at least one class of mismatch

### Explicitly out of scope (say this out loud in the demo — it signals judgment)
- Real auth / real user accounts (hardcode 1 landlord, 1–2 renters)
- Real payment rails (Stripe/Interac sandbox) — mock everything, but make the mock's *behavior* realistic
- Multi-currency, multi-country
- Real notification delivery (email/SMS) — just show the state that *would* trigger one
- Historical rewards/points calculation — that's Chexy's product, not this problem

Cutting these deliberately, and saying so, is a lowest-hanging-fruit way to look senior: you're not out of time, you *chose* not to build them.

---

## 3. Functional Requirements (prioritized)

Priority tiers map directly to build order. **P0 = must work for the demo to make sense. P1 = makes the demo strong. P2 = mention as future work / stretch if time remains.**

### P0 — Core happy path (hours 0–8)
| # | Requirement |
|---|---|
| F1 | Landlord can create a `RentRequest`: amount, renter, due day (fixed = 1st) |
| F2 | System can manually "advance to next cycle" (your fake clock) |
| F3 | On advance, system creates a `RequestInstance` for that cycle if one doesn't already exist |
| F4 | Instance progresses through: `scheduled → charging → held → disbursing → disbursed → reconciled` |
| F5 | Every state transition writes an immutable ledger entry |
| F6 | Landlord dashboard shows current + historical instance statuses |

### P1 — Failure handling & idempotency (hours 8–16)
| # | Requirement |
|---|---|
| F7 | Mock card-charge service can be told to fail/timeout on demand (admin toggle) |
| F8 | Mock disbursement service can be told to bounce/timeout on demand |
| F9 | Charging is idempotent: re-triggering the same cycle never creates a second charge |
| F10 | Disbursement retries independently of charging — a disbursement failure does **not** re-charge the card |
| F11 | Failed charge triggers retry with backoff (simulated — e.g. 3 attempts, then `failed`, needs manual intervention) |
| F12 | Failed disbursement holds funds in wallet state `held_pending_landlord_info` rather than losing them |
| F13 | Reconciliation sweep compares ledger state vs mock "bank statement" and flags/auto-resolves mismatches |
| F14 | Ops view has one-click chaos injection buttons used live in the demo |

### P2 — Stretch / talk-track only if time allows (hours 16+)
| # | Requirement |
|---|---|
| F15 | Landlord can change amount mid-cycle — define whether in-flight instance uses old or new value (versioning) |
| F16 | Missed-cycle detection: if the scheduler itself never fires, a watchdog job detects the gap and backfills |
| F17 | Landlord can pause/cancel a `RentRequest` — in-flight instances must be handled explicitly, not silently dropped |
| F18 | Partial disbursement / split rent (roommates) |
| F19 | Renter-side dispute / chargeback simulation |

---

## 4. Non-Functional Requirements

These matter *because Chexy explicitly said so* — call them out by name in your README/demo, don't just satisfy them silently.

| Category | Requirement | How to demonstrate it in 24h |
|---|---|---|
| **Idempotency** | No operation may be double-applied for the same `(request_id, cycle_period)` | Trigger the same cycle twice live; ledger shows one charge |
| **Auditability** | Every money movement is traceable to a ledger row; ledger is append-only, never mutated | Show ledger table; debits = credits at all times |
| **Consistency** | System never reaches a state where money has left one side without a corresponding record on the other | Force a mid-transition crash; show recovery re-derives correct state instead of guessing |
| **Observability** | Every instance's current state and history is inspectable without querying raw DB | Ops dashboard timeline view |
| **Recoverability** | A crashed process can resume from ledger/DB state without manual repair | Kill and restart your "advance cycle" handler mid-flight; show it picks up correctly |
| **Graceful degradation** | A single failed instance (one renter, one month) must not block or corrupt other instances | Run 3 requests in parallel; fail one, show the other two unaffected |
| **Explainability** | Every failure state has a human-readable reason attached, not just an error code | Ledger/instance row includes a `reason` field |

---

## 5. State Machine

### States
```
SCHEDULED
CHARGING
CHARGE_FAILED       (retryable, max 3 attempts)
HELD                (card charged, funds in Chexy wallet)
DISBURSING
DISBURSEMENT_FAILED (retryable, independent of charge)
HELD_PENDING_INFO   (terminal-ish: needs landlord to fix payout info)
DISBURSED
RECONCILED          (terminal success)
FAILED              (terminal failure, needs manual intervention)
```

### Transition table
| From | Event | To | Notes |
|---|---|---|---|
| — | cycle advances, no instance exists | `SCHEDULED` | idempotency key created here |
| `SCHEDULED` | scheduler picks it up | `CHARGING` | |
| `CHARGING` | card charge succeeds | `HELD` | ledger: debit renter card, credit wallet |
| `CHARGING` | card charge fails | `CHARGE_FAILED` | increment retry count |
| `CHARGE_FAILED` | retries < max | `CHARGING` | backoff delay (simulate with a counter, not real time) |
| `CHARGE_FAILED` | retries exhausted | `FAILED` | landlord notified: rent not collected |
| `HELD` | disbursement triggered | `DISBURSING` | |
| `DISBURSING` | e-transfer confirmed | `DISBURSED` | ledger: debit wallet, credit landlord |
| `DISBURSING` | e-transfer bounces/times out | `DISBURSEMENT_FAILED` | **card is NOT re-charged** |
| `DISBURSEMENT_FAILED` | retries < max | `DISBURSING` | |
| `DISBURSEMENT_FAILED` | bad landlord info detected | `HELD_PENDING_INFO` | funds safely parked, nothing lost |
| `HELD_PENDING_INFO` | landlord updates payout info | `DISBURSING` | manual re-trigger |
| `DISBURSED` | reconciliation sweep confirms bank record matches ledger | `RECONCILED` | |
| `DISBURSED` | reconciliation sweep finds mismatch | flagged, stays `DISBURSED` | shown in ops view as "needs review" |

**Key invariant to state explicitly in your demo:** the charging leg and disbursing leg are independent state machines chained together — a failure in one never silently re-runs the other. This is the single sentence that will make a fintech engineer nod.

---

## 6. Data Model

```
RentRequest
  id                UUID PK
  landlord_id       string
  renter_id         string
  amount            decimal
  due_day           int (fixed = 1)
  status            enum(active, paused, cancelled)
  created_at        timestamp

RequestInstance
  id                UUID PK
  request_id        FK -> RentRequest
  cycle_period      string  e.g. "2026-08"
  idempotency_key   string  UNIQUE = hash(request_id + cycle_period)
  amount_snapshot   decimal   -- captured at instance creation, immutable
  state             enum (see state machine)
  retry_count_charge       int
  retry_count_disbursement int
  failure_reason    string nullable
  created_at        timestamp
  updated_at        timestamp

LedgerEntry   (append-only, never updated/deleted)
  id                UUID PK
  instance_id       FK -> RequestInstance
  account           enum(renter_card, chexy_wallet, landlord_account)
  debit             decimal nullable
  credit            decimal nullable
  timestamp         timestamp
  note              string

BankStatementMock   -- simulates the "external truth" you reconcile against
  id                UUID PK
  instance_id       FK nullable  -- null = unmatched, the interesting case
  amount            decimal
  external_ref      string
  timestamp         timestamp
```

**Why `idempotency_key` is UNIQUE at the DB level, not just checked in code:** this is the detail that separates a real understanding of idempotency from a surface one. A unique constraint means even a race condition (two workers processing the same cycle simultaneously) can't produce two instances — the DB itself rejects the second insert. Mention this explicitly; it's a 30-second explanation that shows real depth.

---

## 7. Idempotency & Retry Design (the demo's centerpiece)

1. **Key derivation:** `idempotency_key = sha256(request_id + ":" + cycle_period)`. Deterministic — recomputing it for the same cycle always yields the same key, regardless of how many times "advance cycle" is clicked.
2. **Insert-or-get pattern:** attempting to create a `RequestInstance` always does an upsert keyed on `idempotency_key`. If it already exists, return the existing instance instead of creating a new one — the caller can't tell the difference between "first call" and "retry."
3. **Retry scope discipline:** retries apply to *one leg only*. A charge retry never touches disbursement; a disbursement retry never touches charging. This is what prevents the classic fintech bug of a retried operation accidentally re-running an earlier, already-successful step.
4. **Backoff simulation:** you don't need real timers for a demo — a `retry_count` field with a manual "retry now" button in the ops view is enough, and it's actually easier to control live on stage than real exponential backoff would be.

---

## 8. Edge Case Catalog

This is what Chexy said they care about most, so treat this as the actual deliverable — even edge cases you don't build should appear in your README as "identified and designed for."

### Tier A — Build and demo live (highest ROI, lowest effort)
1. **Double-trigger of the same cycle** (scheduler fires twice / judge clicks "advance" twice) → exactly one instance, one charge, one disbursement.
2. **Card charge fails, then succeeds on retry** → funds move to `HELD` only once, retry count visible.
3. **Disbursement bounces** (bad e-transfer email) → card is *not* re-charged; funds sit safely in `HELD_PENDING_INFO`; nothing is lost or duplicated.
4. **Reconciliation mismatch**: inject a `BankStatementMock` row with no matching instance (simulate a bank-side duplicate or an out-of-band manual payment) → sweep flags it as "unmatched," doesn't silently ignore or silently auto-merge it.

### Tier B — Implement if time allows, else describe in README
5. **Partial retry exhaustion** — charge fails 3x → instance goes `FAILED`, landlord dashboard shows "rent not collected this cycle," distinct from a normal in-progress state.
6. **Concurrent cycles for different requests** — one renter's failure must not block or slow another renter's successful cycle (test with 2–3 requests processed in the same "advance").
7. **Landlord changes amount mid-cycle** — does the already-`SCHEDULED` instance use the old snapshot or the new number? (Answer: the `amount_snapshot` captured at instance creation — state this design decision explicitly, it shows you thought about mutable-vs-immutable state.)
8. **Reconciliation of a "phantom disbursement"** — bank says it went out, your ledger says it's still `DISBURSING` (message loss/lag). Sweep should reconcile toward the external source of truth for the disbursement leg specifically, and log the discrepancy rather than blindly trusting either side.

### Tier C — Talk-track only (describe the design, don't build)
9. **Missed scheduler run entirely** (ops outage on the 1st) — a watchdog comparing "requests with no instance for the current cycle by day N" and backfilling.
10. **Landlord cancels request with an instance already `HELD`** — funds already charged but not yet disbursed; needs an explicit refund path, not silent drop.
11. **Rounding across fee calculations** — if you ever add a fee %, decimal rounding must be consistent and auditable (always round at the ledger-entry level, never accumulate float error).
12. **Chargeback on the card leg after disbursement already completed** — the hardest real fintech problem (money already irreversibly sent, but the card-side income is being clawed back). Good one-liner to drop in Q&A: "This is the case that would need a landlord-facing clawback/negative-balance flow, which we scoped out given time, but the ledger design supports adding a `reversal` entry type without restructuring anything."

Presenting Tier C as *consciously deferred* rather than *not thought of* is a strong signal — Chexy's own writeup said "the strange failure modes that appear once real money is involved" — showing you've enumerated them is half the prize criteria even without building all of them.

---

## 9. Architecture & Stack Recommendation

Optimize entirely for **speed of building + clarity of live demo**, not production realism.

- **Backend:** Node.js + Express, or Python + FastAPI — whichever your team is fastest in. Avoid microservices; one process, in-process "queue" (just a function call) is fine. The state machine logic matters, not the transport.
- **DB:** Postgres (even via a free hosted instance like Supabase/Neon) — you want real UNIQUE constraints for the idempotency key, not a mocked-out NoSQL store.
- **Frontend:** A single React app, two views (Landlord dashboard, Ops/god view). Skip auth entirely — a dropdown to switch "logged in as" is enough.
- **Mock external services:** two simple internal modules (`mockCardProcessor`, `mockDisbursementRail`) with an in-memory `failureMode` flag toggled from the ops UI — no real external calls needed at all.
- **"Time":** no cron. A button labeled **"Advance to next cycle"** that increments a global `currentCycle` variable server-side. This is more reliable for a live demo than anything time-based.

---

## 10. Demo Script (map directly to what you build)

| Time | Beat | Requirement demonstrated |
|---|---|---|
| 0:00–0:20 | Landlord creates a $1850/mo request, due the 1st | F1 |
| 0:20–0:50 | Advance cycle → charge → hold → disburse → reconciled, fully automatic | F3–F6 |
| 0:50–1:40 | **Click "advance" twice** on the same cycle → one charge, one ledger entry, key already exists | F9, idempotency |
| 1:40–2:30 | Inject card failure → retry → succeeds on attempt 2, retry count visible | F7, F11 |
| 2:30–3:20 | Inject disbursement bounce → funds held safely, card not re-charged, landlord sees "payment held, awaiting info" | F8, F10, F12 |
| 3:20–3:50 | Reconciliation sweep runs → flags an unmatched bank record live | F13 |
| 3:50–4:10 | Close on the ledger view: debits = credits across every scenario just shown | Auditability NFR |
| 4:10–4:30 | One sentence each on 2–3 Tier C edge cases you deliberately scoped out | Shows judgment |

Keep it under 5 minutes total — a demo that's obviously in control of its own chaos, on command, reads as far more competent than a longer feature tour.

---

## 11. 24-Hour Build Timeline

| Hours | Focus |
|---|---|
| 0–2 | Schema + models, skeleton API, "advance cycle" endpoint |
| 2–5 | Happy path state machine end to end (F1–F6) |
| 5–8 | Ledger writes on every transition, basic landlord dashboard |
| 8–11 | Mock services with injectable failure modes (F7, F8) |
| 11–15 | Idempotency enforcement + retry logic (F9–F12) — protect this block, it's the core deliverable |
| 15–18 | Reconciliation sweep (F13) + ops/god view with chaos buttons (F14) |
| 18–20 | Frontend polish — timeline visualization, ledger table |
| 20–22 | Rehearse the demo script exactly as scripted above, timed |
| 22–24 | README (state machine diagram, scoped-out edge cases, design rationale), buffer for bugs |

**Protect hours 11–15 above all else** — if you're behind schedule, cut frontend polish or Tier B edge cases before you cut idempotency. That block is the entire thesis of the project.
