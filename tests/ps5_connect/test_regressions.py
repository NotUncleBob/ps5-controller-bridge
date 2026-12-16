"""Regression coverage for setup, service and options-flow lifecycle bugs."""

import ast
import asyncio
import importlib.util
from pathlib import Path
import re
import sys
import tempfile
from types import MethodType, ModuleType, SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock


ROOT = Path(__file__).resolve().parents[2] / "custom_components" / "ps5_connect"
INIT_SOURCE = ROOT / "__init__.py"
REMOTE_SOURCE = ROOT / "remote.py"
SWITCH_SOURCE = ROOT / "switch.py"
SENSOR_SOURCE = ROOT / "sensor.py"
PROFILES_SOURCE = ROOT / "profiles.py"
CLEANUP_SOURCE = ROOT / "cleanup.py"
PACKAGE_HELPER = ROOT / "package.py"
PACKAGE_TEMPLATE = ROOT / "ps5_connect.package.yaml"


def _function(source_path, name, *, class_name=None):
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    scope = tree.body
    if class_name:
        owner = next(node for node in scope
                     if isinstance(node, ast.ClassDef) and node.name == class_name)
        scope = owner.body
    return next(node for node in scope
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                and node.name == name)


def _compile_function(source_path, name, namespace, *, class_name=None):
    node = _function(source_path, name, class_name=class_name)
    module = ast.Module(body=[node], type_ignores=[])
    exec(compile(module, str(source_path), "exec"), namespace)
    return namespace[name]


class _VoluptuousStub:
    Optional = staticmethod(lambda key, **kwargs: key)
    Required = staticmethod(lambda key, **kwargs: key)
    All = staticmethod(lambda *validators: validators)
    In = staticmethod(lambda values: values)
    Match = staticmethod(lambda pattern: pattern)
    Length = staticmethod(lambda **kwargs: kwargs)
    Range = staticmethod(lambda **kwargs: kwargs)
    Schema = staticmethod(lambda fields: fields)


class _ServiceRegistry:
    def __init__(self):
        self.handlers = {}

    def async_register(self, domain, name, handler, **kwargs):
        key = (domain, name)
        if key in self.handlers:
            raise AssertionError(f"duplicate service registration: {key}")
        self.handlers[key] = handler

    def async_remove(self, domain, name):
        self.handlers.pop((domain, name), None)

    def has_service(self, domain, name):
        return (domain, name) in self.handlers


class ServiceLifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def test_entry_setup_restores_setup_services_after_last_entry_was_removed(self):
        services = _ServiceRegistry()
        hass = SimpleNamespace(
            data={}, services=services,
            config_entries=SimpleNamespace(
                async_forward_entry_setups=AsyncMock(),
                async_entries=Mock(return_value=[])),
        )

        def register_admin_service(hass_arg, domain, name, handler, **kwargs):
            hass_arg.services.async_register(domain, name, handler, **kwargs)

        namespace = {
            "DOMAIN": "ps5_connect",
            "PairingManager": object,
            "asyncio": asyncio,
            "vol": _VoluptuousStub,
            "SupportsResponse": SimpleNamespace(ONLY="only", OPTIONAL="optional"),
            "async_register_admin_service": register_admin_service,
        }
        register_services = _compile_function(
            INIT_SOURCE, "_async_register_services", namespace)
        await register_services(hass)
        first_handlers = dict(services.handlers)
        self.assertIn(("ps5_connect", "setup_status"), first_handlers)
        self.assertIn(("ps5_connect", "save_equipment"), first_handlers)

        # Registration must be safe when setup is reached through both hooks.
        await register_services(hass)
        self.assertEqual(services.handlers, first_handlers)

        for name in hass.data["ps5_connect"]["services"]:
            services.async_remove("ps5_connect", name)
        hass.data.pop("ps5_connect")

        class Coordinator:
            def __init__(self, hass, entry, engine):
                self.hass, self.config_entry, self.engine = hass, entry, engine

        namespace.update({
            "_async_register_services": register_services,
            "AvaClient": Mock(),
            "Coordinator": Coordinator,
            "HomeAssistantError": type("HomeAssistantError", (Exception,), {}),
            "PLATFORMS": (),
            "schedule_panel": Mock(),
            "async_install_package": AsyncMock(),
        })
        entry_setup = _compile_function(INIT_SOURCE, "async_setup_entry", namespace)
        entry = SimpleNamespace(entry_id="new", data={"console": "console.local"},
                                options={})
        self.assertTrue(await entry_setup(hass, entry))
        namespace["async_install_package"].assert_awaited_once_with(hass, entry)
        self.assertIn(("ps5_connect", "setup_status"), services.handlers)
        self.assertIn(("ps5_connect", "save_equipment"), services.handlers)

        # Pending pairing is an expected setup state. These services must reach
        # their structured needs_pairing response instead of the engine guard.
        entry.state = SimpleNamespace(value="loaded")
        entry.runtime_data.engine = None
        hass.config_entries.async_entries.return_value = [entry]
        for service, expected in (
                ("users", {"available": False, "reason": "needs_pairing",
                           "users": [], "foreground_uid": 0}),
                ("running_games", {"available": False, "reason": "needs_pairing",
                                   "apps": []})):
            with self.subTest(service=service):
                answer = await services.handlers[("ps5_connect", service)](
                    SimpleNamespace(service=service, data={"entry_id": "new"}))
                self.assertEqual(answer, expected)

    async def test_switching_equipment_route_invalidates_inflight_ava_work(self):
        services = _ServiceRegistry()
        hass = SimpleNamespace(
            data={}, services=services,
            config_entries=SimpleNamespace(
                async_forward_entry_setups=AsyncMock(),
                async_entries=Mock(return_value=[]),
            ),
        )

        def register_admin_service(hass_arg, domain, name, handler, **kwargs):
            hass_arg.services.async_register(domain, name, handler, **kwargs)

        namespace = {
            "DOMAIN": "ps5_connect", "PairingManager": object, "asyncio": asyncio,
            "vol": _VoluptuousStub,
            "SupportsResponse": SimpleNamespace(ONLY="only", OPTIONAL="optional"),
            "async_register_admin_service": register_admin_service,
            "HomeAssistantError": type("HomeAssistantError", (Exception,), {}),
            "AvaClient": Mock(),
            "Coordinator": lambda _hass, _entry, engine: SimpleNamespace(
                engine=engine, mark_ava_offline=Mock(), next_scan=500,
                library={"source": "ava1", "titles": [{"title_id": "PPSA00001"}]},
                async_request_refresh=AsyncMock()),
            "PLATFORMS": (), "schedule_panel": Mock(),
            "async_install_package": AsyncMock(),
        }
        register_services = _compile_function(
            INIT_SOURCE, "_async_register_services", namespace)
        await register_services(hass)
        entry_setup = _compile_function(INIT_SOURCE, "async_setup_entry", namespace)
        entry = SimpleNamespace(
            entry_id="route", title="PS5", state=SimpleNamespace(value="loaded"),
            data={"console": "console.local"},
            options={"setup_has_jailbreak": True, "setup_controller_type": "dualshock4"},
        )
        await entry_setup(hass, entry)
        hass.config_entries.async_entries.return_value = [entry]

        def update_entry(updated, *, options):
            updated.options = options
        hass.config_entries.async_update_entry = Mock(side_effect=update_entry)
        namespace["validate_equipment"] = Mock(return_value={
            "has_jailbreak": False, "controller_type": "dualshock4"})

        answer = await services.handlers[("ps5_connect", "save_equipment")](
            SimpleNamespace(service="save_equipment", data={
                "entry_id": "route", "has_jailbreak": False,
                "controller_type": "dualshock4"}))

        self.assertEqual(answer, {"has_jailbreak": False,
                                  "controller_type": "dualshock4"})
        entry.runtime_data.mark_ava_offline.assert_called_once_with(failed=False)
        self.assertIsNone(entry.runtime_data.library)
        entry.runtime_data.async_request_refresh.assert_awaited_once()


class RemoteRefreshTests(unittest.IsolatedAsyncioTestCase):
    async def test_turn_on_does_not_duplicate_the_start_service_refresh(self):
        turn_on = _compile_function(REMOTE_SOURCE, "async_turn_on", {
            "DOMAIN": "ps5_connect",
        }, class_name="ConsoleRemote")
        services = SimpleNamespace(async_call=AsyncMock())
        coordinator = SimpleNamespace(
            config_entry=SimpleNamespace(entry_id="entry"),
            async_request_refresh=AsyncMock(),
        )
        remote = SimpleNamespace(hass=SimpleNamespace(services=services),
                                 coordinator=coordinator)

        await turn_on(remote)

        services.async_call.assert_awaited_once_with(
            "ps5_connect", "start_bluetooth",
            {"entry_id": "entry", "language": "eng"}, blocking=True)
        coordinator.async_request_refresh.assert_not_awaited()

    async def test_power_switch_does_not_duplicate_the_start_service_refresh(self):
        turn_on = _compile_function(SWITCH_SOURCE, "async_turn_on", {
            "DOMAIN": "ps5_connect",
        }, class_name="ConsolePowerSwitch")
        services = SimpleNamespace(async_call=AsyncMock())
        coordinator = SimpleNamespace(
            config_entry=SimpleNamespace(entry_id="entry", options={
                "setup_bt_controller": "pad", "setup_bt_verified": True}),
            async_request_refresh=AsyncMock(),
        )
        power_switch = SimpleNamespace(hass=SimpleNamespace(services=services),
                                       coordinator=coordinator)

        await turn_on(power_switch)

        services.async_call.assert_awaited_once_with(
            "ps5_connect", "start_bluetooth",
            {"entry_id": "entry", "language": "eng"}, blocking=True)
        coordinator.async_request_refresh.assert_not_awaited()

    async def test_turn_off_does_not_duplicate_the_power_service_refresh(self):
        turn_off = _compile_function(REMOTE_SOURCE, "async_turn_off", {
            "DOMAIN": "ps5_connect",
        }, class_name="ConsoleRemote")
        services = SimpleNamespace(async_call=AsyncMock())
        coordinator = SimpleNamespace(
            config_entry=SimpleNamespace(entry_id="entry"),
            async_request_refresh=AsyncMock(),
        )
        remote = SimpleNamespace(hass=SimpleNamespace(services=services),
                                 coordinator=coordinator)

        await turn_off(remote)

        services.async_call.assert_awaited_once_with(
            "ps5_connect", "power",
            {"entry_id": "entry", "action": "shutdown"}, blocking=True)
        coordinator.async_request_refresh.assert_not_awaited()


class CleanupServiceTests(unittest.TestCase):
    def test_services_and_runtime_survive_removing_one_of_multiple_entries(self):
        tree = ast.parse(CLEANUP_SOURCE.read_text(encoding="utf-8"))
        helper = next(node for node in tree.body
                      if isinstance(node, ast.FunctionDef)
                      and node.name == "_cleanup_runtime_services")
        namespace = {"DOMAIN": "ps5_connect"}
        exec(compile(ast.Module(body=[helper], type_ignores=[]),
                     str(CLEANUP_SOURCE), "exec"), namespace)

        class Services(_ServiceRegistry):
            def async_remove(self, domain, name):
                super().async_remove(domain, name)

        runtime = {"services": ["setup_status", "save_equipment"]}
        hass = SimpleNamespace(data={"ps5_connect": runtime}, services=Services())
        for name in runtime["services"]:
            hass.services.async_register("ps5_connect", name, Mock())

        namespace["_cleanup_runtime_services"](hass, runtime, last=False)
        self.assertEqual(len(hass.services.handlers), 2)
        self.assertIs(hass.data["ps5_connect"], runtime)

        namespace["_cleanup_runtime_services"](hass, runtime, last=True)
        self.assertEqual(hass.services.handlers, {})
        self.assertNotIn("ps5_connect", hass.data)


class CleanupArtworkTests(unittest.TestCase):
    def test_uninstall_removes_y2jb_sidecar_and_keeps_ps5upload_artwork(self):
        namespace = {"Path": Path, "re": re, "DOMAIN": "ps5_connect"}
        folder = _compile_function(CLEANUP_SOURCE, "_folder", namespace)
        namespace["_folder"] = folder
        remove_art = _compile_function(CLEANUP_SOURCE, "_remove_art", namespace)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            managed = root / "www" / "ps5_connect"
            managed.mkdir(parents=True)
            current = managed / "PPSA01650.png"
            y2jb = managed / "PPSA01650-y2jb.png"
            unrelated_sidecar = managed / "PPSA99999-y2jb.png"
            user_file = managed / "custom.png"
            current.write_bytes(b"current icon")
            y2jb.write_bytes(b"preserved Y2JB icon")
            unrelated_sidecar.write_bytes(b"unrelated title")
            user_file.write_bytes(b"unrelated user art")
            ps5upload = root / "www" / "ps5"
            ps5upload.mkdir()
            old_art = ps5upload / "PPSA01650.png"
            old_art.write_bytes(b"PS5Upload cache")

            remove_art(root)

            self.assertFalse(current.exists())
            self.assertFalse(y2jb.exists())
            self.assertTrue(unrelated_sidecar.exists())
            self.assertTrue(user_file.exists())
            self.assertTrue(old_art.exists())


class PendingCoordinatorTests(unittest.IsolatedAsyncioTestCase):
    def test_ava_retry_delay_grows_to_five_minutes_and_stops_while_asleep(self):
        now = 100
        namespace = {"monotonic": lambda: now}
        mark_offline = _compile_function(
            INIT_SOURCE, "mark_ava_offline", namespace, class_name="Coordinator")
        probe_allowed = _compile_function(
            INIT_SOURCE, "ava_probe_allowed", namespace, class_name="Coordinator")
        route_enabled = _compile_function(
            INIT_SOURCE, "ava_route_enabled", namespace, class_name="Coordinator")
        coordinator = SimpleNamespace(
            ava_online=False, ava_failures=0, next_ava_probe=0, foreground_uid=0,
            console_state="on", async_update_listeners=Mock())
        coordinator.ava_route_enabled = MethodType(route_enabled, coordinator)
        delays = []
        for _ in range(6):
            mark_offline(coordinator)
            delays.append(coordinator.next_ava_probe - now)
        self.assertEqual(delays, [30, 60, 120, 240, 300, 300])
        self.assertFalse(probe_allowed(coordinator))
        coordinator.console_state = "rest"
        coordinator.next_ava_probe = 0
        self.assertFalse(probe_allowed(coordinator))

    def test_offline_transition_retains_titles_as_stale_and_clears_activity(self):
        cached = {"titles": [{"title_id": "PPSA00001"}], "available": True,
                  "incomplete": False, "source": "ava1", "stale": False}
        namespace = {"monotonic": lambda: 100, "asyncio": asyncio}
        mark_offline = _compile_function(INIT_SOURCE, "mark_ava_offline", namespace,
                                         class_name="Coordinator")
        coordinator = SimpleNamespace(
            ava_online=True, ava_failures=0, next_ava_probe=0, foreground_uid=7,
            console_state="on", data=[{"title_id": "PPSA00001"}], library=cached,
            config_entry=SimpleNamespace(options={"setup_has_jailbreak": True}),
            cover_task=None, async_update_listeners=Mock(),
            unavailable_library=lambda library: {**library, "available": False,
                "reason": "ava_unreachable", "stale": bool(library), "incomplete": True})

        mark_offline(coordinator)

        self.assertEqual(coordinator.data, [])
        self.assertEqual(coordinator.foreground_uid, 0)
        self.assertFalse(coordinator.ava_online)
        self.assertEqual(coordinator.library["titles"], cached["titles"])
        self.assertFalse(coordinator.library["available"])
        self.assertTrue(coordinator.library["stale"])
        self.assertTrue(coordinator.library["incomplete"])

    async def test_ava_read_rethrows_non_transport_pairing_and_protocol_errors(self):
        base_error = type("EngineError", (Exception,), {})
        transport_error = type("AvaTransportError", (base_error,), {})
        pairing_error = type("PairingError", (base_error,), {})
        protocol_error = type("AvaProtocolError", (base_error,), {})
        namespace = {"asyncio": asyncio, "monotonic": lambda: 100,
                     "AvaTransportError": transport_error}
        read = _compile_function(INIT_SOURCE, "async_ava_read", namespace,
                                 class_name="Coordinator")
        mark_offline = _compile_function(INIT_SOURCE, "mark_ava_offline", namespace,
                                         class_name="Coordinator")
        mark_online = _compile_function(INIT_SOURCE, "mark_ava_online", namespace,
                                        class_name="Coordinator")
        allowed = _compile_function(INIT_SOURCE, "ava_probe_allowed", namespace,
                                    class_name="Coordinator")
        route_enabled = _compile_function(INIT_SOURCE, "ava_route_enabled", namespace,
                                          class_name="Coordinator")
        coordinator = SimpleNamespace(
            ava_read_lock=asyncio.Lock(), ava_online=False, ava_failures=0,
            next_ava_probe=0, foreground_uid=0, console_state="on",
            async_update_listeners=Mock())
        coordinator.mark_ava_offline = MethodType(mark_offline, coordinator)
        coordinator.mark_ava_online = MethodType(mark_online, coordinator)
        coordinator.ava_probe_allowed = MethodType(allowed, coordinator)
        coordinator.ava_route_enabled = MethodType(route_enabled, coordinator)

        for error in (pairing_error("identity mismatch"),
                      protocol_error("invalid frame")):
            async def fail(error=error):
                raise error
            with self.assertRaises(type(error)):
                await read(coordinator, fail)
        self.assertFalse(coordinator.ava_online)
        self.assertEqual(coordinator.ava_failures, 0)

    async def test_explicit_ava_reads_raise_transport_failure_and_force_resets_refreshes(self):
        transport_error = type("AvaTransportError", (Exception,), {})
        namespace = {"asyncio": asyncio, "monotonic": lambda: 100,
                     "AvaTransportError": transport_error}
        read = _compile_function(INIT_SOURCE, "async_ava_read", namespace,
                                 class_name="Coordinator")
        coordinator = SimpleNamespace(
            ava_read_lock=asyncio.Lock(), ava_online=False, ava_failures=2,
            next_ava_probe=200, next_scan=300, next_user_scan=400,
            foreground_uid=0, console_state="on", ava_generation=0,
            ava_route_enabled=Mock(return_value=True),
            ava_probe_allowed=Mock(return_value=False),
            mark_ava_offline=Mock(), mark_ava_online=Mock())
        operation = AsyncMock(return_value=None)

        with self.assertRaises(transport_error):
            await read(coordinator, operation, propagate=True)
        operation.assert_not_awaited()

        coordinator.ava_probe_allowed.return_value = True
        coordinator.mark_ava_online = Mock(side_effect=lambda: setattr(
            coordinator, "ava_online", True))
        self.assertEqual(await read(coordinator, operation, force=True), (True, None))
        self.assertEqual(coordinator.next_scan, 0)
        self.assertEqual(coordinator.next_user_scan, 0)
        operation.assert_awaited_once()

    def _coordinator_with_ava_methods(self, *, console_state="on"):
        transport_error = type("AvaTransportError", (Exception,), {})
        namespace = {"asyncio": asyncio, "monotonic": lambda: 100,
                     "AvaTransportError": transport_error}
        coordinator = SimpleNamespace(
            config_entry=SimpleNamespace(data={"console": "console.local"},
                                         options={"setup_has_jailbreak": True}),
            ava_read_lock=asyncio.Lock(), ava_online=False, ava_generation=0,
            console_state_generation=0, ava_verified_state_generation=None,
            ava_failures=0, next_ava_probe=0, console_state=console_state,
            next_scan=300, next_user_scan=400, foreground_uid=0,
            data=[], users=[], library=None, cover_task=None,
            async_update_listeners=Mock(), unavailable_library=lambda value: value,
        )
        for method in ("ava_route_enabled", "ava_probe_allowed", "mark_ava_online",
                       "mark_ava_offline", "async_ava_read"):
            function = _compile_function(INIT_SOURCE, method, namespace,
                                         class_name="Coordinator")
            setattr(coordinator, method, MethodType(function, coordinator))
        return coordinator, transport_error

    async def test_forced_availability_check_can_confirm_resting_console_connection(self):
        coordinator, _ = self._coordinator_with_ava_methods(console_state="rest")
        connect = AsyncMock(return_value=None)

        available, _ = await coordinator.async_ava_read(connect, force=True)

        self.assertTrue(available)
        self.assertTrue(coordinator.ava_online)
        self.assertEqual(coordinator.console_state, "rest")
        connect.assert_awaited_once()

        users = AsyncMock(return_value=[{"uid": 7}])
        available, user_rows = await coordinator.async_ava_read(users)
        self.assertTrue(available)
        self.assertEqual(user_rows, [{"uid": 7}])
        pin_status = AsyncMock(return_value={"state": "waiting", "pin": "12345678"})
        available, pin = await coordinator.async_ava_read(pin_status)
        self.assertTrue(available)
        self.assertEqual(pin["pin"], "12345678")

        async def executor(function, *args):
            return function(*args)
        coordinator.hass = SimpleNamespace(async_add_executor_job=executor)
        coordinator.engine = SimpleNamespace(running=AsyncMock())
        coordinator.console_state = "on"
        host_status = {"console_state": "rest"}
        update_namespace = {
            "asyncio": asyncio,
            "HostError": type("HostError", (Exception,), {}),
            "EngineError": type("EngineError", (Exception,), {}),
            "UpdateFailed": type("UpdateFailed", (Exception,), {}),
            "require_host_console": Mock(return_value=host_status),
            "monotonic": lambda: 100, "LOGGER": Mock(),
        }
        update = _compile_function(INIT_SOURCE, "_async_update_data", update_namespace,
                                   class_name="Coordinator")
        coordinator._async_update_data = MethodType(update, coordinator)
        await coordinator._async_update_data()
        retry = AsyncMock(return_value=[{"uid": 8}])
        available, _ = await coordinator.async_ava_read(retry)
        self.assertFalse(available)
        retry.assert_not_awaited()

    async def test_forced_connect_result_is_discarded_if_route_changes_in_flight(self):
        coordinator, _ = self._coordinator_with_ava_methods()
        connect_started, release = asyncio.Event(), asyncio.Event()

        async def connect():
            connect_started.set()
            await release.wait()
            return None

        request = asyncio.create_task(coordinator.async_ava_read(connect, force=True))
        await connect_started.wait()
        coordinator.config_entry.options["setup_has_jailbreak"] = False
        coordinator.mark_ava_offline(failed=False)
        release.set()

        available, _ = await request

        self.assertFalse(available)
        self.assertFalse(coordinator.ava_online)

    async def test_queued_ava_read_does_not_reopen_connection_after_route_changes(self):
        coordinator, _ = self._coordinator_with_ava_methods()
        coordinator.ava_online = True
        started, release = asyncio.Event(), asyncio.Event()
        calls = []

        async def active_read():
            calls.append("active")
            started.set()
            await release.wait()
            return "stale"

        async def queued_read():
            calls.append("queued")
            return "must not run"

        active = asyncio.create_task(coordinator.async_ava_read(active_read))
        await started.wait()
        queued = asyncio.create_task(coordinator.async_ava_read(queued_read))
        await asyncio.sleep(0)
        coordinator.config_entry.options["setup_has_jailbreak"] = False
        coordinator.mark_ava_offline(failed=False)
        release.set()

        self.assertEqual(await active, (False, None))
        self.assertEqual(await queued, (False, None))
        self.assertEqual(calls, ["active"])
        self.assertFalse(coordinator.ava_online)

    async def test_avatar_fallback_only_swallows_rpc_errors(self):
        engine_error = type("EngineError", (Exception,), {})
        transport_error = type("AvaTransportError", (engine_error,), {})
        rpc_error = type("RpcError", (engine_error,), {})
        pairing_error = type("PairingError", (engine_error,), {})
        protocol_error = type("AvaProtocolError", (engine_error,), {})
        load_users = _compile_function(PROFILES_SOURCE, "users_with_avatars", {
            "AvaTransportError": transport_error,
            "RpcError": rpc_error,
            "EngineError": engine_error,
            "profile_users": lambda _info: [{"uid": 7}],
        })

        rpc_engine = SimpleNamespace(
            profile_info=AsyncMock(return_value={"uid": 7}),
            avatar=AsyncMock(side_effect=rpc_error("avatar missing")))
        result = await load_users(rpc_engine)
        self.assertEqual(result["users"], [{"uid": 7}])

        for error in (transport_error("socket"), pairing_error("identity changed"),
                      protocol_error("malformed frame")):
            engine = SimpleNamespace(
                profile_info=AsyncMock(return_value={"uid": 7}),
                avatar=AsyncMock(side_effect=error))
            with self.assertRaises(type(error)):
                await load_users(engine)

    async def test_queued_ava_reads_recheck_backoff_after_first_transport_failure(self):
        now = 100
        transport_error = type("AvaTransportError", (Exception,), {})
        namespace = {"asyncio": asyncio, "monotonic": lambda: now,
                     "AvaTransportError": transport_error}
        read = _compile_function(INIT_SOURCE, "async_ava_read", namespace,
                                 class_name="Coordinator")
        mark_offline = _compile_function(INIT_SOURCE, "mark_ava_offline", namespace,
                                         class_name="Coordinator")
        mark_online = _compile_function(INIT_SOURCE, "mark_ava_online", namespace,
                                        class_name="Coordinator")
        probe_allowed = _compile_function(INIT_SOURCE, "ava_probe_allowed", namespace,
                                          class_name="Coordinator")
        route_enabled = _compile_function(INIT_SOURCE, "ava_route_enabled", namespace,
                                           class_name="Coordinator")
        coordinator = SimpleNamespace(
            ava_read_lock=asyncio.Lock(), ava_online=True, ava_failures=0,
            next_ava_probe=0, foreground_uid=7, console_state="on",
            async_update_listeners=Mock())
        coordinator.mark_ava_offline = MethodType(mark_offline, coordinator)
        coordinator.mark_ava_online = MethodType(mark_online, coordinator)
        coordinator.ava_probe_allowed = MethodType(probe_allowed, coordinator)
        coordinator.ava_route_enabled = MethodType(route_enabled, coordinator)
        started, release = asyncio.Event(), asyncio.Event()
        calls = []

        async def first_read():
            calls.append("first")
            started.set()
            await release.wait()
            raise transport_error("disconnected")

        async def queued_read():
            calls.append("queued")
            return "must not run"

        first = asyncio.create_task(read(coordinator, first_read))
        await started.wait()
        queued = asyncio.create_task(read(coordinator, queued_read))
        await asyncio.sleep(0)
        release.set()

        self.assertEqual(await first, (False, None))
        self.assertEqual(await queued, (False, None))
        self.assertEqual(calls, ["first"])
        self.assertFalse(coordinator.ava_online)
        self.assertEqual(coordinator.next_ava_probe, now + 30)

    async def test_success_arriving_after_rest_transition_is_discarded(self):
        namespace = {"asyncio": asyncio, "monotonic": lambda: 100,
                     "AvaTransportError": type("AvaTransportError", (Exception,), {})}
        read = _compile_function(INIT_SOURCE, "async_ava_read", namespace,
                                 class_name="Coordinator")
        mark_offline = _compile_function(INIT_SOURCE, "mark_ava_offline", namespace,
                                         class_name="Coordinator")
        mark_online = _compile_function(INIT_SOURCE, "mark_ava_online", namespace,
                                        class_name="Coordinator")
        allowed = _compile_function(INIT_SOURCE, "ava_probe_allowed", namespace,
                                    class_name="Coordinator")
        route_enabled = _compile_function(INIT_SOURCE, "ava_route_enabled", namespace,
                                          class_name="Coordinator")
        coordinator = SimpleNamespace(
            ava_read_lock=asyncio.Lock(), ava_online=True, ava_generation=0,
            ava_failures=0, next_ava_probe=0, foreground_uid=7,
            console_state="on", next_scan=0, next_user_scan=0,
            config_entry=SimpleNamespace(options={}), data=[{"title_id": "PPSA00001"}],
            users=[{"uid": 7}], library=None, cover_task=None,
            async_update_listeners=Mock(),
            unavailable_library=lambda value: value)
        coordinator.mark_ava_offline = MethodType(mark_offline, coordinator)
        coordinator.mark_ava_online = MethodType(mark_online, coordinator)
        coordinator.ava_probe_allowed = MethodType(allowed, coordinator)
        coordinator.ava_route_enabled = MethodType(route_enabled, coordinator)
        started, release = asyncio.Event(), asyncio.Event()

        async def delayed_success():
            started.set()
            await release.wait()
            return [{"title_id": "PPSA00001"}]

        request = asyncio.create_task(read(coordinator, delayed_success))
        await started.wait()
        coordinator.console_state = "rest"
        coordinator.mark_ava_offline(failed=False)
        release.set()

        self.assertEqual(await request, (False, None))
        self.assertFalse(coordinator.ava_online)
        self.assertEqual(coordinator.data, [])
        self.assertEqual(coordinator.foreground_uid, 0)

    async def test_unknown_to_on_resets_backoff_and_refreshes_users_immediately(self):
        now = 1000
        async def executor(function, *args):
            return function(*args)

        engine = SimpleNamespace(
            running=AsyncMock(return_value=[]),
            profile_info=AsyncMock(return_value={"uid": 7, "users": []}),
            games=AsyncMock())
        hass = SimpleNamespace(async_add_executor_job=executor)
        coordinator = SimpleNamespace(
            hass=hass,
            config_entry=SimpleNamespace(data={"console": "console.local"},
                                         options={"setup_has_jailbreak": True},
                                         async_create_background_task=Mock()),
            engine=engine, console_state="unknown", ava_online=False, ava_generation=0,
            ava_failures=5, next_ava_probe=now + 300, next_scan=0,
            next_user_scan=0, users=[], foreground_uid=0,
            ava_read_lock=asyncio.Lock(),
            release_status=SimpleNamespace(next_check=10**12), release_task=None,
            refresh_library=AsyncMock(return_value={"available": True}),
            async_update_listeners=Mock())
        namespace = {
            "HostError": type("HostError", (Exception,), {}),
            "EngineError": type("EngineError", (Exception,), {}),
            "AvaTransportError": type("AvaTransportError", (Exception,), {}),
            "UpdateFailed": type("UpdateFailed", (Exception,), {}),
            "require_host_console": lambda _console: {"console_state": "on"},
            "monotonic": lambda: now, "LOGGER": Mock(),
            "profile_users": lambda _info: [{"uid": 7}],
            "asyncio": asyncio,
        }
        for method in ("mark_ava_online", "mark_ava_offline", "ava_route_enabled", "ava_probe_allowed",
                       "async_ava_read", "_async_update_data"):
            function = _compile_function(INIT_SOURCE, method, namespace,
                                         class_name="Coordinator")
            setattr(coordinator, method, MethodType(function, coordinator))

        result = await coordinator._async_update_data()

        self.assertEqual(result, [])
        self.assertEqual(coordinator.next_ava_probe, 0)
        engine.running.assert_awaited_once()
        engine.profile_info.assert_awaited_once()
        self.assertEqual(coordinator.users, [{"uid": 7}])
        self.assertEqual(coordinator.foreground_uid, 7)

    async def test_cover_sync_stops_after_first_ava_failure(self):
        transport_error = type("AvaTransportError", (Exception,), {})
        calls = []

        async def unavailable(_operation, *, force=False):
            calls.append("attempt")
            return False, None

        async def executor(function, *args):
            return function(*args)

        coordinator = SimpleNamespace(
            hass=SimpleNamespace(async_add_executor_job=executor),
            art_folder="/art", engine=SimpleNamespace(), retry_icons={},
            async_ava_read=unavailable, mark_ava_offline=Mock(),
            config_entry=SimpleNamespace(options={"setup_has_jailbreak": True}))
        namespace = {
            "AvaTransportError": transport_error,
            "EngineError": type("EngineError", (Exception,), {}),
            "OSError": OSError, "ValueError": ValueError,
            "missing_icons": lambda _folder, _ids: ["A", "B", "C"],
            "fetch_icon": AsyncMock(), "save_icon": Mock(),
            "monotonic": lambda: 100, "asyncio": asyncio,
            "LOGGER": Mock(),
        }
        sync_artwork = _compile_function(INIT_SOURCE, "sync_artwork", namespace,
                                         class_name="Coordinator")

        await sync_artwork(coordinator, ["A", "B", "C"])

        self.assertEqual(calls, ["attempt"])

    async def test_unpaired_pending_setup_is_not_reported_as_coordinator_failure(self):
        async def executor(function, *args):
            return function(*args)

        hass = SimpleNamespace(async_add_executor_job=executor)
        entry = SimpleNamespace(
            data={"console": "console.local"},
            options={"setup_has_jailbreak": True},
        )
        coordinator = SimpleNamespace(
            hass=hass, config_entry=entry, engine=None,
            console_state="unknown", next_scan=0, next_user_scan=0,
            ava_online=False, mark_ava_offline=Mock(),
            release_status=SimpleNamespace(next_check=10**12),
            release_task=None,
        )
        namespace = {
            "HostError": type("HostError", (Exception,), {}),
            "EngineError": type("EngineError", (Exception,), {}),
            "UpdateFailed": type("UpdateFailed", (Exception,), {}),
            "require_host_console": lambda _console: {"console_state": "off"},
        }
        update_data = _compile_function(
            INIT_SOURCE, "_async_update_data", namespace,
            class_name="Coordinator")
        result = await update_data(coordinator)
        self.assertEqual(result, [])
        self.assertEqual(coordinator.console_state, "off")

    async def test_rest_state_skips_all_automatic_ava_reads(self):
        now = 100
        async def executor(function, *args):
            return function(*args)

        engine = SimpleNamespace(running=AsyncMock(), profile_info=AsyncMock(),
                                 games=AsyncMock())
        hass = SimpleNamespace(async_add_executor_job=executor)
        def mark_offline(*, failed=True):
            coordinator.ava_online = False
            coordinator.foreground_uid = 0
            if failed:
                coordinator.next_ava_probe = now + 30
        coordinator = SimpleNamespace(
            hass=hass,
            config_entry=SimpleNamespace(data={"console": "console.local"},
                                         options={"setup_has_jailbreak": True}),
            engine=engine, console_state="on", ava_online=True, users=[{"uid": 7}],
            foreground_uid=7, next_user_scan=0, next_scan=0,
            release_status=SimpleNamespace(next_check=10**12), release_task=None,
            mark_ava_offline=Mock(side_effect=mark_offline),
        )
        namespace = {
            "HostError": type("HostError", (Exception,), {}),
            "EngineError": type("EngineError", (Exception,), {}),
            "AvaTransportError": type("AvaTransportError", (Exception,), {}),
            "UpdateFailed": type("UpdateFailed", (Exception,), {}),
            "require_host_console": lambda _console: {"console_state": "rest"},
            "monotonic": lambda: now,
            "LOGGER": Mock(),
        }
        update_data = _compile_function(
            INIT_SOURCE, "_async_update_data", namespace,
            class_name="Coordinator")

        result = await update_data(coordinator)

        self.assertEqual(result, [])
        self.assertEqual(coordinator.console_state, "rest")
        self.assertFalse(coordinator.ava_online)
        engine.running.assert_not_awaited()
        engine.profile_info.assert_not_awaited()
        engine.games.assert_not_awaited()

    async def test_known_offline_library_read_returns_stale_data_without_opening_ava1(self):
        cached = {"titles": [{"title_id": "PPSA00001"}], "incomplete": False,
                  "source": "ava1", "available": True, "stale": False}
        engine = SimpleNamespace(games=AsyncMock())
        coordinator = SimpleNamespace(
            config_entry=SimpleNamespace(options={"setup_has_jailbreak": True}),
            engine=engine, library=cached, console_state="off", ava_online=True,
            next_scan=0, library_lock=asyncio.Lock(),
            ava_probe_allowed=Mock(return_value=False),
            mark_ava_offline=Mock(),
            unavailable_library=lambda value: {**value, "available": False,
                "reason": "ava_unreachable", "stale": bool(value), "incomplete": True},
        )
        refresh_library = _compile_function(
            INIT_SOURCE, "refresh_library", {
                "EngineError": type("EngineError", (Exception,), {}),
                "AvaTransportError": type("AvaTransportError", (Exception,), {}),
                "monotonic": lambda: 100,
            }, class_name="Coordinator")

        result = await refresh_library(coordinator, force=True)

        self.assertEqual(result["titles"], cached["titles"])
        self.assertTrue(result["stale"])
        self.assertTrue(result["incomplete"])
        self.assertFalse(result["available"])
        self.assertIs(coordinator.library, cached)
        coordinator.mark_ava_offline.assert_called_once_with(failed=False)
        engine.games.assert_not_awaited()

    async def test_profile_transport_failure_stops_the_library_read_in_same_update(self):
        now = 100
        transport_error = type("AvaTransportError", (Exception,), {})
        async def executor(function, *args):
            return function(*args)

        engine = SimpleNamespace(running=AsyncMock(return_value=[]),
                                 profile_info=AsyncMock(side_effect=transport_error("offline")),
                                 games=AsyncMock())
        hass = SimpleNamespace(async_add_executor_job=executor)
        def mark_offline(*, failed=True):
            coordinator.ava_online = False
            coordinator.foreground_uid = 0
            if failed:
                coordinator.next_ava_probe = now + 30
        coordinator = SimpleNamespace(
            hass=hass,
            config_entry=SimpleNamespace(data={"console": "console.local"},
                                         options={"setup_has_jailbreak": True}),
            engine=engine, console_state="on", ava_online=False, ava_failures=0,
            next_ava_probe=0, users=[{"uid": 7}], foreground_uid=7,
            ava_read_lock=asyncio.Lock(),
            ava_route_enabled=Mock(return_value=True),
            ava_probe_allowed=Mock(return_value=True),
            next_user_scan=0, next_scan=0,
            release_status=SimpleNamespace(next_check=10**12), release_task=None,
            mark_ava_online=Mock(), mark_ava_offline=Mock(side_effect=mark_offline),
            refresh_library=AsyncMock(),
        )
        namespace = {
            "HostError": type("HostError", (Exception,), {}),
            "EngineError": type("EngineError", (Exception,), {}),
            "AvaTransportError": transport_error,
            "UpdateFailed": type("UpdateFailed", (Exception,), {}),
            "require_host_console": lambda _console: {"console_state": "on"},
            "monotonic": lambda: now,
            "LOGGER": Mock(),
        }
        update_data = _compile_function(
            INIT_SOURCE, "_async_update_data", namespace,
            class_name="Coordinator")
        read = _compile_function(INIT_SOURCE, "async_ava_read", {
            "asyncio": asyncio, "AvaTransportError": transport_error,
        }, class_name="Coordinator")
        coordinator.async_ava_read = MethodType(read, coordinator)

        result = await update_data(coordinator)

        self.assertEqual(result, [])
        coordinator.mark_ava_offline.assert_called_once_with()
        engine.games.assert_not_awaited()
        coordinator.refresh_library.assert_not_awaited()

    async def test_cover_transport_failure_marks_ava_offline_and_stops_the_sync(self):
        transport_error = type("AvaTransportError", (Exception,), {})
        class Connection:
            async def __aenter__(self):
                raise transport_error("offline")

            async def __aexit__(self, *args):
                return False

        async def executor(function, *args):
            return function(*args)

        coordinator = SimpleNamespace(
            hass=SimpleNamespace(async_add_executor_job=executor),
            art_folder="/art", engine=SimpleNamespace(connection=lambda: Connection()),
            retry_icons={}, mark_ava_offline=Mock(), mark_ava_online=Mock(),
            ava_read_lock=asyncio.Lock(), ava_probe_allowed=Mock(return_value=True),
            ava_route_enabled=Mock(return_value=True),
            ava_online=False, ava_failures=0, next_ava_probe=0, foreground_uid=0,
            console_state="on")
        read = _compile_function(INIT_SOURCE, "async_ava_read", {
            "asyncio": asyncio, "AvaTransportError": transport_error,
        }, class_name="Coordinator")
        coordinator.async_ava_read = MethodType(read, coordinator)
        sync_artwork = _compile_function(
            INIT_SOURCE, "sync_artwork", {
                "AvaTransportError": transport_error,
                "EngineError": type("EngineError", (Exception,), {}),
                "OSError": OSError, "ValueError": ValueError,
                "missing_icons": lambda _folder, _ids: ["PPSA00001"],
                "fetch_icon": AsyncMock(), "save_icon": Mock(),
                "monotonic": lambda: 100, "asyncio": asyncio,
                "LOGGER": Mock(),
            }, class_name="Coordinator")

        await sync_artwork(coordinator, ["PPSA00001"])

        coordinator.mark_ava_offline.assert_called_once_with()

    async def test_transport_disconnect_is_recoverable_and_backs_off_without_secondary_reads(self):
        now = 100
        transport_error = type("AvaTransportError", (Exception,), {})
        async def executor(function, *args):
            return function(*args)

        engine = SimpleNamespace(
            running=AsyncMock(side_effect=transport_error("offline")),
            profile_info=AsyncMock(), games=AsyncMock())
        hass = SimpleNamespace(async_add_executor_job=executor)
        def mark_offline(*, failed=True):
            coordinator.ava_online = False
            coordinator.foreground_uid = 0
            if failed:
                coordinator.next_ava_probe = now + 30
        coordinator = SimpleNamespace(
            hass=hass,
            config_entry=SimpleNamespace(data={"console": "console.local"},
                                         options={"setup_has_jailbreak": True}),
            engine=engine, console_state="on", ava_online=True, users=[{"uid": 7}],
            foreground_uid=7, next_user_scan=0, next_scan=0,
            ava_read_lock=asyncio.Lock(),
            ava_route_enabled=Mock(return_value=True),
            ava_probe_allowed=Mock(return_value=True),
            release_status=SimpleNamespace(next_check=10**12), release_task=None,
            mark_ava_offline=Mock(side_effect=mark_offline),
        )
        namespace = {
            "HostError": type("HostError", (Exception,), {}),
            "EngineError": type("EngineError", (Exception,), {}),
            "AvaTransportError": transport_error,
            "UpdateFailed": type("UpdateFailed", (Exception,), {}),
            "require_host_console": lambda _console: {"console_state": "on"},
            "monotonic": lambda: now,
            "LOGGER": Mock(),
        }
        update_data = _compile_function(
            INIT_SOURCE, "_async_update_data", namespace,
            class_name="Coordinator")
        read = _compile_function(INIT_SOURCE, "async_ava_read", {
            "asyncio": asyncio, "AvaTransportError": transport_error,
        }, class_name="Coordinator")
        coordinator.async_ava_read = MethodType(read, coordinator)

        result = await update_data(coordinator)

        self.assertEqual(result, [])
        self.assertFalse(coordinator.ava_online)
        coordinator.mark_ava_offline.assert_called_once()
        self.assertGreater(coordinator.next_ava_probe, now)
        engine.profile_info.assert_not_awaited()
        engine.games.assert_not_awaited()


class OptionsFlowLifecycleTests(unittest.TestCase):
    def test_setup_sensor_does_not_add_a_listener_to_options_flow_with_reload(self):
        tree = ast.parse(SENSOR_SOURCE.read_text(encoding="utf-8"))
        setup_state = next(node for node in tree.body
                           if isinstance(node, ast.ClassDef) and node.name == "SetupState")
        method_names = {node.name for node in setup_state.body
                        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
        self.assertNotIn("async_added_to_hass", method_names)
        self.assertNotIn("_changed", method_names)


class PackageProvisioningTests(unittest.IsolatedAsyncioTestCase):
    def load_package_helper(self):
        spec = importlib.util.spec_from_file_location(
            "ps5_connect_package_under_test", PACKAGE_HELPER)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_bundled_package_matches_the_repository_configuration(self):
        package = self.load_package_helper()
        repository_package = Path(__file__).resolve().parents[2] / "homeassistant" / "ps5_connect.yaml"
        self.assertTrue(package.is_official_package(
            repository_package.read_text(encoding="utf-8"), PACKAGE_TEMPLATE))

    def test_reinstall_regenerates_official_package_for_registered_entity_ids(self):
        package = self.load_package_helper()
        entity_ids = {
            "console_player": "media_player.ps5_connect_console_a",
            "power_sensor": "sensor.ps5_connect_console_a_ps5_power_state",
            "power_switch": "switch.ps5_connect_console_a_ps5_power",
            "console_remote": "remote.ps5_connect_console_a_ps5_remote",
        }
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root) / "packages"
            folder.mkdir()
            neighbor = folder / "ps5_connect.yaml.tmp"
            neighbor.write_text("keep local file", encoding="utf-8")
            self.assertTrue(package.ensure_package(
                root, entity_ids, source_path=PACKAGE_TEMPLATE))
            destination = Path(root) / "packages" / "ps5_connect.yaml"
            self.assertEqual(neighbor.read_text(encoding="utf-8"), "keep local file")
            content = destination.read_text(encoding="utf-8")
            for entity_id in entity_ids.values():
                self.assertIn(entity_id, content)
            self.assertNotIn("@@", content)
            self.assertTrue(package.is_official_package(content, PACKAGE_TEMPLATE))
            self.assertFalse(package.ensure_package(
                root, entity_ids, source_path=PACKAGE_TEMPLATE))

    def test_reinstall_never_overwrites_a_customized_package(self):
        package = self.load_package_helper()
        entity_ids = {
            "console_player": "media_player.ps5_connect_console_b",
            "power_sensor": "sensor.ps5_connect_console_b_ps5_power_state",
            "power_switch": "switch.ps5_connect_console_b_ps5_power",
            "console_remote": "remote.ps5_connect_console_b_ps5_remote",
        }
        with tempfile.TemporaryDirectory() as root:
            package.ensure_package(root, entity_ids, source_path=PACKAGE_TEMPLATE)
            destination = Path(root) / "packages" / "ps5_connect.yaml"
            customized = destination.read_text(encoding="utf-8") + "# local note\n"
            destination.write_text(customized, encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "local modifications"):
                package.ensure_package(root, entity_ids, source_path=PACKAGE_TEMPLATE)
            self.assertEqual(destination.read_text(encoding="utf-8"), customized)

    def test_final_uninstall_recognizes_and_removes_the_generated_package(self):
        package = self.load_package_helper()
        node = _function(CLEANUP_SOURCE, "_remove_package")
        namespace = {
            "is_official_package": package.is_official_package,
            "_folder": lambda root, *parts: Path(root).joinpath(*parts),
            "ValueError": ValueError,
        }
        exec(compile(ast.Module(body=[node], type_ignores=[]),
                     str(CLEANUP_SOURCE), "exec"), namespace)
        entity_ids = {
            "console_player": "media_player.ps5_connect_console_a",
            "power_sensor": "sensor.ps5_connect_console_a_ps5_power_state",
            "power_switch": "switch.ps5_connect_console_a_ps5_power",
            "console_remote": "remote.ps5_connect_console_a_ps5_remote",
        }
        with tempfile.TemporaryDirectory() as root:
            package.ensure_package(root, entity_ids, source_path=PACKAGE_TEMPLATE)
            destination = Path(root) / "packages" / "ps5_connect.yaml"
            self.assertTrue(namespace["_remove_package"](root))
            self.assertFalse(destination.exists())

    async def test_live_install_reloads_home_assistant_yaml_after_regeneration(self):
        package = self.load_package_helper()
        homeassistant = ModuleType("homeassistant")
        homeassistant.__path__ = []
        const = ModuleType("homeassistant.const")
        const.EVENT_HOMEASSISTANT_STARTED = "homeassistant_started"
        helpers = ModuleType("homeassistant.helpers")
        helpers.__path__ = []
        entity_registry = ModuleType("homeassistant.helpers.entity_registry")
        ids = {
            ("media_player", "ps5_connect", "entry"): "media_player.console",
            ("sensor", "ps5_connect", "entry_power_state"): "sensor.console_power",
            ("switch", "ps5_connect", "entry_power"): "switch.console_power",
            ("remote", "ps5_connect", "entry_remote"): "remote.console_remote",
        }
        registry = SimpleNamespace(async_get_entity_id=lambda *key: ids.get(key))
        entity_registry.async_get = lambda _hass: registry
        modules = {
            "homeassistant": homeassistant,
            "homeassistant.const": const,
            "homeassistant.helpers": helpers,
            "homeassistant.helpers.entity_registry": entity_registry,
        }
        previous = {name: sys.modules.get(name) for name in modules}
        sys.modules.update(modules)
        self.addCleanup(lambda: [
            sys.modules.pop(name, None) if module is None
            else sys.modules.__setitem__(name, module)
            for name, module in previous.items()
        ])

        async def executor(function, *args):
            return function(*args)

        services = SimpleNamespace(
            has_service=lambda domain, service: (domain, service) ==
                ("homeassistant", "reload_all"),
            async_call=AsyncMock(),
        )
        with tempfile.TemporaryDirectory() as root:
            hass = SimpleNamespace(
                config=SimpleNamespace(config_dir=root),
                async_add_executor_job=executor,
                services=services,
                is_running=True,
            )
            entry = SimpleNamespace(entry_id="entry")
            self.assertTrue(await package.async_install_package(hass, entry))
            services.async_call.assert_awaited_once_with(
                "homeassistant", "reload_all", {}, blocking=True)


if __name__ == "__main__":
    unittest.main()
