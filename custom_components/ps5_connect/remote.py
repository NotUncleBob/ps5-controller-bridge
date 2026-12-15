"""Remote control for the PS5."""

import asyncio
import math
from collections.abc import Iterable

from homeassistant.components.remote import RemoteEntity, RemoteEntityFeature
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import DOMAIN
from .api import EngineError
from .entity import console_device_info
from .host_client import HostError


COMMANDS = {
    "up": "up", "down": "down", "left": "left", "right": "right",
    "select": "cross", "enter": "cross", "cross": "cross",
    "back": "circle", "circle": "circle", "square": "square",
    "triangle": "triangle", "home": "ps", "ps": "ps",
    "menu": "options", "options": "options",
    "l1": "l1", "l2": "l2", "r1": "r1", "r2": "r2",
    "create": "create",
}


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([ConsoleRemote(entry)])


class ConsoleRemote(CoordinatorEntity, RemoteEntity):
    """Expose game activities and the saved controller's buttons."""

    _attr_supported_features = RemoteEntityFeature.ACTIVITY

    def __init__(self, entry):
        super().__init__(entry.runtime_data)
        self._attr_unique_id = entry.entry_id + "_remote"
        self._attr_name = entry.title + " PS5 remote"
        self._attr_device_info = console_device_info(entry)
        self._command_lock = asyncio.Lock()

    @property
    def is_on(self):
        state = self.coordinator.console_state
        return True if state in ("on", "rest") else None

    @property
    def available(self):
        return True

    @property
    def activity_list(self):
        titles = self._title_rows()
        return sorted(
            (self._title_label(title) for title in titles if title.get("title_id")),
            key=str.casefold,
        )

    @property
    def current_activity(self):
        active = list(dict.fromkeys(
            app["title_id"] for app in self.coordinator.data or []
            if app.get("title_id")
        ))
        if len(active) != 1:
            return None
        title = self._titles_by_id().get(active[0])
        return self._title_label(title) if title else active[0]

    @staticmethod
    def _title_label(title):
        return f"{title.get('title_name') or 'Untitled'} [{title['title_id']}]"

    def _titles_by_id(self):
        return {title["title_id"]: title
                for title in self._title_rows()
                if title.get("title_id")}

    def _title_rows(self):
        library = self.coordinator.library
        titles = (library or {}).get("titles", [])
        selected = self.coordinator.selected_title
        if (selected and (library is None or library.get("incomplete") is True
                          or library.get("registered_unavailable"))
                and all(title.get("title_id") != selected["title_id"] for title in titles)):
            titles = [*titles, selected]
        return titles

    async def async_turn_on(self, **kwargs):
        activity = kwargs.get("activity")
        if activity:
            for title_id, title in self._titles_by_id().items():
                if activity in (title_id, self._title_label(title)):
                    await self.hass.services.async_call(
                        DOMAIN, "launch",
                        {"entry_id": self.coordinator.config_entry.entry_id,
                         "title_id": title_id}, blocking=True)
                    return
            raise HomeAssistantError("Unknown PS5 activity")
        await self.hass.services.async_call(
            DOMAIN, "start_bluetooth",
            {"entry_id": self.coordinator.config_entry.entry_id,
             "language": "eng"}, blocking=True)
        await self.coordinator.async_request_refresh()

    async def async_turn_off(self, **kwargs):
        engine = self.coordinator.engine
        if engine is None:
            raise HomeAssistantError("Power off requires an active PS5Upload pairing")
        try:
            await engine.power("shutdown")
        except EngineError as exc:
            raise HomeAssistantError(str(exc)) from exc
        await self.coordinator.async_request_refresh()

    async def async_send_command(self, command: str | Iterable[str], **kwargs):
        commands = [command] if isinstance(command, str) else list(command)
        buttons = [COMMANDS.get(item.strip().casefold()) for item in commands]
        if not buttons or any(button is None for button in buttons):
            raise HomeAssistantError("Unsupported PS5 remote command")
        repeats = kwargs.get("num_repeats", 1)
        delay = kwargs.get("delay_secs", 0.15)
        if (type(repeats) is not int or not 1 <= repeats <= 20
                or not isinstance(delay, (int, float))
                or not math.isfinite(delay) or not 0 <= delay <= 2):
            raise HomeAssistantError("Invalid PS5 remote repeat or delay")
        entry = self.coordinator.config_entry
        controller = entry.options.get("setup_bt_controller")
        if not controller or not entry.options.get("setup_bt_verified"):
            raise HomeAssistantError("Verify and select the saved Bluetooth controller first")

        async with self._command_lock:
            try:
                await self.coordinator.send_remote_commands(
                    entry.data["console"], controller, buttons, repeats, delay)
            except HostError as exc:
                raise HomeAssistantError(str(exc)) from exc
