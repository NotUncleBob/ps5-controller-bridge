"""Validate saved onboarding choices without controlling the console."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from pathlib import Path

SWITCH_ENTITY = re.compile(r"switch\.[a-z0-9_]+\Z")
CONTROLLER_TYPES = frozenset({"dualshock4", "dualsense", "existing"})
USB_MODELS = {"05c4": "dualshock4", "09cc": "dualshock4", "0ce6": "dualsense"}


def controller_usb_status(root: Path = Path("/sys/bus/usb/devices")) -> dict:
    """Observe hotplug via Linux USB product IDs. Never open a HID device."""
    try:
        devices = list(root.iterdir())
    except OSError:
        return {"available": False, "models": []}
    models = []
    readable = False
    for device in devices:
        if ":" in device.name:  # Skip interfaces of composite devices.
            continue
        try:
            vendor = (device / "idVendor").read_text(encoding="ascii").strip().lower()
            readable = True
            if vendor != "054c":
                continue
            product = (device / "idProduct").read_text(encoding="ascii").strip().lower()
        except (OSError, UnicodeError):
            continue  # Removal during enumeration is normal.
        if product in USB_MODELS:
            models.append(USB_MODELS[product])
    return {"available": readable, "models": sorted(models)}


def panel_ready(options: Mapping, *, paired: bool, library: Mapping | None) -> bool:
    """Require saved wizard choices, independent of PS5 power and connectivity."""
    route = options.get("setup_has_jailbreak")
    controller = options.get("setup_controller_type")
    switch = options.get("setup_switch_entity_id")
    profile = options.get("setup_rp_profile")
    if (type(route) is not bool or controller not in CONTROLLER_TYPES
            or not isinstance(switch, str) or (switch and not SWITCH_ENTITY.fullmatch(switch))
            or not isinstance(profile, str) or not profile):
        return False
    # USB capture identifies the physical controller but does not verify its
    # Bluetooth identity. The setup is complete only after that verification.
    bluetooth_controller = options.get("setup_bt_controller")
    if (not isinstance(bluetooth_controller, str)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,31}", bluetooth_controller)
            or options.get("setup_bt_verified") is not True):
        return False
    if not route:
        return bool(library and library.get("source") == "remote_play"
                    and library.get("incomplete") is False)
    uid = options.get("setup_uid")
    return bool(paired and type(uid) is int and 0 < uid <= 2**32 - 1
                and profile == f"user_{uid}" and options.get("setup_title_id")
                and options.get("setup_title_name"))


def setup_status(options: Mapping) -> dict:
    """Expose saved onboarding choices to the panel."""
    return {
        "has_jailbreak": options.get("setup_has_jailbreak"),
        "controller_type": options.get("setup_controller_type"),
        "controller_name": options.get("setup_bt_controller"),
        "controller_verified": options.get("setup_bt_verified") is True,
        "uid": options.get("setup_uid"),
        "title_id": options.get("setup_title_id"),
        "title_name_saved": bool(options.get("setup_title_name")),
        "switch_entity_id": options.get("setup_switch_entity_id"),
        "switch_configured": "setup_switch_entity_id" in options,
    }


def validate_equipment(has_jailbreak: bool, controller_type: str) -> dict:
    """Require an explicit route and a supported physical controller choice."""
    if type(has_jailbreak) is not bool:
        raise ValueError("Choose whether the console will use jailbreak")
    if type(controller_type) is not str or controller_type not in CONTROLLER_TYPES:
        raise ValueError("Choose the controller you will use")
    return {"has_jailbreak": has_jailbreak, "controller_type": controller_type}


def verified_catalog_titles(catalog: Mapping) -> list[dict]:
    """Use only a complete, current inventory for onboarding."""
    if (not isinstance(catalog, Mapping)
            or catalog.get("incomplete") is not False
            or catalog.get("registered_unavailable") is not False
            or not isinstance(catalog.get("titles"), list)):
        raise ValueError("The console catalog is incomplete; retry after it refreshes")
    return catalog["titles"]


def validate_switch_choice(
    switch_entity_id: str, switch_exists: Callable[[str], bool],
) -> str:
    """A switch is optional, but a chosen one must still exist in HA."""
    if not isinstance(switch_entity_id, str):
        raise ValueError("Select a Home Assistant switch or leave it empty")
    if switch_entity_id and (
            not SWITCH_ENTITY.fullmatch(switch_entity_id)
            or not switch_exists(switch_entity_id)):
        raise ValueError("The selected Home Assistant switch is unavailable")
    return switch_entity_id


def external_switch_ids(entities) -> list[str]:
    """List switch entities owned outside PS5 Connect, even if an old entry remains."""
    return sorted({entity.entity_id for entity in entities
                   if isinstance(getattr(entity, "entity_id", None), str)
                   and entity.entity_id.startswith("switch.")
                   and getattr(entity, "platform", None) != "ps5_connect"})


def validate_title_choice(title_id: str, titles: list[dict]) -> str:
    """Accept one installed application from the current complete catalog."""
    if not isinstance(title_id, str) or not title_id or title_id == "PSUP00001":
        raise ValueError("Select an application from the console catalog")
    matches = [row for row in titles if isinstance(row, dict)
               and row.get("title_id") == title_id and row.get("system") is False]
    if len(matches) != 1:
        raise ValueError("The selected title is not an unambiguous installed application")
    return title_id


def validate_user_choice(uid: int, users: list[dict]) -> int:
    """Require one console profile with a verified active account and slot."""
    if type(uid) is not int or not 0 < uid <= 2**32 - 1:
        raise ValueError("Select a valid console user")
    matches = [user for user in users if type(user.get("uid")) is int and user["uid"] == uid]
    if len(matches) != 1:
        raise ValueError("The selected console user is missing or ambiguous")
    profile = matches[0]
    if (type(profile.get("slot")) is not int
            or not 1 <= profile["slot"] <= 16
            or profile.get("activated") is not True
            or not isinstance(profile.get("account_id_b64"), str)
            or not profile["account_id_b64"]):
        raise ValueError("The selected console user needs a verified activated account")
    return uid

def validate_setup(
    uid: int,
    title_id: str,
    switch_entity_id: str,
    users: list[dict],
    titles: list[dict],
    switch_exists: Callable[[str], bool],
) -> dict:
    """Require an identified active profile, catalog title and real HA switch."""
    validate_user_choice(uid, users)
    validate_title_choice(title_id, titles)
    validate_switch_choice(switch_entity_id, switch_exists)
    return {
        "uid": uid,
        "title_id": title_id,
        "switch_entity_id": switch_entity_id,
    }
