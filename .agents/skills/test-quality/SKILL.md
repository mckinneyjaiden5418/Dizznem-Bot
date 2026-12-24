---
name: test-quality
description: Design or review pytest coverage for Dizznem Bot behavior changes, bug fixes and test refactors. Identify gaps, brittle assertions and redundant cases.
---

# Test quality

- Map each meaningful behavior change to an observable result. Cover the normal
  path and relevant boundaries and failures. For a bug fix, add a regression case
  that fails on the old behavior. Demonstrate this when practical.
- Assert outcomes and side effects, including what must remain unchanged on failure.
  For example, lower a balance after opening a store view and verify the rejected
  purchase grants nothing and deducts nothing. See `tests/test_store_views.py`.
- Follow the isolation guidance in `AGENTS.md`. Mock external boundaries, keep the
  logic under test real and await async behavior without timing sleeps.
- Ask what defect each test would catch. Flag cases that duplicate the same risk,
  copy implementation logic, depend on incidental wording or only assert mock calls.
  Give file references and explain the gap. Preserve distinct scenarios and useful
  coverage. Never remove a test just to reduce the count.
- When implementing changes, run the affected tests first (for example,
  `pytest -v tests/test_store_views.py`). In review-only work, report gaps and
  suggest focused cases without editing tests.
