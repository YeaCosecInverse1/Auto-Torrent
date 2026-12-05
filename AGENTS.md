# Instructions for AI agents

This repository is operated across sessions. The user expects an agent with no
prior conversation context to resume safely and accurately.

## Required startup

Before making changes or starting jobs:

1. Read `context/AI_HANDOFF.md`, `context/CURRENT_STATE.md`,
   `context/KNOWN_ISSUES.md`, `context/TEST_RESULTS.md`, and `context/HISTORY.md`.
2. Check `git status --short --branch` and `git log -5 --oneline`.
3. Follow the active-work instructions and paths recorded in `AI_HANDOFF.md`.
   Check for an already-running process before starting a long scan; never
   duplicate a scan or overwrite its output.

## Safety and state

- Never read, print, copy, or commit credentials.
- Never add or commit `.git/`; use normal commits/pushes for history. If an
  offline history backup is requested, use a Git bundle outside the repository.
- `database/`, `cache/`, and `auth/` contain ignored runtime state. Inspect and
  preserve them; do not assume Git commits capture them.
- Do not perform TorBox submissions, tag changes, queue control, or deletions
  without fresh, action-specific operator confirmation.
- Prefer isolated Discovery outputs under `/tmp/opencode/` for scans. Do not
  promote an isolated plan into shared runtime state without approval.

## Continuity

After meaningful work, record commands, outcomes, unresolved issues, and the
next exact action in the context files; commit and push those handoff updates.
Distinguish tested facts from assumptions and never describe an in-progress
scan as complete.
