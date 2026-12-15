"""Console power switch."""

from homeassistant.components.switch import SwitchEntity
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import DOMAIN
from .api import EngineError
from .entity import console_device_info


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([ConsolePowerSwitch(entry)])


class ConsolePowerSwitch(CoordinatorEntity, SwitchEntity):
    """Wake the console through its saved controller and shut it down through AVA1."""

    _attr_icon = "mdi:power"

    def __init__(self, entry):
        super().__init__(entry.runtime_data)
        self._attr_unique_id = entry.entry_id + "_power"
        self._attr_name = entry.title + " PS5 power"
        self._attr_device_info = console_device_info(entry)

    @property
    def available(self):
        return True

    @property
    def is_on(self):
        return self.coordinator.console_state in ("on", "rest")

    @property
    def extra_state_attributes(self):
        return {"console_state": self.coordinator.console_state,
                "off_confirmed": self.coordinator.console_state == "off"}

    async def async_turn_on(self, **kwargs):
        entry = self.coordinator.config_entry
        if not entry.options.get("setup_bt_controller") or not entry.options.get("setup_bt_verified"):
            raise HomeAssistantError("Verify and select the saved Bluetooth controller first")
        await self.hass.services.async_call(
            DOMAIN, "start_bluetooth",
            {"entry_id": entry.entry_id, "language": "eng"}, blocking=True)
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
