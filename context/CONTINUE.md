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

1. AnimeTosho DNS was checked and still failed to resolve at the last check:
   ```bash
   getent hosts feed.animetosho.org
   ```
2. The current anime plan/report were inspected; all five plan rows are
   `approved=review`. Do not submit them.
3. If validating the new title/alias gate, first back up the entire target
   discovery directory because a scan overwrites its reports and plan:
   ```bash
   cp -a database/discovery/anime /tmp/opencode/anime-discovery-before-relevance-test
   ```
   Check that the backup destination does not already exist before copying.
   No fresh scan has been run with the new filter yet.
4. Do not submit anime output through the manga submitter.
5. Keep manga Tag Sync disabled until a non-empty reviewed manga plan exists.
6. Do not perform any live TorBox mutation without fresh explicit approval.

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
