"""PS5 Connect integration: AVA1 library, profiles and console controls."""

import asyncio
import logging
from datetime import timedelta
from time import monotonic

import voluptuous as vol
from homeassistant.core import SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.service import async_register_admin_service
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import EngineError
from .ava_client import ACTIONS, AvaClient
from .ava_onboarding import PairingManager
from .ava_wire import AvaTransportError, PairingError
from .catalog import retain_titles
from .cleanup import RECENT_PREFIX, remove_entry_data
from .covers import fetch_icon, missing_icons, save_icon
from .dashboard import register_assets, schedule_panel
from .host_client import HostConsoleMismatch, HostError, archive_controller, bluetooth_status, check_controller_backups, close_bluetooth_live, controller_profiles, import_lab_controller, lab_controller_profiles, open_bluetooth_live, open_scanned_title, pair_remote_play, press_bluetooth_live, remote_play_profiles, remove_remote_play, require_host_console, reset_remote_play, restore_controller, restore_remote_play, slow_scan_status, slow_titles, start_bluetooth, start_slow_scan, verify_bluetooth, verify_remote_play, wake_from_rest
from .host_client import prepare_controller_usb
from .profiles import activate_user, generate_pin, prepare_user, profile_users, users_with_avatars, read_pin_status
from .package import async_install_package
from .release_status import ReleaseStatus
from .ps5upload_start import start_ps5upload, update_ps5upload
from .setup import controller_usb_status, external_switch_ids, panel_ready, setup_status, validate_equipment, validate_setup, validate_switch_choice, validate_title_choice, validate_user_choice, verified_catalog_titles
from .setup_backup import attach_remote_play_backup, load_backup_bundle, reset_values, save_verified_backup
from .slow_catalog import from_remote_play

DOMAIN = "ps5_connect"
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
LOGGER = logging.getLogger(__name__)
PLATFORMS = ["media_player", "sensor", "switch", "remote"]


class Coordinator(DataUpdateCoordinator):
    def __init__(self, hass, entry, engine):
        super().__init__(hass, LOGGER, name=DOMAIN, config_entry=entry,
                         update_interval=timedelta(seconds=30))
        self.engine = engine
        self.console_state = "unknown"
        self.console_state_generation = 0
        self.ava_online = False
        self.ava_generation = 0
        self.ava_verified_state_generation = None
        self.ava_failures = 0
        self.next_ava_probe = 0
        self.ava_read_lock = asyncio.Lock()
        self.users = []
        self.foreground_uid = 0
        self.next_user_scan = 0
        self.library = None
        selected_uid = entry.options.get("setup_uid")
        self.selected_user = ({
            "uid": selected_uid,
            "name": str(selected_uid),
            "slot": None,
            "activated": True,
            "offline_activated": False,
        } if type(selected_uid) is int and selected_uid > 0 else None)
        selected_title_id = entry.options.get("setup_title_id")
        selected_title_name = entry.options.get("setup_title_name")
        self.selected_title = ({
            "title_id": selected_title_id.upper(),
            "title_name": selected_title_name or selected_title_id.upper(),
            "certain": True,
        } if isinstance(selected_title_id, str) and len(selected_title_id) == 9
            and selected_title_id[:4].isalpha() and selected_title_id[4:].isdigit() else None)
        self.next_scan = 0
        self.library_lock = asyncio.Lock()
        self.cover_task = None
        self.release_status = ReleaseStatus()
        self.release_task = None
        self.bootstrap_lock = asyncio.Lock()
        self.live_lock = asyncio.Lock()
        self.live_session_id = None
        self.live_controller = None
        self.live_opened = None
        self.live_panel_open = False
        self.live_expiry = None
        self.live_expiry_generation = 0
        self.history_lock = asyncio.Lock()
        self.history = Store(hass, 1, f"{RECENT_PREFIX}.{entry.entry_id}", private=True)
        self.unloading = False
        self.cover_revision = 0
        self.retry_icons = {}
        self.art_folder = hass.config.path("www", "ps5_connect")

    def mark_ava_online(self):
        self.ava_failures = 0
        self.next_ava_probe = 0
        if self.console_state in ("off", "rest"):
            self.ava_verified_state_generation = getattr(self, "console_state_generation", 0)
        else:
            self.ava_verified_state_generation = None
        changed = not self.ava_online
        if changed:
            self.ava_generation += 1
        self.ava_online = True
        if getattr(self, "library", None) and self.library.get("stale"):
            self.next_scan = 0
        if changed:
            self.async_update_listeners()

    def mark_ava_offline(self, *, failed=True):
        data = getattr(self, "data", None)
        users = getattr(self, "users", None)
        library = getattr(self, "library", None)
        changed = self.ava_online or self.foreground_uid != 0 or bool(data) or bool(users)
        self.ava_generation = getattr(self, "ava_generation", 0) + 1
        self.ava_online = False
        self.ava_verified_state_generation = None
        self.foreground_uid = 0
        self.data = []
        self.users = []
        self.next_scan = 0
        self.next_user_scan = 0
        options = getattr(getattr(self, "config_entry", None), "options", {})
        if (options.get("setup_has_jailbreak") is not False and library
                and library.get("source") != "remote_play"):
            changed |= library.get("available") is not False or not library.get("stale")
            self.library = self.unavailable_library(library)
        task = getattr(self, "cover_task", None)
        if task and not task.done() and task is not asyncio.current_task():
            task.cancel()
        if failed:
            self.ava_failures += 1
            delay = min(30 * 2 ** min(self.ava_failures - 1, 4), 300)
            self.next_ava_probe = monotonic() + delay
        if changed:
            self.async_update_listeners()

    async def async_ava_read(self, operation, *, force=False, propagate=False):
        """Serialize AVA1 reads and discard queued probes after a disconnect."""
        async with self.ava_read_lock:
            if not self.ava_route_enabled() or (not force and not self.ava_probe_allowed()):
                self.mark_ava_offline(failed=False)
                if propagate:
                    raise AvaTransportError("AVA1 retry is deferred after a disconnect")
                return False, None
            generation = getattr(self, "ava_generation", 0)
            try:
                result = await operation()
            except AvaTransportError:
                self.mark_ava_offline()
                if propagate:
                    raise
                return False, None
            if (generation != getattr(self, "ava_generation", 0)
                    or not self.ava_route_enabled()
                    or (not force and not self.ava_probe_allowed())):
                self.mark_ava_offline(failed=False)
                if propagate:
                    raise AvaTransportError("AVA1 disconnected during the request")
                return False, None
            if force:
                self.next_scan = 0
                self.next_user_scan = 0
            self.mark_ava_online()
            return True, result

    def ava_probe_allowed(self):
        asleep = self.console_state in ("off", "rest")
        state_generation = getattr(self, "console_state_generation", 0)
        verified_while_asleep = (
            self.ava_online
            and getattr(self, "ava_verified_state_generation", None) == state_generation)
        return (self.ava_route_enabled()
                and (not asleep or verified_while_asleep)
                and (self.ava_online or monotonic() >= self.next_ava_probe))

    def ava_route_enabled(self):
        options = getattr(getattr(self, "config_entry", None), "options", {})
        return options.get("setup_has_jailbreak") is not False

    @staticmethod
    def unavailable_library(library):
        result = dict(library or {})
        result["titles"] = (result.get("titles")
                            if isinstance(result.get("titles"), list) else [])
        result.update(available=False, reason="ava_unreachable",
                      stale=bool(library), incomplete=True)
        return result

    async def recent_games(self, user_id, titles):
        """Persist at most 20 titles per HA user, removable with this entry."""
        if not user_id:
            raise HomeAssistantError("Recent games require a signed-in user")
        async with self.history_lock:
            if self.unloading:
                raise HomeAssistantError("PS5 Connect is unloading")
            users = await self.history.async_load() or {}
            previous = users.get(user_id, [])
            recent = list(dict.fromkeys([*titles, *previous]))[:20]
            if recent != previous:
                await self.history.async_save({**users, user_id: recent})
            return {"titles": recent}

    async def open_live(self, console, controller):
        async with self.live_lock:
            if self.unloading:
                raise HostError("PS5 Connect is unloading")
            if self.live_session_id is not None:
                if self.live_controller != controller:
                    if self.live_panel_open:
                        raise HostError("Close the active controller panel before changing identity")
                    await self._close_live_locked()
                else:
                    self._cancel_live_expiry()
                    self.live_panel_open = True
                    return dict(self.live_opened)
            opened = await self.hass.async_add_executor_job(
                open_bluetooth_live, console, controller)
            self.live_session_id = opened["session_id"]
            self.live_controller = controller
            self.live_opened = dict(opened)
            self.live_panel_open = True
            return opened

    def _cancel_live_expiry(self):
        self.live_expiry_generation += 1
        if self.live_expiry is not None:
            self.live_expiry.cancel()
            self.live_expiry = None

    async def _close_live_locked(self):
        token = self.live_session_id
        if token is None:
            return {"closed": True}
        self._cancel_live_expiry()
        try:
            return await self.hass.async_add_executor_job(close_bluetooth_live, token)
        finally:
            self.live_session_id = None
            self.live_controller = None
            self.live_opened = None
            self.live_panel_open = False

    async def close_live(self, session_id):
        async with self.live_lock:
            if self.live_session_id is None:
                return {"closed": True}
            if session_id != self.live_session_id:
                raise HostError("Controller session does not match this console")
            return await self._close_live_locked()

    async def press_live(self, session_id, button):
        """Serialize panel input with Remote commands and session close."""
        async with self.live_lock:
            if self.unloading or session_id != self.live_session_id:
                raise HostError("Controller session is no longer active")
            self._cancel_live_expiry()
            try:
                return await self.hass.async_add_executor_job(
                    press_bluetooth_live, session_id, button)
            finally:
                if not self.live_panel_open and self.live_session_id == session_id:
                    self._schedule_live_expiry(session_id)

    def _schedule_live_expiry(self, session_id):
        self._cancel_live_expiry()
        generation = self.live_expiry_generation

        def expire():
            if generation != self.live_expiry_generation:
                return
            self.live_expiry = None
            self.hass.async_create_task(self._expire_live(session_id, generation))

        # The Bluetooth worker restores the adapter after 3 s. Close this
        # lightweight host session shortly after so another action can start
        # a fresh cycle and a stale token cannot block pairing or power-on.
        self.live_expiry = self.hass.loop.call_later(3.2, expire)

    async def _expire_live(self, session_id, generation):
        async with self.live_lock:
            if (self.unloading or self.live_panel_open
                    or self.live_session_id != session_id
                    or self.live_expiry_generation != generation):
                return
            try:
                await self._close_live_locked()
            except HostError as exc:
                LOGGER.warning("Controller session cleanup failed: %s", exc)

    async def send_remote_commands(self, console, controller, buttons, repeats, delay):
        """Reuse Remote calls during the Bluetooth idle window."""
        async with self.live_lock:
            if self.unloading:
                raise HostError("PS5 Connect is unloading")
            if self.live_session_id is not None:
                if self.live_controller != controller:
                    if self.live_panel_open:
                        raise HostError("Close the active controller panel before changing identity")
                    await self._close_live_locked()
                elif self.live_panel_open:
                    return await self._press_remote_commands(
                        self.live_session_id, buttons, repeats, delay, persistent=True)
                else:
                    self._cancel_live_expiry()
            if self.live_session_id is None:
                opened = await self.hass.async_add_executor_job(
                    open_bluetooth_live, console, controller)
                self.live_session_id = opened["session_id"]
                self.live_controller = controller
                self.live_opened = dict(opened)
                self.live_panel_open = False
            return await self._press_remote_commands(
                self.live_session_id, buttons, repeats, delay, persistent=False)

    async def _press_remote_commands(self, session_id, buttons, repeats, delay, *, persistent):
        try:
            for _ in range(repeats):
                for button in buttons:
                    await self.hass.async_add_executor_job(
                        press_bluetooth_live, session_id, button)
                    if delay:
                        await asyncio.sleep(delay)
        finally:
            if not persistent and self.live_session_id == session_id:
                self._schedule_live_expiry(session_id)

    async def sync_artwork(self, ids):
        try:
            missing = await self.hass.async_add_executor_job(
                missing_icons, self.art_folder, ids)
            for title_id in missing:
                if monotonic() < self.retry_icons.get(title_id, 0):
                    continue
                async def fetch():
                    async with self.engine.connection() as session:
                        return await fetch_icon(session, title_id)
                available, png = await self.async_ava_read(fetch)
                if not available:
                    return
                if png is None:
                    self.retry_icons[title_id] = monotonic() + 900
                    continue
                if await self.hass.async_add_executor_job(
                        save_icon, self.art_folder, title_id, png):
                    self.cover_revision += 1
                    self.async_update_listeners()
                await asyncio.sleep(0.25)
        except (EngineError, OSError, ValueError) as exc:
            LOGGER.warning("Cover sync interrupted: %s", exc)

    async def refresh_library(self, force=False):
        async with self.library_lock:
            if self.config_entry.options.get("setup_has_jailbreak") is False:
                if not force and monotonic() < self.next_scan:
                    return self.library
                profile = self.config_entry.options.get("setup_rp_profile")
                if profile:
                    catalog = await self.hass.async_add_executor_job(
                        slow_titles, self.config_entry.data["console"], profile)
                    self.library = from_remote_play(catalog)
                else:
                    self.library = from_remote_play({"titles": [], "complete": False})
                self.next_scan = monotonic() + 5
                self.async_update_listeners()
                return self.library
            if self.engine is None:
                raise EngineError("console service pairing is not complete")
            if not self.ava_probe_allowed():
                self.mark_ava_offline(failed=False)
                return self.unavailable_library(self.library)
            if not force and monotonic() < self.next_scan:
                return self.library
            available, current = await self.async_ava_read(self.engine.games)
            if not available:
                return self.unavailable_library(self.library)
            previous = self.library if (self.library or {}).get("source") != "remote_play" else None
            self.library = {**retain_titles(previous, current),
                            "available": True, "stale": False}
            partial = bool(current.get("incomplete") or current.get("registered_unavailable"))
            self.next_scan = monotonic() + (15 if partial else 120)
            if not self.cover_task or self.cover_task.done():
                ids = [row["title_id"] for row in self.library["titles"]]
                self.cover_task = self.config_entry.async_create_background_task(
                    self.hass, self.sync_artwork(ids), "PS5 Connect cover sync")
            self.async_update_listeners()
            return self.library

    async def _async_update_data(self):
        previous_state = self.console_state
        try:
            host = await self.hass.async_add_executor_job(
                require_host_console, self.config_entry.data["console"])
            self.console_state = host.get("console_state", "unknown")
        except HostError:
            self.console_state = "unknown"
        self.console_state_generation = getattr(self, "console_state_generation", 0) + 1
        if self.console_state == "on" and previous_state != "on":
            self.next_ava_probe = 0
            self.next_user_scan = 0
            self.next_scan = 0

        if self.config_entry.options.get("setup_has_jailbreak") is False:
            if monotonic() >= self.next_scan:
                try:
                    await self.refresh_library()
                except HostError as exc:
                    LOGGER.warning("Could not refresh Remote Play library: %s", exc)
                    self.next_scan = monotonic() + 29
            return []
        if self.engine is None:
            # An unpaired entry is a normal, resumable onboarding state.
            self.mark_ava_offline(failed=False)
            return []
        if self.console_state in ("off", "rest"):
            self.mark_ava_offline(failed=False)
            return []
        if not self.ava_probe_allowed():
            return []
        try:
            available, running = await self.async_ava_read(self.engine.running)
        except EngineError as exc:
            self.next_scan = 0
            raise UpdateFailed(str(exc)) from exc
        if not available:
            self.next_scan = 0
            return []
        if monotonic() >= self.next_user_scan:
            try:
                available, profile_info = await self.async_ava_read(self.engine.profile_info)
                if not available:
                    self.next_scan = 0
                    return []
                self.users = profile_users(profile_info)
                uid = profile_info.get("uid")
                self.foreground_uid = uid if isinstance(uid, int) else 0
                self.next_user_scan = monotonic() + 300
            except EngineError as exc:
                self.next_user_scan = monotonic() + 60
                raise UpdateFailed(str(exc)) from exc
        if (monotonic() >= self.release_status.next_check
                and (self.release_task is None or self.release_task.done())):
            self.release_task = self.config_entry.async_create_background_task(
                self.hass, self.check_release(), "PS5 Connect release status")
        if monotonic() >= self.next_scan:
            try:
                catalog = await self.refresh_library()
                if catalog.get("available") is False:
                    return []
            except EngineError as exc:
                LOGGER.warning("Could not refresh library: %s", exc)
                self.next_scan = monotonic() + 29
        return running

    async def check_release(self):
        if await self.release_status.refresh(async_get_clientsession(self.hass)):
            self.async_update_listeners()


async def async_setup(hass, config):
    await register_assets(hass)
    await _async_register_services(hass)
    return True


async def _async_register_services(hass):
    """Register domain services, including after permanent removal/re-add."""
    runtime = hass.data.setdefault(DOMAIN, {})
    if "pairing" not in runtime:
        runtime["pairing"] = PairingManager()
    if "lock" not in runtime:
        runtime["lock"] = asyncio.Lock()
    pairing_manager = runtime["pairing"]

    async def handle(call):
        entries = [entry for entry in hass.config_entries.async_entries(DOMAIN)
                   if entry.state.value == "loaded" and
                   call.data.get("entry_id", entry.entry_id) == entry.entry_id]
        if len(entries) != 1:
            raise HomeAssistantError("Select one loaded PS5 Connect entry with entry_id")
        entry = entries[0]
        coordinator = entry.runtime_data
        engine = coordinator.engine
        name = call.service
        if name == "recent_games":
            return await coordinator.recent_games(call.context.user_id, call.data["titles"])
        if name == "controller_usb_status":
            return await hass.async_add_executor_job(controller_usb_status)
        if name == "prepare_controller_usb":
            if entry.options.get("setup_controller_type") != "dualshock4":
                raise HomeAssistantError("USB: Elige DualShock 4 en Equipamiento.")
            allow_temporary_cleanup = call.data.get("allow_temporary_cleanup", False)
            if type(allow_temporary_cleanup) is not bool:
                raise HomeAssistantError("USB: La autorización del loader no es válida.")
            has_jailbreak = entry.options.get("setup_has_jailbreak") is True
            try:
                await hass.async_add_executor_job(require_host_console, entry.data["console"])
                result = await hass.async_add_executor_job(
                    prepare_controller_usb, entry.data["console"], has_jailbreak,
                    allow_temporary_cleanup)
            except HostError as exc:
                raise HomeAssistantError(str(exc)) from exc
            if entry.options.get("setup_controller_type") == "dualshock4":
                selected = result["profile"]["name"]
                if entry.options.get("setup_usb_controller") != selected:
                    hass.config_entries.async_update_entry(
                        entry, options={**entry.options, "setup_usb_controller": selected})
            return result
        if name in ("reset_setup", "restore_setup", "archive_controller", "import_lab_controller",
                    "pair_remote_play", "verify_remote_play", "remove_remote_play", "wake_from_rest"):
            try:
                await hass.async_add_executor_job(
                    require_host_console, entry.data["console"])
            except HostError as exc:
                raise HomeAssistantError(str(exc)) from exc
        slow_launch = name == "launch" and entry.options.get("setup_has_jailbreak") is False
        if engine is None and not slow_launch and name not in (
                "setup_status", "save_equipment", "save_switch", "list_games", "start_slow_scan", "slow_scan_status",
                "users", "running_games",
                "bluetooth_status", "verify_bluetooth", "start_bluetooth",
                "open_bluetooth_live", "press_bluetooth_live", "close_bluetooth_live",
                "begin_ava_pairing", "finish_ava_pairing", "start_ps5upload", "update_console_elf", "pair_remote_play", "verify_remote_play", "remove_remote_play", "wake_from_rest", "check_direct",
                "reset_setup", "restore_setup", "archive_controller", "import_lab_controller"):
            raise HomeAssistantError("Connect the console before using its services")
        try:
            if name == "start_ps5upload":
                if entry.options.get("setup_has_jailbreak") is not True or call.data.get("confirmed") is not True:
                    raise HomeAssistantError("Confirm the liberated-console setup route first")
                async with coordinator.bootstrap_lock:
                    return await start_ps5upload(
                        async_get_clientsession(hass), entry.data["console"])
            if name == "update_console_elf":
                if (entry.options.get("setup_has_jailbreak") is not True
                        or call.data.get("confirmed") is not True):
                    raise HomeAssistantError("Confirm the liberated-console setup route first")
                if engine is None:
                    raise HomeAssistantError("Connect the console service before updating")
                async with coordinator.bootstrap_lock:
                    await engine.connect()
                    result = await update_ps5upload(
                        async_get_clientsession(hass), entry.data["console"],
                        engine.version)
                    deadline = monotonic() + 60
                    while True:
                        try:
                            await engine.connect()
                        except (EngineError, PairingError):
                            pass
                        if engine.version == result["version"]:
                            break
                        if monotonic() >= deadline:
                            raise EngineError(
                                "The updated console service version could not be confirmed")
                        await asyncio.sleep(1)
                    try:
                        await coordinator.async_request_refresh()
                    except UpdateFailed:
                        LOGGER.warning(
                            "Updated console service to %s, but the state refresh failed",
                            result["version"])
                    return {"updated": True, "version": result["version"]}
            if name in ("begin_ava_pairing", "finish_ava_pairing"):
                if name == "begin_ava_pairing":
                    if engine is not None:
                        raise HomeAssistantError("The console is already paired; use reconfigure to pair again")
                    result = await pairing_manager.begin(entry.entry_id, entry.data["console"])
                    if not result["paired"]:
                        return result
                else:
                    result = await pairing_manager.finish(entry.entry_id, call.data["code"])
                data = {**entry.data, "identity": result["identity"],
                        "peer": result["peer"]}
                # Reloading unregisters the active wizard route. All entities already
                # share this coordinator, so refresh their data in place.
                client = AvaClient(data["console"], data["identity"], data["peer"])
                hass.config_entries.async_update_entry(entry, data=data)
                coordinator.engine = client
                coordinator.next_scan = 0
                await coordinator.async_request_refresh()
                return {"paired": True}
            if name == "reset_setup":
                archives = []
                remote = None
                original_data, original_options = dict(entry.data), dict(entry.options)
                ha_update_started = False
                try:
                    backup_id = await save_verified_backup(hass, entry)
                    controllers = await hass.async_add_executor_job(controller_profiles)
                    if len(controllers) > 32:
                        raise ValueError("Too many controller identities for one setup backup")
                    for controller in controllers:
                        archived = await hass.async_add_executor_job(
                            archive_controller, controller["name"])
                        archives.append(archived["backup_id"])
                        await attach_remote_play_backup(
                            hass, entry.entry_id, backup_id, None,
                            controller_backup_ids=archives)
                    remote = await hass.async_add_executor_job(reset_remote_play)
                    await attach_remote_play_backup(
                        hass, entry.entry_id, backup_id, remote["backup_id"],
                        controller_backup_ids=archives)
                    await pairing_manager.cancel(entry.entry_id)
                    data, options = reset_values(original_data, original_options)
                    ha_update_started = True
                    hass.config_entries.async_update_entry(entry, data=data, options=options)
                    reloaded = await hass.config_entries.async_reload(entry.entry_id)
                except Exception as exc:
                    if ha_update_started:
                        try:
                            hass.config_entries.async_update_entry(
                                entry, data=original_data, options=original_options)
                            await hass.config_entries.async_reload(entry.entry_id)
                        except Exception:
                            LOGGER.exception("Home Assistant setup reset rollback failed")
                    if remote and remote["backup_id"]:
                        try:
                            await hass.async_add_executor_job(
                                restore_remote_play, remote["backup_id"])
                        except (OSError, ValueError, HostError):
                            LOGGER.exception("Remote Play reset rollback failed")
                    for archive_id in reversed(archives):
                        try:
                            await hass.async_add_executor_job(restore_controller, archive_id)
                        except (OSError, ValueError, HostError):
                            LOGGER.exception("Controller reset rollback failed for %s", archive_id)
                    raise HomeAssistantError(str(exc)) from exc
                return {"reset": True, "backup_id": backup_id,
                        "remote_play_backup_id": remote["backup_id"],
                        "remote_play_profiles_removed": remote["profiles_removed"],
                        "controller_backup_ids": archives,
                        "reloaded": reloaded}
            if name == "restore_setup":
                restored_controllers = []
                archived_current = []
                current_remote = None
                previous_backup_id = None
                original_data, original_options = dict(entry.data), dict(entry.options)
                ha_update_started = False
                try:
                    data, options, remote_backup_id, controller_backup_ids = await load_backup_bundle(
                        hass, entry.entry_id, call.data["backup_id"])
                    if data.get("console") != entry.data["console"]:
                        raise ValueError("The setup backup belongs to another console")
                    current_controllers = await hass.async_add_executor_job(controller_profiles)
                    if len(current_controllers) > 32:
                        raise ValueError("Too many controller identities for one setup backup")
                    previous_backup_id = await save_verified_backup(hass, entry)
                    for controller in current_controllers:
                        archived = await hass.async_add_executor_job(
                            archive_controller, controller["name"])
                        archived_current.append(archived["backup_id"])
                        await attach_remote_play_backup(
                            hass, entry.entry_id, previous_backup_id, None,
                            controller_backup_ids=archived_current)
                    current_remote = await hass.async_add_executor_job(reset_remote_play)
                    await attach_remote_play_backup(
                        hass, entry.entry_id, previous_backup_id, current_remote["backup_id"],
                        controller_backup_ids=archived_current)
                    if controller_backup_ids:
                        await hass.async_add_executor_job(
                            check_controller_backups, controller_backup_ids)
                    for archive_id in controller_backup_ids:
                        restored = await hass.async_add_executor_job(
                            restore_controller, archive_id)
                        restored_controllers.append(restored["name"])
                    if remote_backup_id:
                        await hass.async_add_executor_job(
                            restore_remote_play, remote_backup_id)
                    await pairing_manager.cancel(entry.entry_id)
                    ha_update_started = True
                    hass.config_entries.async_update_entry(entry, data=data, options=options)
                    reloaded = await hass.config_entries.async_reload(entry.entry_id)
                except Exception as exc:
                    if ha_update_started:
                        try:
                            hass.config_entries.async_update_entry(
                                entry, data=original_data, options=original_options)
                            await hass.config_entries.async_reload(entry.entry_id)
                        except Exception:
                            LOGGER.exception("Home Assistant setup restore rollback failed")
                    for controller_name in reversed(restored_controllers):
                        try:
                            await hass.async_add_executor_job(
                                archive_controller, controller_name)
                        except (OSError, ValueError, HostError):
                            LOGGER.exception("Controller restore rollback failed for %s",
                                             controller_name)
                    if current_remote is not None:
                        try:
                            if current_remote["backup_id"]:
                                await hass.async_add_executor_job(
                                    restore_remote_play, current_remote["backup_id"])
                            else:
                                await hass.async_add_executor_job(reset_remote_play)
                        except (OSError, ValueError, HostError):
                            LOGGER.exception("Remote Play restore rollback failed")
                    for archive_id in reversed(archived_current):
                        try:
                            await hass.async_add_executor_job(
                                restore_controller, archive_id)
                        except (OSError, ValueError, HostError):
                            LOGGER.exception("Controller restore rollback failed for %s", archive_id)
                    raise HomeAssistantError(str(exc)) from exc
                return {"restored": True, "remote_play_restored": bool(remote_backup_id),
                        "controllers_restored": len(controller_backup_ids),
                        "previous_backup_id": previous_backup_id,
                        "reloaded": reloaded}
            if name == "wake_from_rest":
                profile = entry.options.get("setup_rp_profile")
                if not profile:
                    raise HomeAssistantError("Pair Remote Play before waking the console")
                from .ava_wire import address
                console_ip, _ = address(entry.data["console"])
                try:
                    return await hass.async_add_executor_job(
                        wake_from_rest, console_ip, profile)
                except HostError as exc:
                    raise HomeAssistantError(str(exc)) from exc
            if name == "archive_controller":
                try:
                    archived = await hass.async_add_executor_job(
                        archive_controller, call.data["name"])
                except HostError as exc:
                    raise HomeAssistantError(str(exc)) from exc
                if call.data["name"] in (entry.options.get("setup_bt_controller"),
                                         entry.options.get("setup_usb_controller")):
                    options = dict(entry.options)
                    if options.get("setup_usb_controller") == call.data["name"]:
                        options.pop("setup_usb_controller", None)
                    if options.get("setup_bt_controller") == call.data["name"]:
                        options.pop("setup_bt_controller", None)
                        options.pop("setup_bt_verified", None)
                    hass.config_entries.async_update_entry(entry, options=options)
                return archived
            if name == "import_lab_controller":
                try:
                    result = await hass.async_add_executor_job(
                        import_lab_controller, call.data["name"])
                except HostError as exc:
                    raise HomeAssistantError(str(exc)) from exc
                return result
            if name == "users":
                if engine is None:
                    return {"available": False, "reason": "needs_pairing",
                            "users": [], "foreground_uid": 0}
                available, result = await coordinator.async_ava_read(
                    lambda: users_with_avatars(engine))
                if not available:
                    return {"available": False, "reason": "ava_unreachable",
                            "users": [], "foreground_uid": 0}
                return {"available": True, **result}
            if name == "setup_status":
                available_switch_ids = external_switch_ids(
                    er.async_get(hass).entities.values())
                host_connection = "ready"
                try:
                    host = await hass.async_add_executor_job(
                        require_host_console, entry.data["console"])
                    host_capabilities = host.get("capabilities", {})
                    rp_available = host_capabilities.get("remote_play") is True
                    rp_profiles = (await hass.async_add_executor_job(remote_play_profiles)
                                   if rp_available else [])
                except HostConsoleMismatch:
                    host_connection = "different_console"
                    host = {}
                    host_capabilities = {}
                    rp_available, rp_profiles = False, []
                except HostError:
                    host_connection = "unavailable"
                    host = {}
                    host_capabilities = {}
                    rp_available, rp_profiles = False, []
                controller_available = host_capabilities.get("controller_profiles") is True
                try:
                    controllers = (await hass.async_add_executor_job(controller_profiles)
                                   if controller_available else [])
                except HostError:
                    controllers = []
                    controller_available = False
                try:
                    lab_profiles = (await hass.async_add_executor_job(lab_controller_profiles)
                                    if controller_available else [])
                except HostError:
                    lab_profiles = []
                selected_rp = entry.options.get("setup_rp_profile")
                return {**setup_status(entry.options),
                        "host_connection": host_connection,
                        "ava_paired": engine is not None,
                        "ava_online": coordinator.ava_online,
                        "console": entry.data["console"],
                        "remote_play_available": rp_available,
                        "library_scan_available": host_capabilities.get("library_scan") is True,
                        "rest_wake_available": (host_capabilities.get("rest_wake") is True
                                                and selected_rp in rp_profiles),
                        "console_state": host.get("console_state", "unknown"),
                        "bluetooth_available": host_capabilities.get("bluetooth") is True,
                        "power_available": host_capabilities.get("power") is True,
                        "bluetooth_start_available": (
                            host_capabilities.get("power") is True
                            and entry.options.get("setup_bt_verified") is True
                            and any(row["name"] == entry.options.get("setup_bt_controller")
                                    and row["has_record"] and row["format"] in ("ps5ctl", "bridge")
                                    for row in controllers)),
                        "remote_play_profile": selected_rp,
                        "remote_play_ready": bool(selected_rp and selected_rp in rp_profiles),
                        "remote_play_verified": bool(selected_rp and selected_rp in rp_profiles
                                                     and entry.options.get("setup_rp_verified_profile") == selected_rp),
                        "remote_play_profiles": rp_profiles,
                        "controller_profiles_available": controller_available,
                        "lab_controller_profiles": lab_profiles,
                        "usb_controller": entry.options.get("setup_usb_controller"),
                        "controller_profiles": controllers,
                        "external_switch_ids": available_switch_ids}
            if name == "save_equipment":
                try:
                    selected = validate_equipment(
                        call.data["has_jailbreak"], call.data["controller_type"])
                except ValueError as exc:
                    raise HomeAssistantError(str(exc)) from exc
                options = {**entry.options,
                           "setup_has_jailbreak": selected["has_jailbreak"],
                           "setup_controller_type": selected["controller_type"]}
                route_changed = (selected["has_jailbreak"]
                                 != entry.options.get("setup_has_jailbreak"))
                if selected["controller_type"] != entry.options.get("setup_controller_type"):
                    options.pop("setup_usb_controller", None)
                    options.pop("setup_bt_controller", None)
                    options.pop("setup_bt_verified", None)
                if selected["has_jailbreak"] != entry.options.get("setup_has_jailbreak"):
                    options.pop("setup_rp_verified_profile", None)
                hass.config_entries.async_update_entry(entry, options=options)
                if route_changed:
                    coordinator.mark_ava_offline(failed=False)
                coordinator.next_scan = 0
                coordinator.library = None
                if selected["has_jailbreak"] is False:
                    await coordinator.async_request_refresh()
                return selected
            if name == "save_switch":
                available_switch_ids = set(external_switch_ids(
                    er.async_get(hass).entities.values()))
                try:
                    switch_entity_id = validate_switch_choice(
                        call.data.get("switch_entity_id", ""),
                        lambda entity_id: entity_id in available_switch_ids and getattr(
                            hass.states.get(entity_id), "state", None) in ("on", "off"))
                except ValueError as exc:
                    raise HomeAssistantError(str(exc)) from exc
                options = {**entry.options, "setup_switch_entity_id": switch_entity_id}
                hass.config_entries.async_update_entry(entry, options=options)
                return {"switch_entity_id": switch_entity_id,
                        "dashboard_ready": options.get("show_panel", True) and panel_ready(
                            options, paired=engine is not None, library=coordinator.library)}
            if name == "save_title":
                if entry.options.get("setup_has_jailbreak") is not True:
                    raise HomeAssistantError("Choose the jailbreak setup route first")
                if engine is None:
                    raise HomeAssistantError("Connect the console before validating a title")
                _, profile_info = await coordinator.async_ava_read(
                    engine.profile_info, propagate=True)
                profiles = profile_users(profile_info)
                # The application step fetched and verified this inventory already.
                # Reuse it within the coordinator's short refresh interval.
                catalog = await coordinator.refresh_library()
                if catalog.get("available") is False:
                    raise HomeAssistantError("The console is unavailable; the catalog cannot be verified")
                try:
                    validate_user_choice(entry.options.get("setup_uid"), profiles)
                    title_id = validate_title_choice(
                        call.data["title_id"], verified_catalog_titles(catalog))
                except ValueError as exc:
                    raise HomeAssistantError(str(exc)) from exc
                chosen = next(row for row in catalog["titles"] if row["title_id"] == title_id)
                hass.config_entries.async_update_entry(
                    entry, options={**entry.options, "setup_title_id": title_id,
                                    "setup_title_name": chosen["title_name"]})
                return {"title_id": title_id}
            if name == "save_setup":
                if engine is None:
                    raise HomeAssistantError("Connect the console before saving setup")
                _, profile_info = await coordinator.async_ava_read(
                    engine.profile_info, propagate=True)
                profiles = profile_users(profile_info)
                catalog = await coordinator.refresh_library(force=True)
                if catalog.get("available") is False:
                    raise HomeAssistantError("The console is unavailable; setup cannot be verified")
                try:
                    titles = verified_catalog_titles(catalog)
                    selected = validate_setup(
                        call.data["uid"], call.data["title_id"],
                        call.data.get("switch_entity_id", ""), profiles, titles,
                        lambda entity_id: getattr(
                            hass.states.get(entity_id), "state", None) in ("on", "off"),
                    )
                except ValueError as exc:
                    raise HomeAssistantError(str(exc)) from exc
                hass.config_entries.async_update_entry(
                    entry, options={
                        **entry.options,
                        "setup_uid": selected["uid"],
                        "setup_title_id": selected["title_id"],
                        "setup_switch_entity_id": selected["switch_entity_id"],
                    },
                )
                return selected
            if name == "activate_account":
                if engine is None:
                    raise HomeAssistantError("Connect the console before activating an account")
                _, result = await coordinator.async_ava_read(
                    lambda: activate_user(engine, call.data["uid"]), propagate=True)
                return result
            if name == "prepare_user":
                if engine is None:
                    raise HomeAssistantError("Connect the console before preparing a user")
                _, prepared = await coordinator.async_ava_read(
                    lambda: prepare_user(engine, call.data["uid"]), propagate=True)
                hass.config_entries.async_update_entry(
                    entry, options={**entry.options, "setup_uid": prepared["user"]["uid"]})
                return prepared
            if name == "verify_remote_play":
                profile = call.data["profile"]
                try:
                    if entry.options.get("setup_rp_profile") != profile:
                        raise HostError("Select the saved Remote Play profile first")
                    if profile not in await hass.async_add_executor_job(remote_play_profiles):
                        raise HostError("Remote Play profile is not paired locally")
                    from .ava_wire import address
                    console_ip, _ = address(entry.data["console"])
                    verified = await hass.async_add_executor_job(
                        verify_remote_play, console_ip, profile,
                        call.data.get("language", "eng"), call.data.get("passcode"))
                except HostError as exc:
                    if entry.options.get("setup_rp_verified_profile") == profile:
                        options = dict(entry.options)
                        options.pop("setup_rp_verified_profile", None)
                        hass.config_entries.async_update_entry(entry, options=options)
                    raise HomeAssistantError(str(exc)) from exc
                if entry.options.get("setup_rp_verified_profile") != profile:
                    hass.config_entries.async_update_entry(
                        entry, options={**entry.options,
                                        "setup_rp_verified_profile": profile})
                return verified
            if name == "pair_remote_play":
                route = entry.options.get("setup_has_jailbreak")
                if type(route) is not bool:
                    raise HomeAssistantError("Save the setup route first")
                if route:
                    if engine is None:
                        raise HomeAssistantError("A console connection is required to verify this profile")
                    uid = entry.options.get("setup_uid")
                    _, profile_info = await coordinator.async_ava_read(
                        engine.profile_info, propagate=True)
                    profiles = profile_users(profile_info)
                    try:
                        validate_user_choice(uid, profiles)
                    except ValueError as exc:
                        raise HomeAssistantError(str(exc)) from exc
                    user = next(item for item in profiles if item["uid"] == uid)
                    profile = f"user_{uid}"
                    account_id_b64 = user["account_id_b64"]
                else:
                    profile = call.data.get("profile")
                    account_id_b64 = call.data.get("account_id_b64")
                from .ava_wire import address
                console_ip, _ = address(entry.data["console"])
                try:
                    paired = await hass.async_add_executor_job(
                        pair_remote_play, console_ip, profile, account_id_b64,
                        call.data["pin"], call.data.get("passcode", ""))
                except HostError as exc:
                    raise HomeAssistantError(str(exc)) from exc
                options = {**entry.options, "setup_rp_profile": paired["profile"]}
                options.pop("setup_rp_verified_profile", None)
                hass.config_entries.async_update_entry(entry, options=options)
                coordinator.next_scan = 0
                if route is False:
                    await coordinator.async_request_refresh()
                return paired
            if name == "remove_remote_play":
                profile = call.data["profile"]
                try:
                    if profile not in await hass.async_add_executor_job(remote_play_profiles):
                        raise HomeAssistantError("Remote Play profile is not paired")
                    removed = await hass.async_add_executor_job(remove_remote_play, profile)
                except HostError as exc:
                    raise HomeAssistantError(str(exc)) from exc
                if entry.options.get("setup_rp_profile") == profile:
                    options = dict(entry.options)
                    options.pop("setup_rp_profile", None)
                    options.pop("setup_rp_verified_profile", None)
                    hass.config_entries.async_update_entry(entry, options=options)
                elif entry.options.get("setup_rp_verified_profile") == profile:
                    options = dict(entry.options)
                    options.pop("setup_rp_verified_profile", None)
                    hass.config_entries.async_update_entry(entry, options=options)
                coordinator.next_scan = 0
                if entry.options.get("setup_has_jailbreak") is False:
                    await coordinator.async_request_refresh()
                return removed
            if name in ("generate_pin", "pin_status"):
                if engine is None:
                    raise HomeAssistantError("Connect the console before reading Remote Play status")
                uid = entry.options.get("setup_uid") if call.data.get("check_account") else None
                if name == "generate_pin":
                    _, result = await coordinator.async_ava_read(
                        lambda: generate_pin(engine, uid=uid), propagate=True)
                    return result
                available, result = await coordinator.async_ava_read(
                    lambda: read_pin_status(engine, uid=uid))
                if not available:
                    return {"available": False, "reason": "ava_unreachable",
                            "state": "unavailable"}
                return {"available": True, **result}
            if name == "check_direct":
                if engine is None:
                    return {"reachable": False, "version": None, "needs_pairing": True}
                available, _ = await coordinator.async_ava_read(engine.connect, force=True)
                if not available:
                    return {"reachable": False, "available": False,
                            "reason": "ava_unreachable", "version": None}
                return {"reachable": True, "version": engine.version}
            if name == "list_games":
                return await coordinator.refresh_library(force=True)
            if name == "launch" and entry.options.get("setup_has_jailbreak") is False:
                title_id = call.data["title_id"]
                library = coordinator.library or {}
                matches = [row for row in library.get("titles", [])
                           if row.get("title_id") == title_id and row.get("certain") is True]
                if (library.get("source") != "remote_play" or
                        library.get("incomplete") is not False or len(matches) != 1):
                    raise HomeAssistantError("The selected title is not confirmed by the Remote Play scan")
                profile = entry.options.get("setup_rp_profile")
                if not profile:
                    raise HomeAssistantError("Pair Remote Play before opening a title")
                from .ava_wire import address
                console_ip, _ = address(entry.data["console"])
                try:
                    result = await hass.async_add_executor_job(
                        open_scanned_title, console_ip, profile, title_id,
                        matches[0]["title_name"])
                except HostError as exc:
                    raise HomeAssistantError(str(exc)) from exc
                return {"result": result} if call.return_response else None
            if name in ("bluetooth_status", "verify_bluetooth", "start_bluetooth"):
                selected = entry.options.get("setup_bt_controller")
                controller_name = call.data.get("name", selected)
                if not controller_name:
                    raise HomeAssistantError("Choose a saved controller identity first")
                from .ava_wire import address
                console_ip, _ = address(entry.data["console"])
                try:
                    details = await hass.async_add_executor_job(
                        bluetooth_status, controller_name)
                    expected_type = entry.options.get("setup_controller_type")
                    if expected_type in ("dualsense", "dualshock4") and details["type"] != expected_type:
                        raise HomeAssistantError("Choose the controller type selected in equipment")
                    if name == "bluetooth_status":
                        return details
                    if name == "verify_bluetooth":
                        if call.data.get("confirmed") is not True:
                            raise HomeAssistantError("Confirm that the physical controller is turned off")
                        result = await hass.async_add_executor_job(
                            verify_bluetooth, console_ip, controller_name)
                        hass.config_entries.async_update_entry(
                            entry, options={**entry.options,
                                            "setup_bt_controller": controller_name,
                                            "setup_bt_verified": True})
                        return result
                    if (selected != controller_name or
                            entry.options.get("setup_bt_verified") is not True):
                        raise HomeAssistantError("Verify the selected Bluetooth identity first")
                    profile = entry.options.get("setup_rp_profile")
                    if not profile:
                        raise HomeAssistantError("Pair Remote Play before testing power-on")
                    jailbreak = entry.options.get("setup_has_jailbreak") is True
                    title = entry.options.get("setup_title_name") if jailbreak else None
                    if jailbreak and not title:
                        raise HomeAssistantError("Save the jailbreak application again before testing power-on")
                    language = call.data.get("language", "eng")
                    result = await hass.async_add_executor_job(
                        start_bluetooth, console_ip, controller_name, profile, title, language)
                    if jailbreak and result["source"] != "already_on":
                        async with coordinator.bootstrap_lock:
                            result["ps5upload"] = await start_ps5upload(
                                async_get_clientsession(hass), entry.data["console"])
                    await coordinator.async_request_refresh()
                    return result
                except HostError as exc:
                    raise HomeAssistantError(str(exc)) from exc
            if name in ("open_bluetooth_live", "press_bluetooth_live", "close_bluetooth_live"):
                try:
                    if name == "open_bluetooth_live":
                        selected = entry.options.get("setup_bt_controller")
                        if not selected or entry.options.get("setup_bt_verified") is not True:
                            raise HomeAssistantError("Verify a saved Bluetooth identity first")
                        if call.data.get("confirmed") is not True:
                            raise HomeAssistantError("Confirm that the physical controller is turned off")
                        details = await hass.async_add_executor_job(bluetooth_status, selected)
                        expected_type = entry.options.get("setup_controller_type")
                        if (expected_type in ("dualsense", "dualshock4")
                                and details["type"] != expected_type):
                            raise HomeAssistantError("Choose the controller type selected in equipment")
                        from .ava_wire import address
                        console_ip, _ = address(entry.data["console"])
                        result = await coordinator.open_live(console_ip, selected)
                        if result["type"] != details["type"]:
                            try:
                                await coordinator.close_live(result["session_id"])
                            except HostError:
                                LOGGER.warning("Bluetooth session could not be closed after identity change")
                            raise HomeAssistantError("The controller identity changed during connection")
                        return result
                    if name == "press_bluetooth_live":
                        return await coordinator.press_live(
                            call.data["session_id"], call.data["button"])
                    return await coordinator.close_live(call.data["session_id"])
                except HostError as exc:
                    raise HomeAssistantError(str(exc)) from exc
            if name in ("start_slow_scan", "slow_scan_status"):
                if entry.options.get("setup_has_jailbreak") is not False:
                    raise HomeAssistantError("Choose the setup route without jailbreak first")
                profile = entry.options.get("setup_rp_profile")
                if not profile:
                    raise HomeAssistantError("Pair Remote Play before scanning titles")
                from .ava_wire import address
                console_ip, _ = address(entry.data["console"])
                try:
                    if name == "start_slow_scan":
                        await hass.async_add_executor_job(require_host_console, entry.data["console"])
                        return await hass.async_add_executor_job(
                            start_slow_scan, console_ip, profile, call.data.get("language", "eng"))
                    return await hass.async_add_executor_job(
                        slow_scan_status, entry.data["console"], profile)
                except HostError as exc:
                    raise HomeAssistantError(str(exc)) from exc
            if name == "running_games":
                if engine is None:
                    return {"available": False, "reason": "needs_pairing", "apps": []}
                available, apps = await coordinator.async_ava_read(engine.running)
                if not available:
                    return {"available": False, "reason": "ava_unreachable", "apps": []}
                return {"available": True, "apps": apps}
            if name == "operations":
                return {"version": engine.version, "transport": "ava1",
                        "operations": [item for item in ACTIONS
                                       if item.startswith(call.data.get("prefix", ""))]}
            if name == "power":
                _, result = await coordinator.async_ava_read(
                    lambda: engine.power(call.data["action"]), propagate=True)
            else:
                action = {"stop": "kill"}.get(name, name)
                _, result = await coordinator.async_ava_read(
                    lambda: engine.control(action, call.data["title_id"]), propagate=True)
            await coordinator.async_request_refresh()
            return {"result": result} if call.return_response else None
        except (EngineError, PairingError) as exc:
            raise HomeAssistantError(str(exc)) from exc

    names = ("check_direct", "list_games", "running_games", "operations", "start_ps5upload", "update_console_elf", "start_slow_scan", "slow_scan_status", "bluetooth_status", "verify_bluetooth", "start_bluetooth", "open_bluetooth_live", "press_bluetooth_live", "close_bluetooth_live",
             "users", "setup_status", "save_equipment", "save_switch", "save_title", "begin_ava_pairing", "finish_ava_pairing", "pair_remote_play", "verify_remote_play", "remove_remote_play", "wake_from_rest", "archive_controller", "reset_setup", "restore_setup", "save_setup", "activate_account", "prepare_user", "generate_pin", "pin_status",
             "launch", "stop", "suspend", "resume", "power", "import_lab_controller",
             "controller_usb_status", "prepare_controller_usb", "recent_games")
    required_response = {"check_direct", "list_games", "running_games", "operations", "start_ps5upload", "update_console_elf", "start_slow_scan", "slow_scan_status", "bluetooth_status", "verify_bluetooth", "start_bluetooth", "open_bluetooth_live", "press_bluetooth_live", "close_bluetooth_live",
             "users", "setup_status", "save_equipment", "save_switch", "save_title", "begin_ava_pairing", "finish_ava_pairing", "pair_remote_play", "verify_remote_play", "remove_remote_play", "wake_from_rest", "archive_controller", "import_lab_controller", "reset_setup", "restore_setup", "save_setup", "activate_account", "prepare_user", "generate_pin", "pin_status"}
    admin = {"users", "setup_status", "save_equipment", "save_switch", "save_title", "begin_ava_pairing", "finish_ava_pairing", "start_ps5upload", "update_console_elf", "start_slow_scan", "slow_scan_status", "bluetooth_status", "verify_bluetooth", "start_bluetooth", "open_bluetooth_live", "press_bluetooth_live", "close_bluetooth_live", "pair_remote_play", "verify_remote_play", "remove_remote_play", "wake_from_rest", "archive_controller", "import_lab_controller", "reset_setup", "restore_setup", "save_setup", "activate_account", "prepare_user", "generate_pin", "pin_status", "power"}
    required_response.update(("controller_usb_status", "prepare_controller_usb", "recent_games"))
    admin.update(("controller_usb_status", "prepare_controller_usb"))
    for name in names:
        if hass.services.has_service(DOMAIN, name):
            continue
        fields = {vol.Optional("entry_id"): str}
        if name == "recent_games":
            fields[vol.Optional("titles", default=list)] = vol.All(
                [vol.All(str, vol.Match(r"^[A-Z]{4}[0-9]{5}\Z"))], vol.Length(max=20))
        elif name == "operations":
            fields[vol.Optional("prefix")] = str
        elif name == "power":
            fields[vol.Required("action")] = vol.In(
                ["standby", "shutdown", "reboot"])
        elif name == "save_equipment":
            fields[vol.Required("has_jailbreak")] = bool
            fields[vol.Required("controller_type")] = vol.In(
                ["dualshock4", "dualsense", "existing"])
        elif name == "prepare_controller_usb":
            fields[vol.Optional("allow_temporary_cleanup", default=False)] = bool
        elif name == "start_ps5upload":
            fields[vol.Required("confirmed")] = vol.All(bool, vol.In([True]))
        elif name == "update_console_elf":
            fields[vol.Required("confirmed")] = vol.All(bool, vol.In([True]))
        elif name == "start_slow_scan":
            fields[vol.Optional("language", default="eng")] = vol.In(
                ["eng", "spa", "deu", "fra", "ita", "nld"])
        elif name == "bluetooth_status":
            fields[vol.Optional("name")] = vol.All(str, vol.Length(min=1, max=32))
        elif name == "verify_bluetooth":
            fields[vol.Required("name")] = vol.All(str, vol.Length(min=1, max=32))
            fields[vol.Required("confirmed")] = vol.All(bool, vol.In([True]))
        elif name == "start_bluetooth":
            fields[vol.Optional("language", default="eng")] = vol.In(
                ["eng", "spa", "deu", "fra", "ita", "nld"])
        elif name == "open_bluetooth_live":
            fields[vol.Required("confirmed")] = vol.All(bool, vol.In([True]))
        elif name == "press_bluetooth_live":
            fields[vol.Required("session_id")] = vol.All(str, vol.Match(r"^[0-9a-f]{32}$"))
            fields[vol.Required("button")] = vol.In(
                ["left", "up", "right", "down", "cross", "circle", "square",
                 "triangle", "l1", "l2", "r1", "r2", "create", "options", "ps"])
        elif name == "close_bluetooth_live":
            fields[vol.Required("session_id")] = vol.All(str, vol.Match(r"^[0-9a-f]{32}$"))
        elif name == "save_switch":
            fields[vol.Optional("switch_entity_id", default="")] = str
        elif name == "save_title":
            fields[vol.Required("title_id")] = vol.All(str, vol.Length(min=1))
        elif name in ("generate_pin", "pin_status"):
            fields[vol.Optional("check_account", default=False)] = bool
        elif name == "pair_remote_play":
            fields[vol.Optional("profile")] = str
            fields[vol.Optional("account_id_b64")] = str
            fields[vol.Required("pin")] = vol.All(str, vol.Match(r"^[0-9]{8}$"))
            fields[vol.Optional("passcode", default="")] = vol.All(str, vol.Match(r"^$|^[0-9]{4}$"))
        elif name == "verify_remote_play":
            fields[vol.Required("profile")] = vol.All(str, vol.Match(r"^[A-Za-z0-9._-]{1,32}$"))
            fields[vol.Optional("passcode")] = vol.All(str, vol.Match(r"^[0-9]{4}\Z"))
            fields[vol.Optional("language", default="eng")] = vol.In(
                ["eng", "spa", "deu", "fra", "ita", "nld"])
        elif name == "remove_remote_play":
            fields[vol.Required("profile")] = vol.All(str, vol.Match(r"^[A-Za-z0-9._-]{1,32}$"))
            fields[vol.Required("confirmed")] = vol.All(bool, vol.In([True]))
        elif name in ("archive_controller", "import_lab_controller"):
            fields[vol.Required("name")] = vol.All(str, vol.Match(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$"))
            if name == "archive_controller":
                fields[vol.Required("confirmed")] = vol.All(bool, vol.In([True]))
        elif name == "finish_ava_pairing":
            fields[vol.Required("code")] = vol.All(str, vol.Match(r"^[0-9]{6}$"))
        elif name == "reset_setup":
            fields[vol.Required("confirmed")] = vol.All(bool, vol.In([True]))
        elif name == "restore_setup":
            fields[vol.Required("backup_id")] = str
            fields[vol.Required("confirmed")] = vol.All(bool, vol.In([True]))
        elif name in ("activate_account", "prepare_user"):
            fields[vol.Required("uid")] = vol.All(
                int, vol.Range(min=1, max=2**32 - 1))
        elif name == "save_setup":
            fields[vol.Required("uid")] = vol.All(
                int, vol.Range(min=1, max=2**32 - 1))
            fields[vol.Required("title_id")] = vol.All(str, vol.Length(min=1))
            fields[vol.Optional("switch_entity_id", default="")] = str
        elif name in ("launch", "stop", "suspend", "resume"):
            fields[vol.Required("title_id")] = vol.All(str, vol.Length(min=1))
        supports = SupportsResponse.ONLY if name in required_response else SupportsResponse.OPTIONAL
        if name in admin:
            async_register_admin_service(
                hass, DOMAIN, name, handle, schema=vol.Schema(fields),
                supports_response=supports)
        else:
            hass.services.async_register(
                DOMAIN, name, handle, schema=vol.Schema(fields),
                supports_response=supports)
    runtime["services"] = names


async def async_setup_entry(hass, entry):
    await _async_register_services(hass)
    engine = (AvaClient(entry.data["console"], entry.data["identity"], entry.data["peer"])
              if entry.data.get("identity") and entry.data.get("peer") else None)
    entry.runtime_data = Coordinator(hass, entry, engine)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    schedule_panel(hass, entry)
    entries = hass.config_entries.async_entries(DOMAIN)
    package_entry = next((item for item in entries
                          if getattr(item, "runtime_data", None) is not None), entry)
    try:
        await async_install_package(hass, package_entry)
    except Exception:
        LOGGER.exception("Could not restore the PS5 Connect YAML package")
    return True


async def async_unload_entry(hass, entry):
    coordinator = entry.runtime_data
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    coordinator.unloading = True
    # Drain writes and in-flight opens before a permanent removal can start.
    async with coordinator.history_lock, coordinator.live_lock:
        session_id = coordinator.live_session_id
    if session_id:
        try:
            await coordinator.close_live(session_id)
        except HostError:
            LOGGER.warning("Could not confirm Bluetooth adapter restoration on unload")
    return True


async def async_remove_entry(hass, entry):
    """Clean up only after an explicit removal, including disabled entries."""
    runtime = hass.data.setdefault(DOMAIN, {})
    async with runtime.setdefault("lock", asyncio.Lock()):
        await remove_entry_data(hass, entry)
