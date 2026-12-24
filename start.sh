#!/usr/bin/env bash
set -Eeuo pipefail

BASE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_NAME="Auto-Torrent"
UPDATE_REEXEC_MARKER="AUTOTORRENT_UPDATED_REEXEC"

# The older launcher used a literal "$" in the session-log filename.
# Its exported path survives the self-update re-exec, so repair that known
# placeholder while preserving the original session log contents.
if [[ "${AUTOTORRENT_UPDATED_REEXEC:-0}" == "1" && -n "${AUTOTORRENT_SESSION_LOG:-}" ]]; then
  dollar_char="$(printf '\044')"
  legacy_log_suffix="_${dollar_char}.log"
  if [[ "$AUTOTORRENT_SESSION_LOG" == *"$legacy_log_suffix" ]]; then
    legacy_log_prefix="${AUTOTORRENT_SESSION_LOG%$legacy_log_suffix}"
    corrected_log_path="${legacy_log_prefix}_$$.log"
    if [[ ! -e "$corrected_log_path" ]] && mv -- "$AUTOTORRENT_SESSION_LOG" "$corrected_log_path"; then
      AUTOTORRENT_SESSION_LOG="$corrected_log_path"
      export AUTOTORRENT_SESSION_LOG
    else
      printf "[SESSION] Warning: could not rename legacy log path: %s\n" "$AUTOTORRENT_SESSION_LOG" >&2
    fi
  fi
fi

# One durable log per launcher session, grouped by local calendar date.
# Child workflows inherit stdout/stderr, so dashboard and subprocess output
# are captured in the same session log. Preserve the path across self-update
# re-exec so one user launch remains one session.
if [[ -z "${AUTOTORRENT_SESSION_LOG:-}" ]]; then
  SESSION_DATE="$(date +%F)"
  SESSION_STAMP="$(date +%Y%m%d_%H%M%S)"
  SESSION_DIR="$BASE_DIR/cache/logs/$SESSION_DATE"
  mkdir -p "$SESSION_DIR"
  AUTOTORRENT_SESSION_LOG="$SESSION_DIR/session_${SESSION_STAMP}_$$.log"
  export AUTOTORRENT_SESSION_LOG
fi
mkdir -p "$(dirname "$AUTOTORRENT_SESSION_LOG")"
exec > >(tee -a "$AUTOTORRENT_SESSION_LOG") 2>&1
printf '\n[%s] ===== Auto-Torrent session started =====\n' "$(date '+%Y-%m-%d %H:%M:%S %z')"
printf '[SESSION] PID=%s | cwd=%s | command=' "$$" "$BASE_DIR"
printf '%q ' "$@"
printf '\n[SESSION] Log: %s\n' "$AUTOTORRENT_SESSION_LOG"
session_exit_log() {
  local rc=$?
  printf '[%s] ===== Auto-Torrent session ended | exit=%s =====\n' "$(date '+%Y-%m-%d %H:%M:%S %z')" "$rc" >> "$AUTOTORRENT_SESSION_LOG"
}
trap session_exit_log EXIT

show_help() {
  cat <<'USAGE'
Auto-Torrent launcher

Usage:
  ./start.sh                         Open the organised dashboard
  ./start.sh dashboard               Open the organised dashboard
  ./start.sh discover                Choose manga/anime, then run read-only discovery
  ./start.sh manga ...               Run manga workflow commands
  ./start.sh status                  Show project status
  ./start.sh doctor                  Run connectivity and health checks
  ./start.sh settings                View or change settings
  ./start.sh queue ...               Inspect or operate the queue

On normal startup, this launcher offers to fetch and safely fast-forward
the latest origin/main before running Auto-Torrent.
USAGE
}

# Help must remain immediate and must never trigger a network operation.
case "${1:-}" in
  help|--help|-h)
    show_help
    exit 0
    ;;
esac

# A freshly updated launcher re-enters once with this marker so it can
# execute the newly pulled code without asking the same question twice.
if [[ "${!UPDATE_REEXEC_MARKER:-0}" != "1" ]]; then
  if [[ -d "$BASE_DIR/.git" ]] || git -C "$BASE_DIR" rev-parse --git-dir >/dev/null 2>&1; then
    if ! command -v git >/dev/null 2>&1; then
      echo "Warning: Git is unavailable; starting the currently installed version."
    elif [[ "$(git -C "$BASE_DIR" branch --show-current 2>/dev/null || true)" != "main" ]]; then
      echo "Update skipped: this checkout is not on the main branch."
      echo "Current branch: $(git -C "$BASE_DIR" branch --show-current 2>/dev/null || echo detached)"
    elif ! git -C "$BASE_DIR" ls-files --error-unmatch start.sh >/dev/null 2>&1; then
      echo "Update refused: start.sh is not tracked by Git."
      echo "This prevents the launcher from stashing or removing itself."
    else
      printf '\nCheck for and pull the latest %s version before starting? [y/N] ' "$REPO_NAME"
      answer=""
      if [[ -t 0 ]]; then
        read -r answer || answer=""
      fi

      case "$answer" in
        y|Y|yes|YES|Yes)
          echo
          echo "Checking protected runtime directories..."
          protected_dirs=(cache database auth)
          mkdir -p "$BASE_DIR/cache" "$BASE_DIR/database" "$BASE_DIR/auth"

          protection_ok=1
          for dir in "${protected_dirs[@]}"; do
            if ! git -C "$BASE_DIR" check-ignore -q "$dir/.autotorrent-protection-check"; then
              echo "Safety check failed: $dir/ is not ignored by .gitignore." >&2
              protection_ok=0
            fi
          done
          if [[ "$protection_ok" != "1" ]]; then
            echo "Update aborted. No pull was performed." >&2
            exit 1
          fi

          if ! git -C "$BASE_DIR" fetch origin main; then
            echo "Update aborted: could not fetch origin/main." >&2
            exit 1
          fi

          for dir in "${protected_dirs[@]}"; do
            if [[ -n "$(git -C "$BASE_DIR" ls-tree -r --name-only origin/main -- "$dir/")" ]]; then
              echo "Update aborted: origin/main contains tracked files under $dir/." >&2
              echo "Runtime data will not be exposed to or overwritten by this update." >&2
              exit 1
            fi
          done

          if ! git -C "$BASE_DIR" merge-base --is-ancestor HEAD origin/main; then
            echo "Update aborted: local main has commits or history that cannot be fast-forwarded safely." >&2
            echo "No reset, force-pull, or history rewrite was attempted." >&2
            exit 1
          fi

          local_head="$(git -C "$BASE_DIR" rev-parse HEAD)"
          remote_head="$(git -C "$BASE_DIR" rev-parse origin/main)"

          if [[ "$local_head" == "$remote_head" ]]; then
            echo "Already up to date."
          else
            echo "A newer version is available."
            echo "Local:  ${local_head:0:12}"
            echo "Remote: ${remote_head:0:12}"

            # Preserve tracked edits and ordinary untracked files. Git stash -u
            # does not include ignored runtime directories (cache/database/auth).
            if [[ -n "$(git -C "$BASE_DIR" status --porcelain --untracked-files=all)" ]]; then
              echo "Preserving local source changes in a Git stash..."
              if ! git -C "$BASE_DIR" stash push -u -m "Auto-Torrent pre-start update $(date +%Y%m%d-%H%M%S)"; then
                echo "Update aborted: could not safely stash local changes." >&2
                exit 1
              fi
            fi

            echo "Pulling origin/main with fast-forward only..."
            if ! git -C "$BASE_DIR" pull --ff-only origin main; then
              echo "Update failed. The launcher will not start an uncertain code version." >&2
              echo "Any safety stash was left intact; nothing was force-reset." >&2
              exit 1
            fi

            echo "Update complete. Runtime directory sizes:"
            for dir in "${protected_dirs[@]}"; do
              du -sh "$BASE_DIR/$dir" 2>/dev/null || true
            done

            echo "Restarting the updated start.sh before launching Auto-Torrent..."
            exec env AUTOTORRENT_UPDATED_REEXEC=1 bash "$BASE_DIR/start.sh" "$@"
          fi
          ;;
        *)
          echo "Skipping update. Starting the currently installed version."
          ;;
      esac
    fi
  else
    echo "Git checkout not detected; starting the currently installed version."
  fi
fi

# 1. Verify Python 3.10+
if ! command -v python3 >/dev/null 2>&1; then
  echo "Error: python3 is required (3.10+)." >&2
  exit 1
fi
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' || {
  echo "Error: Python 3.10+ is required." >&2
  exit 1
}

# 2. Ensure required directories & tighten auth/secret permissions.
mkdir -p "$BASE_DIR/auth" "$BASE_DIR/lists/manga" "$BASE_DIR/database/manga/state" \
         "$BASE_DIR/cache/torrents" "$BASE_DIR/cache/locks" "$BASE_DIR/cache/logs"
chmod 700 "$BASE_DIR/auth" 2>/dev/null || true
for secret in "$BASE_DIR"/auth/*.key "$BASE_DIR"/auth/*.txt; do
  if [[ -f "$secret" ]]; then
    chmod 600 "$secret" 2>/dev/null || true
  fi
done

# 3. Launch the dashboard by default, or pass CLI subcommands through.
if [[ "$#" -eq 0 ]]; then
  python3 "$BASE_DIR/auto_torrent.py" dashboard
else
  python3 "$BASE_DIR/auto_torrent.py" "$@"
fi
.log
  if [[ "$AUTOTORRENT_SESSION_LOG" == *"$legacy_log_suffix" ]]; then
    legacy_log_path="$AUTOTORRENT_SESSION_LOG"
    legacy_log_prefix="${legacy_log_path%"$legacy_log_suffix"}"
    corrected_log_path="${legacy_log_prefix}_$.log"
    if [[ ! -e "$corrected_log_path" ]] && mv -- "$legacy_log_path" "$corrected_log_path"; then
      AUTOTORRENT_SESSION_LOG="$corrected_log_path"
      export AUTOTORRENT_SESSION_LOG
    else
      printf '[SESSION] Warning: could not rename legacy log path: %s\\n' "$legacy_log_path" >&2
    fi
  fi
fi

# One durable log per launcher session, grouped by local calendar date.
# Child workflows inherit stdout/stderr, so dashboard and subprocess output
# are captured in the same session log. Preserve the path across self-update
# re-exec so one user launch remains one session.
if [[ -z "${AUTOTORRENT_SESSION_LOG:-}" ]]; then
  SESSION_DATE="$(date +%F)"
  SESSION_STAMP="$(date +%Y%m%d_%H%M%S)"
  SESSION_DIR="$BASE_DIR/cache/logs/$SESSION_DATE"
  mkdir -p "$SESSION_DIR"
  AUTOTORRENT_SESSION_LOG="$SESSION_DIR/session_${SESSION_STAMP}_$$.log"
  export AUTOTORRENT_SESSION_LOG
fi
mkdir -p "$(dirname "$AUTOTORRENT_SESSION_LOG")"
exec > >(tee -a "$AUTOTORRENT_SESSION_LOG") 2>&1
printf '\n[%s] ===== Auto-Torrent session started =====\n' "$(date '+%Y-%m-%d %H:%M:%S %z')"
printf '[SESSION] PID=%s | cwd=%s | command=' "$$" "$BASE_DIR"
printf '%q ' "$@"
printf '\n[SESSION] Log: %s\n' "$AUTOTORRENT_SESSION_LOG"
session_exit_log() {
  local rc=$?
  printf '[%s] ===== Auto-Torrent session ended | exit=%s =====\n' "$(date '+%Y-%m-%d %H:%M:%S %z')" "$rc" >> "$AUTOTORRENT_SESSION_LOG"
}
trap session_exit_log EXIT

show_help() {
  cat <<'USAGE'
Auto-Torrent launcher

Usage:
  ./start.sh                         Open the organised dashboard
  ./start.sh dashboard               Open the organised dashboard
  ./start.sh discover                Choose manga/anime, then run read-only discovery
  ./start.sh manga ...               Run manga workflow commands
  ./start.sh status                  Show project status
  ./start.sh doctor                  Run connectivity and health checks
  ./start.sh settings                View or change settings
  ./start.sh queue ...               Inspect or operate the queue

On normal startup, this launcher offers to fetch and safely fast-forward
the latest origin/main before running Auto-Torrent.
USAGE
}

# Help must remain immediate and must never trigger a network operation.
case "${1:-}" in
  help|--help|-h)
    show_help
    exit 0
    ;;
esac

# A freshly updated launcher re-enters once with this marker so it can
# execute the newly pulled code without asking the same question twice.
if [[ "${!UPDATE_REEXEC_MARKER:-0}" != "1" ]]; then
  if [[ -d "$BASE_DIR/.git" ]] || git -C "$BASE_DIR" rev-parse --git-dir >/dev/null 2>&1; then
    if ! command -v git >/dev/null 2>&1; then
      echo "Warning: Git is unavailable; starting the currently installed version."
    elif [[ "$(git -C "$BASE_DIR" branch --show-current 2>/dev/null || true)" != "main" ]]; then
      echo "Update skipped: this checkout is not on the main branch."
      echo "Current branch: $(git -C "$BASE_DIR" branch --show-current 2>/dev/null || echo detached)"
    elif ! git -C "$BASE_DIR" ls-files --error-unmatch start.sh >/dev/null 2>&1; then
      echo "Update refused: start.sh is not tracked by Git."
      echo "This prevents the launcher from stashing or removing itself."
    else
      printf '\nCheck for and pull the latest %s version before starting? [y/N] ' "$REPO_NAME"
      answer=""
      if [[ -t 0 ]]; then
        read -r answer || answer=""
      fi

      case "$answer" in
        y|Y|yes|YES|Yes)
          echo
          echo "Checking protected runtime directories..."
          protected_dirs=(cache database auth)
          mkdir -p "$BASE_DIR/cache" "$BASE_DIR/database" "$BASE_DIR/auth"

          protection_ok=1
          for dir in "${protected_dirs[@]}"; do
            if ! git -C "$BASE_DIR" check-ignore -q "$dir/.autotorrent-protection-check"; then
              echo "Safety check failed: $dir/ is not ignored by .gitignore." >&2
              protection_ok=0
            fi
          done
          if [[ "$protection_ok" != "1" ]]; then
            echo "Update aborted. No pull was performed." >&2
            exit 1
          fi

          if ! git -C "$BASE_DIR" fetch origin main; then
            echo "Update aborted: could not fetch origin/main." >&2
            exit 1
          fi

          for dir in "${protected_dirs[@]}"; do
            if [[ -n "$(git -C "$BASE_DIR" ls-tree -r --name-only origin/main -- "$dir/")" ]]; then
              echo "Update aborted: origin/main contains tracked files under $dir/." >&2
              echo "Runtime data will not be exposed to or overwritten by this update." >&2
              exit 1
            fi
          done

          if ! git -C "$BASE_DIR" merge-base --is-ancestor HEAD origin/main; then
            echo "Update aborted: local main has commits or history that cannot be fast-forwarded safely." >&2
            echo "No reset, force-pull, or history rewrite was attempted." >&2
            exit 1
          fi

          local_head="$(git -C "$BASE_DIR" rev-parse HEAD)"
          remote_head="$(git -C "$BASE_DIR" rev-parse origin/main)"

          if [[ "$local_head" == "$remote_head" ]]; then
            echo "Already up to date."
          else
            echo "A newer version is available."
            echo "Local:  ${local_head:0:12}"
            echo "Remote: ${remote_head:0:12}"

            # Preserve tracked edits and ordinary untracked files. Git stash -u
            # does not include ignored runtime directories (cache/database/auth).
            if [[ -n "$(git -C "$BASE_DIR" status --porcelain --untracked-files=all)" ]]; then
              echo "Preserving local source changes in a Git stash..."
              if ! git -C "$BASE_DIR" stash push -u -m "Auto-Torrent pre-start update $(date +%Y%m%d-%H%M%S)"; then
                echo "Update aborted: could not safely stash local changes." >&2
                exit 1
              fi
            fi

            echo "Pulling origin/main with fast-forward only..."
            if ! git -C "$BASE_DIR" pull --ff-only origin main; then
              echo "Update failed. The launcher will not start an uncertain code version." >&2
              echo "Any safety stash was left intact; nothing was force-reset." >&2
              exit 1
            fi

            echo "Update complete. Runtime directory sizes:"
            for dir in "${protected_dirs[@]}"; do
              du -sh "$BASE_DIR/$dir" 2>/dev/null || true
            done

            echo "Restarting the updated start.sh before launching Auto-Torrent..."
            exec env AUTOTORRENT_UPDATED_REEXEC=1 bash "$BASE_DIR/start.sh" "$@"
          fi
          ;;
        *)
          echo "Skipping update. Starting the currently installed version."
          ;;
      esac
    fi
  else
    echo "Git checkout not detected; starting the currently installed version."
  fi
fi

# 1. Verify Python 3.10+
if ! command -v python3 >/dev/null 2>&1; then
  echo "Error: python3 is required (3.10+)." >&2
  exit 1
fi
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' || {
  echo "Error: Python 3.10+ is required." >&2
  exit 1
}

# 2. Ensure required directories & tighten auth/secret permissions.
mkdir -p "$BASE_DIR/auth" "$BASE_DIR/lists/manga" "$BASE_DIR/database/manga/state" \
         "$BASE_DIR/cache/torrents" "$BASE_DIR/cache/locks" "$BASE_DIR/cache/logs"
chmod 700 "$BASE_DIR/auth" 2>/dev/null || true
for secret in "$BASE_DIR"/auth/*.key "$BASE_DIR"/auth/*.txt; do
  if [[ -f "$secret" ]]; then
    chmod 600 "$secret" 2>/dev/null || true
  fi
done

# 3. Launch the dashboard by default, or pass CLI subcommands through.
if [[ "$#" -eq 0 ]]; then
  python3 "$BASE_DIR/auto_torrent.py" dashboard
else
  python3 "$BASE_DIR/auto_torrent.py" "$@"
fi
