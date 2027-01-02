"""Plugin management preserves native consent and the agent UID/network scope."""
import importlib.util
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import deployment

spec = importlib.util.spec_from_file_location('plugin_command', ROOT / 'scripts/plugins.py')
cli = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cli)


class PluginCommandTests(unittest.TestCase):
    def test_native_arguments_are_forwarded_without_automatic_consent_or_force(self):
        with patch.object(deployment, 'maintenance_compose', return_value=['docker', 'compose']), \
                patch.object(deployment, 'require_engine_executable'), \
                patch.object(deployment.subprocess, 'check_output', return_value='agent-container\n'), \
                patch.object(deployment.subprocess, 'run', return_value=subprocess.CompletedProcess([], 17)) as run, \
                patch.object(sys.stdin, 'isatty', return_value=False), \
                patch.object(sys.stdout, 'isatty', return_value=False), \
                patch.dict(deployment.os.environ, {'PRIVATE_HERMES_PROFILE': ''}, clear=False), \
                patch.object(sys, 'argv', ['plugins.py', 'install', 'owner/repo']):
            with self.assertRaises(SystemExit) as stopped:
                cli.main()
        self.assertEqual(stopped.exception.code, 17)
        self.assertEqual(run.call_args.args[0], ['docker', 'compose', 'exec', '-T', '--user', '10000:10000',
                         'hermes', '/opt/hermes/.venv/bin/hermes', 'plugins', 'install', 'owner/repo'])

    def test_interactive_tty_omits_non_tty_flag(self):
        with patch.object(deployment, 'maintenance_compose', return_value=['docker', 'compose']), \
                patch.object(deployment, 'require_engine_executable'), \
                patch.object(deployment.subprocess, 'check_output', return_value='agent-container\n'), \
                patch.object(deployment.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0)) as run, \
                patch.object(sys.stdin, 'isatty', return_value=True), \
                patch.object(sys.stdout, 'isatty', return_value=True), \
                patch.dict(deployment.os.environ, {'PRIVATE_HERMES_PROFILE': ''}, clear=False):
            with self.assertRaises(SystemExit) as stopped:
                cli.main([])
        self.assertEqual(stopped.exception.code, 0)
        self.assertEqual(run.call_args.args[0], ['docker', 'compose', 'exec', '--user', '10000:10000',
                         'hermes', '/opt/hermes/.venv/bin/hermes', 'plugins'])

    def test_env_profile_passes_equals_flag_before_plugins_subcommand(self):
        with patch.object(deployment, 'maintenance_compose', return_value=['docker', 'compose']), \
                patch.object(deployment, 'require_engine_executable'), \
                patch.object(deployment.subprocess, 'check_output', return_value='agent-container\n'), \
                patch.object(deployment.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0)) as run, \
                patch.object(sys.stdin, 'isatty', return_value=False), \
                patch.object(sys.stdout, 'isatty', return_value=False), \
                patch.dict(deployment.os.environ, {'PRIVATE_HERMES_PROFILE': ' -weird-profile '}, clear=False):
            with self.assertRaises(SystemExit) as stopped:
                cli.main([])
        self.assertEqual(stopped.exception.code, 0)
        self.assertEqual(run.call_args.args[0], ['docker', 'compose', 'exec', '-T', '--user', '10000:10000',
                         'hermes', '/opt/hermes/.venv/bin/hermes', '--profile=-weird-profile', 'plugins'])

    def test_leading_cli_profile_flags_override_env_and_forward_before_plugins(self):
        for argv, expected_tail in (
            (['-p', 'research', 'list'], ['--profile=research', 'plugins', 'list']),
            (['--profile', 'research', 'install', 'owner/repo'],
             ['--profile=research', 'plugins', 'install', 'owner/repo']),
            (['--profile=default'], ['--profile=default', 'plugins']),
            (['--help'], ['--profile=env-profile', 'plugins', '--help']),
        ):
            with self.subTest(argv=argv):
                with patch.object(deployment, 'maintenance_compose', return_value=['docker', 'compose']), \
                        patch.object(deployment, 'require_engine_executable'), \
                        patch.object(deployment.subprocess, 'check_output', return_value='agent-container\n'), \
                        patch.object(deployment.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0)) as run, \
                        patch.object(sys.stdin, 'isatty', return_value=False), \
                        patch.object(sys.stdout, 'isatty', return_value=False), \
                        patch.dict(deployment.os.environ, {'PRIVATE_HERMES_PROFILE': 'env-profile'}, clear=False):
                    with self.assertRaises(SystemExit) as stopped:
                        cli.main(argv)
                self.assertEqual(stopped.exception.code, 0)
                self.assertEqual(run.call_args.args[0], [
                    'docker', 'compose', 'exec', '-T', '--user', '10000:10000',
                    'hermes', '/opt/hermes/.venv/bin/hermes', *expected_tail,
                ])

    def test_invalid_leading_profile_flags_fail_before_running_compose(self):
        for argv, pattern in (
            (['-p'], 'Missing profile name'),
            (['--profile'], 'Missing profile name'),
            (['-p', '   ', 'list'], 'Missing profile name'),
            (['--profile=', 'list'], 'cannot be empty'),
            (['--profile=   ', 'list'], 'cannot be empty'),
            (['-p', 'one', '--profile', 'two', 'list'], 'only one profile'),
            (['-p', 'one', '--profile=two', 'list'], 'only one profile'),
        ):
            with self.subTest(argv=argv):
                with patch.object(deployment, 'maintenance_compose') as mcomp, \
                        patch.object(deployment.subprocess, 'run') as run:
                    with self.assertRaisesRegex(ValueError, pattern):
                        cli.main(argv)
                mcomp.assert_not_called()
                run.assert_not_called()

    def test_stopped_agent_does_not_start_a_container_or_run_plugin_code(self):
        with patch.object(deployment, 'maintenance_compose', return_value=['docker', 'compose']), \
                patch.object(deployment, 'require_engine_executable'), \
                patch.object(deployment.subprocess, 'check_output', return_value=''), \
                patch.object(deployment.subprocess, 'run') as run, \
                patch.dict(deployment.os.environ, {'PRIVATE_HERMES_PROFILE': ''}, clear=False):
            with self.assertRaisesRegex(SystemExit, 'make up'):
                cli.main([])
        run.assert_not_called()


if __name__ == '__main__':
    unittest.main()
