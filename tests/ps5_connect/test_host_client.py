"""Bluetooth wake must ask Remote Play to find the selected application in either row."""

import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import Mock


ROOT = Path(__file__).resolve().parents[2]
PACKAGE = types.ModuleType("host_client_under_test")
PACKAGE.__path__ = [str(ROOT / "custom_components" / "ps5_connect")]
sys.modules[PACKAGE.__name__] = PACKAGE
WIRE = types.ModuleType("host_client_under_test.ava_wire")
WIRE.address = lambda value: (value, None)
sys.modules[WIRE.__name__] = WIRE
SPEC = importlib.util.spec_from_file_location(
    "host_client_under_test.host_client", PACKAGE.__path__[0] + "/host_client.py")
CLIENT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CLIENT)


class HostClientTests(unittest.TestCase):
    def test_bluetooth_wake_uses_auto_application_search_for_selected_title(self):
        request = Mock(return_value={
            "on": True, "controller": "ds4", "source": "bluetooth_wake",
            "remote_play_confirmed": True, "application_opened": True,
        })
        CLIENT._request = request

        result = CLIENT.start_bluetooth("192.168.1.50", "ds4", "user_7", "YouTube", "spa")

        self.assertTrue(result["application_opened"])
        self.assertEqual(request.call_args.args[1]["title"], "YouTube")
        self.assertEqual(request.call_args.args[1]["category"], "app")

    def test_scanned_title_waits_for_the_full_bounded_library_search(self):
        request = Mock(return_value={"confirmed": True, "title_id": "PPSA01650"})
        CLIENT._request = request

        result = CLIENT.open_scanned_title("192.168.1.50", "user_7", "PPSA01650", "YouTube")

        self.assertEqual(result, {"confirmed": True, "title_id": "PPSA01650"})
        self.assertEqual(request.call_args.kwargs["timeout"], 250)


if __name__ == "__main__":
    unittest.main()
