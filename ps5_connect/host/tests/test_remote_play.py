"""Offline checks for local Remote Play registration and data handling."""

import io
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import ddp
import remote_play


ACCOUNT = "AQIDBAUGBwg="


class RemotePlayTests(unittest.TestCase):
    def test_non_open_remote_play_actions_keep_the_short_process_timeout(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp) / "remote_play"
            data.mkdir()
            client = remote_play.RemotePlay(data)
            with (mock.patch.object(client, "profiles", return_value=["user_7"]),
                  mock.patch.object(remote_play.fcntl, "flock"),
                  mock.patch.object(remote_play.subprocess, "run",
                                    return_value=subprocess.CompletedProcess([], 0, "", "")) as run):
                client.verify_session("192.168.1.8", "user_7")
                self.assertEqual(run.call_args.kwargs["timeout"], 90)
                client.confirm_home("192.168.1.8", "user_7")
                self.assertEqual(run.call_args.kwargs["timeout"], 90)

    def test_verify_reports_final_failure_instead_of_transient_retry(self):
        retry = "rp: no respondió a la solicitud de sesión; reintento en 3 s\n"
        self.assertEqual(remote_play.session_failure(retry + "rp: no conectó"), "connect_failed")
        self.assertEqual(remote_play.session_failure(
            retry + "chiaki E: Failed to receive session request response"), "no_answer")
        with self.assertLogs("ps5_connect.host", level="WARNING") as logs:
            code = remote_play.session_failure(
                retry + "chiaki E: Reported Application Reason: 0x80100000 (private)\n"
                "rp: no respondió a la solicitud de sesión")
        self.assertEqual(code, "request_rejected")
        self.assertNotIn("private", str(logs.output))

    def test_verify_edited_code_uses_stdin_and_reports_only_safe_reason(self):
        client = remote_play.RemotePlay(Path("/nonexistent/ps5-connect-test"))
        with (mock.patch.object(client, "profiles", return_value=["user_7"]),
              mock.patch.object(Path, "open", mock.mock_open()),
              mock.patch.object(remote_play.fcntl, "flock"),
              mock.patch.object(subprocess, "run") as run):
            run.return_value = SimpleNamespace(returncode=1, stderr="no aceptó ese código 0421")
            with self.assertRaises(remote_play.RemotePlayActionError) as rejected:
                client.verify_session("192.168.1.8", "user_7", passcode="0421")
            self.assertEqual(rejected.exception.code, "passcode_rejected")
            self.assertNotIn("0421", str(rejected.exception))
            self.assertEqual(run.call_args.kwargs["input"], "0421\n")
            self.assertNotIn("0421", str(run.call_args.args))
            self.assertNotIn("0421", str(run.call_args.kwargs["env"]))
            run.return_value.stderr = "el perfil tiene código de acceso y no se ingresó uno válido"
            with self.assertRaises(remote_play.RemotePlayActionError) as missing:
                client.verify_session("192.168.1.8", "user_7")
            self.assertEqual(missing.exception.code, "passcode_required")
            self.assertEqual(run.call_args.kwargs["stdin"], subprocess.DEVNULL)
            with self.assertRaises(remote_play.RemotePlayError):
                client.verify_session("192.168.1.8", "user_7", passcode="12345678")
            self.assertEqual(run.call_count, 2)

    def test_verify_saved_session_sends_no_button(self):
        client = remote_play.RemotePlay(Path("/nonexistent/ps5-connect-test"))
        with mock.patch.object(client, "_control", return_value={"confirmed": True}) as control:
            result = client.verify_session("192.168.1.8", "user_7", "spa")
        self.assertEqual(result, {"verified": True, "profile": "user_7"})
        control.assert_called_once_with("192.168.1.8", "user_7", "200ms", None, "spa", passcode=None)
        with mock.patch.object(client, "_control", return_value={"confirmed": False}):
            with self.assertRaisesRegex(remote_play.RemotePlayError, "not confirmed"):
                client.verify_session("192.168.1.8", "user_7")

    def test_open_title_accepts_application_mode_for_row_search(self):
        client = remote_play.RemotePlay(Path("/nonexistent/ps5-connect-test"))
        with mock.patch.object(client, "_control", return_value={"confirmed": True}) as control:
            result = client.open_title("192.168.1.8", "user_7", "YouTube", "spa",
                                       category="app")
        self.assertTrue(result["confirmed"])
        control.assert_called_once_with("192.168.1.8", "user_7", "open", "YouTube", "spa",
                                        category="app", index=None)

    def test_open_youtube_passes_both_artwork_signatures_to_row_and_library_matchers(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            y2jb = root / "PPSA01650-y2jb.png"
            youtube = root / "youtube.png"
            y2jb.write_bytes(b"Y2JB fixture" * 8)
            youtube.write_bytes(b"YouTube fixture" * 8)
            alternates = (y2jb, youtube)
            data = root / "data"
            data.mkdir()
            client = remote_play.RemotePlay(data)
            for category in ("media", "app"):
                with self.subTest(category=category):
                    with (mock.patch.object(remote_play, "YOUTUBE_ICON_PATHS", alternates),
                          mock.patch.object(client, "profiles", return_value=["user_7"]),
                          mock.patch.object(remote_play.fcntl, "flock"),
                          mock.patch.object(remote_play.subprocess, "run",
                                            return_value=subprocess.CompletedProcess([], 0, "", "")) as run):
                        result = client.open_title("192.168.1.8", "user_7", "YouTube", "spa",
                                                   category=category, index=7)
                    self.assertTrue(result["confirmed"])
                    expected = "\n".join(map(str, alternates))
                    self.assertEqual(run.call_args.kwargs["env"]["RP_ROW_ALT_COVER"], expected)
                    self.assertEqual(run.call_args.kwargs["env"]["RP_LIBRARY_ALT_COVER"], expected)

    def test_open_youtube_logs_matched_signature_and_navigation_route(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            y2jb = root / "PPSA01650-y2jb.png"
            youtube = root / "youtube.png"
            y2jb.write_bytes(b"Y2JB fixture" * 8)
            youtube.write_bytes(b"YouTube fixture" * 8)
            data = root / "data"
            data.mkdir()
            client = remote_play.RemotePlay(data)
            traces = (
                ("fila", "alt1", y2jb.stem),
                ("biblioteca", "alt2", youtube.stem),
            )
            for route, signature, expected_art in traces:
                report = f"PS5_CONNECT_MATCH route={route} signature={signature}\n"
                with self.subTest(route=route, signature=signature):
                    with (mock.patch.object(remote_play, "YOUTUBE_ICON_PATHS", (y2jb, youtube)),
                          mock.patch.object(client, "profiles", return_value=["user_7"]),
                          mock.patch.object(remote_play.fcntl, "flock"),
                          mock.patch.object(remote_play.subprocess, "run",
                                            return_value=subprocess.CompletedProcess(
                                                [], 0, "", report))):
                        with self.assertLogs("ps5_connect.host", level="INFO") as captured:
                            client.open_title("192.168.1.8", "user_7", "YouTube", "spa",
                                              category="media")
                    self.assertIn(f"route={route} artwork={expected_art}",
                                  "\n".join(record.getMessage() for record in captured.records))

    def test_open_youtube_logs_match_even_when_remote_play_fails_without_leaking_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            y2jb = root / "PPSA01650-y2jb.png"
            youtube = root / "youtube.png"
            y2jb.write_bytes(b"Y2JB fixture" * 8)
            youtube.write_bytes(b"YouTube fixture" * 8)
            data = root / "data"
            data.mkdir()
            client = remote_play.RemotePlay(data)
            report = ("PS5_CONNECT_MATCH route=fila signature=alt2\n"
                      "chiaki E: private pairing detail\n")
            with (mock.patch.object(remote_play, "YOUTUBE_ICON_PATHS", (y2jb, youtube)),
                  mock.patch.object(client, "profiles", return_value=["user_7"]),
                  mock.patch.object(remote_play.fcntl, "flock"),
                  mock.patch.object(remote_play.subprocess, "run",
                                    return_value=subprocess.CompletedProcess([], 1, "", report))):
                with self.assertLogs("ps5_connect.host", level="INFO") as captured:
                    with self.assertRaises(remote_play.RemotePlayActionError):
                        client.open_title("192.168.1.8", "user_7", "YouTube", "spa",
                                          category="media")
            messages = "\n".join(record.getMessage() for record in captured.records)
            self.assertIn("route=fila artwork=youtube", messages)
            self.assertNotIn("private pairing detail", messages)

    def test_open_logs_only_allowlisted_trace_events_on_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "data"
            data.mkdir()
            client = remote_play.RemotePlay(data)
            report = (
                "PS5_CONNECT_TRACE stage=frame_stability reason=deadline_expired count=3\n"
                "PS5_CONNECT_TRACE stage=selection_row reason=unconfirmed count=1\n"
                "PS5_CONNECT_TRACE stage=title_search reason=row_unavailable count=0\n"
                "PS5_CONNECT_TRACE stage=frame_stability reason=private_detail count=9\n"
                "chiaki E: private pairing detail\n"
            )
            with (mock.patch.object(client, "profiles", return_value=["user_7"]),
                  mock.patch.object(remote_play.fcntl, "flock"),
                  mock.patch.object(remote_play.subprocess, "run",
                                    return_value=subprocess.CompletedProcess([], 1, "", report))):
                with self.assertLogs("ps5_connect.host", level="INFO") as captured:
                    with self.assertRaises(remote_play.RemotePlayActionError):
                        client.open_title("192.168.1.8", "user_7", "YouTube", "spa",
                                          category="media")
            messages = "\n".join(record.getMessage() for record in captured.records)
            self.assertIn("stage=frame_stability reason=deadline_expired count=3", messages)
            self.assertIn("stage=selection_row reason=unconfirmed count=1", messages)
            self.assertIn("stage=title_search reason=row_unavailable count=0", messages)
            self.assertNotIn("stage=open_row reason=tap_requested", messages)
            self.assertNotIn("private_detail", messages)
            self.assertNotIn("private pairing detail", messages)

    def test_safe_trace_events_accept_only_known_stage_reasons(self):
        report = (
            "PS5_CONNECT_TRACE stage=open_row reason=tap_requested count=1\n"
            "PS5_CONNECT_TRACE stage=frame_stability reason=deadline_expired count=3\n"
            "PS5_CONNECT_TRACE stage=frame_stability reason=roi_changed count=2\n"
            "PS5_CONNECT_TRACE stage=frame_stability reason=overlay_cleared count=2\n"
            "PS5_CONNECT_TRACE stage=frame_stability reason=private_detail count=9\n"
            "PS5_CONNECT_TRACE stage=unknown reason=tap_requested count=1\n"
            "PS5_CONNECT_TRACE stage=open_row reason=tap_requested count=9999999\n"
            "private pairing detail\n"
        )
        self.assertEqual(remote_play.safe_trace_events(report), [
            "PS5_CONNECT_TRACE stage=open_row reason=tap_requested count=1",
            "PS5_CONNECT_TRACE stage=frame_stability reason=deadline_expired count=3",
            "PS5_CONNECT_TRACE stage=frame_stability reason=roi_changed count=2",
        ])

    def test_open_timeout_logs_allowlisted_partial_trace_without_private_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp) / "remote_play"
            data.mkdir()
            client = remote_play.RemotePlay(data)
            partial = ("PS5_CONNECT_TRACE stage=selection_row reason=unconfirmed count=1\n"
                       "private pairing detail\n").encode()
            timeout = subprocess.TimeoutExpired(["rp"], 240, stderr=partial)
            with (mock.patch.object(client, "profiles", return_value=["user_7"]),
                  mock.patch.object(remote_play.fcntl, "flock"),
                  mock.patch.object(remote_play.subprocess, "run", side_effect=timeout)):
                with self.assertLogs("ps5_connect.host", level="INFO") as captured:
                    with self.assertRaises(remote_play.RemotePlayActionError):
                        client.open_title("192.168.1.8", "user_7", "YouTube", "spa",
                                          category="media")
            messages = "\n".join(record.getMessage() for record in captured.records)
            self.assertIn("stage=selection_row reason=unconfirmed count=1", messages)
            self.assertIn("timed out", messages)
            self.assertNotIn("private pairing detail", messages)

    def test_open_passes_fixed_rejection_capture_path_to_remote_play(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "remote_play"
            data.mkdir()
            client = remote_play.RemotePlay(data)
            with (mock.patch.object(client, "profiles", return_value=["user_7"]),
                  mock.patch.object(remote_play.fcntl, "flock"),
                  mock.patch.object(remote_play.subprocess, "run",
                                    return_value=subprocess.CompletedProcess([], 0, "", "")) as run):
                client.open_title("192.168.1.8", "user_7", "YouTube", "spa",
                                  category="media")
            self.assertEqual(run.call_args.kwargs["env"]["RP_REJECTION_CAPTURE_PATH"],
                             str(data / "last-visual-rejection.png"))
            self.assertEqual(run.call_args.kwargs["timeout"], 240)

    def test_alternate_youtube_icon_is_not_used_for_other_titles_or_categories(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            icon = root / "PPSA01650-y2jb.png"
            icon.write_bytes(b"Y2JB fixture" * 8)
            data = root / "data"
            data.mkdir()
            client = remote_play.RemotePlay(data)
            for title, category in (("YouTube Max’d", "media"), ("YouTube", "game"),
                                    ("Autoloader", "app")):
                with self.subTest(title=title, category=category):
                    with (mock.patch.object(remote_play, "YOUTUBE_ICON_PATHS", (icon,)),
                          mock.patch.object(client, "profiles", return_value=["user_7"]),
                          mock.patch.object(remote_play.fcntl, "flock"),
                          mock.patch.object(remote_play.subprocess, "run",
                                            return_value=subprocess.CompletedProcess([], 0, "", "")) as run):
                        client.open_title("192.168.1.8", "user_7", title, "spa",
                                          category=category, index=7)
                    self.assertNotIn("RP_ROW_ALT_COVER", run.call_args.kwargs["env"])
                    self.assertNotIn("RP_LIBRARY_ALT_COVER", run.call_args.kwargs["env"])

    def test_youtube_without_cached_icon_keeps_the_single_saved_reference(self):
        with mock.patch.object(remote_play, "YOUTUBE_ICON_PATHS",
                               (Path("/no-such-ha-config/youtube.png"),)):
            self.assertEqual(remote_play.alternate_row_covers("YouTube", "media"), [])

    def test_identical_ps5upload_and_backup_images_are_only_one_signature(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            backup = root / "PPSA01650-y2jb.png"
            current = root / "PPSA01650.png"
            youtube = root / "youtube.png"
            backup.write_bytes(b"same Y2JB image" * 8)
            current.write_bytes(backup.read_bytes())
            youtube.write_bytes(b"different YouTube logo" * 8)
            with mock.patch.object(remote_play, "YOUTUBE_ICON_PATHS",
                                   (backup, current, youtube)):
                self.assertEqual(remote_play.alternate_row_covers("YouTube", "media"),
                                 [str(backup), str(youtube)])

    def test_youtube_alternate_sources_include_preserved_and_standard_logos(self):
        self.assertEqual(remote_play.YOUTUBE_ICON_PATHS, (
            Path("/homeassistant/www/ps5_connect/PPSA01650-y2jb.png"),
            Path("/homeassistant/www/ps5_connect/PPSA01650.png"),
            Path(__file__).resolve().parents[1] / "assets" / "youtube.png",
        ))

    def test_wake_packet_uses_decimal_credential_and_one_target(self):
        with mock.patch.object(ddp.socket, "socket") as socket:
            ddp.wake("192.168.1.8", 0x1234)
        packet, target = socket.return_value.__enter__.return_value.sendto.call_args.args
        self.assertEqual(target, ("192.168.1.8", 9302))
        self.assertIn(b"user-credential:4660\n", packet)
        self.assertIn(b"WAKEUP * HTTP/1.1\n", packet)

    def test_wake_from_rest_verifies_on_without_exposing_key(self):
        client = remote_play.RemotePlay(Path("/nonexistent/ps5-connect-test"))
        key = "3132333441424344" + "00" * 8
        line = "user_7 " + ACCOUNT + " " + key + " " + "b" * 32 + "\n"
        with (mock.patch.object(Path, "is_symlink", return_value=False),
              mock.patch.object(Path, "stat", return_value=SimpleNamespace(
                  st_mode=stat.S_IFREG | 0o600, st_size=len(line))),
              mock.patch.object(Path, "read_text", return_value=line),
              mock.patch.object(remote_play.ddp, "state", side_effect=["rest", "on"]) as state,
              mock.patch.object(remote_play.ddp, "wake") as wake,
              mock.patch.object(remote_play.time, "sleep")):
            result = client.wake_from_rest("192.168.1.8", "user_7")
        self.assertEqual(result, {"on": True, "source": "remote_play_wake"})
        wake.assert_called_once_with("192.168.1.8", int("1234ABCD", 16))
        self.assertEqual(state.call_count, 2)
        self.assertNotIn(key, str(result))

    def test_wake_refuses_console_without_rest_state(self):
        client = remote_play.RemotePlay(Path("/nonexistent/ps5-connect-test"))
        with (mock.patch.object(client, "_wake_credential", return_value=1234),
              mock.patch.object(remote_play.ddp, "state", return_value="unknown"),
              mock.patch.object(remote_play.ddp, "wake") as wake):
            with self.assertRaisesRegex(remote_play.RemotePlayError, "rest mode"):
                client.wake_from_rest("192.168.1.8", "user_7")
        wake.assert_not_called()

    def test_wake_already_on_does_not_send_packet(self):
        client = remote_play.RemotePlay(Path("/nonexistent/ps5-connect-test"))
        with (mock.patch.object(client, "_wake_credential", return_value=1234),
              mock.patch.object(remote_play.ddp, "state", return_value="on"),
              mock.patch.object(remote_play.ddp, "wake") as wake):
            self.assertEqual(client.wake_from_rest("192.168.1.8", "user_7"),
                             {"on": True, "source": "already_on"})
        wake.assert_not_called()

    def test_wake_timeout_never_reports_success(self):
        client = remote_play.RemotePlay(Path("/nonexistent/ps5-connect-test"))
        with (mock.patch.object(client, "_wake_credential", return_value=1234),
              mock.patch.object(remote_play.ddp, "state", return_value="rest"),
              mock.patch.object(remote_play.ddp, "wake") as wake,
              mock.patch.object(remote_play.time, "monotonic", side_effect=[0, 46])):
            with self.assertRaisesRegex(remote_play.RemotePlayError, "did not turn on"):
                client.wake_from_rest("192.168.1.8", "user_7")
        wake.assert_called_once()

    def test_wake_rejects_invalid_saved_credential(self):
        client = remote_play.RemotePlay(Path("/nonexistent/ps5-connect-test"))
        line = "user_7 " + ACCOUNT + " " + "ab" * 16 + " " + "b" * 32 + "\n"
        with (mock.patch.object(Path, "is_symlink", return_value=False),
              mock.patch.object(Path, "stat", return_value=SimpleNamespace(
                  st_mode=stat.S_IFREG | 0o600, st_size=len(line))),
              mock.patch.object(Path, "read_text", return_value=line),
              mock.patch.object(remote_play.ddp, "wake") as wake):
            with self.assertRaisesRegex(remote_play.RemotePlayError, "credential is invalid"):
                client.wake_from_rest("192.168.1.8", "user_7")
        wake.assert_not_called()

    def test_lists_only_paired_profile_names(self):
        raw = ("user_7 AQIDBAUGBwg= " + "a" * 32 + " " + "b" * 32 + " 1234\n"
               "unpaired AQIDBAUGBwg= - -\n"
               "broken line\n")
        self.assertEqual(remote_play.paired_profiles(raw), ["user_7"])

    def test_refuses_invalid_input_before_running_client(self):
        client = remote_play.RemotePlay(Path("/nonexistent/ps5-connect-test"))
        for ip, name, account, pin, passcode in (
            ("8.8.8.8", "user_7", ACCOUNT, "12345678", ""),
            ("192.168.1.8", "bad name", ACCOUNT, "12345678", ""),
            ("192.168.1.8", "user_7", "not-base64", "12345678", ""),
            ("192.168.1.8", "user_7", ACCOUNT, "1234", ""),
            ("192.168.1.8", "user_7", ACCOUNT, "12345678", "12"),
        ):
            with self.subTest(ip=ip, name=name, pin=pin, passcode=passcode):
                with self.assertRaises(remote_play.RemotePlayError):
                    client.pair(ip, name, account, pin, passcode)

    def test_pairs_new_profile_without_exposing_secrets(self):
        client = remote_play.RemotePlay(Path("/nonexistent/ps5-connect-test"))
        with (mock.patch.object(Path, "mkdir"), mock.patch.object(Path, "open", return_value=io.StringIO()),
              mock.patch.object(remote_play.fcntl, "flock"),
              mock.patch.object(client, "profiles", side_effect=[[], ["user_7"]]),
              mock.patch.object(remote_play.subprocess, "run",
                                return_value=subprocess.CompletedProcess([], 0, "", "")) as run):
            result = client.pair("192.168.1.8", "user_7", ACCOUNT, "12345678", "1234")
        self.assertEqual(result, {"paired": True, "profile": "user_7"})
        self.assertEqual(run.call_args.args[0], ["/usr/local/bin/rp", "--host", "192.168.1.8", "add"])
        self.assertEqual(run.call_args.kwargs["input"], "user_7\n" + ACCOUNT + "\n12345678\n1234\n")
        self.assertNotIn("SUPERVISOR_TOKEN", run.call_args.kwargs["env"])

    def test_existing_profile_requires_an_explicit_reset(self):
        client = remote_play.RemotePlay(Path("/nonexistent/ps5-connect-test"))
        with (mock.patch.object(Path, "mkdir"), mock.patch.object(Path, "open", return_value=io.StringIO()),
              mock.patch.object(remote_play.fcntl, "flock"),
              mock.patch.object(client, "profiles", return_value=["user_7"]),
              mock.patch.object(remote_play.subprocess, "run") as run):
            with self.assertRaisesRegex(remote_play.RemotePlayError, "already paired"):
                client.pair("192.168.1.8", "user_7", ACCOUNT, "12345678")
        run.assert_not_called()

    def test_failed_pairing_error_does_not_contain_credentials(self):
        client = remote_play.RemotePlay(Path("/nonexistent/ps5-connect-test"))
        with (mock.patch.object(Path, "mkdir"), mock.patch.object(Path, "open", return_value=io.StringIO()),
              mock.patch.object(remote_play.fcntl, "flock"),
              mock.patch.object(client, "profiles", return_value=[]),
              mock.patch.object(remote_play.subprocess, "run",
                                return_value=subprocess.CompletedProcess([], 1, "", ACCOUNT))):
            with self.assertRaises(remote_play.RemotePlayError) as raised:
                client.pair("192.168.1.8", "user_7", ACCOUNT, "12345678")
        self.assertNotIn(ACCOUNT, str(raised.exception))

    def test_remove_keeps_other_profiles_after_verified_backup(self):
        with tempfile.TemporaryDirectory() as folder:
            client = remote_play.RemotePlay(Path(folder))
            old = "old " + ACCOUNT + " " + "a" * 32 + " " + "b" * 32 + "\n"
            keep = "keep " + ACCOUNT + " " + "c" * 32 + " " + "d" * 32 + "\n"
            original = (old + keep).encode()
            client.credentials.write_bytes(original)
            result = client.remove("old")
            self.assertEqual(result["removed"], True)
            self.assertEqual(result["profile"], "old")
            self.assertEqual(client.credentials.read_text(), keep)
            backup = Path(folder) / "backups" / result["backup_id"]
            self.assertEqual(backup.read_bytes(), original)
            self.assertEqual(backup.stat().st_mode & 0o777, 0o600)

    def test_remove_refuses_unknown_profile_without_backup(self):
        with tempfile.TemporaryDirectory() as folder:
            client = remote_play.RemotePlay(Path(folder))
            client.credentials.write_text("other " + ACCOUNT + " " + "a" * 32 + " " + "b" * 32 + "\n")
            with self.assertRaises(remote_play.RemotePlayError):
                client.remove("missing")
            self.assertFalse((Path(folder) / "backups").exists())

    def test_clear_all_can_restore_every_profile_from_verified_backup(self):
        with tempfile.TemporaryDirectory() as folder:
            client = remote_play.RemotePlay(Path(folder))
            first = "first " + ACCOUNT + " " + "a" * 32 + " " + "b" * 32 + "\n"
            second = "second " + ACCOUNT + " " + "c" * 32 + " " + "d" * 32 + "\n"
            original = (first + second).encode()
            client.credentials.write_bytes(original)
            result = client.clear_all()
            self.assertEqual(result["profiles_removed"], 2)
            self.assertEqual(client.credentials.read_bytes(), b"")
            self.assertEqual((Path(folder) / "backups" / result["backup_id"]).read_bytes(), original)
            restored = client.restore(result["backup_id"])
            self.assertTrue(restored["restored"])
            self.assertEqual(client.credentials.read_bytes(), original)
            self.assertEqual((Path(folder) / "backups" / restored["previous_backup_id"]).read_bytes(), b"")

    def test_clear_all_does_not_create_files_when_unpaired(self):
        with tempfile.TemporaryDirectory() as folder:
            client = remote_play.RemotePlay(Path(folder) / "not-created")
            self.assertEqual(client.clear_all(),
                             {"reset": True, "profiles_removed": 0, "backup_id": None})
            self.assertFalse(client.data.exists())

    def test_restore_rejects_unknown_or_unsafe_backup_name(self):
        with tempfile.TemporaryDirectory() as folder:
            client = remote_play.RemotePlay(Path(folder))
            for name in ("../.credentials", "credentials-0000000000000000"):
                with self.subTest(name=name):
                    with self.assertRaises(remote_play.RemotePlayError):
                        client.restore(name)


if __name__ == "__main__":
    unittest.main()
