# AI Handoff Memory — Auto-Torrent

Last updated: 2026-12-05

## Mission

Maintain Auto-Torrent as a safe, dashboard-first manga/anime acquisition system.
The system searches public torrent indexes, builds reviewable plans, and can
submit approved torrents to TorBox under explicit operator control.

## Repository

- Workspace: `/mnt/Storage/Server/Services/Auto-Torrent`
- Branch: `main`
- Remote: `origin`
- Latest validated code commit: `42153c0`
- Working tree was clean after the latest push.

## Read before acting

Read all files in this folder, especially:

- `CURRENT_STATE.md`
- `HISTORY.md`
- `TEST_RESULTS.md`
- `KNOWN_ISSUES.md`

Do not use or request `sudo` for normal project operations. Never read, print,
copy, or commit credentials. API keys remain under ignored `auth/`.

## Current intended workflow

### Production

1. Run `./start.sh` for the dashboard.
2. Production manga default list is:
   `lists/manga/list.md`.
3. Use Discovery Intelligence and explicitly select the list.
4. Review generated candidates and plan.
5. Preview Tag Sync or submission.
6. Perform live TorBox actions only after explicit confirmation.
7. Run Queue Supervisor only when queue state and scope are understood.

### Testing

Use a temporary small list under `/tmp/opencode/`, normally sampled from
`lists/manga/manga-clean.txt` or `lists/anime/anime-clean.txt`. Never let a
small smoke scan overwrite production discovery outputs without first backing
them up or using an isolated output directory.

## Live test authorization

The operator authorized full live mutation scope during this session, but the
actual live submitter found zero eligible rows, the live queue had no tracked
items, and the empty-plan Tag Sync guard refused all changes. Therefore no
TorBox submission, tag mutation, start/stop, or deletion occurred.

Do not assume that authorization remains valid for a future session; confirm
again before any new live mutation.

## Important current runtime facts

Runtime files are ignored by Git and may differ from source history. Inspect
them before continuing:

- `database/settings.json`
- `database/discovery/manga/scan_progress.json`
- `database/discovery/manga/selected_plan.csv`
- `database/discovery/anime/selected_plan.csv`
- `database/manga/queue_state.json`

The latest bounded anime smoke test produced a non-empty anime plan. The latest
bounded manga smoke test produced an empty manga plan because the planner
rejected all candidates under its language/coverage rules.

Discovery now rejects candidates that do not match the requested title/aliases
before file inspection and planning. The bounded anime smoke test was rerun
after this change: 5/5 titles completed, 248 unrelated candidates were rejected,
375 remained, and all 5 selected rows remain review-only. The AnimeTosho DNS
error persists. No TorBox action was performed.

Discovery also supports `--output-dir` for isolated reports/checkpoints. A
bounded prefix scan of the 782-entry production manga list completed the first
25 entries in an isolated directory; only one row was selected, and it remains
review-only. The earlier 20–25-title cap still applies unless the operator
explicitly authorizes scanning the remaining entries.

## Handoff update protocol

After each meaningful action:

1. Record the command and result in `TEST_RESULTS.md`.
2. Record unresolved problems in `KNOWN_ISSUES.md`.
3. Update `CURRENT_STATE.md`.
4. Append a dated entry to `HISTORY.md`.
5. Update this file if the next action or safety boundary changed.
