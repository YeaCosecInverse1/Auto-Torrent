# Current State

Last updated: 2026-12-05

## Source state

- Branch: `main`
- Latest validated code commit: `7c458ef`
- Remote is pushed and working tree was clean at the last check.
- Latest full automated test result: 66 passed.
- The title-relevance filter is committed and pushed; bounded live validation
  completed after the change.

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

Do not perform live mutation. The title/alias gate has passed a bounded
read-only anime scan. The new anime outputs are current and completed; do not
start another scan unless the entire affected output directory is backed up
first. Keep all five plan rows in review status until manually reviewed.
