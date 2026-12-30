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

        empty_sym = tarfile.TarInfo('empty_link')
        empty_sym.type = tarfile.SYMTYPE
        empty_sym.linkname = ''
        cases.append(('symlink uses an empty target', [(empty_sym, None)]))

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

        lnk_missing = tarfile.TarInfo('dangling')
        lnk_missing.type = tarfile.LNKTYPE
        lnk_missing.linkname = 'missing.txt'
        cases.append(('hardlink target is missing or invalid', [(lnk_missing, None)]))

        dir_entry = tarfile.TarInfo('subdir')
        dir_entry.type = tarfile.DIRTYPE
        lnk_dir = tarfile.TarInfo('dirlink')
        lnk_dir.type = tarfile.LNKTYPE
        lnk_dir.linkname = 'subdir'
        cases.append(('hardlink target is missing or invalid', [(dir_entry, None), (lnk_dir, None)]))

        # Duplicate path replacing earlier regular file with a directory
        f_a = tarfile.TarInfo('a')
        d_a = tarfile.TarInfo('./a')
        d_a.type = tarfile.DIRTYPE
        hl_a = tarfile.TarInfo('b')
        hl_a.type = tarfile.LNKTYPE
        hl_a.linkname = 'a'
        cases.append(('duplicate path', [(f_a, b'x'), (d_a, None), (hl_a, None)]))

        # Hardlink target requiring directory semantics (a/.)
        hl_dot = tarfile.TarInfo('c')
        hl_dot.type = tarfile.LNKTYPE
        hl_dot.linkname = 'a/.'
        cases.append(('hardlink target is missing or invalid', [(tarfile.TarInfo('a'), b'x'), (hl_dot, None)]))

        # Non-directory ancestor (regular file or hardlink used as parent directory)
        hl_b = tarfile.TarInfo('b')
        hl_b.type = tarfile.LNKTYPE
        hl_b.linkname = 'a'
        cases.append(('non-directory parent', [(tarfile.TarInfo('a'), b'x'), (hl_b, None), (tarfile.TarInfo('b/c'), b'y')]))
        cases.append(('non-directory parent', [(tarfile.TarInfo('b/c'), b'y'), (tarfile.TarInfo('a'), b'x'), (hl_b, None)]))

        with tempfile.TemporaryDirectory() as folder:
            # Valid hardlink to an earlier regular file passes validation
            ok_hard = Path(folder) / 'ok_hardlink.tar.gz'
            reg = tarfile.TarInfo('orig.txt')
            hl = tarfile.TarInfo('copy.txt')
            hl.type = tarfile.LNKTYPE
            hl.linkname = 'orig.txt'
            _make_outer_archive(ok_hard, {'volumes/hermes-data.tar': _make_inner_tar([(reg, b'data'), (hl, None)])})
            backup.validate_archive(ok_hard)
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

    def test_volume_listing_is_checked_and_discovers_project_labeled_sidecar_volumes(self):
        def fake_check_output(cmd, **kw):
            if 'ps' in cmd:
                return ''
            if 'inspect' in cmd:
                by_name = {
                    'proj_ssh-agent': {
                        'Name': 'proj_ssh-agent', 'Driver': 'local', 'Options': {},
                        'Labels': {'com.docker.compose.project': 'proj', 'com.docker.compose.volume': 'ssh-agent'},
                    },
                    'proj_signal-cli-data': {
                        'Name': 'proj_signal-cli-data', 'Driver': 'local', 'Options': {},
                        'Labels': {'com.docker.compose.project': 'proj', 'com.docker.compose.volume': 'signal-cli-data'},
                    },
                    'proj_hermes-data2': {
                        'Name': 'proj_hermes-data2', 'Driver': 'local', 'Options': {},
                        'Labels': {'com.docker.compose.project': 'other', 'com.docker.compose.volume': 'hermes-data2'},
                    },
                }
                return json.dumps([by_name[n] for n in cmd[cmd.index('inspect') + 1:] if n in by_name])
            if '--filter' in cmd:
                return 'proj_ssh-agent\nproj_signal-cli-data\nproj_hermes-data2\nproj_teep-auth\nproj_tor-x402_treazury\n'
            return 'other_tor-data\nproj_ssh-agent\nproj_hermes-data2\n'

        with patch.object(backup.subprocess, 'check_output', side_effect=fake_check_output):
            self.assertEqual(backup._existing_volumes('proj'), {'ssh-agent', 'signal-cli-data'})

        # Conflicting core volume owner must fail loudly rather than silently omitting core data
        def fake_foreign_core(cmd, **kw):
            if 'inspect' in cmd:
                return json.dumps([{
                    'Name': 'proj_hermes-data', 'Driver': 'local', 'Options': {},
                    'Labels': {'com.docker.compose.project': 'other', 'com.docker.compose.volume': 'hermes-data'},
                }])
            if '--filter' in cmd:
                return ''
            return 'proj_hermes-data\n'

        with patch.object(backup.subprocess, 'check_output', side_effect=fake_foreign_core):
            with self.assertRaisesRegex(RuntimeError, "owned by project 'other'"):
                backup._existing_volumes('proj')
        with patch.object(backup.subprocess, 'check_output', side_effect=subprocess.CalledProcessError(1, ['volume', 'ls'])):
            with self.assertRaisesRegex(RuntimeError, 'Cannot list'):
                backup._existing_volumes('proj')

    def test_archive_validation_accepts_extra_project_volumes_and_rejects_bad_volume_names(self):
        with tempfile.TemporaryDirectory() as folder:
            archive = Path(folder) / 'sidecar.tar.gz'
            inner = _make_inner_tar([(tarfile.TarInfo('account.db'), b'signal-data')])
            manifest = {
                'format_version': backup.FORMAT_VERSION,
                'created_utc': '2026-12-12T00:00:00Z',
                'compose_project_name': 'private-hermes',
                'git_commit': 'deadbeef',
                'git_dirty': False,
                'workspace_acls': False,
                'items': {
                    **{name: False for name in backup.ALLOWED_OUTER_MEMBERS if name != 'manifest.json'},
                    'volumes/signal-cli-data.tar': True,
                    'volumes/custom-vol.tar': True,
                },
            }
            _make_outer_archive(
                archive,
                {'volumes/signal-cli-data.tar': inner, 'volumes/custom-vol.tar': inner},
                manifest=manifest,
            )
            _, _, present = backup.validate_archive(archive)
            self.assertIn('volumes/signal-cli-data.tar', present)
            self.assertIn('volumes/custom-vol.tar', present)

            for bad_member in (
                'volumes/a/b.tar', 'volumes/..tar', 'volumes/..tar', 'volumes/bad$vol.tar',
                'volumes/teep-auth.tar', 'volumes/tor-x402_treazury.tar',
            ):
                bad = Path(folder) / 'bad.tar.gz'
                _make_outer_archive(bad, {bad_member: inner})
                with self.assertRaisesRegex(ValueError, 'Unexpected archive member'):
                    backup.validate_archive(bad)

            # Valid Compose keys starting with _, -, ., or single letter are accepted
            for ok_name in ('_db', '-files', '.cache', 'a'):
                ok_key = f'volumes/{ok_name}.tar'
                ok_arch = Path(folder) / f'ok_{abs(hash(ok_name))}.tar.gz'
                ok_manifest = {
                    'format_version': backup.FORMAT_VERSION,
                    'created_utc': '2026-12-12T00:00:00Z',
                    'compose_project_name': 'private-hermes',
                    'git_commit': 'deadbeef',
                    'git_dirty': False,
                    'workspace_acls': False,
                    'items': {
                        **{name: False for name in backup.ALLOWED_OUTER_MEMBERS if name != 'manifest.json'},
                        ok_key: True,
                    },
                }
                _make_outer_archive(ok_arch, {ok_key: inner}, manifest=ok_manifest)
                _, _, ok_present = backup.validate_archive(ok_arch)
                self.assertIn(ok_key, ok_present)

    def test_verify_restore_volumes_rejects_foreign_unlabeled_active_and_unsupported_volumes(self):
        def fake_foreign(cmd, **kw):
            if 'inspect' in cmd:
                return json.dumps([{
                    'Name': 'team_blue_hermes-data',
                    'Driver': 'local',
                    'Options': {},
                    'Labels': {'com.docker.compose.project': 'team_blue', 'com.docker.compose.volume': 'hermes-data'},
                }])
            return 'team_blue_hermes-data\n'

        with patch.object(backup.subprocess, 'check_output', side_effect=fake_foreign):
            with self.assertRaisesRegex(RuntimeError, "owned by project 'team_blue'"):
                backup._verify_restore_volumes('team', ['blue_hermes-data'])

        # Unlabeled destination for an extra (non-core) volume must be refused
        def fake_unlabeled(cmd, **kw):
            if 'inspect' in cmd:
                return json.dumps([{'Name': 'proj_extra', 'Driver': 'local', 'Options': {}, 'Labels': {}}])
            return 'proj_extra\n'

        with patch.object(backup.subprocess, 'check_output', side_effect=fake_unlabeled):
            with self.assertRaisesRegex(RuntimeError, 'without matching Compose labels'):
                backup._verify_restore_volumes('proj', ['extra'])

        # Active container referencing backup or destination volume must be refused
        def fake_in_use(cmd, **kw):
            if 'ps' in cmd:
                return 'cid123\n'
            if 'inspect' in cmd:
                return json.dumps([{
                    'Name': 'proj_extra', 'Driver': 'local', 'Options': {},
                    'Labels': {'com.docker.compose.project': 'proj', 'com.docker.compose.volume': 'extra'},
                }])
            return 'proj_extra\n'

        with patch.object(backup.subprocess, 'check_output', side_effect=fake_in_use):
            with self.assertRaisesRegex(RuntimeError, 'attached to container'):
                backup._existing_volumes('proj')
            with self.assertRaisesRegex(RuntimeError, 'attached to container'):
                backup._verify_restore_volumes('proj', ['extra'])

        # Unsupported sidecar volumes (driver_opts or custom user labels) warn & skip on backup, refuse on restore
        for label_set, opts, pattern in [
            ({'com.docker.compose.project': 'proj', 'com.docker.compose.volume': 'bind-vol'},
             {'device': '/host/data', 'o': 'bind', 'type': 'none'}, 'driver_opts'),
            ({'com.docker.compose.project': 'proj', 'com.docker.compose.volume': 'bind-vol', 'custom.tag': '1'},
             {}, 'custom labels'),
        ]:
            def fake_unsupported(cmd, _labels=label_set, _opts=opts, **kw):
                if 'inspect' in cmd:
                    return json.dumps([{
                        'Name': 'proj_bind-vol', 'Driver': 'local', 'Options': _opts, 'Labels': _labels,
                    }])
                return 'proj_bind-vol\n'

            err = io.StringIO()
            with patch.object(backup.subprocess, 'check_output', side_effect=fake_unsupported), \
                    patch.object(sys, 'stderr', err):
                self.assertEqual(backup._existing_volumes('proj'), set())
            self.assertIn(pattern, err.getvalue())
            with patch.object(backup.subprocess, 'check_output', side_effect=fake_unsupported):
                with self.assertRaisesRegex(RuntimeError, pattern):
                    backup._verify_restore_volumes('proj', ['bind-vol'])

    def test_create_backup_avoids_case_insensitive_staging_collision(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            payloads = {
                backup.VOLUMES['hermes-data']: _make_inner_tar([(tarfile.TarInfo('core.txt'), b'core-data')]),
                backup.EXTRA_VOLUME_MOUNT: _make_inner_tar([(tarfile.TarInfo('side.txt'), b'sidecar-data')]),
            }
            def fake_helper(cmd, args, *, stdout_file=None, **kw):
                stdout_file.write(payloads[args[1]])
            with patch.object(backup, 'require_engine_executable'), \
                    patch.object(backup, '_require_no_containers'), \
                    patch.object(backup, '_resolve_storage_compose', return_value=([], 'image')), \
                    patch.object(backup, '_existing_volumes', return_value={'hermes-data', 'Hermes-data'}), \
                    patch.object(backup, '_run_archive_helper', side_effect=fake_helper), \
                    patch.object(backup.shared_permissions, 'enabled', return_value=False):
                dest = backup.create_backup(root)
            with tarfile.open(dest, 'r:gz') as outer:
                with tarfile.open(fileobj=outer.extractfile('volumes/hermes-data.tar'), mode='r:*') as t1:
                    self.assertEqual(t1.extractfile('core.txt').read(), b'core-data')
                with tarfile.open(fileobj=outer.extractfile('volumes/Hermes-data.tar'), mode='r:*') as t2:
                    self.assertEqual(t2.extractfile('side.txt').read(), b'sidecar-data')

    def test_sidecars_host_state_backup_validation_and_restore(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / 'src'
            (root / 'sidecars/anymd').mkdir(parents=True)
            (root / 'sidecars/anymd/compose.yaml').write_text('tracked: true\n')
            (root / 'sidecars/anymd/.env').write_text('MCP_API_KEY=secret123\n')
            (root / 'sidecars/custom/my-tool').mkdir(parents=True)
            (root / 'sidecars/custom/my-tool/compose.yaml').write_text('services: {}\n')
            (root / 'sidecars/custom/my-tool/.env').write_text('TOKEN=abc\n')
            os.chmod(root / 'sidecars/custom/my-tool/.env', 0o600)

            with patch.object(backup, 'require_engine_executable'), \
                    patch.object(backup, '_require_no_containers'), \
                    patch.object(backup, '_resolve_storage_compose', return_value=([], 'image')), \
                    patch.object(backup, '_existing_volumes', return_value=set()), \
                    patch.object(backup.shared_permissions, 'enabled', return_value=False):
                archive = backup.create_backup(root)

            with tarfile.open(archive, 'r:gz') as outer:
                with tarfile.open(fileobj=outer.extractfile('host/sidecars.tar'), mode='r:*') as inner:
                    names = sorted(inner.getnames())
            self.assertIn('anymd/.env', names)
            self.assertIn('custom/my-tool/compose.yaml', names)
            self.assertIn('custom/my-tool/.env', names)
            self.assertNotIn('anymd/compose.yaml', names)

            # Restore into a fresh checkout (including replacing an existing sidecars/custom/)
            if hasattr(tarfile, 'tar_filter'):
                dst = Path(folder) / 'dst'
                (dst / 'sidecars/anymd').mkdir(parents=True)
                (dst / 'sidecars/anymd/compose.yaml').write_text('tracked-fresh: true\n')
                (dst / 'sidecars/custom/stale').mkdir(parents=True)
                (dst / 'sidecars/custom/stale/old.txt').write_text('old\n')
                with tarfile.open(archive, 'r:gz') as outer:
                    backup._restore_sidecars_state(dst, outer.extractfile('host/sidecars.tar'))
                self.assertEqual((dst / 'sidecars/anymd/compose.yaml').read_text(), 'tracked-fresh: true\n')
                self.assertEqual((dst / 'sidecars/anymd/.env').read_text(), 'MCP_API_KEY=secret123\n')
                self.assertEqual(os.stat(dst / 'sidecars/anymd/.env').st_mode & 0o777, 0o600)
                self.assertEqual((dst / 'sidecars/custom/my-tool/compose.yaml').read_text(), 'services: {}\n')
                self.assertEqual((dst / 'sidecars/custom/my-tool/.env').read_text(), 'TOKEN=abc\n')
                self.assertFalse((dst / 'sidecars/custom/stale').exists())

            # Archive path overlap check rejects archives inside sidecars/custom/
            with self.assertRaisesRegex(ValueError, 'outside sidecars/custom/'):
                backup._resolve_backup_output(root, 'proj', str(root / 'sidecars/custom/out.tar.gz'))

            # Missing tar_filter refuses restore when only host/sidecars.tar is present
            with patch.object(backup, 'require_engine_executable'), \
                    patch.object(backup, 'tarfile', wraps=tarfile) as old_tarfile, \
                    patch.object(backup, '_run_archive_helper') as run:
                if hasattr(old_tarfile, 'tar_filter'):
                    del old_tarfile.tar_filter
                with self.assertRaisesRegex(RuntimeError, 'extraction filters'):
                    backup.restore_backup(root, str(archive), assume_yes=True)
                run.assert_not_called()

            # Reject tracked sidecar files, non-dir custom, and custom/ links escaping into sibling sidecars
            bad_manifest = {
                'format_version': backup.FORMAT_VERSION,
                'created_utc': '2026-12-12T00:00:00Z',
                'compose_project_name': 'private-hermes',
                'git_commit': 'deadbeef',
                'git_dirty': False,
                'workspace_acls': False,
                'items': {
                    **{name: False for name in backup.ALLOWED_OUTER_MEMBERS if name != 'manifest.json'},
                    'host/sidecars.tar': True,
                },
            }
            esc_sym = tarfile.TarInfo('custom/my-tool/link')
            esc_sym.type = tarfile.SYMTYPE
            esc_sym.linkname = '../../anymd/compose.yaml'
            esc_hl = tarfile.TarInfo('custom/my-tool/hl')
            esc_hl.type = tarfile.LNKTYPE
            esc_hl.linkname = 'anymd/.env'
            custom_file = tarfile.TarInfo('custom')
            for pattern, entries in [
                ('must be <sidecar>/.env or under custom/', [(tarfile.TarInfo('anymd/compose.yaml'), b'evil')]),
                ('must be <sidecar>/.env or under custom/', [(custom_file, b'not-a-dir')]),
                ('symlink escapes custom/', [(esc_sym, None)]),
                ('hardlink escapes custom/', [(tarfile.TarInfo('anymd/.env'), b'k=v'), (esc_hl, None)]),
            ]:
                bad = Path(folder) / f'bad_{abs(hash(pattern))}.tar.gz'
                _make_outer_archive(bad, {'host/sidecars.tar': _make_inner_tar(entries)}, manifest=bad_manifest)
                with self.assertRaisesRegex(ValueError, pattern):
                    backup.validate_archive(bad)

            # Reject symlinked sidecar .env and broken symlinked sidecars/
            sym_root = Path(folder) / 'sym'
            (sym_root / 'sidecars/anymd').mkdir(parents=True)
            (sym_root / 'sidecars/anymd/.env').symlink_to('/etc/passwd')
            with self.assertRaisesRegex(ValueError, 'not a symlink'):
                backup._tar_sidecars_state(sym_root, Path(folder) / 'out.tar')
            broken_root = Path(folder) / 'broken'
            broken_root.mkdir()
            (broken_root / 'sidecars').symlink_to('/nonexistent-target')
            with self.assertRaisesRegex(ValueError, 'not a symlink'):
                backup._tar_sidecars_state(broken_root, Path(folder) / 'out2.tar')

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
                    patch.object(backup, '_verify_restore_volumes', return_value=set()), \
                    patch.object(backup, '_resolve_storage_compose', return_value=(['docker', 'compose'], 'img')), \
                    patch.object(sys.stdin, 'isatty', return_value=False):
                with self.assertRaisesRegex(RuntimeError, 'Refusing non-interactive restore'):
                    backup.restore_backup(root, str(archive), assume_yes=False)

    def test_library_drop_is_excluded_from_backup_and_restore(self):
        self.assertIn('library-drop', backup.EXCLUDED_VOLUMES)
        self.assertIsNone(backup._volume_key_name('volumes/library-drop.tar'))
        self.assertFalse(backup._is_allowed_outer_member('volumes/library-drop.tar'))
        with tempfile.TemporaryDirectory() as folder:
            archive = Path(folder) / 'drop.tar.gz'
            _make_outer_archive(archive, {'volumes/library-drop.tar': _make_inner_tar([])})
            with self.assertRaisesRegex(ValueError, 'Unexpected archive member'):
                backup.validate_archive(archive)
        with patch.object(backup.subprocess, 'check_output', side_effect=['proj_library-drop\n', 'proj_library-drop\n']), \
                patch.object(backup, '_inspect_volumes', return_value={}) as mock_inspect:
            self.assertEqual(backup._existing_volumes('proj'), set())
            mock_inspect.assert_called_with([])


if __name__ == '__main__':
    unittest.main()
