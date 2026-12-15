"""Address changes are sent and verified without a Bluetooth adapter attached."""

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, Mock, call


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ps5_connect" / "third_party"))

from ps5ctl.bt import emulate, radio  # noqa: E402


def little_endian_address(value):
    return bytes.fromhex(value.replace(":", ""))[::-1]


class FakeDevice:
    def __init__(self, original):
        self.public_address = SimpleNamespace(address_bytes=little_endian_address(original))
        self.host = SimpleNamespace(send_command=self.send_command)
        self.commands = []
        self.next_address = None
        self.power_on_calls = 0
        self.command_error = None
        self.readback_override = None

    async def send_command(self, command):
        self.commands.append(command)
        if self.command_error:
            raise self.command_error
        self.next_address = command.data

    async def power_on(self):
        self.power_on_calls += 1
        self.public_address.address_bytes = (
            self.readback_override if self.readback_override is not None else self.next_address)


class FakeHci:
    @staticmethod
    def HCI_Command(data, *, op_code):
        return SimpleNamespace(data=data, op_code=op_code)


class AddressChangeTests(unittest.TestCase):
    def test_switches_to_controller_address_and_verifies_hci_readback(self):
        original = "10:20:30:40:50:60"
        controller = "AA:BB:CC:DD:EE:FF"
        device = FakeDevice(original)

        asyncio.run(emulate.switch_to_controller_address(
            device, FakeHci, original, controller))

        self.assertEqual(len(device.commands), 1)
        self.assertEqual(device.commands[0].op_code, 0xFC01)
        self.assertEqual(device.commands[0].data, little_endian_address(controller))
        self.assertEqual(device.public_address.address_bytes, little_endian_address(controller))
        self.assertEqual(device.power_on_calls, 1)

    def test_refuses_to_change_address_if_original_identity_does_not_match(self):
        device = FakeDevice("10:20:30:40:50:61")

        with self.assertRaisesRegex(radio.AdapterError, "before the session"):
            asyncio.run(emulate.switch_to_controller_address(
                device, FakeHci, "10:20:30:40:50:60", "AA:BB:CC:DD:EE:FF"))

        self.assertEqual(device.commands, [])

    def test_rejects_unconfirmed_controller_address(self):
        device = FakeDevice("10:20:30:40:50:60")
        device.readback_override = little_endian_address("10:20:30:40:50:61")

        with self.assertRaisesRegex(radio.AdapterError, "did not take the controller address"):
            asyncio.run(emulate.switch_to_controller_address(
                device, FakeHci, "10:20:30:40:50:60", "AA:BB:CC:DD:EE:FF"))

    def test_restores_original_address_with_vendor_command_and_hci_readback(self):
        original = "10:20:30:40:50:60"
        expected = little_endian_address(original)
        adapter = radio.Adapter.__new__(radio.Adapter)
        adapter.name = "hci0"
        adapter.bluez_set = Mock()
        adapter.bluez_get = Mock(return_value=original)
        adapter.user_socket = Mock(return_value=MagicMock())
        commands = []

        def raw_command(_sock, opcode, payload=b"", timeout=3):
            commands.append((opcode, payload))
            return expected if opcode == 0x1009 else b""

        adapter.raw_command = Mock(side_effect=raw_command)

        adapter._restore_pass(original, "Saved adapter")

        self.assertEqual(commands, [
            (0x0C03, b""), (0xFC01, expected), (0x0C03, b""), (0x1009, b"")])
        self.assertEqual(adapter.bluez_set.call_args_list, [
            call("Powered", "boolean", "false"),
            call("Powered", "boolean", "true"),
            call("Alias", "string", "Saved adapter"),
            call("Discoverable", "boolean", "false"),
            call("Pairable", "boolean", "false"),
        ])

    def test_restore_fails_before_reenabling_bluez_if_hci_readback_is_wrong(self):
        original = "10:20:30:40:50:60"
        adapter = radio.Adapter.__new__(radio.Adapter)
        adapter.name = "hci0"
        adapter.bluez_set = Mock()
        adapter.user_socket = Mock(return_value=MagicMock())
        adapter.raw_command = Mock(return_value=b"\0" * 6)

        with self.assertRaisesRegex(radio.AdapterError, "original adapter address"):
            adapter._restore_pass(original, "Saved adapter")

        adapter.bluez_set.assert_called_once_with("Powered", "boolean", "false")


if __name__ == "__main__":
    unittest.main()
