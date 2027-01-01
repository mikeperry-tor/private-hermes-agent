#!/usr/bin/env python3
"""Isolated live-stack smoke test for library-curator, anymd, and bibliotheque."""
from __future__ import annotations

from contextlib import contextmanager
import errno
import json
import os
from pathlib import Path
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "components/provisioning"))
from deployment import (  # noqa: E402
    compose_base,
    compose_files,
    engine,
    engine_command,
    inspect_launch,
    parse_launch,
    prepare_launch,
    remove_networks,
)
from provisioning import initialize_setup  # noqa: E402
import sidecars as sidecars_mod  # noqa: E402
from tests.smoke import (  # noqa: E402
    offline_tor_fixture,
    remove_storage_fixture,
    require_empty_project,
    storage_fixture,
)

PROJECT = "private-hermes-curator-test"
NETWORK_PREFIX = os.environ.get("NETWORK_PREFIX", "").strip() or "10.203"
IMAGE_PREFIX = os.environ.get("IMAGE_PREFIX", "").strip() or "private-hermes-test"

STUB_EMBEDDER_PY = r"""
import hashlib, json, math
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

def _vec(text):
    h = hashlib.sha256(text.encode("utf-8")).digest()
    raw = [((h[i] / 255.0) * 2.0 - 1.0) for i in range(4)]
    norm = math.sqrt(sum(x * x for x in raw)) or 1.0
    return [x / norm for x in raw]

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): return
    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n))
        inputs = body.get("input") or []
        if isinstance(inputs, str):
            inputs = [inputs]
        data = [{"index": i, "embedding": _vec(str(t))} for i, t in enumerate(inputs)]
        out = json.dumps({"data": data}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

ThreadingHTTPServer(("127.0.0.1", 18081), H).serve_forever()
"""

HERMES_PROBE_PY = r"""
import http.client, json, sys, time

prefix, curator_tok, bib_tok, anymd_key, teep_host_port = sys.argv[1:6]
host = f"{prefix}.84.3"

def raw_post_with_headers(port, body, headers):
    conn = http.client.HTTPConnection(host, port, timeout=15)
    try:
        conn.putrequest("POST", "/mcp", skip_host=True, skip_accept_encoding=True)
        hdrs = dict(headers)
        hdrs.setdefault("Content-Length", str(len(body)))
        for k, v in hdrs.items():
            conn.putheader(k, v)
        conn.endheaders(body)
        resp = conn.getresponse()
        resp_hdrs = {k.lower(): v for k, v in resp.getheaders()}
        return resp.status, resp.read(), resp_hdrs
    finally:
        conn.close()

def raw_post(port, body, headers):
    st, raw, _ = raw_post_with_headers(port, body, headers)
    return st, raw

sessions = {}

def mcp_call(port, headers, method, params=None, rid=1):
    payload = {"jsonrpc": "2.0", "id": rid, "method": method}
    if params is not None:
        payload["params"] = params
    body = json.dumps(payload).encode("utf-8")
    hdrs = {
        "Host": f"{host}:{port}",
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "Content-Length": str(len(body)),
        **headers,
    }
    if port in sessions:
        hdrs["Mcp-Session-Id"] = sessions[port]
    st, raw = raw_post(port, body, hdrs)
    assert st == 200, (port, method, st, raw[:300])
    text = raw.decode("utf-8", errors="replace").strip()
    if text.startswith("event:") or "\ndata:" in text:
        for line in text.splitlines():
            if line.startswith("data:"):
                data = line[5:].strip()
                if data:
                    return json.loads(data)
    return json.loads(text)

def tool_json(port, headers, name, arguments):
    res = mcp_call(port, headers, "tools/call", {"name": name, "arguments": arguments})
    assert "result" in res, res
    r = res["result"]
    txt = r["content"][0]["text"]
    return bool(r.get("isError")), json.loads(txt) if txt.startswith("{") else txt

cur_h = {"Authorization": f"Bearer {curator_tok}"}
bib_h = {"Authorization": f"Bearer {bib_tok}"}
any_h = {"X-API-Key": anymd_key}

# Wait for all three MCP endpoints to respond.
for port, hdrs in ((8602, cur_h), (8601, bib_h), (8080, any_h)):
    last_err = None
    for _ in range(40):
        try:
            st, raw, resp_hdrs = raw_post_with_headers(
                port,
                json.dumps({
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2024-11-05",
                        "capabilities": {},
                        "clientInfo": {"name": "smoke", "version": "1"},
                    },
                }).encode("utf-8"),
                {
                    "Host": f"{host}:{port}",
                    "Content-Type": "application/json",
                    "Accept": "application/json, text/event-stream",
                    **hdrs,
                },
            )
            assert st == 200, (port, st, raw[:300])
            sid = resp_hdrs.get("mcp-session-id")
            if sid:
                sessions[port] = sid
            break
        except Exception as exc:
            last_err = exc
            time.sleep(0.5)
    else:
        raise RuntimeError(f"MCP port {port} did not become ready: {last_err!r}")

# Auth and Host negative checks on library-curator.
ping_b = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}).encode()
st, _ = raw_post(8602, ping_b, {"Host": f"{host}:8602", "Authorization": "Bearer wrong", "Content-Type": "application/json", "Content-Length": str(len(ping_b))})
assert st == 401, st
st, _ = raw_post(8602, ping_b, {"Host": "evil.example:8602", "Authorization": f"Bearer {curator_tok}", "Content-Type": "application/json", "Content-Length": str(len(ping_b))})
assert st == 403, st

# 1. Nested curator_store_text using unified /data/library/curated/... path.
err, saved = tool_json(8602, cur_h, "curator_store_text", {"dst": "/data/library/curated/notes/2026/summary.md", "content": "Quantum lattice summary note for bibliotheque indexing.\n" * 3})
assert not err and saved["status"] == "created", saved
assert saved["path"] == "/data/library/curated/notes/2026/summary.md", saved
assert "relpath" not in saved and "anymd_path" not in saved, saved

err, saved_move = tool_json(8602, cur_h, "curator_store_text", {"dst": "/data/library/curated/notes/2026/keep-moved.md", "content": "GIRAFFE_SURVIVING_MOVE_TOKEN enduring document content for move reuse.\n" * 3})
assert not err and saved_move["status"] == "created", saved_move

# 1b. Forbidden paths outside writable root (readonly, sibling prefix, bare root) fail closed.
for bad_out in ("/data/library/readonly/evil.md", "/data/library/curated2/evil.md", "readonly/evil.md"):
    err, res = tool_json(8602, cur_h, "curator_store_text", {"dst": bad_out, "content": "blocked"})
    assert err and res["code"] == "outside_writable_root", (bad_out, res)
    assert res["writable_root"] == "/data/library/curated", res
err, res = tool_json(8602, cur_h, "curator_list", {"path_prefix": "/"})
assert err and res["code"] == "invalid_path", res

# 2. curator_promote from /mnt/library-drop (staged by executor) using library-relative path.
err, prom = tool_json(8602, cur_h, "curator_promote", {"drop_path": "staged/report.txt", "dst": "curated/reports/2026/report.txt"})
assert not err and prom["status"] == "created", prom
assert prom["path"] == "/data/library/curated/reports/2026/report.txt", prom

# 3. Forbidden symlink and FIFO in /mnt/library-drop rejected cleanly.
for bad_drop in ("sym.txt", "pipe.txt"):
    err, res = tool_json(8602, cur_h, "curator_promote", {"drop_path": bad_drop, "dst": f"/data/library/curated/reports/{bad_drop}"})
    assert err, (bad_drop, res)

# 4. Forbidden SSRF targets rejected by curator_fetch_url (loopback, Docker/Podman
#    host aliases, Netavark gateways, published teep host port, sibling sidecar).
for bad_url in (
    "http://127.0.0.1:18081/v1",
    "http://198.18.255.254:8081/doc.pdf",
    f"http://198.18.255.254:{teep_host_port}/health",
    "http://169.254.1.2:8080/doc.pdf",
    f"http://169.254.1.2:{teep_host_port}/health",
    f"http://{prefix}.84.1:8080/doc.pdf",
    f"http://{prefix}.92.1:8080/doc.pdf",
    f"http://{host}:8080/mcp",
):
    err, res = tool_json(8602, cur_h, "curator_fetch_url", {"url": bad_url, "dst": "/data/library/curated/web/bad.pdf"})
    assert err and res["code"] in ("invalid_url", "ssrf_blocked"), (bad_url, res)

# 5. Forbidden extension bypass on curator_move rejected.
err, res = tool_json(8602, cur_h, "curator_move", {"src": "/data/library/curated/notes/2026/summary.md", "dst": "/data/library/curated/notes/2026/summary.sh"})
assert err and res["code"] == "disallowed_extension", res

# 6. anymd immediately reads the promoted file at prom["path"] (/data/library/curated/reports/2026/report.txt).
anymd_tool_defs = mcp_call(8080, any_h, "tools/list")["result"]["tools"]
assert anymd_tool_defs, "anymd returned no tools"
read_def = next(
    (t for t in anymd_tool_defs if any(k in t["name"] for k in ("convert", "read", "anymd"))),
    anymd_tool_defs[0],
)
req_fields = (read_def.get("inputSchema") or {}).get("required") or []
arg_key = req_fields[0] if req_fields else "source"
any_res = mcp_call(8080, any_h, "tools/call", {"name": read_def["name"], "arguments": {arg_key: prom["path"]}})
any_text = json.dumps(any_res)
assert not any_res.get("result", {}).get("isError"), any_text[:400]
assert "ZEBRA_CURATED_REPORT_TOKEN" in any_text, any_text[:400]

# 7. bibliotheque_reindex + bibliotheque_search finds the promoted report with matching path.
err, trig = tool_json(8601, bib_h, "bibliotheque_reindex", {})
assert not err and trig["status"] == "started", trig
for _ in range(60):
    err, st_bib = tool_json(8601, bib_h, "bibliotheque_status", {})
    assert not err, st_bib
    last = st_bib.get("last_reindex") or {}
    if last.get("state") == "succeeded":
        break
    assert last.get("state") != "failed", st_bib
    time.sleep(0.5)
else:
    raise RuntimeError(f"bibliotheque_reindex did not complete: {st_bib}")

err, hits = tool_json(8601, bib_h, "bibliotheque_search", {"query": "ZEBRA_CURATED_REPORT_TOKEN", "k": 5})
assert not err, hits
assert any(h["uri"] == prom["path"] for h in hits["results"]), hits

# 8. curator_list (exact set + include_sha256, confirming forbidden writes stayed absent),
#    curator_move (file and directory, including a surviving unchanged move),
#    curator_replace (CAS), curator_archive, and reindex move-reuse + reap.
err, listed = tool_json(8602, cur_h, "curator_list", {"depth": 3, "include_sha256": True})
assert not err and listed["total_files"] == 3 and listed["base"] == "/data/library/curated", listed
assert {f["path"] for f in listed["files"]} == {
    "/data/library/curated/notes/2026/summary.md",
    "/data/library/curated/notes/2026/keep-moved.md",
    "/data/library/curated/reports/2026/report.txt",
}, listed
assert all(len(f.get("sha256", "")) == 64 for f in listed["files"]), listed

err, mv_file = tool_json(8602, cur_h, "curator_move", {"src": "/data/library/curated/notes/2026/summary.md", "dst": "/data/library/curated/notes/2026/summary-v1.md"})
assert not err and mv_file["status"] == "moved" and mv_file["kind"] == "file", mv_file
assert mv_file["path"] == "/data/library/curated/notes/2026/summary-v1.md", mv_file

err, mv_keep = tool_json(8602, cur_h, "curator_move", {"src": "/data/library/curated/notes/2026/keep-moved.md", "dst": "/data/library/curated/organized/keep-moved-v2.md"})
assert not err and mv_keep["status"] == "moved" and mv_keep["kind"] == "file", mv_keep
assert mv_keep["path"] == "/data/library/curated/organized/keep-moved-v2.md", mv_keep

err, mv_dir = tool_json(8602, cur_h, "curator_move", {"src": "curated/reports/2026", "dst": "curated/organized/reports-2026"})
assert not err and mv_dir["status"] == "moved" and mv_dir["kind"] == "directory", mv_dir

# Moving a directory onto an existing empty directory must fail closed with conflict
# on the live host bind filesystem (APFS/VirtioFS, ext4, or FUSE-T).
err, mv_empty = tool_json(8602, cur_h, "curator_move", {"src": "/data/library/curated/organized/reports-2026", "dst": "/data/library/curated/empty-target"})
assert err and mv_empty["code"] == "conflict", mv_empty

err, rep = tool_json(8602, cur_h, "curator_replace", {
    "dst": "/data/library/curated/notes/2026/summary-v1.md",
    "expected_sha256": saved["sha256"],
    "content": "Updated summary content replacing v1 cleanly.\n" * 3,
})
assert not err and rep["status"] == "replaced" and rep["trash_path"].startswith("/data/library/curated/.trash/"), rep

err, arch = tool_json(8602, cur_h, "curator_archive", {"src": "/data/library/curated/organized/reports-2026/report.txt"})
assert not err and arch["status"] == "archived" and arch["trash_path"].startswith("/data/library/curated/.trash/"), arch

err, trig2 = tool_json(8601, bib_h, "bibliotheque_reindex", {})
assert not err and trig2["status"] == "started", trig2
for _ in range(60):
    err, st_bib = tool_json(8601, bib_h, "bibliotheque_status", {})
    assert not err, st_bib
    last = st_bib.get("last_reindex") or {}
    if last.get("state") == "succeeded":
        break
    assert last.get("state") != "failed", st_bib
    time.sleep(0.5)
else:
    raise RuntimeError(f"second bibliotheque_reindex did not complete: {st_bib}")
assert "1 moved" in (last.get("summary") or ""), last
err, hits2 = tool_json(8601, bib_h, "bibliotheque_search", {"query": "ZEBRA_CURATED_REPORT_TOKEN", "k": 5})
assert not err, hits2
assert not any("report.txt" in h["uri"] for h in hits2["results"]), hits2

err, hits_mv = tool_json(8601, bib_h, "bibliotheque_search", {"query": "GIRAFFE_SURVIVING_MOVE_TOKEN", "k": 5})
assert not err, hits_mv
assert any(h["uri"] == "/data/library/curated/organized/keep-moved-v2.md" for h in hits_mv["results"]), hits_mv
assert not any("keep-moved.md" in h["uri"] for h in hits_mv["results"]), hits_mv

print("HERMES_MCP_PROBE_PASS")
"""

REORG_DISABLED_PROBE_PY = r"""
import http.client, json, sys, time

prefix, curator_tok = sys.argv[1:3]
host = f"{prefix}.84.3"
hdrs = {"Host": f"{host}:8602", "Authorization": f"Bearer {curator_tok}", "Content-Type": "application/json"}

def call(method, params=None):
    payload = {"jsonrpc": "2.0", "id": 1, "method": method}
    if params is not None:
        payload["params"] = params
    body = json.dumps(payload).encode()
    conn = http.client.HTTPConnection(host, 8602, timeout=10)
    try:
        conn.putrequest("POST", "/mcp", skip_host=True, skip_accept_encoding=True)
        for k, v in {**hdrs, "Content-Length": str(len(body))}.items():
            conn.putheader(k, v)
        conn.endheaders(body)
        resp = conn.getresponse()
        assert resp.status == 200, resp.status
        return json.loads(resp.read())
    finally:
        conn.close()

for _ in range(30):
    try:
        call("ping")
        break
    except Exception:
        time.sleep(0.5)
else:
    raise RuntimeError("library-curator did not restart")

names = {t["name"] for t in call("tools/list")["result"]["tools"]}
assert not (names & {"curator_move", "curator_replace", "curator_archive"}), names
for tool_name, arguments in (
    ("curator_move", {"src": "a.md", "dst": "b.md"}),
    ("curator_replace", {"dst": "a.md", "expected_sha256": "0" * 64, "content": "x"}),
    ("curator_archive", {"src": "a.md"}),
):
    res = call("tools/call", {"name": tool_name, "arguments": arguments})
    assert "error" in res, (tool_name, res)
print("REORG_DISABLED_PASS")
"""

TCP_BLOCKED_PY = r"""
import socket, sys
for target in sys.argv[1:]:
    host, port = target.rsplit(":", 1)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(2)
        try:
            rc = s.connect_ex((host, int(port)))
        except OSError:
            rc = 1
        assert rc != 0, f"unexpectedly connected to forbidden target {target}"
print("TCP_BLOCKED_PASS")
"""

TCP_ALLOWED_PY = r"""
import socket, sys, time
for target in sys.argv[1:]:
    host, port = target.rsplit(":", 1)
    for _ in range(30):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(2)
            if s.connect_ex((host, int(port))) == 0:
                break
        time.sleep(0.5)
    else:
        raise RuntimeError(f"allowed target did not become reachable: {target}")
print("TCP_ALLOWED_PASS")
"""

HERMES_SDK_PROBE_PY = r"""
import asyncio, json, sys
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

sys.path.insert(0, "/opt/hermes")
from tools.mcp.structured_output import install_lenient_output_validation

prefix, curator_tok, bib_tok = sys.argv[1:4]
host = f"{prefix}.84.3"

async def run():
    async with httpx.AsyncClient(
        headers={"Authorization": f"Bearer {curator_tok}"},
        timeout=httpx.Timeout(15.0),
    ) as client:
        async with streamable_http_client(
            f"http://{host}:8602/mcp", http_client=client
        ) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                install_lenient_output_validation(session, "library-curator")
                disc = await session.discover()
                assert "2026-07-28" in disc.supported_versions, disc
                assert session.protocol_version == "2026-07-28", session.protocol_version
                await session.send_ping()
                listed = await session.list_tools()
                names = {t.name for t in listed.tools}
                assert len(names) == 8 and "curator_store_text" in names, names

                ok = await session.call_tool(
                    "curator_store_text",
                    {"dst": "/data/library/curated/sdk/probe.md", "content": "Hermes MCP SDK 2026-07-28 verification note.\n" * 2},
                )
                assert not ok.is_error, ok
                ok_data = json.loads(ok.content[0].text)
                assert ok_data["status"] == "created" and ok_data["path"] == "/data/library/curated/sdk/probe.md", ok_data

                err = await session.call_tool(
                    "curator_store_text",
                    {"dst": "/data/library/curated/sdk/bad.sh", "content": "blocked"},
                )
                assert err.is_error, err
                err_data = json.loads(err.content[0].text)
                assert err_data["code"] == "disallowed_extension", err_data

    async with httpx.AsyncClient(
        headers={"Authorization": f"Bearer {bib_tok}"},
        timeout=httpx.Timeout(15.0),
    ) as client:
        async with streamable_http_client(
            f"http://{host}:8601/mcp", http_client=client
        ) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                install_lenient_output_validation(session, "bibliotheque")
                disc = await session.discover()
                assert "2026-07-28" in disc.supported_versions, disc
                listed = await session.list_tools()
                names = {t.name for t in listed.tools}
                assert "bibliotheque_reindex" in names, names

asyncio.run(run())
print("HERMES_SDK_PROBE_PASS")
"""


def _run(cmd: list[str], *, env: dict[str, str] | None = None, check: bool = True) -> subprocess.CompletedProcess:
    proc = subprocess.run(cmd, cwd=ROOT, env=env, check=False, text=True, capture_output=True)
    if check and proc.returncode != 0:
        if proc.stdout:
            sys.stderr.write(f"--- stdout ---\n{proc.stdout}\n")
        if proc.stderr:
            sys.stderr.write(f"--- stderr ---\n{proc.stderr}\n")
        raise RuntimeError(f"Command failed with exit code {proc.returncode}: {' '.join(cmd[:6])}")
    return proc


def _restore_env(previous: dict[str, str | None]) -> None:
    for key, value in previous.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value


def _configure_curated_dir_permissions(curated_dir: Path) -> bool:
    """Configure Linux POSIX ACLs matching README when available; fall back to 0777."""
    if sys.platform == "linux" and shutil.which("setfacl"):
        os.chmod(curated_dir, 0o700)
        if engine() == "podman":
            acl_spec = "u:0:rwX,u:10000:rwX,u:10001:rX,u:10006:rX"
            def_spec = "d:u:0:rwX,d:u:10000:rwX,d:u:10001:rX,d:u:10006:rX"
            cmd = [*engine_command(), "unshare", "setfacl", "-m", acl_spec, "-m", def_spec, "--", str(curated_dir)]
        else:
            uid = os.getuid()
            acl_spec = f"u:{uid}:rwX,u:10000:rwX,u:10001:rX,u:10006:rX"
            def_spec = f"d:u:{uid}:rwX,d:u:10000:rwX,d:u:10001:rX,d:u:10006:rX"
            cmd = ["setfacl", "-m", acl_spec, "-m", def_spec, "--", str(curated_dir)]
        res = subprocess.run(cmd, text=True, capture_output=True, check=False)
        if res.returncode == 0:
            return True
        sys.stderr.write(
            f"Note: setfacl unavailable on {curated_dir} ({res.stderr.strip()}); falling back to 0777.\n"
        )
    os.chmod(curated_dir, 0o777)
    return False


def _rmtree_lstat(root: Path) -> None:
    """Recursively remove root using os.listdir and os.lstat.

    Avoids Python's _rmtree_safe_fd trusting dir_fd scandir d_type, which can
    misclassify directories on FUSE-T and Cryptomator mounts and call
    os.unlink() on a directory (PermissionError). Best-effort traverses all
    siblings before raising the first ENOTEMPTY/EBUSY/EACCES so a single
    silly-renamed directory never blocks deleting sibling real files.
    """
    first_err: OSError | None = None

    def _walk(path: Path) -> None:
        nonlocal first_err
        for name in os.listdir(path):
            if sys.platform == "darwin" and name.startswith(".smbdelete"):
                # FUSE-T / macOS SMB silly-rename placeholder: SMB removes it once
                # VirtioFS closes the last handle; retrying rmdir waits for it.
                continue
            child = path / name
            try:
                st = os.lstat(child)
            except FileNotFoundError:
                continue
            if stat.S_ISDIR(st.st_mode):
                _walk(child)
            else:
                try:
                    os.unlink(child)
                except FileNotFoundError:
                    pass
                except OSError as exc:
                    if first_err is None:
                        first_err = exc
        try:
            os.rmdir(path)
        except FileNotFoundError:
            pass
        except OSError as exc:
            if first_err is None:
                first_err = exc

    _walk(root)
    if first_err is not None:
        raise first_err


def _only_smbdelete_remains(root: Path) -> bool:
    """Return True if root contains only empty dirs and macOS .smbdelete* placeholders."""
    if not root.exists():
        return True
    for name in os.listdir(root):
        child = root / name
        try:
            st = os.lstat(child)
        except FileNotFoundError:
            continue
        if stat.S_ISDIR(st.st_mode):
            if not _only_smbdelete_remains(child):
                return False
        elif not name.startswith(".smbdelete"):
            return False
    return True


@contextmanager
def _docs_root_fixture(data_root: Path):
    """Yield docs_root, creating a disposable subdir under CURATOR_SMOKE_DOCS_PARENT when set."""
    raw_parent = os.environ.get("CURATOR_SMOKE_DOCS_PARENT", "").strip()
    if not raw_parent:
        yield data_root / "docs"
        return
    parent = Path(raw_parent)
    if not parent.is_absolute():
        raise ValueError("CURATOR_SMOKE_DOCS_PARENT must be an absolute directory path.")
    st = os.lstat(parent)
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
        raise ValueError("CURATOR_SMOKE_DOCS_PARENT must be an existing real directory, not a symlink.")
    ext_root = Path(tempfile.mkdtemp(prefix="private-hermes-curator-docs-", dir=parent))
    marker = secrets.token_hex(16)
    try:
        (ext_root / ".test-storage").write_text(marker)
        yield ext_root / "docs"
    finally:
        # FUSE-T (SMB) / Cryptomator / iCloud Drive can leave .smbdelete*
        # silly-rename placeholders while Docker Desktop's VirtioFS cache holds
        # an open host vnode after container teardown. Retry briefly; on macOS,
        # if every real file was removed and only .smbdelete* placeholders
        # remain, report the path instead of failing an otherwise passing run.
        delays = (0.5, 1.0, 2.0)
        retry_errnos = (
            (errno.ENOTEMPTY, errno.EBUSY, errno.EACCES)
            if sys.platform == "darwin"
            else (errno.ENOTEMPTY, errno.EBUSY)
        )
        for attempt in range(len(delays) + 1):
            if not ext_root.exists():
                break
            try:
                if sys.platform == "darwin":
                    _rmtree_lstat(ext_root)
                else:
                    remove_storage_fixture(ext_root, marker, image=f"{IMAGE_PREFIX}-agent:local")
                break
            except OSError as exc:
                if exc.errno not in retry_errnos:
                    raise
                if attempt == len(delays):
                    if sys.platform == "darwin" and _only_smbdelete_remains(ext_root):
                        sys.stderr.write(
                            f"Note: macOS SMB/FUSE-T retained .smbdelete* placeholder(s) under {ext_root} "
                            "while Docker Desktop's VirtioFS cache still holds the vnode; remove it once released.\n"
                        )
                        break
                    raise
                time.sleep(delays[attempt])


def main() -> int:
    curator_tok = secrets.token_hex(16)
    bib_tok = secrets.token_hex(16)
    anymd_key = secrets.token_hex(16)

    compose_cmd: list[str] | None = None
    previous_env: dict[str, str | None] = {}
    with (
        storage_fixture(project=PROJECT, extra_volumes=("anymd-cache", "bibliotheque-data")) as data_root,
        offline_tor_fixture(),
        _docs_root_fixture(data_root) as docs_root,
    ):
        curated_dir = docs_root / "curated"
        ro_dir = docs_root / "readonly"
        empty_target = curated_dir / "empty-target"
        overlay_file = data_root / "curator-smoke-compose.yaml"

        ro_dir.mkdir(parents=True)
        curated_dir.mkdir(parents=True)
        os.chmod(docs_root, 0o755)
        os.chmod(ro_dir, 0o755)
        acl_active = _configure_curated_dir_permissions(curated_dir)
        empty_target.mkdir()
        if not acl_active:
            os.chmod(empty_target, 0o755)
        (ro_dir / "existing.txt").write_text(
            "Existing read-only operator document for bibliotheque baseline.\n" * 2
        )
        os.chmod(ro_dir / "existing.txt", 0o644)
        # Non-POSIX mounts such as macOS webdavfs synthesize fixed 0700 mode
        # bits for every file and directory even after chmod(0o644).
        posix_modes = stat.S_IMODE((ro_dir / "existing.txt").stat().st_mode) == 0o644

        allowlist_file = data_root / "mcp-allowlist.json"
        allowlist_file.write_text(json.dumps([
            {"ip": f"{NETWORK_PREFIX}.84.3", "port": 8080},
            {"ip": f"{NETWORK_PREFIX}.84.3", "port": 8601},
            {"ip": f"{NETWORK_PREFIX}.84.3", "port": 8602},
        ]) + "\n")
        os.chmod(allowlist_file, 0o644)

        # Exercise production prefix derivation against the real sidecar Compose files
        # in an isolated temp project so operator sidecar .env files are never read.
        def _dotenv_val(raw: str) -> str:
            if "'" not in raw:
                return f"'{raw}'"
            escaped = raw.replace("\\", "\\\\").replace('"', '\\"').replace("$", "\\$")
            return f'"{escaped}"'

        derive_root = data_root / "derive-project"
        for name, env_line in (
            ("anymd", f"ANYMD_DOCS_DIR={_dotenv_val(str(docs_root))}\n"),
            ("bibliotheque", f"BIBLIOTHEQUE_DOCS_DIR={_dotenv_val(str(docs_root))}\n"),
            ("library-curator", f"CURATOR_DOCS_DIR={_dotenv_val(str(curated_dir))}\n"),
        ):
            sdir = derive_root / "sidecars" / name
            sdir.mkdir(parents=True)
            (sdir / "compose.yaml").write_text((ROOT / "sidecars" / name / "compose.yaml").read_text())
            (sdir / ".env").write_text(env_line)
        (derive_root / ".env").write_text("ENABLED_SIDECARS=anymd,bibliotheque,library-curator\n")
        cur_spec = sidecars_mod.SidecarSpec(
            spec="library-curator",
            directory=derive_root / "sidecars" / "library-curator",
            compose_file=derive_root / "sidecars" / "library-curator" / "compose.yaml",
            env_file=derive_root / "sidecars" / "library-curator" / ".env",
            services=("library-curator",),
            build_services=("library-curator",),
            is_custom=False,
        )
        saved_derive_env = {
            k: os.environ.pop(k, None)
            for k in (
                "COMPOSE_ENV_FILES",
                "ANYMD_DOCS_DIR",
                "BIBLIOTHEQUE_DOCS_DIR",
                "CURATOR_DOCS_DIR",
                "ENABLED_SIDECARS",
            )
        }
        try:
            derived_prefix = sidecars_mod.derive_curator_library_prefix(derive_root, cur_spec)
        finally:
            for k, v in saved_derive_env.items():
                if v is not None:
                    os.environ[k] = v
        assert derived_prefix == "/data/library/curated", derived_prefix

        sidecar_resolv = str(data_root / "sidecar-resolv.conf")
        overlay_file.write_text(
            f"""services:
  stub-embedder:
    image: {IMAGE_PREFIX}-library-curator:local
    network_mode: service:sidecar-egress-net
    depends_on:
      sidecar-egress-net:
        condition: service_healthy
    user: "10000:10000"
    cap_drop: [ALL]
    security_opt: [no-new-privileges:true]
    read_only: true
    tmpfs: [/tmp:mode=1777]
    entrypoint: [python3, -c]
    command: [{json.dumps(STUB_EMBEDDER_PY)}]
  anymd:
    env_file: !reset []
    environment:
      MCP_API_KEY: {json.dumps(anymd_key)}
    volumes:
      - type: bind
        source: {sidecar_resolv}
        target: /etc/resolv.conf
        read_only: true
        bind: {{create_host_path: false}}
  bibliotheque:
    env_file: !reset []
    environment:
      BIBLIOTHEQUE_HTTP_TOKEN: {json.dumps(bib_tok)}
      BIBLIOTHEQUE_REINDEX_INTERVAL_MINUTES: "0"
      BIBLIOTHEQUE_ALLOW_MCP_REINDEX: "true"
      BIBLIOTHEQUE_VECTOR_BACKEND: "sqlite-vec"
      BIBLIOTHEQUE_EMBEDDING_BASE_URL: "http://127.0.0.1:18081/v1"
      BIBLIOTHEQUE_EMBEDDING_MODEL: "stub-embed"
      BIBLIOTHEQUE_EMBEDDING_API_KEY: ""
    volumes:
      - type: bind
        source: {sidecar_resolv}
        target: /etc/resolv.conf
        read_only: true
        bind: {{create_host_path: false}}
  library-curator:
    env_file: !reset []
    environment:
      CURATOR_HTTP_TOKEN: {json.dumps(curator_tok)}
      PRIVATE_HERMES_CURATOR_LIBRARY_PREFIX: {json.dumps(derived_prefix)}
      CURATOR_ALLOW_REORG: "${{CURATOR_TEST_ALLOW_REORG:-true}}"
    volumes:
      - type: bind
        source: {sidecar_resolv}
        target: /etc/resolv.conf
        read_only: true
        bind: {{create_host_path: false}}
"""
        )

        overrides = {
            "COMPOSE_PROJECT_NAME": PROJECT,
            "IMAGE_PREFIX": IMAGE_PREFIX,
            "NETWORK_PREFIX": NETWORK_PREFIX,
            "ANYMD_DOCS_DIR": str(docs_root),
            "BIBLIOTHEQUE_DOCS_DIR": str(docs_root),
            "CURATOR_DOCS_DIR": str(curated_dir),
            "SIDECAR_INTEGRATIONS_ALLOWED_HOST_PORTS": "none",
            "SIDECAR_INTEGRATIONS_LAN_ENDPOINTS": "none",
            "HERMES_INTEGRATIONS_ALLOWED_HOST_PORTS": "none",
            "HERMES_INTEGRATIONS_LAN_ENDPOINTS": "none",
            "ENABLED_SIDECARS": "",
            "TEEP_ENABLED": "true",
            "CURATOR_TEST_ALLOW_REORG": "true",
        }
        for key, value in overrides.items():
            previous_env[key] = os.environ.get(key)
            os.environ[key] = value

        try:
            candidate_cmd = [
                *compose_base(),
                "-p",
                PROJECT,
                *compose_files(
                    False,
                    extra=(
                        "tests/compose.yaml",
                        "tests/offline-tor-compose.yaml",
                        "sidecars/anymd/compose.yaml",
                        "sidecars/bibliotheque/compose.yaml",
                        "sidecars/library-curator/compose.yaml",
                        str(overlay_file),
                    ),
                ),
            ]
            model, networked = inspect_launch(candidate_cmd, parse_launch(("up",)))
            model_volumes = tuple((model or {}).get("volumes") or ())
            require_empty_project(PROJECT, extra_volumes=model_volumes)
            compose_cmd = candidate_cmd
            if networked:
                prepare_launch(compose_cmd, model)
            initialize_setup(compose_cmd)
            _run([*compose_cmd, "up", "-d", "--no-build", "--no-deps", "--wait", "tor"])
            _run([
                *compose_cmd, "up", "-d", "--no-build", "--no-deps", "--wait",
                "agent-net", "executor-net", "sidecar-egress-net",
            ])
            _run([
                *compose_cmd, "up", "-d", "--no-build", "--no-deps",
                "executor", "teep", "hermes", "stub-embedder", "anymd", "bibliotheque", "library-curator",
            ])

            # Confirm teep is actively listening and reachable from hermes before testing sidecar denial.
            teep_ok = _run([
                *compose_cmd,
                "exec",
                "-T",
                "--user",
                "10000:10000",
                "hermes",
                "/opt/hermes/.venv/bin/python",
                "-c",
                TCP_ALLOWED_PY,
                f"{NETWORK_PREFIX}.83.3:8337",
            ])
            assert "TCP_ALLOWED_PASS" in teep_ok.stdout, teep_ok.stdout + teep_ok.stderr

            # Stage valid file, symlink, and FIFO inside executor's /mnt/library-drop as UID 10000.
            stage_sh = (
                "mkdir -p /mnt/library-drop/staged && "
                "printf 'ZEBRA_CURATED_REPORT_TOKEN repeated for indexing threshold.\\n"
                "ZEBRA_CURATED_REPORT_TOKEN second line.\\n' > /mnt/library-drop/staged/report.txt && "
                "ln -s /etc/passwd /mnt/library-drop/sym.txt && "
                "mkfifo /mnt/library-drop/pipe.txt"
            )
            _run([*compose_cmd, "exec", "-T", "--user", "10000:10000", "executor", "sh", "-ec", stage_sh])

            teep_host_port = os.environ["TEEP_HOST_PORT"]

            # Run full MCP allowed and forbidden workflow from inside hermes (agent-net).
            res = _run([
                *compose_cmd,
                "exec",
                "-T",
                "--user",
                "10000:10000",
                "hermes",
                "/opt/hermes/.venv/bin/python",
                "-c",
                HERMES_PROBE_PY,
                NETWORK_PREFIX,
                curator_tok,
                bib_tok,
                anymd_key,
                teep_host_port,
            ])
            assert "HERMES_MCP_PROBE_PASS" in res.stdout, res.stdout + res.stderr

            # Verify live populated prior-release (/data/pdfs -> /data/library) upgrade migration
            # against a pre-0006 two-column fingerprints fixture inside bibliotheque, including
            # concurrent unchanged moves, an edited file, and a deleted file.
            upgrade_script = (
                "import os, shutil, sqlite3, subprocess, sys, tempfile\n"
                "sys.path.insert(0, '/opt/bibliotheque')\n"
                "from core import store\n"
                "td = tempfile.mkdtemp(prefix='bib-upgrade-')\n"
                "try:\n"
                "  live = store.connect('/var/lib/bibliotheque')\n"
                "  mig = store.connect(td)\n"
                "  live.backup(mig)\n"
                "  live.close()\n"
                "  mig.execute(\"UPDATE assets SET uri = replace(uri, '/data/library/', '/data/pdfs/')\")\n"
                "  mig.execute(\"UPDATE kw_fts SET uri = replace(uri, '/data/library/', '/data/pdfs/')\")\n"
                "  fp_rows = mig.execute(\"SELECT replace(uri, '/data/library/', '/data/pdfs/'), fp FROM fingerprints\").fetchall()\n"
                "  mig.execute('DROP TABLE fingerprints')\n"
                "  mig.execute('CREATE TABLE fingerprints (uri TEXT PRIMARY KEY, fp TEXT NOT NULL)')\n"
                "  mig.executemany('INSERT INTO fingerprints(uri, fp) VALUES(?, ?)', fp_rows)\n"
                "  # Simulate an edited file (stale fp) and a deleted file present under /data/pdfs.\n"
                "  mig.execute(\"UPDATE fingerprints SET fp = '0:0' WHERE uri = '/data/pdfs/readonly/existing.txt'\")\n"
                "  sample_vec = mig.execute(\"SELECT vec FROM assets WHERE uri = '/data/pdfs/readonly/existing.txt' LIMIT 1\").fetchone()[0]\n"
                "  mig.execute(\n"
                "    'INSERT INTO assets(uri, kind, span_start, span_end, snippet, thumb, vec) VALUES(?,?,?,?,?,?,?)',\n"
                "    ('/data/pdfs/deleted-before-upgrade.txt', 'text', 0.0, 64.0, 'deleted pre-upgrade token ZEBRA_DELETED', None, sample_vec),\n"
                "  )\n"
                "  mig.execute(\n"
                "    'INSERT INTO kw_fts(uri, span_start, kind, text) VALUES(?,?,?,?)',\n"
                "    ('/data/pdfs/deleted-before-upgrade.txt', 0.0, 'text', 'deleted pre-upgrade token ZEBRA_DELETED'),\n"
                "  )\n"
                "  mig.execute(\n"
                "    'INSERT INTO fingerprints(uri, fp) VALUES(?, ?)',\n"
                "    ('/data/pdfs/deleted-before-upgrade.txt', '1:40'),\n"
                "  )\n"
                "  mig.commit()\n"
                "  mig.close()\n"
                "  p = subprocess.run(\n"
                "    ['python3', '/opt/bibliotheque/scripts/reindex.py', '--root', td,\n"
                "     '/data/library'],\n"
                "    capture_output=True, text=True, check=False,\n"
                "  )\n"
                "  assert p.returncode == 0, (p.returncode, p.stdout, p.stderr)\n"
                "  c = store.connect(td)\n"
                "  uris = sorted(r[0] for r in c.execute('SELECT DISTINCT uri FROM assets').fetchall())\n"
                "  fts_uris = sorted(r[0] for r in c.execute('SELECT DISTINCT uri FROM kw_fts').fetchall())\n"
                "  shas = {r[0]: r[1] for r in c.execute('SELECT uri, content_sha256 FROM fingerprints').fetchall()}\n"
                "  fts_hits = store.keyword_search(c, 'GIRAFFE_SURVIVING_MOVE_TOKEN', k=5)\n"
                "  deleted_hits = store.keyword_search(c, 'ZEBRA_DELETED', k=5)\n"
                "  c.close()\n"
                "  assert uris and all(u.startswith('/data/library/') for u in uris), uris\n"
                "  assert fts_uris and all(u.startswith('/data/library/') for u in fts_uris), fts_uris\n"
                "  assert all(u.startswith('/data/library/') for u in shas), shas\n"
                "  assert '/data/library/curated/organized/keep-moved-v2.md' in uris, uris\n"
                "  assert shas.get('/data/library/curated/organized/keep-moved-v2.md') is None, shas\n"
                "  assert '/data/library/readonly/existing.txt' in uris, uris\n"
                "  assert shas.get('/data/library/readonly/existing.txt') is not None, shas\n"
                "  assert any(h['uri'] == '/data/library/curated/organized/keep-moved-v2.md' for h in fts_hits), fts_hits\n"
                "  assert deleted_hits == [], deleted_hits\n"
                "  print('PRIOR_RELEASE_UPGRADE_PASS')\n"
                "finally:\n"
                "  shutil.rmtree(td, ignore_errors=True)\n"
            )
            upg_res = _run([
                *compose_cmd,
                "exec",
                "-T",
                "bibliotheque",
                "python3",
                "-c",
                upgrade_script,
            ])
            assert "PRIOR_RELEASE_UPGRADE_PASS" in upg_res.stdout, upg_res.stdout + upg_res.stderr

            # Verify created file/dir ownership and cross-UID readable modes inside library-curator
            # (catches 0600/0700 regressions on macOS VirtioFS, and validates Linux POSIX ACL masks
            # where 0700 + default ACL yields 0660/0770 with no world bits and unmasked rw/rwx ACL).
            perm_script = (
                "import os, stat, sys\n"
                "acl_active = sys.argv[1] == '1'\n"
                "posix_modes = sys.argv[2] == '1'\n"
                "fst = os.stat('/data/curated/notes/2026/summary-v1.md')\n"
                "dst = os.stat('/data/curated/notes/2026')\n"
                "fmode = stat.S_IMODE(fst.st_mode)\n"
                "dmode = stat.S_IMODE(dst.st_mode)\n"
                "assert (fst.st_uid, fst.st_gid) == (10000, 10000), fst\n"
                "assert (dst.st_uid, dst.st_gid) == (10000, 10000), dst\n"
                "if acl_active:\n"
                " assert fmode == 0o660, oct(fmode)\n"
                " assert dmode == 0o770, oct(dmode)\n"
                "elif posix_modes:\n"
                " assert (fmode & 0o644) == 0o644 and (fmode & 0o111) == 0, oct(fmode)\n"
                " assert (dmode & 0o755) == 0o755, oct(dmode)\n"
                "print('CURATED_PERMS_PASS')\n"
            )
            perm_chk = _run([
                *compose_cmd,
                "exec",
                "-T",
                "--user",
                "10000:10000",
                "library-curator",
                "python3",
                "-c",
                perm_script,
                "1" if acl_active else "0",
                "1" if posix_modes else "0",
            ])
            assert "CURATED_PERMS_PASS" in perm_chk.stdout, perm_chk.stdout + perm_chk.stderr

            # When Linux POSIX ACLs are active on 0700 curated_dir, confirm the host user
            # still has write access to a file created by container UID 10000 (default ACL inherited).
            if acl_active:
                host_file = curated_dir / "notes" / "2026" / "summary-v1.md"
                with open(host_file, "a", encoding="utf-8") as fh:
                    fh.write("host-acl-write-check\n")

            # Verify default MCP 2026-07-28 discovery, list_tools, ping, and call_tool
            # using Hermes's actual packaged MCP SDK client and output validation hook.
            sdk_res = _run([
                *compose_cmd,
                "exec",
                "-T",
                "--user",
                "10000:10000",
                "hermes",
                "/opt/hermes/.venv/bin/python",
                "-c",
                HERMES_SDK_PROBE_PY,
                NETWORK_PREFIX,
                curator_tok,
                bib_tok,
            ])
            assert "HERMES_SDK_PROBE_PASS" in sdk_res.stdout, sdk_res.stdout + sdk_res.stderr
            assert not (curated_dir / "sdk" / "bad.sh").exists()

            # Verify re-running setup preserves library-drop 10000:10000 (0700) ownership and staged files
            # across Docker and rootless Podman user namespaces.
            _run([
                *compose_cmd, "exec", "-T", "--user", "10000:10000", "executor",
                "sh", "-ec", "printf 'staged-before-setup-rerun\\n' > /mnt/library-drop/persist.txt",
            ])
            initialize_setup(compose_cmd)
            drop_chk = _run([
                *compose_cmd,
                "exec",
                "-T",
                "--user",
                "10000:10000",
                "library-curator",
                "python3",
                "-c",
                "import os, stat\n"
                "st = os.stat('/mnt/library-drop')\n"
                "assert (st.st_uid, st.st_gid) == (10000, 10000), st\n"
                "assert stat.S_IMODE(st.st_mode) == 0o700, oct(stat.S_IMODE(st.st_mode))\n"
                "assert open('/mnt/library-drop/persist.txt').read().strip() == 'staged-before-setup-rerun'\n"
                "print('DROP_RERUN_PASS')\n",
            ])
            assert "DROP_RERUN_PASS" in drop_chk.stdout, drop_chk.stdout + drop_chk.stderr

            # Verify promoted drop file was unlinked from /mnt/library-drop inside executor
            # and rejected writes never landed in CURATOR_DOCS_DIR.
            chk = _run([
                *compose_cmd, "exec", "-T", "--user", "10000:10000", "executor",
                "sh", "-ec", "test ! -e /mnt/library-drop/staged/report.txt",
            ])
            assert chk.returncode == 0
            for absent in (
                curated_dir / "reports" / "sym.txt",
                curated_dir / "reports" / "pipe.txt",
                curated_dir / "web",
                curated_dir / "notes" / "2026" / "summary.sh",
            ):
                assert not absent.exists(), f"unexpected forbidden artifact: {absent}"

            # Verify forbidden network paths from executor and library-curator, plus PR_SET_DUMPABLE=0 on PID 1.
            exec_blk = _run([
                *compose_cmd,
                "exec",
                "-T",
                "--user",
                "10000:10000",
                "executor",
                "python3",
                "-c",
                TCP_BLOCKED_PY,
                f"{NETWORK_PREFIX}.84.3:8602",
                f"{NETWORK_PREFIX}.84.3:8601",
                f"{NETWORK_PREFIX}.84.3:8080",
            ])
            assert "TCP_BLOCKED_PASS" in exec_blk.stdout, exec_blk.stdout + exec_blk.stderr

            cur_blk = _run([
                *compose_cmd,
                "exec",
                "-T",
                "--user",
                "10000:10000",
                "library-curator",
                "python3",
                "-c",
                TCP_BLOCKED_PY,
                f"{NETWORK_PREFIX}.82.3:2222",
                f"{NETWORK_PREFIX}.84.2:9120",
                f"{NETWORK_PREFIX}.83.3:8337",
                f"198.18.255.254:{teep_host_port}",
                f"169.254.1.2:{teep_host_port}",
                f"{NETWORK_PREFIX}.84.1:{teep_host_port}",
                f"{NETWORK_PREFIX}.92.1:{teep_host_port}",
            ])
            assert "TCP_BLOCKED_PASS" in cur_blk.stdout, cur_blk.stdout + cur_blk.stderr

            # Verify PID 1 is curator_mcp.py and its /proc/1/environ is unreadable to UID 10000.
            dump_chk = _run([
                *compose_cmd,
                "exec",
                "-T",
                "--user",
                "10000:10000",
                "library-curator",
                "python3",
                "-c",
                "cmdline = open('/proc/1/cmdline', 'rb').read()\n"
                "assert b'curator_mcp.py' in cmdline, cmdline\n"
                "try:\n"
                " open('/proc/1/environ', 'rb').read()\n"
                " raise SystemExit(1)\n"
                "except PermissionError:\n"
                " print('DUMPABLE_ZERO_PASS')\n",
            ])
            assert "DUMPABLE_ZERO_PASS" in dump_chk.stdout, dump_chk.stdout + dump_chk.stderr

            # Restart library-curator with CURATOR_ALLOW_REORG=false and verify reorg tools are hidden and rejected.
            os.environ["CURATOR_TEST_ALLOW_REORG"] = "false"
            _run([*compose_cmd, "up", "-d", "--no-build", "--no-deps", "--force-recreate", "library-curator"])
            ro_res = _run([
                *compose_cmd,
                "exec",
                "-T",
                "--user",
                "10000:10000",
                "hermes",
                "/opt/hermes/.venv/bin/python",
                "-c",
                REORG_DISABLED_PROBE_PY,
                NETWORK_PREFIX,
                curator_tok,
            ])
            assert "REORG_DISABLED_PASS" in ro_res.stdout, ro_res.stdout + ro_res.stderr

            print("PASS: library-curator, anymd, and bibliotheque end-to-end allowed and forbidden smoke checks")
            return 0
        finally:
            cleanup_err: str | None = None
            if compose_cmd is not None:
                down = _run([*compose_cmd, "--profile", "*", "down", "-v", "--remove-orphans"], check=False)
                if down.returncode != 0:
                    cleanup_err = (
                        f"Disposable project cleanup failed ({down.returncode}):\n"
                        f"{down.stdout}\n{down.stderr}\n"
                    )
                    sys.stderr.write(cleanup_err)
                try:
                    remove_networks(compose_cmd)
                except Exception as exc:
                    msg = f"Disposable network cleanup failed: {exc}\n"
                    sys.stderr.write(msg)
                    if cleanup_err is None:
                        cleanup_err = msg
            _restore_env(previous_env)
            if cleanup_err is not None and sys.exc_info()[0] is None:
                raise RuntimeError(cleanup_err.strip())


if __name__ == "__main__":
    raise SystemExit(main())
