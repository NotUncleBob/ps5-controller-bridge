"""Bluetooth button paths must not wait for a DDP status probe."""

import ast
import asyncio
from collections.abc import Iterable
import math
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock


ROOT = Path(__file__).resolve().parents[2]
REMOTE_SOURCE = ROOT / "custom_components" / "ps5_connect" / "remote.py"
INIT_SOURCE = ROOT / "custom_components" / "ps5_connect" / "__init__.py"


def remote_command_method():
    tree = ast.parse(REMOTE_SOURCE.read_text(encoding="utf-8"))
    class_node = next(node for node in tree.body
                      if isinstance(node, ast.ClassDef) and node.name == "ConsoleRemote")
    method = next(node for node in class_node.body
                  if isinstance(node, ast.AsyncFunctionDef) and node.name == "async_send_command")
    commands = next(node for node in tree.body
                    if isinstance(node, ast.Assign)
                    and any(isinstance(target, ast.Name) and target.id == "COMMANDS"
                            for target in node.targets))
    namespace = {
        "asyncio": asyncio,
        "math": math,
        "Iterable": Iterable,
        "HomeAssistantError": ValueError,
        "HostError": type("HostError", (ValueError,), {}),
    }
    exec(compile(ast.Module(body=[commands, method], type_ignores=[]),
                 str(REMOTE_SOURCE), "exec"), namespace)
    return namespace["async_send_command"]


def bluetooth_service_handler():
    tree = ast.parse(INIT_SOURCE.read_text(encoding="utf-8"))
    setup = next(node for node in tree.body
                 if isinstance(node, ast.AsyncFunctionDef)
                 and node.name == "_async_register_services")
    handler = next(node for node in setup.body
                   if isinstance(node, ast.AsyncFunctionDef) and node.name == "handle")
    host_error = type("HostError", (ValueError,), {})
    namespace = {
        "HomeAssistantError": ValueError,
        "HostError": host_error,
        "LOGGER": Mock(),
        "DOMAIN": "ps5_connect",
        "require_host_console": Mock(return_value={"console_ip": "192.168.1.50"}),
    }
    exec(compile(ast.Module(body=[handler], type_ignores=[]),
                 str(INIT_SOURCE), "exec"), namespace)
    return namespace["handle"], namespace


class BluetoothRemoteTests(unittest.IsolatedAsyncioTestCase):
    async def test_remote_ps_command_delegates_to_bluetooth_coordinator(self):
        entry = SimpleNamespace(
            data={"console": "192.168.1.50"},
            options={"setup_bt_controller": "saved-pad", "setup_bt_verified": True},
        )
        coordinator = SimpleNamespace(
            config_entry=entry, send_remote_commands=AsyncMock(return_value=None))
        remote = SimpleNamespace(coordinator=coordinator, _command_lock=asyncio.Lock())

        await remote_command_method()(remote, "ps")

        coordinator.send_remote_commands.assert_awaited_once_with(
            "192.168.1.50", "saved-pad", ["ps"], 1, 0.15)

    async def test_live_button_service_skips_host_status_ddp_preflight(self):
        entry = SimpleNamespace(
            entry_id="entry", state=SimpleNamespace(value="loaded"),
            data={"console": "192.168.1.50"},
            options={"setup_bt_controller": "saved-pad", "setup_bt_verified": True},
        )
        result = {"sent": True, "button": "ps"}
        coordinator = SimpleNamespace(engine=None, press_live=AsyncMock(return_value=result))
        hass = SimpleNamespace(config_entries=SimpleNamespace(
            async_entries=Mock(return_value=[entry])))
        entry.runtime_data = coordinator
        handler, namespace = bluetooth_service_handler()

        async def call_handler():
            return await handler(SimpleNamespace(
                service="press_bluetooth_live",
                data={"entry_id": "entry", "session_id": "a" * 32, "button": "ps"},
                context=SimpleNamespace(user_id="user"),
            ))

        namespace["hass"] = hass
        namespace["require_host_console"] = Mock(
            side_effect=AssertionError("Bluetooth button sends must not query DDP"))
        namespace["HomeAssistantError"] = ValueError
        namespace["HostError"] = type("HostError", (ValueError,), {})

        self.assertEqual(await call_handler(), result)
        namespace["require_host_console"].assert_not_called()
        coordinator.press_live.assert_awaited_once_with("a" * 32, "ps")


if __name__ == "__main__":
    unittest.main()
