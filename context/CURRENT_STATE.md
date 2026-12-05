# Current State

Last updated: 2026-12-05

## Source state

- Branch: `main`
- Latest code commit: `e4fcca9` (pushed to `origin/main`).
- Latest full automated test result: 95 passed.
- Submission and Tag Sync require archive evidence matching the local inspected
  file-tree cache for the same info-hash; submission magnets must resolve to
  that hash.
- The title-relevance filter is committed and pushed; bounded live validation
  completed after the change.
- `discover --output-dir` now supports isolated reports/checkpoints without
  syncing the shared manga catalogue.

## Runtime state

Runtime state is under ignored `database/` and is not represented by the
latest Git commit.

### Manga

- The production default setting is now `lists/manga/list.md`.
- A bounded smoke scan used `manga-clean.txt`.
- Current manga discovery output was generated from the 5-title smoke list.
- Current manga `selected_plan.csv` is empty.
- Empty-plan Tag Sync refused all changes.
- The previous 377-title manga scan was interrupted around 23/377 and its state
  backups remain in `database/discovery/manga/`.
- `lists/manga/list.md` has 782 non-comment rows, which parse to 780 unique
  titles.
- Isolated test output:
  `/tmp/opencode/discovery-manga-production-prefix25-2190370f`
- That test completed 25/25 in 275.7 seconds, generated 311 candidates across
  20 entries, and selected one review-only row (`7 Seeds`, English-likely,
  healthy swarm, file-list evidence for 35/35 volumes). No shared catalogue or
  canonical manga output was changed.
- `lists/manga/test-list.md` is a deterministic 50-title random sample
  (seed `20261205`) and is the required input for upcoming manga tests.
- The earlier sample scan completed 50/50 in 863.0 seconds using title-filter
  version 2 and produced four review-only rows, but predates the archive policy
  and is stale for packaging review:
  `/tmp/opencode/discovery-manga-test-list-20261205`
- The previous sample-run output is preserved at
  `/tmp/opencode/discovery-manga-test-list-before-alias-fix-20261205-095712-ae1895`.
- Initial post-policy scan completed 50/50 in 726.2 seconds with 925 candidates
  and two selected `One Piece` rows. Both rows are `english_likely`,
  `approved=review`, and have direct `.cbz` files confirmed by cache-backed
  file-tree validation. Automatic Tag Sync eligibility was zero. Output:
  `/tmp/opencode/discovery-manga-test-list-archive-20261205-rerun`
- Follow-up scan after commits `d2ba2c6` and `e4fcca9` completed 50/50 in
  1025.3 seconds with 909 candidate rows and the same two selected One Piece
  hashes. Both remain review-only, English-likely, and cache-verified `.cbz`.
- The follow-up source health shows AniList 44 `ok`, 6 `no_match`, 63 attempted
  queries, and zero errors. Prowlarr:Nyaa.si had 49 `ok` rows and one
  `partial_error` with two timeouts for A Town Where You Live. Nyaa, Tokyo
  Toshokan, Sukebei, and Prowlarr:Sukebei completed their title checks.
- `Stalker` again had no candidates after 31 ambiguous results were rejected.
  Output: `/tmp/opencode/discovery-manga-test-list-anilist-no-match-20261205`.
- The follow-up run used isolated output and skipped shared catalogue sync.
  Nothing was submitted to TorBox.
- An initial scan attempt hit the 120-second harness limit at 5/50 and left
  partial isolated output at
  `/tmp/opencode/discovery-manga-test-list-archive-20261205-105621`.
- Bounded manga scans skipped shared catalogue sync and did not change shared
  Discovery reports or catalogue.
- The shared Discovery plan is empty. The legacy
  `database/manga/manifest.csv` has 762 rows (609 approved) and has now been
  re-attested from cached inspected file trees at the operator's direction.
  Backup: `database/manga/manifest.csv.pre-archive-attestation.bak`; all
  pre-existing values, approvals, and review reasons were verified preserved.
- New read-only-by-default command: `python3 auto_torrent.py manga archive-audit`.
  The current audit finds 520 approved rows across 516 unique hashes with
  cache-backed direct comic archives; 40 approved rows have unsupported trees
  and 49 lack a valid cached tree. No magnet/hash mismatches.
- Cached-only submit dry-run still reports zero eligible rows because all 516
  compliant approved hashes are already in the completion journal. Tag Sync
  eligibility remains zero.
- At the operator's direction, full production-list Discovery is running with
  isolated output at
  `/tmp/opencode/discovery-manga-production-full-archive-anilist-20261205`.
  It was launched once with `--refresh`; last observed Python PID was `105031`
  (background shell handle `sh_245914d79001tYT7BzJv3F5a6B`). Do not launch a
  duplicate. Full log:
  `/tmp/opencode/discovery-manga-production-full-archive-anilist-20261205.log`.
  Check the exact process before resuming; see `AI_HANDOFF.md` for commands and
  post-run validation steps. The scan is isolated and makes no TorBox calls.

### Anime

- A bounded 5-title smoke scan completed successfully.
- Current anime discovery output was regenerated using title-filter version 1.
- The scan completed 5/5 titles, rejected 248 unrelated candidates, retained
  375, and produced 5 selected review-only candidates.
- The full pre-test anime output is preserved at
  `/tmp/opencode/anime-discovery-before-relevance-test-20261205-085847-dee9b4`.
- AnimeTosho had DNS failures.
- Its DNS failure did not stop Discovery; other sources completed.
- No TorBox submission was performed from the anime plan.

### TorBox

- Read-only doctor passed Nyaa RSS, Prowlarr connectivity/indexer discovery,
  and TorBox authentication (plan `1`).
- `python3 auto_torrent.py manga submit --dry-run --mode cached-only --no-manage-queue`
  found zero eligible rows in the current legacy manifest; no requests were sent.
- Live queue test found no active managed downloads.
- No TorBox submission, tag change, queue control, or deletion occurred during
  this audit.

## Current recommended stopping point

Do not perform live TorBox mutation. Do not use either older sample output as
the production plan. The fresh 50-title output is packaging-verified but
review-only. The production manifest has been re-attested locally with a
verified backup; its currently compliant hashes are already complete. The
operator-directed 780-title scan is running in isolation. Follow
`AI_HANDOFF.md` to resume/review it, update all context records, and commit/push
the results before recommending any live action.
