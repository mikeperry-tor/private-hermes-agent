"""Storage initialization, legacy migration, and mount boundaries for persistent data."""
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'components/provisioning'))
from storage import (INTERNAL_VOLUMES, LAYOUT, MIGRATED_DIR, STAGING_NAME,
                     initialize, legacy_state_present, migrate_legacy_directory,
                     prepare, verify_filesystem)
sys.path.insert(0, str(ROOT / 'scripts'))
from deployment import compose_base  # noqa: E402
import onion_address  # noqa: E402


class PersistentStorageTests(unittest.TestCase):
    def test_failed_lock_probe_refuses_the_storage_filesystem(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch('storage.subprocess.run', return_value=subprocess.CompletedProcess([], 0)):
                with self.assertRaisesRegex(RuntimeError, 'does not enforce interprocess file locks'):
                    verify_filesystem(folder)

    def test_host_initialization_preserves_data_and_never_changes_file_ownership(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / 'data'
            initialize(root)
            self.assertEqual(set(LAYOUT), {'executor/home', 'executor/workspace'})
            for legacy in ('ssh', 'x402_treazury-auth', 'tor', 'tailscale'):
                self.assertFalse((root / legacy).exists())
            sentinel = root / 'executor/home/sentinel'
            sentinel.write_text('test-only private data')
            sentinel.chmod(0o600)
            before = sentinel.stat()
            with patch('storage.os.chown') as chown:
                initialize(root)
                chown.assert_not_called()
            self.assertEqual(sentinel.read_text(), 'test-only private data')
            self.assertEqual(sentinel.stat().st_uid, before.st_uid)
            self.assertEqual(sentinel.stat().st_mode, before.st_mode)
            self.assertEqual(root.stat().st_mode & 0o777, 0o700)

    def test_container_initialization_changes_only_declared_directory_metadata(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / 'data'
            initialize(root)
            private_file = root / 'executor/home/sentinel'
            private_file.write_text('test-only key')
            private_file.chmod(0o600)
            with patch('storage.os.chown') as chown:
                initialize(root, ownership=True)
            allowed = {root / relative for relative in LAYOUT}
            self.assertTrue(all(call.args[0] in allowed for call in chown.call_args_list))
            self.assertEqual(private_file.stat().st_mode & 0o777, 0o600)
            self.assertEqual(private_file.read_text(), 'test-only key')
            for relative, (_, _, mode) in LAYOUT.items():
                self.assertEqual((root / relative).stat().st_mode & 0o777, mode)

    def test_symlinked_root_or_component_parent_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            parent = Path(folder)
            outside = parent / 'outside'
            outside.mkdir()
            root = parent / 'data'
            root.symlink_to(outside, target_is_directory=True)
            with self.assertRaises(ValueError):
                initialize(root)
            root.unlink()
            root.mkdir()
            (root / 'executor').symlink_to(outside, target_is_directory=True)
            with self.assertRaises(ValueError):
                initialize(root)
            self.assertFalse((outside / 'home').exists())
            (root / 'executor').unlink()
            (root / 'ssh').symlink_to(outside, target_is_directory=True)
            with self.assertRaises(ValueError):
                legacy_state_present(root, 'ssh/agent')
            volume = parent / 'vol'
            volume.mkdir()
            with self.assertRaises(ValueError):
                migrate_legacy_directory(root, volume, 'ssh/agent')

    def test_legacy_state_present_handles_missing_empty_populated_and_permission_error(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / 'data'
            self.assertFalse(legacy_state_present(root, 'tor'))
            (root / 'tor').mkdir(parents=True)
            self.assertFalse(legacy_state_present(root, 'tor'))
            (root / 'tor/state').write_text('guard')
            self.assertTrue(legacy_state_present(root, 'tor'))
            with patch('storage.os.listdir', side_effect=PermissionError('denied')):
                self.assertTrue(legacy_state_present(root, 'tor'))
            with patch('storage._inspect_legacy_path', side_effect=PermissionError('denied')):
                self.assertTrue(legacy_state_present(root, 'ssh/agent'))

    def test_empty_legacy_directories_are_removed_on_migration(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            data_root = base / 'data'
            volumes = base / 'volumes'
            for relative in ('ssh/agent', 'ssh/executor', 'tor', 'tailscale'):
                (data_root / relative).mkdir(parents=True)
                (volumes / relative).mkdir(parents=True)
                self.assertFalse(migrate_legacy_directory(data_root, volumes / relative, relative))
            self.assertFalse((data_root / 'ssh').exists())
            self.assertFalse((data_root / 'tor').exists())
            self.assertFalse((data_root / 'tailscale').exists())
            self.assertFalse((data_root / MIGRATED_DIR).exists())

    def test_legacy_migration_copies_archives_retries_and_preserves_conflicts(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            data_root = base / 'data'
            volumes = base / 'volumes'
            for relative in ('ssh/agent', 'ssh/executor', 'tor'):
                (data_root / relative).mkdir(parents=True)
                (volumes / relative).mkdir(parents=True)
            (data_root / 'ssh/agent/id_ed25519').write_text('agent-key')
            (data_root / 'ssh/agent/id_ed25519').chmod(0o600)
            (data_root / 'ssh/executor/ssh_host_ed25519_key').write_text('host-key')
            (data_root / 'tor/onion-service').mkdir(mode=0o700)
            (data_root / 'tor/onion-service/hostname').write_text('example.onion\n')
            (data_root / 'tor/link').symlink_to('onion-service/hostname')

            with patch('storage.os.chown'), patch('storage.os.lchown'):
                self.assertTrue(migrate_legacy_directory(data_root, volumes / 'ssh/agent', 'ssh/agent'))
                self.assertTrue(migrate_legacy_directory(data_root, volumes / 'ssh/executor', 'ssh/executor'))
                self.assertTrue(migrate_legacy_directory(data_root, volumes / 'tor', 'tor'))

            self.assertEqual((volumes / 'ssh/agent/id_ed25519').read_text(), 'agent-key')
            self.assertEqual(stat.S_IMODE((volumes / 'ssh/agent/id_ed25519').stat().st_mode), 0o600)
            self.assertEqual((volumes / 'ssh/executor/ssh_host_ed25519_key').read_text(), 'host-key')
            self.assertEqual((volumes / 'tor/onion-service/hostname').read_text(), 'example.onion\n')
            self.assertEqual(os.readlink(volumes / 'tor/link'), 'onion-service/hostname')
            self.assertFalse((data_root / 'ssh').exists())
            self.assertTrue((data_root / MIGRATED_DIR / 'ssh-agent/id_ed25519').is_file())
            self.assertTrue((data_root / MIGRATED_DIR / 'ssh-executor/ssh_host_ed25519_key').is_file())
            self.assertTrue((data_root / MIGRATED_DIR / 'tor/onion-service/hostname').is_file())

            # Interrupted migration (both copy-stage and mid-move with partial files) clears and retries.
            auth_legacy = data_root / 'x402_treazury-auth'
            auth_vol = volumes / 'x402_treazury-auth'
            auth_legacy.mkdir()
            auth_vol.mkdir()
            (auth_legacy / 'token').write_text('secret-token\n')
            (auth_vol / STAGING_NAME).mkdir()
            (auth_vol / STAGING_NAME / 'partial').write_text('incomplete')
            (auth_vol / 'token').write_text('secret-token\n')
            (auth_legacy / 'second').write_text('remaining')
            with patch('storage.os.unlink', side_effect=InterruptedError):
                with self.assertRaises(InterruptedError):
                    migrate_legacy_directory(data_root, auth_vol, 'x402_treazury-auth')
            self.assertTrue((auth_vol / STAGING_NAME).is_dir())
            with patch('storage.os.chown'), patch('storage.os.lchown'):
                self.assertTrue(migrate_legacy_directory(data_root, auth_vol, 'x402_treazury-auth'))
            self.assertEqual((auth_vol / 'second').read_text(), 'remaining')
            self.assertEqual((auth_vol / 'token').read_text(), 'secret-token\n')
            self.assertFalse((auth_vol / STAGING_NAME).exists())
            self.assertFalse(auth_legacy.exists())

            # Non-empty volume without staging preserves existing volume and leaves legacy untouched.
            ts_legacy = data_root / 'tailscale'
            ts_vol = volumes / 'tailscale'
            ts_legacy.mkdir()
            ts_vol.mkdir()
            (ts_legacy / 'tailscaled.state').write_text('old-state')
            (ts_vol / 'tailscaled.state').write_text('current-state')
            for retry in (False, True):
                if retry:
                    (ts_vol / STAGING_NAME).mkdir()
                with self.assertRaisesRegex(RuntimeError, 'Conflicting data'):
                    migrate_legacy_directory(data_root, ts_vol, 'tailscale')
            self.assertEqual((ts_vol / 'tailscaled.state').read_text(), 'current-state')
            self.assertEqual((ts_legacy / 'tailscaled.state').read_text(), 'old-state')

    def test_retry_across_legacy_archive_rename(self):
        for after in (False, True):
            with self.subTest(after=after), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                legacy = root / 'tor'
                volume = root / 'volume'
                volume.mkdir()
                (legacy / 'onion').mkdir(parents=True)
                (legacy / 'onion/key').write_bytes(b'identity')
                rename = os.replace

                def interrupt(src, dst):
                    if src == legacy:
                        if after:
                            rename(src, dst)
                        raise InterruptedError()
                    rename(src, dst)

                with patch('storage.os.replace', side_effect=interrupt), patch('storage.os.chown'):
                    with self.assertRaises(InterruptedError):
                        migrate_legacy_directory(root, volume, 'tor')
                migrate_legacy_directory(root, volume, 'tor')
                self.assertFalse(legacy.exists())
                self.assertFalse((volume / STAGING_NAME).exists())
                for path in (volume, root / MIGRATED_DIR / 'tor'):
                    self.assertEqual((path / 'onion/key').read_bytes(), b'identity')


    def test_onion_address_refuses_unmigrated_legacy_tor_directory(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'data/tor').mkdir(parents=True)
            (root / 'data/tor/state').write_text('legacy')
            with patch.object(onion_address, 'ROOT', root):
                with self.assertRaisesRegex(RuntimeError, 'Run make up first to migrate'):
                    onion_address.inspect_address()
                with self.assertRaisesRegex(RuntimeError, 'Run make up first to migrate'):
                    onion_address.ensure_address()

    def test_init_config_wallet_only_does_not_create_executor_directories(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location('init_config', ROOT / 'scripts/init-config.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / '.env.example').write_text((ROOT / '.env.example').read_text())
            (root / 'components/network').mkdir(parents=True)
            (root / 'components/network/mcp-allowlist.json').write_text('[]\n')
            module.initialize(root, wallet_only=True)
            self.assertFalse((root / 'data').exists())
            self.assertTrue((root / 'config/x402_treazury').is_dir())

    def test_persistent_mounts_preserve_wallet_and_executor_separation(self):
        env = {k: v for k, v in os.environ.items() if k not in ('COMPOSE_PROJECT_NAME', 'NETWORK_PREFIX')}
        result = subprocess.run([*compose_base(), '--env-file', '/dev/null', '-f', 'compose.yaml', '-f', 'compose.funnel.yaml',
                                 '--profile', '*', 'config', '--format', 'json'],
                                cwd=ROOT, env=env, text=True, capture_output=True, check=True)
        config = json.loads(result.stdout)
        for name, uid, volume in (('hermes-config', '10000:10000', 'hermes-data'),
                                  ('x402_treazury-inspect', '10003:10003', 'x402_treazury-data')):
            job = config['services'][name]
            self.assertEqual(job['network_mode'], 'none')
            self.assertEqual(job['user'], uid)
            self.assertEqual(job['cap_drop'], ['ALL'])
            self.assertEqual([(m['type'], m['source']) for m in job['volumes']], [('volume', volume)])
            self.assertFalse(job.get('depends_on'))
        self.assertEqual(
            set(config['volumes']),
            {'tor-x402_treazury', 'hermes-data', 'x402_treazury-data',
             'ssh-agent', 'ssh-executor', 'x402_treazury-auth', 'teep-auth',
             'library-drop', 'tor-data', 'tailscale-data'},
        )
        # Verify least-privilege volume mounts on mcp-config, hermes, executor, tor, onion-*, tailscale.
        mcp_volumes = {m['source'] for m in config['services']['mcp-config']['volumes'] if m['type'] == 'volume'}
        self.assertEqual(mcp_volumes, {'hermes-data', 'x402_treazury-auth'})
        self.assertEqual(
            {m['source'] for m in config['services']['onion-inspect']['volumes'] if m['type'] == 'volume'},
            {'tor-data'},
        )
        self.assertEqual(
            {m['source'] for m in config['services']['onion-init']['volumes'] if m['type'] == 'volume'},
            {'tor-data'},
        )
        self.assertEqual(
            {(m['source'], bool(m.get('read_only'))) for m in config['services']['hermes']['volumes'] if m['type'] == 'volume'},
            {('hermes-data', False), ('ssh-agent', True)},
        )
        self.assertEqual(
            {(m['source'], bool(m.get('read_only'))) for m in config['services']['executor']['volumes'] if m['type'] == 'volume'},
            {('ssh-executor', True), ('library-drop', False)},
        )
        self.assertEqual(
            {(m['source'], bool(m.get('read_only'))) for m in config['services']['x402_treazury']['volumes'] if m['type'] == 'volume'},
            {('tor-x402_treazury', True), ('x402_treazury-auth', True), ('x402_treazury-data', False)},
        )
        self.assertEqual(
            {(m['source'], bool(m.get('read_only'))) for m in config['services']['teep']['volumes'] if m['type'] == 'volume'},
            {('teep-auth', True)},
        )
        setup_volumes = {m['source'] for m in config['services']['setup']['volumes'] if m['type'] == 'volume'}
        setup_storage_volumes = {m['source'] for m in config['services']['setup-storage']['volumes'] if m['type'] == 'volume'}
        self.assertIn('library-drop', setup_volumes)
        self.assertNotIn('teep-auth', setup_storage_volumes)
        self.assertNotIn('library-drop', setup_storage_volumes)
        self.assertEqual(
            {m['source'] for m in config['services']['tailscale']['volumes'] if m['type'] == 'volume'},
            {'tailscale-data'},
        )

        wallet_readers = set()
        config_readers = set()
        root = ROOT / 'data'
        for name, service in config['services'].items():
            for mount in service.get('volumes', []):
                if mount['type'] == 'volume' and mount['source'] == 'x402_treazury-data':
                    wallet_readers.add(name)
                if mount['type'] != 'bind':
                    continue
                source = Path(mount['source'])
                if source == ROOT / 'config/x402_treazury':
                    config_readers.add(name)
                    self.assertEqual(mount['target'], '/opt/x402/examples/deployments')
                    self.assertTrue(mount['read_only'])
                    self.assertFalse(mount['bind']['create_host_path'])
                if source == root:
                    self.assertIn(name, ('setup', 'setup-storage'))
                    self.assertEqual(service['network_mode'], 'none')
                elif source.is_relative_to(root):
                    self.assertFalse(mount['bind']['create_host_path'])
                    self.assertEqual(name, 'executor')
                    self.assertIn(source.relative_to(root).as_posix(),
                                  ('executor/home', 'executor/workspace'))
        self.assertEqual(config_readers, {'x402_treazury', 'x402_treazury-setup', 'x402_treazury-admin'})
        self.assertEqual(wallet_readers, {'setup', 'setup-storage', 'x402_treazury', 'x402_treazury-setup', 'x402_treazury-admin', 'x402_treazury-inspect'})
        self.assertEqual(set(INTERNAL_VOLUMES), {'ssh/agent', 'ssh/executor', 'x402_treazury-auth', 'tor', 'tailscale'})

    def test_prepare_initializes_library_drop_only_when_requested(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            data_root = base / 'data'
            hermes = base / 'hermes'
            wallet = base / 'wallet'
            internal = base / 'internal'
            for path in (hermes, wallet):
                path.mkdir()
            for rel in INTERNAL_VOLUMES:
                (internal / rel).mkdir(parents=True)
            initialize(data_root)
            # Storage-only preparation does not require or touch library-drop.
            with patch('storage.os.chown'), patch('storage.verify_filesystem'):
                prepare(data_root, hermes, wallet, internal, include_library_drop=False)
            self.assertFalse((internal / 'library-drop').exists())

            # Full setup init prepares library-drop with 10000:10000 and 0700 without legacy migration.
            drop = internal / 'library-drop'
            drop.mkdir(mode=0o755)
            legacy_decoy = data_root / 'library-drop'
            legacy_decoy.mkdir()
            (legacy_decoy / 'keep').write_text('untouched')
            chown_calls = []
            with patch('storage.os.chown', side_effect=lambda *args, **kw: chown_calls.append(args)), \
                    patch('storage.verify_filesystem'):
                prepare(data_root, hermes, wallet, internal, include_library_drop=True)
            self.assertIn((drop, 10000, 10000), chown_calls)
            self.assertEqual(stat.S_IMODE(drop.stat().st_mode), 0o700)
            self.assertEqual((legacy_decoy / 'keep').read_text(), 'untouched')
            self.assertFalse((drop / 'keep').exists())


if __name__ == '__main__':
    unittest.main()
