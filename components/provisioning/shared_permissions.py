"""Prepare Linux ACLs on the workspace and explicitly shared projects."""
import argparse
from contextlib import ExitStack, contextmanager
import errno
import os
from pathlib import Path
import stat
import struct
import sys

OWNER, USER, GROUP, NAMED_GROUP, MASK, OTHER = 1, 2, 4, 8, 16, 32
UNDEFINED = 0xffffffff
ACCESS = 'system.posix_acl_access'
DEFAULT = 'system.posix_acl_default'
ENTRY = struct.Struct('<HHI')
VERSION = struct.pack('<I', 2)
RUNNER = 10000


def base_acl(mode):
    return {(OWNER, UNDEFINED): (mode >> 6) & 7,
            (GROUP, UNDEFINED): (mode >> 3) & 7, (OTHER, UNDEFINED): mode & 7}


def read_acl(path, name):
    try:
        value = os.getxattr(path, name)
    except OSError as error:
        if error.errno == errno.ENODATA:
            return None
        raise
    if value[:4] != VERSION:
        raise ValueError('Unrecognized Linux ACL format')
    return {(tag, uid): bits for tag, bits, uid in ENTRY.iter_unpack(value[4:])}


def add_users(acl, users):
    """Add missing grants while keeping other entries' effective rights."""
    owner = acl[OWNER, UNDEFINED]
    grants = {(USER, uid): owner for uid in users if (USER, uid) not in acl}
    if not grants:
        return None
    old_mask = acl.get((MASK, UNDEFINED), acl[GROUP, UNDEFINED])
    # A named user entry takes precedence over existing group and other access.
    if acl[OTHER, UNDEFINED] & ~owner or any(
        bits & old_mask & ~owner for (tag, _), bits in acl.items() if tag in (GROUP, NAMED_GROUP)
    ):
        return None
    if any(tag in (USER, NAMED_GROUP) and uid == UNDEFINED for tag, uid in acl):
        raise ValueError('An existing ACL contains an identity outside the engine user namespace')
    new_mask = old_mask | owner
    result = dict(acl)
    if new_mask != old_mask:
        for key, permissions in acl.items():
            if key[0] in (USER, GROUP, NAMED_GROUP):
                result[key] = permissions & old_mask
    result[MASK, UNDEFINED] = new_mask
    result.update(grants)
    return VERSION + b''.join(ENTRY.pack(tag, bits, uid) for (tag, uid), bits in sorted(result.items()))


@contextmanager
def open_entry(path, parent=None):
    try:
        descriptor = os.open(path, os.O_PATH | os.O_NOFOLLOW, dir_fd=parent)
    except FileNotFoundError:
        if parent is None:
            raise
        # A live checkout can remove an entry while startup walks it.
        yield None
        return
    try:
        yield descriptor
    finally:
        os.close(descriptor)


def prepare_tree(descriptor, name, device, users, creation_mode, overflow_gid, *, root=False):
    info = os.fstat(descriptor)
    is_dir = stat.S_ISDIR(info.st_mode)
    if info.st_dev != device or not (is_dir or stat.S_ISREG(info.st_mode)):
        return
    if not is_dir and info.st_nlink > 1:
        return
    owned = info.st_uid in users
    if not owned and not root:
        return
    # Preserve owner-only files and restricted subtrees. A mount root is an
    # explicit share, including when the operator creates it with umask 077.
    if not root and not info.st_mode & 0o077:
        return
    path = f'/proc/self/fd/{descriptor}'
    try:
        if owned:
            grant_access(descriptor, info, users, creation_mode, overflow_gid, name)
        if is_dir:
            directory = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
            try:
                for child in os.listdir(directory):
                    with open_entry(child, directory) as entry:
                        if entry is not None:
                            prepare_tree(entry, f'{name}/{child}', device, users, creation_mode, overflow_gid)
            finally:
                os.close(directory)
    except (OSError, ValueError) as error:
        if isinstance(error, PermissionUpdateError):
            raise
        raise PermissionUpdateError(f'{name}: {error.strerror if isinstance(error, OSError) else error}') from None


class PermissionUpdateError(ValueError):
    pass


def grant_access(descriptor, info, users, creation_mode, overflow_gid, name):
    path = f'/proc/self/fd/{descriptor}'
    is_dir = stat.S_ISDIR(info.st_mode)
    access = read_acl(path, ACCESS) or base_acl(info.st_mode)
    access_update = add_users(access, users - {info.st_uid})
    # An ACL change to a shared inode can change access outside this project.
    if access_update is not None and (is_dir or os.fstat(descriptor).st_nlink == 1):
        # Linux can clear setgid when the owning group is outside the namespace.
        if info.st_mode & stat.S_ISGID and info.st_gid == overflow_gid:
            print(f'{name}: kept setgid and skipped the access ACL for an unmapped group', file=sys.stderr)
        else:
            os.setxattr(path, ACCESS, access_update)
    if is_dir:
        default = read_acl(path, DEFAULT) or base_acl(creation_mode)
        default_update = add_users(default, users)
        if default_update is not None:
            os.setxattr(path, DEFAULT, default_update)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operator', type=int)
    parser.add_argument('umask', type=int)
    parser.add_argument('sources', nargs='+')
    args = parser.parse_args()
    users = {args.operator, RUNNER}
    if len(users) == 1:
        return
    overflow_gid = None
    if Path('/proc/self/gid_map').read_text().split() != ['0', '0', '4294967295']:
        overflow_gid = int(Path('/proc/sys/kernel/overflowgid').read_text())
    with ExitStack() as opened:
        roots = []
        for index, source in enumerate(args.sources):
            device, inode, name = source.split(':', 2)
            entry = opened.enter_context(open_entry(f'/shares/{index}'))
            info = os.fstat(entry)
            if not stat.S_ISDIR(info.st_mode) or (info.st_dev, info.st_ino) != (int(device), int(inode)):
                raise ValueError(f'{name}: the mounted directory differs from the validated source')
            roots.append((entry, name, info.st_dev))
        for entry, name, device in roots:
            prepare_tree(entry, name, device, users, 0o777 & ~args.umask, overflow_gid, root=True)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError) as error:
        sys.exit(f'Could not prepare shared filesystem permissions for {error}')
