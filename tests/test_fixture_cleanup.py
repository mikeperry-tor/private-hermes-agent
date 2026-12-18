"""A failed disposable teardown cannot be reported as successful qualification."""
from contextlib import redirect_stdout
import io
import os
import socket
import subprocess
import unittest
from unittest.mock import patch
import smoke


class FixtureCleanupTests(unittest.TestCase):
    def test_fixture_uses_a_disposable_teep_port_and_restores_the_environment(self):
        with socket.socket() as occupied, patch.object(smoke, 'require_empty_project'):
            occupied.bind(('127.0.0.1', 0))
            port = str(occupied.getsockname()[1])
            with patch.dict(os.environ, TEEP_HOST_PORT=port):
                with smoke.storage_fixture(project='project'):
                    self.assertNotEqual(os.environ['TEEP_HOST_PORT'], port)
                self.assertEqual(os.environ['TEEP_HOST_PORT'], port)

    def test_existing_project_is_refused_before_creating_or_cleaning_a_fixture(self):
        for volumes, containers in [('project_ssh-agent\n', ''), ('', 'existing\n')]:
            with self.subTest(volumes=volumes), \
                    patch.object(smoke.subprocess, 'check_output', side_effect=[volumes, containers]), \
                    patch.object(smoke, 'initialize_storage') as create, \
                    patch.object(smoke, 'remove_storage_fixture') as remove:
                with self.assertRaisesRegex(RuntimeError, 'Refusing to reuse'):
                    with smoke.storage_fixture(project='project'):
                        self.fail('entered fixture with existing state')
                create.assert_not_called()
                remove.assert_not_called()

    def test_unmounted_volume_with_same_prefix_does_not_block_tests(self):
        with patch.object(smoke.subprocess, 'check_output', side_effect=['project_unrelated\n', '']):
            smoke.require_empty_project('project')

    def test_cleanup_failure_is_visible_without_masking_original_failure(self):
        for check in (True, False):
            result = subprocess.CompletedProcess([], 1, 'cleanup stdout', 'cleanup stderr')
            with self.subTest(check=check), patch.object(smoke, 'COMPOSE', ['compose']), \
                    patch.object(smoke, 'inspect_launch', return_value=(None, False)), \
                    patch.object(smoke.subprocess, 'run', return_value=result), \
                    patch.object(smoke, 'remove_networks') as networks, redirect_stdout(io.StringIO()) as output:
                with self.assertRaises(subprocess.CalledProcessError):
                    smoke.compose('down', check=check)
                try:
                    raise ValueError('original test failure')
                except ValueError:
                    self.assertIs(smoke.compose('down', check=check), result)
                self.assertIn('cleanup stderr', output.getvalue())
                networks.assert_not_called()
