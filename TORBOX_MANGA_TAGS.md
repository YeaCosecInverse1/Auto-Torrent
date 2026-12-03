# TorBox manga tags — operator guide

## Goal

Use the current `database/discovery/manga/selected_plan.csv` as the authority for which torrent account items keep the `manga` tag. Selected torrent hashes get the tag. Non-selected torrents lose only this tag when stale-tag cleanup is enabled. No torrents are deleted.

## Existing account items (including cached/completed)

Preview first:

```bash
python3 auto_torrent.py manga tag-sync database/discovery/manga/selected_plan.csv --remove-stale-manga-tag
```

Read the CSV files in `database/manga/tag_sync/`:

- `torbox_manga_keep.csv` — selected hashes already in the account.
- `torbox_not_in_current_selection.csv` — account items outside the current selection.
- `torbox_selected_missing_from_account.csv` — selected hashes not yet added to the account.
- `torbox_manga_tag_audit.csv` — all account items, actions, and errors.

When the preview is correct, apply it:

```bash
python3 auto_torrent.py manga tag-sync database/discovery/manga/selected_plan.csv --remove-stale-manga-tag --execute
```

This matches exact normalized info-hashes. It does not fuzzy-match by title or size. Only the `manga` tag is removed from non-selected items; other tags are preserved.

By default, selected-plan rows must have `language=english_verified`. Add `--allow-english-likely` to both preview and live commands to include `english_likely`. Backup rows are excluded unless `--include-backups` is passed. Add-on inclusion follows the configured `include_addons` setting.

## New submissions

```bash
# Dry-run (default):
python3 auto_torrent.py manga submit

# Live: newly added cached/uncached items are auto-tagged `manga`:
python3 auto_torrent.py manga submit --execute
```

When `database/discovery/manga/selected_plan.csv` exists, the submitter tags only exact English-verified hashes in that plan (including matching items already in your account). Approved legacy-manifest items outside the current plan may still be submitted, but they stay untagged. If no discovery plan exists, the submitter falls back to the approved manifest; an existing empty or malformed plan disables auto-tagging. A failed/racing tag operation is recorded as `tag-pending`; re-run account-wide `tag-sync` after the item appears.

## Important distinction: TorBox cache vs account

A shared/global cached torrent that has not been added to your TorBox account is not an account item and cannot receive your personal `manga` tag yet. It appears in `torbox_selected_missing_from_account.csv`. Once it is added to your account (including via a cached-only submission), it can be tagged.

## Different selection files

- `database/discovery/manga/selected_plan.csv`: the intelligence planner's current quality/language selection. Use this for account-wide tagging and cleanup.
- `database/manga/manifest.csv`: the legacy/manual submitter manifest. Only rows with `approved=yes` are submitted. It may not be identical to the current discovery plan.

Keep the two files in sync by reviewing what you approve for submission. Do not assume that generating a new `selected_plan.csv` automatically rewrites the legacy submit manifest. The selected plan controls the `manga` keep-tag; the approved manifest controls what the legacy submitter may add.

## API safety

TorBox's edit endpoint replaces editable metadata. The client preserves the item name, existing tags, alternative hashes, and Airlock state on tag changes; if required fields are missing it refuses the edit. Tag sync never deletes torrents or payloads.

## Acquisition catalogue (SQLite + JSON)

Discovery, tag reconciliation, and live submission also update the persistent acquisition catalogue:

- `database/manga/manga_catalogue.sqlite3` — authoritative SQLite data and full event history.
- `database/manga/manga_catalogue.json` — readable series → edition → release JSON snapshot.
- `database/manga/manga_catalogue.md` — readable report.

The catalogue records each release's exact info-hash and magnet, edition classification, detected volume/chapter coverage, latest-scan found/not-found status, English/language confidence, current-plan selection, TorBox shared-cache state, account membership, actual tags, acquisition status, and reserved GD-2-GD source-name/renamed-name/final-path fields. Shared-cache entries that are not yet in your TorBox account can be identified as cached but cannot receive your personal tag until they are added to the account.

Useful commands:

```bash
# Show current catalogue counts
python3 auto_torrent.py manga catalogue status

# Rebuild JSON and Markdown from the authoritative SQLite database
python3 auto_torrent.py manga catalogue export-json

# Preview current quality-plan submission (English-verified hashes only)
python3 auto_torrent.py manga submit --from-discovery-plan

# Live submission; each added release is recorded and auto-tagged when eligible
python3 auto_torrent.py manga submit --from-discovery-plan --execute
```

See `MANGA_CATALOGUE.md` for the complete structure, state meanings, operation sequence, and GD-2-GD integration helper.
