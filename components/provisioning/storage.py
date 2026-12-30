"""Persistent bind and volume layout; trusted init prepares ownership and migrates legacy dirs."""
from datetime import datetime, timezone
import fcntl
import filecmp
import os
from pathlib import Path
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile

# Host-visible executor directories remain bind mounts under data/.
# Parent directories belong to the host operator and are never mounted into
# runtime application containers.
LAYOUT = {
    'executor/home': (10000, 10000, 0o755),
    'executor/workspace': (10000, 10000, 0o755),
}
# Internal service state lives in Compose named volumes mounted under
# /var/lib/private-hermes/<relative> inside setup and setup-storage.
INTERNAL_VOLUMES = {
    'ssh/agent': (10000, 10000, 0o700),
    'ssh/executor': (0, 0, 0o755),
    'x402_treazury-auth': (10003, 10003, 0o700),
    'tor': (101, 102, 0o700),
    'tailscale': (0, 0, 0o700),
}
WORKSPACE = 'executor/workspace'
STAGING_NAME = '.private-hermes-migration-staging'
MIGRATED_DIR = '.migrated'


def directory(path, create=False, mode=0o700):
    if create:
        try:
            path.mkdir(mode=mode)
        except FileExistsError:
            pass
    if not stat.S_ISDIR(path.lstat().st_mode):
        raise ValueError(f'Persistent storage path must be a directory, not a symlink: {path}')


def _inspect_legacy_path(root, relative):
    """Return the legacy leaf Path if it exists as a real directory, or None if absent.

    Rejects symlinks and non-directories at root, intermediate parents, and leaf.
    """
    root = Path(root)
    try:
        info = root.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISDIR(info.st_mode):
        raise ValueError(f'Persistent storage path must be a directory, not a symlink: {root}')
    current = root
    for part in Path(relative).parts:
        current /= part
        try:
            info = current.lstat()
        except FileNotFoundError:
            return None
        if not stat.S_ISDIR(info.st_mode):
            raise ValueError(f'Legacy persistent storage path must be a directory, not a symlink: {current}')
    return current


def legacy_state_present(root, relative):
    """Return True if a legacy bind directory exists and is non-empty or unreadable."""
    try:
        leaf = _inspect_legacy_path(root, relative)
        if leaf is None:
            return False
        return bool(os.listdir(leaf))
    except PermissionError:
        # Container-owned 0700 directories (such as data/tor owned by 101:102)
        # are unreadable by the unprivileged host operator on Linux.
        return True


def require_migrated_legacy(root, paths=None, *, action=None):
    """Refuse commands that would race or omit unmigrated legacy data/ directories."""
    data_root = Path(root) / 'data'
    targets = tuple(INTERNAL_VOLUMES) if paths is None else tuple(paths)
    pending = [relative for relative in targets if legacy_state_present(data_root, relative)]
    if not pending:
        return
    listed = ', '.join(f'data/{relative}/' for relative in pending)
    suffix = f' before {action}' if action else ''
    raise RuntimeError(f'Legacy {listed} has not been migrated to named volumes yet. '
                       f'Run make up first to migrate persistent state{suffix}.')


def _matches_copy(source, target):
    if not os.path.lexists(source):
        return False
    left, right = source.lstat(), target.lstat()
    if (left.st_mode, left.st_uid, left.st_gid) != (right.st_mode, right.st_uid, right.st_gid):
        return False
    if stat.S_ISLNK(left.st_mode):
        return os.readlink(source) == os.readlink(target)
    if stat.S_ISREG(left.st_mode):
        return filecmp.cmp(source, target, shallow=False)
    if stat.S_ISDIR(left.st_mode):
        names = set(os.listdir(source))
        return names == set(os.listdir(target)) and all(
            _matches_copy(source / name, target / name) for name in names)
    return False


def _copy_tree_preserving_metadata(source, destination, skip=()):
    """Copy a directory tree preserving numeric UID/GID, modes, symlinks, and mtimes."""
    dir_metadata = []
    for entry in os.scandir(source):
        if entry.name in skip:
            continue
        src = Path(entry.path)
        dst = destination / entry.name
        info = src.lstat()
        mode = info.st_mode
        if stat.S_ISLNK(mode):
            os.symlink(os.readlink(src), dst)
            os.lchown(dst, info.st_uid, info.st_gid)
            try:
                os.utime(dst, ns=(info.st_atime_ns, info.st_mtime_ns), follow_symlinks=False)
            except NotImplementedError:
                pass
        elif stat.S_ISDIR(mode):
            dst.mkdir(mode=0o700)
            _copy_tree_preserving_metadata(src, dst)
            dir_metadata.append((dst, info))
        elif stat.S_ISREG(mode):
            with src.open('rb') as reader, dst.open('wb') as writer:
                shutil.copyfileobj(reader, writer)
            os.chown(dst, info.st_uid, info.st_gid, follow_symlinks=False)
            os.chmod(dst, stat.S_IMODE(mode))
            os.utime(dst, ns=(info.st_atime_ns, info.st_mtime_ns))
        else:
            raise ValueError(f'Unsupported file type during legacy migration: {src}')
    for dst, info in dir_metadata:
        os.chown(dst, info.st_uid, info.st_gid, follow_symlinks=False)
        os.chmod(dst, stat.S_IMODE(info.st_mode))
        os.utime(dst, ns=(info.st_atime_ns, info.st_mtime_ns))


def _archive_legacy_directory(root, legacy, relative):
    migrated_root = Path(root) / MIGRATED_DIR
    directory(migrated_root, create=True, mode=0o700)
    base_name = relative.replace('/', '-')
    destination = migrated_root / base_name
    if destination.exists() or destination.is_symlink():
        stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
        destination = migrated_root / f'{base_name}-{stamp}'
        counter = 1
        while destination.exists() or destination.is_symlink():
            destination = migrated_root / f'{base_name}-{stamp}-{counter}'
            counter += 1
    os.replace(legacy, destination)
    if '/' in relative:
        parent = legacy.parent
        try:
            parent.rmdir()
        except OSError:
            pass
    return destination


def migrate_legacy_directory(data_root, volume_root, relative):
    """Migrate a non-empty legacy data/<relative> directory into its named volume."""
    legacy = _inspect_legacy_path(data_root, relative)
    volume_root = Path(volume_root)
    directory(volume_root)
    staging = volume_root / STAGING_NAME
    if legacy is None:
        # A crash after archiving can leave only the empty staging directory.
        if os.path.lexists(staging):
            staging.rmdir()
        return False
    if not os.listdir(legacy):
        legacy.rmdir()
        if '/' in relative:
            try:
                legacy.parent.rmdir()
            except OSError:
                pass
        return False
    existing = set(os.listdir(volume_root))
    if STAGING_NAME in existing:
        directory(staging)
        existing.remove(STAGING_NAME)
    # Promoted entries must match the original even on a retry. A staging
    # directory alone never authorizes removing files from the volume.
    if (os.path.lexists(legacy / STAGING_NAME)
            or (existing and not staging.exists() and existing != set(os.listdir(legacy)))
            or any(not _matches_copy(legacy / name, volume_root / name) for name in existing)):
        raise RuntimeError(f'Conflicting data in data/{relative} and its named volume. '
                           'Preserve both copies and resolve the conflict before running make up.')
    # Keep the marker throughout cleanup so another interruption is retryable.
    staging.mkdir(mode=0o700, exist_ok=True)
    for entry in staging.iterdir():
        if not entry.is_symlink() and entry.is_dir():
            shutil.rmtree(entry)
        else:
            entry.unlink()
    _copy_tree_preserving_metadata(legacy, staging, existing)
    for entry in os.scandir(staging):
        os.replace(entry.path, volume_root / entry.name)
    archived = _archive_legacy_directory(data_root, legacy, relative)
    staging.rmdir()
    rel_archived = archived.relative_to(Path(data_root))
    print(f'Migrated legacy data/{relative} into its named volume; old files moved to '
          f'data/{rel_archived.as_posix()} (remove after verifying upgrade; on Linux, '
          'use sudo or podman unshare if needed).')
    return True


def initialize(root, ownership=False, paths=None, *, host_workspace=False):
    root = Path(root)
    directory(root, create=not ownership)
    # This parent remains host-owned, protecting leaves whose application needs
    # require traversal by its own root and unprivileged processes.
    root.chmod(0o700)
    for relative in LAYOUT if paths is None else paths:
        uid, gid, mode = LAYOUT[relative]
        leaf = root
        for part in Path(relative).parts:
            leaf /= part
            creation_mode = 0o777 if host_workspace and leaf == root / WORKSPACE else 0o700
            directory(leaf, create=not ownership, mode=creation_mode)
        if ownership and (relative != WORKSPACE or not host_workspace):
            current = leaf.stat()
            if (current.st_uid, current.st_gid) != (uid, gid):
                os.chown(leaf, uid, gid, follow_symlinks=False)
            if stat.S_IMODE(current.st_mode) != mode:
                leaf.chmod(mode)


def verify_filesystem(root):
    """Refuse live state on filesystems that cannot enforce lock exclusion."""
    root = Path(root)
    directory(root)
    with tempfile.TemporaryDirectory(prefix='.filesystem-check-', dir=root) as folder:
        lock = Path(folder) / 'exclusive.lock'
        with lock.open('a') as stream:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            result = subprocess.run([sys.executable, __file__, '--lock-probe', str(lock)])
            if result.returncode != 9:
                raise RuntimeError('Persistent filesystem does not enforce interprocess file locks. '
                                   'Live database/wallet storage cannot start here; fix Docker file sharing '
                                   'or retain native Docker volumes with exported backups.')
        database = Path(folder) / 'probe.sqlite'
        with sqlite3.connect(database) as connection:
            connection.execute('PRAGMA journal_mode=WAL')
            connection.execute('CREATE TABLE probe(value)')
            connection.commit()
            connection.execute('BEGIN IMMEDIATE')
            result = subprocess.run([sys.executable, __file__, '--sqlite-probe', str(database)])
            if result.returncode != 9:
                raise RuntimeError('Persistent filesystem does not enforce SQLite writer locks; live state cannot start here.')


def initialize_volume(root, uid, gid, mode, *, verify_locks=True):
    root = Path(root)
    directory(root)
    if verify_locks:
        verify_filesystem(root)
    current = root.stat()
    if (current.st_uid, current.st_gid) != (uid, gid):
        os.chown(root, uid, gid, follow_symlinks=False)
    if stat.S_IMODE(current.st_mode) != mode:
        root.chmod(mode)


def prepare(root, hermes, wallet, internal_root=None, *, host_workspace=False, paths=None,
            include_library_drop=False):
    initialize(root, ownership=True, paths=paths, host_workspace=host_workspace)
    if internal_root is not None:
        internal_root = Path(internal_root)
        for relative, (uid, gid, mode) in INTERNAL_VOLUMES.items():
            target = internal_root / relative
            migrate_legacy_directory(root, target, relative)
            initialize_volume(target, uid, gid, mode, verify_locks=False)
        if include_library_drop:
            initialize_volume(internal_root / 'library-drop', 10000, 10000, 0o700, verify_locks=False)
    initialize_volume(hermes, 10000, 10000, 0o755)
    initialize_volume(wallet, 10003, 10003, 0o700)
    print('Persistent bind directories and named volumes prepared; existing files were not changed.')


if __name__ == '__main__':
    if sys.argv[1] == '--lock-probe':
        with open(sys.argv[2], 'a') as stream:
            try:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                sys.exit(9)
    elif sys.argv[1] == '--sqlite-probe':
        with sqlite3.connect(sys.argv[2], timeout=0) as connection:
            try:
                connection.execute('BEGIN IMMEDIATE')
            except sqlite3.OperationalError as error:
                if error.sqlite_errorcode == sqlite3.SQLITE_BUSY:
                    sys.exit(9)
                raise
    else:
        raise SystemExit('Unknown internal lock probe')
