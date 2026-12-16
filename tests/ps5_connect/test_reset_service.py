"""Exercise setup reset and restore ordering without Home Assistant or a console."""

import ast
import asyncio
import importlib.util
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock


SOURCE = Path(__file__).resolve().parents[2] / "custom_components" / "ps5_connect" / "__init__.py"
SETUP_SOURCE = Path(__file__).resolve().parents[2] / "custom_components" / "ps5_connect" / "setup.py"
SETUP_SPEC = importlib.util.spec_from_file_location("ps5_connect_service_setup_test", SETUP_SOURCE)
SETUP_MODULE = importlib.util.module_from_spec(SETUP_SPEC)
SETUP_SPEC.loader.exec_module(SETUP_MODULE)


class ServiceResetTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        source = globals().get("INIT_SOURCE") or SOURCE.read_text(encoding="utf-8")
        module = ast.parse(source)
        setup = next(node for node in module.body
                     if isinstance(node, ast.AsyncFunctionDef)
                     and node.name == "_async_register_services")
        handler = next(node for node in setup.body
                       if isinstance(node, ast.AsyncFunctionDef) and node.name == "handle")
        self.entry = SimpleNamespace(
            entry_id="entry", state=SimpleNamespace(value="loaded"),
            data={"console": "192.168.1.50", "identity": "secret", "peer": "secret"},
            options={"setup_controller_type": "dualshock4"},
            runtime_data=SimpleNamespace(engine=None,
                                         library=None,
                                         ava_online=False,
                                         ava_probe_allowed=Mock(return_value=False),
                                         mark_ava_offline=Mock(),
                                         mark_ava_online=Mock(),
                                         async_request_refresh=AsyncMock(),
                                         open_live=AsyncMock(),
                                         press_live=AsyncMock(),
                                         close_live=AsyncMock()),
        )
        entries = SimpleNamespace(
            async_entries=Mock(return_value=[self.entry]),
            async_update_entry=Mock(), async_reload=AsyncMock(return_value=True),
        )
        async def executor(function, *args):
            return function(*args)
        self.hass = SimpleNamespace(config_entries=entries,
                                    async_add_executor_job=executor,
                                    states=SimpleNamespace(get=Mock(return_value=
                                        SimpleNamespace(state="on"))))
        self.ns_er = SimpleNamespace(
            async_get=Mock(return_value=SimpleNamespace(entities={})),
        )
        self.pairing_manager = SimpleNamespace(cancel=AsyncMock())
        host_error = type("HostError", (ValueError,), {})
        self.ns = {
            "hass": self.hass, "pairing_manager": self.pairing_manager,
            "DOMAIN": "ps5_connect", "HomeAssistantError": ValueError,
            "er": self.ns_er, "external_switch_ids": SETUP_MODULE.external_switch_ids,
            "HostError": host_error,
            "HostConsoleMismatch": type("HostConsoleMismatch", (host_error,), {}),
            "EngineError": type("EngineError", (Exception,), {}),
            "AvaTransportError": type("AvaTransportError", (Exception,), {}),
            "PairingError": type("PairingError", (Exception,), {}),
            "LOGGER": Mock(),
            "require_host_console": Mock(return_value={"console_ip": "192.168.1.50"}),
            "remote_play_profiles": Mock(return_value=["user_7"]),
            "verify_remote_play": Mock(return_value={"verified": True, "profile": "user_7"}),
            "remove_remote_play": Mock(return_value={
                "removed": True, "profile": "user_7",
                "backup_id": "credentials-0123456789abcdef"}),
            "setup_status": Mock(return_value={"has_jailbreak": True}),
            "save_verified_backup": AsyncMock(return_value="setup-backup"),
            "controller_profiles": Mock(return_value=[{"name": "ds4"}]),
            "lab_controller_profiles": Mock(return_value=[
                {"name": "older", "type": "dualshock4"}]),
            "import_lab_controller": Mock(return_value={
                "imported": True, "name": "older", "type": "dualshock4"}),
            "archive_controller": Mock(return_value={
                "removed": True, "name": "ds4", "backup_id": "ds4-0123456789abcdef"}),
            "attach_remote_play_backup": AsyncMock(),
            "reset_remote_play": Mock(return_value={
                "reset": True, "backup_id": "credentials-0123456789abcdef",
                "profiles_removed": 1}),
            "restore_remote_play": Mock(return_value={"restored": True}),
            "restore_controller": Mock(return_value={
                "restored": True, "name": "ds4", "backup_id": "ds4-0123456789abcdef"}),
            "check_controller_backups": Mock(return_value=["ds4"]),
            "load_backup_bundle": AsyncMock(return_value=(
                {"console": "192.168.1.50", "identity": "secret"},
                {"setup_controller_type": "dualshock4"},
                "credentials-0123456789abcdef", ["ds4-0123456789abcdef"])),
            "reset_values": Mock(return_value=(
                {"console": "192.168.1.50"}, {})),
        }
        async def async_ava_read(operation, *, force=False, propagate=False):
            runtime = self.entry.runtime_data
            if not force and not runtime.ava_probe_allowed():
                runtime.mark_ava_offline(failed=False)
                if propagate:
                    raise self.ns["AvaTransportError"]("retry deferred")
                return False, None
            try:
                result = await operation()
            except self.ns["AvaTransportError"]:
                runtime.mark_ava_offline()
                if propagate:
                    raise
                return False, None
            runtime.mark_ava_online()
            return True, result
        self.entry.runtime_data.async_ava_read = async_ava_read
        package = ModuleType("ps5_connect_service_test")
        package.__path__ = []
        wire = ModuleType("ps5_connect_service_test.ava_wire")
        wire.address = lambda console: (console, 9120)
        sys.modules[package.__name__] = package
        sys.modules[wire.__name__] = wire
        self.addCleanup(sys.modules.pop, wire.__name__)
        self.addCleanup(sys.modules.pop, package.__name__)
        self.ns["__package__"] = package.__name__
        exec(compile(ast.Module(body=[handler], type_ignores=[]),
                     str(SOURCE), "exec"), self.ns)
        self.handle = self.ns["handle"]

    async def test_setup_status_reads_current_entity_registry_mapping(self):
        entries = [
            SimpleNamespace(entity_id="switch.room_plug", platform="shelly"),
            SimpleNamespace(entity_id="switch.old_ps5_connect", platform="ps5_connect"),
        ]
        self.entry.options.update(setup_bt_controller="ds4", setup_bt_verified=True)
        self.ns["setup_status"] = SETUP_MODULE.setup_status
        self.ns["require_host_console"].return_value = {
            "console_ip": "192.168.1.50", "console_state": "unknown",
            "capabilities": {"power": True, "bluetooth": True,
                             "controller_profiles": True},
        }
        self.ns["controller_profiles"].return_value = [{
            "name": "ds4", "has_record": True, "format": "ps5ctl",
        }]

        for registry_entries in (entries, []):
            with self.subTest(registry_entries=registry_entries):
                self.ns_er.async_get.return_value = SimpleNamespace(
                    entities={entry.entity_id: entry for entry in registry_entries})
                result = await self.handle(SimpleNamespace(
                    service="setup_status", data={"entry_id": "entry"}))

                self.assertEqual(result["host_connection"], "ready")
                self.assertEqual(result["console_state"], "unknown")
                self.assertTrue(result["controller_verified"])
                self.assertTrue(result["bluetooth_start_available"])
                self.assertEqual(result["external_switch_ids"],
                                 ["switch.room_plug"] if registry_entries else [])

    async def test_users_and_pin_status_return_unavailable_without_calling_ava1(self):
        self.entry.runtime_data.engine = object()
        for service, expected in (("users", {"users": [], "foreground_uid": 0}),
                                  ("pin_status", {"state": "unavailable"})):
            with self.subTest(service=service):
                result = await self.handle(SimpleNamespace(
                    service=service, data={"entry_id": "entry"}))
                self.assertFalse(result["available"])
                self.assertEqual(result["reason"], "ava_unreachable")
                for key, value in expected.items():
                    self.assertEqual(result[key], value)
        self.entry.runtime_data.mark_ava_offline.assert_called_with(failed=False)

    async def test_users_transport_failure_returns_unavailable_instead_of_service_error(self):
        self.entry.runtime_data.engine = object()
        self.entry.runtime_data.ava_probe_allowed.return_value = True
        self.entry.runtime_data.mark_ava_offline = Mock()
        transport_error = self.ns["AvaTransportError"]
        self.ns["users_with_avatars"] = AsyncMock(side_effect=transport_error("offline"))

        result = await self.handle(SimpleNamespace(
            service="users", data={"entry_id": "entry"}))

        self.assertEqual(result, {"available": False, "reason": "ava_unreachable",
                                  "users": [], "foreground_uid": 0})
        self.entry.runtime_data.mark_ava_offline.assert_called_once_with()

    async def test_pin_status_transport_failure_returns_no_stale_pin(self):
        self.entry.runtime_data.engine = object()
        self.entry.runtime_data.ava_probe_allowed.return_value = True
        self.entry.runtime_data.mark_ava_offline = Mock()
        self.ns["read_pin_status"] = AsyncMock(
            side_effect=self.ns["AvaTransportError"]("offline"))

        result = await self.handle(SimpleNamespace(
            service="pin_status", data={"entry_id": "entry"}))

        self.assertEqual(result, {"available": False, "reason": "ava_unreachable",
                                  "state": "unavailable"})
        self.entry.runtime_data.mark_ava_offline.assert_called_once_with()

    async def test_running_games_transport_failure_returns_an_unavailable_read_result(self):
        self.entry.runtime_data.engine = SimpleNamespace(
            running=AsyncMock(side_effect=self.ns["AvaTransportError"]("offline")))
        self.entry.runtime_data.ava_probe_allowed.return_value = True
        self.entry.runtime_data.mark_ava_offline = Mock()

        result = await self.handle(SimpleNamespace(
            service="running_games", data={"entry_id": "entry"}))

        self.assertEqual(result, {"available": False, "reason": "ava_unreachable", "apps": []})
        self.entry.runtime_data.mark_ava_offline.assert_called_once_with()

    async def test_setup_status_unavailable_host_preserves_verified_controller(self):
        self.entry.options.update(setup_bt_controller="ds4", setup_bt_verified=True)
        self.ns["setup_status"] = SETUP_MODULE.setup_status
        self.ns["require_host_console"].side_effect = self.ns["HostError"]("offline")

        result = await self.handle(SimpleNamespace(
            service="setup_status", data={"entry_id": "entry"}))

        self.assertEqual(result["host_connection"], "unavailable")
        self.assertTrue(result["controller_verified"])
        self.assertFalse(result["bluetooth_start_available"])
        self.ns["controller_profiles"].assert_not_called()

    async def test_save_switch_accepts_external_switch_and_empty_choice(self):
        registry_entries = [
            SimpleNamespace(entity_id="switch.room_plug", platform="shelly"),
            SimpleNamespace(entity_id="switch.old_ps5_connect", platform="ps5_connect"),
        ]
        self.ns_er.async_get.return_value = SimpleNamespace(
            entities={entry.entity_id: entry for entry in registry_entries})
        self.ns["validate_switch_choice"] = SETUP_MODULE.validate_switch_choice
        self.ns["panel_ready"] = SETUP_MODULE.panel_ready

        result = await self.handle(SimpleNamespace(
            service="save_switch", data={"entry_id": "entry",
                                          "switch_entity_id": "switch.room_plug"}))

        self.assertEqual(result["switch_entity_id"], "switch.room_plug")
        self.assertEqual(self.hass.config_entries.async_update_entry.call_args.kwargs[
            "options"]["setup_switch_entity_id"], "switch.room_plug")

        result = await self.handle(SimpleNamespace(
            service="save_switch", data={"entry_id": "entry", "switch_entity_id": ""}))
        self.assertEqual(result["switch_entity_id"], "")
        self.assertEqual(self.hass.config_entries.async_update_entry.call_args.kwargs[
            "options"]["setup_switch_entity_id"], "")

    async def test_save_switch_rejects_ps5_connect_switch(self):
        registry_entries = [SimpleNamespace(
            entity_id="switch.old_ps5_connect", platform="ps5_connect")]
        self.ns_er.async_get.return_value = SimpleNamespace(
            entities={entry.entity_id: entry for entry in registry_entries})
        self.ns["validate_switch_choice"] = SETUP_MODULE.validate_switch_choice
        self.ns["panel_ready"] = SETUP_MODULE.panel_ready

        with self.assertRaisesRegex(ValueError, "unavailable"):
            await self.handle(SimpleNamespace(
                service="save_switch", data={"entry_id": "entry",
                                              "switch_entity_id": "switch.old_ps5_connect"}))
        self.hass.config_entries.async_update_entry.assert_not_called()

    async def test_pairing_refreshes_existing_entities_without_unloading_wizard(self):
        self.ns["AvaClient"] = Mock()
        self.entry.data = {"console": "192.168.1.50", "transport": "ava1"}
        coordinator = self.entry.runtime_data
        paired = {"paired": True, "identity": "aa", "peer": "bb"}
        self.pairing_manager.begin = AsyncMock(return_value=paired)
        self.pairing_manager.finish = AsyncMock(return_value=paired)
        updates = self.hass.config_entries.async_update_entry
        for service in ("begin_ava_pairing", "finish_ava_pairing"):
            with self.subTest(service=service):
                coordinator.engine = None
                coordinator.next_scan = 999
                coordinator.async_request_refresh.reset_mock()
                updates.reset_mock()
                client = self.ns["AvaClient"].return_value
                async def refresh():
                    self.assertIs(self.entry.runtime_data, coordinator)
                    self.assertIs(coordinator.engine, client)
                    self.assertEqual(coordinator.next_scan, 0)
                    updates.assert_called_once_with(
                        self.entry, data={**self.entry.data, "identity": "aa", "peer": "bb"})
                coordinator.async_request_refresh.side_effect = refresh
                answer = await self.handle(SimpleNamespace(service=service, data={"code": "123456"}))
                self.assertEqual(answer, {"paired": True})
                coordinator.async_request_refresh.assert_awaited_once()
                self.hass.config_entries.async_reload.assert_not_awaited()

    async def test_waiting_for_code_leaves_the_open_wizard_unchanged(self):
        pending = {"paired": False, "code_required": True}
        self.pairing_manager.begin = AsyncMock(return_value=pending)
        result = await self.handle(SimpleNamespace(service="begin_ava_pairing", data={}))
        self.assertEqual(result, pending)
        self.assertIsNone(self.entry.runtime_data.engine)
        self.entry.runtime_data.async_request_refresh.assert_not_awaited()
        self.hass.config_entries.async_update_entry.assert_not_called()
        self.hass.config_entries.async_reload.assert_not_awaited()

    async def test_dashboard_requires_valid_saved_choices_and_visible_panel(self):
        self.entry.runtime_data.library = {"source": "remote_play", "incomplete": False}
        self.ns["validate_switch_choice"] = Mock(return_value="")
        self.ns["panel_ready"] = Mock(return_value=True)
        request = SimpleNamespace(service="save_switch", data={"switch_entity_id": ""})
        result = await self.handle(request)
        self.assertTrue(result["dashboard_ready"])
        self.ns["panel_ready"].assert_called_once_with(
            dict(self.entry.options, setup_switch_entity_id=""),
            paired=False, library=self.entry.runtime_data.library)
        self.ns["panel_ready"].return_value = False
        self.assertFalse((await self.handle(request))["dashboard_ready"])
        self.ns["panel_ready"].return_value = True
        self.entry.options["show_panel"] = False
        self.assertFalse((await self.handle(request))["dashboard_ready"])

    async def test_no_jailbreak_launch_uses_confirmed_scan_title(self):
        self.entry.options.update(setup_has_jailbreak=False,
                                  setup_rp_profile="profile")
        self.entry.runtime_data.library = {
            "source": "remote_play", "incomplete": False,
            "titles": [{"title_id": "RPGM00007", "title_name": "Game One",
                        "certain": True}]}
        self.ns["open_scanned_title"] = Mock(return_value={
            "confirmed": True, "title_id": "RPGM00007"})
        call = SimpleNamespace(service="launch", return_response=True,
                               data={"entry_id": "entry", "title_id": "RPGM00007"})
        result = await self.handle(call)
        self.assertTrue(result["result"]["confirmed"])
        self.ns["open_scanned_title"].assert_called_once_with(
            "192.168.1.50", "profile", "RPGM00007", "Game One")
        self.entry.runtime_data.library["titles"][0]["certain"] = False
        self.ns["open_scanned_title"].reset_mock()
        with self.assertRaisesRegex(ValueError, "not confirmed"):
            await self.handle(call)
        self.ns["open_scanned_title"].assert_not_called()

    async def test_usb_preparation_remembers_the_pad_without_claiming_bluetooth(self):
        prepared = {"prepared": True, "profile": {"name": "ds4-usb", "type": "dualshock4",
                    "format": "ps5ctl", "has_record": False}}
        self.ns["prepare_controller_usb"] = Mock(return_value=prepared)
        request = SimpleNamespace(service="prepare_controller_usb", data={"entry_id": "entry"})
        self.assertEqual(await self.handle(request), prepared)
        self.ns["prepare_controller_usb"].assert_called_once_with("192.168.1.50", False, False)
        options = self.hass.config_entries.async_update_entry.call_args.kwargs["options"]
        self.assertEqual(options, {"setup_controller_type": "dualshock4", "setup_usb_controller": "ds4-usb"})
        self.entry.options = options
        self.hass.config_entries.async_update_entry.reset_mock()
        await self.handle(request)
        self.hass.config_entries.async_update_entry.assert_not_called()
        self.entry.options["setup_controller_type"] = "dualsense"
        with self.assertRaisesRegex(ValueError, "DualShock 4"):
            await self.handle(request)
        self.assertEqual(self.ns["prepare_controller_usb"].call_count, 2)

    async def test_usb_setup_passes_jailbreak_and_explicit_loader_cleanup_consent(self):
        prepared = {"prepared": True, "profile": {"name": "ds4-usb", "type": "dualshock4",
                    "format": "ps5ctl", "has_record": True}}
        self.entry.options.update(setup_has_jailbreak=True, setup_controller_type="dualshock4")
        self.ns["prepare_controller_usb"] = Mock(return_value=prepared)
        request = SimpleNamespace(service="prepare_controller_usb", data={
            "entry_id": "entry", "allow_temporary_cleanup": True})

        self.assertEqual(await self.handle(request), prepared)

        self.ns["prepare_controller_usb"].assert_called_once_with("192.168.1.50", True, True)

    async def test_old_identity_import_is_explicit_and_stays_with_configured_console(self):
        result = await self.handle(SimpleNamespace(
            service="import_lab_controller", data={"entry_id": "entry", "name": "older"}))
        self.assertTrue(result["imported"])
        self.ns["import_lab_controller"].assert_called_once_with("older")
        self.ns["require_host_console"].assert_called_once_with("192.168.1.50")

    async def test_live_controller_requires_verification_and_closes_changed_identity(self):
        self.ns["bluetooth_status"] = Mock(return_value={
            "name": "ds4", "type": "dualshock4", "ready": True})
        self.entry.runtime_data.open_live = AsyncMock(return_value={
            "session_id": "a" * 32, "name": "ds4", "type": "dualshock4",
            "remaining_seconds": 20})
        self.entry.runtime_data.press_live = AsyncMock(return_value={
            "sent": True, "button": "left", "remaining_seconds": 18})
        self.entry.runtime_data.close_live = AsyncMock(return_value={
            "closed": True, "adapter_restored": True})
        request = SimpleNamespace(service="open_bluetooth_live",
                                  data={"entry_id": "entry", "confirmed": True})
        with self.assertRaisesRegex(ValueError, "Verify a saved"):
            await self.handle(request)
        self.entry.runtime_data.open_live.assert_not_awaited()
        self.entry.options.update(setup_bt_controller="ds4", setup_bt_verified=True)
        self.entry.options["setup_controller_type"] = "dualsense"
        with self.assertRaisesRegex(ValueError, "controller type selected"):
            await self.handle(request)
        self.entry.runtime_data.open_live.assert_not_awaited()
        self.entry.options["setup_controller_type"] = "dualshock4"
        opened = await self.handle(request)
        self.assertEqual(opened["session_id"], "a" * 32)
        self.entry.runtime_data.open_live.assert_awaited_once_with("192.168.1.50", "ds4")
        pressed = await self.handle(SimpleNamespace(
            service="press_bluetooth_live", data={"entry_id": "entry",
                                                  "session_id": "a" * 32,
                                                  "button": "left"}))
        self.assertTrue(pressed["sent"])
        self.entry.runtime_data.press_live.assert_awaited_once_with("a" * 32, "left")
        closed = await self.handle(SimpleNamespace(
            service="close_bluetooth_live", data={"entry_id": "entry",
                                                  "session_id": "a" * 32}))
        self.assertTrue(closed["adapter_restored"])
        self.entry.runtime_data.open_live.return_value["type"] = "dualsense"
        with self.assertRaisesRegex(ValueError, "identity changed"):
            await self.handle(request)
        self.assertEqual(self.entry.runtime_data.close_live.await_count, 2)

    async def test_remote_play_verifies_only_a_saved_profile_on_this_console(self):
        self.entry.options["setup_rp_profile"] = "user_7"
        request = SimpleNamespace(service="verify_remote_play", data={
            "entry_id": "entry", "profile": "user_7", "language": "spa"})
        result = await self.handle(request)
        self.assertTrue(result["verified"])
        self.ns["require_host_console"].assert_called_once_with("192.168.1.50")
        self.ns["verify_remote_play"].assert_called_once_with(
            "192.168.1.50", "user_7", "spa", None)
        self.hass.config_entries.async_update_entry.assert_called_once_with(
            self.entry, options={**self.entry.options,
                                 "setup_rp_verified_profile": "user_7"})
        self.ns["verify_remote_play"].reset_mock()
        request.data["passcode"] = "0132"
        await self.handle(request)
        self.ns["verify_remote_play"].assert_called_once_with(
            "192.168.1.50", "user_7", "spa", "0132")
        self.assertNotIn("0132", str(self.hass.config_entries.async_update_entry.call_args))
        self.ns["verify_remote_play"].reset_mock()
        request.data["profile"] = "other"
        with self.assertRaisesRegex(ValueError, "saved Remote Play profile"):
            await self.handle(request)
        self.ns["verify_remote_play"].assert_not_called()

    async def test_failed_remote_play_session_clears_saved_verification(self):
        self.entry.options.update(setup_rp_profile="user_7",
                                  setup_rp_verified_profile="user_7")
        self.ns["verify_remote_play"].side_effect = self.ns["HostError"](
            "Remote Play connection refused")
        request = SimpleNamespace(service="verify_remote_play", data={
            "entry_id": "entry", "profile": "user_7"})
        with self.assertRaisesRegex(ValueError, "connection refused"):
            await self.handle(request)
        saved = self.hass.config_entries.async_update_entry.call_args.kwargs["options"]
        self.assertNotIn("setup_rp_verified_profile", saved)
        self.assertEqual(saved["setup_rp_profile"], "user_7")

    async def test_setup_status_recalls_verified_session_for_saved_profile(self):
        self.entry.options.update(setup_rp_profile="user_7",
                                  setup_rp_verified_profile="user_7")
        self.ns["require_host_console"].return_value = {
            "console_ip": "192.168.1.50",
            "console_state": "on", "capabilities": {"remote_play": True}}
        request = SimpleNamespace(service="setup_status", data={"entry_id": "entry"})
        result = await self.handle(request)
        self.assertTrue(result["remote_play_verified"])
        self.ns["remote_play_profiles"].return_value = []
        result = await self.handle(request)
        self.assertFalse(result["remote_play_verified"])

    async def test_removing_selected_profile_refreshes_no_jailbreak_library(self):
        self.entry.options.update(setup_has_jailbreak=False,
                                  setup_rp_profile="user_7",
                                  setup_rp_verified_profile="user_7")
        self.entry.runtime_data.next_scan = 100
        request = SimpleNamespace(service="remove_remote_play", data={
            "entry_id": "entry", "profile": "user_7"})
        result = await self.handle(request)
        self.assertTrue(result["removed"])
        options = self.hass.config_entries.async_update_entry.call_args.kwargs["options"]
        self.assertNotIn("setup_rp_profile", options)
        self.assertNotIn("setup_rp_verified_profile", options)
        self.assertEqual(self.entry.runtime_data.next_scan, 0)
        self.entry.runtime_data.async_request_refresh.assert_awaited_once()

    async def test_ps5upload_start_requires_saved_route_and_confirmation(self):
        self.entry.runtime_data.bootstrap_lock = asyncio.Lock()
        self.ns["start_ps5upload"] = AsyncMock(return_value={"listening": True})
        self.ns["async_get_clientsession"] = lambda _hass: object()
        request = SimpleNamespace(service="start_ps5upload",
                                  data={"entry_id": "entry", "confirmed": True})
        with self.assertRaisesRegex(ValueError, "Confirm the liberated-console"):
            await self.handle(request)
        self.entry.options["setup_has_jailbreak"] = True
        request.data["confirmed"] = False
        with self.assertRaisesRegex(ValueError, "Confirm the liberated-console"):
            await self.handle(request)
        self.ns["start_ps5upload"].assert_not_awaited()
        request.data["confirmed"] = True
        self.assertEqual(await self.handle(request), {"listening": True})
        self.ns["start_ps5upload"].assert_awaited_once()

    async def test_reset_archives_controllers_before_remote_play_and_updates_entry_last(self):
        result = await self.handle(SimpleNamespace(
            service="reset_setup", data={"entry_id": "entry"}))
        self.assertTrue(result["reset"])
        self.assertEqual(result["controller_backup_ids"], ["ds4-0123456789abcdef"])
        self.assertEqual(self.ns["attach_remote_play_backup"].await_count, 2)
        self.ns["archive_controller"].assert_called_once_with("ds4")
        self.hass.config_entries.async_update_entry.assert_called_once()
        self.pairing_manager.cancel.assert_awaited_once_with("entry")

    async def test_different_host_console_stops_reset_before_any_backup_or_archive(self):
        self.ns["require_host_console"].side_effect = self.ns["HostError"](
            "PS5 Connect host app is configured for another console")
        with self.assertRaisesRegex(ValueError, "another console"):
            await self.handle(SimpleNamespace(
                service="reset_setup", data={"entry_id": "entry"}))
        self.ns["save_verified_backup"].assert_not_awaited()
        self.ns["archive_controller"].assert_not_called()
        self.hass.config_entries.async_update_entry.assert_not_called()

    async def test_different_host_console_hides_other_console_profiles(self):
        self.ns["require_host_console"].side_effect = self.ns["HostConsoleMismatch"](
            "another console")
        result = await self.handle(SimpleNamespace(
            service="setup_status", data={"entry_id": "entry"}))
        self.assertEqual(result["host_connection"], "different_console")
        self.assertFalse(result["remote_play_available"])
        self.assertFalse(result["controller_profiles_available"])
        self.assertEqual(result["controller_profiles"], [])
        self.ns["controller_profiles"].assert_not_called()

    async def test_failed_backup_attachment_rolls_back_without_changing_entry(self):
        async def attach(_hass, _entry_id, _backup_id, remote_id, **_kwargs):
            if remote_id:
                raise ValueError("backup write failed")
        self.ns["attach_remote_play_backup"].side_effect = attach
        with self.assertRaisesRegex(ValueError, "backup write failed"):
            await self.handle(SimpleNamespace(
                service="reset_setup", data={"entry_id": "entry"}))
        self.ns["restore_remote_play"].assert_called_once_with(
            "credentials-0123456789abcdef")
        self.ns["restore_controller"].assert_called_once_with(
            "ds4-0123456789abcdef")
        self.hass.config_entries.async_update_entry.assert_not_called()

    async def test_home_assistant_reset_failure_restores_local_profiles(self):
        attempts = 0
        def update_entry(_entry, **_kwargs):
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise ValueError("HA reset failed")
        self.hass.config_entries.async_update_entry.side_effect = update_entry
        with self.assertRaisesRegex(ValueError, "HA reset failed"):
            await self.handle(SimpleNamespace(
                service="reset_setup", data={"entry_id": "entry"}))
        self.assertEqual(attempts, 2)
        self.ns["restore_remote_play"].assert_called_once_with(
            "credentials-0123456789abcdef")
        self.ns["restore_controller"].assert_called_once_with(
            "ds4-0123456789abcdef")
        self.hass.config_entries.async_reload.assert_awaited_once_with("entry")

    async def test_failed_remote_restore_rearchives_published_controller(self):
        self.ns["save_verified_backup"].return_value = "previous-backup"
        self.ns["reset_remote_play"].return_value = {
            "reset": True, "backup_id": "credentials-fedcba9876543210",
            "profiles_removed": 1}
        self.ns["archive_controller"].return_value = {
            "removed": True, "name": "ds4", "backup_id": "ds4-fedcba9876543210"}
        def restore(backup_id):
            if backup_id == "credentials-0123456789abcdef":
                raise ValueError("invalid RP backup")
            return {"restored": True, "backup_id": backup_id}
        self.ns["restore_remote_play"].side_effect = restore
        with self.assertRaisesRegex(ValueError, "invalid RP backup"):
            await self.handle(SimpleNamespace(
                service="restore_setup", data={"entry_id": "entry",
                                               "backup_id": "setup-backup"}))
        self.ns["check_controller_backups"].assert_called_once_with(
            ["ds4-0123456789abcdef"])
        self.assertEqual(self.ns["restore_controller"].call_count, 2)
        self.ns["restore_controller"].assert_any_call("ds4-0123456789abcdef")
        self.ns["restore_controller"].assert_any_call("ds4-fedcba9876543210")
        self.assertEqual(self.ns["archive_controller"].call_count, 2)
        self.ns["restore_remote_play"].assert_any_call("credentials-0123456789abcdef")
        self.ns["restore_remote_play"].assert_any_call("credentials-fedcba9876543210")
        self.hass.config_entries.async_update_entry.assert_not_called()

    async def test_restore_keeps_a_verified_backup_of_the_previous_setup(self):
        self.ns["save_verified_backup"].return_value = "previous-backup"
        self.ns["reset_remote_play"].return_value = {
            "reset": True, "backup_id": "credentials-fedcba9876543210",
            "profiles_removed": 1}
        self.ns["archive_controller"].return_value = {
            "removed": True, "name": "ds4", "backup_id": "ds4-fedcba9876543210"}
        result = await self.handle(SimpleNamespace(
            service="restore_setup", data={"entry_id": "entry",
                                           "backup_id": "setup-backup"}))
        self.assertTrue(result["restored"])
        self.assertEqual(result["previous_backup_id"], "previous-backup")
        self.assertEqual(self.ns["attach_remote_play_backup"].await_count, 2)
        self.ns["attach_remote_play_backup"].assert_any_await(
            self.hass, "entry", "previous-backup", "credentials-fedcba9876543210",
            controller_backup_ids=["ds4-fedcba9876543210"])
        self.hass.config_entries.async_update_entry.assert_called_once()

    async def test_restore_refuses_backup_for_another_console_before_changes(self):
        self.ns["load_backup_bundle"].return_value = (
            {"console": "192.168.1.99"}, {}, None, [])
        with self.assertRaisesRegex(ValueError, "another console"):
            await self.handle(SimpleNamespace(
                service="restore_setup", data={"entry_id": "entry",
                                               "backup_id": "setup-backup"}))
        self.ns["save_verified_backup"].assert_not_awaited()
        self.ns["archive_controller"].assert_not_called()
        self.ns["reset_remote_play"].assert_not_called()
        self.hass.config_entries.async_update_entry.assert_not_called()

    async def test_restoring_empty_target_archives_current_local_profiles(self):
        self.ns["save_verified_backup"].return_value = "previous-backup"
        self.ns["load_backup_bundle"].return_value = (
            {"console": "192.168.1.50"}, {}, None, [])
        result = await self.handle(SimpleNamespace(
            service="restore_setup", data={"entry_id": "entry",
                                           "backup_id": "setup-backup"}))
        self.assertTrue(result["restored"])
        self.assertFalse(result["remote_play_restored"])
        self.ns["archive_controller"].assert_called_once_with("ds4")
        self.ns["reset_remote_play"].assert_called_once()
        self.ns["restore_controller"].assert_not_called()
        self.ns["restore_remote_play"].assert_not_called()

    async def test_home_assistant_update_failure_restores_previous_local_state(self):
        self.ns["reset_remote_play"].return_value = {
            "reset": True, "backup_id": "credentials-fedcba9876543210",
            "profiles_removed": 1}
        self.ns["archive_controller"].return_value = {
            "removed": True, "name": "ds4", "backup_id": "ds4-fedcba9876543210"}
        attempts = 0
        def update_entry(_entry, **_kwargs):
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise ValueError("HA update failed")
        self.hass.config_entries.async_update_entry.side_effect = update_entry
        with self.assertRaisesRegex(ValueError, "HA update failed"):
            await self.handle(SimpleNamespace(
                service="restore_setup", data={"entry_id": "entry",
                                               "backup_id": "setup-backup"}))
        self.assertEqual(attempts, 2)
        self.ns["restore_remote_play"].assert_any_call(
            "credentials-fedcba9876543210")
        self.ns["restore_controller"].assert_any_call("ds4-fedcba9876543210")
        self.hass.config_entries.async_reload.assert_awaited_once_with("entry")

    async def test_reload_failure_restores_previous_ha_entry_and_local_state(self):
        self.ns["reset_remote_play"].return_value = {
            "reset": True, "backup_id": "credentials-fedcba9876543210",
            "profiles_removed": 1}
        self.ns["archive_controller"].return_value = {
            "removed": True, "name": "ds4", "backup_id": "ds4-fedcba9876543210"}
        self.hass.config_entries.async_reload.side_effect = [
            ValueError("HA reload failed"), True]
        with self.assertRaisesRegex(ValueError, "HA reload failed"):
            await self.handle(SimpleNamespace(
                service="restore_setup", data={"entry_id": "entry",
                                               "backup_id": "setup-backup"}))
        updates = self.hass.config_entries.async_update_entry.call_args_list
        self.assertEqual(len(updates), 2)
        self.assertEqual(updates[1].kwargs["data"], self.entry.data)
        self.assertEqual(updates[1].kwargs["options"], self.entry.options)
        self.ns["restore_remote_play"].assert_any_call(
            "credentials-fedcba9876543210")
        self.ns["restore_controller"].assert_any_call("ds4-fedcba9876543210")
        self.assertEqual(self.hass.config_entries.async_reload.await_count, 2)


if __name__ == "__main__":
    unittest.main()
