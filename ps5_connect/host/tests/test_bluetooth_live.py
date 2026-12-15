"""The HTTP-facing live controller must serialize input and release its radio lock."""

import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import bluetooth_live


FAKE_PROCESS = """
import json, sys
print(json.dumps({'stage': 'interactive_ready', 'remaining_seconds': 20}), flush=True)
pressed = False
for line in sys.stdin:
    command = json.loads(line)
    if command.get('command') == 'close':
        print(json.dumps({'stage': 'interactive_done', 'reason': 'closed'}), flush=True)
        print(json.dumps({'stage': 'summary', 'ok': True, 'adapter_restored': True}), flush=True)
        break
    cycle_started = not pressed
    pressed = True
    print(json.dumps({'stage': 'button_sent', 'id': command['id'],
                      'button': command['button'], 'cycle_started': cycle_started,
                      'remaining_seconds': 19.5 if cycle_started else 18,
                      'idle_seconds': 3, 'idle_remaining_seconds': 2.99}), flush=True)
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
            self.assertTrue(power.action_lock.acquire(blocking=False))
            power.action_lock.release()
            with self.assertRaises(bluetooth_live.BluetoothLiveError):
                live.press(token, "unsupported")
            with self.assertRaises(bluetooth_live.BluetoothLiveError):
                live.press("0" * 32, "left")
            self.assertTrue(live.press(token, "left")["cycle_started"])
            self.assertFalse(power.action_lock.acquire(blocking=False))
            self.assertFalse(live.press(token, "right")["cycle_started"])
            self.assertEqual(live.close(token), {"closed": True, "adapter_restored": True})
        self.assertTrue(power.action_lock.acquire(timeout=2))
        power.action_lock.release()

    def test_idle_and_hard_limit_start_new_address_cycles(self):
        power = FakePower()
        live = bluetooth_live.BluetoothLive(power)
        with mock.patch.object(bluetooth_live, "open_interactive", side_effect=fake_open) as start:
            token = live.open("saved-pad")["session_id"]
            self.assertEqual(start.call_count, 0)
            first = live.press(token, "ps")
            self.assertTrue(first["cycle_started"])
            self.assertEqual(start.call_count, 1)

            # Same button after the three-second idle window starts a fresh address cycle.
            live._last_press_at = time.monotonic() - bluetooth_live.IDLE_SECONDS - 0.1
            second = live.press(token, "ps")
            self.assertTrue(second["cycle_started"])
            self.assertEqual(start.call_count, 2)

            # Activity cannot keep a cycle alive beyond twenty seconds from its first press.
            live._last_press_at = time.monotonic() - 0.1
            live._cycle_started_at = time.monotonic() - bluetooth_live.MAX_CYCLE_SECONDS - 0.1
            third = live.press(token, "right")
            self.assertTrue(third["cycle_started"])
            self.assertEqual(start.call_count, 3)
            live.close(token)

    def test_busy_radio_refuses_new_session(self):
        power = FakePower()
        power.action_lock.acquire()
        try:
            live = bluetooth_live.BluetoothLive(power)
            with self.assertRaisesRegex(bluetooth_live.BluetoothLiveError, "Another Bluetooth action"):
                token = live.open("saved-pad")["session_id"]
                live.press(token, "left")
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
            live.press(token, "left")
        with self.assertRaisesRegex(bluetooth_live.BluetoothLiveError, "restoration"):
            live.close(token)
        self.assertTrue(power.action_lock.acquire(timeout=2))
        power.action_lock.release()


if __name__ == "__main__":
    unittest.main()
