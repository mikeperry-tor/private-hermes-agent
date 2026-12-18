"""Unit tests for Teep local API key generation, validation, and provisioning."""
import importlib.util
import io
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import tomllib
import types
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'components/provisioning'))
sys.path.insert(0, str(ROOT / 'components/webapp'))
sys.path.insert(0, str(ROOT / 'scripts'))
from auth import hash_password
import stack
import teep_auth


def _fake_yaml_load(data):
    return json.loads(data.decode() if isinstance(data, bytes) else data)


def _fake_yaml_dump(obj, stream=None, **_kwargs):
    text = json.dumps(obj, indent=2)
    if stream is not None:
        stream.write(text)
        return None
    return text


_bootstrap_spec = importlib.util.spec_from_file_location('bootstrap_teep', ROOT / 'components/provisioning/bootstrap.py')
bootstrap = importlib.util.module_from_spec(_bootstrap_spec)
with patch.dict(sys.modules, {'hermes_yaml': types.SimpleNamespace(
        safe_load=_fake_yaml_load, safe_dump=_fake_yaml_dump, YAMLError=ValueError)}):
    _bootstrap_spec.loader.exec_module(bootstrap)


class TeepAuthTests(unittest.TestCase):
    def test_validate_api_key_matches_teep_ascii_contract(self):
        self.assertEqual(teep_auth.validate_api_key('abc123_-!"\\~'), 'abc123_-!"\\~')
        for bad in ('', 'has space', 'has\ttab', 'has\nnewline', 'non-ascii-\u00e9', '\x1fctrl', '\x7fdel'):
            with self.assertRaises(ValueError):
                teep_auth.validate_api_key(bad)

    def test_initialize_api_key_creates_preserves_and_rejects_invalid(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.assertTrue(teep_auth.initialize_api_key(root))
            key_path = root / 'config/teep/api_key'
            self.assertEqual(stat.S_IMODE(os.lstat(key_path).st_mode), 0o600)
            first = teep_auth.read_api_key(key_path)
            self.assertGreaterEqual(len(first), 32)
            self.assertRegex(first, r'^[A-Za-z0-9_-]+$')

            # Second call preserves existing key.
            self.assertFalse(teep_auth.initialize_api_key(root))
            self.assertEqual(teep_auth.read_api_key(key_path), first)

            # Custom key with CRLF and TOML special chars is accepted.
            custom = 'my-"custom"\\key!${HOME}'
            key_path.write_text(custom + '\r\n', encoding='utf-8')
            self.assertFalse(teep_auth.initialize_api_key(root))
            self.assertEqual(teep_auth.read_api_key(key_path), custom)

            # Empty or whitespace-containing key fails closed.
            key_path.write_text('\n', encoding='utf-8')
            with self.assertRaises(ValueError):
                teep_auth.initialize_api_key(root)

            # Symlink fails closed.
            target = root / 'real-key'
            target.write_text('valid-key\n', encoding='utf-8')
            key_path.unlink()
            key_path.symlink_to(target)
            with self.assertRaises(ValueError):
                teep_auth.read_api_key(key_path)

    def test_host_repairs_key_permissions_once_without_disclosing_or_rotating_it(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / 'config/teep/api_key'
            path.parent.mkdir(parents=True)
            content = b'custom-test-credential\r\n'
            path.write_bytes(content)
            for mode in (0o644, 0o660, 0o400):
                path.chmod(mode)
                with self.subTest(mode=mode), patch.object(sys, 'stderr', io.StringIO()) as notices:
                    self.assertFalse(teep_auth.initialize_api_key(root))
                    self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
                    self.assertEqual(path.read_bytes(), content)
                    self.assertIn('0600', notices.getvalue())
                    self.assertIn('config/teep/api_key', notices.getvalue())
                    self.assertNotIn('custom-test-credential', notices.getvalue())
                    previous = notices.getvalue()
                    self.assertFalse(teep_auth.initialize_api_key(root))
                    self.assertEqual(notices.getvalue(), previous)

    def test_permission_repair_does_not_chmod_another_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / 'config/teep/api_key'
            path.parent.mkdir(parents=True)
            other = root / 'other'
            other.write_text('unrelated')
            other.chmod(0o644)
            for link in (os.link, os.symlink):
                with self.subTest(link=link):
                    path.unlink(missing_ok=True)
                    link(other, path)
                    with self.assertRaises(ValueError):
                        teep_auth.initialize_api_key(root)
                    self.assertEqual(stat.S_IMODE(other.stat().st_mode), 0o644)

    def test_allowed_hosts_and_port_validation(self):
        self.assertEqual(
            teep_auth.allowed_hosts('10.203', '8337'),
            ['10.203.83.3:8337', '127.0.0.1:8337', 'localhost:8337', 'host.docker.internal:8337'],
        )
        self.assertEqual(
            teep_auth.allowed_hosts('10.205', '18337'),
            [
                '10.205.83.3:8337',
                '127.0.0.1:8337',
                '127.0.0.1:18337',
                'localhost:18337',
                'host.docker.internal:18337',
            ],
        )
        self.assertEqual(
            teep_auth.allowed_hosts('10.203', '80'),
            [
                '10.203.83.3:8337',
                '127.0.0.1:8337',
                '127.0.0.1:80',
                '127.0.0.1',
                'localhost:80',
                'localhost',
                'host.docker.internal:80',
                'host.docker.internal',
            ],
        )
        for bad in ('', '0', '08337', '65536', '-1', 'abc', '8337 '):
            with self.assertRaises(ValueError):
                teep_auth.validate_host_port(bad)

    def test_render_teep_config_produces_valid_toml_with_special_chars(self):
        key = 'quote"and\\backslash!'
        hosts = teep_auth.allowed_hosts('10.203', '8337')
        rendered = teep_auth.render_teep_config(key, hosts)
        parsed = tomllib.loads(rendered)
        self.assertEqual(parsed, {'api_key': key, 'allowed_hosts': hosts})

    def test_bootstrap_writes_teep_toml_syncs_managed_key_and_skips_when_disabled(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            data_root = root / 'data'
            (data_root / 'ssh/agent').mkdir(parents=True)
            (data_root / 'ssh/executor').mkdir(parents=True)
            home = root / 'home'
            home.mkdir()
            auth_path = root / 'auth.json'
            auth_path.write_text(json.dumps({
                'password_hash': hash_password('test-pass-1234'),
                'secret': 'a' * 64,
            }))
            teep_key_path = root / 'api_key'
            teep_key_path.write_text('first-teep-key\n', encoding='utf-8')
            teep_key_path.chmod(0o600)
            defaults = root / 'config.example.json'
            defaults.write_text(json.dumps({
                'providers': {'teep': {
                    'name': 'Teep',
                    'base_url': 'http://10.203.83.3:8337/v1',
                    'api_key': 'unused',
                    'models': {},
                }},
                'terminal': {'backend': 'ssh', 'ssh_host': '10.203.82.3', 'ssh_port': 2222},
            }))

            def fake_key(path):
                if not path.exists():
                    path.write_bytes(b'fake-private-key')
                path.with_name(path.name + '.pub').write_bytes(b'ssh-ed25519 AAAATESTKEY test@host\n')

            with patch.object(bootstrap, 'key', side_effect=fake_key), \
                    patch.object(bootstrap.os, 'chown'), \
                    patch.object(os, 'chown'), \
                    patch.object(sys, 'stdout', io.StringIO()) as output, \
                    patch.object(os, 'fchown'):
                with patch.dict(os.environ, {
                    'NETWORK_PREFIX': '10.205',
                    'TEEP_ENABLED': 'true',
                    'TEEP_HOST_PORT': '18337',
                    'TEEP_INSTALL_MODEL': '',
                }):
                    bootstrap.initialize(data_root, home, defaults, auth_path, 'admin', teep_key_path=teep_key_path)

                toml_path = data_root / 'teep-auth/teep.toml'
                self.assertEqual(stat.S_IMODE(os.lstat(toml_path).st_mode), 0o600)
                parsed = tomllib.loads(toml_path.read_text(encoding='utf-8'))
                self.assertEqual(parsed['api_key'], 'first-teep-key')
                self.assertIn('10.205.83.3:8337', parsed['allowed_hosts'])
                self.assertIn('127.0.0.1:18337', parsed['allowed_hosts'])
                self.assertIn('localhost:18337', parsed['allowed_hosts'])
                self.assertIn('host.docker.internal:18337', parsed['allowed_hosts'])
                self.assertIn('first-teep-key', (home / 'config.yaml').read_text(encoding='utf-8'))
                self.assertNotIn('/new', output.getvalue())

                # A profile copied before local authentication still has a placeholder.
                config = home / 'config.yaml'
                prior = config.read_text().replace('first-teep-key', 'unused')
                config.write_text(prior)
                with patch.dict(os.environ, NETWORK_PREFIX='10.205', TEEP_ENABLED='true', TEEP_HOST_PORT='18337'):
                    bootstrap.initialize(data_root, home, defaults, auth_path, 'admin', teep_key_path)
                    self.assertIn('/new', output.getvalue())
                    self.assertNotIn('named profile', output.getvalue().lower())
                    self.assertNotIn('first-teep-key', output.getvalue())
                    output.truncate(0)
                    output.seek(0)
                    bootstrap.initialize(data_root, home, defaults, auth_path, 'admin', teep_key_path)
                    self.assertNotIn('/new', output.getvalue())

                # Rotating config/teep/api_key updates both teep.toml and managed Hermes config.yaml.
                named = home / 'profiles/private-name/config.yaml'
                named.parent.mkdir(parents=True)
                named.write_text(prior)
                teep_key_path.write_text('rotated-teep-key\n', encoding='utf-8')
                with patch.dict(os.environ, {
                    'NETWORK_PREFIX': '10.205',
                    'TEEP_ENABLED': 'true',
                    'TEEP_HOST_PORT': '18337',
                    'TEEP_INSTALL_MODEL': '',
                }):
                    bootstrap.initialize(data_root, home, defaults, auth_path, 'admin', teep_key_path=teep_key_path)
                self.assertEqual(tomllib.loads(toml_path.read_text(encoding='utf-8'))['api_key'], 'rotated-teep-key')
                self.assertIn('rotated-teep-key', (home / 'config.yaml').read_text(encoding='utf-8'))
                self.assertIn('named profile', output.getvalue().lower())
                self.assertNotIn('private-name', output.getvalue())
                self.assertNotIn('rotated-teep-key', output.getvalue())
                self.assertEqual(named.read_text(), prior)

                # When TEEP_ENABLED=false, invalid TEEP_HOST_PORT and missing key file do not block setup.
                teep_key_path.unlink()
                output.truncate(0)
                output.seek(0)
                with patch.dict(os.environ, {
                    'NETWORK_PREFIX': '10.205',
                    'TEEP_ENABLED': 'false',
                    'TEEP_HOST_PORT': '0',
                    'TEEP_INSTALL_MODEL': '',
                }):
                    bootstrap.initialize(data_root, home, defaults, auth_path, 'admin', teep_key_path=teep_key_path)
                self.assertNotIn('/new', output.getvalue())

    def test_require_inference_key_ignores_teep_api_key(self):
        payload = json.dumps({'services': {'teep': {'environment': {
            'TEEP_API_KEY': 'local-key-not-a-provider-key',
            'NEARAI_API_KEY': '',
            'VENICE_API_KEY': '',
        }}}})
        with patch.object(stack, 'capture', return_value=payload):
            with self.assertRaisesRegex(RuntimeError, 'Set at least one inference provider API key'):
                stack.require_inference_key(['docker', 'compose'])


if __name__ == '__main__':
    unittest.main()
