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
- Latest validated code commit: `e4fcca9`, pushed to `origin/main`.
- Latest full automated test result: 95 passed.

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
The post-policy sample completed 50/50 in 726.2 seconds with 925 candidates.
Its two selected rows are review-only and their direct `.cbz` files were
verified against the local cached file trees. AniList source health recorded
six HTTP 404s; a later probe confirmed that at least one such response is the
API's normal GraphQL no-match shape. The original bodies were not retained, so
the six old rows cannot be classified retrospectively. The client now handles
that exact shape as no-match. The full production list has not been scanned. Output:
`/tmp/opencode/discovery-manga-test-list-archive-20261205-rerun`.
The AniList attempt counter is also fixed for future source-health reports; no
full live scan has been rerun after these metadata fixes.

The existing shared legacy manga manifest has 762 rows, including 609 approved
rows, but predates the archive attestation fields. A read-only cached-only
submission dry-run found zero eligible rows. Preserve manual approvals before
any re-export/review.

`python3 auto_torrent.py manga archive-audit` is a new read-only-by-default
legacy manifest audit. Its production dry-run found 520/609 approved rows
(516 unique hashes) with cache-backed direct comic archives; the other approved
rows had 40 unsupported trees and 49 missing/invalid cached trees. `--apply`
adds only archive evidence and creates a backup, but has not been run against
the production manifest. Do not apply it without operator approval: doing so
would restore those previously approved rows to submission/Tag Sync eligibility
when other gates pass.

## Handoff update protocol

After each meaningful action:

1. Record the command and result in `TEST_RESULTS.md`.
2. Record unresolved problems in `KNOWN_ISSUES.md`.
3. Update `CURRENT_STATE.md`.
4. Append a dated entry to `HISTORY.md`.
5. Update this file if the next action or safety boundary changed.
