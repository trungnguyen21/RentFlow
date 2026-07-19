# RentFlow — PRD

## Problem Statement

A landlord who wants recurring rent collected automatically today has no way to *request* it — the renter has to remember to pay, every month, through a UI action. When that button click doesn't happen, rent is late with no system-level recovery path. And even when payments are automated, the systems behind them are usually opaque about failure: if a card charge fails, or an e-transfer disbursement bounces, or the server crashes mid-transaction, it's often unclear whether money was lost, duplicated, or is simply stuck — and there's no visible, auditable trail proving which of those is true.

Chexy needs to prove out the core mechanic of landlord-initiated, system-fulfilled recurring payments — and specifically needs to demonstrate, not just claim, that the system behaves correctly under the failure modes real payment infrastructure actually hits: double execution, partial failure, and crash recovery.

## Solution

RentFlow is a demo-scale payment engine where a landlord creates a `RentRequest` once, and every subsequent "cycle" (manually advanced, not real cron) the system autonomously drives that request through charging the renter's card, holding funds, and disbursing to the landlord — with zero human action required per cycle under the happy path.

Every state transition is captured as an immutable, append-only ledger entry. The charging leg and disbursing leg are independent state machines chained together, so a failure in one never silently re-triggers the other. Idempotency is enforced at the database level via a unique key derived from `(request_id, cycle_period)`, so re-triggering a cycle — whether from a double click, a retried job, or a race condition — can never produce a duplicate charge or a duplicate instance.

An ops/god view exposes one-click chaos injection (card failure, disbursement bounce, disbursement bad-info, simulated mid-transition crash) so every failure mode can be triggered and recovered from live, in front of judges, with the ledger as the source of truth throughout.

## User Stories

1. As a landlord, I want to create a `RentRequest` specifying amount, renter, and due day, so that I never have to manually invoice a renter again.
2. As a landlord, I want the due day fixed to the 1st for this demo, so that cycle math stays simple and predictable.
3. As an operator (ops/god view), I want a single "Advance cycle" control that acts as the system clock, so that I can drive the demo's timeline without waiting on real time.
4. As the system, when a cycle advances, I want to create exactly one `RequestInstance` per active `RentRequest` for that cycle if one doesn't already exist, so that repeated advances never fabricate duplicate billing periods.
5. As the system, I want every `RequestInstance`'s idempotency key deterministically derived from `sha256(request_id + ":" + cycle_period)`, so that recomputing it for the same cycle always yields the same key regardless of how many times the cycle is (re-)advanced.
6. As the system, I want the idempotency key enforced as a UNIQUE constraint at the database level (not just checked in application code), so that even a race condition between two concurrent handlers cannot produce two instances for the same cycle.
7. As the system, I want each `RequestInstance` to progress through `SCHEDULED → CHARGING → HELD → DISBURSING → DISBURSED`, and optionally to `RECONCILED`, so that the full lifecycle of a payment is explicit and inspectable at every step.
8. As the system, I want every state transition to write an immutable `LedgerEntry` row (never updated or deleted), so that the full history of money movement is auditable independent of current row state.
9. As a landlord, I want a dashboard showing current and historical instance statuses for my `RentRequest`s, so that I can see at a glance whether rent was collected and disbursed each period.
10. As an operator, I want a toggle to make the mock card-charge service fail or time out on demand, scoped to a single chosen `RentRequest`/renter (not global), so that I can demo one renter failing while others succeed unaffected.
11. As an operator, I want a toggle to make the mock disbursement service bounce (transient failure) on demand, scoped per-request, independent of the card-failure toggle, so that I can demonstrate the disbursement leg failing without touching the charging leg.
12. As an operator, I want a second, distinct toggle for "bad payout info" (as opposed to a transient bounce), so that I can demonstrate the two different disbursement failure paths the state machine defines.
13. As an operator, I want chaos toggles to be persistent (stay on until I explicitly flip them off), so that I control exactly how many failed attempts occur before I let a retry succeed.
14. As the system, I want charging to be idempotent such that re-triggering the same cycle never creates a second charge, so that a double-click or duplicate scheduler firing cannot double-bill a renter.
15. As the system, I want disbursement retries to be scoped independently of charging retries, so that a disbursement failure never causes the card to be re-charged.
16. As the system, I want a failed charge to automatically retry with simulated backoff (1s → 2s → 4s between attempts, up to 3 attempts total), so that transient failures resolve themselves visibly without manual intervention, while still being slow enough to narrate live.
17. As the system, when charge retries are exhausted (3 attempts), I want the instance to move to `FAILED` with a human-readable `failure_reason`, so that the landlord dashboard can distinguish "rent not collected this cycle" from any in-progress state.
18. As the system, I want a failed disbursement to hold funds in `HELD_PENDING_INFO` rather than lose or silently drop them, so that money already collected from the renter is never in an ambiguous state.
19. As the system, when disbursement retries are exhausted without an explicit "bad info" trigger, I want the instance to fall through to `HELD_PENDING_INFO` (never `FAILED`) automatically, so that the invariant "money already charged is never lost" holds even in the undefined-retry-exhaustion case.
20. As a landlord, I want to update payout info on an instance stuck in `HELD_PENDING_INFO` and have it manually re-trigger disbursement, so that a stuck payout has an explicit recovery path rather than sitting stuck forever.
21. As an operator, I want a "simulate crash" chaos action that raises an exception after a ledger write but before the corresponding instance state field commits, so that I can demonstrate a mid-transition crash live without literally killing the server process.
22. As an operator, I want a "resume/reprocess" action that re-derives the correct current state of a crashed instance purely from its ledger history, so that I can prove the system recovers from a crash without manual data repair.
23. As an operator, I want a manual "Run reconciliation" button (not an automatic background sweep) in the ops view, so that I control exactly when the reconciliation beat happens during a live demo.
24. As the system, when reconciliation runs, I want it to compare each `DISBURSED` instance's ledger state against `BankStatementMock` rows and mark matched instances `RECONCILED`, so that successful cycles reach a verified terminal state.
25. As the system, when reconciliation finds a `BankStatementMock` row with no matching instance, I want it flagged as "unmatched" in the ops view rather than silently ignored or silently auto-merged, so that judges can see a simulated bank-side anomaly get caught, not swallowed.
26. As an operator, I want a chaos action to inject an unmatched `BankStatementMock` row (a phantom bank record with no `instance_id`), so that I can trigger the reconciliation-mismatch scenario on demand during the demo.
27. As a landlord, I want a ledger view showing every debit/credit row across `renter_card`, `chexy_wallet`, and `landlord_account`, so that I (and judges) can visually confirm debits equal credits at all times.
28. As the system, I want every failure state (CHARGE_FAILED, DISBURSEMENT_FAILED, HELD_PENDING_INFO, FAILED) to carry a human-readable `failure_reason`, so that no failure is represented only by an opaque error code.
29. As an operator, I want to run 3 seeded `RentRequest`s (1 landlord, 3 renters) through the same "Advance cycle" click, fail one via a per-request chaos toggle, and see the other two proceed to `DISBURSED`/`RECONCILED` unaffected, so that graceful degradation (one bad instance never blocks or corrupts others) is demonstrable live, not just claimed.
30. As the system, I want amounts stored and computed using `Decimal` (not floats) end-to-end — DB column, business logic, and API serialization as strings — so that no rounding/float-drift error is possible in money math.
31. As a judge/demo viewer, I want to watch the same cycle advanced twice and see only one `RequestInstance`, one charge, and one ledger entry group result, so that idempotency is proven live rather than asserted.
32. As a judge/demo viewer, I want to watch a card failure injected, then cleared, then retried successfully, with the retry count visibly incrementing on the dashboard, so that the retry mechanism is visibly correct, not just described.
33. As a judge/demo viewer, I want a closing view of the full ledger across every scenario just demonstrated, so that I can independently verify debits equal credits without trusting a claim.
34. As a developer, I want the state-transition logic implemented as a single pure function (`apply_event(instance, event, context) -> (new_state, ledger_entries)`) that all callers (advance-cycle handler, retry handler, chaos/crash handler) go through, so that idempotency, retry-scope discipline, and ledger correctness are all testable and enforceable at one seam instead of scattered across HTTP handlers.
35. As a developer, I want an automated test suite whose test names map directly to the spec's own edge-case catalog (e.g. `test_double_advance_creates_exactly_one_instance`, `test_disbursement_failure_never_recharges_card`, `test_reconciliation_flags_unmatched_bank_row`), so that the test output itself is a second, narratable proof surface for judges alongside the live UI.

## Implementation Decisions

- **Stack:** Python + FastAPI backend, React frontend, SQLite as the datastore (local file, no hosted/network dependency — avoids live-demo connectivity risk while still providing real DB-level `UNIQUE` constraints).
- **Money representation:** `Decimal` throughout — SQLite `NUMERIC` columns mapped to Python `Decimal`, API responses serialize amounts as strings (never JSON numbers), eliminating float-precision error by construction.
- **Core seam:** a single pure state-transition function, `apply_event(instance, event, context) -> (new_state, list[LedgerEntry])`, is the one place state-machine logic lives. The advance-cycle handler, manual retry/reconcile handlers, and chaos/crash-injection handlers are all thin wrappers that load current state, call this function, and persist the result — no transition logic duplicated elsewhere.
- **Idempotency:** `idempotency_key = sha256(request_id + ":" + cycle_period)`, enforced as a UNIQUE column constraint on `RequestInstance`. Instance creation uses an insert-or-get pattern: on conflict, return the existing row rather than erroring or creating a duplicate.
- **Cycle advance scope:** a single global "Advance cycle" action processes *all* active `RentRequest`s for the new cycle period in one call, creating a `RequestInstance` per request (idempotently) and driving each through its state machine independently.
- **Auto-progression:** absent any injected failure, an instance runs fully automatically from `SCHEDULED` to `DISBURSED` within one advance-cycle call. On a leg failure, retries are automatic (not manual-click-per-attempt) with simulated backoff delays of 1s → 2s → 4s between attempts, capped at 3 attempts per leg.
- **Retry/leg independence:** charge retries only ever call the charging path; disbursement retries only ever call the disbursement path. A disbursement failure never re-invokes the charge function, and vice versa.
- **Chaos injection scope:** all chaos toggles (card-fail, disbursement-bounce, disbursement-bad-info, simulate-crash) are scoped per-`RentRequest`/instance, not global to the mock service — required so a single renter can be failed live while others in the same advance are unaffected. Toggles are persistent (stay on until explicitly cleared by the operator), not one-shot.
- **Disbursement failure paths:** two distinct chaos actions map to two distinct transitions — "bounce/timeout" → `DISBURSEMENT_FAILED` (retryable, loops back to `DISBURSING` on retry while retries remain), and "bad payout info" → `HELD_PENDING_INFO` directly (skips the retry loop). If bounce/timeout retries are exhausted without an explicit bad-info trigger, the instance falls through to `HELD_PENDING_INFO` automatically rather than reaching an undefined stuck state or `FAILED` — funds already charged are never marked lost.
- **Crash/recovery simulation:** a "simulate crash" chaos action deliberately raises after the `LedgerEntry` row for a transition is written but before the corresponding `RequestInstance.state` field commit. A separate "resume" action re-derives the instance's correct current state by replaying/reading its `LedgerEntry` history, rather than trusting a possibly-stale `state` column — demonstrating recoverability without an actual process kill.
- **Reconciliation:** manual-trigger only, via an ops-view "Run reconciliation" button (not automatic on every disbursement). On run: match `DISBURSED` instances against `BankStatementMock` rows by `instance_id`; matched → `RECONCILED`; `BankStatementMock` rows with no matching instance are flagged "unmatched" in the ops view. Successful disbursements auto-generate a matching `BankStatementMock` row; a separate chaos action injects an unmatched phantom row (`instance_id = null`) to drive the mismatch demo scenario.
- **HELD_PENDING_INFO recovery:** landlord-facing "Fix payout info" action (no real payout-field form needed, per out-of-scope real payment rails) manually re-triggers the instance back into `DISBURSING`.
- **Data model:** `RentRequest`, `RequestInstance` (with `amount_snapshot` captured immutably at creation — mid-cycle amount changes on the parent `RentRequest` never affect an already-created instance), `LedgerEntry` (append-only, accounts: `renter_card` / `chexy_wallet` / `landlord_account`), `BankStatementMock` — schema as specified in SPECS.md §6, unchanged.
- **Seed data:** 1 landlord, 3 renters, 3 `RentRequest`s — sized specifically to make the graceful-degradation NFR demonstrable live (fail one via its per-request chaos toggle, advance the cycle, show the other two reach `DISBURSED`/`RECONCILED` unaffected).
- **Frontend:** single React app, two views (Landlord Dashboard, Ops/God View) behind a simple view switcher — no auth, no renter-facing UI (renters are passive in this demo).
- **Publishing:** no issue tracker is configured for this project yet; this PRD is delivered as `PRD.md` in the project root rather than published to a tracker.

## Testing Decisions

- Tests target the `apply_event` seam as the primary unit under test — this is the highest-leverage, fastest, and most narratable seam: it covers idempotency, retry-scope discipline, and ledger-entry correctness without needing to spin up the HTTP layer or a live DB connection for the bulk of cases.
- A good test here asserts on *external behavior*: given a starting `RequestInstance` state, an event, and a context (chaos flags), assert the resulting state and the resulting `LedgerEntry` rows — not on internal call counts or private helper invocations.
- Test names should map 1:1 to the spec's own edge-case catalog (Tier A) and the user stories above, e.g.: `test_double_advance_creates_exactly_one_instance`, `test_charge_fail_then_retry_succeeds_moves_to_held_once`, `test_disbursement_failure_never_recharges_card`, `test_disbursement_retry_exhaustion_falls_through_to_held_pending_info`, `test_reconciliation_flags_unmatched_bank_row`, `test_crash_mid_transition_resume_re_derives_correct_state`.
- A thinner layer of integration tests exercises the FastAPI endpoints (advance-cycle, chaos toggles, retry, reconcile) against a real SQLite DB to confirm the unique-constraint-level idempotency guarantee actually holds at the DB layer, not just in the pure function — this is the one place a DB-level race condition could hide.
- No prior art exists in this repo (greenfield project) — this is the first test suite; the layering above (pure-function unit tests + thin DB-level integration tests) is the pattern to establish going forward for any new state-machine logic added later.

## Out of Scope

- Real auth or real user accounts (hardcoded 1 landlord, 3 renters, no login flow).
- Real payment rails (Stripe/Interac or any real sandbox) — all charge/disbursement services are in-process mocks with injectable failure modes.
- Multi-currency or multi-country support.
- Real notification delivery (email/SMS) — only the state that *would* trigger a notification is shown.
- Historical rewards/points calculation.
- Landlord mid-cycle amount changes with explicit versioning UI (F15) — the `amount_snapshot` immutability design decision is made and documented, but no UI is built to exercise changing an amount mid-cycle live.
- Watchdog/missed-scheduler-run backfill detection (F16).
- Pause/cancel of a `RentRequest` with explicit in-flight-instance handling (F17).
- Partial disbursement / split rent across roommates (F18).
- Renter-side dispute/chargeback simulation (F19).
- Concurrent-cycle stress testing beyond the 3-request graceful-degradation demo (Tier B #6 beyond what's needed for that one scenario).
- Phantom-disbursement reconciliation toward external source of truth specifically (Tier B #8) — reconciliation in this build only handles the matched/unmatched cases, not a ledger-says-DISBURSING-but-bank-says-sent conflict.
- Rounding/fee-percentage calculations (Tier C #11) — no fee logic exists to round in this build.
- Post-disbursement chargeback/clawback flow (Tier C #12).
- Publishing this PRD to an external issue tracker — none is configured for this project.

## Further Notes

- This PRD synthesizes decisions made across a `/grill-me` clarification session prior to this document — all "Implementation Decisions" above were explicit user choices, not assumptions, and should not be re-litigated without cause.
- The single most protected piece of the build, per the source spec's own timeline guidance, is idempotency + retry-scope discipline (roughly hours 11–15 of the original 24h plan). If time runs short elsewhere, cut frontend polish or any out-of-scope stretch attempt before touching this.
- Tier C edge cases (missed scheduler run, HELD-then-cancelled refund path, rounding discipline, post-disbursement chargeback) are deliberately *not* built, but should be called out by name in the project README as "identified and designed for" — this framing (consciously deferred vs. not thought of) is itself part of what the source spec identifies as scoring criteria.
