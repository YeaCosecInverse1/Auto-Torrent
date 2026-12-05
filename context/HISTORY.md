# Chronological History

## 2026-12-05 — Dashboard discovery visibility

- Identified confusing warning about missing:
  `database/discovery/manga/selected_plan.csv`.
- Added discovery-plan readiness to the dashboard.
- Added Discovery Intelligence directly inside the TorBox Submitter menu.
- Live submission now offers to run Discovery when the manga plan is missing.
- Commit: `895d619`
  `feat(dashboard): expose discovery workflow from submitter`

## 2026-12-05 — Dashboard presentation

- Added responsive terminal-width detection and wrapping.
- Added structured Workflow, System, and Discovery & Catalogue sections.
- Added restrained ANSI colors, disabled for redirected output or `NO_COLOR`.
- Kept output ASCII-safe.
- Commit: `3294c1f`
  `feat(dashboard): add responsive terminal presentation`

## 2026-12-05 — Media filtering and explicit lists

- Added media-category enforcement for Nyaa and Tokyo Toshokan.
- Added Prowlarr manga/anime category restrictions.
- Added candidate filtering for audio/music, audiovisual, print, and conflicting
  categories.
- Added explicit discovery-list selection in the dashboard.
- Added filtered counts to source health data.
- Invalidated older discovery checkpoints using a media-filter version.
- Added regression tests and documentation.
- Commit: `b81828f`
  `fix(discovery): enforce media categories and explicit scan lists`

## 2026-12-05 — Production default list

- Changed normal manga defaults from `manga-clean.txt` to `list.md`.
- The runtime settings file is ignored but was updated locally.
- Smoke tests continue to use explicit temporary/cleaned lists.
- Commit: `ee7e714`
  `fix(config): make list.md the production manga default`

## 2026-12-05 — Tokyo and interruption fixes

- Corrected Tokyo Toshokan web-search parameter from `cat` to `type`.
- Preserved actual Tokyo category IDs.
- Fixed parsing of generic `category_0` rows whose real category is in
  `/?cat=<id>` links.
- Added graceful interruption status: `interrupted`, not stale `running`.
- Added regression coverage.
- Commit: `d546bac`
  `fix(discovery): correct Tokyo filtering and interruption state`

## 2026-12-05 — Tokyo category-link parser

- Confirmed with a bounded 5-title manga smoke test that Tokyo returns
  generic row classes with category links.
- Updated parser to use the link category.
- Five-title forced-refresh smoke test completed successfully.
- Commit: `7d82ebb`
  `fix(discovery): read Tokyo category from result links`

## Live validation sequence

- Doctor: Nyaa, Prowlarr, and TorBox passed.
- Live submitter: completed with zero eligible submissions.
- Live Queue Supervisor: completed with an empty queue and no mutations.
- Empty-plan live Tag Sync guard: refused to tag or untag anything.
- Manga smoke: 5/5 completed; no TorBox changes.
- Anime smoke: 5/5 completed; no TorBox changes.

## 2026-12-05 — Early title/alias relevance filtering

- Investigated unrelated anime candidates in the saved smoke-test pool.
- Added a conservative title/alias gate before nekoBT enrichment, file-tree
  inspection, and coverage planning. Confident AniList titles/synonyms are
  included, while exact-AniList-ID SeaDex references remain eligible.
- Added unique per-source rejection counts and preserved merged source
  attribution so those counts remain accurate.
- Bumped the scan option fingerprint so old checkpoints are not reused.
- Added regression coverage for alias/native-script matching, unrelated-title
  rejection, SeaDex preservation, inspection ordering, reports, and source
  attribution.
- Automated suite: 66 tests passed; no new network scan or TorBox action run.
- Commit: `7c458ef`
  `fix(discovery): reject unrelated title candidates early`

## 2026-12-05 — Bounded live relevance validation

- Backed up all 10 existing anime discovery files to:
  `/tmp/opencode/anime-discovery-before-relevance-test-20261205-085847-dee9b4`.
- Confirmed no Discovery process was running before starting.
- Ran:
  `./start.sh discover anime /tmp/opencode/anime-smoke-list.txt --refresh --no-sukebei`
- Result: 5/5 titles completed in 159.4 seconds; the title gate rejected 248
  unique unrelated candidates before inspection/planning, leaving 375 candidates.
- The plan still contains 5 entries, one per requested title; all manifest rows
  remain `approved=review`.
- AnimeTosho continued to fail DNS lookup; other sources completed.
- The command confirmed nothing was submitted to TorBox. No TorBox state was
  changed.

## 2026-12-05 — Isolated output and production-list prefix test

- Added `discover --output-dir` for isolated reports and resumable checkpoints.
  The standard `database/discovery/<media>/` path remains the default; isolated
  manga runs do not sync the shared catalogue.
- Added CLI and workflow tests for custom output paths and catalogue isolation.
- Full automated suite: 68 tests passed.
- `lists/manga/list.md` contains 782 unique entries. To respect the previous
  20–25-title run limit, generated a temporary list from the first 25 entries
  and ran:
  `./start.sh discover manga /tmp/opencode/manga-production-prefix25-2190370f.txt --refresh --output-dir /tmp/opencode/discovery-manga-production-prefix25-2190370f`
- Result: 25/25 completed in 275.7 seconds; 311 candidates across 20 titles;
  one review-only selected row (`7 Seeds`); five titles had no candidates.
  Three AniList metadata requests returned HTTP 404; other source searches
  continued.
- No TorBox action or shared catalogue update occurred.
- Remaining production-list entries were not scanned pending confirmation to
  exceed the earlier run limit.
