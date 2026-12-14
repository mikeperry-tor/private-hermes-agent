"""Browser checkpoints and overlays without a running stack or Playwright."""
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

import browser_readiness
from browser_steps import browser_steps


class GatewayReadinessTests(unittest.TestCase):
    def setUp(self):
        self.page = Mock(url='https://fixture.invalid/private?ticket=secret')
        self.page.context.browser.browser_type.name = 'chromium'
        self.events = {}
        self.page.on.side_effect = self.events.__setitem__
        self.frames = []
        self.watch = browser_readiness.watch_gateway_ready(self.page, on_frame=self.frames.append)

    def socket(self, path='/api/ws'):
        socket = Mock(url=f'wss://fixture.invalid{path}?ticket=secret')
        events = {}
        socket.on.side_effect = events.__setitem__
        self.events['websocket'](socket)
        return events

    def test_ready_before_wait_and_chat_afterwards(self):
        self.assertFalse(self.socket('/api/host-terminal'))
        events = self.socket()
        events['framereceived'](b'gateway.ready')
        browser_readiness.wait_for_gateway_ready(self.page, self.watch)
        self.page.wait_for_timeout.assert_not_called()
        events['framereceived']('PRIVATE-CHAT-STREAM-OK')
        self.assertEqual(self.frames, [b'gateway.ready', 'PRIVATE-CHAT-STREAM-OK'])

    def test_timeout_counts_failures_without_logging_private_data(self):
        events = self.socket()
        events['framereceived']('secret')
        events['socketerror']('secret')
        events['close'](None)
        self.socket()
        self.events['pageerror'](Exception('secret'))
        self.events['requestfailed'](Mock(url='secret'))
        for status in (200, 403, 503):
            self.events['response'](Mock(status=status, url='secret'))
        with patch.object(browser_readiness.time, 'monotonic', side_effect=[0, 29, 30]):
            with self.assertRaises(TimeoutError) as error:
                browser_readiness.wait_for_gateway_ready(self.page, self.watch)
        message = str(error.exception)
        self.assertNotIn('secret', message)
        for detail in ('chromium', 'HTTPS', 'sockets=2', 'frames=1', 'closes=1', 'socket_errors=1',
                       'page_errors=1', 'failed_requests=1', 'server_errors=1'):
            self.assertIn(detail, message)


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
