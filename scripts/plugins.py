#!/usr/bin/env python3
"""Manage persistent user plugins with Hermes's native CLI, as the agent UID."""
import os
import subprocess
import sys
from deployment import ROOT, maintenance_compose, require_engine_executable, subprocess_exit


def parse_args(argv, env=None):
    """Extract an optional leading profile selector and forwarded plugin args."""
    args = list(argv)
    profile = None
    while args:
        first = args[0]
        if first in ('-p', '--profile'):
            if profile is not None:
                raise ValueError('Specify only one profile.')
            if len(args) < 2 or not args[1].strip():
                raise ValueError(f'Missing profile name for {first}.')
            profile = args[1].strip()
            args = args[2:]
        elif first.startswith('--profile='):
            if profile is not None:
                raise ValueError('Specify only one profile.')
            value = first.split('=', 1)[1].strip()
            if not value:
                raise ValueError('Profile name cannot be empty for --profile.')
            profile = value
            args = args[1:]
        else:
            break
    if profile is None:
        source = os.environ if env is None else env
        profile = source.get('PRIVATE_HERMES_PROFILE', '').strip()
    return profile, args


def main(argv=None):
    profile, plugin_args = parse_args(sys.argv[1:] if argv is None else argv)
    command = maintenance_compose()
    require_engine_executable()
    running = subprocess.check_output([*command, 'ps', '-q', '--status', 'running', 'hermes'], cwd=ROOT, text=True).strip()
    if not running:
        raise SystemExit('Start the stack with make up before managing plugins.')
    terminal = [] if sys.stdin.isatty() and sys.stdout.isatty() else ['-T']
    hermes_args = [f'--profile={profile}', 'plugins', *plugin_args] if profile else ['plugins', *plugin_args]
    result = subprocess.run([*command, 'exec', *terminal, '--user', '10000:10000', 'hermes',
                             '/opt/hermes/.venv/bin/hermes', *hermes_args], cwd=ROOT)
    raise SystemExit(result.returncode)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, RuntimeError) as error:
        raise SystemExit(str(error)) from None
    except subprocess.CalledProcessError as error:
        subprocess_exit(error)
