# Auto-Torrent Intelligence Upgrade

This is an additive upgrade to the supplied Auto-Torrent project. The existing manga workflow, TorBox submitter, dashboard, queue supervisor, settings, and media lists are retained.

## Added

- Cross-indexer discovery adapters for Nyaa.si, Sukebei, Tokyo Toshokan, nekoBT, AnimeTosho, SeaDex, AniList, and optional configured Prowlarr indexers.
- Info-hash-based candidate merging with source provenance.
- Separate signals for catalogue completeness, title-claimed completeness, language confidence, quality indicators, and current swarm availability.
- AniList metadata matching with conservative confidence thresholds before using catalogue totals or joining SeaDex.
- Bounded torrent file-tree inspection. It reads metadata only; it does not download media payloads or extract archives.
- Quality/coverage planner that can select a set of releases for maximum supported coverage while respecting language and seeder filters.
- Review-only output manifest (`approved=review`, `verified=false`); discovery does not submit to TorBox.
- SQLite HTTP-response cache and cached parsed torrent file trees.
- Per-title resumable scan checkpoints in `scan_state.json` and live progress in `scan_progress.json`.
- Checkpoint reuse only if the input-list SHA-256 and scan options match. Changed scans preserve the previous state as a timestamped backup.
- `--refresh` forces a full fresh scan and clears HTTP response cache; `--no-resume` forces a full fresh scan while retaining the HTTP cache.
- Offline unit tests for coverage parsing, evidence strength, candidate selection, caching, no-submit behavior, and resume behavior.

## Quick start

```bash
python3 -m unittest discover -v
python3 auto_torrent.py discover anime
python3 auto_torrent.py discover manga
```

Start with discovery and review the outputs under `database/discovery/anime/` or `database/discovery/manga/`. Discovery is read-only. Do not change manifest approval fields until the source page, language, quality, file list, and swarm are checked.

## Important limitations

- Tracker seed counts are snapshots and can change quickly. A seed count does not guarantee a healthy or complete download.
- SeaDex is a curated quality reference, not a torrent host or live swarm checker. A SeaDex-only hash is not treated as acquirable until a tracker result matches it.
- AnimeTosho is supplementary and does not index every large torrent or remux. Missing results are not proof that no better release exists.
- Nyaa/Sukebei RSS and other public interfaces are bounded searches, not exhaustive catalogues.
- Anime coverage can use AniList totals and structured episode/file-list evidence where there is a confident match. Specials, OVAs, movies, alternate cuts, and season mapping still need human review.
- Manga metadata is less standardized; scan quality cannot be objectively judged from torrent title metadata alone. Inspect sample pages for scan quality.
- The upgrade has passed offline/mock tests only. It has not been authenticated against the user's TorBox, Prowlarr, or Google Drive accounts and has not performed a live transfer.


## TorBox manga-tag reconciliation

- Added native TorBox tag support for the `manga` label.
- Newly submitted cached and uncached manga torrents are tagged after TorBox returns an item ID.
- Already-in-account torrents matching approved hashes are tagged during submission.
- Added `manga tag-sync` to reconcile existing account torrents against an approved `manifest.csv` or the intelligence `selected_plan.csv`.
- Exact info-hash matching only; selected-plan mode requires English-verified entries by default.
- Dry-run by default; optional `--remove-stale-manga-tag` removes only the stale manga label from non-selected account torrents.
- No torrent deletion. Existing tags, item names, alternative hashes, and Airlock state are preserved on edit.
- Added offline tests for selection filtering, dry-run behavior, stale-tag reconciliation, and safe PUT payload preservation.
- Added an operator guide for account-wide manga-tag reconciliation, including cached/completed TorBox account items and globally cached items not yet added to the account.
- Corrected `manga submit` to default to dry-run, matching the README; `--execute` is required for live submissions.
- Added a strict auto-tag gate: if `database/discovery/manga/selected_plan.csv` exists, only its English-verified exact info-hashes receive the `manga` tag during new submissions or already-in-account checks. Legacy-approved items outside the current plan remain untagged. Empty/malformed plans fail closed; no-plan installations retain compatibility fallback.
- Added a regression test proving a legacy-approved but currently unselected torrent is submitted without receiving the `manga` keep-tag.
- Full offline suite: 20 tests pass.


## Manga acquisition catalogue and workflow integration (v2.2)

- Added `modules/catalogue.py` with SQLite as the authoritative store and atomic JSON/Markdown snapshots.
- Stores one stable series record with alternate names/metadata and multiple edition/release rows linked by exact info-hash.
- Records detected edition, exact coverage units and compact ranges, magnet, tracker provenance, language/quality/swarm fields, selected-plan state, and current-scan found/not-found state.
- Preserves historical releases when they disappear from a subsequent completed scan; a new full scan marks absent records as not found without deleting them.
- Added TorBox shared-cache, account membership, download state, actual `manga` tag array, and acquisition result fields.
- Tag sync now refreshes the full account inventory and checks shared-cache status for known hashes that are not in the account.
- Direct intelligence-plan submit mode writes a plan-fingerprinted manifest and separate progress journal; only English-verified valid hashes are eligible by default.
- New cached/uncached submissions and already-in-account items are recorded in SQLite; tag arrays returned by TorBox are persisted without losing unrelated tags.
- Added an append-only event history in SQLite; JSON includes the most recent 5,000 events.
- Reserved GD-2-GD original torrent name, renamed name, final path, and status fields plus `update_gd2gd_record()` for future organizer integration.
- Added CLI commands: `manga catalogue status`, `sync`, and `export-json`; completed manga discovery automatically syncs the catalogue.
- Added `MANGA_CATALOGUE.md` operator/data-format guide.
- Added tests for full-snapshot not-found handling, real TorBox tag persistence, and stable first-seen timestamps.
- Full offline test suite: 29 tests pass.
