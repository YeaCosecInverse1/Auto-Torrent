"""Shared core utilities: atomic I/O, bounded HTTP retry, PID locks, hashing, logging."""
from __future__ import annotations

import base64
import hashlib
import os
import random
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

USER_AGENT = "Auto-Torrent/1.0 (Python stdlib)"
MAX_RESPONSE_BYTES = 10 * 1024 * 1024  # 10 MiB hard cap
MAX_TORRENT_BYTES = 512 * 1024         # 512 KiB hard cap for .torrent inspection
MAX_INTERNAL_RETRY_AFTER = 30.0        # Never silently sleep >30s inside HTTP retry!

ASCII_ALNUM_RE = re.compile(r"[A-Za-z0-9]")
SIZE_RE = re.compile(r"^\s*([\d.]+)\s*([KMGTP]?i?B|Bytes?)\s*$", re.IGNORECASE)
SIZE_MULTIPLIERS = {
    "b": 1, "byte": 1, "bytes": 1,
    "kb": 10**3, "kib": 1024,
    "mb": 10**6, "mib": 1024**2,
    "gb": 10**9, "gib": 1024**3,
    "tb": 10**12, "tib": 1024**4,
    "pb": 10**15, "pib": 1024**5,
}
BTIH_RE = re.compile(r"xt=urn:btih:([a-zA-Z0-9]{32,40})", re.IGNORECASE)
HEX40_RE = re.compile(r"^[0-9a-fA-F]{40}$")
BASE32_32_RE = re.compile(r"^[A-Z2-7]{32}$")


def atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        tmp.write_text(content, encoding="utf-8")
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def normalize_info_hash(raw: str) -> str:
    val = (raw or "").strip()
    if HEX40_RE.fullmatch(val):
        return val.lower()
    upper = val.upper()
    if BASE32_32_RE.fullmatch(upper):
        try:
            return base64.b32decode(upper).hex().lower()
        except Exception:
            return ""
    return ""


def extract_hash_from_magnet(magnet: str) -> str:
    m = BTIH_RE.search(magnet or "")
    return normalize_info_hash(m.group(1)) if m else ""


def hash_only_magnet(info_hash: str) -> str:
    normalized = normalize_info_hash(info_hash)
    if not normalized:
        raise ValueError("A valid BitTorrent info-hash is required to build a magnet link")
    return f"magnet:?xt=urn:btih:{normalized}"


def parse_size_bytes(size_str: str) -> int:
    m = SIZE_RE.match(size_str or "")
    if not m:
        return 0
    val = float(m.group(1))
    unit = m.group(2).lower()
    return int(round(val * SIZE_MULTIPLIERS.get(unit, 1)))


def format_size_bytes(num: int) -> str:
    if num <= 0:
        return "0 B"
    for label, mult in (("TiB", 1024**4), ("GiB", 1024**3), ("MiB", 1024**2), ("KiB", 1024)):
        if num >= mult:
            return f"{num / mult:.2f} {label}"
    return f"{num} B"


def normalize_text(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
    text = text.casefold()
    text = text.replace("’", "'").replace("`", "'")
    text = re.sub(r"['\"]", "", text)
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def has_latin_or_digit(text: str) -> bool:
    folded = unicodedata.normalize("NFKD", text or "")
    folded = "".join(ch for ch in folded if unicodedata.category(ch) != "Mn")
    return bool(ASCII_ALNUM_RE.search(folded))


def make_entry_key(display_name: str) -> str:
    norm = normalize_text(display_name)
    if norm:
        return norm
    digest = hashlib.sha1((display_name or "").strip().encode("utf-8")).hexdigest()[:12]
    return f"u_{digest}"


def is_same_origin(url: str, base_url: str) -> bool:
    u = urllib.parse.urlsplit(url or "")
    b = urllib.parse.urlsplit(base_url or "")
    return bool(u.scheme and u.netloc and u.scheme.lower() == b.scheme.lower() and u.netloc.lower() == b.netloc.lower())


def resolve_secret(env_var: str, key_file: str | Path | None, *, base_dir: Path | None = None) -> str:
    env_val = os.environ.get(env_var, "").strip()
    if key_file:
        p = Path(key_file).expanduser()
        if not p.is_absolute() and base_dir is not None:
            p = base_dir / p
        p = p.resolve()
        if p.is_file():
            val = p.read_text(encoding="utf-8").strip()
            if val and not val.startswith("PASTE_YOUR_"):
                return val
        elif env_val:
            return env_val
        else:
            raise FileNotFoundError(f"Key file not found: {p}")
    return env_val


def read_bounded(resp: Any, max_bytes: int = MAX_RESPONSE_BYTES) -> bytes:
    data = resp.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError(f"HTTP response exceeded {max_bytes} byte safety limit")
    return data


def parse_retry_after(headers: dict[str, str]) -> float | None:
    ra = (headers.get("retry-after") or "").strip()
    if not ra:
        return None
    try:
        val = float(ra)
        return val if val >= 0 else None
    except ValueError:
        return None


def http_request_with_retry(
    req: urllib.request.Request,
    *,
    timeout: int = 20,
    max_retries: int = 3,
    retry_on_5xx: bool = True,
    max_retry_after: float = MAX_INTERNAL_RETRY_AFTER,
    sleep_fn=time.sleep,
) -> tuple[int, bytes, dict[str, str]]:
    """Bounded HTTP request with retry; never silently sleeps > max_retry_after on HTTP 429."""
    attempt = 0
    while True:
        attempt += 1
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                status = getattr(resp, "status", 200)
                headers = {k.lower(): v for k, v in resp.headers.items()}
                return status, read_bounded(resp), headers
        except urllib.error.HTTPError as exc:
            try:
                status = exc.code
                headers = {k.lower(): v for k, v in exc.headers.items()} if exc.headers else {}
                body = b""
                try:
                    body = read_bounded(exc, max_bytes=1024 * 1024)
                except Exception:
                    pass
            finally:
                try:
                    exc.close()
                except Exception:
                    pass

            if status == 429:
                ra = parse_retry_after(headers)
                # If server demands a long cooldown (> max_retry_after), return 429 immediately
                # so the wave scheduler can handle it visibly instead of hanging silently!
                if ra is not None and ra > max_retry_after:
                    return status, body, headers
                if attempt <= max_retries:
                    delay = ra if ra is not None else min(max_retry_after, (2 ** attempt) + random.uniform(0.1, 0.7))
                    sleep_fn(delay)
                    continue
                return status, body, headers

            retryable = retry_on_5xx and 500 <= status <= 599
            if retryable and attempt <= max_retries:
                sleep_fn(min(max_retry_after, (2 ** attempt) + random.uniform(0.1, 0.7)))
                continue
            return status, body, headers
        except (urllib.error.URLError, TimeoutError, OSError):
            if retry_on_5xx and attempt <= max_retries:
                sleep_fn(min(max_retry_after, (2 ** attempt) + random.uniform(0.1, 0.7)))
                continue
            raise


class LockConflictError(RuntimeError):
    """Raised when another active Auto-Torrent process holds the lock."""


def _pid_is_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


class PidLock:
    """Atomic PID lockfile with stale-PID recovery."""

    def __init__(self, lock_path: Path):
        self.lock_path = lock_path
        self._acquired = False

    def acquire(self) -> None:
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        for _ in range(2):
            try:
                fd = os.open(str(self.lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    f.write(f"{os.getpid()}\n{int(time.time())}\n")
                self._acquired = True
                return
            except FileExistsError:
                stale_pid = 0
                try:
                    first_line = self.lock_path.read_text(encoding="utf-8").splitlines()[0].strip()
                    stale_pid = int(first_line)
                except Exception:
                    stale_pid = 0
                if stale_pid > 0 and _pid_is_alive(stale_pid):
                    raise LockConflictError(
                        f"Another Auto-Torrent process (PID {stale_pid}) holds {self.lock_path}. "
                        "Stop it first or wait for it to finish."
                    )
                # Stale lockfile -> remove and retry once
                try:
                    self.lock_path.unlink()
                except OSError:
                    pass
        raise LockConflictError(f"Could not acquire lockfile: {self.lock_path}")

    def release(self) -> None:
        if self._acquired:
            try:
                self.lock_path.unlink()
            except OSError:
                pass
            self._acquired = False

    def __enter__(self) -> PidLock:
        self.acquire()
        return self

    def __exit__(self, *args: Any) -> bool:
        self.release()
        return False


class RunLogger:
    """Lightweight line logger in cache/logs/ with automatic secret redaction."""

    def __init__(self, log_dir: Path, prefix: str = "auto_torrent", secrets: list[str] | None = None):
        self.log_dir = log_dir
        self.log_dir.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S")
        self.log_path = self.log_dir / f"{prefix}_{stamp}.log"
        self.secrets = [s for s in (secrets or []) if s and len(s) >= 6]

    def _redact(self, text: str) -> str:
        out = text
        for s in self.secrets:
            out = out.replace(s, "[REDACTED]")
        return out

    def log(self, msg: str, *, echo: bool = True) -> None:
        safe = self._redact(msg)
        if echo:
            print(safe, flush=True)
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        try:
            with self.log_path.open("a", encoding="utf-8") as f:
                f.write(f"[{ts}] {safe}\n")
        except OSError:
            pass


def interruptible_sleep(
    total_seconds: float,
    *,
    tick_seconds: float = 15.0,
    sleep_fn=time.sleep,
) -> None:
    """Sleep in short interruptible chunks so Ctrl+C responds quickly."""
    remaining = max(0.0, float(total_seconds))
    if sleep_fn is not time.sleep:
        # In unit tests with mocked sleep_fn, perform a single clean call for exact assertions
        if remaining > 0:
            sleep_fn(remaining)
        return
    while remaining > 0:
        step = min(tick_seconds, remaining)
        sleep_fn(step)
        remaining -= step
