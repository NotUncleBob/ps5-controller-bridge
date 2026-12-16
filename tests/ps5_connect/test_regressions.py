"""Regression coverage for setup, service and options-flow lifecycle bugs."""

import ast
import asyncio
import importlib.util
from pathlib import Path
import sys
import tempfile
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock


ROOT = Path(__file__).resolve().parents[2] / "custom_components" / "ps5_connect"
INIT_SOURCE = ROOT / "__init__.py"
SENSOR_SOURCE = ROOT / "sensor.py"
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


class PendingCoordinatorTests(unittest.IsolatedAsyncioTestCase):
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
