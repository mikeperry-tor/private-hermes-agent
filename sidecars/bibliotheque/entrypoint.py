#!/usr/bin/env python3
"""Entrypoint for the bibliotheque sidecar with periodic incremental reindexing.

When BIBLIOTHEQUE_REINDEX_INTERVAL_MINUTES is 0, replaces itself directly with
scripts/mcp_http_server.py via os.execv. Otherwise (default: 60 minutes when
unset or empty), runs scripts/mcp_http_server.py alongside a background loop
that runs scripts/reindex.py against BIBLIOTHEQUE_REINDEX_PATH (default
/data/library) immediately (unless BIBLIOTHEQUE_REINDEX_ON_START=false) and
then every N minutes.
"""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading


DEFAULT_REINDEX_INTERVAL_MINUTES = 60


def parse_interval_minutes(raw: str | None) -> int:
    text = (raw or '').strip()
    if not text:
        return DEFAULT_REINDEX_INTERVAL_MINUTES
    try:
        value = int(text)
    except ValueError:
        raise ValueError(
            'BIBLIOTHEQUE_REINDEX_INTERVAL_MINUTES must be a non-negative integer.'
        ) from None
    if value < 0:
        raise ValueError(
            'BIBLIOTHEQUE_REINDEX_INTERVAL_MINUTES must be >= 0.'
        )
    return value


def parse_bool_env(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    val = raw.strip().lower()
    if val in ('1', 'true', 'yes', 'on'):
        return True
    if val in ('0', 'false', 'no', 'off'):
        return False
    raise ValueError(f'{name} must be true or false.')


def main(argv: list[str] | None = None) -> int:
    extra = list(sys.argv[1:] if argv is None else argv)
    interval_min = parse_interval_minutes(os.environ.get('BIBLIOTHEQUE_REINDEX_INTERVAL_MINUTES'))
    server_cmd = [sys.executable, 'scripts/mcp_http_server.py', *extra]
    if interval_min == 0:
        os.execv(sys.executable, server_cmd)
        return 0  # unreachable

    run_on_start = parse_bool_env('BIBLIOTHEQUE_REINDEX_ON_START', True)
    interval_sec = interval_min * 60

    stop_event = threading.Event()
    proc_lock = threading.Lock()
    active_reindex: list[subprocess.Popen] = []

    server = subprocess.Popen(server_cmd)

    def _terminate_children(_signum=None, _frame=None) -> None:
        stop_event.set()
        if server.poll() is None:
            server.terminate()

    signal.signal(signal.SIGTERM, _terminate_children)
    signal.signal(signal.SIGINT, _terminate_children)

    def _run_reindex_once() -> None:
        reindex_path = (os.environ.get('BIBLIOTHEQUE_REINDEX_PATH') or '').strip() or '/data/library'
        cmd = [
            sys.executable, 'scripts/reindex.py', '--summary-only',
            reindex_path,
        ]
        print('[bibliotheque-entrypoint] starting scheduled incremental reindex',
              file=sys.stderr, flush=True)
        with proc_lock:
            if stop_event.is_set():
                return
            try:
                proc = subprocess.Popen(cmd)
            except OSError as exc:
                print(
                    f'[bibliotheque-entrypoint] could not start scheduled reindex: {exc}; '
                    f'retrying in {interval_min}m',
                    file=sys.stderr, flush=True,
                )
                return
            active_reindex.append(proc)
        try:
            rc = proc.wait()
            if rc != 0 and not stop_event.is_set():
                print(
                    f'[bibliotheque-entrypoint] scheduled reindex exited with status {rc}; '
                    f'live store unchanged; retrying in {interval_min}m',
                    file=sys.stderr, flush=True,
                )
        finally:
            with proc_lock:
                if proc in active_reindex:
                    active_reindex.remove(proc)

    def _loop() -> None:
        if run_on_start and not stop_event.is_set():
            _run_reindex_once()
        while not stop_event.wait(interval_sec):
            _run_reindex_once()

    worker = threading.Thread(target=_loop, daemon=True)
    worker.start()

    rc = server.wait()
    was_stopped = stop_event.is_set()
    stop_event.set()
    with proc_lock:
        for p in list(active_reindex):
            if p.poll() is None:
                p.terminate()
    worker.join(timeout=10)
    with proc_lock:
        for p in list(active_reindex):
            if p.poll() is None:
                try:
                    p.kill()
                    p.wait(timeout=5)
                except (OSError, subprocess.TimeoutExpired):
                    pass
    if was_stopped and rc in (0, -signal.SIGTERM, -signal.SIGINT):
        return 0
    return (128 - rc) if rc < 0 else rc


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(2) from None
