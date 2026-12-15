"""Installed title count and inventory completeness."""

from homeassistant.components.sensor import SensorEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([Library(entry)])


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
        return {
            "cover_revision": self.coordinator.cover_revision,
            "console_version": self.coordinator.engine.version,
            "profiles_available": True,
            "console_power": True,
            "retained_from_previous": data.get("retained_from_previous", False),
            **{key: data.get(key) for key in
               ("incomplete", "registered_unavailable", "source")},
        }
