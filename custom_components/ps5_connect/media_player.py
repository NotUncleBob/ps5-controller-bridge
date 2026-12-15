"""Browse and control installed titles."""

from homeassistant.components.media_player import (
    MediaPlayerEntity, MediaPlayerEntityFeature, MediaPlayerState, MediaPlayerDeviceClass,
)
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import EngineError


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([Console(entry)])
    if entry.runtime_data.engine is not None or entry.options.get("setup_has_jailbreak") is False:
        await entry.runtime_data.async_request_refresh()


class Console(CoordinatorEntity, MediaPlayerEntity):
    _attr_device_class = MediaPlayerDeviceClass.TV
    _attr_supported_features = (
        MediaPlayerEntityFeature.SELECT_SOURCE | MediaPlayerEntityFeature.STOP
        | MediaPlayerEntityFeature.PLAY_MEDIA
    )

    def __init__(self, entry):
        super().__init__(entry.runtime_data)
        self._attr_unique_id = entry.entry_id
        self._attr_name = entry.title

    @property
    def titles(self):
        return {t["title_id"]: f"{t.get('title_name') or 'Untitled'} [{t['title_id']}]"
                for t in (self.coordinator.library or {}).get("titles", [])
                if t.get("title_id")}

    @property
    def source_list(self):
        return sorted(self.titles.values(), key=str.casefold)

    @property
    def active(self):
        return list(dict.fromkeys(p["title_id"] for p in self.coordinator.data or []))

    @property
    def extra_state_attributes(self):
        return {"execution_states": {
            app["title_id"]: app.get("execution_state", "unknown")
            for app in self.coordinator.data or []
        }}

    @property
    def source(self):
        if len(self.active) == 1:
            return self.titles.get(self.active[0], self.active[0])
        return None

    @property
    def media_title(self):
        return self.source or ", ".join(self.active) or None

    @property
    def state(self):
        if (self.coordinator.config_entry.options.get("setup_has_jailbreak") is False
                and self.coordinator.console_state != "on"):
            return MediaPlayerState.OFF
        return MediaPlayerState.PLAYING if self.active else MediaPlayerState.IDLE

    async def control(self, action, title):
        if self.coordinator.config_entry.options.get("setup_has_jailbreak") is False:
            if action != "launch":
                raise HomeAssistantError("This action needs PS5Upload")
            await self.hass.services.async_call(
                "ps5_connect", "launch",
                {"entry_id": self.coordinator.config_entry.entry_id,
                 "title_id": title}, blocking=True)
            return
        if self.coordinator.engine is None:
            raise HomeAssistantError("Pair PS5Upload before controlling titles")
        try:
            await self.coordinator.engine.control(action, title)
        except EngineError as exc:
            raise HomeAssistantError(str(exc)) from exc
        await self.coordinator.async_request_refresh()

    async def async_select_source(self, source):
        for title, label in self.titles.items():
            if source == label:
                await self.control("launch", title)
                return
        raise HomeAssistantError("Unknown game")

    async def async_play_media(self, media_type, media_id, **kwargs):
        await self.control("launch", media_id)

    async def async_media_stop(self):
        if len(self.active) != 1:
            raise HomeAssistantError("Use ps5_connect.stop with an explicit title_id")
        await self.control("kill", self.active[0])
