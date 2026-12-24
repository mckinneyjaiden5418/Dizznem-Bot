---
name: test-quality
description: Design or review Dizznem Bot tests, prioritize property-based coverage, add performance checks, time test runs and evaluations, and prune low-value tests.
---

# Test quality

## Start with properties

- Identify the rule that must hold for every valid input or sequence. Prefer a
  property-based test over many similar examples when the input space is large.
  Generate varied inputs and boundary cases, or exhaust a small domain. Keep
  failures reproducible by recording the counterexample or seed.
- Check observable outcomes independently of the implementation. For example,
  vary starting balances, prices and purchase sequences. A rejected purchase
  must leave funds unchanged and grant nothing. A successful one must deduct
  exactly the price once. Include exact funds and a balance drop before submission.
- Keep focused examples for distinct edge cases, permissions and failure paths.
  For bug fixes, capture the original failure and demonstrate it on the old code
  when practical. Follow `AGENTS.md` for isolation, reset state between examples,
  mock external boundaries and await async work without timing sleeps.

## Add performance coverage

- For changes affecting hot paths, data volume, caching or async responsiveness,
  add a repeatable performance test with representative and larger workloads.
  Assert correct results alongside the performance measure.
- Prefer stable checks such as query counts as a leaderboard grows or external
  requests avoided on cache hits. For latency, compare repeated measurements
  with a baseline under the same conditions. Report workload, repetitions and
  median. Avoid hard timing assertions without an established budget.

## Time tests and evaluations

- Run focused tests first, then the full suite with `pytest -v --durations=10`.
  Report elapsed time and the slowest cases by name, duration and phase
  (setup, call or teardown). Separate fixture costs from application work.
- Time other relevant evaluations with `time.perf_counter()` or the runner's
  timer. Report total duration and slow cases alongside results. Rerun suspected
  slowdowns under comparable conditions before calling them regressions.

## Remove tests that add no protection

- Ask which defect each test catches. Look for duplicates, tautologies, copied
  implementation logic, incidental wording and assertions about mock calls alone.
- When editing tests, consolidate or remove cases with no distinct value. Name
  the remaining coverage or explain why the behavior is obsolete. Replace weak
  assertions that guard a real requirement. Keep uncertain cases and flag them.
  Never cut tests just to lower the count or improve timings.
- In review-only work, cite files and recommend changes without editing tests.
  Identify missing measurements explicitly. Never invent results.
