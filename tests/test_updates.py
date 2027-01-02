"""Tests for stack pin checks (scripts/check-pins.py) and plugin/skill update checks (scripts/check-updates.py)."""
from contextlib import redirect_stdout
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import deployment


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


worker = module('upstream_checks', ROOT / 'components/updates/check.py')
pins_host = module('pin_inventory', ROOT / 'scripts/check-pins.py')
updates_host = module('plugin_skill_updates', ROOT / 'scripts/check-updates.py')


class PinCheckTests(unittest.TestCase):
    def test_inventory_reads_all_pinned_runtime_images_and_sources(self):
        inventory = pins_host.inventory()
        self.assertEqual({row['name'] for row in inventory['images']},
                         {'Hermes', 'Tor', 'HAProxy', 'Tailscale', 'Executor desktop'})
        self.assertEqual({row['name'] for row in inventory['sources']}, {'teep', 'x402_treazury'})
        for row in inventory['images']:
            self.assertRegex(row['pinned'], r'@sha256:[a-f0-9]{64}$')
        desktop = next(row for row in inventory['images'] if row['name'] == 'Executor desktop')
        self.assertTrue(desktop['pinned'].startswith('nousresearch/hermes-sandbox@sha256:'))
        self.assertNotEqual(desktop['pinned'], inventory['images'][0]['pinned'])
        self.assertIn('alpine:3.24', inventory['unpinned_bases'])

    def test_platform_digest_matches_without_claiming_an_update(self):
        calls = []

        def request(url, headers=None):
            calls.append(url)
            if 'auth.docker.io' in url:
                return {'token': 'anonymous-public-token'}, ''
            if 'registry-1.docker.io' in url:
                return {'manifests': [{'digest': 'sha256:platform'}]}, 'sha256:index'
            return [{'sha': 'new-source'}], ''

        data = {'images': [{'name': 'image', 'pinned': 'example@sha256:platform', 'channel': 'example:latest'}],
                'sources': [{'name': 'source', 'repository': 'owner/repo', 'pinned': 'old-source'}],
                'unpinned_bases': []}
        report = worker.check(data, request)
        self.assertEqual([row['status'] for row in report['checks']], ['matches', 'different'])
        self.assertTrue(all(url.startswith('https://') for url in calls))
        self.assertEqual(data['sources'][0]['pinned'], 'old-source')

    def test_failed_remote_check_remains_an_error(self):
        def request(*args):
            raise TimeoutError('metadata unavailable')

        data = {'images': [], 'sources': [{'name': 'source', 'repository': 'owner/repo', 'pinned': 'old'}],
                'unpinned_bases': []}
        self.assertEqual(worker.check(data, request)['checks'][0]['status'], 'error')

    def test_check_pins_forces_non_tty_even_on_interactive_terminal(self):
        payload = json.dumps({'checks': [{'name': 'Hermes', 'status': 'matches', 'pinned': 'a', 'upstream': 'a'}],
                              'unpinned_bases': ['alpine:3.24']})
        out = io.StringIO()
        with redirect_stdout(out), \
                patch.object(deployment, 'maintenance_compose', return_value=['docker', 'compose']), \
                patch.object(deployment, 'require_engine_executable'), \
                patch.object(deployment.subprocess, 'check_output', return_value='agent-container\n'), \
                patch.object(deployment.subprocess, 'run',
                             return_value=subprocess.CompletedProcess([], 0, stdout=payload)) as run, \
                patch.object(sys.stdin, 'isatty', return_value=True), \
                patch.object(out, 'isatty', return_value=True):
            with self.assertRaises(SystemExit) as stopped:
                pins_host.main(['--json'])
        self.assertEqual(stopped.exception.code, 0)
        argv = run.call_args.args[0]
        self.assertEqual(argv[:8], ['docker', 'compose', 'exec', '-T', '--user', '10000:10000',
                                    'hermes', '/opt/hermes/.venv/bin/python'])
        self.assertEqual(json.loads(out.getvalue())['checks'][0]['status'], 'matches')


class PluginAndSkillUpdateTests(unittest.TestCase):
    def test_runs_plugins_and_skills_checks_with_flushed_headers_and_profile(self):
        events = []
        out = io.StringIO()

        def fake_run(argv, **kwargs):
            events.append(('exec', argv, out.getvalue()))
            return subprocess.CompletedProcess(argv, 0)

        with patch.object(deployment, 'maintenance_compose', return_value=['docker', 'compose']), \
                patch.object(deployment, 'require_engine_executable'), \
                patch.object(deployment.subprocess, 'check_output', return_value='agent-container\n') as ps, \
                patch.object(deployment.subprocess, 'run', side_effect=fake_run), \
                patch.object(sys.stdin, 'isatty', return_value=False), \
                patch.object(sys.stdout, 'isatty', return_value=False), \
                patch.dict(deployment.os.environ, {'PRIVATE_HERMES_PROFILE': 'env-profile'}, clear=False), \
                redirect_stdout(out):
            with self.assertRaises(SystemExit) as stopped:
                updates_host.main(['-p', 'research'])
        self.assertEqual(stopped.exception.code, 0)
        ps.assert_called_once()
        self.assertEqual([item[:2] for item in events], [
            ('exec', ['docker', 'compose', 'exec', '-T', '--user', '10000:10000', 'hermes',
                      '/opt/hermes/.venv/bin/hermes', '--profile=research', 'plugins', 'check-updates']),
            ('exec', ['docker', 'compose', 'exec', '-T', '--user', '10000:10000', 'hermes',
                      '/opt/hermes/.venv/bin/hermes', '--profile=research', 'skills', 'check']),
        ])
        self.assertIn('Checking plugin updates...', events[0][2])
        self.assertNotIn('Checking hub skill updates...', events[0][2])
        self.assertIn('Checking hub skill updates...', events[1][2])
        text = out.getvalue()
        self.assertIn('python3 scripts/plugins.py -p research update [NAME]', text)
        self.assertIn('python3 scripts/skills.py -p research update [NAME]', text)

    def test_interactive_tty_omits_non_tty_flag_and_uses_env_profile(self):
        out = io.StringIO()
        with redirect_stdout(out), \
                patch.object(deployment, 'maintenance_compose', return_value=['docker', 'compose']), \
                patch.object(deployment, 'require_engine_executable'), \
                patch.object(deployment.subprocess, 'check_output', return_value='agent-container\n'), \
                patch.object(deployment.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0)) as run, \
                patch.object(sys.stdin, 'isatty', return_value=True), \
                patch.object(out, 'isatty', return_value=True), \
                patch.dict(deployment.os.environ, {'PRIVATE_HERMES_PROFILE': 'default'}, clear=False):
            with self.assertRaises(SystemExit) as stopped:
                updates_host.main([])
        self.assertEqual(stopped.exception.code, 0)
        self.assertEqual(run.call_count, 2)
        self.assertEqual(run.call_args_list[0].args[0], [
            'docker', 'compose', 'exec', '--user', '10000:10000', 'hermes',
            '/opt/hermes/.venv/bin/hermes', '--profile=default', 'plugins', 'check-updates',
        ])
        self.assertEqual(run.call_args_list[1].args[0], [
            'docker', 'compose', 'exec', '--user', '10000:10000', 'hermes',
            '/opt/hermes/.venv/bin/hermes', '--profile=default', 'skills', 'check',
        ])

    def test_help_runs_offline_and_unexpected_args_fail_before_compose(self):
        out = io.StringIO()
        with patch.object(deployment, 'maintenance_compose') as mcomp, redirect_stdout(out):
            with self.assertRaises(SystemExit) as stopped:
                updates_host.main(['--help'])
        self.assertEqual(stopped.exception.code, 0)
        self.assertIn('make check-pins', out.getvalue())
        mcomp.assert_not_called()

        for argv, pattern in (
            (['--json'], 'scripts/check-pins.py --json'),
            (['-p', 'research', '--json'], 'scripts/plugins.py -p research check --json'),
            (['extra-arg'], 'make check-pins'),
            (['-p'], 'Missing profile name'),
            (['--profile='], 'cannot be empty'),
            (['-p', 'a', '--profile=b'], 'only one profile'),
        ):
            with self.subTest(argv=argv):
                with patch.object(deployment, 'maintenance_compose') as mcomp:
                    with self.assertRaisesRegex(ValueError, pattern):
                        updates_host.main(argv)
                mcomp.assert_not_called()

    def test_stopped_container_refuses_to_start_hermes(self):
        with patch.object(deployment, 'maintenance_compose', return_value=['docker', 'compose']), \
                patch.object(deployment, 'require_engine_executable'), \
                patch.object(deployment.subprocess, 'check_output', return_value=''), \
                patch.object(deployment.subprocess, 'run') as run, \
                patch.dict(deployment.os.environ, {'PRIVATE_HERMES_PROFILE': ''}, clear=False):
            with self.assertRaisesRegex(SystemExit, 'make up'):
                updates_host.main([])
        run.assert_not_called()

    def test_nonzero_error_still_runs_skills_check_while_signal_short_circuits(self):
        with patch.object(deployment, 'maintenance_compose', return_value=['docker', 'compose']), \
                patch.object(deployment, 'require_engine_executable'), \
                patch.object(deployment.subprocess, 'check_output', return_value='agent-container\n'), \
                patch.object(deployment.subprocess, 'run', side_effect=[
                    subprocess.CompletedProcess([], 2),
                    subprocess.CompletedProcess([], 0),
                ]) as run, \
                patch.dict(deployment.os.environ, {'PRIVATE_HERMES_PROFILE': ''}, clear=False), \
                redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit) as stopped:
                updates_host.main([])
        self.assertEqual(stopped.exception.code, 2)
        self.assertEqual(run.call_count, 2)

        for signal_rc, expected in ((130, 130), (143, 143), (-2, 130)):
            with self.subTest(signal_rc=signal_rc):
                with patch.object(deployment, 'maintenance_compose', return_value=['docker', 'compose']), \
                        patch.object(deployment, 'require_engine_executable'), \
                        patch.object(deployment.subprocess, 'check_output', return_value='agent-container\n'), \
                        patch.object(deployment.subprocess, 'run',
                                     return_value=subprocess.CompletedProcess([], signal_rc)) as run, \
                        patch.dict(deployment.os.environ, {'PRIVATE_HERMES_PROFILE': ''}, clear=False), \
                        redirect_stdout(io.StringIO()):
                    with self.assertRaises(SystemExit) as stopped:
                        updates_host.main([])
                self.assertEqual(stopped.exception.code, expected)
                self.assertEqual(run.call_count, 1)


if __name__ == '__main__':
    unittest.main()
