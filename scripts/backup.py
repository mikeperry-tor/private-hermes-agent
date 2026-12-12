#!/usr/bin/env python3
"""Back up and restore a stopped Private Hermes stack."""
import argparse
from contextlib import ExitStack, nullcontext
from datetime import datetime, timezone
import json
import os
from pathlib import Path, PurePosixPath
import posixpath
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'components/provisioning'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from deployment import (ROOT, check_bind_sources, configured_env_value, engine,
                        engine_command, engine_image_available,
                        maintenance_compose, read_selector,
                        require_engine_executable)
from project_mounts import mount_override
import shared_permissions
from storage import directory, require_migrated_legacy
from x402_treazury import operation_lock

FORMAT_VERSION = 1
DEFAULT_PROJECT = 'private-hermes'
VOLUMES = {
    'hermes-data': '/opt/data',
    'x402_treazury-data': '/var/lib/x402',
    'ssh-agent': '/var/lib/private-hermes/ssh/agent',
    'ssh-executor': '/var/lib/private-hermes/ssh/executor',
    'x402_treazury-auth': '/var/lib/private-hermes/x402_treazury-auth',
    'tor-data': '/var/lib/private-hermes/tor',
    'tailscale-data': '/var/lib/private-hermes/tailscale',
}
EXECUTOR_DIRS = {
    'home': '/persistent-data/executor/home',
    'workspace': '/persistent-data/executor/workspace',
}
ALLOWED_OUTER_MEMBERS = frozenset({
    'manifest.json',
    'host/env',
    'host/config.tar',
    *(f'executor/{name}.tar' for name in EXECUTOR_DIRS),
    *(f'volumes/{name}.tar' for name in VOLUMES),
})


def _current_project_name(root):
    root = Path(root)
    path = None if root.resolve() == ROOT.resolve() else root / '.env'
    return configured_env_value('COMPOSE_PROJECT_NAME', DEFAULT_PROJECT, path=path).strip() or DEFAULT_PROJECT


def _git_metadata(root):
    try:
        commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=root,
                                         text=True, stderr=subprocess.DEVNULL).strip()
        dirty = bool(subprocess.check_output(['git', 'status', '--porcelain'], cwd=root,
                                             text=True, stderr=subprocess.DEVNULL).strip())
        return commit, dirty
    except (OSError, subprocess.CalledProcessError):
        return 'unknown', False


def _require_no_containers(project, action):
    output = subprocess.check_output(
        [*engine_command(), 'ps', '-a', '-q', '--filter', f'label=com.docker.compose.project={project}'],
        text=True,
    ).strip()
    if output:
        raise RuntimeError(f'Stop and remove containers for project {project!r} with make down before running {action}.')


def _resolve_storage_compose(project, *, allow_default_image_fallback=False):
    env = {'COMPOSE_PROJECT_NAME': project}
    command = maintenance_compose(validate_project=True, env=env)
    try:
        config = json.loads(subprocess.check_output(
            [*command, '--profile', 'maintenance', 'config', '--format', 'json'],
            cwd=ROOT, text=True, stderr=subprocess.PIPE,
        ))
    except subprocess.CalledProcessError as error:
        raise RuntimeError('Cannot resolve setup-storage configuration:\n' + (error.stderr or str(error))) from None
    image = config['services']['setup-storage']['image']
    if engine_image_available(image):
        return command, image
    if (allow_default_image_fallback
            and not os.environ.get('IMAGE_PREFIX', '').strip()
            and engine_image_available(f'{DEFAULT_PROJECT}-agent:local')):
        env['IMAGE_PREFIX'] = DEFAULT_PROJECT
        return maintenance_compose(validate_project=True, env=env), f'{DEFAULT_PROJECT}-agent:local'
    hint = f'COMPOSE_PROJECT_NAME={project} make build' if project != DEFAULT_PROJECT else 'make build'
    raise RuntimeError(f'Local image {image} is not built. Run {hint} first.')


def _existing_volumes(project):
    try:
        names = subprocess.check_output([*engine_command(), 'volume', 'ls', '-q'], text=True).splitlines()
    except subprocess.CalledProcessError as error:
        raise RuntimeError('Cannot list persistent volumes. Backup cancelled.') from error
    return {name for name in VOLUMES if f'{project}_{name}' in names}


def _run_archive_helper(command, helper_args, *, stdin_file=None, stdout_file=None, host_userns=False):
    override_ctx = (
        mount_override({'services': {'setup-storage': {'userns_mode': 'host'}}}, ROOT)
        if host_userns and engine() == 'podman' else nullcontext(None)
    )
    with override_ctx as override_path:
        launch = [*command, '-f', str(override_path)] if override_path is not None else command
        action = ['run', '--rm', '-T', '--no-deps', '--pull', 'never',
                  '--entrypoint', '/opt/hermes/.venv/bin/python',
                  'setup-storage', '/opt/private-hermes/provisioning/archive.py', *helper_args]
        check_bind_sources(launch, action)
        result = subprocess.run([*launch, *action], cwd=ROOT, stdin=stdin_file,
                                stdout=stdout_file, stderr=subprocess.PIPE)
    if result.returncode:
        message = result.stderr.decode(errors='replace').strip()
        raise RuntimeError(f'Offline archive helper failed (exit {result.returncode}):\n{message}')


def _default_backup_path(root, project):
    backups_dir = Path(root) / 'backups'
    directory(backups_dir, create=True, mode=0o700)
    backups_dir.chmod(0o700)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    candidate = backups_dir / f'{project}-{stamp}.tar.gz'
    counter = 1
    while candidate.exists() or candidate.is_symlink():
        candidate = backups_dir / f'{project}-{stamp}-{counter}.tar.gz'
        counter += 1
    return candidate


def _check_archive_path(root, path):
    # Directory identities also catch aliases on case-insensitive filesystems.
    # Check the link's parent as well as its target when restoring a symlink.
    directory_path = path.parent.resolve()
    parents = {directory_path, *directory_path.parents, *path.resolve().parents}
    for tree in ('config', 'data/executor'):
        target = Path(root) / tree
        if not target.exists():
            continue
        for parent in parents:
            if parent.exists() and parent.samefile(target):
                raise ValueError(f'Keep backup archives outside {tree}/: {path}')


def _resolve_backup_output(root, project, explicit=None):
    if explicit:
        path = Path(explicit).expanduser()
        if not path.is_absolute():
            path = Path(root) / path
        _check_archive_path(root, path)
        if path.exists() or path.is_symlink():
            raise ValueError(f'Backup destination already exists: {path}')
        if not path.parent.is_dir():
            raise ValueError(f'Backup destination directory does not exist: {path.parent}')
        return path
    return _default_backup_path(root, project)


def _resolve_restore_input(root, explicit=None):
    if explicit:
        path = Path(explicit).expanduser()
        if not path.is_absolute():
            path = Path(root) / path
        _check_archive_path(root, path)
        if not path.is_file():
            raise ValueError(f'Backup archive not found: {path}')
        return path
    backups_dir = Path(root) / 'backups'
    if not backups_dir.is_dir():
        raise ValueError('No backups/ directory found. Pass BACKUP_FILE=/path/to/archive.tar.gz.')
    directory(backups_dir)
    archives = sorted(
        (p for p in backups_dir.iterdir() if p.is_file() and p.name.endswith('.tar.gz')),
        key=lambda p: (p.stat().st_mtime_ns, p.name),
        reverse=True,
    )
    if not archives:
        raise ValueError('No .tar.gz archives found in backups/. Pass BACKUP_FILE=/path/to/archive.tar.gz.')
    _check_archive_path(root, archives[0])
    return archives[0]


def _validate_inner_tar_member(member, seen_symlinks, archive_name):
    name = member.name
    if not name:
        raise ValueError('Inner archive contains an empty member name.')
    if name.startswith('/'):
        raise ValueError(f'Inner archive member uses an absolute path: {name}')
    parts = PurePosixPath(name).parts
    if '..' in parts:
        raise ValueError(f'Inner archive member traverses outside root: {name}')
    if not (member.isreg() or member.isdir() or member.issym() or member.islnk()):
        raise ValueError(f'Inner archive contains disallowed special file: {name}')
    normalized = posixpath.normpath(name)
    if normalized == '.' and not member.isdir():
        raise ValueError('The archive root must be a directory.')
    if seen_symlinks:
        parent = posixpath.dirname(normalized)
        while parent and parent not in ('.', '/'):
            if parent in seen_symlinks:
                raise ValueError(f'Inner archive member traverses a symlink parent: {name}')
            parent = posixpath.dirname(parent)
    if member.issym():
        target = member.linkname
        # Executor and Hermes plugin environments can link to system
        # interpreters. GNU tar recreates the link without following it.
        if (archive_name.startswith('executor/') or
                (archive_name == 'volumes/hermes-data.tar' and normalized.startswith('installs/'))):
            return
        if target.startswith('/'):
            raise ValueError(f'Inner archive symlink uses an absolute target: {name} -> {target}')
        parent = posixpath.dirname(normalized)
        joined = posixpath.normpath(posixpath.join(parent, target))
        if joined == '..' or joined.startswith('../'):
            raise ValueError(f'Inner archive symlink escapes root: {name} -> {target}')
    elif member.islnk():
        target = member.linkname
        if target.startswith('/'):
            raise ValueError(f'Inner archive hardlink uses an absolute target: {name} -> {target}')
        if '..' in PurePosixPath(target).parts:
            raise ValueError(f'Inner archive hardlink escapes root: {name} -> {target}')
        joined = posixpath.normpath(target)
        if joined == '..' or joined.startswith('../'):
            raise ValueError(f'Inner archive hardlink escapes root: {name} -> {target}')
        if seen_symlinks:
            current = joined
            while current and current not in ('.', '/'):
                if current in seen_symlinks:
                    raise ValueError(f'Inner archive hardlink traverses a symlink: {name} -> {target}')
                current = posixpath.dirname(current)


def validate_archive(archive_path):
    with Path(archive_path).open('rb') as source:
        return _validate_stream(source)


def _validate_stream(source):
    """Validate outer archive structure, manifest, and every inner tarball before mutation."""
    seen = set()
    manifest = None
    env_bytes = None
    try:
        outer_cm = tarfile.open(fileobj=source, mode='r:gz')
    except (tarfile.TarError, EOFError, zlib.error) as error:
        raise ValueError(f'Corrupt backup archive: {error}') from None
    try:
        with outer_cm as outer:
            members = outer.getmembers()
            for member in members:
                if member.name in seen:
                    raise ValueError(f'Duplicate archive member: {member.name}')
                seen.add(member.name)
                if member.name not in ALLOWED_OUTER_MEMBERS:
                    raise ValueError(f'Unexpected archive member: {member.name}')
                if not member.isfile():
                    raise ValueError(f'Outer archive member must be a regular file: {member.name}')
            if 'manifest.json' not in seen:
                raise ValueError('Backup archive is missing manifest.json.')
            manifest_raw = outer.extractfile('manifest.json').read()
            try:
                manifest = json.loads(manifest_raw.decode('utf-8'))
            except (UnicodeDecodeError, json.JSONDecodeError) as error:
                raise ValueError(f'Invalid manifest.json: {error}') from None
            if not isinstance(manifest, dict):
                raise ValueError('manifest.json must be a JSON object.')
            if manifest.get('format_version') != FORMAT_VERSION:
                raise ValueError(f'Unsupported backup format_version: {manifest.get("format_version")!r}')
            for required_key in ('created_utc', 'compose_project_name', 'items'):
                if required_key not in manifest:
                    raise ValueError(f'manifest.json is missing required field: {required_key}')
            if not isinstance(manifest['items'], dict):
                raise ValueError('manifest.json items field must be an object.')
            expected_present = set()
            for item_name, present in manifest['items'].items():
                if item_name not in ALLOWED_OUTER_MEMBERS or item_name == 'manifest.json':
                    raise ValueError(f'Unknown item listed in manifest.json: {item_name}')
                if not isinstance(present, bool):
                    raise ValueError(f'Invalid presence flag for {item_name}')
                if present:
                    expected_present.add(item_name)
                    if item_name not in seen:
                        raise ValueError(f'manifest.json lists {item_name} as present, but it is missing from the archive.')
                elif item_name in seen:
                    raise ValueError(f'Archive contains {item_name}, but manifest.json marks it absent.')
            unlisted = (seen - {'manifest.json'}) - expected_present
            if unlisted:
                raise ValueError(f'Archive contains items not listed in manifest.json: {", ".join(sorted(unlisted))}')
            if set(manifest['items']) != ALLOWED_OUTER_MEMBERS - {'manifest.json'}:
                raise ValueError('Incomplete item list in manifest.json.')
            if 'host/env' in seen:
                env_bytes = outer.extractfile('host/env').read()
            for name in sorted(seen):
                if not name.endswith('.tar'):
                    continue
                stream = outer.extractfile(name)
                try:
                    with tarfile.open(fileobj=stream, mode='r:*') as inner:
                        members = inner.getmembers()
                        seen_symlinks = {posixpath.normpath(m.name) for m in members if m.issym()}
                        for inner_member in members:
                            _validate_inner_tar_member(inner_member, seen_symlinks, name)
                except (tarfile.TarError, EOFError, zlib.error) as error:
                    raise ValueError(f'Corrupt inner tarball {name}: {error}') from None
            # Drain the gzip stream to EOF to verify the CRC and end-of-stream marker.
            while outer.fileobj.read(65536):
                pass
    except (tarfile.TarError, EOFError, zlib.error) as error:
        raise ValueError(f'Corrupt backup archive: {error}') from None
    return manifest, env_bytes, seen


def _tar_host_directory(source_dir, output_path):
    with tarfile.open(output_path, 'w') as tar:
        for entry in sorted(Path(source_dir).iterdir(), key=lambda p: p.name):
            tar.add(entry, arcname=entry.name, recursive=True)


def _write_atomic_bytes(path, data, mode=0o600):
    fd, tmp_name = tempfile.mkstemp(prefix='.restore-tmp-', dir=path.parent)
    temporary = Path(tmp_name)
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _remove_path(path):
    if path.exists() or path.is_symlink():
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            path.unlink()


def _restore_host_directory(target_dir, tar_stream):
    target_dir = Path(target_dir)
    parent = target_dir.parent
    staging = Path(tempfile.mkdtemp(prefix='.config-restore-staging-', dir=parent))
    previous = parent / f'.config-restore-previous-{os.getpid()}'
    try:
        with tarfile.open(fileobj=tar_stream, mode='r:*') as inner:
            inner.extractall(path=staging, filter='tar')
        if target_dir.exists() or target_dir.is_symlink():
            _remove_path(previous)
            os.replace(target_dir, previous)
        try:
            os.replace(staging, target_dir)
        except BaseException:
            if (previous.exists() or previous.is_symlink()) and not (target_dir.exists() or target_dir.is_symlink()):
                os.replace(previous, target_dir)
            raise
        _remove_path(previous)
    finally:
        _remove_path(staging)


def create_backup(root=ROOT, backup_file=None):
    root = Path(root)
    require_engine_executable()
    with operation_lock(root):
        require_migrated_legacy(root, action='taking a backup')
        project = _current_project_name(root)
        _require_no_containers(project, 'make backup')
        command, _ = _resolve_storage_compose(project)
        # Snapshot existing volumes before launching setup-storage, which mounts
        # all seven volumes and causes the engine to auto-create absent ones.
        existing_volumes = _existing_volumes(project)
        destination = _resolve_backup_output(root, project, backup_file)
        for relative in ('config', 'data', 'data/executor', 'data/executor/home', 'data/executor/workspace'):
            try:
                directory(root / relative)
            except FileNotFoundError:
                pass
        acls = shared_permissions.enabled()
        commit, dirty = _git_metadata(root)
        created_utc = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
        items = {}

        with tempfile.TemporaryDirectory(prefix='private-hermes-backup-') as scratch:
            scratch_path = Path(scratch)
            staged_files = {}

            env_path = root / '.env'
            if env_path.is_symlink():
                raise ValueError('Back up a regular .env file, not a symlink.')
            if env_path.is_file():
                items['host/env'] = True
                staged_files['host/env'] = env_path
            else:
                items['host/env'] = False

            config_dir = root / 'config'
            if config_dir.is_dir():
                config_tar = scratch_path / 'config.tar'
                _tar_host_directory(config_dir, config_tar)
                items['host/config.tar'] = True
                staged_files['host/config.tar'] = config_tar
            else:
                items['host/config.tar'] = False

            # Ensure data/ exists so setup-storage's bind mount succeeds even on a
            # checkout without executor state yet.
            data_dir = root / 'data'
            if data_dir.is_dir():
                for name, container_path in EXECUTOR_DIRS.items():
                    key = f'executor/{name}.tar'
                    host_dir = data_dir / 'executor' / name
                    if host_dir.is_dir():
                        out_tar = scratch_path / f'executor-{name}.tar'
                        args = ['dump', container_path, *(['--acls'] if acls else [])]
                        with out_tar.open('wb') as stream:
                            _run_archive_helper(command, args, stdout_file=stream, host_userns=acls)
                        items[key] = True
                        staged_files[key] = out_tar
                    else:
                        items[key] = False
            else:
                for name in EXECUTOR_DIRS:
                    items[f'executor/{name}.tar'] = False

            for name, container_path in VOLUMES.items():
                key = f'volumes/{name}.tar'
                if name in existing_volumes:
                    if not data_dir.is_dir():
                        directory(data_dir, create=True, mode=0o700)
                    out_tar = scratch_path / f'volume-{name}.tar'
                    with out_tar.open('wb') as stream:
                        _run_archive_helper(command, ['dump', container_path], stdout_file=stream)
                    items[key] = True
                    staged_files[key] = out_tar
                else:
                    items[key] = False

            manifest = {
                'format_version': FORMAT_VERSION,
                'created_utc': created_utc,
                'compose_project_name': project,
                'git_commit': commit,
                'git_dirty': dirty,
                'workspace_acls': acls,
                'items': items,
            }
            manifest_bytes = (json.dumps(manifest, indent=2, sort_keys=True) + '\n').encode('utf-8')
            manifest_path = scratch_path / 'manifest.json'
            manifest_path.write_bytes(manifest_bytes)

            fd, tmp_name = tempfile.mkstemp(prefix='.backup-tmp-', dir=destination.parent)
            temporary = Path(tmp_name)
            try:
                os.fchmod(fd, 0o600)
                with os.fdopen(fd, 'wb') as raw_stream:
                    with tarfile.open(fileobj=raw_stream, mode='w:gz') as outer:
                        outer.add(manifest_path, arcname='manifest.json')
                        for arcname in sorted(staged_files):
                            outer.add(staged_files[arcname], arcname=arcname)
                    raw_stream.flush()
                    os.fsync(raw_stream.fileno())
                validate_archive(temporary)
                # Atomic non-clobbering link prevents overwriting an existing destination.
                os.link(temporary, destination)
            finally:
                temporary.unlink(missing_ok=True)
        print(f'Backup saved: {destination}')
        print('Protect this archive as a secret (it contains API keys, WebApp credentials, onion keys, and wallet.key).')
        print('Back up any CODE_EXECUTOR_BIND_MOUNTS directories separately and copy archives off-machine for disaster recovery.')
        return destination


def resolve_restore_target_project(root, env_bytes):
    if env_bytes is None:
        return _current_project_name(root)
    # Use the same selector and precedence as make up, without installing
    # the archived settings or running Compose against them.
    with tempfile.TemporaryDirectory(prefix='private-hermes-settings-') as folder:
        path = Path(folder) / '.env'
        path.write_bytes(env_bytes)
        selected = read_selector(path=path)
        if selected != engine():
            raise RuntimeError(f'The restored .env selects {selected}, but restore is using {engine()}. '
                               f'Run CONTAINER_ENGINE={selected} make build and '
                               f'CONTAINER_ENGINE={selected} make restore with the same BACKUP_FILE.')
        return _current_project_name(folder)


def restore_backup(root=ROOT, backup_file=None, *, assume_yes=False):
    root = Path(root)
    require_engine_executable()
    with operation_lock(root), ExitStack() as files:
        require_migrated_legacy(root, action='restoring a backup')
        archive_path = _resolve_restore_input(root, backup_file)
        source = files.enter_context(archive_path.open('rb'))
        manifest, env_bytes, present = _validate_stream(source)
        if 'host/config.tar' in present and not hasattr(tarfile, 'tar_filter'):
            raise RuntimeError('Restoring config/ requires Python tarfile extraction filters. '
                               'Update python3 to a patched release or Python 3.12 or newer and retry make restore.')
        current_project = _current_project_name(root)
        target_project = resolve_restore_target_project(root, env_bytes)
        for project in dict.fromkeys((current_project, target_project)):
            _require_no_containers(project, 'make restore')
        command, _ = _resolve_storage_compose(target_project, allow_default_image_fallback=True)

        print(f'Archive:        {archive_path}')
        print(f'Created (UTC):  {manifest["created_utc"]}')
        print(f'Git commit:     {manifest.get("git_commit", "unknown")}'
              + (' (dirty)' if manifest.get('git_dirty') else ''))
        print(f'Source project: {manifest["compose_project_name"]}')
        print(f'Target project: {target_project} ({engine()})')
        included = [name for name, flag in sorted(manifest['items'].items()) if flag]
        print('Included items: ' + ', '.join(included))
        if target_project != current_project:
            print(f'Warning: target project {target_project!r} differs from current checkout project {current_project!r}.')
        if target_project != manifest['compose_project_name']:
            print(f'Warning: target project {target_project!r} differs from backup manifest project {manifest["compose_project_name"]!r}.')

        if not assume_yes:
            if not sys.stdin.isatty():
                raise RuntimeError('Refusing non-interactive restore without --yes.')
            answer = input('Restore this backup? This replaces current .env, config/, data/executor/, and named volumes. [y/N] ').strip().lower()
            if answer not in ('y', 'yes'):
                raise RuntimeError('Restore cancelled; existing files and volumes were not changed.')

        directory(root / 'data', create=True, mode=0o700)
        directory(root / 'data/executor', create=True, mode=0o700)
        acls = shared_permissions.enabled() and bool(manifest.get('workspace_acls'))

        source.seek(0)
        with tarfile.open(fileobj=source, mode='r:gz') as outer:
            # Restore container-managed directories and volumes before replacing
            # host .env so setup-storage runs against the validated .env.
            with tempfile.TemporaryDirectory(prefix='private-hermes-restore-') as scratch:
                scratch_path = Path(scratch)
                for name, container_path in EXECUTOR_DIRS.items():
                    key = f'executor/{name}.tar'
                    if key not in present:
                        continue
                    tmp_tar = scratch_path / 'item.tar'
                    with outer.extractfile(key) as reader, tmp_tar.open('wb') as writer:
                        shutil.copyfileobj(reader, writer)
                    args = ['restore-dir', container_path, *(['--acls'] if acls else [])]
                    with tmp_tar.open('rb') as stream:
                        _run_archive_helper(command, args, stdin_file=stream, host_userns=acls)
                for name, container_path in VOLUMES.items():
                    key = f'volumes/{name}.tar'
                    if key not in present:
                        continue
                    tmp_tar = scratch_path / 'item.tar'
                    with outer.extractfile(key) as reader, tmp_tar.open('wb') as writer:
                        shutil.copyfileobj(reader, writer)
                    with tmp_tar.open('rb') as stream:
                        _run_archive_helper(command, ['restore-volume', container_path], stdin_file=stream)
            if 'host/config.tar' in present:
                _restore_host_directory(root / 'config', outer.extractfile('host/config.tar'))
            if 'host/env' in present:
                _write_atomic_bytes(root / '.env', outer.extractfile('host/env').read(), mode=0o600)

        print(f'Restore complete for project {target_project!r}.')
        print(f'If rolling back across versions, check out commit {manifest.get("git_commit", "unknown")} first. Start with '
              f'CONTAINER_ENGINE={engine()} COMPOSE_PROJECT_NAME={target_project} make up.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest='action', required=True)
    backup_cmd = subparsers.add_parser('backup', help='Back up stopped stack state into a single archive')
    backup_cmd.add_argument('file', nargs='?', default=None, help='Destination archive path (.tar.gz)')
    restore_cmd = subparsers.add_parser('restore', help='Restore stopped stack state from a backup archive')
    restore_cmd.add_argument('file', nargs='?', default=None, help='Source archive path (.tar.gz)')
    restore_cmd.add_argument('--yes', action='store_true', help='Skip interactive confirmation prompt')
    args = parser.parse_args()
    explicit = args.file if args.file is not None else os.environ.get('PRIVATE_HERMES_BACKUP_FILE', '').strip() or None
    if args.action == 'backup':
        create_backup(ROOT, explicit)
    else:
        restore_backup(ROOT, explicit, assume_yes=args.yes)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, RuntimeError) as error:
        raise SystemExit(str(error)) from None
