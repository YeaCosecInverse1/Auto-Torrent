# Auto-Torrent

A modular, standard-library-only Python application for collecting and reviewing manga torrent candidates, exporting magnet batches, and managing submissions and downloads through TorBox.

It provides an interactive terminal dashboard and a command-line interface. The current workflow is centred on manga, while the plugin registry is designed to support additional media modules.

## What it does

- **Find candidates:** the original manga workflow fetches Nyaa.si RSS results or uses configured Prowlarr. The additive `discover` command searches multiple public indexes and compares candidates across them.
- **Validate and rank:** normalizes aliases and release titles, checks volume/chapter coverage, applies configurable quality filters, and can inspect torrent file trees. The intelligence workflow separately ranks English confidence, quality signals, swarm health, and series coverage.
- **Keep durable state:** stores candidate data, submission history, manifests, audit output, and batch exports under `database/`. The manga acquisition catalogue keeps series, editions, coverage, magnets, cache/account/tag state, and future Google Drive rename/path history in SQLite, with JSON and Markdown exports.
- **Prepare exports:** produces magnets, a CSV manifest, an audit report, and separate cached/uncached batches.
- **Submit safely:** defaults to dry-run; live TorBox submission requires the explicit `--execute` flag.
- **Manage the TorBox queue:** optionally runs a parallel ETA-aware supervisor that monitors active downloads, manages slow or stalled items, and records verified completions.
- **Update code without replacing user data:** the included updater synchronizes project code and the README while preserving the local database, lists, credentials, and cache.

## Requirements

- Python **3.10 or newer**
- Bash, when using `start.sh`
- Network access for Nyaa/Prowlarr and TorBox operations
- A TorBox API key for live TorBox operations
- A running, reachable Prowlarr instance only when Prowlarr is selected as the search source

The Python application uses the Python standard library. No third-party Python packages or `pip install` step are required.

## Project layout

| Path | Purpose |
| --- | --- |
| `auto_torrent.py` | Main CLI entrypoint and command routing |
| `start.sh` | Checks Python, creates required directories, protects local key-file permissions, and launches the app |
| `update.py` | Code-only updater for the GitHub `main` branch |
| `modules/manga.py` | Manga search, candidate validation, coverage analysis, and export plugin |
| `modules/torbox.py` | TorBox API client, progress handling, and cache-first wave submitter |
| `modules/queue_supervisor.py` | ETA-pool queue supervision, slow/stalled handling, recovery, and completion reporting |
| `modules/trackers.py` | Tracker-list loading and magnet enrichment |
| `modules/intelligence.py` | Cross-indexer anime/manga discovery, AniList matching, SeaDex references, English/quality/swarm scoring, and coverage planning |
| `modules/catalogue.py` | Persistent SQLite manga acquisition catalogue, JSON/Markdown exports, TorBox state, event history, and future GD-2-GD destination fields |
| `modules/bencode.py` | Bencode parser and torrent file-tree inspection/cache |
| `modules/core.py` | Shared HTTP, hashing, atomic I/O, logging, and lock utilities |
| `modules/dashboard.py` | Interactive terminal dashboard |
| `modules/registry.py` | Media plugin contract and discovery |
| `modules/settings.py` | Validated settings and defaults |
| `modules/paths.py` | Project-relative path resolution |
| `modules/review.py` | Manifest review and safe approval helpers |
| `modules/migrate.py` | Non-destructive import from the legacy Manga Finder output |
| `tests/test_intelligence.py` | Offline tests for parsing, evidence confidence, selection, caching, and discovery outputs |
| `lists/` | Input lists, grouped by media type |
| `auth/` | Local API-key files; ignored by Git |
| `database/` | Persistent settings, manga state, reports, manifests, progress, and batch exports |
| `cache/` | Torrent metadata cache, lock files, and operational logs |

The intelligence workflow stores HTTP-response metadata in `database/discovery/responses.sqlite3` and parsed torrent file lists in `cache/intelligence-torrent-files/`. Both contain metadata only; the discovery command does not download media payloads.

### Important data locations

The manga workflow uses these paths under `database/manga/`:

- `state/candidates.json`: fetched and enriched candidate state.
- `manifest.csv`: reviewed/exportable candidate records.
- `audit.csv`: export and selection audit data.
- `magnets.md`: generated magnet list.
- `batches/cached/` and `batches/uncached/`: generated batch exports.
- `progress.json`: submission progress and history.
- `manga_catalogue.sqlite3`: authoritative acquisition catalogue (series, editions, coverage, info-hashes, magnets, source/cache/account/tag state, submission history, and reserved GD-2-GD fields).
- `manga_catalogue.json` and `manga_catalogue.md`: regenerated readable exports of the catalogue.
- `discovery_submit/`: plan-fingerprinted manifests and independent resume journals for direct submission from the intelligence plan.
- `tag_sync/`: account-wide TorBox tag reconciliation reports.
- `queue_state.json`: queue supervisor state.
- `slow.md`, `stalled.md`, and `completed.md`: supervisor reports.

The torrent file-tree cache is stored in `cache/torrents/`; logs are stored in `cache/logs/`; lock files are stored in `cache/locks/`.

**These are operational data, not disposable source-code clutter.** The repository intentionally retains its existing `cache/`, `database/`, and batch-export contents. The root `.gitignore` does not ignore those directories.

## Installation

Clone the repository:

```bash
git clone https://github.com/YeaCosecInverse1/Auto-Torrent.git
cd Auto-Torrent
```

Or extract the repository into your preferred directory. The application discovers its base directory from the location of `auto_torrent.py`; you do not have to install it at a fixed path.

## Credentials

Create the TorBox key file:

```bash
mkdir -p auth
chmod 700 auth
nano auth/torbox.key
chmod 600 auth/torbox.key
```

Put only the TorBox API key in `auth/torbox.key`. Do not commit API keys or paste them into issue reports.

The application can also read the TorBox key from the `TORBOX_API_KEY` environment variable. The configured default key-file path is `auth/torbox.key`.

Prowlarr is optional. When using it, configure the Prowlarr URL and indexer settings in the application settings, then store its API key in `auth/prowlarr.key` or provide it through the `PROWLARR_API_KEY` environment variable. Keep the `auth/` directory private.

## First launch

Start the interactive dashboard:

```bash
chmod +x start.sh
./start.sh
```

The launcher creates the standard runtime directories if they are missing and restricts permissions on `auth/` and local key files. Running the Python entrypoint directly is also supported:

```bash
python3 auto_torrent.py dashboard
```

The application creates or validates `database/settings.json` on startup. Settings can be edited from the dashboard or through the CLI.

## Common commands

Run these from the project directory. Use `./start.sh` instead of `python3 auto_torrent.py` if you prefer the launcher.

| Command | Purpose |
| --- | --- |
| `python3 auto_torrent.py dashboard` | Open the interactive dashboard |
| `python3 auto_torrent.py status` | Show media/database status |
| `python3 auto_torrent.py doctor` | Check configured search and TorBox connectivity |
| `python3 auto_torrent.py settings` | Display current settings |
| `python3 auto_torrent.py settings --set key=value` | Change a setting |
| `python3 auto_torrent.py settings --reset` | Reset settings to application defaults |
| `python3 auto_torrent.py manga fetch` | Fetch candidates into the manga state database |
| `python3 auto_torrent.py manga export` | Export the saved candidates without fetching again |
| `python3 auto_torrent.py manga run` | Fetch candidates, then export |
| `python3 auto_torrent.py discover anime` | Cross-index anime releases, compare quality signals, and estimate episode coverage |
| `python3 auto_torrent.py discover manga` | Cross-index manga releases and estimate volume/chapter coverage |
| `python3 auto_torrent.py manga review` | Review or approve manifest rows |
| `python3 auto_torrent.py manga submit` | Preview TorBox submissions (dry-run by default) |
| `python3 auto_torrent.py manga submit --execute` | Submit the approved legacy manifest live; newly added items are auto-tagged only when their hash is in the current discovery selection (if present) |
| `python3 auto_torrent.py manga submit --from-discovery-plan` | Preview direct submission from the current English-verified intelligence plan |
| `python3 auto_torrent.py manga submit --from-discovery-plan --execute` | Submit the current intelligence plan live, with plan-specific resume journal and automatic `manga` tagging |
| `python3 auto_torrent.py manga catalogue status` | Show acquisition catalogue counts |
| `python3 auto_torrent.py manga catalogue export-json` | Regenerate JSON and Markdown snapshots from SQLite |
| `python3 auto_torrent.py manga tag-sync database/discovery/manga/selected_plan.csv --remove-stale-manga-tag` | Preview account-wide tag reconciliation against the current intelligence selection |
| `python3 auto_torrent.py manga tag-sync database/discovery/manga/selected_plan.csv --remove-stale-manga-tag --execute` | Apply tag reconciliation (never deletes torrents) |
| `python3 auto_torrent.py queue status` | Show saved queue-supervisor status |
| `python3 auto_torrent.py queue run` | Preview standalone queue-supervisor actions |

A different input list or output directory can be supplied using the command's supported positional argument or `-o/--output` option. Run a command with `--help` to see its available options.

### Fetch and export

The default manga list is `lists/manga/manga-clean.txt`.

```bash
python3 auto_torrent.py manga fetch
python3 auto_torrent.py manga export
```

The combined workflow is:

```bash
python3 auto_torrent.py manga run
```

Exporting operates on the saved candidate state. Review the generated manifest and batch files before submitting anything.

### Cross-indexer discovery and quality/completeness planning

The `discover` workflow is read-only. It searches public metadata/indexer interfaces, compares matching info-hashes, estimates catalogue coverage, and writes a reviewable acquisition plan. It does **not** download media, submit torrents to TorBox, or delete anything.

Examples:

```bash
# Anime (uses lists/anime/anime-clean.txt by default)
python3 auto_torrent.py discover anime

# Manga (uses the configured manga list)
python3 auto_torrent.py discover manga

# Supply a custom list, include language-unknown candidates for manual review,
# or force fresh HTTP metadata while retaining the parsed torrent-file cache.
python3 auto_torrent.py discover anime lists/anime/anime-clean.txt --include-unknown-language
python3 auto_torrent.py discover anime --refresh

# Ignore saved title checkpoints without clearing the HTTP-response cache.
# The previous scan_state.json is backed up before a fresh scan.
python3 auto_torrent.py discover anime --no-resume
```

Supported sources and their intended roles:

| Source | Main role | Important limitation |
| --- | --- | --- |
| Nyaa.si | English-translated anime/manga discovery and swarm snapshot | RSS search is bounded; category membership is a language clue, not content verification |
| Sukebei (nyaa.net / nyaa.si fallback) | Supplementary art-anime and manga discovery | Language is not assumed; results are manual-review candidates unless English is established |
| Tokyo Toshokan | Broader anime/manga discovery | HTML layout and seed counts can vary; verify on the source page |
| nekoBT | Anime metadata, episode IDs, English audio/subtitle/fansub fields, and torrent health | API availability/rate limits can reduce results; partial errors are reported |
| AnimeTosho | Supplementary anime cross-check | It omits most torrents above 16 GiB and some large remuxes; absence is not evidence no better release exists |
| SeaDex | Curated high-quality anime release reference | It is not a torrent host or live swarm-health source; SeaDex-only hashes do not enter the acquisition manifest until a tracker result matches them |
| Prowlarr (optional) | Adds configured indexers as another discovery bridge | Requires a local reachable Prowlarr instance and API key; duplicates are merged by info-hash |
| AniList | Title/alias matching and known episode/chapter/volume denominator | A weak title match does not define the denominator; ongoing series can change |

Generated files are saved under `database/discovery/anime/` or `database/discovery/manga/`:

- `REPORT.md`: human-readable per-series status, warnings, quality references, and selected plan.
- `coverage.csv` and `missing_units.csv`: catalogue denominator, explicit missing units, and separate strong-evidence vs title-only counts.
- `candidates.csv`: merged unique candidates and the source indexers that returned each hash.
- `selected_plan.csv`: ranked set-cover plan balancing quality signals and additional episode/volume/chapter coverage.
- `manifest.csv` and `magnets.md`: selected **review-only** candidates. Every row starts with `approved=review` and `verified=false`.
- `source_health.csv`: per-source success, errors, result counts, and cache hits.
- `scan_state.json`: full structured scan state, saved after each completed title.
- `scan_progress.json`: small live status file with completed/total titles, current title, stage, and last update time.

By default the scanner resumes completed titles only when the input-list SHA-256 and all scan options still match. It keeps the completed per-title results and continues unfinished titles. `--refresh` clears HTTP response cache and forces a complete fresh scan; parsed torrent file trees remain cached. `--no-resume` forces a fresh scan without clearing HTTP responses. In both fresh-scan cases, the previous state is preserved as a timestamped backup.

**Read the coverage status carefully:** `catalogue-complete-strong-evidence` means all known denominator units are represented by structured tracker metadata or the `.torrent` file list. `title-claimed-complete-needs-file-list-check` means the release titles claim complete coverage but the file list has not confirmed every unit. If AniList cannot be matched confidently or the total count is unknown, the report says `unknown / observed-only`; it does not invent a percentage. This still cannot prove that downloaded media bytes are intact or that every OVA, special, recap, movie, or regional edition is included.

Quality ranking is deliberately multi-signal: SeaDex curation when matched, English confidence, release source/format/resolution/audio tags, OTL/MTL and softsub/hardsub signals where nekoBT exposes them, trusted status, swarm health, cross-indexer confirmation, and coverage gained. File size is not treated as visual quality. These are transparent signals, not a guarantee that a particular encode or manga scan is objectively best. Manga scan quality often needs visual/manual inspection because metadata alone cannot reliably measure it.

Seed counts are time-sensitive tracker snapshots. The default minimum is 2 seeders; change it with `--min-seeders`. Unknown-language candidates are excluded from the default acquisition plan; use `--include-unknown-language` only when you are willing to review them manually. `--refresh` clears cached HTTP responses but keeps parsed torrent file-tree metadata, so repeated scans remain efficient without treating old seed counts as current.

The `manifest.csv` is a review artifact, not automatic approval. Review it and the source pages before using the existing TorBox submitter. The discovery workflow never calls the submitter itself.

### Persistent manga acquisition catalogue

Every completed `discover manga` scan updates an authoritative SQLite database and regenerates readable JSON/Markdown snapshots:

- `database/manga/manga_catalogue.sqlite3` — authoritative series/release records and append-only events.
- `database/manga/manga_catalogue.json` — machine-readable series → edition → release records, including magnets, coverage, discovery found/not-found state, TorBox shared-cache/account/tag state, acquisition results, and recent events.
- `database/manga/manga_catalogue.md` — human-readable view.

The TorBox tag-sync process refreshes existing account membership (including cached/completed items), actual tag state, and shared-cache status for known hashes not in the account. `manga submit --from-discovery-plan` submits the exact English-verified selected-plan hashes and journals those acquisition results. The `manga` tag is intended as the keep-label for the later TorBox-2-GD stage; untagged items are not automatically deleted.

The catalogue also reserves GD-2-GD fields for the original torrent title, renamed filename, final Google Drive path, and completion status. The current build does not invent those values; future GD-2-GD integration can populate them by info-hash through `modules.catalogue.update_gd2gd_record()`.

See [`MANGA_CATALOGUE.md`](MANGA_CATALOGUE.md) for the JSON shape, status meanings, exact workflow, and planned GD-2-GD integration point.

Run the offline tests from the project directory:

```bash
python3 -m unittest discover -v
```

### TorBox `manga` tag reconciliation

The submitter now applies the TorBox tag `manga` to each newly submitted manga torrent, whether the item was already cached on TorBox or queued as an uncached torrent. When an approved hash is already present in your account, the submitter also ensures that the existing account item has the `manga` tag. Tag failures are warnings (not transfer failures) and can be repaired by running `tag-sync` later.

Backfill the tag across torrents already in your TorBox account:

```bash
# Preview using database/manga/manifest.csv; only rows with approved=yes match.
python3 auto_torrent.py manga tag-sync

# Or preview against the intelligence planner's selected set.
python3 auto_torrent.py manga tag-sync database/discovery/manga/selected_plan.csv
```

The command fetches the full torrent list from your account, including cached and completed items, and matches by exact BitTorrent info-hash only. It does not fuzzy-match titles or sizes. For `selected_plan.csv`, only `language=english_verified` rows are accepted by default; `--allow-english-likely` also accepts `english_likely`. For an approved `manifest.csv`, only `approved=yes` rows are used. Discovery's review-only `manifest.csv` starts with `approved=review`, so use `selected_plan.csv` or explicitly approve the manifest rows first.

The default mode is read-only. It writes four reports under `database/manga/tag_sync/` (or `--report-dir`): `torbox_manga_tag_audit.csv` (full inventory), `torbox_manga_keep.csv` (exact selected matches), `torbox_not_in_current_selection.csv` (cleanup review), and `torbox_selected_missing_from_account.csv` (selected hashes not yet in your account). Review them before applying changes:

```bash
# Preview a full-set reconciliation, including removal of stale manga labels.
python3 auto_torrent.py manga tag-sync database/discovery/manga/selected_plan.csv --remove-stale-manga-tag

# Apply only the exact-hash adds/removals shown by the preview.
python3 auto_torrent.py manga tag-sync database/discovery/manga/selected_plan.csv --remove-stale-manga-tag --execute
```

`--remove-stale-manga-tag` removes only the `manga` tag from account torrents whose hashes are absent from the supplied selection. Other tags, item names, alternative hashes, and Airlock status are preserved. Without that option, existing `manga` tags on non-selected items are left unchanged. The command refuses to run if the selection contains zero eligible hashes, preventing an empty/wrong manifest from stripping the label from the whole account.

**No torrents are deleted by tag-sync.** After reconciliation, use the TorBox dashboard's `manga` tag filter to keep the selected set visible. The untagged report is a review list, not automatic deletion authorization. The TorBox tag belongs to your account's download item: it does not label the shared/global TorBox cache or another user's copy. A globally cached torrent must first be added to your own TorBox account before it can receive your tag.

The edit endpoint is a replacing update, so the API client fetches the current item and includes its existing name, tag array, alternative hashes and Airlock status in every tag-only update. If those fields cannot be read, the script refuses to send a partial update. Tagging is sequential and rate-conscious; a failed tag is reported and can be retried with `tag-sync`.

### TorBox wave submission

A plain submit command is a **dry-run**:

```bash
python3 auto_torrent.py manga submit
```

The default smart mode checks the TorBox account and cache first, then handles uncached submissions in waves. Default settings are **55 uncached items per wave** and a **65-minute cooldown**; the values can be changed in `database/settings.json` or through the settings interface.

To submit live:

```bash
python3 auto_torrent.py manga submit --execute
```

To repeat waves automatically:

```bash
python3 auto_torrent.py manga submit --execute --repeat
```

A repeating submission can run for an extended period. Use a persistent terminal session such as `tmux` on a server, and stop it deliberately with `Ctrl+C` when needed.

### Queue supervisor

The default queue policy targets up to three active downloads, with at most one Long-ETA slot. It monitors progress, identifies slow or stalled items, manages the queue, and supports a later recovery phase. During wave submission, the supervisor can run alongside the submitter; it can also be started separately.

Preview the standalone supervisor:

```bash
python3 auto_torrent.py queue run
```

Apply live queue actions:

```bash
python3 auto_torrent.py queue run --execute
```

**Caution:** live queue supervision can force-start or remove torrents from the TorBox account as part of queue management. The default scope is managed torrents. The `--all-account` option expands management to the entire account; do not use it casually.

## Settings

Settings are stored in `database/settings.json` and validated when loaded or saved. Important settings include:

- Search source: `nyaa` or `prowlarr`
- Nyaa/Prowlarr connection and indexer configuration
- Torrent inspection and candidate filters
- Export ranking, bucket, and batch-size preferences
- TorBox wave size and cooldown
- Queue capacity, ETA thresholds, speed floor, and slow/stalled timeouts
- Credential-file paths and the default manga input list

Use the dashboard settings menu or pass one or more `--set key=value` arguments. For example:

```bash
python3 auto_torrent.py settings --set source=nyaa --set batch_size=40
```

To restore application defaults:

```bash
python3 auto_torrent.py settings --reset
```

## Importing legacy Manga Finder data

The migration command copies recognized data from an existing Manga Finder `OutPut` directory into `database/manga/`. It is designed to be non-destructive and does not delete the source directory.

```bash
python3 auto_torrent.py migrate "/path/to/Manga Finder/OutPut"
```

Inspect the destination after migration before starting a new fetch or export.


## Interactive dashboard additions (v2.2.1)

The existing legacy menu remains available as options 1–9. The dashboard now also exposes the intelligence/acquisition workflow directly:

- **10. Discovery Intelligence:** read-only cross-indexer manga search; updates `selected_plan.csv` and the acquisition catalogue.
- **11. Acquisition Catalogue:** display SQLite counts and optionally regenerate JSON/Markdown snapshots.
- **12. TorBox Manga Tag Sync:** always previews first; live changes require a second explicit confirmation. It adds/removes only the `manga` tag and never deletes torrents.
- **13. Submit Current Selection:** previews the English-verified discovery plan first; live TorBox submission requires a second explicit confirmation.

The dashboard banner reports `v2.2.1` and shows acquisition-catalogue counts separately from the older fetch/submit database counters.

## Updating an existing installation

From inside the local project directory:

```bash
python3 update.py --check
python3 update.py
```

The updater downloads the latest `main` branch and synchronizes only the project README, launcher/entrypoint/updater files, and top-level Python modules in `modules/`. Before replacing a local code file, it creates a backup under `cache/update-backups/`.

It deliberately preserves `auth/`, `database/`, `lists/`, and `cache/`, and does not delete local-only files. Restart Auto-Torrent after an update so a running process loads the new code.

## Tests

The repository includes an offline `unittest` suite:

```bash
python3 -m unittest discover -v
```

The suite is intended for local regression checks. Live TorBox operations are not required to run it.

## Adding another media plugin

The registry discovers plugin modules in `modules/`. A plugin should:

1. Implement the `MediaPlugin` contract from `modules/registry.py`.
2. Provide a module-level `PLUGIN` instance of that class.
3. Use the shared paths, settings, core helpers, and service modules where appropriate.

Do not put duplicate entrypoints, scratch copies, or development snapshots in `modules/`: discovery imports candidate Python files from that directory.

## Operational safety

- Submission and queue commands are dry-run unless `--execute` is supplied.
- Review `manifest.csv` and generated batch exports before live submission.
- Keep `auth/` private and never commit API keys.
- Back up `database/` before bulk imports, migrations, or manual edits.
- Treat `database/` and `cache/` as valuable application state. Do not delete them as part of source-code cleanup.

## TorBox manga-tag workflow

The `manga` tag is a **per-account-download label**, not a tag on TorBox's shared/global cache. A torrent that is already in your TorBox account—including an item in `cached` or `completed` state—can be tagged. A globally cached torrent that has not yet been added to your account has no account item to tag; it appears in the `selected_missing_from_account` report until you add it.

### 1. Reconcile everything already in your TorBox account

Use the current intelligence selection as the source of truth:

```bash
# Preview only. Fetches the complete account list, including cached/completed items.
python3 auto_torrent.py manga tag-sync database/discovery/manga/selected_plan.csv --remove-stale-manga-tag
```

Inspect the report files under `database/manga/tag_sync/`. In particular:

- `torbox_manga_keep.csv`: account torrents whose exact info-hash is in the current selected plan.
- `torbox_not_in_current_selection.csv`: account torrents that are not selected by the current plan. Existing `manga` tags are proposed for removal; untagged items remain untouched.
- `torbox_selected_missing_from_account.csv`: selected hashes not currently added to your TorBox account. These cannot be tagged until added.
- `torbox_manga_tag_audit.csv`: full per-item actions and errors.

If the preview is correct, apply it:

```bash
python3 auto_torrent.py manga tag-sync database/discovery/manga/selected_plan.csv --remove-stale-manga-tag --execute
```

This uses **exact normalized torrent info-hashes**, not titles, names, or file sizes. It adds `manga` to selected account items and removes only the `manga` tag from non-selected account items. Other tags are retained. It does not delete, remove, or alter torrent payloads.

By default, a discovery `selected_plan.csv` accepts `language=english_verified` entries only. To include `english_likely` candidates, add `--allow-english-likely` to both the preview and live commands. Add-on roles follow the `include_addons` setting; backup candidates are excluded unless you pass `--include-backups`. The command refuses to make changes if the selection contains zero eligible hashes.

### 2. Automatically tag new live submissions

```bash
# Preview the approved manga submission manifest. This is the default and makes no TorBox changes.
python3 auto_torrent.py manga submit

# Explicitly submit live. Successfully added cached and uncached items are tagged `manga`.
python3 auto_torrent.py manga submit --execute
```

The live submitter also checks whether an approved hash is already in your account. When `database/discovery/manga/selected_plan.csv` exists, it is the strict auto-tag gate: only exact hashes in that plan with `language=english_verified` receive `manga`, including already-in-account items. An approved legacy-manifest torrent outside the current discovery plan can still be submitted, but it remains untagged. If the discovery plan is absent, the submitter falls back to the approved manifest for compatibility; if the plan exists but is empty or malformed, auto-tagging fails closed. If TorBox has not exposed a just-added item yet, or the tag request fails, the submission log records a `tag-pending` warning so the account-wide `tag-sync` command can repair it later.

**Keep the two selection files straight:** `database/manga/manifest.csv` is the existing submitter's approved submission manifest (`approved=yes`). `database/discovery/manga/selected_plan.csv` is the new intelligence planner's selected plan. They are different files. For an account-wide cleanup based on the new quality/language standards, use `selected_plan.csv` in the `tag-sync` command above. Before a live `manga submit --execute`, ensure the approved submission manifest contains only releases you actually intend to submit.

### 3. TorBox API edit safety

TorBox's edit endpoint replaces editable item metadata. The client includes the current item name, all existing tags, alternative hashes, and Airlock state when changing tags; it refuses to send a partial edit if required metadata is missing. The edit applies to your account item and does not edit the shared cached database or another user's item.

