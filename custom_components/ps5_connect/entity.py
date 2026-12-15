"""Shared Home Assistant device metadata for PS5 Connect entities."""

from homeassistant.helpers.device_registry import DeviceInfo

from . import DOMAIN


def console_device_info(entry) -> DeviceInfo:
    """Group the integration's entities under the configured console."""
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name=entry.title,
        manufacturer="Sony Interactive Entertainment",
        model="PlayStation 5",
    )
