"""Offline checks for reversible PS5 Connect setup resets."""

import importlib.util
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch


SOURCE = Path(__file__).resolve().parents[2] / "custom_components" / "ps5_connect" / "setup_backup.py"
spec = importlib.util.spec_from_file_location("ps5_connect_setup_backup_test", SOURCE)
backup = importlib.util.module_from_spec(spec)
storage = ModuleType("homeassistant.helpers.storage")
storage.Store = object
with patch.dict(sys.modules, {
    "homeassistant": ModuleType("homeassistant"),
    "homeassistant.helpers": ModuleType("homeassistant.helpers"),
    "homeassistant.helpers.storage": storage,
}):
    spec.loader.exec_module(backup)


class MemoryStore:
    saved = {}
    fail_readback = False
    fail_save = False
    defer_write = False

    def __init__(self, hass, version, key, *, private):
        assert private is True
        self.key = key

    async def async_save(self, value):
        if self.fail_save:
            raise OSError("disk full")
        if self.defer_write:
            self.pending = value
        else:
            self.saved[self.key] = value

    async def async_load(self):
        if self.fail_readback:
            return None
        return getattr(self, "pending", self.saved.get(self.key))


class BackupTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        MemoryStore.saved = {}
        MemoryStore.fail_readback = False
        MemoryStore.fail_save = False
        MemoryStore.defer_write = False
        self.entry = SimpleNamespace(entry_id="abc123", data={
            "console": "192.0.2.5", "transport": "ava1", "identity": "secret", "peer": "key",
        }, options={"show_panel": True, "setup_uid": 7, "setup_title_id": "GAME"})

    async def test_backup_can_restore_and_reset_preserves_console(self):
        backup_id = await backup.save_verified_backup(None, self.entry, MemoryStore)
        await backup.attach_remote_play_backup(
            None, "abc123", backup_id, "credentials-0123456789abcdef", MemoryStore,
            controller_backup_ids=["ds4-0123456789abcdef"])
        data, options = await backup.load_backup(None, "abc123", backup_id, MemoryStore)
        bundled_data, bundled_options, remote_id, controller_ids = await backup.load_backup_bundle(
            None, "abc123", backup_id, MemoryStore)
        self.assertEqual(data, self.entry.data)
        self.assertEqual(options, self.entry.options)
        self.assertEqual((bundled_data, bundled_options), (data, options))
        self.assertEqual(remote_id, "credentials-0123456789abcdef")
        self.assertEqual(controller_ids, ["ds4-0123456789abcdef"])
        reset_data, reset_options = backup.reset_values(data, options)
        self.assertEqual(reset_data, {"console": "192.0.2.5", "transport": "ava1"})
        self.assertEqual(reset_options, {"show_panel": True})
        self.assertEqual(MemoryStore.saved[backup_id]["data"]["identity"], "secret")

    async def test_refuses_backup_from_another_entry(self):
        backup_id = await backup.save_verified_backup(None, self.entry, MemoryStore)
        with self.assertRaisesRegex(ValueError, "Invalid setup backup ID"):
            await backup.load_backup(None, "different", backup_id, MemoryStore)

    async def test_readback_failure_stops_reset_before_it_can_start(self):
        MemoryStore.fail_readback = True
        with self.assertRaisesRegex(ValueError, "could not be verified"):
            await backup.save_verified_backup(None, self.entry, MemoryStore)

    async def test_write_failure_stops_reset_before_it_can_start(self):
        MemoryStore.fail_save = True
        with self.assertRaisesRegex(OSError, "disk full"):
            await backup.save_verified_backup(None, self.entry, MemoryStore)

    async def test_deferred_in_memory_write_is_not_accepted_as_backup(self):
        MemoryStore.defer_write = True
        with self.assertRaisesRegex(ValueError, "could not be verified"):
            await backup.save_verified_backup(None, self.entry, MemoryStore)

    async def test_deferred_host_backup_reference_is_not_accepted(self):
        backup_id = await backup.save_verified_backup(None, self.entry, MemoryStore)
        MemoryStore.defer_write = True
        with self.assertRaisesRegex(ValueError, "combined setup backup could not be verified"):
            await backup.attach_remote_play_backup(
                None, "abc123", backup_id, "credentials-0123456789abcdef", MemoryStore)

    async def test_rejects_invalid_controller_backup_reference(self):
        backup_id = await backup.save_verified_backup(None, self.entry, MemoryStore)
        with self.assertRaisesRegex(ValueError, "Invalid controller backup IDs"):
            await backup.attach_remote_play_backup(
                None, "abc123", backup_id, None, MemoryStore,
                controller_backup_ids=["../outside-0123456789abcdef"])


if __name__ == "__main__":
    unittest.main()
