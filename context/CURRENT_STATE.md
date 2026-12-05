# Current State

Last updated: 2026-12-05

## Source state

- Branch: `main`
- Latest commit: `7d82ebb`
- Remote is pushed and working tree was clean at the last check.
- Latest full automated test result: 62 passed.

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
- Current anime discovery output contains 5 selected review candidates.
- AnimeTosho had DNS failures.
- No TorBox submission was performed from the anime plan.

### TorBox

- Doctor passed authentication and reported plan `1`.
- Live submit test found zero eligible manga rows.
- Live queue test found no active managed downloads.
- No known TorBox mutation occurred during validation.

## Current recommended stopping point

Do not perform more live mutation now. First inspect the anime plan and
AnimeTosho DNS, then decide whether to implement isolated discovery output and
stricter query relevance before any full production scan.
