#!/usr/bin/env python3
"""Inspect and restore modified bundled Hermes skills against packaged defaults."""
import argparse
import json
import os
import subprocess
import sys
from deployment import ROOT, maintenance_compose, require_engine_executable, subprocess_exit
from x402_treazury import operation_lock

HELPER_PATH = ROOT / 'components/hermes/skills_ops.py'
TRUTHY = frozenset({'1', 'true', 'yes', 'y'})
FALSY = frozenset({'0', 'false', 'no', 'n', ''})
MISSING_IMAGE_MARKERS = (
    'no such image',
    'unable to find image',
    'image not known',
    'pull policy',
    'pull access denied',
    'does not exist locally',
)


def parse_yes(value):
    raw = (value or '').strip().lower()
    if raw in TRUTHY:
        return True
    if raw in FALSY:
        return False
    raise ValueError(f'YES must be 1, true, yes, 0, false, or no (got {value!r})')


def _is_missing_image_error(stderr):
    lowered = (stderr or '').lower()
    return any(marker in lowered for marker in MISSING_IMAGE_MARKERS)


def run_helper(command, helper_args, *, capture=False):
    script = HELPER_PATH.read_text(encoding='utf-8')
    full_command = [
        *command, 'run', '--rm', '-T', '--no-deps', '--pull', 'never',
        '--entrypoint', '/opt/hermes/.venv/bin/python',
        'hermes-config', '-c', script, *helper_args,
    ]
    if capture:
        try:
            return subprocess.run(full_command, cwd=ROOT, text=True, capture_output=True, check=True)
        except subprocess.CalledProcessError as error:
            if _is_missing_image_error(error.stderr):
                detail = (error.stderr or '').strip()
                hint = 'Local Hermes image is missing. Run make build (or make up) first.'
                raise RuntimeError(f'{hint}\n{detail}' if detail else hint) from None
            raise
    result = subprocess.run(full_command, cwd=ROOT, text=True, stderr=subprocess.PIPE, check=False)
    if result.stderr:
        sys.stderr.write(result.stderr)
    if result.returncode != 0 and _is_missing_image_error(result.stderr):
        print('Local Hermes image is missing. Run make build (or make up) first.', file=sys.stderr)
    return result


def list_modified(command, profile):
    args = ['list']
    if profile:
        args.append(f'--profile={profile}')
    completed = run_helper(command, args, capture=True)
    try:
        return json.loads(completed.stdout)
    except ValueError as error:
        raise RuntimeError(f'Unexpected output from bundled skills inspection: {error}') from None


def run_diff(command, *, skill='', profile=''):
    args = ['diff']
    if profile:
        args.append(f'--profile={profile}')
    if skill:
        args.append(f'--skill={skill}')
    result = run_helper(command, args, capture=False)
    return result.returncode


def run_reset(command, *, skill='', profile='', yes=False):
    if skill:
        args = ['reset']
        if profile:
            args.append(f'--profile={profile}')
        args.append(f'--skill={skill}')
        with operation_lock(ROOT):
            result = run_helper(command, args, capture=False)
        return result.returncode

    listing = list_modified(command, profile)
    if not listing.get('initialized'):
        print('No synced bundled skills found yet (run make up first).')
        return 0
    modified = listing.get('modified') or []
    if not modified:
        print('All bundled skills match packaged defaults; nothing to reset.')
        return 0

    if not yes:
        print(f"Modified bundled skills to restore ({len(modified)}): {', '.join(modified)}")
        if not sys.stdin.isatty():
            print('Refusing bulk skill reset without a terminal; pass YES=1 (or SKILL=<name>) '
                  'to proceed non-interactively.', file=sys.stderr)
            return 1
        try:
            answer = input(
                f'Restore all {len(modified)} modified bundled skill(s) to packaged defaults? '
                '(Run make skills-diff to inspect or make backup while stopped first.) [y/N]: '
            ).strip().lower()
        except EOFError:
            answer = ''
        if answer not in ('y', 'yes'):
            print('Canceled; no skills were changed.')
            return 0

    args = ['reset']
    if profile:
        args.append(f'--profile={profile}')
    args += ['--', *modified]
    with operation_lock(ROOT):
        result = run_helper(command, args, capture=False)
    return result.returncode


def main(argv=None):
    parser = argparse.ArgumentParser(description='Diff or reset modified bundled Hermes skills.')
    parser.add_argument('action', choices=('diff', 'reset'))
    parser.add_argument('--skill', default=None, help='Inspect or reset one bundled skill by name')
    parser.add_argument('--profile', default=None, help='Named Hermes profile (default: default profile)')
    parser.add_argument('--yes', action='store_true', help='Skip confirmation prompt for bulk reset')
    args = parser.parse_args(argv)

    skill = (os.environ.get('PRIVATE_HERMES_SKILL', '') if args.skill is None else args.skill).strip()
    profile = (os.environ.get('PRIVATE_HERMES_PROFILE', '') if args.profile is None else args.profile).strip()
    yes = args.yes or parse_yes(os.environ.get('PRIVATE_HERMES_YES', ''))

    # Inspection and skill restoration run offline against hermes-data without
    # validating unrelated network or ingress settings.
    command = maintenance_compose(allow_invalid_network=True, validate_project=False)
    require_engine_executable()
    if args.action == 'diff':
        raise SystemExit(run_diff(command, skill=skill, profile=profile))
    raise SystemExit(run_reset(command, skill=skill, profile=profile, yes=yes))


if __name__ == '__main__':
    try:
        main()
    except subprocess.CalledProcessError as error:
        subprocess_exit(error)
    except (OSError, ValueError, RuntimeError, KeyboardInterrupt) as error:
        print(str(error) or 'Interrupted.', file=sys.stderr)
        raise SystemExit(1) from None
