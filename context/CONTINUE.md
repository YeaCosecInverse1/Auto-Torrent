# Continuation Checklist for the Next AI Agent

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

1. Check AnimeTosho DNS:
   ```bash
   getent hosts feed.animetosho.org
   ```
2. Inspect the anime plan and report:
   ```bash
   head -n 10 database/discovery/anime/selected_plan.csv
   grep -n -i 'animetosho\|warning\|filtered' database/discovery/anime/REPORT.md
   ```
3. Do not submit anime output through the manga submitter.
4. Keep manga Tag Sync disabled until a non-empty reviewed manga plan exists.
5. If testing again, isolate the output directory or make a complete backup first.

## If modifying code

- Add or update tests.
- Run:
  ```bash
  python3 -m unittest discover -s tests
  python3 -m py_compile auto_torrent.py modules/intelligence.py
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
