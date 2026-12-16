"""Offline contract tests for the PS5 Connect AVA1 integration."""

import base64
from pathlib import Path
from struct import pack
import sys
import types
import unittest
from unittest.mock import AsyncMock, patch


COMPONENT = Path(__file__).resolve().parents[2] / "custom_components" / "ps5_connect"
package = types.ModuleType("connect_under_test")
package.__path__ = [str(COMPONENT)]
sys.modules[package.__name__] = package

from connect_under_test.api import EngineError
from connect_under_test.ava_client import AvaClient, library
from connect_under_test.ava_wire import (
    APP_ROOTS, END, MAX_COVER_OFFSET, AvaProtocolError, AvaTransportError,
    Reader, RpcError, Session, blob, header, translate_errors,
)
from connect_under_test.catalog import retain_titles
from connect_under_test.profiles import (
    account_forms, activate_user, prepare_user, profile_users, read_pin_status,
    users_with_avatars,
)


class TransportErrorTests(unittest.IsolatedAsyncioTestCase):
    def test_transport_errors_are_distinct_from_invalid_protocol_data(self):
        for error in (OSError("offline"), EOFError("closed"), TimeoutError("timed out")):
            with self.subTest(error=type(error).__name__):
                with self.assertRaises(AvaTransportError):
                    with translate_errors():
                        raise error
        for error in (ValueError("bad frame"), OverflowError("bad length")):
            with self.subTest(error=type(error).__name__):
                with self.assertRaises(AvaProtocolError):
                    with translate_errors():
                        raise error

    async def test_running_does_not_swallow_transport_failure_during_execution_state_read(self):
        class FakeSession:
            def __init__(self, *args):
                pass

            async def start(self):
                pass

            def close(self):
                pass

            async def rpc(self, method, args=None):
                if method == 1:
                    return {"version": "test"}
                if method == 57:
                    raise AvaTransportError("offline")
                raise AssertionError(f"Unexpected AVA method {method}")

        client = AvaClient("console.local", "00" * 32, "11" * 32)
        with patch("connect_under_test.ava_client.Session", FakeSession), \
                patch("connect_under_test.ava_client.applications",
                      AsyncMock(return_value=[{"title_id": "PPSA00001"}])):
            with self.assertRaises(AvaTransportError):
                await client.running()

    async def test_avatar_transport_failure_stops_followup_avatar_connections(self):
        engine = AsyncMock()
        engine.profile_info.return_value = {
            "ok": True, "uid": 7,
            "users": [{"uid": 7, "username": "Alex"}], "slots": [],
        }
        engine.avatar.side_effect = AvaTransportError("offline")
        with self.assertRaises(AvaTransportError):
            await users_with_avatars(engine)
        engine.avatar.assert_awaited_once_with(7)


class CatalogSession:
    """Reply with a bounded installed catalogue, without a network connection."""

    def __init__(self, *, partial=False, registry_available=True):
        self.partial = partial
        self.registry_available = registry_available
        self.calls = []

    async def rpc(self, method, args=None):
        self.calls.append((method, args))
        if method == 33:
            root, offset = args
            if root != APP_ROOTS[0]:
                return [], False
            if self.partial and offset:
                return [], True
            return ["PPSA00001", "PPSA00002", "PSUP00001"], self.partial
        if method == 51:
            if not self.registry_available:
                raise RpcError("registry unavailable")
            return {"apps": [
                {"title_id": "PPSA00001", "title_name": "Registered title"},
            ]}
        if method == 56:
            return {"apps": [
                {"title_id": "PPSA00001", "name": "Database title"},
                {"title_id": "PPSA00002", "name": "Second title"},
                {"title_id": "PPSA99999", "name": "Stale database title"},
            ], "total": 3, "more": False}
        raise AssertionError(f"Unexpected AVA1 method: {method}")


class CatalogTests(unittest.IsolatedAsyncioTestCase):
    async def test_complete_catalog_uses_registered_and_database_names(self):
        session = CatalogSession()
        result = await library(session)
        self.assertEqual([row["title_id"] for row in result["titles"]],
                         ["PPSA00001", "PPSA00002"])
        self.assertEqual([row["title_name"] for row in result["titles"]],
                         ["Registered title", "Second title"])
        self.assertFalse(result["incomplete"])
        self.assertFalse(result["registered_unavailable"])
        self.assertEqual(result["source"], "ava1")
        self.assertNotIn("PSUP00001", [row["title_id"] for row in result["titles"]])
        self.assertNotIn("PPSA99999", [row["title_id"] for row in result["titles"]])
        self.assertIn((33, (APP_ROOTS[0], 0)), session.calls)

    async def test_partial_catalog_marks_both_failures(self):
        result = await library(CatalogSession(partial=True, registry_available=False))
        self.assertTrue(result["incomplete"])
        self.assertTrue(result["registered_unavailable"])
        self.assertEqual(len(result["titles"]), 2)

    def test_partial_refresh_keeps_ids_and_complete_refresh_replaces_them(self):
        previous = {"titles": [
            {"title_id": "PPSA00001", "title_name": "Old name"},
            {"title_id": "PPSA00002", "title_name": "Kept title"},
        ], "incomplete": False}
        partial = {"titles": [
            {"title_id": "PPSA00001", "title_name": "New name"},
        ], "incomplete": True, "registered_unavailable": False}
        merged = retain_titles(previous, partial)
        self.assertEqual([row["title_id"] for row in merged["titles"]],
                         ["PPSA00001", "PPSA00002"])
        self.assertEqual(merged["titles"][0]["title_name"], "New name")
        self.assertTrue(merged["retained_from_previous"])
        complete = {"titles": partial["titles"], "incomplete": False,
                    "registered_unavailable": False}
        self.assertEqual(retain_titles(previous, complete), complete)

    async def test_system_title_is_rejected_before_opening_a_session(self):
        client = AvaClient("console.local", "11" * 32, "22" * 32)
        with self.assertRaises(EngineError):
            await client.control("launch", "NPXS00001")


class ProfileTests(unittest.IsolatedAsyncioTestCase):
    async def test_pin_failure_is_a_status_only_for_method_137(self):
        session = Session("console.local", bytes(32))
        session.paired = True
        for method in (137, 136):
            data = blob(b'{"state":"timeout","err":"expired","pin":"12345678","account_id":"AQIDBAUGBwg="}') + END
            session.request = AsyncMock(return_value=Reader(pack("<H", 0) + blob(data) + END))
            if method == 137:
                status = await session.rpc(method)
                self.assertEqual(status["pin"], "")
                self.assertEqual(status["state"], "timeout")
                self.assertEqual(status["account_id"], "AQIDBAUGBwg=")
            else:
                with self.assertRaises(EngineError):
                    await session.rpc(method)

    async def test_pin_account_uses_selected_profile_and_preserves_byte_order(self):
        engine = AsyncMock()
        engine.profile_info.return_value = {"ok": True, "users": [{"uid": 7, "username": "Alex"}],
            "slots": [{"slot": 1, "name": "Alex", "id": "0x0807060504030201", "activated": True}]}
        for value, expected in (("AQIDBAUGBwg=", True), ("CAcGBQQDAgE=", False), ("", None)):
            engine.pin_status.return_value = {"state": "waiting", "account_id": value}
            result = await read_pin_status(engine, uid=7)
            self.assertIs(result["account_matches"], expected)
            self.assertNotIn("account_id", result)
        self.assertNotIn("account_matches", await read_pin_status(engine))

    def test_account_id_keeps_all_64_bits_in_little_endian(self):
        value = "0xf123456789abcdef"
        expected = base64.b64encode(int(value, 16).to_bytes(8, "little")).decode()
        self.assertEqual(account_forms(value), (value, expected))
        self.assertEqual(account_forms("0x0"), (None, None))

    def test_duplicate_names_do_not_guess_a_slot(self):
        info = {"ok": True, "users": [
            {"uid": 7, "username": "Alex"},
            {"uid": 8, "username": "Alex"},
        ], "slots": [
            {"slot": 1, "name": "Alex", "id": "0x1122334455667788",
             "activated": True},
        ]}
        users = profile_users(info)
        self.assertEqual([user["slot"] for user in users], [None, None])
        self.assertEqual([user["account_id_b64"] for user in users], [None, None])

    async def test_ambiguous_profile_cannot_be_activated(self):
        engine = AsyncMock()
        engine.profile_info.return_value = {"ok": True, "users": [
            {"uid": 7, "username": "Alex"},
            {"uid": 8, "username": "Alex"},
        ], "slots": [{"slot": 1, "name": "Alex",
                      "id": "0x0000000000000000", "activated": False}]}
        with self.assertRaises(EngineError):
            await activate_user(engine, 7)
        engine.activate_account.assert_not_awaited()

    async def test_activation_must_be_verified_after_console_reply(self):
        engine = AsyncMock()
        before = {"ok": True, "users": [{"uid": 7, "username": "Alex"}],
                  "slots": [{"slot": 2, "name": "Alex",
                             "id": "0x0000000000000000", "activated": False}]}
        engine.profile_info.side_effect = [before, before]
        engine.activate_account.return_value = {"ok": True}
        with patch("connect_under_test.profiles.random_account_id",
                   return_value="0x1122334455667788"):
            with self.assertRaises(EngineError):
                await activate_user(engine, 7)
        engine.activate_account.assert_awaited_once_with(
            2, "0x1122334455667788")

    async def test_prepare_active_profile_keeps_account_unchanged(self):
        engine = AsyncMock()
        engine.profile_info.return_value = {
            "ok": True, "users": [{"uid": 7, "username": "Alex"}],
            "slots": [{"slot": 2, "name": "Alex", "id": "0x1122334455667788", "activated": True}],
        }
        result = await prepare_user(engine, 7)
        self.assertEqual(result["user"]["uid"], 7)
        self.assertTrue(result["user"]["account_id_b64"])
        engine.activate_account.assert_not_awaited()

    async def test_prepare_inactive_profile_verifies_activation(self):
        engine = AsyncMock()
        before = {"ok": True, "users": [{"uid": 7, "username": "Alex"}],
                  "slots": [{"slot": 2, "name": "Alex", "id": "0x0", "activated": False}]}
        after = {"ok": True, "users": before["users"],
                 "slots": [{"slot": 2, "name": "Alex", "id": "0x1122334455667788", "activated": True}]}
        engine.profile_info.side_effect = [before, before, after]
        engine.activate_account.return_value = {"ok": True}
        with patch("connect_under_test.profiles.random_account_id",
                   return_value="0x1122334455667788"):
            result = await prepare_user(engine, 7)
        self.assertTrue(result["user"]["activated"])
        engine.activate_account.assert_awaited_once_with(2, "0x1122334455667788")

    async def test_prepare_ambiguous_profile_does_not_activate(self):
        engine = AsyncMock()
        engine.profile_info.return_value = {
            "ok": True, "users": [{"uid": 7, "username": "Alex"},
                                  {"uid": 8, "username": "Alex"}],
            "slots": [{"slot": 2, "name": "Alex", "id": "0x0", "activated": False}],
        }
        with self.assertRaises(EngineError):
            await prepare_user(engine, 7)
        engine.activate_account.assert_not_awaited()


class WireTests(unittest.TestCase):
    def test_header_and_reader_bounds(self):
        self.assertEqual(header(9, 1, 7, 300).hex(),
                         "41310901070000002c0100005ca69f73")
        with self.assertRaises(ValueError):
            Reader(bytes(3)).end()


class CoverOffsetTests(unittest.IsolatedAsyncioTestCase):
    async def test_large_cover_can_be_read_with_bounded_offset(self):
        session = Session("console.local", bytes(32))
        session.paired = True
        data = blob(b"") + b"\x01" + END
        session.request = AsyncMock(return_value=Reader(pack("<H", 0) + blob(data) + END))
        self.assertEqual(
            await session.rpc(38, (APP_ROOTS[0], "PPSA00001", 600000)),
            (b"", True),
        )
        session.request.assert_awaited_once()

    async def test_avatar_and_cover_offsets_remain_bounded(self):
        session = Session("console.local", bytes(32))
        session.paired = True
        session.request = AsyncMock()
        with self.assertRaisesRegex(EngineError, "Invalid file offset"):
            await session.rpc(38, (
                "/system_data/priv/cache/profile/0xAABBCCDD/avatar.png", 600000,
            ))
        with self.assertRaisesRegex(EngineError, "Invalid file offset"):
            await session.rpc(38, (
                APP_ROOTS[0], "PPSA00001", MAX_COVER_OFFSET + 1,
            ))
        session.request.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
