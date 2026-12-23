# Continuation Checklist for the Next AI Agent

Stage 11 is now implemented and verified. Planner candidates sharing a normalized info-hash are collapsed to one record, preferring stronger evidence and never merging conflicting coverage claims. Coverage CSV exposes the duplicate count. ranking_version=4 invalidates old saved plans. CI run #44 passed 183 tests on Python 3.10–3.13. Next task: audit source-list to identity-catalogue to Discovery alias reconciliation offline. No production scan or TorBox action.
Last updated: 2026-12-23. Stages 6–10 are implemented and verified; CI run #39 passed 181 offline tests on Python 3.10–3.13. File-composition, hash-attestation, and unverified coverage evidence are exported in reports. Unverified provider file lists cannot count as strong coverage. Manga checkpoint filter version 2 and coverage evidence version 2 invalidate stale state. Next code task: audit title identity matching and coverage parsing with offline fixtures. Do not start a production scan or TorBox action.

## Before doing anything

```bash
cd /mnt/Storage/Server/Services/Auto-Torrent
cat context/AI_HANDOFF.md
cat context/CURRENT_STATE.md
cat context/HISTORY.md
cat context/TEST_RESULTS.md
cat context/KNOWN_ISSUES.md
git status --short --branch
```

Never start a second discovery scan until checking:

```bash
pgrep -af 'auto_torrent.py discover'
```

## Safe next actions

1. AnimeTosho DNS was checked and still failed to resolve at the last check:
   ```bash
   getent hosts feed.animetosho.org
   ```
2. The current anime plan/report were inspected; all five plan rows are
   `approved=review`. Do not submit them.
3. The new title/alias gate has already been tested with a bounded live scan.
   The previous output backup is
   `/tmp/opencode/anime-discovery-before-relevance-test-20261205-085847-dee9b4`.
   Do not start another scan without first preserving the current output too.
   Current anime output uses title-filter version 1 and has 5 review-only rows.
4. Do not submit anime output through the manga submitter.
5. Keep manga Tag Sync disabled until a non-empty reviewed manga plan exists.
6. Do not perform any live TorBox mutation without fresh explicit approval.
7. Reuse `lists/manga/test-list.md` (50 unique random titles, seed `20261205`)
   for upcoming manga testing. The latest isolated scan completed at
   `/tmp/opencode/discovery-manga-test-list-20261205`, but predates the archive
   filter; do not rely on its four rows for packaging review.
8. The first run is preserved at
   `/tmp/opencode/discovery-manga-test-list-before-alias-fix-20261205-095712-ae1895`.
   It exposed a single-word alias false positive corrected in commit `9e7003b`;
   the rerun had zero `Stalker` candidates and rejected 31 ambiguous results.
9. The production list has 782 non-comment rows / 780 unique parsed titles.
   Do not assume the 50-title test authorizes a full production-list scan.
10. For future smoke tests, use `--output-dir` so shared reports and catalogue
    state are not overwritten.
11. Manga plans now require inspected direct `.cbr`/`.cbz` files; `.zip`,
    `.rar`, `.7z`, PDFs, and unverified formats are excluded. This is covered
    by 74 local tests, but no fresh live scan has yet validated the rule. Use
    `--max-inspect` up to 25 if the default five inspected candidates leave
    packaging unverified.

## If modifying code

- Add or update tests.
- Run:
  ```bash
  python3 -m unittest discover -s tests
  python3 -m py_compile auto_torrent.py modules/bencode.py modules/intelligence.py modules/manga.py
  git diff --check
  ```
- Update `AI_HANDOFF.md`, `CURRENT_STATE.md`, `TEST_RESULTS.md`, and
  `KNOWN_ISSUES.md`.
- Add a dated entry to `HISTORY.md`.
- Use a detailed commit message.
- Push only after verifying the working tree and tests.

## If resuming the interrupted full manga scan

The prior full scan used `manga-clean.txt`, not the production `list.md`.
Inspect `database/discovery/manga/scan_state.backup-*.json` and the current
`scan_progress.json` first. Do not blindly resume or overwrite the current
smoke outputs.
