"""Permanent removal of PS5 Connect. Never called on reload or disable."""

import json
import logging
from pathlib import Path
import re

from homeassistant.components import persistent_notification
from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr, entity_registry as er, restore_state
from homeassistant.helpers.storage import Store

from .ava_wire import address
from .dashboard import remove_dashboards, sync_resources
from .package import async_install_package, is_official_package
from .setup_backup import BACKUP_PREFIX

LOGGER = logging.getLogger(__name__)
DOMAIN = "ps5_connect"
APP = "local_ps5_connect"
RECENT_PREFIX = "ps5_connect.recent"
# (domain, platform, unique_id) from the integration's generated package template.
PACKAGE_KEYS = {
    ("automation", "automation", "ps5_connect_track_game_mode"),
    ("automation", "automation", "ps5_connect_clear_game_mode_in_rest"),
    ("script", "script", "ps5_connect_wake_console"),
    ("script", "script", "ps5_connect_shutdown_console"),
    ("script", "script", "ps5_connect_launch_selected_game"),
    ("script", "script", "ps5_connect_press_ps"),
    ("scene", "homeassistant", "ps5_connect_gaming"),
    ("scene", "homeassistant", "ps5_connect_idle"),
    ("input_boolean", "input_boolean", "ps5_connect_game_mode"),
    ("input_text", "input_text", "ps5_connect_title_id"),
}


def _folder(root, *parts):
    """Never traverse symlinks, including a linked www or custom_components."""
    path = Path(root)
    for part in parts:
        path = path / part
        if path.is_symlink():
            raise ValueError("Linked directory outside the installation")
    return path


def _private_keys(root, entry_id, last):
    folder = _folder(root, ".storage")
    if not folder.is_dir():
        return []
    # Include orphaned setup backups from older uninstalls on the final removal.
    owner = r"[A-Za-z0-9_-]+" if last else re.escape(entry_id)
    pattern = re.compile(
        rf"(?:{re.escape(BACKUP_PREFIX)}\.{owner}\.[0-9a-f]{{16}}|"
        rf"{re.escape(RECENT_PREFIX)}\.{owner})")
    return [p.name for p in folder.iterdir()
            if pattern.fullmatch(p.name) and not p.is_symlink() and p.is_file()]


def _remove_art(root):
    folder = _folder(root, "www", DOMAIN)
    if not folder.is_dir():
        return
    for file in folder.iterdir():
        if (re.fullmatch(r"[A-Z]{4}[0-9]{5}\.png", file.name)
                or file.name == "PPSA01650-y2jb.png"):
            if file.is_symlink() or not file.is_file():
                continue
            file.unlink(missing_ok=True)
    if not any(folder.iterdir()):
        folder.rmdir()


def _remove_package(root):
    path = _folder(root, "packages", "ps5_connect.yaml")
    if not path.is_file():
        return False
    # A user may have extended this package or reused its filename.
    if not is_official_package(path.read_text(encoding="utf-8")):
        raise ValueError("The PS5 Connect package has local modifications")
    path.unlink()
    return True


def _cleanup_runtime_services(hass, runtime, last):
    """Keep shared services and runtime state while another entry is active."""
    if not last:
        return
    for name in runtime.get("services", ()):
        if hass.services.has_service(DOMAIN, name):
            hass.services.async_remove(DOMAIN, name)
    hass.data.pop(DOMAIN, None)


def _remove_component(root):
    """Remove only files shipped by this component, never a linked checkout."""
    folder = _folder(root, "custom_components", DOMAIN)
    if not folder.is_dir():
        return
    manifest = _folder(folder, "manifest.json")
    if (folder.resolve() != Path(__file__).resolve().parent
            or json.loads(manifest.read_text(encoding="utf-8")).get("domain") != DOMAIN):
        raise ValueError("Unrecognized component directory")
    modules = set("""
        __init__ api ava_client ava_crypto ava_onboarding ava_wire catalog cleanup
        config_flow covers dashboard entity host_client media_player package profiles
        ps5upload_start release_status remote sensor setup setup_backup slow_catalog switch
    """.split())
    files = [f"{name}.py" for name in modules]
    files.extend(("ps5-connect-panel.js", "README.md", "services.yaml", "strings.json",
                  "ps5_connect.package.yaml"))
    for subdir, names in (
            ("static", ("dualsense-pad.mjs", "dualsense-pad.css")),
            ("translations", ("en.json", "es.json")),
            ("__pycache__", ())):
        directory = _folder(folder, subdir)
        if not directory.is_dir():
            continue
        for file in directory.iterdir():
            compiled = (subdir == "__pycache__" and file.suffix == ".pyc"
                        and file.name.partition(".")[0] in modules)
            if (file.name in names or compiled) and file.is_file() and not file.is_symlink():
                file.unlink(missing_ok=True)
        if not any(directory.iterdir()):
            directory.rmdir()
    for name in [*files, "manifest.json"]:
        file = folder / name
        if not file.is_symlink():
            file.unlink(missing_ok=True)
    if not any(folder.iterdir()):
        folder.rmdir()


async def _uninstall_app(hass, console):
    """Supervisor removes the app and its private /data volume together."""
    if "hassio" not in hass.config.components:
        return
    from homeassistant.components.hassio import AddonManager, AddonState

    manager = AddonManager(hass, LOGGER, "PS5 Connect", APP)
    info = await manager.async_get_addon_info()
    if info.state == AddonState.NOT_INSTALLED:
        return
    host = info.options.get("console_ip")
    if host and host != address(console)[0]:
        raise ValueError("The companion app is configured for a different console")
    await manager.async_uninstall_addon()
    if (await manager.async_get_addon_info()).state != AddonState.NOT_INSTALLED:
        raise RuntimeError("Supervisor did not confirm app removal")


@callback
def _forget_deleted(hass, entry_id, last, package_keys, entities):
    """Core creates recovery records after async_remove_entry returns."""
    registry = er.async_get(hass)
    for key, item in list(registry.deleted_entities.items()):
        _, platform, unique_id = key
        if key in package_keys or (platform == DOMAIN and (
                last or unique_id == entry_id or unique_id.startswith(entry_id + "_"))):
            if item.config_entry_id in (None, entry_id):
                registry.deleted_entities.pop(key)
                registry.async_schedule_save()
    devices = dr.async_get(hass)
    # Core 2026.12 indexes deleted devices separately. Use the indexed
    # collection's deletion operation, as in async_purge_expired_orphaned_devices.
    deleted = getattr(devices, "_deleted_devices", None)
    if deleted is None:
        deleted = devices.deleted_devices
    for item in list(deleted.values()):
        if (item.orphaned_timestamp is not None and len(item.identifiers) == 1
                and any(domain == DOMAIN and (last or value == entry_id)
                        for domain, value in item.identifiers)):
            del deleted[item.id]
            devices.async_schedule_save()
    restored = restore_state.async_get(hass)
    for entity_id, registry_id in entities.items():
        restored.last_states_by_entity_registry_id.pop(registry_id, None)
        if registry.async_get(entity_id) is None:
            restored.last_states_by_entity_id.pop(entity_id, None)
    if entities:
        hass.async_create_task(restored.async_dump_states())


async def remove_entry_data(hass, entry):
    """Run independent steps even when an optional component is unavailable."""
    entry_id = entry.entry_id
    root = hass.config.config_dir
    last = not any(other.entry_id != entry_id for other in
                   hass.config_entries.async_entries(DOMAIN, include_ignore=False))
    failed = []

    async def step(label, operation):
        try:
            return await operation
        except Exception:
            LOGGER.exception("PS5 Connect cleanup failed for %s", label)
            failed.append(label)
            return None

    runtime = hass.data.get(DOMAIN, {})
    if pairing := runtime.get("pairing"):
        await step("emparejamiento", pairing.cancel(entry_id))
    registry = er.async_get(hass)
    entities = {item.entity_id: item.id for item in
                er.async_entries_for_config_entry(registry, entry_id)
                if item.platform == DOMAIN}
    for item in registry.deleted_entities.values():
        if (item.platform == DOMAIN and (item.config_entry_id == entry_id
                or (last and item.config_entry_id is None))
                and not registry.async_get(item.entity_id)
                and not hass.states.get(item.entity_id)):
            entities[item.entity_id] = item.id
    package_keys = set()
    await step("tableros", remove_dashboards(hass, entry_id, last))
    keys = await step("almacenamiento", hass.async_add_executor_job(
        _private_keys, root, entry_id, last))
    for key in keys or ():
        await step("datos privados", Store(hass, 1, key, private=True).async_remove())

    if last:
        await step("recurso de Lovelace", sync_resources(hass, remove=True))
        await step("carátulas", hass.async_add_executor_job(_remove_art, root))
        if await step("paquete YAML", hass.async_add_executor_job(_remove_package, root)):
            # Registry removal detaches each entity without reloading unrelated
            # automations, scenes, helpers or scripts.
            for key in PACKAGE_KEYS:
                entity_id = registry.async_get_entity_id(*key)
                if entity_id and (item := registry.async_get(entity_id)) and not item.config_entry_id:
                    entities[entity_id] = item.id
                    package_keys.add(key)
                    registry.async_remove(entity_id)
        await step("app y datos privados", _uninstall_app(hass, entry.data["console"]))
        await step("archivos de la integración", hass.async_add_executor_job(
            _remove_component, root))
    else:
        remaining = next((item for item in hass.config_entries.async_entries(DOMAIN)
                          if item.entry_id != entry_id
                          and getattr(item.state, "value", "") == "loaded"), None)
        if remaining:
            await step("paquete YAML", async_install_package(hass, remaining))

    _cleanup_runtime_services(hass, runtime, last=last)

    if entities and hass.services.has_service("recorder", "purge_entities"):
        await step("historial de entidades", hass.services.async_call(
            "recorder", "purge_entities", {"entity_id": list(entities), "keep_days": 0},
            blocking=True))
    if failed:
        persistent_notification.async_create(
            hass, "Quedó pendiente la limpieza de " + ", ".join(dict.fromkeys(failed))
            + ". Revisa el registro de Home Assistant.", title="PS5 Connect")
    # Core clears live registry entries synchronously just after this hook.
    hass.loop.call_soon(_forget_deleted, hass, entry_id, last, package_keys, entities)
