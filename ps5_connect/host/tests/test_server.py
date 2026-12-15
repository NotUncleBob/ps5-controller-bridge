"""Offline checks for the read-only app. No PS5 or Home Assistant connection."""

import json
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock
from urllib.request import urlopen

HOST = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HOST))
import ddp  # noqa: E402
import server  # noqa: E402


class DdpTests(unittest.TestCase):
    def test_parses_console_response(self):
        code, fields = ddp.parse_response(
            b"HTTP/1.1 200 OK\nhost-name:Living Room\nhost-type:PS5\n")
        self.assertEqual(code, 200)
        self.assertEqual(fields["host-name"], "Living Room")

    def test_ignores_invalid_response(self):
        code, fields = ddp.parse_response(b"starting\nhost-name:PS5")
        self.assertIsNone(code)
        self.assertEqual(fields["host-name"], "PS5")


    def test_no_ddp_answer_is_unknown(self):
        with mock.patch.object(ddp, "query", return_value=(None, {})) as query:
            self.assertEqual(ddp.state("192.168.1.50"), "unknown")
        self.assertEqual(query.call_count, 2)


class AppTests(unittest.TestCase):
    def test_restricts_configured_address_to_private_ipv4(self):
        path = Path("/not-used/options.json")
        with mock.patch.object(Path, "read_text", return_value='{"console_ip":"192.168.1.50"}'):
            self.assertEqual(server.configured_ip(path), "192.168.1.50")
        with mock.patch.object(Path, "read_text", return_value='{"console_ip":"8.8.8.8"}'):
            self.assertIsNone(server.configured_ip(path))

    def test_health_and_status_are_read_only(self):
        httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        httpd.ingress = False
        worker = threading.Thread(target=httpd.serve_forever, daemon=True)
        worker.start()
        base = f"http://127.0.0.1:{httpd.server_port}"
        try:
            with urlopen(base + "/health", timeout=3) as response:
                health = json.load(response)
            self.assertTrue(health["ok"])
            with mock.patch.object(server, "configured_ip", return_value=None):
                with urlopen(base + "/api/state", timeout=3) as response:
                    state = json.load(response)
            self.assertEqual(state["console_state"], "not_configured")
            self.assertFalse(state["capabilities"]["power"])
            with mock.patch.object(ddp, "discover", return_value=[{"ip": "192.168.1.50", "name": "PS5", "type": "PS5", "state": "on"}]):
                with urlopen(base + "/api/discover", timeout=3) as response:
                    found = json.load(response)
            self.assertEqual(found["consoles"][0]["ip"], "192.168.1.50")
        finally:
            httpd.shutdown()
            httpd.server_close()
            worker.join(timeout=3)


if __name__ == "__main__":
    unittest.main()
