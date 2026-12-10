"""Unit tests for the Tor-routed catalog JSON proxy helper."""
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'components/hermes'))
import public_images as images  # noqa: E402


class CatalogProxyTests(unittest.TestCase):
    def test_catalog_stream_defers_close_until_in_flight_read_finishes(self):
        entered = threading.Event()
        release = threading.Event()
        events = []

        class BlockingResponse:
            def read(self, _size):
                entered.set()
                release.wait(timeout=5)
                events.append('read_done')
                return b'chunk'

            def close(self):
                events.append('response_close')

        class FakeConnection:
            def close(self):
                events.append('connection_close')

        stream = images.CatalogStream(FakeConnection(), BlockingResponse(), 'identity')
        result = []
        worker = threading.Thread(target=lambda: result.append(stream.read(64)))
        worker.start()
        self.assertTrue(entered.wait(timeout=5))

        # Closing while a read is active must not close the socket cross-thread.
        stream.close()
        self.assertEqual(events, [])

        release.set()
        worker.join(timeout=5)
        self.assertEqual(result, [b'chunk'])
        self.assertEqual(events, ['read_done', 'response_close', 'connection_close'])
        # Subsequent close and read are idempotent no-ops.
        stream.close()
        self.assertEqual(stream.read(64), b'')
        self.assertEqual(events, ['read_done', 'response_close', 'connection_close'])

    def test_open_catalog_rejects_unknown_kind_and_translates_transport_errors(self):
        with self.assertRaises(images.ImageRefused) as ctx:
            images.open_catalog('other')
        self.assertEqual(ctx.exception.status, 404)

        for status, reason, expected_status, expected_phrase in (
            (403, 'Image destination is not public IPv4', 403, 'Catalog destination'),
            (502, 'Public image DNS resolution failed', 502, 'Catalog DNS'),
            (502, 'Image connection failed; retry through Tor or open externally', 502, 'Catalog connection'),
        ):
            with patch.object(images, 'open_response', side_effect=images.ImageRefused(status, reason)):
                with self.assertRaises(images.ImageRefused) as err:
                    images.open_catalog('plugins')
            self.assertEqual(err.exception.status, expected_status)
            self.assertIn(expected_phrase, err.exception.reason)
            self.assertNotIn('Image', err.exception.reason)

    def test_open_catalog_closes_sockets_on_validation_failures(self):
        cases = (
            (302, 'application/json', 'identity', 502),
            (503, 'application/json', 'identity', 502),
            (200, 'text/html', 'identity', 502),
            (200, 'application/json', 'br', 415),
        )
        for status, content_type, encoding, expected_status in cases:
            conn = MagicMock()
            resp = MagicMock()
            resp.status = status
            resp.getheader.side_effect = lambda name, default='': (
                encoding if name == 'Content-Encoding' else content_type if name == 'Content-Type' else default
            )
            with patch.object(images, 'open_response', return_value=(conn, resp)):
                with self.assertRaises(images.ImageRefused) as err:
                    images.open_catalog('skills')
            self.assertEqual(err.exception.status, expected_status)
            resp.close.assert_called_once()
            conn.close.assert_called_once()

    def test_open_catalog_accepts_gzip_and_charset_parameters(self):
        conn = MagicMock()
        resp = MagicMock()
        resp.status = 200
        resp.getheader.side_effect = lambda name, default='': (
            'gzip' if name == 'Content-Encoding'
            else 'application/json; charset=utf-8' if name == 'Content-Type'
            else default
        )
        with patch.object(images, 'open_response', return_value=(conn, resp)) as open_mock:
            stream = images.open_catalog('plugins')
        self.assertEqual(stream.encoding, 'gzip')
        self.assertEqual(open_mock.call_args.kwargs['accept'], 'application/json')
        self.assertEqual(open_mock.call_args.kwargs['accept_encoding'], 'gzip')
        stream.close()
        resp.close.assert_called_once()
        conn.close.assert_called_once()


if __name__ == '__main__':
    unittest.main()
