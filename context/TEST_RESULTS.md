# Test and Observation Results

Last updated: 2026-12-05

## Automated tests

Latest complete suite:

```text
66 tests passed
```

Validation also included:

```text
python3 -m py_compile auto_torrent.py modules/intelligence.py
git diff --check
```

### Title/alias relevance gate

Commit `7c458ef` adds a pre-inspection title/alias relevance filter. Regression
tests verify:

- matching Latin and native-script aliases are retained;
- unrelated titles and substring-only false matches are rejected;
- exact-ID SeaDex references are retained;
- unrelated candidates do not reach file-tree inspection or planning;
- per-source rejection counts appear in `source_health.csv` and `REPORT.md`;
- merged source attribution survives deduplication.

The full suite passed (66 tests). This was a mocked/unit validation only: no
live mutation or TorBox action was run.

### Isolated output option

Commit `42153c0` adds `--output-dir`. The default shared output remains
unchanged. Isolated manga scans write their own checkpoints/reports and skip
the shared manga catalogue sync. Tests verify CLI parsing, output placement,
and catalogue isolation.

The full test suite now passes **68 tests**.

### Bounded live title-relevance validation

Before the test, the previous anime discovery directory was copied to:

```text
/tmp/opencode/anime-discovery-before-relevance-test-20261205-085847-dee9b4
```

No Discovery process was running. Command:

```text
./start.sh discover anime /tmp/opencode/anime-smoke-list.txt --refresh --no-sukebei
```

Observed:

- 5/5 titles completed in 159.4 seconds.
- 248 unique unrelated candidates were rejected before inspection/planning.
- 375 candidates remained; the plan contains 5 entries, one per input title.
- All 5 manifest rows are still `approved=review`.
- AnimeTosho still fails DNS resolution; Discovery continued using other sources.
- The command confirmed nothing was submitted to TorBox.

### Bounded production-manga-list prefix test

The production list contains 782 unique entries. To honor the prior 20–25
title limit, only the first 25 were scanned, using an isolated output path:

```text
Input:  /tmp/opencode/manga-production-prefix25-2190370f.txt
Output: /tmp/opencode/discovery-manga-production-prefix25-2190370f
Command: ./start.sh discover manga /tmp/opencode/manga-production-prefix25-2190370f.txt --refresh --output-dir /tmp/opencode/discovery-manga-production-prefix25-2190370f
```

Observed:

- 25/25 completed in 275.7 seconds.
- 311 candidates across 20 input entries; five entries had no candidates.
- One selected row: `7 Seeds English Complete 37 Volumes`, language
  `english_likely`, 11 seeders, healthy-swarm, file-list evidence covering 35/35
  volumes. Its manifest status is `approved=review`.
- Three AniList metadata lookups returned HTTP 404; source discovery continued.
- The isolated run did not modify canonical manga reports or sync the shared
  catalogue. Nothing was submitted to TorBox.
- The remaining 757 titles were not scanned.

## Live health checks

Command:

```text
./start.sh doctor
```

Observed:

- Nyaa RSS reachable.
- Prowlarr reachable; automatic Nyaa indexer detected.
- TorBox API authenticated; plan `1`.

## Live submitter

Command:

```text
./start.sh manga submit --execute --repeat
```

Observed:

- Tag policy entered fail-closed mode because no manga discovery plan existed
  at that moment.
- Parallel queue supervisor started.
- `All eligible torrents finished!`
- No cached submission.
- No uncached queue submission.
- Queue drained successfully.
- Catalogue snapshots refreshed.

No TorBox mutation occurred because there were zero eligible rows.

## Live queue supervisor

Command:

```text
timeout --signal=INT 20s ./start.sh queue run --media manga
```

Observed:

- Live supervisor started with configured 3-slot managed scope.
- No active tracked downloads.
- No force-start, stop, delete, or recovery action.
- Supervisor reported all queued and recovery items finished.

## Manga smoke test

Temporary list:

```text
/tmp/opencode/manga-smoke-list.txt
```

Five random entries from `manga-clean.txt` were scanned with Nyaa, Tokyo
Toshokan, Sukebei, and configured Prowlarr. A forced refresh completed:

- 5/5 titles.
- 48 Tokyo candidates.
- 52 Prowlarr candidates.
- Final reports and CSV files generated.
- No TorBox submission.

The selected manga plan was empty because candidates did not meet the planner's
language/coverage requirements.

## Empty-plan Tag Sync guard

Command:

```text
./start.sh manga tag-sync database/discovery/manga/selected_plan.csv --remove-stale-manga-tag
```

Observed:

```text
Approved/selected unique info-hashes: 0
Refusing to tag or untag anything.
Exit code: 2
```

This is correct safety behavior.

## Anime smoke test

Temporary list:

```text
/tmp/opencode/anime-smoke-list.txt
```

Five random entries from `anime-clean.txt` were scanned with Sukebei disabled.
Observed:

- 5/5 titles completed.
- 623 unique candidates.
- 5 selected review candidates.
- Non-empty `database/discovery/anime/selected_plan.csv`.
- No TorBox submission.
- Final reports generated.

Selected examples included one candidate per test title.

AnimeTosho failed all requests with DNS resolution errors for
`feed.animetosho.org`. The engine recorded the source error and continued with
other sources.
