"""Browse and control installed titles."""

from homeassistant.components.media_player import (
    MediaPlayerEntity, MediaPlayerEntityFeature, MediaPlayerState, MediaPlayerDeviceClass,
)
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .entity import console_device_info


async def async_setup_entry(hass, entry, async_add_entities):
    console = Console(entry, async_add_entities)
    entities = [console]
    selected = entry.runtime_data.selected_title
    if selected:
        console._known_titles.add(selected["title_id"])
        entities.append(Game(entry.runtime_data, entry, selected["title_id"]))
    async_add_entities(entities)
    if entry.runtime_data.engine is not None or entry.options.get("setup_has_jailbreak") is False:
        await entry.runtime_data.async_request_refresh()


class Console(CoordinatorEntity, MediaPlayerEntity):
    _attr_device_class = MediaPlayerDeviceClass.TV
    _attr_supported_features = (
        MediaPlayerEntityFeature.SELECT_SOURCE | MediaPlayerEntityFeature.STOP
        | MediaPlayerEntityFeature.PLAY_MEDIA
    )

    def __init__(self, entry, async_add_entities):
        super().__init__(entry.runtime_data)
        self._attr_unique_id = entry.entry_id
        self._attr_name = entry.title
        self._attr_device_info = console_device_info(entry)
        self._async_add_entities = async_add_entities
        self._known_titles = set()

    @property
    def available(self):
        if not super().available:
            return False
        if self.coordinator.config_entry.options.get("setup_has_jailbreak") is False:
            return True
        return self.coordinator.ava_online

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.async_on_remove(self.coordinator.async_add_listener(self._sync_games))
        self._sync_games()

    def _sync_games(self):
        library = self.coordinator.library
        titles = (library or {}).get("titles", [])
        selected = self.coordinator.selected_title
        if (selected and (library is None or library.get("incomplete") is True
                          or library.get("registered_unavailable"))
                and all(title.get("title_id") != selected["title_id"] for title in titles)):
            titles = [*titles, selected]
        new_titles = [title for title in titles
                      if title.get("title_id")
                      and title.get("title_id") not in self._known_titles]
        if not new_titles:
            return
        self._known_titles.update(title["title_id"] for title in new_titles)
        self._async_add_entities(
            [Game(self.coordinator, self.coordinator.config_entry, title["title_id"])
             for title in new_titles],
            update_before_add=True,
        )

    @property
    def titles(self):
        library = self.coordinator.library
        titles = (library or {}).get("titles", [])
        selected = self.coordinator.selected_title
        if (selected and (library is None or library.get("incomplete") is True
                          or library.get("registered_unavailable"))
                and all(title.get("title_id") != selected["title_id"] for title in titles)):
            titles = [*titles, selected]
        return {t["title_id"]: f"{t.get('title_name') or 'Untitled'} [{t['title_id']}]"
                for t in titles
                if t.get("title_id")}

    @property
    def source_list(self):
        return sorted(self.titles.values(), key=str.casefold)

    @property
    def active(self):
        if (self.coordinator.config_entry.options.get("setup_has_jailbreak") is not False
                and not self.coordinator.ava_online):
            return []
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
                raise HomeAssistantError("This action requires a connection to the console")
            await self.hass.services.async_call(
                "ps5_connect", "launch",
                {"entry_id": self.coordinator.config_entry.entry_id,
                 "title_id": title}, blocking=True)
            return
        if self.coordinator.engine is None:
            raise HomeAssistantError("Connect the console before controlling titles")
        service = {"kill": "stop"}.get(action, action)
        await self.hass.services.async_call(
            "ps5_connect", service,
            {"entry_id": self.coordinator.config_entry.entry_id,
             "title_id": title}, blocking=True)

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


class Game(CoordinatorEntity, MediaPlayerEntity):
    """A controllable media-player entity for one installed game."""

    _attr_device_class = MediaPlayerDeviceClass.TV
    _attr_supported_features = MediaPlayerEntityFeature.PLAY_MEDIA | MediaPlayerEntityFeature.STOP

    def __init__(self, coordinator, entry, title_id):
        super().__init__(coordinator)
        self._entry = entry
        self._title_id = title_id
        self._attr_unique_id = f"{entry.entry_id}_game_{title_id}"
        self._attr_device_info = console_device_info(entry)

    @property
    def _title(self):
        library = self.coordinator.library
        title = next((title for title in (library or {}).get("titles", [])
                      if title.get("title_id") == self._title_id), None)
        selected = self.coordinator.selected_title
        if (title is None and selected and selected.get("title_id") == self._title_id
                and (library is None or library.get("incomplete") is True
                     or library.get("registered_unavailable"))):
            return selected
        return title

    @property
    def name(self):
        title = self._title
        title_name = title.get("title_name") if title else None
        return f"{self._entry.title} {title_name or 'PS5 game'} [{self._title_id}]"

    @property
    def available(self):
        ava_mode = self.coordinator.config_entry.options.get("setup_has_jailbreak") is not False
        return self._title is not None and (not ava_mode or self.coordinator.ava_online)

    @property
    def state(self):
        if (self.coordinator.config_entry.options.get("setup_has_jailbreak") is not False
                and not self.coordinator.ava_online):
            return MediaPlayerState.IDLE
        if any(app.get("title_id") == self._title_id
               for app in self.coordinator.data or []):
            return MediaPlayerState.PLAYING
        return MediaPlayerState.IDLE

    @property
    def media_title(self):
        title = self._title
        return title.get("title_name") if title else None

    @property
    def extra_state_attributes(self):
        active = next((app for app in self.coordinator.data or []
                       if app.get("title_id") == self._title_id), None)
        title = self._title or {}
        return {
            "title_id": self._title_id,
            "execution_state": active.get("execution_state", "unknown") if active else "stopped",
            "source": (self.coordinator.library or {}).get("source"),
            "certain": title.get("certain"),
        }

    async def async_play_media(self, media_type, media_id, **kwargs):
        await self.hass.services.async_call(
            "ps5_connect", "launch",
            {"entry_id": self._entry.entry_id, "title_id": self._title_id},
            blocking=True,
        )

    async def async_media_stop(self):
        if self.coordinator.config_entry.options.get("setup_has_jailbreak") is False:
            raise HomeAssistantError("Stopping a game requires a connection to the console")
        if self.coordinator.engine is None:
            raise HomeAssistantError("Connect the console before controlling titles")
        await self.hass.services.async_call(
            "ps5_connect", "stop",
            {"entry_id": self._entry.entry_id, "title_id": self._title_id},
            blocking=True,
        )
