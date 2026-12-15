"""Validate saved onboarding choices without controlling the console."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping

SWITCH_ENTITY = re.compile(r"switch\.[a-z0-9_]+\Z")


def setup_status(options: Mapping) -> dict:
    """Expose only the three selections used by the panel."""
    return {
        "uid": options.get("setup_uid"),
        "title_id": options.get("setup_title_id"),
        "switch_entity_id": options.get("setup_switch_entity_id"),
    }


def verified_catalog_titles(catalog: Mapping) -> list[dict]:
    """Use only a complete, current inventory for onboarding."""
    if (not isinstance(catalog, Mapping)
            or catalog.get("incomplete") is not False
            or catalog.get("registered_unavailable") is not False
            or not isinstance(catalog.get("titles"), list)):
        raise ValueError("The console catalog is incomplete; retry after it refreshes")
    return catalog["titles"]

def validate_setup(
    uid: int,
    title_id: str,
    switch_entity_id: str,
    users: list[dict],
    titles: list[dict],
    switch_exists: Callable[[str], bool],
) -> dict:
    """Require an identified active profile, catalog title and real HA switch."""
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
    if not isinstance(title_id, str) or not title_id:
        raise ValueError("Select a title from the console catalog")
    matching_titles = [
        row for row in titles
        if isinstance(row, dict) and row.get("title_id") == title_id
        and row.get("system") is False
    ]
    if len(matching_titles) != 1:
        raise ValueError("The selected title is not an unambiguous installed application")
    if not isinstance(switch_entity_id, str):
        raise ValueError("Select a Home Assistant switch or leave it empty")
    if switch_entity_id and (
            not SWITCH_ENTITY.fullmatch(switch_entity_id)
            or not switch_exists(switch_entity_id)):
        raise ValueError("The selected Home Assistant switch no longer exists")
    return {
        "uid": uid,
        "title_id": title_id,
        "switch_entity_id": switch_entity_id,
    }