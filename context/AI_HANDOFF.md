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
- Latest code commit: `3deec44`, pushed to `origin/main`.
- Latest full automated test result: 97 passed.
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
manga Discovery plan is empty. A prior isolated 50-title manga scan produced
two review-only `One Piece` rows; both were `english_likely` and therefore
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

## Latest full production-list scan

The operator-requested full scan has completed. It used title-filter version 2;
the false-positive fix committed afterward as `e234f67`/`3deec44` is not
reflected in this output. Treat its plan as an audit snapshot only, not as a
current production plan.

- Input: `lists/manga/list.md` (782 non-comment rows; 780 unique titles)
- Output: `/tmp/opencode/discovery-manga-production-full-archive-anilist-20261205`
- Full log: `/tmp/opencode/discovery-manga-production-full-archive-anilist-20261205.log`
- Result: 780/780 titles, 13,204 candidate rows, 7 selected review rows,
  11,290.51 seconds, 43/15,357 known coverage units.
- Source health: AniList 693 `ok` / 87 `no_match`, 931 queries, zero errors;
  Nyaa 779 `ok` / 1 `partial_error` (TLS timeout for The Shadow Over Innsmouth);
  Prowlarr:Nyaa.si 712 `ok` / 68 `error` (146 HTTP 400 query errors, plus one
  `KeyError: cache_hits` telemetry error); Prowlarr:Sukebei, native Sukebei,
  and Tokyo Toshokan each completed 780/780.
- All seven selected rows were `approved=review`, `english_likely`, and had
  `.cbr`/`.cbz` evidence verified against the correct cache,
  `cache/intelligence-torrent-files`. Tag Sync eligibility was zero.
- One selected row for the list title `Real` was an unrelated adult release
  matching the common word “real”. Commit `e234f67` tightened single-word
  matching to the release-title prefix and fixed Prowlarr error telemetry;
  `3deec44` bumped `title_filter_version` to 3 so old checkpoints are invalidated.
  Tests cover both regressions; a corrected full-list rescan is now in progress
  as detailed below.
- Isolated scan skipped shared catalogue sync and made no TorBox calls. The
  shared plan remains empty. Do not promote this output or perform live TorBox
  actions; get fresh, action-specific operator confirmation before mutation.
- To inspect the completed report, read `REPORT.md`, `source_health.csv`,
  `selected_plan.csv`, and `manifest.csv` under the output directory. The old
  output and log are preserved; do not overwrite them. The version-3
  revalidation is currently running below. For any future full scan, use a new
  unique output directory and confirm no scan is already running first.

The legacy manifest attestation is local ignored runtime state. Preserve it and
`database/manga/manifest.csv.pre-archive-attestation.bak`.

### Corrected full-list revalidation — currently running

The operator's request for the full production audit is being completed against
the fixed title filter (version 3). This is a revalidation, not a duplicate:

- Output: `/tmp/opencode/discovery-manga-production-full-titlefilter-v3-20261205`
- Log: `/tmp/opencode/discovery-manga-production-full-titlefilter-v3-20261205.log`
- Command:
  `python3 auto_torrent.py discover manga lists/manga/list.md --refresh --output-dir /tmp/opencode/discovery-manga-production-full-titlefilter-v3-20261205`
- Last observed Python PID: `136129`
- Background shell handle: `sh_2464bfa5f001B5eiGjO5hDFhkH`
- `--refresh` clears cached HTTP responses only; verified torrent file-tree
  cache remains intact.

**Do not start another Discovery process.** If continuing in another session,
check the exact process first:

```bash
pgrep -af '^python3 auto_torrent.py discover manga lists/manga/list.md --refresh --output-dir /tmp/opencode/discovery-manga-production-full-titlefilter-v3-20261205'
```

If active, inspect the existing log with `tail -n 60 -f` on the log path above;
Ctrl+C stops only `tail`. If complete, inspect the existing output—do not
overwrite it. Validate 780/780 completion, confirm the *Real* adult false
positive is no longer selected, review all selected rows and source-health
failures, and verify direct comic archives against
`cache/intelligence-torrent-files`. Keep results isolated. Update all context
records and commit/push the results. No TorBox operation is authorized.

## Handoff update protocol

After each meaningful action:

1. Record the command and result in `TEST_RESULTS.md`.
2. Record unresolved problems in `KNOWN_ISSUES.md`.
3. Update `CURRENT_STATE.md`.
4. Append a dated entry to `HISTORY.md`.
5. Update this file if the next action or safety boundary changed.
