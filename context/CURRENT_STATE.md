# Current State

Last updated: 2026-12-05

## Source state

- Branch: `main`
- Latest validated code commit: `43835db`
- Remote is pushed and working tree was clean at the last check.
- Latest full automated test result: 74 passed.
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
- The sample scan completed 50/50 in 863.0 seconds using title-filter version 2.
  It produced 925 candidates and four review-only plan rows. A preceding
  version-1 run exposed ambiguous `Stalker` matches; these were rejected after
  the single-word alias fix. Final isolated output:
  `/tmp/opencode/discovery-manga-test-list-20261205`
- The previous sample-run output is preserved at
  `/tmp/opencode/discovery-manga-test-list-before-alias-fix-20261205-095712-ae1895`.
- Neither run changed canonical manga reports/catalogue or submitted anything
  to TorBox.
- Those sample outputs predate the manga archive-format rule and are stale for
  packaging review. The new rule requires an inspected direct `.cbr`/`.cbz`
  file list; `.zip`, `.rar`, `.7z`, PDFs, and unverified packaging are excluded
  in both Discovery and legacy manga export.
- Unit/workflow tests passed (74 total). No live scan was rerun after the
  archive-policy change; regenerate using the committed 50-title test list and
  an isolated output directory before reviewing a compliant plan.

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

- Doctor passed authentication and reported plan `1`.
- Live submit test found zero eligible manga rows.
- Live queue test found no active managed downloads.
- No known TorBox mutation occurred during validation.

## Current recommended stopping point

Do not perform live mutation. Do not rely on the old four-row isolated sample
plan for packaging review. Use `lists/manga/test-list.md` and an isolated output
directory for the next scan; the 50-title sample does not authorize a full
780-title production scan or TorBox action.
