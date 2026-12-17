"""Offline checks for the local app API. No PS5 or Home Assistant connection."""

import json
import os
import stat
import struct
import sys
import tempfile
import threading
import unittest
import zlib
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

HOST = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HOST))
import ddp  # noqa: E402
import controllers  # noqa: E402
import bluetooth_power  # noqa: E402
import server  # noqa: E402
import library_scan  # noqa: E402


def png_fixture():
    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data +
                struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF))
    return (b"\x89PNG\r\n\x1a\n" +
            chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(b"\x00\x18\x60\xa0")) +
            chunk(b"IEND", b""))


class DdpTests(unittest.TestCase):
    def test_query_does_not_accept_another_console_response(self):
        with mock.patch.object(ddp.socket, "socket") as socket:
            socket.return_value.__enter__.return_value.recvfrom.return_value = (
                b"HTTP/1.1 200 OK\n", ("192.168.1.9", 9302))
            self.assertEqual(ddp.query("192.168.1.8"), (None, {}))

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


class ControllerArchiveTests(unittest.TestCase):
    def test_usb_read_is_idempotent_and_reports_no_private_fields(self):
        from ps5ctl.bt import ds4_usb, records
        root = Path("/data/controllers")
        info = {"address": "private", "paired_host": "console"}
        with (mock.patch.object(ds4_usb, "read", return_value=(info, {})),
              mock.patch.object(controllers.Path, "is_symlink", return_value=False),
              mock.patch.object(controllers.Path, "iterdir", return_value=[]),
              mock.patch.object(controllers.Path, "exists", return_value=False),
              mock.patch.object(controllers, "list_controller_profiles", return_value=[]) as rows,
              mock.patch.object(records, "check_identity", return_value=(info, None)),
              mock.patch.object(records, "save_identity") as save):
            result = controllers.prepare_usb_controller(root)
            self.assertEqual(result, {"prepared": True, "profile": {
                "type": "dualshock4", "format": "ps5ctl", "name": "ds4-usb", "has_record": False}})
            rows.return_value = [result["profile"]]
            self.assertEqual(controllers.prepare_usb_controller(root), result)
            save.assert_called_once_with(root.parent, "ds4-usb", info, {}, replace=False)

    def test_usb_unpaired_pad_is_not_saved(self):
        from ps5ctl.bt import ds4_usb, records
        with (mock.patch.object(ds4_usb, "read", return_value=({"paired_host": None}, {})),
              mock.patch.object(records, "save_identity") as save):
            with self.assertRaisesRegex(controllers.ControllerProfilesError, "usb_not_paired"):
                controllers.prepare_usb_controller(Path("/data/controllers"))
            save.assert_not_called()


    def test_usb_preparation_reads_the_ps5_record_when_jailbreak_is_selected(self):
        from ps5ctl import loader
        from ps5ctl.bt import ds4_usb, keyread, records

        root = Path("/data/controllers")
        info = {"address": "AA:BB:CC:DD:EE:FF", "paired_host": "11:22:33:44:55:66"}
        ready = {"name": "ds4-usb", "type": "dualshock4", "format": "ps5ctl",
                 "has_record": True}
        with (mock.patch.object(ds4_usb, "read", return_value=(info, {1: b"features"})),
              mock.patch.object(controllers.Path, "is_symlink", return_value=False),
              mock.patch.object(controllers.Path, "exists", return_value=False),
              mock.patch.object(controllers, "list_controller_profiles",
                                side_effect=[[], [ready]]),
              mock.patch.object(records, "save_identity"),
              mock.patch.object(records, "check_identity", return_value=(info, None)),
              mock.patch.object(loader, "ensure", return_value={"loader": "already_running"}) as ensure,
              mock.patch.object(keyread, "refresh", return_value={"changed": False}) as read_key):
            result = controllers.prepare_usb_controller(
                root, console_ip="192.168.1.50", has_jailbreak=True,
                allow_temporary_cleanup=False)

        ensure.assert_called_once_with("192.168.1.50", 9021,
                                       allow_temporary_cleanup=False, on_event=None)
        read_key.assert_called_once_with(root.parent, "ds4-usb", "192.168.1.50", 9021, 9055)
        self.assertTrue(result["prepared"])
        self.assertTrue(result["profile"]["has_record"])
        self.assertNotIn(info["address"], json.dumps(result))
        self.assertNotIn(info["paired_host"], json.dumps(result))

    def test_usb_preparation_does_not_read_a_ps5_key_without_jailbreak(self):
        from ps5ctl import loader
        from ps5ctl.bt import ds4_usb, keyread, records

        root = Path("/data/controllers")
        info = {"address": "AA:BB:CC:DD:EE:FF", "paired_host": "11:22:33:44:55:66"}
        with (mock.patch.object(ds4_usb, "read", return_value=(info, {})),
              mock.patch.object(controllers.Path, "is_symlink", return_value=False),
              mock.patch.object(controllers.Path, "exists", return_value=False),
              mock.patch.object(controllers, "list_controller_profiles", return_value=[]),
              mock.patch.object(records, "save_identity"),
              mock.patch.object(records, "check_identity", return_value=(info, None)),
              mock.patch.object(loader, "ensure") as ensure,
              mock.patch.object(keyread, "refresh") as read_key):
            result = controllers.prepare_usb_controller(root, has_jailbreak=False)

        ensure.assert_not_called()
        read_key.assert_not_called()
        self.assertFalse(result["profile"]["has_record"])

    def test_usb_preparation_refuses_to_replace_loader_without_cleanup_authorization(self):
        from ps5ctl import loader
        from ps5ctl.bt import ds4_usb, keyread, records

        root = Path("/data/controllers")
        info = {"address": "AA:BB:CC:DD:EE:FF", "paired_host": "11:22:33:44:55:66"}
        with (mock.patch.object(ds4_usb, "read", return_value=(info, {})),
              mock.patch.object(controllers.Path, "is_symlink", return_value=False),
              mock.patch.object(controllers.Path, "exists", return_value=False),
              mock.patch.object(controllers, "list_controller_profiles", return_value=[]),
              mock.patch.object(records, "save_identity"),
              mock.patch.object(records, "check_identity", return_value=(info, None)),
              mock.patch.object(loader, "ensure", side_effect=loader.LoaderError(
                  "no bootstrap loader on :9020; Payload Manager needs approval")) as ensure,
              mock.patch.object(keyread, "refresh") as read_key):
            with self.assertRaisesRegex(controllers.ControllerProfilesError,
                                        "loader_manager_confirmation_required"):
                controllers.prepare_usb_controller(
                    root, console_ip="192.168.1.50", has_jailbreak=True,
                    allow_temporary_cleanup=False)

        ensure.assert_called_once_with("192.168.1.50", 9021,
                                       allow_temporary_cleanup=False, on_event=None)
        read_key.assert_not_called()

    def test_bundled_key_reader_uses_a_nonce_and_target_specific_request(self):
        from ps5ctl.bt import keyread

        request = keyread.stamped(keyread.probe_elf(), "a" * 32,
                                  "aa:bb:cc:dd:ee:ff", 9055)
        self.assertIn(b"PS5CTL_REQ:" + b"a" * 32 + b":AABBCCDDEEFF:09055", request)
        self.assertEqual(request.count(b"PS5CTL_REQ:"), 1)

    def test_bundled_elfldr_passes_its_embedded_sha256_check(self):
        from ps5ctl import loader

        self.assertTrue(loader.image().startswith(b"\x7fELF"))

    def test_loader_does_not_use_payload_manager_without_explicit_authorization(self):
        from ps5ctl import loader

        with (mock.patch.object(loader, "probe", return_value="absent"),
              mock.patch.object(loader, "_send_bootstrap", side_effect=ConnectionRefusedError),
              mock.patch.object(loader, "_send_manager") as manager):
            with self.assertRaisesRegex(loader.LoaderError, "needs approval"):
                loader.ensure("192.168.1.50", allow_temporary_cleanup=False)
        manager.assert_not_called()

    def test_prepare_usb_api_passes_jailbreak_and_requires_explicit_manager_cleanup(self):
        httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        httpd.ingress = False
        worker = threading.Thread(target=httpd.serve_forever, daemon=True)
        worker.start()
        url = f"http://127.0.0.1:{httpd.server_port}/api/controllers/usb/prepare"
        request = Request(url, data=json.dumps({
            "console_ip": "192.168.1.50", "has_jailbreak": True,
            "allow_temporary_cleanup": False,
        }).encode(), headers={"Content-Type": "application/json"})
        try:
            with (mock.patch.object(server, "configured_ip", return_value="192.168.1.50"),
                  mock.patch.object(server, "prepare_usb_controller", return_value={
                      "prepared": True, "profile": {"name": "ds4-usb", "type": "dualshock4",
                          "format": "ps5ctl", "has_record": True}}) as prepare):
                with urlopen(request, timeout=3) as response:
                    result = json.load(response)
            self.assertTrue(result["profile"]["has_record"])
            prepare.assert_called_once_with(
                server.CONTROLLER_DATA, console_ip="192.168.1.50", has_jailbreak=True,
                allow_temporary_cleanup=False)
        finally:
            httpd.shutdown()
            httpd.server_close()
            worker.join(timeout=3)

    def test_lists_native_ps5ctl_identity_without_secret_fields(self):
        root = Path("/data/controllers")
        folder = root / "ds4"
        def file_info(path):
            return SimpleNamespace(st_mode=stat.S_IFREG,
                                   st_size=1000 if path.name == "record.bin" else 100)
        with (mock.patch.object(controllers.Path, "is_symlink", return_value=False),
              mock.patch.object(controllers.Path, "is_dir", return_value=True),
              mock.patch.object(controllers.Path, "exists", return_value=True),
              mock.patch.object(controllers.Path, "iterdir", return_value=[folder]),
              mock.patch.object(controllers.Path, "stat", file_info),
              mock.patch.object(controllers.Path, "read_text",
                                return_value='{"type":"dualshock4","address":"private"}')):
            rows = controllers.list_controller_profiles(root)
        self.assertEqual(rows, [{"name": "ds4", "type": "dualshock4",
                                 "format": "ps5ctl", "has_record": True}])

    def test_restore_keeps_archive_for_repeated_recovery(self):
        root = Path("/data/controllers")
        manifest = {"controller.json": "fingerprint"}
        with (mock.patch.object(controllers.Path, "is_symlink", return_value=False),
              mock.patch.object(controllers.Path, "is_dir", return_value=True),
              mock.patch.object(controllers.Path, "exists", return_value=False),
              mock.patch.object(controllers.shutil, "copytree") as copytree,
              mock.patch.object(controllers.os, "rename") as rename,
              mock.patch.object(controllers, "_sync_directory"),
              mock.patch.object(controllers, "_manifest", return_value=manifest)):
            result = controllers.restore_controller_profile(
                root, "ds4-0123456789abcdef")
        self.assertTrue(result["restored"])
        self.assertEqual(copytree.call_args.args[0],
                         root.parent / "controller_backups" / "ds4-0123456789abcdef")
        self.assertEqual(rename.call_count, 1)
        self.assertEqual(rename.call_args.args[1], root / "ds4")

    def test_archives_only_after_inventory_and_verifies_content(self):
        root = Path("/data/controllers")
        manifest = {"profile.json": "fingerprint"}
        with (mock.patch.object(controllers.Path, "is_symlink", return_value=False),
              mock.patch.object(controllers.Path, "is_dir", return_value=True),
              mock.patch.object(controllers.Path, "exists", return_value=False),
              mock.patch.object(controllers.Path, "mkdir"),
              mock.patch.object(controllers.os, "chmod"),
              mock.patch.object(controllers.os, "rename") as rename,
              mock.patch.object(controllers, "_sync_directory"),
              mock.patch.object(controllers, "list_controller_profiles",
                                return_value=[{"name": "ds4"}]),
              mock.patch.object(controllers, "_manifest", return_value=manifest)):
            result = controllers.archive_controller_profile(root, "ds4")
        self.assertTrue(result["removed"])
        self.assertEqual(rename.call_count, 1)
        self.assertEqual(rename.call_args.args[0], root / "ds4")
        self.assertEqual(rename.call_args.args[1].parent, root.parent / "controller_backups")

    def test_failed_verification_rolls_archive_back(self):
        root = Path("/data/controllers")
        with (mock.patch.object(controllers.Path, "is_symlink", return_value=False),
              mock.patch.object(controllers.Path, "is_dir", return_value=True),
              mock.patch.object(controllers.Path, "exists", return_value=False),
              mock.patch.object(controllers.Path, "mkdir"),
              mock.patch.object(controllers.os, "chmod"),
              mock.patch.object(controllers.os, "rename") as rename,
              mock.patch.object(controllers, "_sync_directory"),
              mock.patch.object(controllers, "list_controller_profiles",
                                return_value=[{"name": "ds4"}]),
              mock.patch.object(controllers, "_manifest",
                                side_effect=[{"profile.json": "before"},
                                             {"profile.json": "after"}])):
            with self.assertRaises(controllers.ControllerProfilesError):
                controllers.archive_controller_profile(root, "ds4")
        self.assertEqual(rename.call_count, 2)
        self.assertEqual(rename.call_args_list[0].args,
                         tuple(reversed(rename.call_args_list[1].args)))


class AppTests(unittest.TestCase):
    def test_last_rejection_capture_is_full_png_and_only_served_through_ingress(self):
        png = png_fixture()
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            (data / "last-visual-rejection.png").write_bytes(png)
            httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
            httpd.ingress = True
            worker = threading.Thread(target=httpd.serve_forever, daemon=True)
            worker.start()
            url = f"http://127.0.0.1:{httpd.server_port}/diagnostics/last-rejection.png"
            try:
                with (mock.patch.object(server, "RP_DATA", data),
                      mock.patch.object(server, "snapshot", return_value={
                          "console_state": "unknown", "console_ip": "192.168.1.8"})):
                    with urlopen(f"http://127.0.0.1:{httpd.server_port}/", timeout=3) as response:
                        self.assertIn("diagnostics/last-rejection.png", response.read().decode())
                    with urlopen(url, timeout=3) as response:
                        self.assertEqual(response.headers["Content-Type"], "image/png")
                        self.assertEqual(response.read(), png)
                    (data / "last-visual-rejection.png").write_bytes(png[:-8])
                    with self.assertRaises(HTTPError) as truncated:
                        urlopen(url, timeout=3)
                    self.assertEqual(truncated.exception.code, 404)
                    truncated.exception.close()
                    (data / "last-visual-rejection.png").write_bytes(png)
                    duplicate = data / "duplicate.png"
                    duplicate.hardlink_to(data / "last-visual-rejection.png")
                    with self.assertRaises(HTTPError) as linked:
                        urlopen(url, timeout=3)
                    self.assertEqual(linked.exception.code, 404)
                    linked.exception.close()
                    duplicate.unlink()
                    outside = data / "outside.png"
                    outside.write_bytes(png)
                    (data / "last-visual-rejection.png").unlink()
                    (data / "last-visual-rejection.png").symlink_to(outside)
                    with self.assertRaises(HTTPError) as symlink:
                        urlopen(url, timeout=3)
                    self.assertEqual(symlink.exception.code, 404)
                    symlink.exception.close()
                    (data / "last-visual-rejection.png").unlink()
                    if hasattr(os, "mkfifo"):
                        fifo = data / "last-visual-rejection.png"
                        os.mkfifo(fifo)
                        with self.assertRaises(HTTPError) as non_regular:
                            urlopen(url, timeout=3)
                        self.assertEqual(non_regular.exception.code, 404)
                        non_regular.exception.close()
                        fifo.unlink()
                    (data / "last-visual-rejection.png").write_bytes(png)
                    httpd.ingress = False
                    with self.assertRaises(HTTPError) as denied:
                        urlopen(url, timeout=3)
                    self.assertEqual(denied.exception.code, 404)
                    denied.exception.close()
            finally:
                httpd.shutdown()
                httpd.server_close()
                worker.join(timeout=3)

    def test_live_controller_routes_are_local_and_use_one_session(self):
        httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        httpd.ingress = False
        worker = threading.Thread(target=httpd.serve_forever, daemon=True)
        worker.start()
        base = f"http://127.0.0.1:{httpd.server_port}"

        def post(path, data):
            request = Request(base + path, data=json.dumps(data).encode(),
                              headers={"Content-Type": "application/json"})
            with urlopen(request, timeout=3) as response:
                return json.load(response)

        token = "a" * 32
        try:
            with mock.patch.object(server, "configured_ip", return_value="192.168.1.50"), \
                    mock.patch.object(server.ddp, "query",
                                      side_effect=AssertionError("Bluetooth routes must not query DDP")) as ddp_query, \
                    mock.patch.object(server.BLUETOOTH_LIVE, "open", return_value={
                        "session_id": token, "name": "ds4", "type": "dualshock4",
                        "remaining_seconds": 20}) as opened, \
                    mock.patch.object(server.BLUETOOTH_LIVE, "press", return_value={
                        "sent": True, "button": "left", "remaining_seconds": 18}) as pressed, \
                    mock.patch.object(server.BLUETOOTH_LIVE, "close", return_value={
                        "closed": True, "adapter_restored": True}) as closed:
                with self.assertRaises(HTTPError) as mismatch:
                    post("/api/bt/live/open", {"console_ip": "192.168.1.51",
                                                "name": "ds4", "confirmed": True})
                self.assertEqual(mismatch.exception.code, 400)
                mismatch.exception.close()
                opened.assert_not_called()
                session = post("/api/bt/live/open", {"console_ip": "192.168.1.50",
                                                    "name": "ds4", "confirmed": True})
                self.assertEqual(session["session_id"], token)
                self.assertTrue(post("/api/bt/live/press", {"session_id": token,
                                                              "button": "left"})["sent"])
                self.assertTrue(post("/api/bt/live/close", {"session_id": token})["adapter_restored"])
                opened.assert_called_once_with("ds4")
                pressed.assert_called_once_with(token, "left")
                closed.assert_called_once_with(token)
                httpd.ingress = True
                with self.assertRaises(HTTPError) as denied:
                    post("/api/bt/live/press", {"session_id": token, "button": "left"})
                self.assertEqual(denied.exception.code, 403)
                denied.exception.close()
                ddp_query.assert_not_called()
        finally:
            httpd.shutdown()
            httpd.server_close()
            worker.join(timeout=3)

    def test_controller_inventory_and_archive_are_local_only(self):
        httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        httpd.ingress = False
        worker = threading.Thread(target=httpd.serve_forever, daemon=True)
        worker.start()
        base = f"http://127.0.0.1:{httpd.server_port}"
        body = json.dumps({"name": "ds4", "confirmed": True}).encode()
        archive = Request(base + "/api/controllers/archive", data=body,
                          headers={"Content-Type": "application/json"})
        try:
            with mock.patch.object(server, "list_controller_profiles",
                                   return_value=[{"name": "ds4", "type": "dualshock4",
                                                  "format": "ps5ctl", "has_record": True}]):
                with urlopen(base + "/api/controllers", timeout=3) as response:
                    listed = json.load(response)
            self.assertEqual(listed["profiles"][0]["name"], "ds4")
            self.assertNotIn("address", listed["profiles"][0])
            with mock.patch.object(server, "archive_controller_profile",
                                   return_value={"removed": True, "name": "ds4",
                                                 "backup_id": "ds4-0123456789abcdef"}) as moved:
                with urlopen(archive, timeout=3) as response:
                    result = json.load(response)
                self.assertTrue(result["removed"])
                moved.assert_called_once_with(server.CONTROLLER_DATA, "ds4")
            check = Request(base + "/api/controllers/check-backups",
                            data=json.dumps({"backup_ids": ["ds4-0123456789abcdef"]}).encode(),
                            headers={"Content-Type": "application/json"})
            with mock.patch.object(server, "check_controller_backups",
                                   return_value=["ds4"]) as preflight:
                with urlopen(check, timeout=3) as response:
                    checked = json.load(response)
            self.assertEqual(checked["names"], ["ds4"])
            preflight.assert_called_once_with(server.CONTROLLER_DATA,
                                              ["ds4-0123456789abcdef"])
            httpd.ingress = True
            with self.assertRaises(HTTPError) as denied:
                urlopen(archive, timeout=3)
            self.assertEqual(denied.exception.code, 403)
            denied.exception.close()
            with self.assertRaises(HTTPError) as denied:
                urlopen(base + "/api/controllers", timeout=3)
            self.assertEqual(denied.exception.code, 403)
            denied.exception.close()
        finally:
            httpd.shutdown()
            httpd.server_close()
            worker.join(timeout=3)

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
            self.assertEqual(health["version"], "0.3.40")
            for mode in ("on", "rest", "unknown", "not_configured"):
                status = {"console_state": mode, "console_ip": "192.168.1.50" if mode != "not_configured" else None}
                with mock.patch.object(server, "snapshot", return_value=status):
                    with urlopen(base + "/", timeout=3) as response:
                        html = response.read().decode()
                        self.assertIn(server.NAVIGATION_HASH, response.headers["Content-Security-Policy"])
                        self.assertIn(f"<script>{server.NAVIGATION}</script>", html)
                        self.assertEqual('id="detected" data-ip="192.168.1.50"' in html, mode == "on")
                        self.assertIn("Buscar consolas", html)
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

    def test_pairing_endpoint_is_local_only_and_returns_no_credentials(self):
        httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        httpd.ingress = False
        worker = threading.Thread(target=httpd.serve_forever, daemon=True)
        worker.start()
        body = {"console_ip": "192.168.1.8", "profile": "user_7",
                "account_id_b64": "AQIDBAUGBwg=", "pin": "12345678"}
        request = Request(f"http://127.0.0.1:{httpd.server_port}/api/rp/pair",
                          data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
        try:
            with mock.patch.object(server.RemotePlay, "pair",
                                   return_value={"paired": True, "profile": "user_7"}) as pair:
                with urlopen(request, timeout=3) as response:
                    result = json.load(response)
            self.assertEqual(result, {"ok": True, "paired": True, "profile": "user_7"})
            self.assertNotIn(body["pin"], json.dumps(result))
            pair.assert_called_once_with("192.168.1.8", "user_7", "AQIDBAUGBwg=", "12345678", "")
            httpd.ingress = True
            with self.assertRaises(HTTPError) as denied:
                urlopen(request, timeout=3)
            self.assertEqual(denied.exception.code, 403)
            denied.exception.close()
        finally:
            httpd.shutdown()
            httpd.server_close()
            worker.join(timeout=3)

    def test_wake_endpoint_returns_only_verified_state_and_is_local_only(self):
        httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        httpd.ingress = False
        worker = threading.Thread(target=httpd.serve_forever, daemon=True)
        worker.start()
        request = Request(f"http://127.0.0.1:{httpd.server_port}/api/rp/wake",
                          data=json.dumps({"console_ip": "192.168.1.8",
                                           "profile": "user_7"}).encode())
        try:
            with mock.patch.object(server.RemotePlay, "wake_from_rest",
                                   return_value={"on": True, "source": "remote_play_wake"}) as wake:
                with urlopen(request, timeout=3) as response:
                    result = json.load(response)
            self.assertEqual(result, {"ok": True, "on": True,
                                      "source": "remote_play_wake"})
            wake.assert_called_once_with("192.168.1.8", "user_7")
            httpd.ingress = True
            with self.assertRaises(HTTPError) as denied:
                urlopen(request, timeout=3)
            self.assertEqual(denied.exception.code, 403)
            denied.exception.close()
        finally:
            httpd.shutdown()
            httpd.server_close()
            worker.join(timeout=3)

    def test_remote_play_verify_rejects_other_console_and_ingress(self):
        httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        httpd.ingress = False
        worker = threading.Thread(target=httpd.serve_forever, daemon=True)
        worker.start()
        url = f"http://127.0.0.1:{httpd.server_port}/api/rp/verify"
        def request(console_ip):
            return Request(url, data=json.dumps({"console_ip": console_ip,
                "profile": "user_7", "language": "spa"}).encode())
        try:
            with (mock.patch.object(server, "configured_ip", return_value="192.168.1.8"),
                  mock.patch.object(server.RemotePlay, "verify_session",
                                    return_value={"verified": True, "profile": "user_7"}) as verify):
                with self.assertRaises(HTTPError) as mismatch:
                    urlopen(request("192.168.1.9"), timeout=3)
                self.assertEqual(mismatch.exception.code, 400)
                mismatch.exception.close()
                verify.assert_not_called()
                with urlopen(request("192.168.1.8"), timeout=3) as response:
                    result = json.load(response)
                self.assertEqual(result, {"ok": True, "verified": True,
                                          "profile": "user_7"})
                verify.assert_called_once_with("192.168.1.8", "user_7", "spa", None)
                httpd.ingress = True
                with self.assertRaises(HTTPError) as denied:
                    urlopen(request("192.168.1.8"), timeout=3)
                self.assertEqual(denied.exception.code, 403)
                denied.exception.close()
        finally:
            httpd.shutdown()
            httpd.server_close()
            worker.join(timeout=3)

    def test_bluetooth_start_retries_recovery_notice_once_and_confirms_remote_play(self):
        httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        httpd.ingress = False
        worker = threading.Thread(target=httpd.serve_forever, daemon=True)
        worker.start()
        url = f"http://127.0.0.1:{httpd.server_port}/api/bt/start"
        body = {"console_ip": "192.168.1.8", "name": "DS4.Main",
                "profile": "user_7", "title": None, "language": "spa"}
        try:
            with (mock.patch.object(server, "configured_ip", return_value="192.168.1.8"),
                  mock.patch.object(server.BLUETOOTH_POWER, "start", return_value={
                      "on": True, "source": "bluetooth_wake", "controller": "DS4.Main"}) as start,
                  mock.patch.object(server.BLUETOOTH_POWER,
                                    "dismiss_recovery_notice", return_value={"cross_sent": True}) as cross,
                  mock.patch.object(server.RemotePlay, "confirm_home", side_effect=[
                      server.RemotePlayActionError("Console login screen", "no_session"),
                      {"confirmed": True}]) as home):
                with urlopen(Request(url, data=json.dumps(body).encode()), timeout=3) as response:
                    result = json.load(response)
            self.assertTrue(result["remote_play_confirmed"])
            self.assertFalse(result["application_opened"])
            start.assert_called_once_with("192.168.1.8", "DS4.Main")
            cross.assert_called_once_with("DS4.Main")
            self.assertEqual(home.call_count, 2)
            httpd.ingress = True
            with self.assertRaises(HTTPError) as denied:
                urlopen(Request(url, data=json.dumps(body).encode()), timeout=3)
            self.assertEqual(denied.exception.code, 403)
            denied.exception.close()
        finally:
            httpd.shutdown()
            httpd.server_close()
            worker.join(timeout=3)

    def test_bluetooth_start_opens_selected_application_in_app_mode(self):
        httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        httpd.ingress = False
        worker = threading.Thread(target=httpd.serve_forever, daemon=True)
        worker.start()
        url = f"http://127.0.0.1:{httpd.server_port}/api/bt/start"
        body = {"console_ip": "192.168.1.8", "name": "DS4.Main",
                "profile": "user_7", "title": "YouTube", "category": "app",
                "language": "spa"}
        try:
            with (mock.patch.object(server, "configured_ip", return_value="192.168.1.8"),
                  mock.patch.object(server.BLUETOOTH_POWER, "start", return_value={
                      "on": True, "source": "bluetooth_wake", "controller": "DS4.Main"}),
                  mock.patch.object(server.RemotePlay, "open_title", return_value={
                      "confirmed": True}) as opened):
                with urlopen(Request(url, data=json.dumps(body).encode()), timeout=3) as response:
                    result = json.load(response)
            self.assertTrue(result["application_opened"])
            opened.assert_called_once_with("192.168.1.8", "user_7", "YouTube", "spa",
                                           category="app")
        finally:
            httpd.shutdown()
            httpd.server_close()
            worker.join(timeout=3)

    def test_bluetooth_start_logs_safe_remote_play_failure_stage(self):
        httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        httpd.ingress = False
        worker = threading.Thread(target=httpd.serve_forever, daemon=True)
        worker.start()
        url = f"http://127.0.0.1:{httpd.server_port}/api/bt/start"
        body = {"console_ip": "192.168.1.8", "name": "DS4.Main",
                "profile": "user_7", "title": "YouTube", "category": "app",
                "language": "spa"}
        try:
            with (mock.patch.object(server, "configured_ip", return_value="192.168.1.8"),
                  mock.patch.object(server.BLUETOOTH_POWER, "start", return_value={
                      "on": True, "source": "bluetooth_wake", "controller": "DS4.Main"}),
                  mock.patch.object(server.RemotePlay, "open_title", side_effect=
                                    server.RemotePlayActionError("Untrusted raw detail", "failed"))):
                with self.assertLogs("ps5_connect.host", level="WARNING") as captured:
                    with self.assertRaises(HTTPError) as failure:
                        urlopen(Request(url, data=json.dumps(body).encode()), timeout=3)
                self.assertEqual(failure.exception.code, 400)
                failure.exception.close()
            messages = "\n".join(captured.output)
            self.assertIn("stage=remote_play_open", messages)
            self.assertIn("reason=failed", messages)
            self.assertNotIn("Untrusted raw detail", messages)
        finally:
            httpd.shutdown()
            httpd.server_close()
            worker.join(timeout=3)

    def test_bluetooth_start_logs_safe_bluetooth_failure_stage(self):
        httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        httpd.ingress = False
        worker = threading.Thread(target=httpd.serve_forever, daemon=True)
        worker.start()
        url = f"http://127.0.0.1:{httpd.server_port}/api/bt/start"
        body = {"console_ip": "192.168.1.8", "name": "DS4.Main",
                "profile": "user_7", "title": "YouTube", "category": "app",
                "language": "spa"}
        try:
            with (mock.patch.object(server, "configured_ip", return_value="192.168.1.8"),
                  mock.patch.object(server.BLUETOOTH_POWER, "start", side_effect=
                                    bluetooth_power.BluetoothPowerError("Private Bluetooth detail"))):
                with self.assertLogs("ps5_connect.host", level="WARNING") as captured:
                    with self.assertRaises(HTTPError) as failure:
                        urlopen(Request(url, data=json.dumps(body).encode()), timeout=3)
                self.assertEqual(failure.exception.code, 400)
                failure.exception.close()
            messages = "\n".join(captured.output)
            self.assertIn("stage=bluetooth_wake", messages)
            self.assertIn("reason=bluetooth_failed", messages)
            self.assertNotIn("Private Bluetooth detail", messages)
        finally:
            httpd.shutdown()
            httpd.server_close()
            worker.join(timeout=3)

    def test_scanned_title_open_uses_saved_position_and_is_local_only(self):
        httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        httpd.ingress = False
        worker = threading.Thread(target=httpd.serve_forever, daemon=True)
        worker.start()
        url = f"http://127.0.0.1:{httpd.server_port}/api/rp/open"
        body = {"console_ip": "192.168.1.8", "profile": "user_7",
                "title_id": "RPMD00002", "title_name": "Media One"}
        try:
            with (mock.patch.object(server, "configured_ip", return_value="192.168.1.8"),
                  mock.patch.object(server.SLOW_LIBRARY, "resolve_title", return_value={
                      "category": "media", "index": 2, "name": "Media One"}) as resolved,
                  mock.patch.object(server.RemotePlay, "open_title", return_value={
                      "confirmed": True}) as opened):
                with urlopen(Request(url, data=json.dumps(body).encode()), timeout=3) as response:
                    result = json.load(response)
            self.assertEqual(result["title_id"], "RPMD00002")
            self.assertTrue(result["confirmed"])
            resolved.assert_called_once_with("user_7", "192.168.1.8",
                                             "RPMD00002", "Media One")
            opened.assert_called_once_with("192.168.1.8", "user_7", "Media One",
                                           "eng", category="media", index=2)
            httpd.ingress = True
            with self.assertRaises(HTTPError) as denied:
                urlopen(Request(url, data=json.dumps(body).encode()), timeout=3)
            self.assertEqual(denied.exception.code, 403)
            denied.exception.close()
        finally:
            httpd.shutdown()
            httpd.server_close()
            worker.join(timeout=3)

    def test_lab_import_requires_confirmation_and_stays_local(self):
        httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        httpd.ingress = False
        worker = threading.Thread(target=httpd.serve_forever, daemon=True)
        worker.start()
        base = f"http://127.0.0.1:{httpd.server_port}/api/controllers/lab"
        try:
            with mock.patch.object(server, "available_lab_profiles", return_value=[
                    {"name": "ds4", "type": "dualshock4"}]):
                with urlopen(base, timeout=3) as response:
                    self.assertEqual(json.load(response)["profiles"][0]["name"], "ds4")
            with mock.patch.object(server, "import_lab_profile", return_value={
                    "imported": True, "name": "ds4", "type": "dualshock4"}) as imported:
                with self.assertRaises(HTTPError) as denied:
                    urlopen(Request(base + "/import", data=b'{"name":"ds4"}'), timeout=3)
                self.assertEqual(denied.exception.code, 400)
                denied.exception.close()
                imported.assert_not_called()
                with urlopen(Request(base + "/import", data=b'{"name":"ds4","confirmed":true}'),
                             timeout=3) as response:
                    self.assertTrue(json.load(response)["imported"])
                imported.assert_called_once_with(server.CONTROLLER_DATA.parent, "ds4")
            httpd.ingress = True
            with self.assertRaises(HTTPError) as denied:
                urlopen(base, timeout=3)
            self.assertEqual(denied.exception.code, 403)
            denied.exception.close()
        finally:
            httpd.shutdown()
            httpd.server_close()
            worker.join(timeout=3)

    def test_removal_requires_confirmation_and_returns_backup_reference(self):
        httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        httpd.ingress = False
        worker = threading.Thread(target=httpd.serve_forever, daemon=True)
        worker.start()
        url = f"http://127.0.0.1:{httpd.server_port}/api/rp/remove"
        try:
            with mock.patch.object(server.RemotePlay, "remove",
                                   return_value={"removed": True, "profile": "old",
                                                 "backup_id": "credentials-1234"}) as remove:
                request = Request(url, data=json.dumps({"profile": "old"}).encode())
                with self.assertRaises(HTTPError) as denied:
                    urlopen(request, timeout=3)
                self.assertEqual(denied.exception.code, 400)
                denied.exception.close()
                remove.assert_not_called()
                request = Request(url, data=json.dumps({"profile": "old", "confirmed": True}).encode())
                with urlopen(request, timeout=3) as response:
                    result = json.load(response)
                self.assertEqual(result, {"ok": True, "removed": True,
                                          "profile": "old", "backup_id": "credentials-1234"})
                remove.assert_called_once_with("old")
        finally:
            httpd.shutdown()
            httpd.server_close()
            worker.join(timeout=3)

    def test_full_reset_and_restore_require_confirmation(self):
        httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        httpd.ingress = False
        worker = threading.Thread(target=httpd.serve_forever, daemon=True)
        worker.start()
        base = f"http://127.0.0.1:{httpd.server_port}/api/rp"
        try:
            with mock.patch.object(server.RemotePlay, "clear_all",
                                   return_value={"reset": True, "profiles_removed": 2,
                                                 "backup_id": "credentials-0123456789abcdef"}) as clear:
                request = Request(base + "/reset", data=b"{}")
                with self.assertRaises(HTTPError) as denied:
                    urlopen(request, timeout=3)
                denied.exception.close()
                clear.assert_not_called()
                request = Request(base + "/reset", data=b'{"confirmed":true}')
                with urlopen(request, timeout=3) as response:
                    result = json.load(response)
                self.assertEqual(result["profiles_removed"], 2)
            with mock.patch.object(server.RemotePlay, "restore",
                                   return_value={"restored": True,
                                                 "backup_id": "credentials-0123456789abcdef",
                                                 "previous_backup_id": None}) as restore:
                body = {"confirmed": True, "backup_id": "credentials-0123456789abcdef"}
                request = Request(base + "/restore", data=json.dumps(body).encode())
                with urlopen(request, timeout=3) as response:
                    result = json.load(response)
                self.assertTrue(result["restored"])
                restore.assert_called_once_with(body["backup_id"])
        finally:
            httpd.shutdown()
            httpd.server_close()
            worker.join(timeout=3)


class SlowLibraryTests(unittest.TestCase):
    def test_launch_requires_confirmed_saved_title_and_matching_name(self):
        scanner = library_scan.SlowLibrary(Path("/data/remote_play"), "/usr/local/bin/rp")
        catalog = {"complete": True, "titles": [
            {"category": "game", "index": 7, "name": "Game One", "certain": True},
            {"category": "media", "index": 2, "name": "Media One", "certain": False}]}
        with mock.patch.object(scanner, "titles", return_value=catalog):
            self.assertEqual(scanner.resolve_title("profile", "192.168.1.60",
                                                   "RPGM00007", "Game One"),
                             {"category": "game", "index": 7, "name": "Game One"})
            for title_id, name in (("RPGM00007", "Other Game"),
                                   ("RPMD00002", "Media One"),
                                   ("RPGM00008", "Game One")):
                with self.subTest(title_id=title_id, name=name):
                    with self.assertRaises(library_scan.RemotePlayError):
                        scanner.resolve_title("profile", "192.168.1.60",
                                              title_id, name)

    def test_accepts_complete_rp_inventory_and_rejects_missing_place(self):
        first = {"category": "game", "index": 1, "name": "Game One",
                 "certain": True, "cover": "game-001.png"}
        second = {**first, "index": 2, "name": "Game Two",
                  "cover": "game-002.png"}
        self.assertEqual(library_scan.parse_titles(
            json.dumps(first) + "\n" + json.dumps(second), "game"), [first, second])
        second["index"] = 3
        with self.assertRaises(library_scan.RemotePlayError):
            library_scan.parse_titles(
                json.dumps(first) + "\n" + json.dumps(second), "game")

    def test_saved_inventory_cannot_be_used_for_another_console(self):
        saved = json.dumps({"console_ip": "192.168.1.60", "titles": []})
        scanner = library_scan.SlowLibrary(Path("/data/remote_play"), "/usr/local/bin/rp")
        with (mock.patch.object(Path, "is_symlink", return_value=False),
              mock.patch.object(Path, "stat", return_value=SimpleNamespace(
                  st_mode=stat.S_IFREG, st_size=len(saved))),
              mock.patch.object(Path, "read_text", return_value=saved)):
            with self.assertRaises(library_scan.RemotePlayError):
                scanner.titles("profile", "192.168.1.61")
            self.assertEqual(scanner.titles("profile", "192.168.1.60"),
                             {"titles": [], "complete": True})


class RemotePlayControlTests(unittest.TestCase):
    def test_scanned_media_uses_verified_category_and_position(self):
        client = server.RemotePlay(Path("/data/remote_play"), "/usr/local/bin/rp")
        remote = sys.modules[server.RemotePlay.__module__]
        with (mock.patch.object(client, "profiles", return_value=["profile"]),
              mock.patch.object(Path, "is_symlink", return_value=False),
              mock.patch.object(Path, "open", mock.mock_open()),
              mock.patch.object(remote.fcntl, "flock"),
              mock.patch.object(remote.subprocess, "run", return_value=SimpleNamespace(
                  returncode=0, stderr="")) as run):
            self.assertTrue(client.open_title("192.168.1.60", "profile", "Media One",
                                              "eng", category="media", index=2)["confirmed"])
        self.assertEqual(run.call_args.args[0][-4:],
                         ["open", "media", "Media One", "@2"])

    def test_recovery_notice_is_classified_for_a_single_retry(self):
        client = server.RemotePlay(Path("/data/remote_play"), "/usr/local/bin/rp")
        remote = sys.modules[server.RemotePlay.__module__]
        with (mock.patch.object(client, "profiles", return_value=["profile"]),
              mock.patch.object(Path, "is_symlink", return_value=False),
              mock.patch.object(Path, "open", mock.mock_open()),
              mock.patch.object(remote.fcntl, "flock"),
              mock.patch.object(remote.subprocess,
                                "run", return_value=SimpleNamespace(
                                    returncode=1, stderr="rp: la consola no abrió la sesión"))):
            with self.assertRaises(server.RemotePlayActionError) as denied:
                client.confirm_home("192.168.1.60", "profile", "spa")
        self.assertEqual(denied.exception.code, "no_session")

    def test_title_open_uses_paired_profile_and_literal_title(self):
        client = server.RemotePlay(Path("/data/remote_play"), "/usr/local/bin/rp")
        remote = sys.modules[server.RemotePlay.__module__]
        with (mock.patch.object(client, "profiles", return_value=["profile"]),
              mock.patch.object(Path, "is_symlink", return_value=False),
              mock.patch.object(Path, "open", mock.mock_open()),
              mock.patch.object(remote.fcntl, "flock"),
              mock.patch.object(remote.subprocess, "run", return_value=SimpleNamespace(
                  returncode=0, stderr="")) as run):
            self.assertTrue(client.open_title("192.168.1.60", "profile", "Game One")["confirmed"])
        self.assertEqual(run.call_args.args[0], ["/usr/local/bin/rp", "-v", "--host",
                                                   "192.168.1.60", "profile", "open", "game", "Game One"])


if __name__ == "__main__":
    unittest.main()
