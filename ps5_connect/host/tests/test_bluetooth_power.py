"""Offline boundaries for the bundled Bluetooth power adapter."""

import sys
import unittest
from pathlib import Path
from unittest import mock

HOST = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HOST))
import bluetooth_power  # noqa: E402
from ps5ctl.bt import records  # noqa: E402


class BluetoothPowerTests(unittest.TestCase):
    def setUp(self):
        self.power = bluetooth_power.BluetoothPower(Path("/data"))
        self.identity = mock.patch.object(
            self.power, "_identity", return_value=({"type": "dualshock4"}, "AA:BB:CC:DD:EE:FF"))
        self.identity.start()
        self.addCleanup(self.identity.stop)

    def test_verify_requires_authentication_input_and_adapter_restoration(self):
        with mock.patch.object(bluetooth_power, "run_session", return_value={
                "ok": True, "authenticated": True, "input_ready": True,
                "adapter_restored": True, "type": "dualshock4"}) as session:
            self.assertEqual(self.power.verify("ds4"),
                             {"verified": True, "name": "ds4", "type": "dualshock4"})
        session.assert_called_once_with(
            Path("/data"), "ds4", "verify", "AA:BB:CC:DD:EE:FF",
            adapter=0, max_wait=40, timeout=150)
        with mock.patch.object(bluetooth_power, "run_session", return_value={
                "ok": True, "authenticated": True, "input_ready": True,
                "adapter_restored": False}):
            with self.assertRaises(bluetooth_power.BluetoothPowerError):
                self.power.verify("ds4")

    def test_start_skips_radio_if_console_is_already_on(self):
        with (mock.patch.object(bluetooth_power.ddp, "state", return_value="on"),
              mock.patch.object(bluetooth_power, "run_session") as session):
            self.assertEqual(self.power.start("192.168.1.50", "ds4")["source"], "already_on")
        session.assert_not_called()

    def test_start_requires_confirmed_wake_and_console_response(self):
        with (mock.patch.object(bluetooth_power.ddp, "state", side_effect=["unknown", "on"]),
              mock.patch.object(bluetooth_power, "run_session", return_value={"ok": True}) as session):
            result = self.power.start("192.168.1.50", "ds4")
        self.assertTrue(result["on"])
        self.assertEqual(result["source"], "bluetooth_wake")
        self.assertEqual(session.call_count, 1)

    def test_existing_bridge_profile_uses_its_record_and_paired_host(self):
        folder = Path('/data/controllers/DS4.Main')
        report = bytearray(17)
        report[:2] = b'\xa3\x12'
        report[2:8] = bytes.fromhex('665544332211')
        report[11:17] = bytes.fromhex('FFEEDDCCBBAA')
        with (mock.patch.object(Path, 'is_file', return_value=False),
              mock.patch.object(Path, 'is_symlink', return_value=False),
              mock.patch.object(Path, 'read_text', return_value=(
                  '{"type":"dualshock4","address":"11:22:33:44:55:66","product_id":1476}')),
              mock.patch.object(Path, 'read_bytes', return_value=bytes(report))):
            info = records.load_info(folder)
        self.assertEqual(info['paired_host'], 'AA:BB:CC:DD:EE:FF')
        self.assertEqual(records.record_path(folder), folder / 'bt-controller.bin')
        self.assertEqual(records.controller_dir(Path('/data'), 'DS4.Main'), folder)


if __name__ == "__main__":
    unittest.main()
