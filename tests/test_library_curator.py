"""Unit tests for sidecars/library-curator/curator_mcp.py."""
from __future__ import annotations

import ctypes
import errno
import hashlib
import http.client
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import shutil
import socket
import stat
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "sidecars" / "library-curator" / "curator_mcp.py"


def _load_curator():
    spec = importlib.util.spec_from_file_location("curator_mcp", MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    sys.modules["curator_mcp"] = module
    spec.loader.exec_module(module)
    return module


curator = _load_curator()


class _FakeHTTPResponse:
    def __init__(
        self,
        body: bytes = b"",
        *,
        status: int = 200,
        headers: dict[str, str] | None = None,
        incomplete_after: int | None = None,
        chunk_delay: float = 0.0,
        on_start: threading.Event | None = None,
        release: threading.Event | None = None,
    ):
        self.status = status
        self._headers = {k.lower(): v for k, v in (headers or {}).items()}
        self._body = body
        self._pos = 0
        self._incomplete_after = incomplete_after
        self._chunk_delay = chunk_delay
        self._on_start = on_start
        self._release = release
        self.closed = False

    def getheader(self, name: str, default=None):
        return self._headers.get(name.lower(), default)

    def read(self, amt: int = -1) -> bytes:
        if self._on_start is not None:
            self._on_start.set()
        if self._release is not None:
            self._release.wait(timeout=5)
        if self._chunk_delay:
            time.sleep(self._chunk_delay)
        if self._incomplete_after is not None and self._pos >= self._incomplete_after:
            raise http.client.IncompleteRead(self._body[: self._pos])
        if self._pos >= len(self._body):
            return b""
        end = len(self._body) if amt < 0 else min(len(self._body), self._pos + amt)
        chunk = self._body[self._pos:end]
        self._pos = end
        return chunk

    def close(self) -> None:
        self.closed = True


class _FakeConn:
    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True


class CuratorConfigTests(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory(prefix="curator-cfg-")
        self.base = Path(self._td.name)
        self.curated = self.base / "curated"
        self.drop = self.base / "drop"
        self.curated.mkdir()
        self.drop.mkdir()

    def tearDown(self) -> None:
        self._td.cleanup()

    def _env(self, **overrides: str) -> dict[str, str]:
        env = {
            "CURATOR_HTTP_HOST": "127.0.0.1",
            "CURATOR_HTTP_PORT": "8602",
            "CURATOR_HTTP_TOKEN": "tok-secret-123",
            "CURATOR_ROOT": str(self.curated),
            "CURATOR_DROP_ROOT": str(self.drop),
            "PRIVATE_HERMES_CURATOR_LIBRARY_PREFIX": "/data/library/curated",
        }
        env.update(overrides)
        return env

    def test_defaults_and_extension_parity(self) -> None:
        cfg = curator.CuratorConfig.from_env(self._env())
        self.assertTrue(cfg.allow_reorg)
        self.assertEqual(cfg.tmp_dir, "/tmp")
        self.assertEqual(cfg.max_file_mb, 250)
        self.assertEqual(cfg.max_text_bytes, 10 * 1024 * 1024)
        self.assertEqual(cfg.allowed_extensions, curator.DEFAULT_DOC_EXTENSIONS)
        self.assertEqual(len(curator.DEFAULT_DOC_EXTENSIONS), 24)
        self.assertEqual(len(curator.TEXT_EXTENSIONS), 11)
        self.assertEqual(len(curator.DEFAULT_MEDIA_EXTENSIONS), 16)
        anymd_extras = {".pptx", ".xlsx", ".xls", ".xlsm", ".ods", ".tsv", ".xhtml", ".markdown"}
        self.assertTrue(anymd_extras.issubset(curator.DEFAULT_DOC_EXTENSIONS))
        self.assertTrue({".tsv", ".xhtml", ".markdown"}.issubset(cfg.text_extensions))
        for bin_ext in (".pptx", ".xlsx", ".xls", ".xlsm", ".ods"):
            self.assertNotIn(bin_ext, cfg.text_extensions)
        self.assertEqual(cfg.library_prefix, "/data/library/curated")
        self.assertEqual(cfg.library_subpath_parts, ("curated",))
        self.assertEqual(cfg.format_path("a/b.pdf"), "/data/library/curated/a/b.pdf")
        self.assertEqual(cfg.format_path(""), "/data/library/curated")

        # Whole-library mode (/data/library) and nested subdirectory mode.
        cfg_whole = curator.CuratorConfig.from_env(
            self._env(PRIVATE_HERMES_CURATOR_LIBRARY_PREFIX="/data/library")
        )
        self.assertEqual(cfg_whole.library_prefix, "/data/library")
        self.assertEqual(cfg_whole.library_subpath_parts, ())
        self.assertEqual(cfg_whole.format_path("a/b.pdf"), "/data/library/a/b.pdf")
        self.assertEqual(cfg_whole.format_path(""), "/data/library")

        cfg_spaced = curator.CuratorConfig.from_env(
            self._env(PRIVATE_HERMES_CURATOR_LIBRARY_PREFIX="/data/library/docs /curated")
        )
        self.assertEqual(cfg_spaced.library_subpath_parts, ("docs ", "curated"))
        self.assertEqual(cfg_spaced.format_path("a.md"), "/data/library/docs /curated/a.md")

        # CURATOR_DOCS_DIR from env_file is recognized; unknown CURATOR_* keys fail closed.
        cfg_docs = curator.CuratorConfig.from_env(self._env(CURATOR_DOCS_DIR=str(self.curated)))
        self.assertEqual(cfg_docs.tmp_dir, "/tmp")

        cfg_small = curator.CuratorConfig.from_env(self._env(CURATOR_MAX_FILE_MB="2"))
        self.assertEqual(cfg_small.max_text_bytes, 2 * 1024 * 1024)

        cfg_media = curator.CuratorConfig.from_env(self._env(CURATOR_ALLOW_MEDIA="true"))
        self.assertEqual(
            cfg_media.allowed_extensions,
            curator.DEFAULT_DOC_EXTENSIONS | curator.DEFAULT_MEDIA_EXTENSIONS,
        )

        # Standalone mode when PRIVATE_HERMES_CURATOR_LIBRARY_PREFIX is empty or omitted.
        cfg_blank_sub = curator.CuratorConfig.from_env(
            self._env(PRIVATE_HERMES_CURATOR_LIBRARY_PREFIX="")
        )
        self.assertEqual(cfg_blank_sub.library_prefix, "")
        self.assertEqual(cfg_blank_sub.format_path("a.pdf"), "a.pdf")
        self.assertEqual(cfg_blank_sub.format_path(""), "")

    def test_fail_closed_config_validation_and_redaction(self) -> None:
        # Non-loopback requires token.
        with self.assertRaisesRegex(ValueError, "CURATOR_HTTP_TOKEN is required"):
            curator.CuratorConfig.from_env(
                self._env(CURATOR_HTTP_HOST="10.203.84.3", CURATOR_HTTP_TOKEN="")
            )
        # Mutually exclusive CURATOR_ALLOW_MEDIA and CURATOR_ALLOWED_EXTENSIONS.
        with self.assertRaisesRegex(ValueError, "cannot be combined"):
            curator.CuratorConfig.from_env(
                self._env(CURATOR_ALLOW_MEDIA="true", CURATOR_ALLOWED_EXTENSIONS=".pdf,.md")
            )
        # Bad library prefix inputs (including whitespace-only, trailing slash, sibling prefix, traversal).
        for bad in (
            "   ",
            "curated",
            "/curated",
            "/data/library/",
            "/data/library2",
            "/data/library/curated/",
            "/data/library/../escape",
            "/data/library/a/.trash",
            "/data/library/a\\b",
            "/data/library/a\x00b",
            "/data/library/" + "x" * 201,
        ):
            with self.assertRaises(ValueError, msg=f"accepted library prefix {bad!r}"):
                curator.CuratorConfig.from_env(
                    self._env(PRIVATE_HERMES_CURATOR_LIBRARY_PREFIX=bad)
                )
        # Redacted parse-boundary errors do not echo secret-like invalid values.
        for key, bad_val in (
            ("CURATOR_ALLOW_REORG", "SecretBoolValue"),
            ("CURATOR_MAX_FILE_MB", "SecretSizeValue"),
            ("CURATOR_FETCH_TIMEOUT", "SecretTimeoutValue"),
            ("CURATOR_ALLOWED_EXTENSIONS", "SecretBadExt"),
        ):
            with self.assertRaises(ValueError) as ctx:
                curator.CuratorConfig.from_env(self._env(**{key: bad_val}))
            self.assertNotIn(bad_val, str(ctx.exception))
        # Explicitly blank policy booleans must fail closed instead of defaulting.
        for key in ("CURATOR_ALLOW_REORG", "CURATOR_ALLOW_MEDIA"):
            for blank in ("", "   "):
                with self.assertRaisesRegex(ValueError, f"{key} must be true or false"):
                    curator.CuratorConfig.from_env(self._env(**{key: blank}))
        # Unrecognized CURATOR_* settings (typos or removed keys) fail closed without echoing values.
        for typo_key, secret_val in (
            ("CURATOR_ALLOW_REORGANIZE", "false-secret-val"),
            ("CURATOR_ALLOWED_EXT", ".pdf-secret"),
            ("CURATOR_TMP_DIR", "/mnt/library-drop"),
            ("CURATOR_LIBRARY_SUBPATH", "curated"),
            ("CURATOR_LIBRARY_PREFIX", "/data/library/curated"),
        ):
            with self.assertRaisesRegex(ValueError, typo_key) as ctx:
                curator.CuratorConfig.from_env(self._env(**{typo_key: secret_val}))
            self.assertNotIn(secret_val, str(ctx.exception))
        # Symlinked root rejected.
        sym = self.base / "sym-curated"
        sym.symlink_to(self.curated, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "real directory"):
            curator.CuratorConfig.from_env(self._env(CURATOR_ROOT=str(sym)))


class CuratorServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory(prefix="curator-svc-")
        self.base = Path(self._td.name)
        self.curated = self.base / "curated"
        self.drop = self.base / "drop"
        self.tmp = self.base / "tmp"
        for d in (self.curated, self.drop, self.tmp):
            d.mkdir()

    def tearDown(self) -> None:
        self._td.cleanup()

    def _service(
        self,
        *,
        allow_reorg: bool = True,
        max_file_mb: int = 2,
        library_prefix: str = "",
        **kwargs,
    ) -> curator.CuratorService:
        prefix, sub_parts = curator.validate_library_prefix(library_prefix)
        cfg = curator.CuratorConfig(
            host="127.0.0.1",
            port=8602,
            token="test-token",
            curated_root=str(self.curated),
            drop_root=str(self.drop),
            library_prefix=prefix,
            library_subpath_parts=sub_parts,
            allow_reorg=allow_reorg,
            max_file_mb=max_file_mb,
            max_file_bytes=max_file_mb * 1024 * 1024,
            max_text_bytes=min(10 * 1024 * 1024, max_file_mb * 1024 * 1024),
            fetch_timeout=10.0,
            allowed_extensions=curator.DEFAULT_DOC_EXTENSIONS,
            text_extensions=curator.DEFAULT_DOC_EXTENSIONS & curator.TEXT_EXTENSIONS,
            tmp_dir=str(self.tmp),
        )
        return curator.CuratorService(cfg, **kwargs)

    def test_unified_library_modes_subdirectory_whole_and_standalone(self) -> None:
        # 1. Subdirectory mode: /data/library/curated accepts both absolute and library-relative paths.
        svc_sub = self._service(library_prefix="/data/library/curated")
        self.assertEqual(svc_sub.tool_status()["writable_root"], "/data/library/curated")
        self.assertIn("/data/library/curated", curator._instructions(svc_sub.config))
        self.assertIn("not drop_path", curator._instructions(svc_sub.config))
        self.assertIn("bare paths like 'a.md'", curator._instructions(svc_sub.config))
        schemas = {name: params for name, _d, _fn, params, _r in curator.build_tool_table(svc_sub)}
        self.assertIn("/data/library/curated", schemas["curator_store_text"]["dst"]["description"])
        self.assertIn("do not omit 'curated/'", schemas["curator_store_text"]["dst"]["description"])
        # Tool names must not match Hermes's WebUI Library ARTIFACT_PRODUCER_TOOL_RE,
        # which would scrape unreachable sidecar /data/library/... paths into Library.
        producer_re = re.compile(
            r"(?:^|_)(?:creat(?:e|ion)|download|export|generat(?:e|ion)|render|save|speech|tts|write)(?:_|$)",
            re.IGNORECASE,
        )
        for tool_name in schemas:
            self.assertIsNone(producer_re.search(f"mcp__library_curator__{tool_name}"), tool_name)
        self.assertIn("do not omit 'curated/'", schemas["curator_promote"]["dst"]["description"])
        self.assertIn("'/data/library/curated'", schemas["curator_list"]["path_prefix"]["description"])
        # A /data/library/notes root must never claim 'notes/a.md' is rejected.
        svc_notes = self._service(library_prefix="/data/library/notes")
        notes_inst = curator._instructions(svc_notes.config)
        self.assertIn("'/data/library/notes/docs/a.md'", notes_inst)
        self.assertNotIn("like 'notes/a.md'", notes_inst)
        self.assertIn("bare paths like 'a.md'", notes_inst)
        with self.assertRaises(curator.CuratorError) as err_ctx:
            svc_sub.config.resolve_library_path("a.md", field="dst")
        self.assertEqual(err_ctx.exception.code, "outside_writable_root")
        self.assertIn("bare paths without 'curated/'", err_ctx.exception.message)

        res = svc_sub.tool_store_text("/data/library/curated/notes/a.md", "hello subdir")
        self.assertEqual(res["path"], "/data/library/curated/notes/a.md")
        self.assertNotIn("relpath", res)
        self.assertNotIn("anymd_path", res)
        self.assertEqual((self.curated / "notes/a.md").read_text(), "hello subdir")

        # Relative-to-/data/library path also works and produces identical canonical /data/library/... output.
        res2 = svc_sub.tool_store_text("curated/notes/b.md", "hello relative")
        self.assertEqual(res2["path"], "/data/library/curated/notes/b.md")

        # Listing with empty, absolute, or relative prefix formats base, dirs, files, and hydrates sha256.
        for pref in (None, "", "/data/library/curated", "/data/library/curated/", "curated", "curated/"):
            listed = svc_sub.tool_list(path_prefix=pref, depth=2, include_sha256=True)
            self.assertEqual(listed["base"], "/data/library/curated", msg=f"prefix={pref!r}")
            self.assertEqual([d["path"] for d in listed["directories"]], ["/data/library/curated/notes"])
            self.assertEqual(
                [f["path"] for f in listed["files"]],
                ["/data/library/curated/notes/a.md", "/data/library/curated/notes/b.md"],
            )
            self.assertEqual(len(listed["files"][0]["sha256"]), 64)
            self.assertNotIn("relpath", listed["files"][0])
            self.assertNotIn("anymd_path", listed["files"][0])

        # Missing subfolder early-return formats base with prefix too.
        missing = svc_sub.tool_list(path_prefix="/data/library/curated/missing")
        self.assertEqual(missing["base"], "/data/library/curated/missing")
        self.assertEqual(missing["files"], [])

        # Move, replace, and archive return unified paths (including trash_path).
        mv = svc_sub.tool_move("curated/notes/a.md", "/data/library/curated/archive/a.md")
        self.assertEqual(mv["src"], "/data/library/curated/notes/a.md")
        self.assertEqual(mv["path"], "/data/library/curated/archive/a.md")
        rep = svc_sub.tool_replace("/data/library/curated/archive/a.md", res["sha256"], content="updated")
        self.assertEqual(rep["path"], "/data/library/curated/archive/a.md")
        self.assertTrue(rep["trash_path"].startswith("/data/library/curated/.trash/"), rep["trash_path"])
        rel_trash = rep["trash_path"].removeprefix("/data/library/curated/")
        self.assertEqual((self.curated / rel_trash).read_text(), "hello subdir")
        arch = svc_sub.tool_archive("curated/archive/a.md")
        self.assertEqual(arch["path"], "/data/library/curated/archive/a.md")
        self.assertTrue(arch["trash_path"].startswith("/data/library/curated/.trash/"), arch["trash_path"])

        # Out-of-scope paths (including sibling-prefix curated2 and parent /data/library) fail with outside_writable_root.
        for outside in (
            "/data/library/readonly/evil.md",
            "/data/library/curated2/evil.md",
            "readonly/evil.md",
            "curated2/evil.md",
            "notes/evil.md",
            "/etc/passwd",
        ):
            with self.assertRaises(curator.CuratorError, msg=f"accepted {outside!r}") as ctx:
                svc_sub.tool_store_text(outside, "nope")
            self.assertEqual(ctx.exception.code, "outside_writable_root")
            self.assertEqual(ctx.exception.detail, {"writable_root": "/data/library/curated"})

        with self.assertRaises(curator.CuratorError) as ctx:
            svc_sub.tool_list(path_prefix="/data/library")
        self.assertEqual(ctx.exception.code, "outside_writable_root")

        # Traversal/dot/bare-slash inputs fail with invalid_path BEFORE prefix checks.
        for bad in (
            "/",
            "//",
            "/data/library/curated//",
            "/data/library/curated/../readonly/a.md",
            "curated/../readonly/a.md",
            "/data/library/curated/.trash/a.md",
            "/data/library/curated",
            "curated",
        ):
            with self.assertRaises(curator.CuratorError, msg=f"accepted mutating {bad!r}") as ctx:
                svc_sub.tool_store_text(bad, "nope")
            self.assertEqual(ctx.exception.code, "invalid_path", msg=f"wrong code for {bad!r}")

        for bad_list in ("/", "//", "/data/library/curated//", "/data/library/curated/../readonly"):
            with self.assertRaises(curator.CuratorError, msg=f"accepted list {bad_list!r}") as ctx:
                svc_sub.tool_list(path_prefix=bad_list)
            self.assertEqual(ctx.exception.code, "invalid_path")

        # 2. Whole-library mode: /data/library accepts both /data/library/... and root-relative paths.
        svc_whole = self._service(library_prefix="/data/library")
        self.assertEqual(svc_whole.tool_status()["writable_root"], "/data/library")
        w1 = svc_whole.tool_store_text("whole/note.md", "whole library")
        self.assertEqual(w1["path"], "/data/library/whole/note.md")
        w2 = svc_whole.tool_store_text("/data/library/whole/note2.md", "whole library abs")
        self.assertEqual(w2["path"], "/data/library/whole/note2.md")
        wlist = svc_whole.tool_list(path_prefix="/data/library/", depth=2)
        self.assertEqual(wlist["base"], "/data/library")
        self.assertIn("/data/library/whole/note.md", [f["path"] for f in wlist["files"]])
        with self.assertRaises(curator.CuratorError) as ctx:
            svc_whole.tool_store_text("/data/library", "root target")
        self.assertEqual(ctx.exception.code, "invalid_path")
        with self.assertRaises(curator.CuratorError) as ctx:
            svc_whole.tool_store_text("/data/library2/evil.md", "sibling")
        self.assertEqual(ctx.exception.code, "outside_writable_root")

        # 3. Standalone mode reports writable_root=None and rejects absolute paths.
        svc_standalone = self._service(library_prefix="")
        self.assertIsNone(svc_standalone.tool_status()["writable_root"])
        with self.assertRaises(curator.CuratorError) as ctx:
            svc_standalone.tool_store_text("/data/library/a.md", "nope")
        self.assertEqual(ctx.exception.code, "invalid_path")

    def test_store_text_subdirs_conflicts_and_extension_guard(self) -> None:
        svc = self._service(library_prefix="/data/library/curated")
        res = svc.tool_store_text("/data/library/curated/research/2026/notes.md", "# Hello\nBody text\n")
        self.assertEqual(res["status"], "created")
        self.assertEqual(res["path"], "/data/library/curated/research/2026/notes.md")
        self.assertEqual((self.curated / "research/2026/notes.md").read_text(), "# Hello\nBody text\n")

        # Identical content is idempotent unchanged.
        same = svc.tool_store_text("curated/research/2026/notes.md", "# Hello\nBody text\n")
        self.assertEqual(same["status"], "unchanged")
        self.assertEqual(same["sha256"], res["sha256"])

        # Different content fails closed with conflict and existing sha256.
        with self.assertRaises(curator.CuratorError) as ctx:
            svc.tool_store_text("/data/library/curated/research/2026/notes.md", "different")
        self.assertEqual(ctx.exception.code, "conflict")
        self.assertEqual(ctx.exception.detail["existing_sha256"], res["sha256"])
        self.assertEqual(ctx.exception.detail["path"], "/data/library/curated/research/2026/notes.md")

        # Non-text extensions (including .pdf and .sh) and lone UTF-16 surrogates rejected.
        for bad in (
            "curated/a.pdf",
            "curated/a.docx",
            "curated/a.sh",
            "curated/a.py",
            "curated/.hidden.md",
            "curated/../escape.md",
            "/abs.md",
            "curated/a//b.md",
            "curated/\ud800.md",
        ):
            with self.assertRaises(curator.CuratorError, msg=f"accepted {bad!r}"):
                svc.tool_store_text(bad, "hello")
        with self.assertRaises(curator.CuratorError) as ctx:
            svc.tool_store_text("curated/surrogate.md", "bad \ud800 text")
        self.assertEqual(ctx.exception.code, "invalid_argument")

        # Segment > 200 UTF-8 bytes and depth > 16 (internal) rejected; depth == 16 allowed.
        with self.assertRaises(curator.CuratorError):
            svc.tool_store_text("curated/" + "x" * 198 + ".md", "hello")
        with self.assertRaises(curator.CuratorError):
            svc.tool_store_text("curated/" + "/".join(f"d{i}" for i in range(17)) + "/a.md", "hello")
        deep_ok = svc.tool_store_text(
            "/data/library/curated/" + "/".join(f"d{i}" for i in range(15)) + "/a.md", "ok"
        )
        self.assertEqual(deep_ok["status"], "created")

    def test_promote_fresh_inode_security_and_toctou_unlink(self) -> None:
        svc = self._service(max_file_mb=1, library_prefix="/data/library/curated")
        src = self.drop / "incoming" / "paper.pdf"
        src.parent.mkdir()
        payload = b"%PDF-1.4\nhello world\n"
        src.write_bytes(payload)
        src_ino = src.stat().st_ino

        res = svc.tool_promote("incoming/paper.pdf", "/data/library/curated/papers/crypto/paper.pdf")
        self.assertEqual(res["status"], "created")
        self.assertEqual(res["sha256"], hashlib.sha256(payload).hexdigest())
        self.assertEqual(res["path"], "/data/library/curated/papers/crypto/paper.pdf")
        dst = self.curated / "papers/crypto/paper.pdf"
        self.assertTrue(dst.is_file())
        self.assertNotEqual(dst.stat().st_ino, src_ino)
        self.assertFalse(src.exists())

        # Identical redrop returns unchanged and unlinks drop file.
        src.write_bytes(payload)
        same = svc.tool_promote("incoming/paper.pdf", "curated/papers/crypto/paper.pdf")
        self.assertEqual(same["status"], "unchanged")
        self.assertFalse(src.exists())

        # Conflicting drop fails closed and preserves both curated and drop files.
        src.write_bytes(b"%PDF-1.4\ndifferent\n")
        with self.assertRaises(curator.CuratorError) as ctx:
            svc.tool_promote("incoming/paper.pdf", "/data/library/curated/papers/crypto/paper.pdf")
        self.assertEqual(ctx.exception.code, "conflict")
        self.assertTrue(src.exists())
        self.assertEqual(dst.read_bytes(), payload)

        # Symlink leaf and symlink parent in drop rejected.
        outside = self.base / "secret.pdf"
        outside.write_bytes(b"SECRET")
        sym_leaf = self.drop / "leak.pdf"
        sym_leaf.symlink_to(outside)
        with self.assertRaises(curator.CuratorError):
            svc.tool_promote("leak.pdf", "/data/library/curated/papers/leak.pdf")

        sym_dir = self.drop / "symdir"
        sym_dir.symlink_to(self.base, target_is_directory=True)
        with self.assertRaises(curator.CuratorError):
            svc.tool_promote("symdir/secret.pdf", "/data/library/curated/papers/leak2.pdf")

        # FIFO in drop rejected without blocking.
        fifo = self.drop / "pipe.pdf"
        os.mkfifo(fifo)
        with self.assertRaises(curator.CuratorError):
            svc.tool_promote("pipe.pdf", "/data/library/curated/papers/pipe.pdf")

        # Max + 1 fail-closed size limit.
        big = self.drop / "big.pdf"
        big.write_bytes(b"A" * (1024 * 1024 + 1))
        with self.assertRaises(curator.CuratorError) as ctx:
            svc.tool_promote("big.pdf", "/data/library/curated/papers/big.pdf")
        self.assertEqual(ctx.exception.code, "file_too_large")
        self.assertFalse((self.curated / "papers/big.pdf").exists())
        self.assertEqual(list(self.tmp.iterdir()), [])

        # Unlink TOCTOU check: if drop leaf is swapped to a new inode, _unlink_verified_drop leaves it alone.
        swapped = self.drop / "swap.pdf"
        swapped.write_bytes(b"v1")
        st1 = swapped.stat()
        swapped.unlink()
        swapped.write_bytes(b"v2-newer")
        drop_fd = os.open(self.drop, os.O_RDONLY)
        try:
            self.assertFalse(
                curator._unlink_verified_drop(
                    drop_fd, "swap.pdf", st1.st_dev, st1.st_ino, st1.st_size, st1.st_mtime_ns
                )
            )
        finally:
            os.close(drop_fd)
        self.assertEqual(swapped.read_bytes(), b"v2-newer")

    def test_fetch_url_ssrf_redirects_truncation_encoding_and_concurrency(self) -> None:
        # Static URL parser blocks private, alternate numeric, localhost, .local, .onion, creds, fragments.
        for bad_url in (
            "file:///etc/passwd",
            "ftp://example.com/a.pdf",
            "http://user:pass@example.com/a.pdf",
            "https://example.com/a.pdf#frag",
            "http://127.0.0.1/a.pdf",
            "http://10.203.84.3:8080/mcp",
            "http://198.18.255.254:8081/v1",
            "http://192.0.0.9/a.pdf",
            "http://0x7f000001/a.pdf",
            "http://2130706433/a.pdf",
            "http://localhost/a.pdf",
            "http://localhost./a.pdf",
            "http://host.local./a.pdf",
            "http://example.onion/a.pdf",
            "https://example.com/a\\b.pdf",
        ):
            with self.assertRaises(curator.CuratorError, msg=f"accepted {bad_url!r}"):
                curator.parse_public_url(bad_url)

        # DNS validation rejects if ANY A record is non-public (including 192.0.0.9 and 198.18.255.254).
        for dns_ips in (
            ["93.184.216.34", "198.18.255.254"],
            ["192.0.0.9"],
            ["127.0.0.1"],
        ):
            fake_dns = lambda h, p, *a, ips=dns_ips: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, p)) for ip in ips]
            with self.assertRaises(curator.CuratorError) as ctx:
                curator.resolve_public_ipv4("example.com", 443, getaddrinfo_fn=fake_dns)
            self.assertEqual(ctx.exception.code, "ssrf_blocked")

        # Redirect to private IP blocked without leaking Location URL in error text.
        public_dns = lambda h, p, *a: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", p))]
        secret_loc = "http://198.18.255.254:8081/secret-internal-token"
        svc_redir = self._service(
            getaddrinfo_fn=public_dns,
            connect_fn=lambda *a: (_FakeConn(), _FakeHTTPResponse(status=302, headers={"Location": secret_loc})),
        )
        with self.assertRaises(curator.CuratorError) as ctx:
            svc_redir.tool_fetch_url("https://example.com/doc.pdf", "web/doc.pdf")
        self.assertEqual(ctx.exception.code, "invalid_url")
        self.assertNotIn("secret-internal-token", ctx.exception.message)

        # Malformed IPv6 redirect Location returns structured invalid_url without crashing or leaking Location.
        svc_bad_loc = self._service(
            getaddrinfo_fn=public_dns,
            connect_fn=lambda *a: (_FakeConn(), _FakeHTTPResponse(status=302, headers={"Location": "http://[invalid"})),
        )
        with self.assertRaises(curator.CuratorError) as ctx:
            svc_bad_loc.tool_fetch_url("https://example.com/doc.pdf", "web/doc.pdf")
        self.assertEqual(ctx.exception.code, "invalid_url")
        self.assertNotIn("[invalid", ctx.exception.message)

        # Compressed Content-Encoding rejected; explicit identity accepted.
        svc_gzip = self._service(
            getaddrinfo_fn=public_dns,
            connect_fn=lambda *a: (_FakeConn(), _FakeHTTPResponse(b"compressed", headers={"Content-Encoding": "gzip"})),
        )
        with self.assertRaises(curator.CuratorError) as ctx:
            svc_gzip.tool_fetch_url("https://example.com/doc.pdf", "web/doc.pdf")
        self.assertEqual(ctx.exception.code, "unsupported_encoding")

        # Content-Length truncation and IncompleteRead fail closed.
        svc_trunc = self._service(
            getaddrinfo_fn=public_dns,
            connect_fn=lambda *a: (_FakeConn(), _FakeHTTPResponse(b"short", headers={"Content-Length": "100"})),
        )
        with self.assertRaises(curator.CuratorError) as ctx:
            svc_trunc.tool_fetch_url("https://example.com/doc.pdf", "web/doc.pdf")
        self.assertEqual(ctx.exception.code, "fetch_truncated")

        svc_incomp = self._service(
            getaddrinfo_fn=public_dns,
            connect_fn=lambda *a: (_FakeConn(), _FakeHTTPResponse(b"abcdef", incomplete_after=3)),
        )
        with self.assertRaises(curator.CuratorError) as ctx:
            svc_incomp.tool_fetch_url("https://example.com/doc.pdf", "web/doc.pdf")
        self.assertEqual(ctx.exception.code, "fetch_truncated")

        # Content-Length > max_bytes and streamed chunked body > max_bytes fail closed and clean /tmp.
        svc_small = self._service(
            max_file_mb=1,
            getaddrinfo_fn=public_dns,
            connect_fn=lambda *a: (_FakeConn(), _FakeHTTPResponse(b"x", headers={"Content-Length": str(1024 * 1024 + 1)})),
        )
        with self.assertRaises(curator.CuratorError) as ctx:
            svc_small.tool_fetch_url("https://example.com/big.pdf", "web/big.pdf")
        self.assertEqual(ctx.exception.code, "file_too_large")
        self.assertEqual(list(self.tmp.iterdir()), [])

        svc_stream_big = self._service(
            max_file_mb=1,
            getaddrinfo_fn=public_dns,
            connect_fn=lambda *a: (_FakeConn(), _FakeHTTPResponse(b"B" * (1024 * 1024 + 1))),
        )
        with self.assertRaises(curator.CuratorError) as ctx:
            svc_stream_big.tool_fetch_url("https://example.com/big2.pdf", "web/big2.pdf")
        self.assertEqual(ctx.exception.code, "file_too_large")
        self.assertFalse((self.curated / "web/big2.pdf").exists())
        self.assertEqual(list(self.tmp.iterdir()), [])

        # Upstream 500 body is never leaked in error text.
        svc_500 = self._service(
            getaddrinfo_fn=public_dns,
            connect_fn=lambda *a: (_FakeConn(), _FakeHTTPResponse(b"SECRET_TRACEBACK", status=500)),
        )
        with self.assertRaises(curator.CuratorError) as ctx:
            svc_500.tool_fetch_url("https://example.com/doc.pdf", "web/doc.pdf")
        self.assertNotIn("SECRET_TRACEBACK", ctx.exception.message)

        # Slow fetch does not block concurrent curator_list, curator_status, or curator_store_text.
        started = threading.Event()
        release = threading.Event()
        pdf_bytes = b"%PDF-1.7\nconcurrent-ok\n"
        svc_slow = self._service(
            getaddrinfo_fn=public_dns,
            connect_fn=lambda *a: (
                _FakeConn(),
                _FakeHTTPResponse(
                    pdf_bytes,
                    headers={"Content-Encoding": "IDENTITY", "Content-Length": str(len(pdf_bytes))},
                    on_start=started,
                    release=release,
                ),
            ),
        )
        fetch_result: dict = {}

        def _do_fetch():
            fetch_result["res"] = svc_slow.tool_fetch_url("https://example.com/ok.pdf", "web/ok.pdf")

        t = threading.Thread(target=_do_fetch)
        t.start()
        self.assertTrue(started.wait(timeout=2))
        # Concurrent calls finish while fetch is still blocked on Tor I/O.
        self.assertEqual(svc_slow.tool_store_text("notes/fast.md", "fast note")["status"], "created")
        self.assertEqual(svc_slow.tool_list()["total_directories"], 1)
        self.assertEqual(svc_slow.tool_status()["drop_pending_count"], 0)
        release.set()
        t.join(timeout=5)
        self.assertEqual(fetch_result["res"]["status"], "created")
        self.assertEqual((self.curated / "web/ok.pdf").read_bytes(), pdf_bytes)

    def test_move_replace_archive_and_allow_reorg_toggle(self) -> None:
        svc = self._service(allow_reorg=True)
        r1 = svc.tool_store_text("inbox/a.md", "alpha v1")
        svc.tool_store_text("inbox/b.md", "beta")

        # Extension bypass on file move rejected.
        with self.assertRaises(curator.CuratorError) as ctx:
            svc.tool_move("inbox/a.md", "inbox/a.sh")
        self.assertEqual(ctx.exception.code, "disallowed_extension")

        # File move with sha256 mismatch rejected.
        with self.assertRaises(curator.CuratorError) as ctx:
            svc.tool_move("inbox/a.md", "topics/a.md", expected_sha256="0" * 64)
        self.assertEqual(ctx.exception.code, "sha256_mismatch")

        # File move auto-creates nested dirs and preserves content.
        mv = svc.tool_move("inbox/a.md", "topics/2026/a.md", expected_sha256=r1["sha256"])
        self.assertEqual(mv["status"], "moved")
        self.assertEqual(mv["kind"], "file")
        self.assertFalse((self.curated / "inbox/a.md").exists())
        self.assertEqual((self.curated / "topics/2026/a.md").read_text(), "alpha v1")

        # Directory move rejects expected_sha256, self-descendant, and existing empty directory.
        with self.assertRaises(curator.CuratorError):
            svc.tool_move("topics", "renamed", expected_sha256=r1["sha256"])
        with self.assertRaises(curator.CuratorError):
            svc.tool_move("topics", "topics/nested")
        (self.curated / "existing-empty").mkdir()
        with self.assertRaises(curator.CuratorError) as ctx:
            svc.tool_move("topics", "existing-empty")
        self.assertEqual(ctx.exception.code, "conflict")
        self.assertTrue((self.curated / "topics/2026/a.md").is_file())

        # Directory move into new nested tree succeeds and prunes empty source parents.
        dmv = svc.tool_move("topics/2026", "library/archive-2026")
        self.assertEqual(dmv["status"], "moved")
        self.assertEqual(dmv["kind"], "directory")
        self.assertTrue((self.curated / "library/archive-2026/a.md").is_file())
        self.assertFalse((self.curated / "topics").exists())

        # CAS replace: wrong hash leaves .trash untouched and does not write curated.
        with self.assertRaises(curator.CuratorError) as ctx:
            svc.tool_replace("library/archive-2026/a.md", "0" * 64, content="v2")
        self.assertEqual(ctx.exception.code, "sha256_mismatch")
        self.assertFalse((self.curated / ".trash").exists())

        # Two same-second replaces produce collision-free .trash/<stamp> and .trash/<stamp>-1.
        rep1 = svc.tool_replace("library/archive-2026/a.md", r1["sha256"], content="alpha v2")
        self.assertEqual(rep1["status"], "replaced")
        self.assertEqual((self.curated / rep1["trash_path"]).read_text(), "alpha v1")
        rep2 = svc.tool_replace("library/archive-2026/a.md", rep1["sha256"], content="alpha v3")
        self.assertNotEqual(rep1["trash_path"], rep2["trash_path"])
        self.assertEqual((self.curated / rep2["trash_path"]).read_text(), "alpha v2")
        self.assertEqual((self.curated / "library/archive-2026/a.md").read_text(), "alpha v3")

        # CAS replace via drop_path stages, archives prior version, replaces, and unlinks drop source.
        drop_v4 = self.drop / "v4.md"
        drop_v4.write_text("alpha v4 from drop")
        rep_drop = svc.tool_replace("library/archive-2026/a.md", rep2["sha256"], drop_path="v4.md")
        self.assertEqual(rep_drop["status"], "replaced")
        self.assertTrue(rep_drop["drop_unlinked"])
        self.assertNotIn("warning", rep_drop)
        self.assertFalse(drop_v4.exists())
        self.assertEqual((self.curated / "library/archive-2026/a.md").read_text(), "alpha v4 from drop")
        self.assertEqual((self.curated / rep_drop["trash_path"]).read_text(), "alpha v3")
        with self.assertRaises(curator.CuratorError) as ctx:
            svc.tool_replace("library/archive-2026/a.md", rep_drop["sha256"], content="bad \ud800")
        self.assertEqual(ctx.exception.code, "invalid_argument")

        # 200-byte filename archives cleanly inside .trash/<stamp>/<name> without growing segment length.
        long_name = "a" * 197 + ".md"
        long_res = svc.tool_store_text(long_name, "long file")
        arch_long = svc.tool_archive(long_name, expected_sha256=long_res["sha256"])
        self.assertEqual(arch_long["status"], "archived")
        self.assertEqual((self.curated / arch_long["trash_path"]).read_text(), "long file")

        # Archive directory prunes empty parents within curated (never removing curated itself).
        arch_dir = svc.tool_archive("library/archive-2026")
        self.assertEqual(arch_dir["kind"], "directory")
        self.assertTrue((self.curated / arch_dir["trash_path"] / "a.md").is_file())
        self.assertFalse((self.curated / "library").exists())
        self.assertTrue(self.curated.is_dir())

        # CURATOR_ALLOW_REORG=false hides and rejects reorg tools.
        svc_ro = self._service(allow_reorg=False)
        router_ro = curator.MCPRouter(svc_ro)
        tool_names = [t["name"] for t in router_ro.schemas]
        self.assertNotIn("curator_move", tool_names)
        self.assertNotIn("curator_replace", tool_names)
        self.assertNotIn("curator_archive", tool_names)
        with self.assertRaises(curator.CuratorError) as ctx:
            svc_ro.tool_move("inbox/b.md", "inbox/c.md")
        self.assertEqual(ctx.exception.code, "reorg_disabled")
        rpc_resp = router_ro.route({
            "jsonrpc": "2.0",
            "id": 9,
            "method": "tools/call",
            "params": {"name": "curator_move", "arguments": {"src": "inbox/b.md", "dst": "inbox/c.md"}},
        })
        self.assertIn("error", rpc_resp)

    def test_drop_unlink_readonly_and_inplace_rewrite_preserve_commit(self) -> None:
        svc = self._service()

        # Read-only drop subdir: promote and replace still commit cleanly with warning.
        ro_dir = self.drop / "ro"
        ro_dir.mkdir()
        p1 = ro_dir / "doc.md"
        p2 = ro_dir / "doc-v2.md"
        p1.write_text("v1 content")
        p2.write_text("v2 content")
        os.chmod(ro_dir, 0o555)
        try:
            res = svc.tool_promote("ro/doc.md", "docs/doc.md")
            self.assertEqual(res["status"], "created")
            self.assertFalse(res["drop_unlinked"])
            self.assertIn("warning", res)
            self.assertEqual((self.curated / "docs/doc.md").read_text(), "v1 content")
            self.assertTrue(p1.exists())

            rep = svc.tool_replace("docs/doc.md", res["sha256"], drop_path="ro/doc-v2.md")
            self.assertEqual(rep["status"], "replaced")
            self.assertFalse(rep["drop_unlinked"])
            self.assertIn("warning", rep)
            self.assertEqual((self.curated / "docs/doc.md").read_text(), "v2 content")
            self.assertTrue(p2.exists())
        finally:
            os.chmod(ro_dir, 0o755)

        # In-place rewrite (same inode, changed size/mtime) after streaming: keep newer drop file.
        rew = self.drop / "rewritten.md"
        rew.write_text("original")
        orig_stream = curator._stream_fd_to_tmp

        def _stream_then_rewrite(fd, tmp_dir, max_bytes):
            out = orig_stream(fd, tmp_dir, max_bytes)
            with open(rew, "r+b") as fh:
                fh.write(b"newer longer content written in place")
                fh.flush()
            return out

        with mock.patch.object(curator, "_stream_fd_to_tmp", side_effect=_stream_then_rewrite):
            res2 = svc.tool_promote("rewritten.md", "docs/rewritten.md")
        self.assertEqual(res2["status"], "created")
        self.assertFalse(res2["drop_unlinked"])
        self.assertIn("warning", res2)
        self.assertEqual((self.curated / "docs/rewritten.md").read_text(), "original")
        self.assertEqual(rew.read_text(), "newer longer content written in place")

    def test_directory_move_rejects_stranding_beyond_max_depth(self) -> None:
        svc = self._service()
        svc.tool_store_text("src/nested/doc.md", "hello")
        # dst has 15 components + nested/doc.md (2 levels) = 17 > 16 -> rejected cleanly.
        deep_15 = "/".join(f"d{i}" for i in range(15))
        with self.assertRaises(curator.CuratorError) as ctx:
            svc.tool_move("src", deep_15)
        self.assertEqual(ctx.exception.code, "invalid_path")
        self.assertTrue((self.curated / "src/nested/doc.md").is_file())
        self.assertFalse((self.curated / "d0").exists())

        # dst has 14 components + 2 levels = 16 -> allowed.
        deep_14 = "/".join(f"ok{i}" for i in range(14))
        mv = svc.tool_move("src", deep_14)
        self.assertEqual(mv["status"], "moved")
        self.assertTrue((self.curated / deep_14 / "nested/doc.md").is_file())

    def test_directory_move_aborts_on_subtree_stat_error(self) -> None:
        svc = self._service()
        svc.tool_store_text("src2/sub/doc.md", "hello")

        class _FailingEntry:
            name = "sub"

            def stat(self, *, follow_symlinks=True):
                raise PermissionError(errno.EACCES, "denied")

        class _FailingScan:
            def __enter__(self):
                return iter([_FailingEntry()])

            def __exit__(self, *a):
                return False

        with mock.patch.object(os, "scandir", side_effect=lambda *_a, **_kw: _FailingScan()):
            with self.assertRaises(PermissionError):
                svc.tool_move("src2", "dst2/moved")
        self.assertTrue((self.curated / "src2/sub/doc.md").is_file())
        self.assertFalse((self.curated / "dst2").exists())

    def test_list_include_sha256_refreshes_metadata_from_opened_fd(self) -> None:
        svc = self._service()
        svc.tool_store_text("docs/a.md", "short")
        target = self.curated / "docs/a.md"
        orig_open_reg = curator._open_regular_fd
        swapped = {"done": False}

        def _swap_before_hash(parent_fd, name):
            if not swapped["done"] and name == "a.md":
                swapped["done"] = True
                new_body = b"much longer replacement body written before hash"
                target.write_bytes(new_body)
                os.utime(target, (1_700_000_000, 1_700_000_000))
            return orig_open_reg(parent_fd, name)

        with mock.patch.object(curator, "_open_regular_fd", side_effect=_swap_before_hash):
            listed = svc.tool_list("docs", include_sha256=True)
        self.assertEqual(len(listed["files"]), 1)
        item = listed["files"][0]
        expected = b"much longer replacement body written before hash"
        self.assertEqual(item["size"], len(expected))
        self.assertEqual(item["sha256"], hashlib.sha256(expected).hexdigest())
        self.assertEqual(item["mtime"], 1_700_000_000)
        self.assertNotIn("mtime_utc", item)

    def test_fetch_url_production_pinned_http_positive_path(self) -> None:
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        pdf_body = b"%PDF-1.7\nreal-http-pinned-fetch-ok\n"
        seen_headers: dict[str, str] = {}

        class _DocHandler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                return

            def do_GET(self):
                seen_headers["host"] = self.headers.get("Host", "")
                seen_headers["accept_encoding"] = self.headers.get("Accept-Encoding", "")
                self.send_response(200)
                self.send_header("Content-Type", "application/pdf")
                self.send_header("Content-Length", str(len(pdf_body)))
                self.end_headers()
                self.wfile.write(pdf_body)

        srv = ThreadingHTTPServer(("127.0.0.1", 0), _DocHandler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            svc = self._service()
            with mock.patch.object(curator, "resolve_public_ipv4", return_value=["127.0.0.1"]):
                res = svc.tool_fetch_url(f"http://example.com:{port}/paper.pdf", "web/paper.pdf")
            self.assertEqual(res["status"], "created")
            self.assertEqual(res["size"], len(pdf_body))
            self.assertEqual(res["sha256"], hashlib.sha256(pdf_body).hexdigest())
            self.assertEqual((self.curated / "web/paper.pdf").read_bytes(), pdf_body)
            self.assertEqual(seen_headers["host"], f"example.com:{port}")
            self.assertEqual(seen_headers["accept_encoding"], "identity")
        finally:
            srv.shutdown()
            srv.server_close()
            t.join(timeout=2)

    def test_status_uses_lazy_scandir(self) -> None:
        svc = self._service()
        for i in range(205):
            (self.drop / f"f{i:03d}.txt").write_text("x")
        with mock.patch.object(os, "listdir", side_effect=AssertionError("tool_status must use os.scandir")):
            st = svc.tool_status()
        self.assertEqual(st["drop_pending_count"], 200)
        self.assertTrue(st["drop_scan_truncated"])

    def test_renameat2_eexist_never_falls_back(self) -> None:
        svc = self._service()
        svc.tool_store_text("a.md", "alpha")
        svc.tool_store_text("b.md", "beta")

        def _fake_renameat2(*_args):
            ctypes.set_errno(errno.EEXIST)
            return -1

        svc_r2 = self._service(renameat2_fn=_fake_renameat2)
        with mock.patch("os.rename") as m_rename:
            with self.assertRaises(curator.CuratorError) as ctx:
                svc_r2.tool_move("a.md", "c.md")
            self.assertEqual(ctx.exception.code, "conflict")
            m_rename.assert_not_called()

    def test_fsync_dir_ignores_fuse_unsupported_errnos_and_propagates_eio(self) -> None:
        for name in ("EINVAL", "EBADF", "EROFS", "EOPNOTSUPP", "ENOTSUP", "ENOSYS"):
            code = getattr(errno, name, None)
            if code is None:
                continue
            with mock.patch.object(os, "fsync", side_effect=OSError(code, "unsupported")):
                curator._fsync_dir(0)
        with mock.patch.object(os, "fsync", side_effect=OSError(errno.EIO, "disk failure")):
            with self.assertRaises(OSError) as ctx:
                curator._fsync_dir(0)
        self.assertEqual(ctx.exception.errno, errno.EIO)

    def test_list_skips_dotfiles_and_symlinks_and_status_bounds_drop(self) -> None:
        svc = self._service()
        svc.tool_store_text("sub/doc.md", "hello")
        (self.curated / ".DS_Store").write_bytes(b"junk")
        (self.curated / ".trash").mkdir()
        (self.curated / ".trash" / "old.md").write_text("archived")
        (self.curated / "link.md").symlink_to(self.curated / "sub/doc.md")

        listed = svc.tool_list(depth=2)
        self.assertEqual([d["path"] for d in listed["directories"]], ["sub"])
        self.assertEqual([f["path"] for f in listed["files"]], ["sub/doc.md"])
        self.assertNotIn("sha256", listed["files"][0])

        # Leading slashes including "///" rejected cleanly.
        for bad_prefix in ("/", "///", "/sub"):
            with self.assertRaises(curator.CuratorError):
                svc.tool_list(path_prefix=bad_prefix)

        # Pagination + deferred include_sha256 hashing (only returned page hashed).
        svc.tool_store_text("sub/doc2.md", "second")
        with mock.patch.object(curator, "_hash_fd", wraps=curator._hash_fd) as m_hash:
            p1 = svc.tool_list(path_prefix="sub/", depth=1, limit=1, offset=0, include_sha256=True)
            self.assertEqual(m_hash.call_count, 1)
        self.assertTrue(p1["truncated"])
        self.assertEqual(p1["next_offset"], 1)
        self.assertEqual([f["path"] for f in p1["files"]], ["sub/doc.md"])
        self.assertEqual(len(p1["files"][0]["sha256"]), 64)
        p2 = svc.tool_list(path_prefix="sub", depth=1, limit=1, offset=p1["next_offset"], include_sha256=True)
        self.assertFalse(p2["truncated"])
        self.assertIsNone(p2["next_offset"])
        self.assertEqual([f["path"] for f in p2["files"]], ["sub/doc2.md"])

        # Unreadable entry skipped during include_sha256 hydration still advances pagination cleanly.
        orig_open = curator._open_regular_fd

        def _deny_doc2(pfd, leaf):
            if leaf == "doc2.md":
                raise PermissionError(errno.EACCES, "denied")
            return orig_open(pfd, leaf)

        with mock.patch.object(curator, "_open_regular_fd", side_effect=_deny_doc2):
            all_page = svc.tool_list(path_prefix="sub", depth=1, limit=200, offset=0, include_sha256=True)
        self.assertFalse(all_page["truncated"])
        self.assertIsNone(all_page["next_offset"])
        self.assertEqual([f["path"] for f in all_page["files"]], ["sub/doc.md"])

        # Deep nested drop tree triggers drop_scan_truncated rather than unbounded walk.
        deep = self.drop
        for i in range(6):
            deep = deep / f"d{i}"
            deep.mkdir()
        (deep / "leaf.pdf").write_bytes(b"x")
        st = svc.tool_status()
        self.assertTrue(st["drop_scan_truncated"])

        # Clean up d0 so wide empty-directory fanout exercises the scanned-entries cap independently.
        shutil.rmtree(self.drop / "d0")
        for i in range(210):
            (self.drop / f"empty_{i:03d}").mkdir()
        st2 = svc.tool_status()
        self.assertTrue(st2["drop_scan_truncated"])

    def test_set_non_dumpable_calls_prctl_on_linux_and_fails_closed(self) -> None:
        fake_libc = mock.Mock()
        fake_libc.prctl.return_value = 0
        with mock.patch.object(curator.sys, "platform", "linux"), \
                mock.patch.object(curator.ctypes, "CDLL", return_value=fake_libc):
            curator.set_non_dumpable()
        fake_libc.prctl.assert_called_once_with(4, 0, 0, 0, 0)

        fake_libc.prctl.return_value = -1
        with mock.patch.object(curator.sys, "platform", "linux"), \
                mock.patch.object(curator.ctypes, "CDLL", return_value=fake_libc), \
                mock.patch.object(curator.ctypes, "get_errno", return_value=1):
            with self.assertRaisesRegex(RuntimeError, "PR_SET_DUMPABLE"):
                curator.set_non_dumpable()


class CuratorHTTPTransportTests(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory(prefix="curator-http-")
        base = Path(self._td.name)
        curated = base / "curated"
        drop = base / "drop"
        curated.mkdir()
        drop.mkdir()
        cfg = curator.CuratorConfig(
            host="127.0.0.1",
            port=0,
            token="secret-bearer-token",
            curated_root=str(curated),
            drop_root=str(drop),
            library_prefix="/data/library/curated",
            library_subpath_parts=("curated",),
            allow_reorg=True,
            max_file_mb=2,
            max_file_bytes=2 * 1024 * 1024,
            max_text_bytes=2 * 1024 * 1024,
            fetch_timeout=10.0,
            allowed_extensions=curator.DEFAULT_DOC_EXTENSIONS,
            text_extensions=curator.DEFAULT_DOC_EXTENSIONS & curator.TEXT_EXTENSIONS,
            tmp_dir=str(base),
        )
        router = curator.MCPRouter(curator.CuratorService(cfg))
        self.server = curator.CuratorHTTPServer(router)
        self.port = self.server.server_address[1]
        self.server.config = curator.CuratorConfig(**{**cfg.__dict__, "port": self.port})
        self.server.allowed_hosts = curator._allowed_host_headers("127.0.0.1", self.port)
        self._thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self._thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self._thread.join(timeout=5)
        self._td.cleanup()

    def _raw_post(self, path: str, body: bytes, headers: dict[str, str]):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.putrequest("POST", path, skip_host=True, skip_accept_encoding=True)
            for k, v in headers.items():
                conn.putheader(k, v)
            conn.endheaders(body)
            resp = conn.getresponse()
            return resp.status, resp.read()
        finally:
            conn.close()

    def _auth_headers(self, body: bytes, **extra: str) -> dict[str, str]:
        h = {
            "Host": f"127.0.0.1:{self.port}",
            "Authorization": "Bearer secret-bearer-token",
            "Content-Type": "application/json",
            "Content-Length": str(len(body)),
        }
        h.update(extra)
        return h

    def test_http_mcp_protocol_and_security_guards(self) -> None:
        # Wrong Host -> 403.
        b = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}).encode()
        st, _ = self._raw_post("/mcp", b, self._auth_headers(b, Host="evil.example:8602"))
        self.assertEqual(st, 403)

        # Bare Host without port on non-80 -> 403.
        st, _ = self._raw_post("/mcp", b, self._auth_headers(b, Host="127.0.0.1"))
        self.assertEqual(st, 403)

        # Bad or malformed Origin -> 403 (never uncaught ValueError); port 0 and trailing colon rejected.
        self.assertFalse(curator._origin_allowed("http://127.0.0.1:0", "127.0.0.1", 80))
        self.assertFalse(curator._origin_allowed("http://127.0.0.1:", "127.0.0.1", 80))
        for bad_origin in (
            "http://127.0.0.1:9999",
            "http://[invalid",
            "http://127.0.0.1:abc",
            "http://127.0.0.1:99999",
            "http://127.0.0.1:0",
            "http://127.0.0.1:",
            f"http://127.0.0.1:{self.port}?",
            f"http://127.0.0.1:{self.port}#",
        ):
            st, _ = self._raw_post("/mcp", b, self._auth_headers(b, Origin=bad_origin))
            self.assertEqual(st, 403, msg=f"expected 403 for Origin={bad_origin!r}")
        st, raw = self._raw_post("/mcp", b, self._auth_headers(b, Origin=f"http://127.0.0.1:{self.port}"))
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(raw)["result"], {})

        # Lone surrogate in JSON tool args returns structured MCP isError instead of crashing.
        surr_b = (
            '{"jsonrpc":"2.0","id":8,"method":"tools/call","params":'
            '{"name":"curator_store_text","arguments":{"dst":"\\ud800.md","content":"hi"}}}'
        ).encode("utf-8")
        st, raw = self._raw_post("/mcp", surr_b, self._auth_headers(surr_b))
        self.assertEqual(st, 200)
        self.assertTrue(json.loads(raw)["result"]["isError"])

        # Missing, wrong, non-ASCII, or duplicate Bearer -> 401 (never uncaught TypeError).
        st, _ = self._raw_post("/mcp", b, self._auth_headers(b, Authorization="Bearer wrong"))
        self.assertEqual(st, 401)
        st, _ = self._raw_post("/mcp", b, self._auth_headers(b, Authorization="Bearer \xe9"))
        self.assertEqual(st, 401)
        # Duplicate Authorization header rejected with 401.
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.putrequest("POST", "/mcp", skip_host=True, skip_accept_encoding=True)
            conn.putheader("Host", f"127.0.0.1:{self.port}")
            conn.putheader("Authorization", "Bearer secret-bearer-token")
            conn.putheader("Authorization", "Bearer secret-bearer-token")
            conn.putheader("Content-Type", "application/json")
            conn.putheader("Content-Length", str(len(b)))
            conn.endheaders(b)
            self.assertEqual(conn.getresponse().status, 401)
        finally:
            conn.close()

        # Transfer-Encoding, wrong Content-Type, invalid/huge-digit Content-Length, oversize body, deep/huge-int JSON.
        st, _ = self._raw_post("/mcp", b, self._auth_headers(b, **{"Transfer-Encoding": "chunked"}))
        self.assertEqual(st, 411)
        st, _ = self._raw_post("/mcp", b, self._auth_headers(b, **{"Content-Type": "text/plain"}))
        self.assertEqual(st, 415)
        st, _ = self._raw_post("/mcp", b, self._auth_headers(b, **{"Content-Length": "-5"}))
        self.assertEqual(st, 411)
        st, _ = self._raw_post("/mcp", b"", self._auth_headers(b"", **{"Content-Length": str(curator._MAX_JSON_BODY + 1)}))
        self.assertEqual(st, 413)
        st, _ = self._raw_post("/mcp", b"", self._auth_headers(b"", **{"Content-Length": "9" * 5000}))
        self.assertEqual(st, 413)
        huge_int_b = (f'{{"jsonrpc":"2.0","id":{"9" * 5000},"method":"ping"}}').encode("utf-8")
        st, raw = self._raw_post("/mcp", huge_int_b, self._auth_headers(huge_int_b))
        self.assertEqual(st, 400)
        self.assertEqual(json.loads(raw)["error"]["code"], -32700)
        deep_b = (b'{"a":' * 12000) + b"1" + (b"}" * 12000)
        st, raw = self._raw_post("/mcp", deep_b, self._auth_headers(deep_b))
        self.assertEqual(st, 400)
        self.assertEqual(json.loads(raw)["error"]["code"], -32700)

        # Notification -> 202.
        notif = json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}).encode()
        st, _ = self._raw_post("/mcp", notif, self._auth_headers(notif))
        self.assertEqual(st, 202)

        # Initialize (including unhashable protocolVersion fallback), tools/list, tools/call.
        init_b = json.dumps({"jsonrpc": "2.0", "id": 2, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}}).encode()
        st, raw = self._raw_post("/mcp", init_b, self._auth_headers(init_b))
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(raw)["result"]["serverInfo"]["name"], "library-curator")

        bad_ver_b = json.dumps({"jsonrpc": "2.0", "id": 21, "method": "initialize", "params": {"protocolVersion": []}}).encode()
        st, raw = self._raw_post("/mcp", bad_ver_b, self._auth_headers(bad_ver_b))
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(raw)["result"]["protocolVersion"], "2024-11-05")

        call_b = json.dumps({
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "curator_store_text", "arguments": {"dst": "a.md", "content": "hi", "extra": 1}},
        }).encode()
        st, raw = self._raw_post("/mcp", call_b, self._auth_headers(call_b))
        self.assertEqual(st, 200)
        self.assertTrue(json.loads(raw)["result"]["isError"])

        # Modern MCP 2026-07-28 wire contract: server/discover, tools/list, tools/call (ok + isError), ping, -32022.
        modern_meta = {curator._VER_KEY: curator._MODERN}
        disc_b = json.dumps({"jsonrpc": "2.0", "id": 30, "method": "server/discover", "params": {"_meta": modern_meta}}).encode()
        st, raw = self._raw_post("/mcp", disc_b, self._auth_headers(disc_b))
        self.assertEqual(st, 200)
        disc_res = json.loads(raw)["result"]
        self.assertEqual(disc_res["resultType"], "complete")
        self.assertEqual(disc_res["cacheScope"], "public")
        self.assertIn(curator._MODERN, disc_res["supportedVersions"])

        list_b = json.dumps({"jsonrpc": "2.0", "id": 31, "method": "tools/list", "params": {"_meta": modern_meta}}).encode()
        st, raw = self._raw_post("/mcp", list_b, self._auth_headers(list_b))
        self.assertEqual(st, 200)
        list_res = json.loads(raw)["result"]
        self.assertEqual(list_res["resultType"], "complete")
        self.assertEqual(list_res["cacheScope"], "public")
        self.assertIsInstance(list_res["ttlMs"], int)

        ok_call_b = json.dumps({
            "jsonrpc": "2.0",
            "id": 32,
            "method": "tools/call",
            "params": {
                "_meta": modern_meta,
                "name": "curator_store_text",
                "arguments": {"dst": "/data/library/curated/modern.md", "content": "ok"},
            },
        }).encode()
        st, raw = self._raw_post("/mcp", ok_call_b, self._auth_headers(ok_call_b))
        self.assertEqual(st, 200)
        ok_res = json.loads(raw)["result"]
        self.assertEqual(ok_res["resultType"], "complete")
        self.assertFalse(ok_res.get("isError", False))

        err_call_b = json.dumps({
            "jsonrpc": "2.0",
            "id": 33,
            "method": "tools/call",
            "params": {
                "_meta": modern_meta,
                "name": "curator_store_text",
                "arguments": {"dst": "/data/library/curated/modern.sh", "content": "no"},
            },
        }).encode()
        st, raw = self._raw_post("/mcp", err_call_b, self._auth_headers(err_call_b))
        self.assertEqual(st, 200)
        err_res = json.loads(raw)["result"]
        self.assertEqual(err_res["resultType"], "complete")
        self.assertTrue(err_res["isError"])

        ping_modern_b = json.dumps({"jsonrpc": "2.0", "id": 34, "method": "ping", "params": {"_meta": modern_meta}}).encode()
        st, raw = self._raw_post("/mcp", ping_modern_b, self._auth_headers(ping_modern_b))
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(raw)["result"], {"resultType": "complete"})

        bad_modern_b = json.dumps({
            "jsonrpc": "2.0",
            "id": 35,
            "method": "tools/list",
            "params": {"_meta": {curator._VER_KEY: "2099-01-01"}},
        }).encode()
        st, raw = self._raw_post("/mcp", bad_modern_b, self._auth_headers(bad_modern_b))
        self.assertEqual(st, 200)
        bad_err = json.loads(raw)["error"]
        self.assertEqual(bad_err["code"], -32022)
        self.assertEqual(bad_err["data"]["supported"], [curator._MODERN])

        # GET /mcp -> 405; POST /other -> 404.
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request("GET", "/mcp")
            self.assertEqual(conn.getresponse().status, 405)
        finally:
            conn.close()
        st, _ = self._raw_post("/other", b, self._auth_headers(b))
        self.assertEqual(st, 404)

    def test_main_sigterm_shuts_down_without_spawning_thread(self) -> None:
        import signal

        with tempfile.TemporaryDirectory(prefix="curator-sig-") as td:
            curated = Path(td) / "curated"
            drop = Path(td) / "drop"
            curated.mkdir()
            drop.mkdir()
            serving = threading.Event()
            block_new_threads = threading.Event()
            orig_serve = curator.CuratorHTTPServer.serve_forever
            orig_start = threading.Thread.start

            def _guarded_start(t_self):
                if block_new_threads.is_set():
                    raise AssertionError("signal handler must not spawn a new Thread")
                return orig_start(t_self)

            def _notifying_serve(srv_self, *args, **kwargs):
                serving.set()
                return orig_serve(srv_self, *args, **kwargs)

            def _send_sigterm():
                self.assertTrue(serving.wait(timeout=5))
                block_new_threads.set()
                os.kill(os.getpid(), signal.SIGTERM)

            prev_term = signal.getsignal(signal.SIGTERM)
            prev_int = signal.getsignal(signal.SIGINT)
            cfg = curator.CuratorConfig(
                host="127.0.0.1",
                port=0,
                token="tok",
                curated_root=str(curated),
                drop_root=str(drop),
                library_prefix="/data/library/curated",
                library_subpath_parts=("curated",),
                allow_reorg=True,
                max_file_mb=2,
                max_file_bytes=2 * 1024 * 1024,
                max_text_bytes=2 * 1024 * 1024,
                fetch_timeout=10.0,
                allowed_extensions=curator.DEFAULT_DOC_EXTENSIONS,
                text_extensions=curator.DEFAULT_DOC_EXTENSIONS & curator.TEXT_EXTENSIONS,
                tmp_dir=td,
            )
            killer = threading.Thread(target=_send_sigterm, daemon=True)
            killer.start()
            with mock.patch.object(curator, "set_non_dumpable"), \
                    mock.patch.object(curator.CuratorConfig, "from_env", return_value=cfg), \
                    mock.patch.object(curator.CuratorHTTPServer, "serve_forever", _notifying_serve), \
                    mock.patch.object(threading.Thread, "start", _guarded_start):
                rc = curator.main()
            killer.join(timeout=2)
            self.assertEqual(rc, 0)
            self.assertEqual(signal.getsignal(signal.SIGTERM), prev_term)
            self.assertEqual(signal.getsignal(signal.SIGINT), prev_int)


if __name__ == "__main__":
    unittest.main()
