---
name: pr-maintenance
description: Prepare or refresh a Dizznem Bot PR, verify local checks and GitHub Actions, and resolve simple conflicts when requested, including CHANGELOG.md.
---

# PR maintenance

1. Confirm the target branch, head commit and working tree. Inspect the full diff,
   including pending edits. Preserve unrelated work. For a status check, report
   conflicts without changing files.
2. When asked to resolve conflicts, compare the common ancestor and both branch
   versions. Combine only changes with clear intent. Never silently discard edits,
   accept an entire side by default or guess. If ambiguous, leave that conflict
   unresolved, explain both intents and ask for the specific decision needed.
3. For `CHANGELOG.md`, keep valid entries from both sides under one heading per
   intended release and the appropriate categories. Combine only true duplicates.
   Keep distinct releases separate. For pending changes without an assigned
   version, prefer a single `## [Unreleased]` above dated releases. Do not invent
   dates or versions or move published entries. Ask if release targets disagree.
4. Review resolutions against both sides. Use `git diff --check`, `git diff --cached --check`
   and `git ls-files -u` to detect leftover markers, whitespace issues and unresolved
   paths. Run the root `AGENTS.md` checks on the final tree and compare them with
   `.github/workflows/tests.yml`. Diagnose failures and rerun checks after fixes.
5. For an existing PR, inspect GitHub Actions checks and failure logs for the
   current PR revision. Report local and remote results separately. Flag pending,
   missing, stale or inaccessible checks. Distinguish local edits from the pushed commit.
   Use the PR template and mark only verified items complete.

Conflict resolution does not authorize a push, PR creation or merge. Follow
the approval boundaries in `AGENTS.md`.
