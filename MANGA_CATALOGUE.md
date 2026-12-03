# Manga Acquisition Catalogue

The catalogue is the durable record for the manga discovery → selection → TorBox → Google Drive workflow.

## Storage model

SQLite is the source of truth. The JSON and Markdown files are automatically generated snapshots; do not edit them manually.

```text
database/manga/
├── manga_catalogue.sqlite3       # authoritative database
├── manga_catalogue.json          # complete readable JSON snapshot
├── manga_catalogue.md            # human-readable series/edition report
├── discovery_submit/             # versioned manifests made from selected_plan.csv
└── tag_sync/                     # account-wide tag audit reports
```

The JSON snapshot groups data by series and then releases. Each release has an edition, coverage, torrent identity/magnet, discovery status, TorBox cache/account/tag state, acquisition result, and reserved GD-2-GD fields.

## Example structure

This is an explanatory example, not a real torrent:

```json
{
  "series": [
    {
      "main_english_name": "Example Manga",
      "alternative_english_names": ["Example Alternative Title"],
      "romanized_names": ["Rei no Manga"],
      "japanese_korean_chinese_names": ["例の漫画"],
      "discovery": {
        "status": "found",
        "coverage": {
          "percent": 100,
          "covered_count": 12,
          "expected_count": 12
        }
      },
      "releases": [
        {
          "edition": {"label": "Colored", "kind": "colored"},
          "coverage": {"summary": "V1-V12", "kind": "volume"},
          "torrent": {
            "name": "[Group] Example Manga Colored v01-v12",
            "info_hash": "...",
            "magnet": "magnet:?xt=urn:btih:..."
          },
          "discovery": {"status": "found", "selected_by_current_plan": true},
          "torbox": {
            "shared_cache_state": "cached",
            "account_state": "in_account",
            "state_label": "in-account (cached)",
            "tags": ["manga"],
            "manga_tagged": true
          },
          "gd2gd": {
            "original_torrent_name": "[Group] Example Manga Colored v01-v12",
            "renamed_name": "",
            "final_path": "",
            "status": "pending"
          }
        }
      ]
    }
  ]
}
```

## What each state means

- `discovery.status=found`: a source returned that release in the latest completed scan.
- `discovery.status=not_found_in_latest_scan`: the series was part of the latest input list, but this release did not appear in that completed scan. It is retained in history.
- `discovery.status=not_scanned_not_in_latest_input`: the series was removed from the latest input list, so it was not searched in that run. Its prior releases remain in history; this does not claim that no torrent exists.
- `torbox.shared_cache_state=cached|uncached`: TorBox's shared-cache check result for the exact info-hash.
- `torbox.account_state=in_account`: that exact hash exists in this user's TorBox account. Cache status can be known or unknown independently.
- `torbox.state_label`: a convenient combined label such as `in-account (cached)`, `cached`, `uncached`, or `unknown`.
- `torbox.manga_tagged=true`: the actual account inventory snapshot or a successful edit confirms that the user's TorBox item has the `manga` tag.
- `acquisition.status`: latest submitter result, such as submitted, already-in-account, or an error/other result.
- `gd2gd.status`: future organizer status. It starts as `pending`; the database already has fields for the original torrent name, renamed name, and final Google Drive path.

An edition is classified only when the release title/file summary gives a recognizable signal (B&W, Colored, Kanzenban, Tankobon, Perfect Edition, Collector's Edition, Deluxe Edition, Omnibus). Otherwise it stays `Unspecified edition`; the script does not guess that an ambiguous release is Standard.

## Recommended operating sequence

### 1. Discover and plan

```bash
python3 auto_torrent.py discover manga
```

The completed discovery automatically syncs its `scan_state.json` into SQLite and regenerates JSON/Markdown. Review `database/discovery/manga/REPORT.md`, `selected_plan.csv`, and the catalogue report.

### 2. Inspect catalogue status

```bash
python3 auto_torrent.py manga catalogue status
```

Manual re-import after a completed scan, if needed:

```bash
python3 auto_torrent.py manga catalogue sync
```

Regenerate the readable snapshots from SQLite:

```bash
python3 auto_torrent.py manga catalogue export-json
```

### 3. Reconcile existing TorBox items

Preview exact-hash matching against the current quality/language plan:

```bash
python3 auto_torrent.py manga tag-sync database/discovery/manga/selected_plan.csv --remove-stale-manga-tag
```

Inspect the reports in `database/manga/tag_sync/`. If correct, apply the keep-label to selected account items and remove only the `manga` tag from non-selected items:

```bash
python3 auto_torrent.py manga tag-sync database/discovery/manga/selected_plan.csv --remove-stale-manga-tag --execute
```

This only edits the user's TorBox tag arrays. It never deletes torrents or shared-cache entries. Other tags are preserved.

The tag-sync command refreshes the complete TorBox account inventory (including cached/completed items) and can check shared-cache status for catalogue hashes not in the user's account. A globally cached torrent that is not in the user's account cannot receive a personal tag yet.

### 4. Submit the current discovery plan

The intelligence-selected plan can be materialized into a versioned submit manifest. The plan is filtered to valid, English-verified exact hashes, and the progress journal is tied to that plan fingerprint.

Preview:

```bash
python3 auto_torrent.py manga submit --from-discovery-plan
```

Live submission (explicit opt-in):

```bash
python3 auto_torrent.py manga submit --from-discovery-plan --execute
```

Newly added selected torrents are tagged `manga` after TorBox returns an account item ID. Existing account items encountered by the submitter are also reconciled. Failed or delayed tag operations are marked pending and can be repaired by running account-wide `tag-sync` later.

The `manga` tag is the keep-label for the TorBox-2-GD stage. Use that tag as the boundary between the current approved selection and old/unselected account items. Do not mass-delete untagged items automatically; review the generated non-selected report first.

## History and GD-2-GD integration

The SQLite `events` table is append-only and records discovery, tag reconciliation, TorBox submission, and later destination-recording events. The JSON snapshot contains up to the latest 5,000 events; the SQLite database retains the full event history.

Future GD-2-GD code should call the helper below after it has renamed and placed a file:

```python
from pathlib import Path
from modules.catalogue import update_gd2gd_record

update_gd2gd_record(
    Path("database/manga/manga_catalogue.sqlite3"),
    "TORRENT_INFO_HASH",
    renamed_name="Example Manga - Volume 01.cbz",
    final_path="/Home-Server/Content/Manga/Example Manga/Volume 01.cbz",
    status="completed",
)
```

The info-hash links the final renamed file back to the exact torrent/release record. The current build only reserves and exposes these fields; it does not claim to know the final filename or Drive path before GD-2-GD reports them.

## Data integrity notes

- Exact info-hashes are the identity key for releases; no title/size fuzzy matching is used for tagging.
- Old release records are retained when a later scan no longer finds them.
- A fresh completed discovery scan marks releases absent from that scan as `not_found_in_latest_scan`; it does not delete history.
- SQLite commits each submission/update. If the process is forcibly killed before JSON export, run `manga catalogue export-json` to rebuild the snapshots from SQLite.
- The JSON and Markdown exports are derived. Back up the `.sqlite3` file (and its WAL/SHM files only when the database is live) for authoritative state.
- The catalogue reports what sources and TorBox expose. It cannot guarantee that a torrent's contents are complete or that the manga scan quality is objectively best; inspect releases where quality differences matter.
