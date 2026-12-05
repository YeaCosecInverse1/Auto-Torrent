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
- Latest code commit: `e4fcca9`, pushed to `origin/main`.
- Latest full automated test result: 95 passed.
- Before acting, check `git status --short --branch` and `git log -5 --oneline`;
  documentation and handoff commits may be newer than the latest code commit.

## Read before acting

Read the root `AGENTS.md` and all files in this folder, especially:

- `CURRENT_STATE.md`
- `HISTORY.md`
- `TEST_RESULTS.md`
- `KNOWN_ISSUES.md`

Do not use or request `sudo` for normal project operations. Never read, print,
copy, or commit credentials. API keys remain under ignored `auth/`.
Never add or commit the repository's `.git/` directory. Normal Git commits and
pushes preserve reachable history on `origin`; if an offline history backup is
requested, use a Git bundle outside the repository rather than nesting `.git`.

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

For manga tests, reuse committed `lists/manga/test-list.md` (50 random unique
titles, seed `20261205`) unless the operator requests another sample. Use
`--output-dir /tmp/opencode/<unique-run-name>` so smoke scans do not replace
shared reports or sync the manga catalogue. Anime tests still require an
explicit anime list and should use the same isolated-output rule.

Manga plans now require inspected torrent files ending directly in `.cbr` or
`.cbz`. Generic `.zip`, `.rar`, `.7z`, PDFs, and uninspected/unknown packaging
are excluded; archives are not extracted. The user's `.cdz` wording was
interpreted as `.cbz`.

Discovery submission and Tag Sync also require archive evidence to match the
local inspected file-tree cache for the same info-hash. Submission magnets must
resolve to that exact hash; absent or mismatched evidence fails closed.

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

The latest bounded anime smoke test produced a non-empty anime plan. The shared
manga Discovery plan is empty. A fresh isolated 50-title manga scan produced
two review-only `One Piece` rows; both are `english_likely` and therefore
ineligible for selected-plan submission and automatic Tag Sync.

Discovery now rejects candidates that do not match the requested title/aliases
before file inspection and planning. The bounded anime smoke test was rerun
after this change: 5/5 titles completed, 248 unrelated candidates were rejected,
375 remained, and all 5 selected rows remain review-only. The AnimeTosho DNS
error persists. No TorBox action was performed.

Discovery also supports `--output-dir` for isolated reports/checkpoints. The
production manga file has 782 non-comment rows and parses to 780 unique titles.
A follow-up post-policy scan after the AniList fixes completed 50/50 in
1025.3 seconds and recorded 909 candidate rows. Its two selected One Piece rows
are the same hashes as before, remain `approved=review` / `english_likely`, and
have direct `.cbz` files verified against the local cached trees. AniList now
reports six normal `no_match` outcomes, 63 attempted queries, and zero errors.
Prowlarr:Nyaa.si had one `partial_error` entry due to two timeouts for A Town
Where You Live; other applicable sources completed. Output:
`/tmp/opencode/discovery-manga-test-list-anilist-no-match-20261205`. At that
point the full production list had not been scanned; the isolated run did not
sync shared catalogue state or contact TorBox.

At the operator's direction, the shared 762-row legacy manifest was re-attested
from the local inspected-tree cache. Backup:
`database/manga/manifest.csv.pre-archive-attestation.bak`. All original column
values, including approvals and review reasons, were verified unchanged. Of 609
approved rows, 520 rows across 516 unique hashes pass archive policy; the other
approved rows include 40 unsupported trees and 49 missing/invalid cached trees.
All 516 compliant hashes are already in the completion journal, so the
cached-only submit dry-run still found zero eligible submissions. The shared
Discovery plan is empty and Tag Sync remains fail-closed.

## Immediate continuation — do this before other work

The operator explicitly requested a full scan of the production manga list.
It was started once, with `--refresh`, in an isolated output directory:

- Input: `lists/manga/list.md` (782 non-comment rows; 780 unique titles)
- Output: `/tmp/opencode/discovery-manga-production-full-archive-anilist-20261205`
- Full log: `/tmp/opencode/discovery-manga-production-full-archive-anilist-20261205.log`
- Command:
  `python3 auto_torrent.py discover manga lists/manga/list.md --refresh --output-dir /tmp/opencode/discovery-manga-production-full-archive-anilist-20261205`
- Last observed Python PID: `105031`
- Background shell handle in the launching session: `sh_245914d79001tYT7BzJv3F5a6B`

**Do not launch a duplicate scan.** First check whether the exact process is
still running:

```bash
pgrep -af '^python3 auto_torrent.py discover manga lists/manga/list.md --refresh --output-dir /tmp/opencode/discovery-manga-production-full-archive-anilist-20261205'
```

If it is running, leave it alone and inspect the existing log with:

```bash
tail -n 60 -f /tmp/opencode/discovery-manga-production-full-archive-anilist-20261205.log
```

Ctrl+C stops only `tail`, not Discovery. If no process is running, inspect the
output directory and log for a completion marker before deciding whether any
resume is needed; never overwrite this output directory. Expected review files
include `REPORT.md`, `coverage.csv`, `source_health.csv`, `selected_plan.csv`,
`manifest.csv`, `candidates.csv`, and `missing_units.csv`.

After completion:

1. Confirm the report says all 780 unique titles completed; capture runtime,
   candidate count, source-health errors/timeouts, and selected-plan count.
2. Inspect every selected row. For manga, require direct `.cbz`/`.cbr`
   evidence verified against `cache/torrents` for the same info-hash; inspect
   language and review/approval status. A plan row alone is not permission to
   submit.
3. Keep this scan isolated. Do not copy its plan into the shared
   `database/discovery/manga/selected_plan.csv` or mutate the legacy manifest
   based on scan output without operator approval.
4. Update `CURRENT_STATE.md`, `KNOWN_ISSUES.md`, `TEST_RESULTS.md`, and
   `HISTORY.md`; commit and push the reviewed handoff. Report a clear go/no-go.
5. No TorBox submission, Tag Sync, queue control, or deletion is authorized by
   the scan request. Get fresh, action-specific operator confirmation before
   any live mutation.

The isolated scan does not sync shared catalogue state or contact TorBox. The
shared Discovery plan is empty, and the last cached-only submit dry-run reported
zero eligible submissions. The legacy manifest attestation is local ignored
runtime state; preserve both it and
`database/manga/manifest.csv.pre-archive-attestation.bak`.

## Handoff update protocol

After each meaningful action:

1. Record the command and result in `TEST_RESULTS.md`.
2. Record unresolved problems in `KNOWN_ISSUES.md`.
3. Update `CURRENT_STATE.md`.
4. Append a dated entry to `HISTORY.md`.
5. Update this file if the next action or safety boundary changed.
