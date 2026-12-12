"""Unit tests for make backup and make restore archive validation and guards."""
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import backup  # noqa: E402


def _make_inner_tar(entries):
    """Build an in-memory tar archive from a list of (TarInfo, bytes | None)."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode='w') as tar:
        for info, payload in entries:
            if payload is not None:
                info.size = len(payload)
                tar.addfile(info, io.BytesIO(payload))
            else:
                tar.addfile(info)
    return buf.getvalue()


def _make_outer_archive(path, files, *, manifest=None):
    if manifest is None:
        manifest = {
            'format_version': backup.FORMAT_VERSION,
            'created_utc': '2026-12-12T00:00:00Z',
            'compose_project_name': 'private-hermes',
            'git_commit': 'deadbeef',
            'git_dirty': False,
            'workspace_acls': False,
            'items': {name: (name in files) for name in backup.ALLOWED_OUTER_MEMBERS if name != 'manifest.json'},
        }
    with tarfile.open(path, 'w:gz') as outer:
        mbytes = json.dumps(manifest).encode('utf-8')
        minfo = tarfile.TarInfo('manifest.json')
        minfo.size = len(mbytes)
        outer.addfile(minfo, io.BytesIO(mbytes))
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            outer.addfile(info, io.BytesIO(data))


class BackupValidationTests(unittest.TestCase):
    def test_valid_archive_with_in_tree_relative_symlink_passes(self):
        with tempfile.TemporaryDirectory() as folder:
            archive = Path(folder) / 'ok.tar.gz'
            f_info = tarfile.TarInfo('./sub/file.txt')
            s_info = tarfile.TarInfo('./sub/link')
            s_info.type = tarfile.SYMTYPE
            s_info.linkname = 'file.txt'
            inner = _make_inner_tar([(f_info, b'hello'), (s_info, None)])
            _make_outer_archive(archive, {'host/env': b'COMPOSE_PROJECT_NAME=demo\n', 'volumes/hermes-data.tar': inner})
            manifest, env_bytes, present = backup.validate_archive(archive)
            self.assertEqual(manifest['compose_project_name'], 'private-hermes')
            self.assertEqual(env_bytes, b'COMPOSE_PROJECT_NAME=demo\n')
            self.assertIn('volumes/hermes-data.tar', present)

    def test_outer_archive_rejects_unexpected_member_and_non_regular_file(self):
        with tempfile.TemporaryDirectory() as folder:
            bad = Path(folder) / 'extra.tar.gz'
            _make_outer_archive(bad, {'evil.txt': b'nope'})
            with self.assertRaisesRegex(ValueError, 'Unexpected archive member'):
                backup.validate_archive(bad)

            sym = Path(folder) / 'sym.tar.gz'
            with tarfile.open(sym, 'w:gz') as outer:
                info = tarfile.TarInfo('host/env')
                info.type = tarfile.SYMTYPE
                info.linkname = '/etc/passwd'
                outer.addfile(info)
            with self.assertRaisesRegex(ValueError, 'must be a regular file'):
                backup.validate_archive(sym)

    def test_inner_tar_rejects_traversal_absolute_device_and_escaping_links(self):
        cases = []
        abs_info = tarfile.TarInfo('/etc/passwd')
        cases.append(('absolute path', [(abs_info, b'x')]))

        trav_info = tarfile.TarInfo('../escape')
        cases.append(('traverses outside root', [(trav_info, b'x')]))

        fifo_info = tarfile.TarInfo('pipe')
        fifo_info.type = tarfile.FIFOTYPE
        cases.append(('disallowed special file', [(fifo_info, None)]))

        esc_sym = tarfile.TarInfo('sub/link')
        esc_sym.type = tarfile.SYMTYPE
        esc_sym.linkname = '../../outside'
        cases.append(('symlink escapes root', [(esc_sym, None)]))

        abs_sym = tarfile.TarInfo('link')
        abs_sym.type = tarfile.SYMTYPE
        abs_sym.linkname = '/etc/shadow'
        cases.append(('symlink uses an absolute target', [(abs_sym, None)]))

        esc_lnk = tarfile.TarInfo('sub/hard')
        esc_lnk.type = tarfile.LNKTYPE
        esc_lnk.linkname = '../outside'
        cases.append(('hardlink escapes root', [(esc_lnk, None)]))

        chain_sym = tarfile.TarInfo('a/b')
        chain_sym.type = tarfile.SYMTYPE
        chain_sym.linkname = '..'
        chain_child = tarfile.TarInfo('a/b/c')
        chain_child.type = tarfile.REGTYPE
        cases.append(('traverses a symlink parent', [(chain_sym, None), (chain_child, b'x')]))

        lnk_dotdot = tarfile.TarInfo('leak')
        lnk_dotdot.type = tarfile.LNKTYPE
        lnk_dotdot.linkname = 'a/b/../../etc/passwd'
        cases.append(('hardlink escapes root', [(chain_sym, None), (lnk_dotdot, None)]))

        lnk_sym = tarfile.TarInfo('leak2')
        lnk_sym.type = tarfile.LNKTYPE
        lnk_sym.linkname = 'a/b/target'
        cases.append(('hardlink traverses a symlink', [(chain_sym, None), (lnk_sym, None)]))

        with tempfile.TemporaryDirectory() as folder:
            for pattern, entries in cases:
                archive = Path(folder) / f'{pattern.replace(" ", "_")}.tar.gz'
                inner = _make_inner_tar(entries)
                _make_outer_archive(archive, {'volumes/hermes-data.tar': inner})
                with self.assertRaisesRegex(ValueError, pattern):
                    backup.validate_archive(archive)

    def test_corrupt_outer_non_dict_manifest_and_unlisted_member_are_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            corrupt = Path(folder) / 'corrupt.tar.gz'
            corrupt.write_bytes(b'not a gzip archive')
            with self.assertRaisesRegex(ValueError, 'Corrupt backup archive'):
                backup.validate_archive(corrupt)

            valid = Path(folder) / 'valid.tar.gz'
            _make_outer_archive(valid, {'host/env': b'WEBAPP_PORT=9120\n' * 100})
            truncated = Path(folder) / 'truncated.tar.gz'
            truncated.write_bytes(valid.read_bytes()[:-12])
            with self.assertRaisesRegex(ValueError, 'Corrupt backup archive'):
                backup.validate_archive(truncated)

            non_dict = Path(folder) / 'list-manifest.tar.gz'
            _make_outer_archive(non_dict, {}, manifest=['not', 'a', 'dict'])
            with self.assertRaisesRegex(ValueError, 'must be a JSON object'):
                backup.validate_archive(non_dict)

            unlisted = Path(folder) / 'unlisted.tar.gz'
            manifest = {
                'format_version': backup.FORMAT_VERSION,
                'created_utc': '2026-12-12T00:00:00Z',
                'compose_project_name': 'private-hermes',
                'items': {},
            }
            _make_outer_archive(unlisted, {'host/env': b'WEBAPP_PORT=9120\n'}, manifest=manifest)
            with self.assertRaisesRegex(ValueError, 'not listed in manifest.json'):
                backup.validate_archive(unlisted)

    def test_manifest_requires_explicit_presence_flags(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'invalid.tar.gz'
            for flags, error in [({}, 'Incomplete item list'), ({'host/env': 'false'}, 'Invalid presence flag')]:
                _make_outer_archive(path, {}, manifest={
                    'format_version': 1, 'created_utc': '2026-12-12T00:00:00Z',
                    'compose_project_name': 'test', 'items': flags,
                })
                with self.assertRaisesRegex(ValueError, error):
                    backup.validate_archive(path)

    def test_restore_requires_extraction_filters_before_replacing_state(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            archive = root / 'snapshot.tar.gz'
            _make_outer_archive(archive, {'host/config.tar': _make_inner_tar([]),
                                          'volumes/hermes-data.tar': _make_inner_tar([])})
            with patch.object(backup, 'require_engine_executable'), \
                    patch.object(backup, 'tarfile', wraps=tarfile) as old_tarfile, \
                    patch.object(backup, '_run_archive_helper') as run:
                del old_tarfile.tar_filter
                with self.assertRaisesRegex(RuntimeError, 'extraction filters'):
                    backup.restore_backup(root, str(archive), assume_yes=True)
                run.assert_not_called()
                self.assertFalse((root / 'data').exists())

    def test_restore_uses_retained_settings_and_rejects_engine_change(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {}, clear=True), \
                patch.object(backup, 'engine', return_value='docker'):
            root = Path(folder)
            (root / '.env').write_text('COMPOSE_PROJECT_NAME=retained\n')
            self.assertEqual(backup.resolve_restore_target_project(root, None), 'retained')
            self.assertEqual(backup.resolve_restore_target_project(root, b''), backup.DEFAULT_PROJECT)
            custom = b'COMPOSE_PROJECT_NAME=from-env # inline comment\n'
            self.assertEqual(backup.resolve_restore_target_project(root, custom), 'from-env')
            podman = custom + b'CONTAINER_ENGINE=podman\n'
            archive = root / 'restore.tar.gz'
            _make_outer_archive(archive, {'host/env': podman})
            with patch.object(backup, 'require_engine_executable'), patch.object(backup, '_run_archive_helper') as run:
                with self.assertRaisesRegex(RuntimeError, 'CONTAINER_ENGINE=podman make restore'):
                    backup.restore_backup(root, str(archive), assume_yes=True)
                run.assert_not_called()
            self.assertFalse((root / 'data').exists())
            with patch.dict(os.environ, COMPOSE_PROJECT_NAME='from-shell', CONTAINER_ENGINE='docker'):
                self.assertEqual(backup.resolve_restore_target_project(root, podman), 'from-shell')

    def test_volume_listing_is_checked_and_exact(self):
        with patch.object(backup.subprocess, 'check_output') as listing:
            listing.return_value = 'other_tor-data\nproj_ssh-agent\nproj_hermes-data2\n'
            self.assertEqual(backup._existing_volumes('proj'), {'ssh-agent'})
            listing.side_effect = subprocess.CalledProcessError(1, ['volume', 'ls'])
            with self.assertRaisesRegex(RuntimeError, 'Cannot list'):
                backup._existing_volumes('proj')

    def test_backup_never_publishes_an_unsupported_archive(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'config').mkdir()
            (root / 'config/link').symlink_to('/unsupported')
            with patch.object(backup, 'require_engine_executable'), \
                    patch.object(backup, '_require_no_containers'), \
                    patch.object(backup, '_resolve_storage_compose', return_value=([], 'image')), \
                    patch.object(backup, '_existing_volumes', return_value=set()), \
                    patch.object(backup.shared_permissions, 'enabled', return_value=False):
                with self.assertRaisesRegex(ValueError, 'absolute target'):
                    backup.create_backup(root)
            self.assertEqual(list((root / 'backups').iterdir()), [])

    def test_archive_paths_cannot_overlap_replaced_trees(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ('config', 'data/executor/workspace', 'data/executor/home'):
                tree = root / name
                tree.mkdir(parents=True)
                alias = root / tree.name
                if alias != tree:
                    alias.symlink_to(tree)
                with self.assertRaisesRegex(ValueError, 'outside'):
                    backup._resolve_backup_output(root, 'proj', str(alias / 'file.tar.gz'))
                alternate = root / name.upper()
                if alternate.exists() and alternate.samefile(tree):
                    with self.assertRaisesRegex(ValueError, 'outside'):
                        backup._resolve_backup_output(root, 'proj', str(alternate / 'file.tar.gz'))
                (tree / 'file.tar.gz').touch()
                with self.assertRaisesRegex(ValueError, 'outside'):
                    backup._resolve_restore_input(root, str(alias / 'file.tar.gz'))

    def test_executor_interpreter_link_is_inert_in_either_archive_order(self):
        with tempfile.TemporaryDirectory() as folder:
            archive = Path(folder) / 'python.tar.gz'
            link = tarfile.TarInfo('.venv/bin/python')
            link.type = tarfile.SYMTYPE
            link.linkname = '/usr/bin/python3'
            key = 'executor/workspace.tar'
            _make_outer_archive(archive, {key: _make_inner_tar([(link, None)])})
            backup.validate_archive(archive)
            entries = [(link, None), (tarfile.TarInfo('.venv/bin/python/file'), b'x')]
            for order in (entries, entries[::-1]):
                _make_outer_archive(archive, {key: _make_inner_tar(order)})
                with self.assertRaisesRegex(ValueError, 'symlink parent'):
                    backup.validate_archive(archive)

    def test_backup_refuses_unmigrated_legacy_directory_and_running_containers(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'data/tor').mkdir(parents=True)
            (root / 'data/tor/state').write_text('legacy')
            with patch.object(backup, 'require_engine_executable'):
                with self.assertRaisesRegex(RuntimeError, 'Legacy data/tor/ has not been migrated'):
                    backup.create_backup(root)
                with self.assertRaisesRegex(RuntimeError, 'Legacy data/tor/ has not been migrated'):
                    backup.restore_backup(root, assume_yes=True)

            (root / 'data/tor/state').unlink()
            (root / 'data/tor').rmdir()
            with patch.object(backup, 'require_engine_executable'), \
                    patch.object(backup.subprocess, 'check_output', return_value='abc123\n'):
                with self.assertRaisesRegex(RuntimeError, 'Stop and remove containers'):
                    backup.create_backup(root)

    def test_backup_destination_refuses_overwrite_and_restore_picks_newest(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            existing = root / 'taken.tar.gz'
            existing.write_text('do not overwrite')
            with self.assertRaisesRegex(ValueError, 'already exists'):
                backup._resolve_backup_output(root, 'proj', str(existing))

            backups_dir = root / 'backups'
            backups_dir.mkdir()
            older = backups_dir / 'proj-20260101T000000Z.tar.gz'
            newer = backups_dir / 'proj-20261212T000000Z.tar.gz'
            older.write_text('old')
            newer.write_text('new')
            os.utime(older, (1000, 1000))
            os.utime(newer, (2000, 2000))
            self.assertEqual(backup._resolve_restore_input(root), newer)

    def test_restore_image_fallback_uses_default_image_for_custom_project(self):
        cfg = json.dumps({'services': {'setup-storage': {'image': 'custom-agent:local'}}})
        env_without = {k: v for k, v in os.environ.items() if k != 'IMAGE_PREFIX'}
        with patch.dict(os.environ, env_without, clear=True), \
                patch.object(backup, 'maintenance_compose', side_effect=[['docker', 'compose'], ['env', 'IMAGE_PREFIX=private-hermes', 'docker', 'compose']]), \
                patch.object(backup.subprocess, 'check_output', return_value=cfg), \
                patch.object(backup, 'engine_image_available', side_effect=lambda img: img == 'private-hermes-agent:local'):
            _, image = backup._resolve_storage_compose('custom', allow_default_image_fallback=True)
            self.assertEqual(image, 'private-hermes-agent:local')

    def test_restore_refuses_containers_in_current_or_target_project(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {}, clear=True), \
                patch.object(backup, 'require_engine_executable'), patch.object(backup, 'engine', return_value='docker'):
            root = Path(folder)
            (root / '.env').write_text('COMPOSE_PROJECT_NAME=current\n')
            archive = root / 'saved.tar.gz'
            _make_outer_archive(archive, {'host/env': b'COMPOSE_PROJECT_NAME=target\n'})
            for project in ('current', 'target'):
                with self.subTest(project=project), patch.object(backup.subprocess, 'check_output') as command:
                    command.side_effect = lambda args, **kw: (
                        'container' if f'label=com.docker.compose.project={project}' in args else '')
                    with self.assertRaisesRegex(RuntimeError, f"project '{project}'.*make down"):
                        backup.restore_backup(root, str(archive), assume_yes=True)
                    self.assertEqual((root / '.env').read_text(), 'COMPOSE_PROJECT_NAME=current\n')
                    self.assertFalse((root / 'data').exists())

    def test_restore_refuses_non_interactive_without_yes(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            archive = root / 'ok.tar.gz'
            _make_outer_archive(archive, {'host/env': b'WEBAPP_PORT=9120\n'})
            with patch.object(backup, 'require_engine_executable'), \
                    patch.object(backup, '_require_no_containers'), \
                    patch.object(backup, '_resolve_storage_compose', return_value=(['docker', 'compose'], 'img')), \
                    patch.object(sys.stdin, 'isatty', return_value=False):
                with self.assertRaisesRegex(RuntimeError, 'Refusing non-interactive restore'):
                    backup.restore_backup(root, str(archive), assume_yes=False)


if __name__ == '__main__':
    unittest.main()
