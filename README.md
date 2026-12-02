# Auto-Torrent v1.0

Modular, stdlib-only Python 3.10+ media torrent automation suite with an interactive dashboard, persistent settings, and a smart repeating **55-queue / 65-minute** cache-first TorBox wave submitter.

## Folder Map (`/mnt/Storage/Server/Services/Auto-Torrent`)

- `start.sh` — Main launcher (opens the interactive dashboard or passes CLI subcommands).
- `auto_torrent.py` — Unified CLI & dashboard entrypoint.
- `modules/` — Modular code (`manga.py`, `torbox.py`, `bencode.py`, `review.py`, `migrate.py`, `dashboard.py`, `settings.py`, `registry.py`, `core.py`, `paths.py`).
- `lists/` — Input lists per media type (`lists/manga/manga-clean.txt` included; `anime/`, `songs/`, `books/` ready for future plugins).
- `auth/` — `chmod 700` folder for `torbox.key` and optional `prowlarr.key`.
- `database/` — `settings.json` + per-media persistent state (`database/manga/state/candidates.json`, `manifest.csv`, `progress.json`, `magnets.md`, `batches/`).
- `cache/` — Disposable `.torrent` file-tree cache (`cache/torrents/`), PID locks (`cache/locks/`), and redacted wave logs (`cache/logs/`).

## Quick Start

```bash
# 1. Unzip directly into /mnt/Storage/Server/Services/
unzip Auto-Torrent-v1.0.zip -d "/mnt/Storage/Server/Services"
cd "/mnt/Storage/Server/Services/Auto-Torrent"

# 2. Copy your TorBox key into auth/torbox.key
cp "../Manga Finder/torbox.api.txt" ./auth/torbox.key
chmod 600 ./auth/torbox.key

# 3. Run the offline test suite (zero ResourceWarnings)
python3 -W error::ResourceWarning -m unittest -v tests/test_auto_torrent.py

# 4. Launch the interactive dashboard
./start.sh
```

Inside the dashboard:
- Press **`6`** first to import your existing `Manga Finder/OutPut` non-destructively (keeps all 350+ already-submitted hashes intact!).
- Press **`5` -> `b`** (or run `./start.sh manga submit --execute --repeat` inside `tmux`) to finish your remaining 29 uncached torrents and handle all future batches automatically:
  1. Refreshes live TorBox `mylist` -> skips anything already in your account.
  2. Sweeps `cached-only` first -> grabs newly cached torrents instantly (0 slots, 0 hourly quota).
  3. Queues up to **55** remaining uncached torrents sequentially.
  4. Sleeps **65 minutes** (interruptible with `Ctrl+C`), then repeats until `0` remain.

## Adding Future Modules (`anime.py`, `songs.py`, etc.)

Drop a new Python file into `modules/` that subclasses `MediaPlugin` from `modules/registry.py` and exports `PLUGIN = YourPlugin()`. `discover_plugins()` automatically registers it in the dashboard and shares `torbox.py`, `review.py`, `settings.py`, and `cache/` with zero core rewrites.
