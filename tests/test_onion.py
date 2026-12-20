"""Identity-preserving refusal and exact ingress configuration contracts."""
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'components/network'))
sys.path.insert(0, str(ROOT / 'scripts'))
import deployment
import onion
import onion_address
from test_webapp import values
from settings import Settings, proxy_config


class OnionTests(unittest.TestCase):
    def test_four_feature_combinations_keep_fixed_network_membership_on_both_engines(self):
        import os
        from test_engine import model
        for selected in ('docker', 'podman'):
            for onion_enabled in ('false', 'true'):
                for funnel_enabled in ('false', 'true'):
                    with self.subTest(engine=selected, onion=onion_enabled, funnel=funnel_enabled), patch.dict(
                            os.environ, TOR_ONION_ENABLED=onion_enabled,
                            TAILSCALE_FUNNEL_ENABLED=funnel_enabled, TAILSCALE_FUNNEL_HOST='test.example.ts.net',
                            COMPOSE_PROJECT_NAME='', NETWORK_PREFIX=''):
                        files = ['compose.yaml']
                        if funnel_enabled == 'true':
                            files.append('compose.funnel.yaml')
                        if selected == 'podman':
                            files.append('compose.podman.yaml')
                            if funnel_enabled == 'true':
                                files.append('compose.podman.funnel.yaml')
                        config = model(*files)
                        services = config['services']
                        self.assertEqual(services['tor']['networks']['onion-ingress']['ipv4_address'], '10.203.86.2')
                        self.assertEqual(services['webapp-proxy']['networks']['onion-ingress']['ipv4_address'], '10.203.86.3')
                        self.assertEqual(services['tor']['environment']['TOR_ONION_ENABLED'], onion_enabled)
                        self.assertEqual(services['webapp-proxy']['environment']['TOR_ONION_ENABLED'], onion_enabled)
                        self.assertNotIn('onion-ingress', services['agent-net']['networks'])
                        self.assertNotIn('onion-ingress', services['executor-net']['networks'])
                        self.assertNotIn('onion-ingress', services['sidecar-egress-net']['networks'])
                        for service in ('onion-init', 'onion-inspect'):
                            self.assertEqual(services[service]['network_mode'], 'none')
                            self.assertFalse(services[service].get('depends_on'))

    def test_hostname_rejects_injected_or_noncanonical_authorities(self):
        good = 'a' * 56 + '.onion'
        self.assertEqual(onion.hostname(good + '\n'), good)
        for value in (good + '\n\n', good + ':80', good.upper(), 'a.onion',
                      good + '\nfrontend evil', good + ' other.onion'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                onion.hostname(value)

    def test_native_replacement_of_corrupt_or_missing_secret_is_prevented(self):
        for value in (None, b'', b'invalid', b'x' * 96):
            with self.subTest(value=value), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                folder = root / 'onion-service'
                folder.mkdir()
                (folder / 'hostname').write_text('a' * 56 + '.onion\n')
                if value is not None:
                    (folder / 'hs_ed25519_secret_key').write_bytes(value)
                with patch.object(onion.subprocess, 'Popen') as start:
                    with self.assertRaises(ValueError):
                        onion.initialize(root)
                    start.assert_not_called()
                self.assertEqual(onion.read_address(root), 'a' * 56 + '.onion')
                if value is not None:
                    self.assertEqual((folder / 'hs_ed25519_secret_key').read_bytes(), value)

    def test_fixed_onion_frontend_keeps_each_ingress_authority_and_scheme(self):
        host = 'a' * 56 + '.onion'
        for funnel in ('false', 'true'):
            selected = Settings.read(values(onion_enabled='true', funnel_enabled=funnel,
                                            funnel_host='test.example.ts.net'))
            text = proxy_config(selected, onion_host=host)
            onion_front = text.split('frontend onion\n')[1]
            self.assertIn('bind 10.203.86.3:8080', onion_front)
            self.assertIn('src 10.203.86.2', onion_front)
            self.assertIn(host + ':80 ' + host, onion_front)
            self.assertIn('X-Forwarded-Proto http', onion_front)
            self.assertNotIn('test.example.ts.net', onion_front)
            self.assertEqual('X-Forwarded-Proto https' in text, funnel == 'true')
        with self.assertRaises(ValueError):
            Settings.read(values(onion_enabled='true', webapp_port='8080'))
        with self.assertRaises(ValueError):
            Settings.read(values(onion_enabled='bad'))
        with self.assertRaises(ValueError):
            proxy_config(selected, onion_host=host + '\nfrontend evil')

    def test_ensure_address_builds_missing_tor_image_only_when_requested(self):
        host = 'a' * 56 + '.onion'
        compose_cmd = ['env', 'TOR_ONION_ENABLED=false', 'docker', 'compose', '-f', 'compose.yaml']
        config_json = json.dumps({'services': {'tor': {'image': 'custom-proj-network:local'}}})

        with tempfile.TemporaryDirectory() as folder, patch.object(onion_address, 'ROOT', Path(folder)):
            # build_missing=True with absent image builds tor before inspecting.
            with patch.object(onion_address, 'require_engine_executable'), \
                    patch.object(onion_address, 'maintenance_compose', return_value=compose_cmd) as mc, \
                    patch.object(onion_address.subprocess, 'check_output', return_value=config_json) as check_out, \
                    patch.object(onion_address, 'engine_image_available', return_value=False) as available, \
                    patch.object(onion_address.subprocess, 'run') as run_cmd, \
                    patch.object(onion_address, 'inspect_address', return_value=host):
                self.assertEqual(onion_address.ensure_address(build_missing=True), host)
            mc.assert_called_once_with(validate_project=True)
            check_out.assert_called_once()
            available.assert_called_once_with('custom-proj-network:local')
            run_cmd.assert_called_once_with([*compose_cmd, 'build', 'tor'], cwd=onion_address.ROOT, check=True)

            # build_missing=True with present image skips build.
            with patch.object(onion_address, 'require_engine_executable'), \
                    patch.object(onion_address, 'maintenance_compose', return_value=compose_cmd), \
                    patch.object(onion_address.subprocess, 'check_output', return_value=config_json), \
                    patch.object(onion_address, 'engine_image_available', return_value=True), \
                    patch.object(onion_address.subprocess, 'run') as run_cmd, \
                    patch.object(onion_address, 'inspect_address', return_value=host):
                self.assertEqual(onion_address.ensure_address(build_missing=True), host)
            run_cmd.assert_not_called()

            # build_missing=False (make onion-address) never resolves or builds.
            with patch.object(onion_address, '_ensure_network_image') as ensure_img, \
                    patch.object(onion_address, 'inspect_address', return_value=host):
                self.assertEqual(onion_address.ensure_address(build_missing=False), host)
            ensure_img.assert_not_called()

            # Build failure surfaces a concise RuntimeError without raw traceback.
            with patch.object(onion_address, 'require_engine_executable'), \
                    patch.object(onion_address, 'maintenance_compose', return_value=compose_cmd), \
                    patch.object(onion_address.subprocess, 'check_output', return_value=config_json), \
                    patch.object(onion_address, 'engine_image_available', return_value=False), \
                    patch.object(onion_address.subprocess, 'run',
                                 side_effect=subprocess.CalledProcessError(1, ['docker', 'compose', 'build', 'tor'])):
                with self.assertRaisesRegex(RuntimeError, r'Failed to build local tor image \(custom-proj-network:local\)'):
                    onion_address.ensure_address(build_missing=True)

    def test_init_config_initializes_onion_when_enabled_and_skips_otherwise(self):
        spec = importlib.util.spec_from_file_location('init_config_onion_test', ROOT / 'scripts/init-config.py')
        init_config = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(init_config)
        host = 'b' * 56 + '.onion'
        enabled_cfg = Settings.read(values(onion_enabled='true', teep_enabled='false'))
        disabled_cfg = Settings.read(values(onion_enabled='false', teep_enabled='false'))

        with tempfile.TemporaryDirectory() as folder:
            tmp_root = Path(folder)
            # Enabled: calls ensure_address(build_missing=True, hold_lock=False), passes onion_host to render.
            stdout = io.StringIO()
            with patch.object(sys, 'argv', ['init-config.py']), \
                    patch.object(init_config, 'initialize'), \
                    patch.object(deployment, 'settings', return_value=(enabled_cfg, [])), \
                    patch.object(onion_address, 'ensure_address', return_value=host) as ensure_mock, \
                    patch.object(deployment, 'render') as render_mock, \
                    patch.object(sys, 'stdout', stdout):
                init_config.main(root=tmp_root)
            ensure_mock.assert_called_once_with(build_missing=True, hold_lock=False)
            render_mock.assert_called_once_with(enabled_cfg, onion_host=host)
            self.assertIn(f'Onion address: http://{host}\n', stdout.getvalue())

            # First-time onion creation inside init_config.main must not deadlock on operation_lock.
            stdout = io.StringIO()
            with patch.object(sys, 'argv', ['init-config.py']), \
                    patch.object(init_config, 'initialize'), \
                    patch.object(deployment, 'settings', return_value=(enabled_cfg, [])), \
                    patch.object(onion_address, 'ROOT', tmp_root), \
                    patch.object(onion_address, '_require_migrated_tor'), \
                    patch.object(onion_address, '_ensure_network_image'), \
                    patch.object(onion_address, 'inspect_address', return_value=None), \
                    patch.object(onion_address, 'maintenance', side_effect=[
                        subprocess.CompletedProcess([], 0, stdout='', stderr=''),
                        subprocess.CompletedProcess([], 0, stdout=host + '\n', stderr=''),
                    ]), \
                    patch.object(deployment, 'render') as render_mock, \
                    patch.object(sys, 'stdout', stdout):
                init_config.main(root=tmp_root)
            render_mock.assert_called_once_with(enabled_cfg, onion_host=host)

            # Disabled: does not call ensure_address, passes onion_host=None.
            stdout = io.StringIO()
            with patch.object(sys, 'argv', ['init-config.py']), \
                    patch.object(init_config, 'initialize'), \
                    patch.object(deployment, 'settings', return_value=(disabled_cfg, [])), \
                    patch.object(onion_address, 'ensure_address') as ensure_mock, \
                    patch.object(deployment, 'render') as render_mock, \
                    patch.object(sys, 'stdout', stdout):
                init_config.main(root=tmp_root)
            ensure_mock.assert_not_called()
            render_mock.assert_called_once_with(disabled_cfg, onion_host=None)
            self.assertNotIn('Onion address:', stdout.getvalue())

            # --host-only and --wallet skip settings, onion setup, and render.
            for flag in ('--host-only', '--wallet'):
                with self.subTest(flag=flag), \
                        patch.object(sys, 'argv', ['init-config.py', flag]), \
                        patch.object(init_config, 'initialize'), \
                        patch.object(deployment, 'settings') as settings_mock, \
                        patch.object(onion_address, 'ensure_address') as ensure_mock, \
                        patch.object(deployment, 'render') as render_mock, \
                        patch.object(sys, 'stdout', io.StringIO()):
                    init_config.main(root=tmp_root)
                settings_mock.assert_not_called()
                ensure_mock.assert_not_called()
                render_mock.assert_not_called()

    def test_render_uses_supplied_onion_host_or_reads_saved_address(self):
        host = 'c' * 56 + '.onion'
        enabled_cfg = Settings.read(values(onion_enabled='true'))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.object(deployment, 'ROOT', root), \
                    patch.object(deployment, 'engine', return_value='docker'), \
                    patch.object(onion_address, 'saved_address') as saved_mock:
                deployment.render(enabled_cfg, onion_host=host)
            saved_mock.assert_not_called()
            self.assertIn(host, (root / 'config/webapp/proxy.cfg').read_text())

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.object(deployment, 'ROOT', root), \
                    patch.object(deployment, 'engine', return_value='docker'), \
                    patch.object(onion_address, 'saved_address', return_value=host) as saved_mock:
                deployment.render(enabled_cfg)
            saved_mock.assert_called_once_with()
            self.assertIn(host, (root / 'config/webapp/proxy.cfg').read_text())


if __name__ == '__main__':
    unittest.main()
