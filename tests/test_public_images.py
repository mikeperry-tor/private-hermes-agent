"""HTTP framing for images returned by the authenticated proxy."""
import http.client
import io
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'components/hermes'))
import public_images as images  # noqa: E402


class ImageTransferTests(unittest.TestCase):
    def test_complete_body_required_before_raster_validation(self):
        for length in (None, 3, 4):
            with self.subTest(length=length):
                header = b'' if length is None else f'Content-Length: {length}\r\n'.encode()
                connection = Mock()
                connection.makefile.return_value = io.BytesIO(
                    b'HTTP/1.1 200 OK\r\nContent-Type: image/png\r\n' + header + b'\r\nabc')
                response = http.client.HTTPResponse(connection)
                response.begin()
                with patch.object(images, 'open_response', return_value=(connection, response)), \
                        patch.object(images, 'raster_type', return_value='image/png') as validate:
                    if length == 4:
                        with self.assertRaises(images.ImageRefused) as error:
                            images.fetch_image('https://images.example/photo')
                        self.assertEqual(error.exception.status, 502)
                        validate.assert_not_called()
                    else:
                        self.assertEqual(images.fetch_image('https://images.example/photo'), (b'abc', 'image/png'))
                        validate.assert_called_once_with(b'abc', 'image/png')
                self.assertTrue(response.isclosed())
                connection.close.assert_called_once()
