"""In-container tar streaming helper for offline setup-storage backup and restore."""
import argparse
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys


def _require_directory(path):
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode):
        raise ValueError(f'Backup/restore target must be a directory, not a symlink: {path}')


def _clear_directory(path):
    for entry in os.scandir(path):
        target = Path(entry.path)
        if entry.is_dir(follow_symlinks=False):
            shutil.rmtree(target)
        else:
            target.unlink()


def dump(target, *, acls=False):
    path = Path(target)
    _require_directory(path)
    command = ['tar', '--create', '--numeric-owner']
    if acls:
        command.append('--acls')
    command += ['--file', '-', '-C', str(path), '.']
    result = subprocess.run(command)
    raise SystemExit(result.returncode)


def restore_volume(target):
    path = Path(target)
    _require_directory(path)
    _clear_directory(path)
    command = ['tar', '--extract', '--numeric-owner', '--preserve-permissions',
               '--same-owner', '--file', '-', '-C', str(path)]
    result = subprocess.run(command)
    raise SystemExit(result.returncode)


def restore_dir(target, *, acls=False):
    path = Path(target)
    parent = path.parent
    _require_directory(parent)
    staging = parent / f'.restore-staging-{os.getpid()}'
    previous = parent / f'.restore-previous-{os.getpid()}'
    if staging.exists() or staging.is_symlink():
        shutil.rmtree(staging) if staging.is_dir() and not staging.is_symlink() else staging.unlink()
    staging.mkdir(mode=0o700)
    try:
        command = ['tar', '--extract', '--numeric-owner', '--preserve-permissions',
                   '--same-owner']
        if acls:
            command.append('--acls')
        command += ['--file', '-', '-C', str(staging)]
        result = subprocess.run(command)
        if result.returncode:
            raise SystemExit(result.returncode)
        if path.exists() or path.is_symlink():
            if previous.exists() or previous.is_symlink():
                shutil.rmtree(previous) if previous.is_dir() and not previous.is_symlink() else previous.unlink()
            os.replace(path, previous)
        try:
            os.replace(staging, path)
        except BaseException:
            if previous.exists() and not path.exists():
                os.replace(previous, path)
            raise
        if previous.exists() or previous.is_symlink():
            shutil.rmtree(previous) if previous.is_dir() and not previous.is_symlink() else previous.unlink()
    finally:
        if staging.exists() or staging.is_symlink():
            shutil.rmtree(staging) if staging.is_dir() and not staging.is_symlink() else staging.unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    for name in ('dump', 'restore-dir'):
        sub = commands.add_parser(name)
        sub.add_argument('target')
        sub.add_argument('--acls', action='store_true')
    vol = commands.add_parser('restore-volume')
    vol.add_argument('target')
    args = parser.parse_args()
    if args.action == 'dump':
        dump(args.target, acls=args.acls)
    elif args.action == 'restore-volume':
        restore_volume(args.target)
    else:
        restore_dir(args.target, acls=args.acls)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError) as error:
        raise SystemExit(str(error)) from None
