"""Tests for the JSON-RPC framing used by the language server."""

import io
import json
import pathlib
import sys
import unittest
from contextlib import redirect_stdout

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "src"))

from koskript.lsp import send_message


class LspFramingTest(unittest.TestCase):
    def test_header_comes_before_body(self):
        message = {"jsonrpc": "2.0", "id": 1, "result": "ok"}
        buffer = io.BytesIO()
        stdout = io.TextIOWrapper(buffer, encoding="utf-8")
        with redirect_stdout(stdout):
            send_message(message)
        stdout.flush()

        raw = buffer.getvalue()
        header, separator, body = raw.partition(b"\r\n\r\n")
        self.assertEqual(separator, b"\r\n\r\n")
        self.assertTrue(header.startswith(b"Content-Length: "))
        self.assertEqual(int(header.split(b":", 1)[1]), len(body))
        self.assertEqual(json.loads(body), message)

    def test_non_ascii_payload_uses_byte_length(self):
        message = {"jsonrpc": "2.0", "result": "ñandú"}
        buffer = io.BytesIO()
        stdout = io.TextIOWrapper(buffer, encoding="utf-8")
        with redirect_stdout(stdout):
            send_message(message)
        stdout.flush()

        header, _, body = buffer.getvalue().partition(b"\r\n\r\n")
        self.assertEqual(int(header.split(b":", 1)[1]), len(body))
        self.assertEqual(json.loads(body), message)


if __name__ == "__main__":
    unittest.main()
