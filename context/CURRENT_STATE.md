# Current State

Last updated: 2026-12-05

## Source state

- Branch: `main`
- Latest validated code commit: `7c458ef`
- Remote is pushed and working tree was clean at the last check.
- Latest full automated test result: 66 passed.
- The title-relevance filter is committed and pushed; saved smoke outputs predate
  this code change.

## Runtime state

Runtime state is under ignored `database/` and is not represented by the
latest Git commit.

### Manga

- The production default setting is now `lists/manga/list.md`.
- A bounded smoke scan used `manga-clean.txt`.
- Current manga discovery output was generated from the 5-title smoke list.
- Current manga `selected_plan.csv` is empty.
- No discovery scan has been run since the title/alias relevance gate was added.
- Empty-plan Tag Sync refused all changes.
- The previous 377-title manga scan was interrupted around 23/377 and its state
  backups remain in `database/discovery/manga/`.

### Anime

- A bounded 5-title smoke scan completed successfully.
- Current anime discovery output contains 5 selected review candidates.
- AnimeTosho had DNS failures.
- Its saved candidate/report files predate the title/alias relevance gate.
- No TorBox submission was performed from the anime plan.

### TorBox

- Doctor passed authentication and reported plan `1`.
- Live submit test found zero eligible manga rows.
- Live queue test found no active managed downloads.
- No known TorBox mutation occurred during validation.

## Current recommended stopping point

Do not perform live mutation. The next useful validation is a bounded,
read-only scan with the new relevance filter, but only after backing up the
entire affected `database/discovery/<media>/` output directory. The saved
reports are not evidence for the new filter yet.
