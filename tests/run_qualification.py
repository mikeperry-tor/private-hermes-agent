#!/usr/bin/env python3
"""Run qualification suites across bounded disjoint network slots after one build."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]

# Disjoint network prefixes (10.204 is reserved for GRE inner addresses):
# - Slot A (10.203): WebApp and onion suites (serialized on fixed host ports).
# - Slot B (10.205): Live-Tor suites (serialized to avoid Tor circuit contention).
# - Slot C (10.206): Offline suites (storage, images, and offline-Tor browser-use).
SLOTS = (
    ('slot-a', '10.203', ('webapp-test', 'onion-test')),
    ('slot-b', '10.205', ('test', 'computer-use-test', 'x402_treazury-test', 'plugins-test')),
    ('slot-c', '10.206', ('storage-test', 'images-test', 'browser-use-test')),
)


def run_make(target, *, env, log_path=None):
    started = time.monotonic()
    if log_path is None:
        result = subprocess.run(['make', target], cwd=ROOT, env=env, check=False)
    else:
        with log_path.open('w', encoding='utf-8') as stream:
            result = subprocess.run(['make', target], cwd=ROOT, env=env, stdout=stream, stderr=subprocess.STDOUT, check=False)
    return result.returncode, time.monotonic() - started


def run_slot(name, prefix, targets, base_env, log_dir):
    results = []
    env = {**base_env, 'NETWORK_PREFIX': prefix, 'SKIP_CHECK': '1', 'SKIP_BUILD': '1'}
    for target in targets:
        print(f'[{name} {prefix}] START make {target}', flush=True)
        log_path = log_dir / f'{target}.log' if log_dir else None
        code, elapsed = run_make(target, env=env, log_path=log_path)
        status = 'PASS' if code == 0 else f'FAIL({code})'
        print(f'[{name} {prefix}] {status} make {target} ({elapsed:.1f}s)', flush=True)
        results.append((target, prefix, code, elapsed, log_path))
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--skip-check', action='store_true', help='Skip the initial make check')
    parser.add_argument('--skip-build', action='store_true', help='Skip the initial make test-build')
    parser.add_argument('--only', nargs='+', help='Run only the named make targets (preserving slot assignments)')
    parser.add_argument('--log-dir', type=Path, help='Directory for per-suite output logs')
    args = parser.parse_args()

    selected = set(args.only) if args.only else None
    all_targets = {target for _, _, targets in SLOTS for target in targets}
    if selected is not None:
        unknown = selected - all_targets
        if unknown:
            parser.error('Unknown target(s): ' + ', '.join(sorted(unknown)))

    if args.log_dir:
        args.log_dir.mkdir(parents=True, exist_ok=True)

    env = dict(os.environ)
    total_start = time.monotonic()

    if not args.skip_check:
        code, elapsed = run_make('check', env=env)
        print(f'[setup] make check exited {code} ({elapsed:.1f}s)', flush=True)
        if code != 0:
            sys.exit(code)

    if not args.skip_build:
        code, elapsed = run_make('test-build', env=env)
        print(f'[setup] make test-build exited {code} ({elapsed:.1f}s)', flush=True)
        if code != 0:
            sys.exit(code)

    active_slots = [
        (name, prefix, tuple(t for t in targets if selected is None or t in selected))
        for name, prefix, targets in SLOTS
    ]
    active_slots = [slot for slot in active_slots if slot[2]]

    results = []
    with ThreadPoolExecutor(max_workers=len(active_slots) or 1) as pool:
        futures = [
            pool.submit(run_slot, name, prefix, targets, env, args.log_dir)
            for name, prefix, targets in active_slots
        ]
        for future in futures:
            results.extend(future.result())

    print('\nSummary:', flush=True)
    failures = 0
    for target, prefix, code, elapsed, log_path in results:
        status = 'PASS' if code == 0 else f'FAIL({code})'
        extra = f' -> {log_path}' if log_path else ''
        print(f'  {status:8s} {target:20s} ({prefix}) {elapsed:6.1f}s{extra}', flush=True)
        if code != 0:
            failures += 1
    print(f'Total wall-clock: {time.monotonic() - total_start:.1f}s', flush=True)
    sys.exit(1 if failures else 0)


if __name__ == '__main__':
    main()
