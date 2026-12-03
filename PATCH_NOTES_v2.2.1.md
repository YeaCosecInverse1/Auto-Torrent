# Auto-Torrent v2.2.1 — Dashboard correction

- Corrected the dashboard's stale `v1.1` banner.
- Added acquisition-catalogue counts to the dashboard header.
- Added menu options 10–13 for discovery, catalogue status/export, tag reconciliation, and selected-plan submission.
- Tag reconciliation and selected-plan submission both preview first; a separate confirmation is required before live TorBox changes.
- Existing menu options 1–9 remain available.
- Added `install_into_existing.sh`, which backs up and replaces application code only. It preserves `auth/`, `database/`, `lists/`, and `cache/`.

Validation: Python syntax check and the existing offline unittest suite (29 tests) passed. No live TorBox or Google Drive operations were run.
