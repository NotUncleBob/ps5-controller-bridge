"""Private, verified backups before resetting PS5 Connect entry state."""

import re
from secrets import token_hex

from homeassistant.helpers.storage import Store


BACKUP_PREFIX = "ps5_connect.setup_backup"
CONTROLLER_BACKUP = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,31}-[0-9a-f]{16}\Z")


def reset_values(data, options):
    """Keep the console address so the setup assistant can start again."""
    clean_data = {key: value for key, value in data.items()
                  if key not in ("identity", "peer")}
    clean_options = {key: value for key, value in options.items()
                     if not key.startswith("setup_")}
    return clean_data, clean_options


async def save_verified_backup(hass, entry, store_factory=Store):
    """Save entry data privately and verify the stored copy before returning."""
    backup_id = f"{BACKUP_PREFIX}.{entry.entry_id}.{token_hex(8)}"
    snapshot = {"version": 1, "entry_id": entry.entry_id,
                "data": dict(entry.data), "options": dict(entry.options)}
    store = store_factory(hass, 1, backup_id, private=True)
    await store.async_save(snapshot)
    # A fresh Store cannot return the first instance's pending in-memory write.
    # This matters when Home Assistant is stopping and defers async_save().
    if await store_factory(hass, 1, backup_id, private=True).async_load() != snapshot:
        raise ValueError("The setup backup could not be verified")
    return backup_id


async def _load_snapshot(hass, entry_id, backup_id, store_factory):
    if (not isinstance(backup_id, str)
            or not re.fullmatch(rf"{re.escape(BACKUP_PREFIX)}\.{re.escape(entry_id)}\.[0-9a-f]{{16}}",
                                    backup_id)):
        raise ValueError("Invalid setup backup ID")
    saved = await store_factory(hass, 1, backup_id, private=True).async_load()
    if (not isinstance(saved, dict) or saved.get("version") != 1
            or saved.get("entry_id") != entry_id
            or not isinstance(saved.get("data"), dict)
            or not isinstance(saved.get("options"), dict)):
        raise ValueError("The setup backup is missing or invalid")
    return saved


async def attach_remote_play_backup(hass, entry_id, backup_id, rp_backup_id,
                                    store_factory=Store, *, controller_backup_ids=None):
    """Bind a verified host backup to its Home Assistant setup snapshot."""
    if rp_backup_id is not None and (not isinstance(rp_backup_id, str)
                                     or not re.fullmatch(r"credentials-[0-9a-f]{16}", rp_backup_id)):
        raise ValueError("Invalid Remote Play backup ID")
    controller_backup_ids = [] if controller_backup_ids is None else controller_backup_ids
    if (not isinstance(controller_backup_ids, list) or len(controller_backup_ids) > 32
            or any(not isinstance(value, str) or not CONTROLLER_BACKUP.fullmatch(value)
                   for value in controller_backup_ids)
            or len(controller_backup_ids) != len(set(controller_backup_ids))):
        raise ValueError("Invalid controller backup IDs")
    saved = await _load_snapshot(hass, entry_id, backup_id, store_factory)
    saved = {**saved, "remote_play_backup_id": rp_backup_id,
             "controller_backup_ids": controller_backup_ids}
    await store_factory(hass, 1, backup_id, private=True).async_save(saved)
    if await store_factory(hass, 1, backup_id, private=True).async_load() != saved:
        raise ValueError("The combined setup backup could not be verified")


async def load_backup_bundle(hass, entry_id, backup_id, store_factory=Store):
    saved = await _load_snapshot(hass, entry_id, backup_id, store_factory)
    rp_backup_id = saved.get("remote_play_backup_id")
    if rp_backup_id is not None and (not isinstance(rp_backup_id, str)
                                     or not re.fullmatch(r"credentials-[0-9a-f]{16}", rp_backup_id)):
        raise ValueError("Invalid Remote Play backup ID")
    controller_backup_ids = saved.get("controller_backup_ids", [])
    if (not isinstance(controller_backup_ids, list) or len(controller_backup_ids) > 32
            or any(not isinstance(value, str) or not CONTROLLER_BACKUP.fullmatch(value)
                   for value in controller_backup_ids)
            or len(controller_backup_ids) != len(set(controller_backup_ids))):
        raise ValueError("Invalid controller backup IDs")
    return saved["data"], saved["options"], rp_backup_id, controller_backup_ids


async def load_backup(hass, entry_id, backup_id, store_factory=Store):
    """Load only a backup made for this exact config entry."""
    saved = await _load_snapshot(hass, entry_id, backup_id, store_factory)
    return saved["data"], saved["options"]
