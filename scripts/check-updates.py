#!/usr/bin/env python3
"""Check installed Hermes plugins and hub skills for updates over Tor."""
import shlex
import subprocess
import sys
from deployment import parse_hermes_profile_args, run_hermes_exec, running_hermes_compose, subprocess_exit

USAGE = (
    'usage: check-updates.py [-p PROFILE | --profile PROFILE] [-h | --help]\n'
    '\n'
    'Check installed Hermes plugins and hub-installed skills for updates over Tor\n'
    'without installing changes. To compare pinned stack Dockerfiles against\n'
    'upstream, run make check-pins (or python3 scripts/check-pins.py --json).'
)


def _signal_exit_code(returncode):
    if returncode < 0:
        return 128 + (-returncode)
    if returncode in (130, 143):
        return returncode
    return None


def main(argv=None):
    profile, extra = parse_hermes_profile_args(sys.argv[1:] if argv is None else argv)
    if extra in (['-h'], ['--help']):
        print(USAGE)
        raise SystemExit(0)
    profile_flag = f' -p {shlex.quote(profile)}' if profile else ''
    if extra:
        hint = (f' For JSON pin output, run python3 scripts/check-pins.py --json '
                f'(or python3 scripts/plugins.py{profile_flag} check --json for plugins).'
                if '--json' in extra else
                ' For stack Dockerfile pin checks, run make check-pins.')
        raise ValueError(f'Unexpected arguments for check-updates; use -p/--profile <name>.{hint}')

    command = running_hermes_compose('Start the stack with make up before checking for updates.')
    prefix = [f'--profile={profile}'] if profile else []

    print('Checking plugin updates...', flush=True)
    plugins_result = run_hermes_exec(
        command,
        ['/opt/hermes/.venv/bin/hermes', *prefix, 'plugins', 'check-updates'],
        interactive=True,
    )
    interrupted = _signal_exit_code(plugins_result.returncode)
    if interrupted is not None:
        raise SystemExit(interrupted)

    print('\nChecking hub skill updates...', flush=True)
    skills_result = run_hermes_exec(
        command,
        ['/opt/hermes/.venv/bin/hermes', *prefix, 'skills', 'check'],
        interactive=True,
    )
    interrupted = _signal_exit_code(skills_result.returncode)
    if interrupted is not None:
        raise SystemExit(interrupted)

    exit_code = plugins_result.returncode or skills_result.returncode
    if exit_code == 0:
        print(
            f'Apply updates from the host shell with:\n'
            f'  python3 scripts/plugins.py{profile_flag} update [NAME]\n'
            f'  python3 scripts/skills.py{profile_flag} update [NAME]',
            flush=True,
        )
    raise SystemExit(exit_code)


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        raise SystemExit(130) from None
    except (OSError, ValueError, RuntimeError) as error:
        raise SystemExit(str(error)) from None
    except subprocess.CalledProcessError as error:
        subprocess_exit(error)
