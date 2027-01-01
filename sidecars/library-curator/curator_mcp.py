#!/usr/bin/env python3
"""Stdlib-only Streamable HTTP MCP sidecar for agent library curation.

Owns read-write access only to CURATOR_ROOT (/data/curated) and promotes files
from CURATOR_DROP_ROOT (/mnt/library-drop) via O_NOFOLLOW, fstat(S_ISREG),
streamed max + 1 bounds, and fresh-inode copies. All writes inside CURATOR_ROOT
run strictly inside an in-process mutation lock while Tor downloads and drop
staging into /tmp run outside the lock.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import ctypes
import errno
import hashlib
import hmac
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
import math
import os
import posixpath
import re
import secrets
import signal
import socket
import ssl
import stat
import sys
import tempfile
import threading
import time
from urllib.parse import urljoin, urlsplit

SERVER_INFO = {"name": "library-curator", "version": "1.0.0"}
_LEGACY_VERSIONS = {"2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"}
_MODERN = "2026-07-28"
_VER_KEY = "io.modelcontextprotocol/protocolVersion"
_LOOPBACK = frozenset({"127.0.0.1", "::1", "localhost"})

# 12 MiB JSON frame cap accommodates up to 10 MiB UTF-8 text in curator_store_text.
_MAX_JSON_BODY = 12 * 1024 * 1024
_MAX_INLINE_TEXT_CAP = 10 * 1024 * 1024
_MAX_REDIRECTS = 10
_MAX_PATH_DEPTH = 16
_MAX_SEGMENT_BYTES = 200
_STREAM_CHUNK = 64 * 1024
_DROP_STATUS_MAX_DEPTH = 4
_DROP_STATUS_MAX_ENTRIES = 200
_RENAME_RETRIES = 3
_RENAME_BACKOFF = (0.05, 0.1, 0.2)
_TRANSIENT_RENAME_ERRNOS = frozenset({
    code for code in (getattr(errno, "ESTALE", None), getattr(errno, "EBUSY", None))
    if code is not None
})

# Union of pinned bibliotheque c181e05 core/ingest.py document formats and
# anymd searchable document formats (bibliotheque silently skips the anymd-only
# extensions during indexing without failing).
DEFAULT_DOC_EXTENSIONS = frozenset({
    ".pdf", ".md", ".markdown", ".txt", ".rst", ".html", ".htm", ".xhtml",
    ".docx", ".odt", ".epub", ".pptx", ".xlsx", ".xls", ".xlsm", ".ods",
    ".csv", ".tsv", ".rtf", ".eml", ".mbox", ".mbx", ".srt", ".vtt",
})
TEXT_EXTENSIONS = frozenset({
    ".md", ".markdown", ".txt", ".rst", ".html", ".htm", ".xhtml",
    ".csv", ".tsv", ".srt", ".vtt",
})
DEFAULT_MEDIA_EXTENSIONS = frozenset({
    ".jpg", ".jpeg", ".png", ".webp",
    ".wav", ".mp3", ".m4a", ".ogg", ".flac", ".aac",
    ".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v",
})

# Mirrors components/network/network.py DENIED so SSRF checks stay closed even
# when SIDECAR_INTEGRATIONS_* grants or shared sidecar ports exist.
DENIED_NETWORKS = tuple(ipaddress.IPv4Network(cidr) for cidr in (
    "0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8",
    "169.254.0.0/16", "172.16.0.0/12", "192.0.0.0/24", "192.0.2.0/24",
    "192.88.99.0/24", "192.168.0.0/16", "198.18.0.0/15",
    "198.51.100.0/24", "203.0.113.0/24", "224.0.0.0/3",
))

_EXT_RE = re.compile(r"^\.[a-z0-9]{1,16}\Z")
_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}\Z")
_DNS_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\Z")

_O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_O_DIRECTORY = getattr(os, "O_DIRECTORY", 0)
_O_NONBLOCK = getattr(os, "O_NONBLOCK", 0)
_PR_SET_DUMPABLE = 4
_RENAME_NOREPLACE = 1


class CuratorError(Exception):
    """Structured tool error with stable code and safe detail payload."""

    def __init__(self, code: str, message: str, detail: dict | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.detail = dict(detail) if detail else {}

    def to_payload(self) -> dict:
        out = {"status": "error", "code": self.code, "message": self.message}
        out.update(self.detail)
        return out


def set_non_dumpable() -> None:
    """Disable process dumpability on Linux so /proc/self/environ is root-owned."""
    if not sys.platform.startswith("linux"):
        return
    libc = ctypes.CDLL(None, use_errno=True)
    libc.prctl.argtypes = [
        ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong,
    ]
    libc.prctl.restype = ctypes.c_int
    ctypes.set_errno(0)
    if libc.prctl(_PR_SET_DUMPABLE, 0, 0, 0, 0) != 0:
        err = ctypes.get_errno()
        raise RuntimeError(f"prctl(PR_SET_DUMPABLE, 0) failed with errno {err}")


def _glibc_renameat2():
    if not sys.platform.startswith("linux"):
        return None
    libc = ctypes.CDLL(None, use_errno=True)
    fn = getattr(libc, "renameat2", None)
    if fn is None:
        return None
    fn.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    fn.restype = ctypes.c_int
    return fn


_RENAMEAT2 = _glibc_renameat2()


def _parse_bool_env(env: dict[str, str], name: str, default: bool) -> bool:
    raw = env.get(name)
    if raw is None:
        return default
    val = raw.strip().lower()
    if not val:
        raise ValueError(f"{name} must be true or false.")
    if val in ("1", "true", "yes", "on"):
        return True
    if val in ("0", "false", "no", "off"):
        return False
    raise ValueError(f"{name} must be true or false.")


def _parse_positive_int_env(env: dict[str, str], name: str, default: int, *, maximum: int | None = None) -> int:
    raw = env.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw.strip())
    except ValueError:
        raise ValueError(f"{name} must be a positive integer.") from None
    if value <= 0 or (maximum is not None and value > maximum):
        raise ValueError(f"{name} is out of allowed range.")
    return value


def _parse_positive_float_env(env: dict[str, str], name: str, default: float) -> float:
    raw = env.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = float(raw.strip())
    except ValueError:
        raise ValueError(f"{name} must be a finite positive number.") from None
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be a finite positive number.")
    return value


def _parse_extensions(raw: str) -> frozenset[str]:
    exts: set[str] = set()
    for token in raw.split(","):
        item = token.strip().lower()
        if not item or not _EXT_RE.match(item):
            raise ValueError(
                "CURATOR_ALLOWED_EXTENSIONS must be a comma-separated list of extensions such as .pdf,.md,.txt."
            )
        exts.add(item)
    if not exts:
        raise ValueError("CURATOR_ALLOWED_EXTENSIONS must not be empty when set.")
    return frozenset(exts)


_LIBRARY_BASE_PREFIX = "/data/library"
_LIBRARY_PREFIX_ENV = "PRIVATE_HERMES_CURATOR_LIBRARY_PREFIX"


def _validate_path_segments(parts: list[str], *, field: str) -> tuple[str, ...]:
    for seg in parts:
        if not seg or seg in (".", "..") or seg.startswith("."):
            raise CuratorError("invalid_path", f"{field} contains a disallowed segment.")
        try:
            seg_bytes = seg.encode("utf-8")
        except UnicodeEncodeError:
            raise CuratorError("invalid_path", f"{field} contains invalid UTF-8 characters.") from None
        if len(seg_bytes) > _MAX_SEGMENT_BYTES:
            raise CuratorError(
                "invalid_path",
                f"{field} segment exceeds {_MAX_SEGMENT_BYTES} UTF-8 bytes.",
            )
    return tuple(parts)


def validate_relpath(raw: object, *, field: str = "path", allow_empty: bool = False) -> tuple[str, ...]:
    """Validate a relative POSIX path and return its path segments."""
    if not isinstance(raw, str):
        raise CuratorError("invalid_path", f"{field} must be a string.")
    if not raw:
        if allow_empty:
            return ()
        raise CuratorError("invalid_path", f"{field} must not be empty.")
    if "\x00" in raw or "\\" in raw:
        raise CuratorError("invalid_path", f"{field} contains forbidden path characters.")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in raw):
        raise CuratorError("invalid_path", f"{field} contains control characters.")
    if raw.startswith("/") or raw.endswith("/"):
        raise CuratorError("invalid_path", f"{field} must be a relative path without leading or trailing slashes.")
    parts = raw.split("/")
    if len(parts) > _MAX_PATH_DEPTH:
        raise CuratorError("invalid_path", f"{field} exceeds maximum depth of {_MAX_PATH_DEPTH}.")
    return _validate_path_segments(parts, field=field)


def validate_library_prefix(raw: str | None) -> tuple[str, tuple[str, ...]]:
    """Validate PRIVATE_HERMES_CURATOR_LIBRARY_PREFIX and return (prefix, subpath_parts)."""
    if raw is None or raw == "":
        return "", ()
    if raw == _LIBRARY_BASE_PREFIX:
        return _LIBRARY_BASE_PREFIX, ()
    if not raw.startswith(f"{_LIBRARY_BASE_PREFIX}/"):
        raise ValueError(
            f"{_LIBRARY_PREFIX_ENV} must be empty, '{_LIBRARY_BASE_PREFIX}', "
            f"or '{_LIBRARY_BASE_PREFIX}/<subpath>'."
        )
    sub = raw[len(_LIBRARY_BASE_PREFIX) + 1 :]
    try:
        sub_parts = validate_relpath(sub, field=_LIBRARY_PREFIX_ENV)
    except CuratorError as exc:
        raise ValueError(exc.message) from None
    return f"{_LIBRARY_BASE_PREFIX}/{'/'.join(sub_parts)}", sub_parts


def validate_sha256(raw: object, *, field: str = "expected_sha256") -> str:
    if not isinstance(raw, str) or not _SHA256_RE.match(raw):
        raise CuratorError("invalid_argument", f"{field} must be a 64-character hex SHA-256 digest.")
    return raw.lower()


def _require_non_symlink_dir(path: str, env_name: str) -> str:
    if not path or not path.startswith("/") or "\x00" in path:
        raise ValueError(f"{env_name} must be an absolute directory path.")
    try:
        st = os.lstat(path)
    except OSError as exc:
        raise ValueError(f"{env_name} is not accessible: {exc.strerror or type(exc).__name__}") from None
    if not stat.S_ISDIR(st.st_mode):
        raise ValueError(f"{env_name} must be a real directory, not a symlink or file.")
    return os.path.normpath(path)


_KNOWN_CURATOR_ENV_KEYS = frozenset({
    "CURATOR_DOCS_DIR",
    "CURATOR_HTTP_HOST",
    "CURATOR_HTTP_PORT",
    "CURATOR_HTTP_TOKEN",
    "CURATOR_ROOT",
    "CURATOR_DROP_ROOT",
    "CURATOR_ALLOW_REORG",
    "CURATOR_MAX_FILE_MB",
    "CURATOR_FETCH_TIMEOUT",
    "CURATOR_ALLOW_MEDIA",
    "CURATOR_ALLOWED_EXTENSIONS",
})


@dataclass(frozen=True)
class CuratorConfig:
    host: str
    port: int
    token: str
    curated_root: str
    drop_root: str
    library_prefix: str
    library_subpath_parts: tuple[str, ...]
    allow_reorg: bool
    max_file_mb: int
    max_file_bytes: int
    max_text_bytes: int
    fetch_timeout: float
    allowed_extensions: frozenset[str]
    text_extensions: frozenset[str]
    tmp_dir: str = "/tmp"

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> "CuratorConfig":
        src = os.environ if env is None else env
        unknown = sorted(k for k in src if k.startswith("CURATOR_") and k not in _KNOWN_CURATOR_ENV_KEYS)
        if unknown:
            raise ValueError(f"Unrecognized CURATOR_* configuration key(s): {', '.join(unknown)}.")
        host = (src.get("CURATOR_HTTP_HOST") or "127.0.0.1").strip()
        if not host or any(ch in host for ch in ("\r", "\n", "\x00", " ", "/")):
            raise ValueError("CURATOR_HTTP_HOST is invalid.")
        port = _parse_positive_int_env(src, "CURATOR_HTTP_PORT", 8602, maximum=65535)
        token = (src.get("CURATOR_HTTP_TOKEN") or "").strip()
        if any(ch in token for ch in ("\r", "\n", "\x00")):
            raise ValueError("CURATOR_HTTP_TOKEN contains invalid control characters.")
        if host not in _LOOPBACK and not token:
            raise ValueError("CURATOR_HTTP_TOKEN is required for non-loopback CURATOR_HTTP_HOST.")
        curated_root = _require_non_symlink_dir(
            (src.get("CURATOR_ROOT") or "/data/curated").strip(), "CURATOR_ROOT"
        )
        drop_root = _require_non_symlink_dir(
            (src.get("CURATOR_DROP_ROOT") or "/mnt/library-drop").strip(), "CURATOR_DROP_ROOT"
        )
        library_prefix, library_subpath_parts = validate_library_prefix(src.get(_LIBRARY_PREFIX_ENV))
        allow_reorg = _parse_bool_env(src, "CURATOR_ALLOW_REORG", True)
        max_file_mb = _parse_positive_int_env(src, "CURATOR_MAX_FILE_MB", 250)
        max_file_bytes = max_file_mb * 1024 * 1024
        max_text_bytes = min(_MAX_INLINE_TEXT_CAP, max_file_bytes)
        fetch_timeout = _parse_positive_float_env(src, "CURATOR_FETCH_TIMEOUT", 120.0)
        allow_media = _parse_bool_env(src, "CURATOR_ALLOW_MEDIA", False)
        raw_exts = (src.get("CURATOR_ALLOWED_EXTENSIONS") or "").strip()
        if allow_media and raw_exts:
            raise ValueError("CURATOR_ALLOW_MEDIA=true cannot be combined with CURATOR_ALLOWED_EXTENSIONS.")
        if raw_exts:
            allowed_extensions = _parse_extensions(raw_exts)
        elif allow_media:
            allowed_extensions = DEFAULT_DOC_EXTENSIONS | DEFAULT_MEDIA_EXTENSIONS
        else:
            allowed_extensions = DEFAULT_DOC_EXTENSIONS
        text_extensions = allowed_extensions & TEXT_EXTENSIONS
        return cls(
            host=host,
            port=port,
            token=token,
            curated_root=curated_root,
            drop_root=drop_root,
            library_prefix=library_prefix,
            library_subpath_parts=library_subpath_parts,
            allow_reorg=allow_reorg,
            max_file_mb=max_file_mb,
            max_file_bytes=max_file_bytes,
            max_text_bytes=max_text_bytes,
            fetch_timeout=fetch_timeout,
            allowed_extensions=allowed_extensions,
            text_extensions=text_extensions,
            tmp_dir="/tmp",
        )

    def format_path(self, internal_rel: str) -> str:
        if not self.library_prefix:
            return internal_rel
        return f"{self.library_prefix}/{internal_rel}" if internal_rel else self.library_prefix

    def resolve_library_path(
        self, raw: object, *, field: str = "path", allow_empty: bool = False
    ) -> tuple[str, ...]:
        """Validate a user/agent library path and return segments internal to curated_root."""
        if not isinstance(raw, str):
            raise CuratorError("invalid_path", f"{field} must be a string.")
        if not raw:
            if allow_empty:
                return ()
            raise CuratorError("invalid_path", f"{field} must not be empty.")
        if "\x00" in raw or "\\" in raw:
            raise CuratorError("invalid_path", f"{field} contains forbidden path characters.")
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in raw):
            raise CuratorError("invalid_path", f"{field} contains control characters.")

        is_abs = raw.startswith("/")
        if allow_empty:
            if raw == "/":
                raise CuratorError("invalid_path", f"{field} must not be '/'.")
            cleaned = raw[:-1] if raw.endswith("/") else raw
        else:
            if raw.endswith("/"):
                raise CuratorError("invalid_path", f"{field} must not end with '/'.")
            cleaned = raw

        raw_parts = cleaned[1:].split("/") if is_abs else cleaned.split("/")
        if len(raw_parts) > 2 + 2 * _MAX_PATH_DEPTH:
            raise CuratorError("invalid_path", f"{field} exceeds maximum depth of {_MAX_PATH_DEPTH}.")
        parts = _validate_path_segments(raw_parts, field=field)

        if not self.library_prefix:
            if is_abs:
                raise CuratorError(
                    "invalid_path",
                    f"{field} must be a relative path without leading slashes.",
                )
            if len(parts) > _MAX_PATH_DEPTH:
                raise CuratorError("invalid_path", f"{field} exceeds maximum depth of {_MAX_PATH_DEPTH}.")
            return parts

        expected = ("data", "library", *self.library_subpath_parts) if is_abs else self.library_subpath_parts
        if len(parts) < len(expected) or parts[: len(expected)] != expected:
            if self.library_subpath_parts:
                sub = "/".join(self.library_subpath_parts)
                sample_dir = "docs" if self.library_subpath_parts[-1] == "notes" else "notes"
                if allow_empty:
                    msg = (
                        f"{field} must be '{self.library_prefix}' or '{sub}' or start with"
                        f" '{self.library_prefix}/' or '{sub}/' (bare paths without '{sub}'"
                        " are rejected)."
                    )
                else:
                    msg = (
                        f"{field} must start with '{self.library_prefix}/' or '{sub}/'"
                        f" (for example '{self.library_prefix}/{sample_dir}/a.md'; bare paths"
                        f" without '{sub}/' are rejected)."
                    )
            else:
                msg = (
                    f"{field} must be inside writable root {self.library_prefix}"
                    f" (use '{self.library_prefix}/...' or a path relative to /data/library)."
                )
            raise CuratorError(
                "outside_writable_root",
                msg,
                {"writable_root": self.library_prefix},
            )
        internal = parts[len(expected) :]
        if not internal and not allow_empty:
            raise CuratorError(
                "invalid_path",
                f"{field} must name a path inside writable root {self.library_prefix}.",
            )
        if len(internal) > _MAX_PATH_DEPTH:
            raise CuratorError("invalid_path", f"{field} exceeds maximum depth of {_MAX_PATH_DEPTH}.")
        return internal


def _open_root_dir(path: str) -> int:
    return os.open(path, os.O_RDONLY | _O_DIRECTORY | _O_NOFOLLOW)


_FSYNC_DIR_IGNORED_ERRNOS = frozenset(
    code
    for name in ("EINVAL", "EBADF", "EROFS", "EOPNOTSUPP", "ENOTSUP", "ENOSYS")
    if (code := getattr(errno, name, None)) is not None
)


def _fsync_dir(dir_fd: int) -> None:
    try:
        os.fsync(dir_fd)
    except OSError as exc:
        if exc.errno not in _FSYNC_DIR_IGNORED_ERRNOS:
            raise


def _open_dir_chain(
    root_fd: int,
    segments: tuple[str, ...],
    *,
    create: bool = False,
) -> tuple[int, list[tuple[tuple[str, ...], str]]]:
    """Open a chain of subdirectories under root_fd using O_DIRECTORY | O_NOFOLLOW.

    Returns (leaf_dir_fd, created_dirs) where leaf_dir_fd must be closed by the
    caller (always a distinct fd from root_fd) and created_dirs records newly
    created directories for rollback on failure.
    """
    cur_fd = os.dup(root_fd)
    created: list[tuple[tuple[str, ...], str]] = []
    try:
        for idx, seg in enumerate(segments):
            try:
                nxt = os.open(seg, os.O_RDONLY | _O_DIRECTORY | _O_NOFOLLOW, dir_fd=cur_fd)
            except FileNotFoundError:
                if not create:
                    raise
                try:
                    os.mkdir(seg, 0o777, dir_fd=cur_fd)
                    created.append((segments[:idx], seg))
                    _fsync_dir(cur_fd)
                except FileExistsError:
                    pass
                nxt = os.open(seg, os.O_RDONLY | _O_DIRECTORY | _O_NOFOLLOW, dir_fd=cur_fd)
            os.close(cur_fd)
            cur_fd = nxt
        return cur_fd, created
    except Exception:
        os.close(cur_fd)
        _rollback_created_dirs(root_fd, created)
        raise


def _rollback_created_dirs(root_fd: int, created: list[tuple[tuple[str, ...], str]]) -> None:
    for parent_segs, seg in reversed(created):
        pfd = None
        try:
            pfd, _ = _open_dir_chain(root_fd, parent_segs, create=False)
            os.rmdir(seg, dir_fd=pfd)
            _fsync_dir(pfd)
        except OSError:
            pass
        finally:
            if pfd is not None:
                os.close(pfd)


def _prune_empty_parents(root_fd: int, parent_segments: tuple[str, ...]) -> None:
    """Remove empty parent directories within root_fd, stopping at root_fd."""
    for depth in range(len(parent_segments), 0, -1):
        grandparent_segs = parent_segments[: depth - 1]
        leaf = parent_segments[depth - 1]
        gp_fd = None
        try:
            gp_fd, _ = _open_dir_chain(root_fd, grandparent_segs, create=False)
            os.rmdir(leaf, dir_fd=gp_fd)
            _fsync_dir(gp_fd)
        except OSError:
            break
        finally:
            if gp_fd is not None:
                os.close(gp_fd)


def _open_regular_fd(parent_fd: int, leaf: str) -> tuple[int, os.stat_result]:
    fd = os.open(leaf, os.O_RDONLY | _O_NOFOLLOW | _O_NONBLOCK, dir_fd=parent_fd)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise CuratorError("not_regular_file", "Target must be a regular file.")
        return fd, st
    except Exception:
        os.close(fd)
        raise


def _hash_fd(fd: int, *, rewind: bool = False) -> tuple[str, int]:
    if rewind:
        os.lseek(fd, 0, os.SEEK_SET)
    digest = hashlib.sha256()
    total = 0
    while True:
        chunk = os.read(fd, _STREAM_CHUNK)
        if not chunk:
            break
        digest.update(chunk)
        total += len(chunk)
    return digest.hexdigest(), total


def _stream_fd_to_tmp(src_fd: int, tmp_dir: str, max_bytes: int) -> tuple[str, str, int]:
    """Stream src_fd to a private file in tmp_dir with fail-closed max + 1 cap."""
    fd, tmp_path = tempfile.mkstemp(prefix="curator-stage-", dir=tmp_dir)
    digest = hashlib.sha256()
    total = 0
    try:
        with os.fdopen(fd, "wb") as out:
            while True:
                to_read = min(_STREAM_CHUNK, max_bytes + 1 - total)
                chunk = os.read(src_fd, to_read)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise CuratorError(
                        "file_too_large",
                        f"File exceeds configured maximum size ({max_bytes} bytes).",
                    )
                digest.update(chunk)
                out.write(chunk)
        return tmp_path, digest.hexdigest(), total
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def _stage_into_curated(parent_fd: int, *, tmp_path: str | None = None, raw_bytes: bytes | None = None) -> str:
    """Create a fresh inode .ingest-<8hex>.tmp inside parent_fd with mode 0666 (umask applies)."""
    for _ in range(16):
        name = f".ingest-{secrets.token_hex(4)}.tmp"
        try:
            out_fd = os.open(
                name,
                os.O_CREAT | os.O_EXCL | os.O_WRONLY | _O_NOFOLLOW,
                0o666,
                dir_fd=parent_fd,
            )
            break
        except FileExistsError:
            continue
    else:
        raise CuratorError("io_error", "Could not allocate staging filename.")
    try:
        with os.fdopen(out_fd, "wb") as out:
            if raw_bytes is not None:
                out.write(raw_bytes)
            elif tmp_path is not None:
                with open(tmp_path, "rb") as reader:
                    while True:
                        chunk = reader.read(_STREAM_CHUNK)
                        if not chunk:
                            break
                        out.write(chunk)
            else:
                raise ValueError("Missing staging source.")
            out.flush()
            os.fsync(out.fileno())
        return name
    except Exception:
        try:
            os.unlink(name, dir_fd=parent_fd)
        except OSError:
            pass
        raise


def _copy_fd_into_curated(src_fd: int, dst_parent_fd: int, dst_name: str) -> None:
    """Rewind src_fd and stream-copy it into a fresh inode dst_name under dst_parent_fd."""
    os.lseek(src_fd, 0, os.SEEK_SET)
    out_fd = os.open(
        dst_name,
        os.O_CREAT | os.O_EXCL | os.O_WRONLY | _O_NOFOLLOW,
        0o666,
        dir_fd=dst_parent_fd,
    )
    try:
        with os.fdopen(out_fd, "wb") as out:
            while True:
                chunk = os.read(src_fd, _STREAM_CHUNK)
                if not chunk:
                    break
                out.write(chunk)
            out.flush()
            os.fsync(out.fileno())
    except Exception:
        try:
            os.unlink(dst_name, dir_fd=dst_parent_fd)
        except OSError:
            pass
        raise


def _rename_noreplace(
    src_dir_fd: int,
    src_name: str,
    dst_dir_fd: int,
    dst_name: str,
    *,
    renameat2_fn=None,
) -> None:
    """Atomically rename without overwriting dst (using glibc renameat2 on Linux)."""
    fn = _RENAMEAT2 if renameat2_fn is None else renameat2_fn
    src_b = os.fsencode(src_name)
    dst_b = os.fsencode(dst_name)
    use_fallback = fn is None
    for attempt in range(_RENAME_RETRIES):
        if not use_fallback:
            ctypes.set_errno(0)
            rc = fn(src_dir_fd, src_b, dst_dir_fd, dst_b, _RENAME_NOREPLACE)
            if rc == 0:
                return
            err = ctypes.get_errno()
            if err == errno.EEXIST:
                raise FileExistsError(err, os.strerror(err), dst_name)
            if err in (errno.ENOSYS, errno.EINVAL, getattr(errno, "EOPNOTSUPP", errno.ENOSYS)):
                use_fallback = True
            elif err in _TRANSIENT_RENAME_ERRNOS and attempt + 1 < _RENAME_RETRIES:
                time.sleep(_RENAME_BACKOFF[attempt])
                continue
            else:
                raise OSError(err, os.strerror(err))
        if use_fallback:
            try:
                os.lstat(dst_name, dir_fd=dst_dir_fd)
            except FileNotFoundError:
                pass
            else:
                raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), dst_name)
            try:
                os.rename(src_name, dst_name, src_dir_fd=src_dir_fd, dst_dir_fd=dst_dir_fd)
                return
            except OSError as exc:
                if exc.errno in _TRANSIENT_RENAME_ERRNOS and attempt + 1 < _RENAME_RETRIES:
                    time.sleep(_RENAME_BACKOFF[attempt])
                    continue
                raise


def _replace_with_retry(src_dir_fd: int, src_name: str, dst_dir_fd: int, dst_name: str) -> None:
    for attempt in range(_RENAME_RETRIES):
        try:
            os.replace(src_name, dst_name, src_dir_fd=src_dir_fd, dst_dir_fd=dst_dir_fd)
            return
        except OSError as exc:
            if exc.errno in _TRANSIENT_RENAME_ERRNOS and attempt + 1 < _RENAME_RETRIES:
                time.sleep(_RENAME_BACKOFF[attempt])
                continue
            raise


def _unlink_verified_drop(
    parent_fd: int, leaf_name: str, dev: int, ino: int, size: int, mtime_ns: int
) -> bool:
    try:
        st = os.lstat(leaf_name, dir_fd=parent_fd)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    if (
        stat.S_ISREG(st.st_mode)
        and st.st_dev == dev
        and st.st_ino == ino
        and st.st_size == size
        and st.st_mtime_ns == mtime_ns
    ):
        try:
            os.unlink(leaf_name, dir_fd=parent_fd)
            return True
        except FileNotFoundError:
            return True
        except OSError:
            return False
    return False


def _check_subtree_depth(parent_fd: int, name: str, max_rel_depth: int) -> None:
    """Verify no entry under directory `name` exceeds `max_rel_depth` levels deep."""
    root_fd = os.open(name, os.O_RDONLY | _O_DIRECTORY | _O_NOFOLLOW, dir_fd=parent_fd)
    try:
        def _walk(dir_fd: int, rel_depth: int) -> None:
            with os.scandir(dir_fd) as entries:
                for entry in entries:
                    if rel_depth > max_rel_depth:
                        raise CuratorError(
                            "invalid_path",
                            f"Moving directory would exceed maximum path depth of {_MAX_PATH_DEPTH}.",
                        )
                    st = entry.stat(follow_symlinks=False)
                    if stat.S_ISDIR(st.st_mode):
                        sub_fd = None
                        try:
                            sub_fd = os.open(
                                entry.name,
                                os.O_RDONLY | _O_DIRECTORY | _O_NOFOLLOW,
                                dir_fd=dir_fd,
                            )
                            _walk(sub_fd, rel_depth + 1)
                        except OSError as exc:
                            if exc.errno == errno.ELOOP:
                                continue
                            raise
                        finally:
                            if sub_fd is not None:
                                os.close(sub_fd)

        _walk(root_fd, 1)
    finally:
        os.close(root_fd)


def _open_or_create_trash_stamp_dir(curated_fd: int) -> tuple[int, str]:
    """Open /data/curated/.trash and allocate a collision-free <utc-stamp[-n]> dir."""
    try:
        trash_fd = os.open(".trash", os.O_RDONLY | _O_DIRECTORY | _O_NOFOLLOW, dir_fd=curated_fd)
    except FileNotFoundError:
        try:
            os.mkdir(".trash", 0o777, dir_fd=curated_fd)
            _fsync_dir(curated_fd)
        except FileExistsError:
            pass
        trash_fd = os.open(".trash", os.O_RDONLY | _O_DIRECTORY | _O_NOFOLLOW, dir_fd=curated_fd)
    try:
        base_stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        for idx in range(0, 1000):
            stamp = base_stamp if idx == 0 else f"{base_stamp}-{idx}"
            try:
                os.mkdir(stamp, 0o777, dir_fd=trash_fd)
                _fsync_dir(trash_fd)
                stamp_fd = os.open(stamp, os.O_RDONLY | _O_DIRECTORY | _O_NOFOLLOW, dir_fd=trash_fd)
                return stamp_fd, stamp
            except FileExistsError:
                continue
        raise CuratorError("io_error", "Could not allocate collision-free .trash timestamp directory.")
    finally:
        os.close(trash_fd)


def _is_public_ipv4(ip_text: str) -> bool:
    try:
        addr = ipaddress.IPv4Address(ip_text)
    except ValueError:
        return False
    if not addr.is_global:
        return False
    return not any(addr in net for net in DENIED_NETWORKS)


def parse_public_url(url: object) -> tuple[str, str, int, str, str]:
    """Parse and validate a public HTTP(S) URL, rejecting private and alternate forms."""
    if not isinstance(url, str) or not url or any(ord(c) <= 32 or ord(c) >= 127 or c == "\\" for c in url):
        raise CuratorError("invalid_url", "URL must be a valid encoded public HTTP(S) URL.")
    try:
        parsed = urlsplit(url)
        host = parsed.hostname
        port = parsed.port
        if port is None:
            port = 443 if parsed.scheme == "https" else 80
        if (
            parsed.scheme not in ("http", "https")
            or not host
            or parsed.username is not None
            or parsed.password is not None
            or parsed.fragment
            or parsed.netloc.endswith(":")
            or not 1 <= port <= 65535
        ):
            raise ValueError()
        host = host.lower().rstrip(".")
        if not host:
            raise ValueError()
        # Reject alternate numeric IP encodings (hex, octal, decimal) and non-global literals.
        last_label = host.split(".")[-1]
        if last_label.isdigit() or last_label.startswith("0x") or host.startswith("0x"):
            addr = ipaddress.IPv4Address(host)
            if str(addr) != host or not _is_public_ipv4(host):
                raise ValueError()
        elif (
            len(host) > 253
            or "." not in host
            or host == "localhost"
            or host.endswith((".local", ".localhost", ".onion"))
            or any(not _DNS_LABEL_RE.match(label) for label in host.split("."))
        ):
            raise ValueError()
    except ValueError:
        raise CuratorError("invalid_url", "URL must use a public HTTP(S) host.") from None
    default_port = 443 if parsed.scheme == "https" else 80
    authority = host if port == default_port else f"{host}:{port}"
    target = parsed.path or "/"
    if parsed.query:
        target += "?" + parsed.query
    return parsed.scheme, host, port, authority, target


def resolve_public_ipv4(host: str, port: int, *, getaddrinfo_fn=socket.getaddrinfo) -> list[str]:
    try:
        answers = getaddrinfo_fn(host, port, socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP)
    except OSError:
        raise CuratorError("fetch_failed", "DNS resolution failed for URL host.") from None
    addresses = list(dict.fromkeys(ans[4][0] for ans in answers))
    if not addresses or any(not _is_public_ipv4(ip) for ip in addresses):
        raise CuratorError("ssrf_blocked", "URL host resolved to a non-public IPv4 address.")
    return addresses


def _open_pinned_http(
    parts: tuple[str, str, int, str, str],
    timeout: float,
    *,
    getaddrinfo_fn=socket.getaddrinfo,
    connect_fn=None,
) -> tuple[http.client.HTTPConnection, http.client.HTTPResponse]:
    scheme, host, port, authority, target = parts
    addresses = resolve_public_ipv4(host, port, getaddrinfo_fn=getaddrinfo_fn)
    last_err: Exception | None = None
    for address in addresses:
        if connect_fn is not None:
            return connect_fn(scheme, host, address, port, authority, target, timeout)
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        conn = http.client.HTTPConnection(host, port, timeout=timeout)
        try:
            sock.connect((address, port))
            if scheme == "https":
                sock = ssl.create_default_context().wrap_socket(sock, server_hostname=host)
            conn.sock = sock
            conn.putrequest("GET", target, skip_host=True, skip_accept_encoding=True)
            conn.putheader("Host", authority)
            conn.putheader("Accept-Encoding", "identity")
            conn.putheader("User-Agent", f"{SERVER_INFO['name']}/{SERVER_INFO['version']}")
            conn.putheader("Connection", "close")
            conn.endheaders()
            return conn, conn.getresponse()
        except (OSError, http.client.HTTPException) as exc:
            try:
                sock.close()
            except OSError:
                pass
            conn.close()
            last_err = exc
    raise CuratorError("fetch_failed", f"Could not connect to remote host: {type(last_err).__name__}")


def fetch_url_to_tmp(
    url: str,
    *,
    tmp_dir: str,
    max_bytes: int,
    timeout: float,
    getaddrinfo_fn=socket.getaddrinfo,
    connect_fn=None,
) -> tuple[str, str, int]:
    """Download a public HTTP(S) URL to a private file in tmp_dir with strict SSRF and size checks."""
    current = url
    for _hop in range(_MAX_REDIRECTS + 1):
        parts = parse_public_url(current)
        conn, resp = _open_pinned_http(
            parts, timeout, getaddrinfo_fn=getaddrinfo_fn, connect_fn=connect_fn
        )
        try:
            status = resp.status
            if status in (301, 302, 303, 307, 308):
                location = (resp.getheader("Location") or "").strip()
                if not location:
                    raise CuratorError("fetch_failed", "Remote server returned redirect without Location.")
                if _hop >= _MAX_REDIRECTS:
                    raise CuratorError("fetch_failed", f"Exceeded maximum redirect limit ({_MAX_REDIRECTS}).")
                try:
                    current = urljoin(current, location)
                except ValueError:
                    raise CuratorError("invalid_url", "Remote server returned a malformed redirect URL.") from None
                continue
            if status != 200:
                raise CuratorError("fetch_failed", f"Remote server returned HTTP {status}.")
            encoding = (resp.getheader("Content-Encoding") or "").strip().lower()
            if encoding and encoding != "identity":
                raise CuratorError("unsupported_encoding", "Compressed HTTP Content-Encoding is not accepted.")
            raw_cl = resp.getheader("Content-Length")
            expected_len: int | None = None
            if raw_cl is not None and raw_cl.strip():
                try:
                    expected_len = int(raw_cl.strip())
                except ValueError:
                    raise CuratorError("fetch_failed", "Remote server returned invalid Content-Length.") from None
                if expected_len < 0:
                    raise CuratorError("fetch_failed", "Remote server returned negative Content-Length.")
                if expected_len > max_bytes:
                    raise CuratorError(
                        "file_too_large",
                        f"Remote file exceeds configured maximum size ({max_bytes} bytes).",
                    )
            fd, tmp_path = tempfile.mkstemp(prefix="curator-fetch-", dir=tmp_dir)
            digest = hashlib.sha256()
            total = 0
            try:
                with os.fdopen(fd, "wb") as out:
                    while True:
                        to_read = min(_STREAM_CHUNK, max_bytes + 1 - total)
                        try:
                            chunk = resp.read(to_read)
                        except http.client.IncompleteRead:
                            raise CuratorError(
                                "fetch_truncated",
                                "Remote transfer ended before chunked response completed.",
                            ) from None
                        except (OSError, http.client.HTTPException) as exc:
                            raise CuratorError(
                                "fetch_failed",
                                f"Remote transfer failed: {type(exc).__name__}",
                            ) from None
                        if not chunk:
                            break
                        total += len(chunk)
                        if total > max_bytes:
                            raise CuratorError(
                                "file_too_large",
                                f"Remote file exceeds configured maximum size ({max_bytes} bytes).",
                            )
                        digest.update(chunk)
                        out.write(chunk)
                if expected_len is not None and total != expected_len:
                    raise CuratorError(
                        "fetch_truncated",
                        "Remote transfer ended before Content-Length bytes were received.",
                    )
                return tmp_path, digest.hexdigest(), total
            except Exception:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
                raise
        finally:
            try:
                resp.close()
            except Exception:
                pass
            try:
                conn.close()
            except Exception:
                pass
    raise CuratorError("fetch_failed", "Redirect loop limit exceeded.")


class CuratorService:
    """Thread-safe implementation of all library-curator MCP tools."""

    def __init__(
        self,
        config: CuratorConfig,
        *,
        getaddrinfo_fn=socket.getaddrinfo,
        connect_fn=None,
        renameat2_fn=None,
    ):
        self.config = config
        self._lock = threading.Lock()
        self._getaddrinfo_fn = getaddrinfo_fn
        self._connect_fn = connect_fn
        self._renameat2_fn = renameat2_fn

    def _require_reorg(self) -> None:
        if not self.config.allow_reorg:
            raise CuratorError(
                "reorg_disabled",
                "Reorganization tools are disabled (CURATOR_ALLOW_REORG=false).",
            )

    def _check_ext(self, relpath: str, *, text_only: bool = False) -> None:
        ext = posixpath.splitext(relpath)[1].lower()
        allowed = self.config.text_extensions if text_only else self.config.allowed_extensions
        if not ext or ext not in allowed:
            label = "text" if text_only else "configured"
            raise CuratorError(
                "disallowed_extension",
                f"Extension {ext or '(none)'!r} is not in the {label} allowlist.",
            )

    def _result_with_path(self, payload: dict, relpath: str) -> dict:
        out = dict(payload)
        out["path"] = self.config.format_path(relpath)
        return out

    def _publish_new_locked(
        self,
        curated_fd: int,
        dst_parts: tuple[str, ...],
        sha256: str,
        size: int,
        *,
        tmp_path: str | None = None,
        raw_bytes: bytes | None = None,
    ) -> tuple[str, dict]:
        """Publish a new file inside curated_fd while self._lock is held.

        Returns (status, result_dict) where status is 'created' or 'unchanged'.
        Raises CuratorError('conflict', ...) if dst exists with different content.
        """
        relpath = "/".join(dst_parts)
        pub_path = self.config.format_path(relpath)
        parent_parts, leaf = dst_parts[:-1], dst_parts[-1]

        # Check existing destination without creating missing directories first.
        existing_parent_fd = None
        try:
            existing_parent_fd, _ = _open_dir_chain(curated_fd, parent_parts, create=False)
            try:
                st = os.lstat(leaf, dir_fd=existing_parent_fd)
            except FileNotFoundError:
                st = None
            if st is not None:
                if not stat.S_ISREG(st.st_mode):
                    raise CuratorError(
                        "conflict",
                        "Destination already exists as a directory or special file.",
                        {"path": pub_path},
                    )
                ef_fd, ef_st = _open_regular_fd(existing_parent_fd, leaf)
                try:
                    existing_sha, existing_size = _hash_fd(ef_fd)
                finally:
                    os.close(ef_fd)
                if hmac.compare_digest(existing_sha, sha256):
                    return "unchanged", self._result_with_path(
                        {"status": "unchanged", "size": existing_size, "sha256": existing_sha},
                        relpath,
                    )
                detail = {"path": pub_path, "existing_sha256": existing_sha, "existing_size": existing_size}
                raise CuratorError(
                    "conflict",
                    "Destination already exists with different content; choose a new path or use curator_replace.",
                    detail,
                )
        except FileNotFoundError:
            pass
        finally:
            if existing_parent_fd is not None:
                os.close(existing_parent_fd)

        parent_fd, created_dirs = _open_dir_chain(curated_fd, parent_parts, create=True)
        tmp_name = None
        try:
            tmp_name = _stage_into_curated(parent_fd, tmp_path=tmp_path, raw_bytes=raw_bytes)
            try:
                _rename_noreplace(
                    parent_fd, tmp_name, parent_fd, leaf, renameat2_fn=self._renameat2_fn
                )
                tmp_name = None
            except FileExistsError:
                raise CuratorError(
                    "conflict",
                    "Destination appeared concurrently; retry or choose a new path.",
                    {"path": pub_path},
                ) from None
            _fsync_dir(parent_fd)
            return "created", self._result_with_path(
                {"status": "created", "size": size, "sha256": sha256},
                relpath,
            )
        except Exception:
            if tmp_name is not None:
                try:
                    os.unlink(tmp_name, dir_fd=parent_fd)
                except OSError:
                    pass
            os.close(parent_fd)
            parent_fd = None
            _rollback_created_dirs(curated_fd, created_dirs)
            raise
        finally:
            if parent_fd is not None:
                os.close(parent_fd)

    def tool_list(
        self,
        path_prefix: str | None = None,
        depth: int = 1,
        limit: int = 200,
        offset: int = 0,
        include_sha256: bool = False,
    ) -> dict:
        if isinstance(depth, bool) or not isinstance(depth, int) or not 1 <= depth <= 6:
            raise CuratorError("invalid_argument", "depth must be an integer between 1 and 6.")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000:
            raise CuratorError("invalid_argument", "limit must be an integer between 1 and 1000.")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise CuratorError("invalid_argument", "offset must be a non-negative integer.")
        if not isinstance(include_sha256, bool):
            raise CuratorError("invalid_argument", "include_sha256 must be a boolean.")

        prefix_parts: tuple[str, ...] = ()
        if path_prefix is not None and path_prefix != "":
            prefix_parts = self.config.resolve_library_path(
                path_prefix, field="path_prefix", allow_empty=True
            )

        base_path = self.config.format_path("/".join(prefix_parts))
        curated_fd = _open_root_dir(self.config.curated_root)
        try:
            try:
                start_fd, _ = _open_dir_chain(curated_fd, prefix_parts, create=False)
            except FileNotFoundError:
                return {
                    "base": base_path,
                    "depth": depth,
                    "offset": offset,
                    "next_offset": None,
                    "directories": [],
                    "files": [],
                    "total_directories": 0,
                    "total_files": 0,
                    "truncated": False,
                }
            except NotADirectoryError:
                raise CuratorError("invalid_path", "path_prefix must name a directory.") from None
            except OSError as exc:
                if exc.errno == errno.ELOOP:
                    raise CuratorError("symlink_rejected", "path_prefix must not traverse symlinks.") from None
                raise
            try:
                dir_counts: dict[str, int] = {}
                files: list[tuple[tuple[str, ...], dict]] = []

                def _walk(dir_fd: int, rel_prefix: tuple[str, ...], level: int) -> int:
                    entries = sorted(os.listdir(dir_fd))
                    total_under = 0
                    for name in entries:
                        if name.startswith("."):
                            continue
                        try:
                            st = os.lstat(name, dir_fd=dir_fd)
                        except OSError:
                            continue
                        if stat.S_ISLNK(st.st_mode):
                            continue
                        rel_parts = (*rel_prefix, name)
                        rel = "/".join(rel_parts)
                        if stat.S_ISDIR(st.st_mode):
                            if level < _MAX_PATH_DEPTH:
                                sub_fd = None
                                try:
                                    sub_fd = os.open(
                                        name, os.O_RDONLY | _O_DIRECTORY | _O_NOFOLLOW, dir_fd=dir_fd
                                    )
                                    sub_count = _walk(sub_fd, rel_parts, level + 1)
                                except OSError:
                                    continue
                                finally:
                                    if sub_fd is not None:
                                        os.close(sub_fd)
                                total_under += sub_count
                                if level <= depth:
                                    dir_counts[rel] = sub_count
                        elif stat.S_ISREG(st.st_mode):
                            total_under += 1
                            if level <= depth:
                                item = {
                                    "path": self.config.format_path(rel),
                                    "size": st.st_size,
                                    "mtime": int(st.st_mtime),
                                }
                                files.append((rel_parts, item))
                    return total_under

                _walk(start_fd, prefix_parts, 1)
            finally:
                os.close(start_fd)

            sorted_dirs = sorted(dir_counts)
            files.sort(key=lambda pair: pair[1]["path"])
            total_dirs = len(sorted_dirs)
            total_files = len(files)
            dir_start = min(offset, total_dirs)
            dir_end = min(offset + limit, total_dirs)
            shown_dirs = [
                {"path": self.config.format_path(d), "file_count": dir_counts[d]}
                for d in sorted_dirs[dir_start:dir_end]
            ]
            remaining = limit - len(shown_dirs)
            file_start = max(0, offset - total_dirs)
            selected_file_pairs = files[file_start: file_start + remaining] if remaining > 0 else []
            selected_count = len(shown_dirs) + len(selected_file_pairs)
            if include_sha256:
                shown_files = []
                for parts, item in selected_file_pairs:
                    pfd = None
                    ffd = None
                    try:
                        pfd, _ = _open_dir_chain(curated_fd, parts[:-1], create=False)
                        ffd, st = _open_regular_fd(pfd, parts[-1])
                        sha, actual_size = _hash_fd(ffd)
                        item["sha256"] = sha
                        item["size"] = actual_size
                        item["mtime"] = int(st.st_mtime)
                        shown_files.append(item)
                    except (OSError, CuratorError):
                        continue
                    finally:
                        if ffd is not None:
                            os.close(ffd)
                        if pfd is not None:
                            os.close(pfd)
            else:
                shown_files = [item for _, item in selected_file_pairs]
        finally:
            os.close(curated_fd)

        total_entries = total_dirs + total_files
        truncated = (offset + selected_count) < total_entries
        next_offset = (offset + selected_count) if truncated else None
        return {
            "base": base_path,
            "depth": depth,
            "offset": offset,
            "next_offset": next_offset,
            "directories": shown_dirs,
            "files": shown_files,
            "total_directories": total_dirs,
            "total_files": total_files,
            "truncated": truncated,
        }

    def tool_store_text(self, dst: str, content: str) -> dict:
        dst_parts = self.config.resolve_library_path(dst, field="dst")
        relpath = "/".join(dst_parts)
        self._check_ext(relpath, text_only=True)
        if not isinstance(content, str):
            raise CuratorError("invalid_argument", "content must be a string.")
        try:
            raw = content.encode("utf-8")
        except UnicodeEncodeError:
            raise CuratorError("invalid_argument", "content contains invalid UTF-8 characters.") from None
        if len(raw) > self.config.max_text_bytes:
            raise CuratorError(
                "file_too_large",
                f"Text content exceeds maximum inline size ({self.config.max_text_bytes} bytes).",
            )
        sha256 = hashlib.sha256(raw).hexdigest()
        with self._lock:
            curated_fd = _open_root_dir(self.config.curated_root)
            try:
                _status, result = self._publish_new_locked(
                    curated_fd, dst_parts, sha256, len(raw), raw_bytes=raw
                )
                return result
            finally:
                os.close(curated_fd)

    def tool_promote(self, drop_path: str, dst: str) -> dict:
        drop_parts = validate_relpath(drop_path, field="drop_path")
        dst_parts = self.config.resolve_library_path(dst, field="dst")
        relpath = "/".join(dst_parts)
        self._check_ext(relpath, text_only=False)

        drop_root_fd = _open_root_dir(self.config.drop_root)
        drop_parent_fd = None
        tmp_path = None
        try:
            try:
                drop_parent_fd, _ = _open_dir_chain(drop_root_fd, drop_parts[:-1], create=False)
                src_fd, src_st = _open_regular_fd(drop_parent_fd, drop_parts[-1])
            except FileNotFoundError:
                raise CuratorError("not_found", "Source file not found in /mnt/library-drop.") from None
            except OSError as exc:
                if exc.errno == errno.ELOOP:
                    raise CuratorError("symlink_rejected", "Symlinks in /mnt/library-drop are forbidden.") from None
                raise CuratorError("not_regular_file", "Source in /mnt/library-drop must be a regular file.") from None
            try:
                tmp_path, sha256, size = _stream_fd_to_tmp(
                    src_fd, self.config.tmp_dir, self.config.max_file_bytes
                )
            finally:
                os.close(src_fd)

            with self._lock:
                curated_fd = _open_root_dir(self.config.curated_root)
                try:
                    status, result = self._publish_new_locked(
                        curated_fd, dst_parts, sha256, size, tmp_path=tmp_path
                    )
                finally:
                    os.close(curated_fd)
            if status in ("created", "unchanged"):
                unlinked = _unlink_verified_drop(
                    drop_parent_fd,
                    drop_parts[-1],
                    src_st.st_dev,
                    src_st.st_ino,
                    src_st.st_size,
                    src_st.st_mtime_ns,
                )
                result["drop_unlinked"] = unlinked
                if not unlinked:
                    result["warning"] = (
                        "Curated file committed, but /mnt/library-drop source was not removed "
                        "(changed concurrently or directory is not writable)."
                    )
            return result
        finally:
            if tmp_path is not None:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
            if drop_parent_fd is not None:
                os.close(drop_parent_fd)
            os.close(drop_root_fd)

    def tool_fetch_url(self, url: str, dst: str) -> dict:
        dst_parts = self.config.resolve_library_path(dst, field="dst")
        relpath = "/".join(dst_parts)
        self._check_ext(relpath, text_only=False)
        parse_public_url(url)

        tmp_path = None
        try:
            tmp_path, sha256, size = fetch_url_to_tmp(
                url,
                tmp_dir=self.config.tmp_dir,
                max_bytes=self.config.max_file_bytes,
                timeout=self.config.fetch_timeout,
                getaddrinfo_fn=self._getaddrinfo_fn,
                connect_fn=self._connect_fn,
            )
            with self._lock:
                curated_fd = _open_root_dir(self.config.curated_root)
                try:
                    _status, result = self._publish_new_locked(
                        curated_fd, dst_parts, sha256, size, tmp_path=tmp_path
                    )
                    return result
                finally:
                    os.close(curated_fd)
        finally:
            if tmp_path is not None:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass

    def tool_move(self, src: str, dst: str, expected_sha256: str | None = None) -> dict:
        self._require_reorg()
        src_parts = self.config.resolve_library_path(src, field="src")
        dst_parts = self.config.resolve_library_path(dst, field="dst")
        src_rel = "/".join(src_parts)
        dst_rel = "/".join(dst_parts)
        src_pub = self.config.format_path(src_rel)
        dst_pub = self.config.format_path(dst_rel)
        if src_parts == dst_parts:
            raise CuratorError("invalid_argument", "src and dst must be different paths.")
        expected_hash = validate_sha256(expected_sha256) if expected_sha256 is not None else None

        with self._lock:
            curated_fd = _open_root_dir(self.config.curated_root)
            src_parent_fd = None
            dst_parent_fd = None
            created_dirs: list[tuple[tuple[str, ...], str]] = []
            try:
                try:
                    src_parent_fd, _ = _open_dir_chain(curated_fd, src_parts[:-1], create=False)
                    src_st = os.lstat(src_parts[-1], dir_fd=src_parent_fd)
                except FileNotFoundError:
                    raise CuratorError("not_found", "Source path not found in curated library.") from None
                except OSError as exc:
                    if exc.errno == errno.ELOOP:
                        raise CuratorError("symlink_rejected", "Symlinks cannot be moved.") from None
                    raise

                if stat.S_ISLNK(src_st.st_mode):
                    raise CuratorError("symlink_rejected", "Symlinks cannot be moved.")
                is_dir = stat.S_ISDIR(src_st.st_mode)
                is_reg = stat.S_ISREG(src_st.st_mode)
                if not (is_dir or is_reg):
                    raise CuratorError("not_regular_file", "Only regular files and directories can be moved.")

                moved_sha = None
                if is_dir:
                    if expected_hash is not None:
                        raise CuratorError(
                            "invalid_argument",
                            "expected_sha256 is only supported for file moves, not directory moves.",
                        )
                    if len(dst_parts) > len(src_parts) and dst_parts[: len(src_parts)] == src_parts:
                        raise CuratorError(
                            "invalid_path",
                            "Cannot move a directory inside itself.",
                        )
                    _check_subtree_depth(
                        src_parent_fd,
                        src_parts[-1],
                        _MAX_PATH_DEPTH - len(dst_parts),
                    )
                else:
                    self._check_ext(dst_rel, text_only=False)
                    if expected_hash is not None:
                        sfd, _ = _open_regular_fd(src_parent_fd, src_parts[-1])
                        try:
                            actual_sha, _ = _hash_fd(sfd)
                        finally:
                            os.close(sfd)
                        if not hmac.compare_digest(actual_sha, expected_hash):
                            raise CuratorError(
                                "sha256_mismatch",
                                "Source file SHA-256 does not match expected_sha256.",
                                {"path": src_pub, "actual_sha256": actual_sha},
                            )
                        moved_sha = actual_sha

                # Pre-flight destination check before creating any parent directories.
                existing_dst_parent = None
                try:
                    existing_dst_parent, _ = _open_dir_chain(curated_fd, dst_parts[:-1], create=False)
                    try:
                        os.lstat(dst_parts[-1], dir_fd=existing_dst_parent)
                    except FileNotFoundError:
                        pass
                    else:
                        raise CuratorError(
                            "conflict",
                            "Destination path already exists.",
                            {"path": dst_pub},
                        )
                except FileNotFoundError:
                    pass
                finally:
                    if existing_dst_parent is not None:
                        os.close(existing_dst_parent)

                dst_parent_fd, created_dirs = _open_dir_chain(curated_fd, dst_parts[:-1], create=True)
                try:
                    _rename_noreplace(
                        src_parent_fd,
                        src_parts[-1],
                        dst_parent_fd,
                        dst_parts[-1],
                        renameat2_fn=self._renameat2_fn,
                    )
                except FileExistsError:
                    os.close(dst_parent_fd)
                    dst_parent_fd = None
                    _rollback_created_dirs(curated_fd, created_dirs)
                    raise CuratorError(
                        "conflict",
                        "Destination path already exists.",
                        {"path": dst_pub},
                    ) from None
                except Exception:
                    os.close(dst_parent_fd)
                    dst_parent_fd = None
                    _rollback_created_dirs(curated_fd, created_dirs)
                    raise

                _fsync_dir(src_parent_fd)
                _fsync_dir(dst_parent_fd)
                os.close(src_parent_fd)
                src_parent_fd = None
                os.close(dst_parent_fd)
                dst_parent_fd = None
                _prune_empty_parents(curated_fd, src_parts[:-1])

                payload = {
                    "status": "moved",
                    "kind": "directory" if is_dir else "file",
                    "src": src_pub,
                }
                if moved_sha is not None:
                    payload["sha256"] = moved_sha
                return self._result_with_path(payload, dst_rel)
            finally:
                if src_parent_fd is not None:
                    os.close(src_parent_fd)
                if dst_parent_fd is not None:
                    os.close(dst_parent_fd)
                os.close(curated_fd)

    def tool_replace(
        self,
        dst: str,
        expected_sha256: str,
        drop_path: str | None = None,
        content: str | None = None,
    ) -> dict:
        self._require_reorg()
        dst_parts = self.config.resolve_library_path(dst, field="dst")
        relpath = "/".join(dst_parts)
        pub_path = self.config.format_path(relpath)
        expected_hash = validate_sha256(expected_sha256)
        has_drop = drop_path is not None
        has_content = content is not None
        if has_drop == has_content:
            raise CuratorError(
                "invalid_argument",
                "Provide exactly one of drop_path or content for curator_replace.",
            )

        drop_root_fd = None
        drop_parent_fd = None
        drop_leaf = None
        drop_dev = drop_ino = drop_size = drop_mtime_ns = 0
        tmp_path = None
        raw_bytes = None
        try:
            if has_content:
                self._check_ext(relpath, text_only=True)
                if not isinstance(content, str):
                    raise CuratorError("invalid_argument", "content must be a string.")
                try:
                    raw_bytes = content.encode("utf-8")
                except UnicodeEncodeError:
                    raise CuratorError("invalid_argument", "content contains invalid UTF-8 characters.") from None
                if len(raw_bytes) > self.config.max_text_bytes:
                    raise CuratorError(
                        "file_too_large",
                        f"Text content exceeds maximum inline size ({self.config.max_text_bytes} bytes).",
                    )
                new_sha = hashlib.sha256(raw_bytes).hexdigest()
                new_size = len(raw_bytes)
            else:
                self._check_ext(relpath, text_only=False)
                drop_parts = validate_relpath(drop_path, field="drop_path")
                drop_leaf = drop_parts[-1]
                drop_root_fd = _open_root_dir(self.config.drop_root)
                try:
                    drop_parent_fd, _ = _open_dir_chain(drop_root_fd, drop_parts[:-1], create=False)
                    src_fd, src_st = _open_regular_fd(drop_parent_fd, drop_leaf)
                except FileNotFoundError:
                    raise CuratorError("not_found", "Source file not found in /mnt/library-drop.") from None
                except OSError as exc:
                    if exc.errno == errno.ELOOP:
                        raise CuratorError("symlink_rejected", "Symlinks in /mnt/library-drop are forbidden.") from None
                    raise CuratorError(
                        "not_regular_file", "Source in /mnt/library-drop must be a regular file."
                    ) from None
                drop_dev, drop_ino = src_st.st_dev, src_st.st_ino
                drop_size, drop_mtime_ns = src_st.st_size, src_st.st_mtime_ns
                try:
                    tmp_path, new_sha, new_size = _stream_fd_to_tmp(
                        src_fd, self.config.tmp_dir, self.config.max_file_bytes
                    )
                finally:
                    os.close(src_fd)

            with self._lock:
                curated_fd = _open_root_dir(self.config.curated_root)
                dst_parent_fd = None
                dst_fd = None
                stamp_fd = None
                archive_parent_fd = None
                tmp_name = None
                try:
                    try:
                        dst_parent_fd, _ = _open_dir_chain(curated_fd, dst_parts[:-1], create=False)
                        dst_fd, _ = _open_regular_fd(dst_parent_fd, dst_parts[-1])
                    except FileNotFoundError:
                        raise CuratorError("not_found", "Target file not found in curated library.") from None
                    except OSError as exc:
                        if exc.errno == errno.ELOOP:
                            raise CuratorError("symlink_rejected", "Symlinks cannot be replaced.") from None
                        raise

                    actual_sha, _ = _hash_fd(dst_fd)
                    if not hmac.compare_digest(actual_sha, expected_hash):
                        raise CuratorError(
                            "sha256_mismatch",
                            "Target file SHA-256 does not match expected_sha256.",
                            {"path": pub_path, "actual_sha256": actual_sha},
                        )

                    tmp_name = _stage_into_curated(dst_parent_fd, tmp_path=tmp_path, raw_bytes=raw_bytes)
                    stamp_fd, stamp = _open_or_create_trash_stamp_dir(curated_fd)
                    archive_parent_fd, _ = _open_dir_chain(stamp_fd, dst_parts[:-1], create=True)
                    _copy_fd_into_curated(dst_fd, archive_parent_fd, dst_parts[-1])
                    _fsync_dir(archive_parent_fd)
                    os.close(dst_fd)
                    dst_fd = None

                    _replace_with_retry(dst_parent_fd, tmp_name, dst_parent_fd, dst_parts[-1])
                    tmp_name = None
                    _fsync_dir(dst_parent_fd)
                    trash_path = self.config.format_path(f".trash/{stamp}/{relpath}")
                except Exception:
                    if tmp_name is not None and dst_parent_fd is not None:
                        try:
                            os.unlink(tmp_name, dir_fd=dst_parent_fd)
                        except OSError:
                            pass
                    raise
                finally:
                    if dst_fd is not None:
                        os.close(dst_fd)
                    if archive_parent_fd is not None:
                        os.close(archive_parent_fd)
                    if stamp_fd is not None:
                        os.close(stamp_fd)
                    if dst_parent_fd is not None:
                        os.close(dst_parent_fd)
                    os.close(curated_fd)

            payload = {
                "status": "replaced",
                "size": new_size,
                "sha256": new_sha,
                "previous_sha256": actual_sha,
                "trash_path": trash_path,
            }
            if has_drop and drop_parent_fd is not None and drop_leaf is not None:
                unlinked = _unlink_verified_drop(
                    drop_parent_fd,
                    drop_leaf,
                    drop_dev,
                    drop_ino,
                    drop_size,
                    drop_mtime_ns,
                )
                payload["drop_unlinked"] = unlinked
                if not unlinked:
                    payload["warning"] = (
                        "Curated file committed, but /mnt/library-drop source was not removed "
                        "(changed concurrently or directory is not writable)."
                    )

            return self._result_with_path(payload, relpath)
        finally:
            if tmp_path is not None:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
            if drop_parent_fd is not None:
                os.close(drop_parent_fd)
            if drop_root_fd is not None:
                os.close(drop_root_fd)

    def tool_archive(self, src: str, expected_sha256: str | None = None) -> dict:
        self._require_reorg()
        src_parts = self.config.resolve_library_path(src, field="src")
        relpath = "/".join(src_parts)
        pub_path = self.config.format_path(relpath)
        expected_hash = validate_sha256(expected_sha256) if expected_sha256 is not None else None

        with self._lock:
            curated_fd = _open_root_dir(self.config.curated_root)
            src_parent_fd = None
            stamp_fd = None
            archive_parent_fd = None
            try:
                try:
                    src_parent_fd, _ = _open_dir_chain(curated_fd, src_parts[:-1], create=False)
                    src_st = os.lstat(src_parts[-1], dir_fd=src_parent_fd)
                except FileNotFoundError:
                    raise CuratorError("not_found", "Source path not found in curated library.") from None
                except OSError as exc:
                    if exc.errno == errno.ELOOP:
                        raise CuratorError("symlink_rejected", "Symlinks cannot be archived.") from None
                    raise

                if stat.S_ISLNK(src_st.st_mode):
                    raise CuratorError("symlink_rejected", "Symlinks cannot be archived.")
                is_dir = stat.S_ISDIR(src_st.st_mode)
                is_reg = stat.S_ISREG(src_st.st_mode)
                if not (is_dir or is_reg):
                    raise CuratorError("not_regular_file", "Only regular files and directories can be archived.")

                if is_dir and expected_hash is not None:
                    raise CuratorError(
                        "invalid_argument",
                        "expected_sha256 is only supported for file archives, not directory archives.",
                    )
                if is_reg and expected_hash is not None:
                    sfd, _ = _open_regular_fd(src_parent_fd, src_parts[-1])
                    try:
                        actual_sha, _ = _hash_fd(sfd)
                    finally:
                        os.close(sfd)
                    if not hmac.compare_digest(actual_sha, expected_hash):
                        raise CuratorError(
                            "sha256_mismatch",
                            "Source file SHA-256 does not match expected_sha256.",
                            {"path": pub_path, "actual_sha256": actual_sha},
                        )

                stamp_fd, stamp = _open_or_create_trash_stamp_dir(curated_fd)
                archive_parent_fd, _ = _open_dir_chain(stamp_fd, src_parts[:-1], create=True)
                _rename_noreplace(
                    src_parent_fd,
                    src_parts[-1],
                    archive_parent_fd,
                    src_parts[-1],
                    renameat2_fn=self._renameat2_fn,
                )
                _fsync_dir(src_parent_fd)
                _fsync_dir(archive_parent_fd)
                os.close(src_parent_fd)
                src_parent_fd = None
                _prune_empty_parents(curated_fd, src_parts[:-1])
                return {
                    "status": "archived",
                    "kind": "directory" if is_dir else "file",
                    "path": pub_path,
                    "trash_path": self.config.format_path(f".trash/{stamp}/{relpath}"),
                }
            finally:
                if archive_parent_fd is not None:
                    os.close(archive_parent_fd)
                if stamp_fd is not None:
                    os.close(stamp_fd)
                if src_parent_fd is not None:
                    os.close(src_parent_fd)
                os.close(curated_fd)

    def tool_status(self) -> dict:
        pending = 0
        scanned = 0
        truncated = False
        drop_fd = _open_root_dir(self.config.drop_root)
        try:
            def _scan(dir_fd: int, depth: int) -> None:
                nonlocal pending, scanned, truncated
                try:
                    with os.scandir(dir_fd) as entries:
                        for entry in entries:
                            if scanned >= _DROP_STATUS_MAX_ENTRIES:
                                truncated = True
                                return
                            scanned += 1
                            name = entry.name
                            if name.startswith("."):
                                continue
                            try:
                                st = entry.stat(follow_symlinks=False)
                            except OSError:
                                continue
                            if stat.S_ISLNK(st.st_mode):
                                continue
                            if stat.S_ISREG(st.st_mode):
                                pending += 1
                            elif stat.S_ISDIR(st.st_mode):
                                if depth < _DROP_STATUS_MAX_DEPTH:
                                    sub_fd = None
                                    try:
                                        sub_fd = os.open(
                                            name,
                                            os.O_RDONLY | _O_DIRECTORY | _O_NOFOLLOW,
                                            dir_fd=dir_fd,
                                        )
                                        _scan(sub_fd, depth + 1)
                                    except OSError:
                                        pass
                                    finally:
                                        if sub_fd is not None:
                                            os.close(sub_fd)
                                else:
                                    truncated = True
                except OSError:
                    return

            _scan(drop_fd, 1)
        finally:
            os.close(drop_fd)

        return {
            "writable_root": self.config.library_prefix or None,
            "allow_reorg": self.config.allow_reorg,
            "max_file_mb": self.config.max_file_mb,
            "max_text_bytes": self.config.max_text_bytes,
            "allowed_extensions": sorted(self.config.allowed_extensions),
            "text_extensions": sorted(self.config.text_extensions),
            "drop_pending_count": pending,
            "drop_scan_truncated": truncated,
        }


def _instructions(cfg: CuratorConfig) -> str:
    if cfg.library_prefix:
        if cfg.library_subpath_parts:
            sub = "/".join(cfg.library_subpath_parts)
            sample_dir = "docs" if cfg.library_subpath_parts[-1] == "notes" else "notes"
            path_hint = (
                f" Writable root is {cfg.library_prefix}. Every library path argument"
                f" (dst, src, and path_prefix; not drop_path) must start with"
                f" '{cfg.library_prefix}/' or '{sub}/' (for example"
                f" '{cfg.library_prefix}/{sample_dir}/a.md'; bare paths like 'a.md' or"
                f" '/data/library/a.md' are rejected); returned paths match bibliotheque"
                " and anymd directly."
            )
        else:
            path_hint = (
                f" Writable root is {cfg.library_prefix}. Use paths under {cfg.library_prefix}/..."
                " (or relative to /data/library); returned paths match bibliotheque and anymd"
                " directly."
            )
        trash_hint = f"{cfg.library_prefix}/.trash/"
    else:
        path_hint = " Use relative paths inside the standalone curated library."
        trash_hint = ".trash/"
    reorg = (
        " Reorganization tools (curator_move, curator_replace, curator_archive) are enabled;"
        f" archived and replaced files move into {trash_hint}."
        if cfg.allow_reorg
        else " Append-only mode is active (CURATOR_ALLOW_REORG=false)."
    )
    return (
        "Curated document library manager. Use curator_fetch_url for public HTTP(S) documents,"
        " curator_store_text for Markdown or text notes, and curator_promote for files staged in"
        f" /mnt/library-drop.{path_hint}{reorg}"
    )


def build_tool_table(service: CuratorService) -> list[tuple[str, str, object, dict, list[str]]]:
    cfg = service.config
    if cfg.library_prefix:
        if cfg.library_subpath_parts:
            sub = "/".join(cfg.library_subpath_parts)
            sample_dir = "docs" if cfg.library_subpath_parts[-1] == "notes" else "notes"
            path_scope = f"starting with '{cfg.library_prefix}/' or '{sub}/'"
            prefix_desc = (
                f"optional folder prefix ('{cfg.library_prefix}', '{sub}', or {path_scope};"
                " omit for root)"
            )
            dst_desc = (
                f"destination path {path_scope} (e.g. '{cfg.library_prefix}/papers/a.pdf';"
                f" do not omit '{sub}/')"
            )
            text_dst_desc = (
                f"destination path {path_scope} with an allowed text extension"
                f" (e.g. '{cfg.library_prefix}/{sample_dir}/a.md'; do not omit '{sub}/')"
            )
            src_desc = f"source file or directory path {path_scope} (do not omit '{sub}/')"
            replace_dst_desc = f"destination file path {path_scope} (do not omit '{sub}/')"
        else:
            path_scope = f"under {cfg.library_prefix} (or relative to /data/library)"
            prefix_desc = f"optional folder prefix {path_scope}"
            dst_desc = f"destination path {path_scope}"
            text_dst_desc = f"destination path {path_scope} with an allowed text extension"
            src_desc = f"source file or directory path {path_scope}"
            replace_dst_desc = f"destination file path {path_scope}"
        trash_loc = f"{cfg.library_prefix}/.trash/<utc-stamp>/..."
    else:
        prefix_desc = "optional relative folder prefix"
        dst_desc = "relative destination path inside curated library"
        text_dst_desc = "relative destination path with an allowed text extension"
        src_desc = "relative source file or directory path"
        replace_dst_desc = "relative destination file path"
        trash_loc = ".trash/<utc-stamp>/..."
    tools = [
        (
            "curator_list",
            "List directories and files in the curated library (metadata-only by default;"
            " set include_sha256=true only when hashes are needed).",
            service.tool_list,
            {
                "path_prefix": {"type": "string", "description": prefix_desc},
                "depth": {"type": "integer", "default": 1, "minimum": 1, "maximum": 6},
                "limit": {"type": "integer", "default": 200, "minimum": 1, "maximum": 1000},
                "offset": {"type": "integer", "default": 0, "minimum": 0},
                "include_sha256": {"type": "boolean", "default": False},
            },
            [],
        ),
        (
            "curator_fetch_url",
            "Fetch a public HTTP(S) document over Tor and save it into the curated library"
            " (auto-creating missing parent directories; rejects conflicts without overwriting).",
            service.tool_fetch_url,
            {
                "url": {"type": "string", "description": "public HTTP(S) URL to download"},
                "dst": {"type": "string", "description": dst_desc},
            },
            ["url", "dst"],
        ),
        (
            "curator_store_text",
            "Store a UTF-8 text or Markdown document directly into the curated library"
            " (auto-creating missing parent directories; rejects conflicts without overwriting).",
            service.tool_store_text,
            {
                "dst": {"type": "string", "description": text_dst_desc},
                "content": {"type": "string", "description": "UTF-8 text content"},
            },
            ["dst", "content"],
        ),
        (
            "curator_promote",
            "Promote a regular file staged in /mnt/library-drop into the curated library"
            " (auto-creating missing parent directories, copying to a fresh inode, and removing"
            " the drop file on success).",
            service.tool_promote,
            {
                "drop_path": {"type": "string", "description": "relative path inside /mnt/library-drop"},
                "dst": {"type": "string", "description": dst_desc},
            },
            ["drop_path", "dst"],
        ),
        (
            "curator_status",
            "Report curated library configuration, allowed extensions, and bounded pending drop count.",
            service.tool_status,
            {},
            [],
        ),
    ]
    if cfg.allow_reorg:
        tools.extend([
            (
                "curator_move",
                "Move or rename a file or directory within the curated library"
                " (auto-creating missing destination parents; never overwrites an existing target).",
                service.tool_move,
                {
                    "src": {"type": "string", "description": src_desc},
                    "dst": {"type": "string", "description": dst_desc},
                    "expected_sha256": {
                        "type": "string",
                        "description": "optional 64-char hex SHA-256 guard for file moves only",
                    },
                },
                ["src", "dst"],
            ),
            (
                "curator_replace",
                "Compare-and-swap replace an existing file in the curated library using expected_sha256"
                f" and either drop_path or content, archiving the previous version to {trash_loc}.",
                service.tool_replace,
                {
                    "dst": {"type": "string", "description": replace_dst_desc},
                    "expected_sha256": {"type": "string", "description": "required 64-char hex SHA-256 of existing file"},
                    "drop_path": {"type": "string", "description": "relative source path in /mnt/library-drop"},
                    "content": {"type": "string", "description": "inline UTF-8 text replacement"},
                },
                ["dst", "expected_sha256"],
            ),
            (
                "curator_archive",
                f"Soft-delete a file or directory by moving it into {trash_loc}.",
                service.tool_archive,
                {
                    "src": {"type": "string", "description": src_desc},
                    "expected_sha256": {
                        "type": "string",
                        "description": "optional 64-char hex SHA-256 guard for file archives only",
                    },
                },
                ["src"],
            ),
        ])
    return tools


class MCPRouter:
    """Stateless JSON-RPC 2.0 MCP router."""

    def __init__(self, service: CuratorService):
        self.service = service
        table = build_tool_table(service)
        self.schemas = [
            {
                "name": name,
                "description": desc,
                "inputSchema": {"type": "object", "properties": params, "required": req},
            }
            for name, desc, _fn, params, req in table
        ]
        self.handlers = {name: (fn, set(params)) for name, _d, fn, params, _r in table}

    @staticmethod
    def _tool_result(payload: dict, *, is_error: bool, modern: bool) -> dict:
        res: dict = {"content": [{"type": "text", "text": json.dumps(payload)}]}
        if is_error:
            res["isError"] = True
        if modern:
            res["resultType"] = "complete"
        return res

    def route(self, req: dict) -> dict | None:
        method = req.get("method")
        rid = req.get("id")
        meta = (req.get("params") or {}).get("_meta") if isinstance(req.get("params"), dict) else None
        ver = meta.get(_VER_KEY) if isinstance(meta, dict) else None
        if ver is not None and ver != _MODERN:
            if rid is None:
                return None
            return {
                "jsonrpc": "2.0",
                "id": rid,
                "error": {
                    "code": -32022,
                    "message": "Unsupported protocol version",
                    "data": {"requested": ver, "supported": [_MODERN]},
                },
            }
        modern = ver == _MODERN

        if method == "server/discover":
            if rid is None:
                return None
            return {
                "jsonrpc": "2.0",
                "id": rid,
                "result": {
                    "resultType": "complete",
                    "supportedVersions": [_MODERN],
                    "capabilities": {"tools": {}},
                    "_meta": {"io.modelcontextprotocol/serverInfo": SERVER_INFO},
                    "instructions": _instructions(self.service.config),
                    "cacheScope": "public",
                    "ttlMs": 3600000,
                },
            }
        if method == "initialize":
            params = req.get("params") if isinstance(req.get("params"), dict) else {}
            requested = params.get("protocolVersion")
            reply = requested if (isinstance(requested, str) and requested in _LEGACY_VERSIONS) else "2024-11-05"
            return {
                "jsonrpc": "2.0",
                "id": rid,
                "result": {
                    "protocolVersion": reply,
                    "capabilities": {"tools": {}},
                    "serverInfo": SERVER_INFO,
                    "instructions": _instructions(self.service.config),
                },
            }
        if method == "notifications/initialized":
            return None
        if method == "ping":
            return {"jsonrpc": "2.0", "id": rid, "result": {"resultType": "complete"} if modern else {}}
        if method == "tools/list":
            res: dict = {"tools": self.schemas}
            if modern:
                res["resultType"] = "complete"
                res["cacheScope"] = "public"
                res["ttlMs"] = 3600000
            return {"jsonrpc": "2.0", "id": rid, "result": res}
        if method == "tools/call":
            params = req.get("params")
            if not isinstance(params, dict):
                return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": "invalid params"}}
            name = params.get("name")
            args = params.get("arguments")
            if args is None:
                args = {}
            if not isinstance(name, str) or name not in self.handlers:
                return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": f"unknown tool: {name!r}"}}
            if not isinstance(args, dict):
                return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": "arguments must be an object"}}
            fn, allowed_keys = self.handlers[name]
            extra = sorted(set(args) - allowed_keys)
            if extra:
                err_payload = CuratorError(
                    "invalid_argument", f"Unsupported argument(s): {', '.join(extra)}"
                ).to_payload()
                return {
                    "jsonrpc": "2.0",
                    "id": rid,
                    "result": self._tool_result(err_payload, is_error=True, modern=modern),
                }
            try:
                out = fn(**args)
                return {
                    "jsonrpc": "2.0",
                    "id": rid,
                    "result": self._tool_result(out, is_error=False, modern=modern),
                }
            except CuratorError as exc:
                return {
                    "jsonrpc": "2.0",
                    "id": rid,
                    "result": self._tool_result(exc.to_payload(), is_error=True, modern=modern),
                }
            except TypeError as exc:
                err_payload = CuratorError("invalid_argument", str(exc)).to_payload()
                return {
                    "jsonrpc": "2.0",
                    "id": rid,
                    "result": self._tool_result(err_payload, is_error=True, modern=modern),
                }
            except OSError as exc:
                err_payload = CuratorError(
                    "io_error", f"Filesystem operation failed (errno {exc.errno})."
                ).to_payload()
                return {
                    "jsonrpc": "2.0",
                    "id": rid,
                    "result": self._tool_result(err_payload, is_error=True, modern=modern),
                }
        if rid is None:
            return None
        return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"method not found: {method!r}"}}


def _allowed_host_headers(host: str, port: int) -> frozenset[str]:
    h = host.lower()
    if ":" in h and not h.startswith("["):
        h = f"[{h}]"
    allowed = {f"{h}:{port}"}
    if port == 80:
        allowed.add(h)
    return frozenset(allowed)


def _origin_allowed(origin: str, host: str, port: int) -> bool:
    if not origin or any(ord(c) <= 32 or ord(c) >= 127 for c in origin) or "?" in origin or "#" in origin:
        return False
    try:
        parsed = urlsplit(origin)
        raw_port = parsed.port
    except ValueError:
        return False
    if (
        parsed.scheme not in ("http", "https")
        or parsed.path not in ("", "/")
        or parsed.query
        or parsed.fragment
        or parsed.username is not None
        or parsed.password is not None
        or parsed.netloc.endswith(":")
    ):
        return False
    origin_host = (parsed.hostname or "").lower()
    origin_port = raw_port if raw_port is not None else (443 if parsed.scheme == "https" else 80)
    if not 1 <= origin_port <= 65535:
        return False
    return origin_host == host.lower().strip("[]") and origin_port == port


class CuratorHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, router: MCPRouter):
        self.router = router
        self.config = router.service.config
        self.allowed_hosts = _allowed_host_headers(self.config.host, self.config.port)
        super().__init__((self.config.host, self.config.port), CuratorHTTPHandler)


class CuratorHTTPHandler(BaseHTTPRequestHandler):
    server_version = f"{SERVER_INFO['name']}/{SERVER_INFO['version']}"
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args) -> None:
        return

    def _send_json(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        if status != 200:
            self.close_connection = True
        self.end_headers()
        self.wfile.write(body)

    def _send_empty(self, status: int) -> None:
        self.send_response(status)
        self.send_header("Content-Length", "0")
        if status != 202:
            self.close_connection = True
        self.end_headers()

    def _guards_ok(self) -> bool:
        hosts = self.headers.get_all("Host") or []
        if len(hosts) != 1 or hosts[0].strip().lower() not in self.server.allowed_hosts:
            self._send_json(
                {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "invalid Host"}},
                status=403,
            )
            return False
        origins = self.headers.get_all("Origin") or []
        if len(origins) > 1 or (
            len(origins) == 1
            and not _origin_allowed(origins[0].strip(), self.server.config.host, self.server.config.port)
        ):
            self._send_json(
                {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "origin not allowed"}},
                status=403,
            )
            return False
        token = self.server.config.token
        if token:
            auths = self.headers.get_all("Authorization") or []
            if len(auths) != 1 or not hmac.compare_digest(
                auths[0].encode("utf-8"), f"Bearer {token}".encode("utf-8")
            ):
                self._send_json(
                    {"jsonrpc": "2.0", "id": None, "error": {"code": -32000, "message": "unauthorized"}},
                    status=401,
                )
                return False
        return True

    def do_GET(self) -> None:
        self._send_empty(405)

    def do_DELETE(self) -> None:
        self._send_empty(405)

    def do_POST(self) -> None:
        if self.path != "/mcp":
            self._send_empty(404)
            return
        if not self._guards_ok():
            return
        if self.headers.get_all("Transfer-Encoding"):
            self._send_json(
                {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Transfer-Encoding not supported"}},
                status=411,
            )
            return
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if ctype != "application/json":
            self._send_json(
                {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Content-Type must be application/json"}},
                status=415,
            )
            return
        cls = self.headers.get_all("Content-Length") or []
        if len(cls) != 1 or not re.fullmatch(r"[0-9]+", cls[0].strip()):
            self._send_json(
                {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "valid Content-Length required"}},
                status=411,
            )
            return
        try:
            length = int(cls[0].strip())
        except ValueError:
            self._send_empty(413)
            return
        if length > _MAX_JSON_BODY:
            self._send_empty(413)
            return
        raw = self.rfile.read(length)
        if len(raw) != length:
            self._send_json(
                {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "incomplete request body"}},
                status=400,
            )
            return
        try:
            req = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError, RecursionError):
            self._send_json(
                {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}},
                status=400,
            )
            return
        if not isinstance(req, dict):
            self._send_json(
                {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "single JSON-RPC object required"}},
                status=400,
            )
            return
        reply = self.server.router.route(req)
        if reply is None:
            self._send_empty(202)
        else:
            self._send_json(reply, status=200)


def main() -> int:
    os.umask(0o022)
    set_non_dumpable()
    cfg = CuratorConfig.from_env()
    router = MCPRouter(CuratorService(cfg))
    srv = CuratorHTTPServer(router)
    r_fd, w_fd = os.pipe()
    os.set_blocking(w_fd, False)

    def _shutdown_watcher() -> None:
        try:
            if os.read(r_fd, 1):
                srv.shutdown()
        except OSError:
            pass
        finally:
            try:
                os.close(r_fd)
            except OSError:
                pass

    watcher = threading.Thread(target=_shutdown_watcher, daemon=True)
    watcher.start()

    def _on_signal(_signum, _frame) -> None:
        try:
            os.write(w_fd, b"\x00")
        except OSError:
            pass

    prev_term = signal.signal(signal.SIGTERM, _on_signal)
    prev_int = signal.signal(signal.SIGINT, _on_signal)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        signal.signal(signal.SIGTERM, prev_term)
        signal.signal(signal.SIGINT, prev_int)
        try:
            os.close(w_fd)
        except OSError:
            pass
        watcher.join(timeout=2)
        srv.server_close()
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, RuntimeError) as exc:
        print(f"library-curator startup error: {exc}", file=sys.stderr)
        raise SystemExit(2) from None
