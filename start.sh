#!/usr/bin/env bash
set -euo pipefail

BASE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# 1. Verify Python 3.10+
if ! command -v python3 >/dev/null 2>&1; then
  echo "Error: python3 is required (3.10+)." >&2
  exit 1
fi
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' || {
  echo "Error: Python 3.10+ is required." >&2
  exit 1
}

# 2. Ensure required directories & tighten auth/ secret permissions
mkdir -p "$BASE_DIR/auth" "$BASE_DIR/lists/manga" "$BASE_DIR/database/manga/state" \
         "$BASE_DIR/cache/torrents" "$BASE_DIR/cache/locks" "$BASE_DIR/cache/logs"
chmod 700 "$BASE_DIR/auth" 2>/dev/null || true
for secret in "$BASE_DIR"/auth/*.key "$BASE_DIR"/auth/*.txt; do
  if [ -f "$secret" ]; then
    chmod 600 "$secret" 2>/dev/null || true
  fi
done

# 3. Launch interactive dashboard by default, or pass CLI subcommands straight through
if [ "$#" -eq 0 ]; then
  exec python3 "$BASE_DIR/auto_torrent.py" dashboard
else
  exec python3 "$BASE_DIR/auto_torrent.py" "$@"
fi
