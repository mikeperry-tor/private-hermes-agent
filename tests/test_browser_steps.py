"""Browser checkpoints and overlays without a running stack or Playwright."""
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

import browser_readiness
from browser_steps import browser_steps


class BrowserStepsTests(unittest.TestCase):
    def test_ready_marker_and_final_reply(self):
        command = [sys.executable, '-c', """
print('READY', flush=True)
assert input() == 'change'
print('NEXT', flush=True)
assert input() == 'finish'
"""]
        with browser_steps(command, timeout=120) as step:
            step('READY')
            step('NEXT', send='change')
            step(send='finish')

    def test_partial_marker_does_not_restart_deadline(self):
        with patch('browser_steps.subprocess.Popen') as launch, \
                patch('browser_steps.time.monotonic', side_effect=[0, 0, 119]), \
                patch('browser_steps.select.select') as select, patch('browser_steps.os.read', return_value=b'RE'):
            child = launch.return_value
            child.poll.return_value = None
            select.side_effect = [([child.stdout], [], []), ([], [], [])]
            with self.assertRaisesRegex(TimeoutError, 'stale.py.*READY'):
                with browser_steps(['python', 'stale.py'], timeout=120) as step:
                    step('READY')
            self.assertEqual(select.call_args.args[-1], 1)
            child.terminate.assert_called_once()
            child.wait.assert_called_once_with(timeout=5)

    def test_final_timeout_kills_unresponsive_client(self):
        with patch('browser_steps.subprocess.Popen') as launch:
            child = launch.return_value
            child.poll.return_value = None
            child.communicate.side_effect = subprocess.TimeoutExpired('tor.py', 600)
            child.wait.side_effect = [subprocess.TimeoutExpired('tor.py', 5), -9]
            with self.assertRaisesRegex(TimeoutError, 'tor.py.*restart'):
                with browser_steps(['python', 'tor.py'], timeout=600) as step:
                    step(send='restart')
            child.communicate.assert_called_once_with(b'restart\n', timeout=600)
            child.kill.assert_called_once()
            self.assertEqual(child.wait.call_count, 2)

    def test_visible_history_waits_for_overlay_to_release_input(self):
        page = Mock()
        matches = page.get_by_text.return_value.and_.return_value
        matches.count.return_value = 1
        matches.nth.return_value.is_visible.return_value = True
        state = dict(skipBtn=False, splashAttr=False, splashLayer=False, routeCovered=False)
        page.evaluate.side_effect = [dict(state, overlayBlocking=True), dict(state, overlayBlocking=False)]
        with patch.object(browser_readiness.time, 'monotonic', side_effect=[0, 0, 1]):
            match = browser_readiness.wait_for_chat_text(page, 'history')
        self.assertIs(match, matches.nth.return_value)
        self.assertEqual(page.evaluate.call_count, 2)
        page.wait_for_timeout.assert_called_once()
