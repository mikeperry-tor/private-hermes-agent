#!/usr/bin/env python3
"""Manage Hermes skills with Hermes's native CLI, as the agent UID."""
import subprocess
from deployment import exec_hermes_cli, subprocess_exit


def main(argv=None):
    raise SystemExit(exec_hermes_cli(
        'skills',
        argv,
        stopped_message='Start the stack with make up before managing skills.',
    ))


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        raise SystemExit(130) from None
    except (OSError, ValueError, RuntimeError) as error:
        raise SystemExit(str(error)) from None
    except subprocess.CalledProcessError as error:
        subprocess_exit(error)
