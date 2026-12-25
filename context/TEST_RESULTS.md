## 2026-12-25 — Final merged-main verification — PASS

Main head: `d023920d78eecea790fdd5055881293b30d52d51`
GitHub Actions run #51745678193: https://github.com/YeaCosecInverse1/Auto-Torrent/actions/runs/51745678193

- Python 3.10, 3.11, 3.12, and 3.13 all completed successfully.
- Each job passed `bash -n start.sh`.
- Each job passed `python -m compileall -q auto_torrent.py modules tests`.
- All 238 offline tests passed on each Python version (952 total test
  executions).
- This verifies the merged application code and current main commit, not
  terminal appearance on the user's ProBook or live TorBox behaviour.
- No production scan, TorBox submission, tag mutation, queue action, or
  runtime-data cleanup was performed for this verification.

## 2026-12-25 Compact workflow progress fix — PASS

PR #5, head `95672019b945667534b8dd01c4dff98676122eb0`, GitHub Actions
run #51745333999:

- `bash -n start.sh` passed.
- `python -m compileall -q auto_torrent.py modules tests` passed.
- All 238 offline tests passed independently on Python 3.10, 3.11, 3.12,
  and 3.13 (952 test executions total).
- Added regression coverage for the Standard Batch shared bounded progress
  path and compact path formatting.
- The first PR run exposed two tests coupled to the previous refusal wording;
  the wording was adjusted to preserve the precise archive-evidence phrase,
  then the full matrix passed.
- No local terminal visual inspection, production scan, TorBox submission,
  tag mutation, queue action, or runtime data mutation was performed.
- Run URL: https://github.com/YeaCosecInverse1/Auto-Torrent/actions/runs/51745333999.

## 2026-12-25 Terminal QoL / Advanced Settings

### Merged PR baseline — PASS

PR #2, head `4c92d97b55f86792f4c4f7caea5633c9883e694c`, GitHub Actions
run #146:

- `bash -n start.sh` passed.
- `python -m compileall -q auto_torrent.py modules tests` passed.
- All 223 offline tests passed independently on Python 3.10, 3.11, 3.12,
  and 3.13.

### Post-merge refinements — PASS

Main contains additional semantic log-colour tests, narrow-terminal progress
width checks, and empty-catalogue progress checks. Main workflow run #164 for
`b0ccfc8ec23b63dacf9abbfc63c14db0dc0c0e3b` passed on Python 3.10–3.13:
229 offline tests per version, shell syntax, and compileall.

## 2026-12-24 Terminal UX safety regression suite — PASS

Validation: GitHub Actions run #110, commit
`a79135f25b7a8bd9c8a0334478dffb92ad4f8c51`.

- `bash -n start.sh` passed.
- `python -m compileall -q auto_torrent.py modules tests` passed.
- Python 3.10, 3.11, 3.12, and 3.13 each passed all 214 offline tests
  (856 total test executions).
- Added coverage for same-line prompt arrows, exact-count confirmation for
  bulk Lazy Mode approval, and cancellation back to individual review.
- Existing Discovery resume-without-requery regression passed after adding
  the required `sys` import for terminal encoding/progress detection.
- Run URL: https://github.com/YeaCosecInverse1/Auto-Torrent/actions/runs/51545610408.
- No local server or live TorBox operation was performed.

## 2026-12-24 Terminal UI/UX regression suite — PASS

Validation: GitHub Actions run #107, commit
`789e2a2167d0ea53066403471fe64d4fb3188c4c`.

- Python 3.10, 3.11, 3.12, and 3.13 matrix: all four jobs succeeded.
- `compileall` passed on all four Python versions.
- Full offline suite: 212 tests passed per version (848 test executions).
- New dashboard coverage checks nested navigation to Review and Fresh Batch,
  Title Knowledge Builder routing, and grouped Settings presentation.
- No local HP/server execution, live indexer/metadata scan, archive operation,
  TorBox submission, tag mutation, queue control, or runtime data mutation.
- Run URL: https://github.com/YeaCosecInverse1/Auto-Torrent/actions/runs/51543131899.

## 2026-12-24 Queue preservation regression coverage — PASS

- Added regression tests for positive-speed Long-ETA retention, protected
  active downloads preventing a false drained/Phase 3 state, and both failed
  and successful tracker-reannounce paths before stalled deletion.
- Fixed queue summary initialization and diagnostics for the Checking
  watchdog, and exposed in_scope_active_slots for correct all-drained
  accounting and regression assertions.
- GitHub Actions run #94 passed on final dashboard/documentation head
  `f79b0c9b9f323f4e2b3e19c6af75c950f41e7f32`: Python 3.10, 3.11, 3.12,
  and 3.13 each passed `compileall` and all 202 offline tests (808 test
  executions total). Run URL:
  https://github.com/YeaCosecInverse1/Auto-Torrent/actions/runs/51528151680.
  This validates offline code/tests, not the user's live TorBox account or
  local runtime.
- Tests use temporary files, a fake clock, and mocked TorBox clients. No live
  TorBox actions or runtime mutation were performed. No local test execution
  is claimed.

# Test and Observation Results

## 2026-12-23 Final release CI — PASS

Validation: GitHub Actions run #64, tested code commit
`7abe4db9d05edeac769884ed5daa544c51c2cbb3`.

- Python 3.10, 3.11, 3.12, and 3.13 matrix: all four jobs succeeded.
- Full offline suite: 190 tests passed on each version (760 executions total).
- `python -m compileall -q auto_torrent.py modules tests`: passed on all four.
- All workflow steps completed successfully; no failed matrix jobs.
- This validates offline code/tests only. It does not exercise live indexers,
  the local server, archive bytes, or the TorBox account.
- Release scope is frozen for supervised, approval-gated use. No further
  feature stage is required before operating under the documented review
  controls.

## 2026-12-23 Stage 16 media-kind inventory observation

- Static scan of the current source list found 782 records:
  372 with explicit media hints, 410 without a
  recognized hint, and 46 with multiple hint categories.
- The full marker counts and review queues are documented in
  `context/MEDIA_KIND_AUDIT.md`.
- This is an inventory observation, not an application test run. No provider
  request, source edit, production scan, runtime DB operation, archive
  extraction, or TorBox action occurred.


## 2026-12-23 Stage 15 Unicode-aware AniList title similarity

Validation: GitHub Actions run #60, commit
ddff50a84f3f071ad73f210f9094210e4a336cec.

- Python 3.10, 3.11, 3.12, and 3.13 matrix: all passed.
- Full offline suite: 190 tests passed on each matrix version.
- `python -m compileall -q auto_torrent.py modules tests`: passed on all
  four versions.
- Regression tests verify an exact Japanese title scores 1.0 and a different
  Japanese title does not cross the 0.82 AniList acceptance threshold.
- `title_filter_version` advanced from 4 to 5.
- No live AniList request, production Discovery scan, runtime database
  migration, archive extraction, or TorBox operation was performed.


## 2026-12-23 Stage 14 title identity-symbol matching

Validation: GitHub Actions run #57, commit
a91d85b10e71c41778364ef688a54c50f5ef931c.

- Python 3.10, 3.11, 3.12, and 3.13 matrix: all passed.
- Full offline suite: 188 tests passed on each matrix version.
- `python -m compileall -q auto_torrent.py modules tests`: passed on all
  four versions.
- Regression coverage proves that `Jujutsu Kaisen ≡ c01` is rejected for the
  base title, accepted for the symbol-qualified title, and that
  `Gintama°` cannot be confused with `Gintama`. Ordinary chapter-marked
  base titles remain accepted.
- `title_filter_version` advanced from 3 to 4.
- No live provider, production Discovery scan, runtime database migration,
  archive extraction, or TorBox operation was performed.


## 2026-12-23 Stage 13 offline catalogue audit

- Inspected the current `lists/manga/list.md` blob
  (`12bb793754ad0effc7a2d165a37bbdc563b07d86`) and the repository identity normalizer.
- Counted 782 non-comment records, 781 normalized canonical keys, zero exact
  duplicate raw rows, one duplicate canonical group, six cross-record alias
  collision groups, 27 rows with redundant same-row aliases,
  and 36 rows with edition/release-style markers.
- Detailed findings and affected source lines are in
  `context/CATALOGUE_IDENTITY_AUDIT.md`.
- This was a source-inventory audit, not an application test run. No test suite
  result is claimed. No source list edit, live provider/indexer request,
  production scan, archive extraction, runtime database operation, or TorBox
  action occurred.


## 2026-12-23 Stage 12 identity and duplicate-hash safeguards

Validation: GitHub Actions run #52, commit
3aceeb21ff933f6eb7acf1c599a5ce8dfc6eda8d.

- Python 3.10, 3.11, 3.12, and 3.13 matrix: all passed.
- Full offline suite: 188 tests passed on each matrix version.
- python -m compileall -q auto_torrent.py modules tests: passed on each
  matrix version.
- Regression tests cover all six alias collision keys in the 782-record
  source list; the 20th/21st Century Boys collision; zero-safe-alias Discovery
  behavior; duplicate info-hashes across source records; conflicting coverage
  claims for same-hash title variants; and the Chainsaw Man unmarked range.
- No live provider request, production Discovery scan, runtime database
  migration, archive extraction, or TorBox operation was performed.

## 2026-12-23 Stage 12 identity and duplicate-hash safeguards

Validation status: pending GitHub Actions run #49
https://github.com/YeaCosecInverse1/Auto-Torrent/actions/runs/51271120749

- Added regression tests for all six collision keys in the 782-record source
  list, specifically ensuring 21st Century Boys is not searched via the
  colliding key while 20th Century Boys remains searchable.
- Added a Discovery workflow test proving a record with no safe aliases causes
  no AniList or indexer query.
- Added a cross-record info-hash collision test and a Chainsaw Man parser test
  proving an unmarked trailing numeric range is not assumed to be chapters.
- The first CI attempts (#46–48) failed in test compilation due to malformed
  multiline fixture syntax. The source fixtures were corrected before run #49.
- Results are not yet known. Do not count the tests as passed until run #49
  completes on Python 3.10–3.13.

## 2026-12-23 Stage 11 planner hash deduplication

Validation: GitHub Actions run #44, commit
124e6562eba7c5f48bae64a9ec4ee40a2f954f82.

- Python 3.10, 3.11, 3.12, and 3.13 matrix: all passed.
- Full offline suite: 183 tests passed on each matrix version.
- python -m compileall -q auto_torrent.py modules tests: passed on each
  matrix version.
- Regression tests prove that duplicate provider rows sharing an info-hash
  cannot be selected twice or inflate coverage, and that a title-only claim
  cannot override a hash-verified file-tree record for the same torrent.
- coverage.csv exports duplicate_hash_records_collapsed.
- ranking_version=4 invalidates stale saved plans.
- No live provider request, production Discovery scan, runtime database
  migration, archive extraction, or TorBox operation was performed.


Last updated: 2026-12-23

## 2026-12-23 Stage 10 verified versus unverified coverage evidence

Validation: GitHub Actions run #39, commit
0df8e0687e04c4bc76238c20a85ac8f04fcbf14a.

- Python 3.10, 3.11, 3.12, and 3.13 matrix: all passed.
- Full offline suite: 181 tests passed on each matrix version.
- python -m compileall -q auto_torrent.py modules tests: passed on each
  matrix version.
- Regression tests verify that unmatched nekoBT file trees remain unverified
  for anime coverage, do not count as strong evidence, survive cache reuse
  without gaining trust, and that hash-verified cached anime trees remain
  strong. Old checkpoints with coverage evidence version 1 are invalidated.
- Coverage CSV exposes unverified_file_list_count.
- No live provider request, production Discovery scan, runtime database
  migration, archive extraction, or TorBox action was performed.


Validation: GitHub Actions run #30, commit
`c37c500aa9859f9f553e5b80420b023d18bf4a8b`.

- Python 3.10, 3.11, 3.12, and 3.13 matrix: all passed.
- Full offline suite: 178 tests passed on each matrix version.
- `python -m compileall -q auto_torrent.py modules tests`: passed on each
  matrix version.
- Regression tests verify that nekoBT manga file lists with missing or
  mismatched hashes cannot satisfy archive attestation, while an exact
  matching hash can. An old manga checkpoint using archive-filter version 1
  is backed up and rescanned under version 2.
- No live provider request, production Discovery scan, runtime database
  migration, archive extraction, or TorBox action was performed.


Validation: GitHub Actions run #27, commit
`edfcc5e5d21115cdc7e379e329ba53070599b845`.

- Python 3.10, 3.11, 3.12, and 3.13 matrix: all passed.
- Full offline suite: 177 tests passed on each matrix version.
- `python -m compileall -q auto_torrent.py modules tests`: passed on each
  matrix version.
- New regression tests verify that nekoBT manga file lists with missing or
  mismatched hashes cannot satisfy archive attestation, while an exact matching
  hash can be cached as verified. CSV exports expose the hash-attestation
  state.
- No live provider request, production Discovery scan, runtime database
  migration, archive extraction, or TorBox action was performed.


## 2026-12-23 Stage 8 file-composition report integration

Validation: GitHub Actions run #18, commit
`c62ee62b6e25cf1569c94a55b1fd7fd5419f173f`.

- Python 3.10, 3.11, 3.12, and 3.13 matrix: all passed.
- Full offline suite: 175 tests passed on each matrix version.
- `python -m compileall -q auto_torrent.py modules tests`: passed on each
  matrix version.
- Regression coverage verifies file-composition fields in candidate,
  selected-plan, and manifest CSV exports, plus the mixed-content manual-review
  flag. Summary tests cover the precise unsupported-format field and retained
  compatibility alias.
- No live provider request, production Discovery scan, runtime database
  migration, archive extraction, or TorBox action was performed.

## 2026-12-23 Stages 6–7 torrent file-tree safety and composition

- Added strict bencoded torrent file-tree validation: no silent truncation,
  malformed entry skipping, unsafe path segments, or invalid file limits.
- Added file composition metrics and mixed-content detection to summaries.
- Regression tests run as part of the 175-test suite above. No archive contents
  were extracted or executed.


## 2026-12-23 Stage 5 anime/manga release parsers

Validation:

```text
python3 -m unittest tests.test_intelligence -q
Ran 64 tests ... OK
python3 -m unittest discover -s tests -q
Ran 171 tests ... OK
python3 -m compileall -q modules tests auto_torrent.py
git diff --check
```

Offline fixtures cover Unicode-aware tokenization and offsets, release groups,
explicit anime seasons/cours/episode ranges, specials and batch labels, source
and quality tags, language/audio/subtitle markers, revisions and CRCs, manga
volume/chapter ranges, special chapter labels, editions, raw/scanlation and
archive-format claims, and ambiguous bare numbers. Existing
`coverage_from_text()` regression cases pass with the parser-backed
implementation. A local common-secret-pattern scan found no matches in the 10
changed/new files. Dedicated secret-scanning and coordinated validation tools
were unavailable. All provider, search and TorBox test paths used offline
fixtures/mocks; no live provider request, Discovery scan, runtime DB migration,
or TorBox action was performed.

## 2026-12-23 Stage 4 progress and adaptation claims

Validation:

```text
python3 -m unittest discover -s tests -q
Ran 160 tests ... OK
python3 -m compileall -q modules tests auto_torrent.py
git diff --check
```

New offline tests cover source-separated publication/local counts, conflicting
provider claims, zero versus explicit unknown values, missing mapping
semantics, mapping range validation, human review without evidence mutation,
malformed stored claims, and the additive schema-6-to-7 migration. All provider
and database fixtures are local; no AniList/Wikidata request, runtime DB
migration, Discovery scan, or TorBox action was performed. Dedicated
secret-scanning and coordinated validation tools were unavailable.

## 2026-12-23 Stage 3 sourced relationship graph

Validation:

```text
python3 -m unittest discover -s tests -q
Ran 152 tests ... OK
python3 -m compileall -q modules tests auto_torrent.py
git diff --check
```

New graph tests cover the schema-5-to-6 projection, normalized edge direction
with source property retention, cycle termination, ambiguous provider-ID
matches, review/rejection behavior, and depth/node/edge limits. An initial
migration test failed because its simulated legacy database retained the new
backfill marker; the fixture was corrected to represent a true schema-5
database. The final full suite was rerun after the candidate-evidence
aggregation and depth-boundary truncation fixes and passed. Tests use temporary
SQLite databases and mock evidence. Compilation, `git diff --check`, and a
local common-secret-pattern scan of changed files passed. Dedicated
secret-scanning and coordinated validation tools were unavailable. No live
provider request, runtime DB migration, Discovery scan, or TorBox action was
performed.

## 2026-12-23 Stage 2 provider evidence

Validation:

```text
python3 -m unittest discover -s tests -q
Ran 148 tests ... OK
python3 -m compileall -q modules tests auto_torrent.py
git diff --check
```

The added offline tests cover provider policy/value validation, bounded
Wikidata pagination and QID lookup, malformed responses, sourced candidate and
fact claims, persisted no-match/error outcomes, idempotent writes, and
preservation of prior/conflicting claims. Integration tests use mocked provider
responses and temporary SQLite files. An initial assertion depended on row
ordering for equal timestamps; it was corrected to assert the outcome set, and
the full suite then passed. No live provider request, runtime DB migration,
Discovery scan, or TorBox action was performed.

## 2026-12-23 Stage 1 canonical identity and aliases

Validation:

```text
python3 -m unittest discover -s tests -q
Ran 138 tests ... OK
python3 -m compileall -q modules tests auto_torrent.py
git diff --check
```

The suite covers independent parsing of all 782 source rows, deterministic
record IDs, duplicate/ambiguous aliases, additive SQLite persistence and
idempotent sync, preservation of inactive records, record-ID scan state, and
versioned Wikidata title-knowledge state. The catalogue persistence test uses
a temporary database. No live provider request, external Discovery scan,
runtime catalogue/database mutation, or TorBox action was performed.
`CATALOGUE_AUDIT.csv` was normalized to LF line endings; its 782 record rows
retain source order and IDs.

## 2026-12-23 Stage 0 knowledge-intelligence audit

Read-only audit commands:

```text
git status --short --branch
git log -5 --format='%h %cs %s'
git rev-parse HEAD
git ls-remote origin refs/heads/main
sha256sum lists/manga/list.md
```

Observed `main` and `origin/main` both at
`26f5b1aa14fa5b68a9b9a042a6774429bb1d46fc`; the checkout is shallow. Catalogue
fingerprint:
`b49527b96bd4474b73021c3a8768f18d36071b9046c00ea154613e05eb2bfbe0`.
The generated inventory contains 782 data rows plus its header. Independent
normalization counted 781 canonical values, to be reconciled with the
application parser and existing 780-entry handoff statement.

No application tests were rerun because no application code changed. No
network provider/API request, Discovery scan, TorBox action, or runtime-state
inspection was performed.

## 2026-12-23 audit remediation

Validation:

```text
python -m unittest discover -s tests -q
Ran 130 tests ... OK
python -m compileall -q modules tests auto_torrent.py
git diff --check
```

Added regression coverage for ambiguous title-prefix mismatches, malformed
submission journals, timeout/unknown-outcome retry blocking, and removal of
tracker passkeys from new and pre-existing response-cache magnets. TorBox
submission tests use fake clients. Removed root archives from the current
branch without inspecting contents; Git history was not rewritten. No live
TorBox action or Discovery scan was performed.

## 2026-12-23 Lazy Mode title-identity review gate

Validation:

```text
python3 -m unittest discover -s tests
Ran 126 tests ... OK
python3 -m compileall -q modules tests auto_torrent.py
git diff --check
```

Lazy Mode no longer converts every selected-plan row to approved automatically.
It now asks for an individual title/release identity confirmation (default no),
persists only confirmed rows to a separate fingerprinted plan, and submits that
plan only after its existing dry-run and final live confirmation. The original
Discovery selected plan is unchanged. The submission-plan materializer accepts
an explicit source plan path. Regression tests cover rejecting an unrelated
title, preserving the original plan, selecting a reviewed subset, stopping
when no row is approved, and using the custom plan in manifest materialization.
All TorBox interactions in the suite use fake clients; no live account action
or Discovery scan was performed.

## 2026-12-22 title knowledge collection workflow

Validation:

```text
python3 -m unittest discover -s tests -q
Ran 124 tests ... OK
python3 -m py_compile auto_torrent.py modules/*.py tests/*.py
./start.sh title-knowledge --help
git diff --check
```

Added a resumable title knowledge command using exact case-insensitive
Wikidata label/alias matches in batches of at most 20 titles, default 10, with
a six-second default delay. It writes CC0 source QIDs, candidate descriptions,
related structured facts, query timestamps, and no-match records; candidates
are always marked unverified. Tests mock Wikidata responses and cover parsing,
facts, empty matches, resume, and changed-list safety. A direct single-title
endpoint probe failed DNS resolution (`query.wikidata.org`), so no external
facts were retrieved and the 780-title reference was not created. No production
Discovery scan or TorBox action was run.

## 2026-12-22 evidence-bound Discovery update

Validation:

```text
python3 -m unittest discover -s tests -q
Ran 119 tests ... OK
python3 -m py_compile auto_torrent.py modules/*.py tests/*.py
./start.sh help
git diff --check
```

Added explicit AniList lifecycle notes for confident title matches, kept
suggested matches from making status claims, and improved manga coverage parsing
for `d`-prefixed four-digit chapters while excluding special `x`/`y`/`z`
suffixes and fractional chapters from regular sequential coverage. Bumped
`ranking_version` to 3 so saved results are reprocessed. Added
`INTELLIGENCE_KNOWLEDGE.md` with source links and evidence limits. Manual
common-secret-pattern scan found no matches. No live TorBox operation or
external Discovery scan was run.

## 2026-12-22 Lazy Mode

Validation:

```text
python3 -m unittest discover -s tests -q
Ran 115 tests ... OK
python3 -m py_compile auto_torrent.py modules/*.py tests/*.py
./start.sh help
git diff --check
```

The menu 1 workflow now runs Discovery/ranking itself, enables configured
supplementary sources by default, includes unknown-language suggestions for
review, materializes eligible selected-plan rows as approved, and submits within
the configured uncached-per-cooldown limit. It uses the Discovery-specific
manifest/progress/cache paths in the Queue Supervisor, applies tags concurrently,
and reports incomplete waves as nonzero. Tests verify the dashboard flow,
source/language options, rate/cooldown settings, cached-first order, sequential
uncached requests, tag concurrency/persistence, incomplete-wave reporting, and
queue scope paths. Submission checks use fake TorBox clients; no live TorBox
request or external discovery scan was made.

## 2026-12-22 security and logic review fixes

Validation:

```text
python3 -m unittest discover -s tests -q
Ran 107 tests ... OK
python3 -m py_compile auto_torrent.py modules/*.py tests/*.py
git diff --check
```

The review fixes constrain dynamic torrent URLs and redirects to public
HTTP(S), verify raw torrent info-dictionary hashes before accepting file lists, bind TorBox
file-list responses to exact requested hashes, require a hash-verification
marker for archive evidence, and exclude
unapproved manifest rows from managed queue scope. English-likely Discovery
submission is available only through explicit `--allow-english-likely`, while
retaining its unverified label and remaining ineligible for automatic tagging.
Candidate and selected-plan CSVs now include score evidence, with verified
CBZ/CBR packaging contributing to ranking. Old ranking checkpoints are
invalidated.

Added regression coverage for private-host rejection, info-hash mismatch,
legacy cache rejection, queue approval scope, explicit English-likely override,
score evidence, and the dynamic plan fingerprint assertion.

No live TorBox mutation, credentials inspection, or network discovery scan was
performed. See `SECURITY-REVIEW.md` for the detailed findings and residual
DNS-rebinding limitation.

## Automated tests

Latest complete suite:

```text
74 tests passed
```

Validation also included:

```text
python3 -m py_compile auto_torrent.py modules/bencode.py modules/intelligence.py modules/manga.py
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

At that point, the full test suite passed **68 tests**; the current result is
74 after adding manga archive-format enforcement tests (see below).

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

The production list had 782 non-comment rows, parsed as 780 unique entries.
To honor the prior 20–25-title limit, only the first 25 were scanned, using an
isolated output path:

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
- No other production-list entries were included in this prefix test. A later,
  separate test used the committed random 50-title sample documented below.

### Reusable 50-title manga test list

`lists/manga/test-list.md` contains 50 unique title/alias groups sampled from
the 780 unique parsed entries in `lists/manga/list.md`, using seed `20261205`.
Reuse this input for upcoming manga tests unless a different sample is
explicitly requested.

The first isolated refresh scan completed in 936.7 seconds and produced 1,053
candidates and four review-only rows. Review found unrelated `Stalker` results
admitted through an AniList synonym for a one-word title.

The single-word alias ambiguity was fixed in commit `9e7003b`; the title-filter
checkpoint version was bumped, regression tests were added, and the full suite
passed with 68 tests. The first-run output was preserved at:

```text
/tmp/opencode/discovery-manga-test-list-before-alias-fix-20261205-095712-ae1895
```

The same test list was rerun with the updated filter:

```text
./start.sh discover manga lists/manga/test-list.md --refresh --output-dir /tmp/opencode/discovery-manga-test-list-20261205
```

Observed:

- 50/50 completed in 863.0 seconds; title-filter version 2.
- 925 candidates; four selected rows, all `approved=review`.
- `Stalker` had zero candidates; 31 ambiguous candidates were rejected before
  inspection/planning.
- Six AniList source-health rows recorded HTTP 404 errors; Discovery continued.
- The isolated run skipped shared catalogue sync; nothing was submitted to
  TorBox.
- Final output: `/tmp/opencode/discovery-manga-test-list-20261205`.
- This scan predates the comic-archive filter described below; do not treat its
  selected rows as compliant with the new packaging preference.

### Manga comic-archive format preference

The user's request for normal `.cbr` / `.cbz` comic archives (interpreting
`.cdz` as `.cbz`) is implemented in commit `43835db` for both Discovery plans
and legacy manga export:

- require an inspected torrent file list with direct `.cbr` or `.cbz` files;
- reject `.zip`, `.rar`, `.7z`, PDF, mixed unsupported formats, and uninspected
  or unknown packaging;
- never open or extract torrent contents;
- bump the manga scan-option version so a resume cannot reuse pre-policy
  manga plans.

The 74-test suite passed, including policy, Discovery workflow, and legacy
export tests. `py_compile` and `git diff --check` passed. At that point this
was local mocked and unit testing only; the fresh bounded network validation
below was subsequently completed. The default per-title inspection limit is 5;
raise `--max-inspect` if more candidates need file-list verification.

### Fail-closed archive evidence at TorBox boundaries

Commit `c7ac19a` adds checks at submission and Tag Sync boundaries:

- CSV archive fields alone are insufficient; the inspected local cached file
  tree must confirm direct `.cbr`/`.cbz` packaging for the same info-hash.
- Submission magnets must resolve to the same info-hash.
- Missing, forged, or mismatched archive evidence is rejected.
- Regression coverage includes legacy export, Discovery materialization,
  submission, queue eligibility, and explicit/automatic Tag Sync.

Validation: `python3 -m unittest discover -s tests -q` passed 86 tests;
`python3 -m py_compile auto_torrent.py modules/*.py tests/*.py` and
`git diff --check` passed. Commit `c7ac19a` was pushed to `origin/main`.

### Fresh bounded post-policy manga scan

Command:

```text
python3 auto_torrent.py discover manga lists/manga/test-list.md --refresh \
  --output-dir /tmp/opencode/discovery-manga-test-list-archive-20261205-rerun
```

Observed:

- 50/50 titles completed in 726.2 seconds; 925 candidates were recorded.
- The plan contains two `One Piece` rows; both are `approved=review` /
  `english_likely`, and both have cache-backed direct `.cbz` file-tree evidence.
- The underlying trees contain one CBZ for volume 106 and four CBZs for
  volumes 102–105. No nested bundle or unsupported archive was selected.
- Cache-backed Tag Sync selection admitted zero hashes.
- `Stalker` produced no candidates; 31 ambiguous candidates were rejected
  before inspection/planning.
- AniList recorded six HTTP 404 errors. Nyaa, Tokyo Toshokan, Sukebei, and both
  configured Prowlarr indexers completed all 50 title checks.
- The isolated run skipped shared catalogue sync. Nothing was submitted to
  TorBox and no TorBox state was mutated.

A preceding attempt stopped at 5/50 when the 120-second harness timeout was
reached; it left only isolated partial output at
`/tmp/opencode/discovery-manga-test-list-archive-20261205-105621`.

### Read-only operational checks

- `python3 auto_torrent.py doctor --media manga`: Nyaa RSS and Prowlarr
  reachable; TorBox authentication passed (plan `1`).
- `python3 auto_torrent.py status --media manga`: 779 fetched series, 603
  submitted/in-account, 609 approved, 153 awaiting review, and 1,056 torrent
  cache entries.
- `python3 auto_torrent.py manga submit --dry-run --mode cached-only --no-manage-queue`:
  zero eligible rows. The shared Discovery plan is empty; the existing
  762-row legacy manifest has no archive attestation and is blocked by the new
  fail-closed boundary.
- No production-list scan, TorBox submission, tag change, queue control, or
  deletion was performed.

### Legacy manifest archive audit

Command:

```text
python3 auto_torrent.py manga archive-audit
```

This command compares the legacy manifest with the locally cached inspected
file trees; it makes no TorBox API calls and is read-only unless `--apply` is
provided. The production run reported:

- 762 manifest rows; 609 approved rows.
- 596 rows total with direct `.cbr`/`.cbz` evidence, 64 unsupported-package
  rows, one row with no direct comic archive, and 101 rows with missing/invalid
  file-tree cache.
- Among approved rows: 520 archive-policy passes across 516 unique hashes,
  40 unsupported-package rows, and 49 missing/invalid trees.
- Zero magnet/info-hash mismatches; 762 rows would receive attestation fields.
- The manifest SHA-256 matched before and after the dry-run, confirming no
  production runtime write.

Added explicit `--apply` support for future operator-approved local
attestation. It preserves every approval/review value and unrelated CSV
columns, writes a separate non-overwriting backup, refuses concurrent edits,
and only attests from the local cache. `--apply` was tested against temporary
fixtures only and was not run on the production manifest.

Full suite after this addition: 90 tests passed. `py_compile` and
`git diff --check` passed. Commit `b8264cf` was pushed to `origin/main`.

### AniList query-attempt telemetry

Review of the fresh manga scan showed six AniList HTTP 404 errors and
`queries=0` in those source-health rows. AniList had been incrementing the
query count only after a successful response. Commit `d2ba2c6` moves the
increment before the request and tracks successful requests separately, so
all-failed entries remain `error` and partial success remains `partial_error`.
Two regression tests cover those cases.

`python3 -m unittest discover -s tests -q`: 92 tests passed.
`python3 -m py_compile auto_torrent.py modules/*.py tests/*.py` and
`git diff --check` passed. No live scan was rerun after this telemetry change;
the source-health telemetry fix was pushed in commit `d2ba2c6`.

A subsequent bounded one-query probe for `Aoi Bungaku` returned HTTP 404 with
AniList's GraphQL error `Not Found.` and `data.Media=null`. This is a normal
metadata no-match. The scan's original response bodies were not retained, so
the six old 404 rows cannot all be classified retrospectively. Commit
`e4fcca9` now allows AniList's 404 body through the bounded HTTP reader and
treats only that exact GraphQL response as no-match; unexpected/malformed
responses remain errors and other sources still treat HTTP 404 as an error.
Tests cover expected and unexpected AniList 404s and confirm other sources'
behavior is unchanged. The targeted live probe returned `media_found=False`;
the 50-title scan was not repeated.

Full suite after this change: 95 tests passed; `py_compile` and
`git diff --check` passed. Commit `e4fcca9` was pushed to `origin/main`.

### Fresh bounded scan after AniList handling fix

Command:

```text
python3 auto_torrent.py discover manga lists/manga/test-list.md --refresh \
  --output-dir /tmp/opencode/discovery-manga-test-list-anilist-no-match-20261205
```

Observed:

- 50/50 titles completed in 1025.3 seconds; `candidates.csv` has 909 rows.
- The selected plan has the same two One Piece info-hashes as the prior
  archive-verified scan. Both remain `english_likely`, `approved=review`, and
  cache-backed direct `.cbz`; Tag Sync therefore still admits zero hashes.
- AniList source health: 44 `ok`, 6 `no_match`, 63 query attempts, zero errors.
  This validates both the specific no-match handling and corrected attempt
  counts.
- Prowlarr:Nyaa.si had 49 successful rows and one `partial_error` for A Town
  Where You Live, with two timeout errors. Its other Prowlarr indexer and
  native Nyaa, Tokyo Toshokan, and Sukebei completed their checks.
- `Stalker` again had no candidates; 31 ambiguous results were rejected.
- Isolated output skipped shared catalogue sync. Nothing was submitted to
  TorBox and no TorBox state was mutated. The full production list was
  unscanned at that point; its later run is recorded below.

The Prowlarr timeout caused that title's step to take 266.2 seconds, but did
not change its plan because other sources returned candidates. This is one
observed partial failure, not yet evidence of a persistent outage.

### Operator-directed legacy manifest re-attestation

Command:

```text
python3 auto_torrent.py manga archive-audit --apply
```

Observed: archive fields were updated on the 762-row production manifest and a
backup was created at
`database/manga/manifest.csv.pre-archive-attestation.bak`. A comparison against
the backup confirmed all pre-existing column values, including `approved` and
`review_reason`, were preserved.

- 520 approved rows / 516 unique hashes pass direct comic archive policy.
- 40 approved rows have unsupported archive trees; 49 have missing/invalid
  cached trees; no magnet/hash mismatches.
- A subsequent read-only audit reported `rows_to_update=0`.
- Cached-only submission dry-run reports zero eligible rows because all 516
  compliant hashes are in the completion journal. The shared Discovery plan
  is empty, so Tag Sync eligibility remains zero.
- No TorBox API calls or mutations occurred.

### Full production-list scan — completed (title-filter v2 snapshot)

Started at the user's direction:

```text
python3 auto_torrent.py discover manga lists/manga/list.md --refresh \
  --output-dir /tmp/opencode/discovery-manga-production-full-archive-anilist-20261205
```

Output is isolated; the scan does not sync the shared catalogue or submit to
TorBox.

Observed:

- 780/780 entries completed in 11,290.51 seconds; 13,204 unique candidate rows;
  7 selected releases; report coverage summary 43/15,357 units.
- AniList: 693 `ok`, 87 `no_match`, 931 queries, zero errors.
- Nyaa: 779 `ok`, one `partial_error` TLS handshake timeout for The Shadow Over
  Innsmouth.
- Prowlarr:Nyaa.si: 712 `ok`, 68 `error` rows with 146 HTTP 400 query failures.
  One additional `KeyError: cache_hits` was recorded for Devilman Crybaby.
- Prowlarr:Sukebei, native Sukebei, and Tokyo Toshokan each completed 780/780.
- All seven selected manifest rows were `approved=review` and
  `english_likely`. Their `.cbr`/`.cbz` file trees match the cached inspection
  evidence under `cache/intelligence-torrent-files`; Tag Sync eligibility was
  zero.
- One selected row for *Real* was an unrelated adult release matched because
  “real” appeared as an ordinary word. The scan used title-filter v2, so its
  selected plan is stale after the fix below and must not be promoted.
- Isolated output skipped shared catalogue sync. No TorBox calls/mutations.

### Regressions found and fixed after the full scan

- Commit `e234f67` requires a one-word title match to occur near the release
  title's prefix, preventing the observed *Real* false positive. Added a
  positive `Real` release-name test and a negative test for the unrelated
  incidental-word match.
- The same commit fixes Prowlarr source-health aggregation: the first error
  path now preserves `cache_hits`, and a later successful query is classified
  as `partial_error` instead of generating a secondary `KeyError`. Added a
  workflow regression test.
- Commit `3deec44` advances `title_filter_version` to 3, preventing an old
  version-2 checkpoint from being silently reused.
- Full suite after code changes: 97 tests passed. `py_compile` and
  `git diff --check` passed.
- The old scan output is retained for audit; do not use its selected plan as
  current.
- A corrected v3 run was started in isolated output, then interrupted at the
  operator's request to stop full-list scans and use 25–50-title batches:

  ```text
  python3 auto_torrent.py discover manga lists/manga/list.md --refresh \
    --output-dir /tmp/opencode/discovery-manga-production-full-titlefilter-v3-20261205
  ```

  Log:
  `/tmp/opencode/discovery-manga-production-full-titlefilter-v3-20261205.log`.
  Checkpoint confirms `status=interrupted`, 30/780 completed, current title
  `Akira`, detail `Stopped by user; resumable checkpoint preserved`. No process
  remains active and no completed report was generated. The output is isolated;
  it did not sync shared catalogue state or contact TorBox. Do not resume it.
  `--refresh` cleared cached HTTP responses only; verified torrent file trees
  remain cached.

### Zero-context handoff bootstrap

Added root `AGENTS.md` requiring fresh agents to read context state, check Git
and runtime files, avoid duplicate scans and unapproved TorBox mutations, and
commit/push handoff updates. Expanded `AI_HANDOFF.md` with full-scan results,
current code-version caveat, archive-cache path, and exact continuation rules.
Documentation-only update; `git diff --check` passed.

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

## 2026-12-23 — Stage 6 torrent file-tree parser hardening

- Added tests for rejection of file-tree truncation beyond `max_files`,
  acceptance of a valid bounded multi-file tree, rejection of unsafe/malformed
  path segments, and rejection of non-positive/non-integer limits.
- The implementation and tests were committed to `main`.
- Test execution: pending GitHub Actions. No local test run is claimed.
- No torrent downloads, archive extraction, runtime database/cache writes,
  Discovery scans, or TorBox operations were performed.

