"""Installed title count and inventory completeness."""

from homeassistant.components.sensor import SensorEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .release_status import RELEASES_URL, newer
from .setup import panel_ready


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([Library(entry), SetupState(entry)])


class SetupState(CoordinatorEntity, SensorEntity):
    """Expose only readiness to all viewers, even with the console powered off."""

    def __init__(self, entry):
        super().__init__(entry.runtime_data)
        self._attr_unique_id = entry.entry_id + "_setup"
        self._attr_name = entry.title + " setup"

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.async_on_remove(self.coordinator.config_entry.add_update_listener(self._changed))

    async def _changed(self, hass, entry):
        self.async_write_ha_state()

    @property
    def available(self):
        return True

    @property
    def native_value(self):
        ready = panel_ready(self.coordinator.config_entry.options,
                            paired=self.coordinator.engine is not None,
                            library=self.coordinator.library)
        return "ready" if ready else "pending"


class Library(CoordinatorEntity, SensorEntity):
    _attr_icon = "mdi:gamepad-variant"

    def __init__(self, entry):
        super().__init__(entry.runtime_data)
        self._attr_unique_id = entry.entry_id + "_titles"
        self._attr_name = entry.title + " installed titles"

    @property
    def native_value(self):
        data = self.coordinator.library
        return len(data["titles"]) if data else None

    @property
    def extra_state_attributes(self):
        data = self.coordinator.library or {}
        ava_mode = self.coordinator.config_entry.options.get("setup_has_jailbreak") is not False
        engine = self.coordinator.engine if ava_mode else None
        return {
            "cover_revision": self.coordinator.cover_revision,
            "console_version": engine.version if engine else None,
            "latest_version": self.coordinator.release_status.latest,
            "update_available": newer(
                engine.version if engine else None,
                self.coordinator.release_status.latest),
            "releases_url": RELEASES_URL,
            "profiles_available": engine is not None,
            "console_power": engine is not None,
            "launchable_title_ids": ([row["title_id"] for row in data.get("titles", [])
                                      if row.get("certain") is True]
                                     if not ava_mode and data.get("incomplete") is False else []),
            "retained_from_previous": data.get("retained_from_previous", False),
            **{key: data.get(key) for key in
               ("incomplete", "registered_unavailable", "source")},
        }
