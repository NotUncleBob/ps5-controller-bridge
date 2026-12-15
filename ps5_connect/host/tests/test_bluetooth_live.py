"""The HTTP-facing live controller must serialize input and release its radio lock."""

import subprocess
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

import bluetooth_live


FAKE_PROCESS = """
import json, sys
print(json.dumps({'stage': 'interactive_ready', 'remaining_seconds': 20}), flush=True)
for line in sys.stdin:
    command = json.loads(line)
    if command.get('command') == 'close':
        print(json.dumps({'stage': 'interactive_done', 'reason': 'closed'}), flush=True)
        print(json.dumps({'stage': 'summary', 'ok': True, 'adapter_restored': True}), flush=True)
        break
    print(json.dumps({'stage': 'button_sent', 'id': command['id'],
                      'button': command['button'], 'remaining_seconds': 18}), flush=True)
"""

FAILED_RESTORE_PROCESS = FAKE_PROCESS.replace("'adapter_restored': True",
                                              "'adapter_restored': False")


class FakePower:
    data = Path("/unused")
    adapter = 0

    def __init__(self):
        self.action_lock = threading.Lock()

    def _identity(self, name):
        if name != "saved-pad":
            raise ValueError("Unknown controller")
        return {"type": "dualsense"}, "AA:BB:CC:DD:EE:FF"


def fake_open(*args, **kwargs):
    return subprocess.Popen([sys.executable, "-B", "-u", "-c", FAKE_PROCESS],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, text=True, bufsize=1)


class LiveTests(unittest.TestCase):
    def test_multiple_buttons_one_session_and_restored_adapter(self):
        power = FakePower()
        live = bluetooth_live.BluetoothLive(power)
        with mock.patch.object(bluetooth_live, "open_interactive", side_effect=fake_open):
            opened = live.open("saved-pad")
        token = opened["session_id"]
        self.assertEqual(len(token), 32)
        self.assertFalse(power.action_lock.acquire(blocking=False))
        with self.assertRaises(bluetooth_live.BluetoothLiveError):
            live.press(token, "unsupported")
        with self.assertRaises(bluetooth_live.BluetoothLiveError):
            live.press("0" * 32, "left")
        self.assertEqual(live.press(token, "left")["button"], "left")
        self.assertEqual(live.press(token, "right")["button"], "right")
        self.assertEqual(live.close(token), {"closed": True, "adapter_restored": True})
        self.assertTrue(power.action_lock.acquire(timeout=2))
        power.action_lock.release()

    def test_busy_radio_refuses_new_session(self):
        power = FakePower()
        power.action_lock.acquire()
        try:
            live = bluetooth_live.BluetoothLive(power)
            with self.assertRaisesRegex(bluetooth_live.BluetoothLiveError, "Another Bluetooth action"):
                live.open("saved-pad")
        finally:
            power.action_lock.release()

    def test_close_reports_failed_adapter_restoration(self):
        power = FakePower()
        live = bluetooth_live.BluetoothLive(power)
        with mock.patch.object(bluetooth_live, "open_interactive", side_effect=lambda *a, **k:
                               subprocess.Popen([sys.executable, "-B", "-u", "-c", FAILED_RESTORE_PROCESS],
                                                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                                stderr=subprocess.DEVNULL, text=True, bufsize=1)):
            token = live.open("saved-pad")["session_id"]
        with self.assertRaisesRegex(bluetooth_live.BluetoothLiveError, "restoration"):
            live.close(token)
        self.assertTrue(power.action_lock.acquire(timeout=2))
        power.action_lock.release()


if __name__ == "__main__":
    unittest.main()
