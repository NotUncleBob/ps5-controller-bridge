"""Installed title count and inventory completeness."""

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .release_status import RELEASES_URL, newer
from .setup import panel_ready
from .entity import console_device_info


async def async_setup_entry(hass, entry, async_add_entities):
    library = Library(entry, async_add_entities)
    entities = [
        library,
        SetupState(entry),
        ConsolePowerState(entry),
    ]
    selected = entry.runtime_data.selected_user
    if selected:
        library._known_users.add(selected["uid"])
        entities.append(ConsoleUser(entry.runtime_data, entry, selected["uid"]))
    async_add_entities(entities)


class SetupState(CoordinatorEntity, SensorEntity):
    """Expose only readiness to all viewers, even with the console powered off."""

    def __init__(self, entry):
        super().__init__(entry.runtime_data)
        self._attr_unique_id = entry.entry_id + "_setup"
        self._attr_name = entry.title + " setup"
        self._attr_device_info = console_device_info(entry)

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

    def __init__(self, entry, async_add_entities):
        super().__init__(entry.runtime_data)
        self._attr_unique_id = entry.entry_id + "_titles"
        self._attr_name = entry.title + " installed titles"
        self._attr_device_info = console_device_info(entry)
        self._async_add_entities = async_add_entities
        self._known_users = set()

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.async_on_remove(self.coordinator.async_add_listener(self._sync_users))
        self._sync_users()

    def _sync_users(self):
        users = list(self.coordinator.users)
        selected = self.coordinator.selected_user
        if selected and not users:
            users.append(selected)
        new_users = [user for user in users
                     if user.get("uid") not in self._known_users]
        if not new_users:
            return
        self._known_users.update(user["uid"] for user in new_users)
        self._async_add_entities(
            [ConsoleUser(self.coordinator, self.coordinator.config_entry, user["uid"])
             for user in new_users],
            update_before_add=True,
        )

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
            "ava_paired": engine is not None,
            "ava_online": self.coordinator.ava_online,
            "profiles_available": engine is not None and self.coordinator.ava_online,
            "console_power": engine is not None,
            "launchable_title_ids": ([row["title_id"] for row in data.get("titles", [])
                                      if row.get("certain") is True]
                                     if not ava_mode and data.get("incomplete") is False else []),
            "retained_from_previous": data.get("retained_from_previous", False),
            **{key: data.get(key) for key in
               ("incomplete", "registered_unavailable", "source", "available", "stale",
                "reason")},
        }


class ConsolePowerState(CoordinatorEntity, SensorEntity):
    """Report DDP power state independently from the switch control entity."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["on", "rest", "off"]
    _attr_icon = "mdi:power"

    def __init__(self, entry):
        super().__init__(entry.runtime_data)
        self._attr_unique_id = entry.entry_id + "_power_state"
        self._attr_name = entry.title + " PS5 power state"
        self._attr_device_info = console_device_info(entry)

    @property
    def available(self):
        return True

    @property
    def native_value(self):
        state = self.coordinator.console_state
        return state if state in ("on", "rest") else "off"

    @property
    def extra_state_attributes(self):
        state = self.coordinator.console_state
        return {
            "ddp_state": state,
            "off_confirmed": state == "off",
            "off_is_inferred": state == "unknown",
        }


class ConsoleUser(CoordinatorEntity, SensorEntity):
    """One state entity for each user reported by PS5Upload."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["foreground", "available", "inactive"]
    _attr_icon = "mdi:account"

    def __init__(self, coordinator, entry, uid):
        super().__init__(coordinator)
        self._entry = entry
        self._uid = uid
        self._attr_unique_id = f"{entry.entry_id}_user_{uid}"
        self._attr_device_info = console_device_info(entry)

    @property
    def _user(self):
        user = next((user for user in self.coordinator.users
                     if user.get("uid") == self._uid), None)
        selected = self.coordinator.selected_user
        if user is None and not self.coordinator.users and selected:
            if selected.get("uid") == self._uid:
                return selected
        return user

    @property
    def name(self):
        user = self._user
        label = user.get("name") if user else None
        return f"{self._entry.title} user {label or self._uid}"

    @property
    def available(self):
        ava_mode = self.coordinator.config_entry.options.get("setup_has_jailbreak") is not False
        return self._user is not None and (not ava_mode or self.coordinator.ava_online)

    @property
    def native_value(self):
        user = self._user
        if user is None:
            return None
        if user.get("uid") == self.coordinator.foreground_uid:
            return "foreground"
        return "available" if user.get("activated") else "inactive"

    @property
    def extra_state_attributes(self):
        user = self._user
        if user is None:
            return {}
        return {
            "console_user_id": user.get("uid"),
            "slot": user.get("slot"),
            "activated": user.get("activated"),
            "offline_activated": user.get("offline_activated"),
            "foreground": user.get("uid") == self.coordinator.foreground_uid,
        }
