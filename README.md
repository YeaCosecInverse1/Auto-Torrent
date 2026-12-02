# Auto-Torrent

A modular, standard-library-only Python application for collecting and reviewing manga torrent candidates, exporting magnet batches, and managing submissions and downloads through TorBox.

It provides an interactive terminal dashboard and a command-line interface. The current workflow is centred on manga, while the plugin registry is designed to support additional media modules.

## What it does

- **Find candidates:** fetches Nyaa.si RSS results or uses a configured Prowlarr instance.
- **Validate and rank:** normalizes aliases and release titles, checks volume/chapter coverage, applies configurable quality filters, and can inspect torrent file trees.
- **Keep durable state:** stores candidate data, submission history, manifests, audit output, and batch exports under `database/`.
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
| `modules/bencode.py` | Bencode parser and torrent file-tree inspection/cache |
| `modules/core.py` | Shared HTTP, hashing, atomic I/O, logging, and lock utilities |
| `modules/dashboard.py` | Interactive terminal dashboard |
| `modules/registry.py` | Media plugin contract and discovery |
| `modules/settings.py` | Validated settings and defaults |
| `modules/paths.py` | Project-relative path resolution |
| `modules/review.py` | Manifest review and safe approval helpers |
| `modules/migrate.py` | Non-destructive import from the legacy Manga Finder output |
| `tests/test_auto_torrent.py` | Offline unittest suite |
| `lists/` | Input lists, grouped by media type |
| `auth/` | Local API-key files; ignored by Git |
| `database/` | Persistent settings, manga state, reports, manifests, progress, and batch exports |
| `cache/` | Torrent metadata cache, lock files, and operational logs |

### Important data locations

The manga workflow uses these paths under `database/manga/`:

- `state/candidates.json`: fetched and enriched candidate state.
- `manifest.csv`: reviewed/exportable candidate records.
- `audit.csv`: export and selection audit data.
- `magnets.md`: generated magnet list.
- `batches/cached/` and `batches/uncached/`: generated batch exports.
- `progress.json`: submission progress and history.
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
| `python3 auto_torrent.py manga review` | Review or approve manifest rows |
| `python3 auto_torrent.py manga submit` | Preview TorBox submissions (dry-run by default) |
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
python3 -m unittest -v tests/test_auto_torrent.py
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
