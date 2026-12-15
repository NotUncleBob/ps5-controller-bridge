"""PS5 Connect integration: AVA1 library, profiles and console controls."""

import asyncio
import logging
from datetime import timedelta
from time import monotonic

import voluptuous as vol
from homeassistant.core import SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.service import async_register_admin_service
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import EngineError
from .ava_client import ACTIONS, AvaClient
from .catalog import retain_titles
from .covers import fetch_icon, missing_icons, save_icon
from .dashboard import register_assets, schedule_panel
from .profiles import activate_user, generate_pin, profile_users, users_with_avatars, validate_pin_status
from .setup import setup_status, validate_setup, verified_catalog_titles

DOMAIN = "ps5_connect"
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
LOGGER = logging.getLogger(__name__)
PLATFORMS = ["media_player", "sensor"]


class Coordinator(DataUpdateCoordinator):
    def __init__(self, hass, entry, engine):
        super().__init__(hass, LOGGER, name=DOMAIN, config_entry=entry,
                         update_interval=timedelta(seconds=30))
        self.engine = engine
        self.library = None
        self.next_scan = 0
        self.library_lock = asyncio.Lock()
        self.cover_task = None
        self.cover_revision = 0
        self.retry_icons = {}
        self.art_folder = hass.config.path("www", "ps5_connect")

    async def sync_artwork(self, ids):
        try:
            missing = await self.hass.async_add_executor_job(
                missing_icons, self.art_folder, ids)
            for title_id in missing:
                if monotonic() < self.retry_icons.get(title_id, 0):
                    continue
                async with self.engine.connection() as session:
                    png = await fetch_icon(session, title_id)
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
            if not force and monotonic() < self.next_scan:
                return self.library
            current = await self.engine.games()
            self.library = retain_titles(self.library, current)
            partial = bool(current.get("incomplete") or current.get("registered_unavailable"))
            self.next_scan = monotonic() + (15 if partial else 120)
            if not self.cover_task or self.cover_task.done():
                ids = [row["title_id"] for row in self.library["titles"]]
                self.cover_task = self.config_entry.async_create_background_task(
                    self.hass, self.sync_artwork(ids), "PS5 Connect cover sync")
            self.async_update_listeners()
            return self.library

    async def _async_update_data(self):
        try:
            running = await self.engine.running()
        except EngineError as exc:
            self.next_scan = 0
            raise UpdateFailed(str(exc)) from exc
        if monotonic() >= self.next_scan:
            try:
                await self.refresh_library()
            except EngineError as exc:
                LOGGER.warning("Could not refresh library: %s", exc)
                self.next_scan = monotonic() + 29
        return running


async def async_setup(hass, config):
    await register_assets(hass)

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
        try:
            if name == "users":
                return await users_with_avatars(engine)
            if name == "setup_status":
                return setup_status(entry.options)
            if name == "save_setup":
                profiles = profile_users(await engine.profile_info())
                catalog = await coordinator.refresh_library(force=True)
                try:
                    titles = verified_catalog_titles(catalog)
                    selected = validate_setup(
                        call.data["uid"], call.data["title_id"],
                        call.data.get("switch_entity_id", ""), profiles, titles,
                        lambda entity_id: hass.states.get(entity_id) is not None,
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
                return await activate_user(engine, call.data["uid"])
            if name == "generate_pin":
                return await generate_pin(engine)
            if name == "pin_status":
                return validate_pin_status(await engine.pin_status())
            if name == "check_direct":
                try:
                    await engine.connect()
                except (EngineError, ValueError):
                    return {"reachable": False, "version": None}
                return {"reachable": True, "version": engine.version}
            if name == "list_games":
                return await coordinator.refresh_library(force=True)
            if name == "running_games":
                return {"apps": await engine.running()}
            if name == "operations":
                return {"version": engine.version, "transport": "ava1",
                        "operations": [item for item in ACTIONS
                                       if item.startswith(call.data.get("prefix", ""))]}
            if name == "power":
                result = await engine.power(call.data["action"])
            else:
                action = {"stop": "kill"}.get(name, name)
                result = await engine.control(action, call.data["title_id"])
            await coordinator.async_request_refresh()
            return {"result": result} if call.return_response else None
        except EngineError as exc:
            raise HomeAssistantError(str(exc)) from exc

    names = ("check_direct", "list_games", "running_games", "operations",
             "users", "setup_status", "save_setup", "activate_account", "generate_pin", "pin_status",
             "launch", "stop", "suspend", "resume", "power")
    required_response = {"check_direct", "list_games", "running_games", "operations",
             "users", "setup_status", "save_setup", "activate_account", "generate_pin", "pin_status"}
    admin = {"users", "setup_status", "save_setup", "activate_account", "generate_pin", "pin_status", "power"}
    for name in names:
        fields = {vol.Optional("entry_id"): str}
        if name == "operations":
            fields[vol.Optional("prefix")] = str
        elif name == "power":
            fields[vol.Required("action")] = vol.In(
                ["standby", "shutdown", "reboot"])
        elif name == "activate_account":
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
    return True


async def async_setup_entry(hass, entry):
    engine = AvaClient(entry.data["console"], entry.data["identity"],
                       entry.data["peer"])
    entry.runtime_data = Coordinator(hass, entry, engine)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    schedule_panel(hass, entry)
    return True


async def async_unload_entry(hass, entry):
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
