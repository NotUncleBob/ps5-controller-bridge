"""Offline checks for opt-in import of an old PS5 Bluetooth identity."""

import json
import sys
import unittest
from pathlib import Path
from unittest import mock

HOST = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HOST))
import lab_import  # noqa: E402
from ps5ctl.bt.models import ds4_features  # noqa: E402


class LabImportTests(unittest.TestCase):
    def setUp(self):
        self.address = "AA:BB:CC:DD:EE:01"
        address = bytes.fromhex("01EEDDCCBBAA")
        reports = {
            2: b"\xa3\x02" + bytes(range(36)),
            0xa3: b"\xa3\xa3" + bytes(range(48)),
            0x12: b"\xa3\x12" + address + bytes(3) + bytes.fromhex("FFEEDDCCBBAA"),
            0x81: b"\xa3\x81" + address,
        }
        _, self.host, self.features = ds4_features(reports)
        record = bytearray(1000)
        record[:6] = address
        record[256:263] = bytes.fromhex("05010905a101c0")
        self.record = bytes(record)
        self.files = {
            "mando.json": json.dumps({"type": "dualshock4", "address": self.address,
                                      "product_id": 0x05c4}).encode(),
            "bt-controller.bin": self.record,
            **{f"feature-{report:02x}.bin": data for report, data in self.features.items()},
        }

    def test_import_validates_then_copies_without_replacing_source(self):
        with (mock.patch.object(lab_import, "_read_regular",
                                side_effect=lambda path, _: self.files[path.name]),
              mock.patch.object(Path, "is_symlink", return_value=False),
              mock.patch.object(Path, "is_dir", return_value=True),
              mock.patch.object(Path, "exists", return_value=False),
              mock.patch.object(lab_import, "save_identity") as save,
              mock.patch.object(lab_import, "install_record") as install,
              mock.patch.object(lab_import, "check_identity", return_value=(
                  {"address": self.address, "paired_host": self.host}, b""))):
            result = lab_import.import_profile(Path("/data"), "ds4", Path("/old"))
        self.assertTrue(result["imported"])
        self.assertEqual(result["name"], "ds4")
        self.assertEqual(save.call_args.args[0:2], (Path("/data"), "ds4"))
        self.assertEqual(save.call_args.args[2]["paired_host"], self.host)
        install.assert_called_once_with(Path("/data/controllers/ds4"), self.record)

    def test_invalid_record_never_publishes_identity(self):
        self.files["bt-controller.bin"] = bytes(1000)
        with (mock.patch.object(lab_import, "_read_regular",
                                side_effect=lambda path, _: self.files[path.name]),
              mock.patch.object(Path, "is_symlink", return_value=False),
              mock.patch.object(Path, "is_dir", return_value=True),
              mock.patch.object(lab_import, "save_identity") as save):
            with self.assertRaises(ValueError):
                lab_import.import_profile(Path("/data"), "ds4", Path("/old"))
        save.assert_not_called()


if __name__ == "__main__":
    unittest.main()
