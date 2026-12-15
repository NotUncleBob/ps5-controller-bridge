"""Keep the setup route available alongside the optional Lovelace dashboard."""

from pathlib import Path

from homeassistant.components import frontend, lovelace, panel_custom
from homeassistant.components.http import StaticPathConfig
from homeassistant.const import EVENT_LOVELACE_UPDATED
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.start import async_at_start

from .ava_wire import address

PATH = "ps5-connect-dashboard"
DASHBOARD = "dashboard-ps5-connect"
MODULE = "/ps5-connect-static/ps5-connect-panel.js"
PANEL_VERSION = "0.3.21"
PANEL_URL = f"{MODULE}?v={PANEL_VERSION}"
# Custom elements stay registered for the lifetime of the HA frontend.
PANEL_NAME = "ps5-connect-panel-v" + PANEL_VERSION.replace(".", "-")


async def register_assets(hass):
    folder = hass.config.path("www", "ps5_connect")
    await hass.async_add_executor_job(Path(folder).mkdir, 0o755, True, True)
    await hass.http.async_register_static_paths([
        StaticPathConfig(
            MODULE, str(Path(__file__).with_name("ps5-connect-panel.js")), False),
        StaticPathConfig(
            "/ps5-connect-static/dualsense-pad.mjs",
            str(Path(__file__).with_name("static") / "dualsense-pad.mjs"), False),
        StaticPathConfig(
            "/ps5-connect-static/dualsense-pad.css",
            str(Path(__file__).with_name("static") / "dualsense-pad.css"), False),
        StaticPathConfig("/ps5-connect-art", folder, False),
    ])


def _start_button(hass, registry, entry):
    """Use the existing PS5 Control start button only for the same console."""
    host, _ = address(entry.data["console"])
    for old in hass.config_entries.async_entries("rp_ps5"):
        if old.data.get("host") != host:
            continue
        button = registry.async_get_entity_id(
            "button", "rp_ps5", f"{old.entry_id}-start")
        if button:
            return button
    return None


async def _has_dashboard(hass, path, entry_id):
    """Only a working PS5 Connect view for this console replaces its sidebar link."""
    data = hass.data.get(lovelace.LOVELACE_DATA)
    store = data.dashboards.get(path) if data else None
    if not store or not (store.config or {}).get("show_in_sidebar"):
        return False
    try:
        config = await store.async_load(False)
    except (HomeAssistantError, ValueError, OSError):
        return False
    if not isinstance(config, dict) or not isinstance(config.get("views"), list):
        return False
    return any(
        isinstance(card, dict) and card.get("type") == "custom:ps5-connect-panel"
        and card.get("entry") == entry_id
        for view in config["views"] if isinstance(view, dict) and isinstance(view.get("cards"), list)
        for card in view["cards"]
    )


def schedule_panel(hass, entry):
    async def install(_hass):
        registry = er.async_get(hass)
        player = registry.async_get_entity_id(
            "media_player", "ps5_connect", entry.entry_id)
        sensor = registry.async_get_entity_id(
            "sensor", "ps5_connect", entry.entry_id + "_titles")
        setup = registry.async_get_entity_id(
            "sensor", "ps5_connect", entry.entry_id + "_setup")
        if not player or not sensor:
            return
        entries = hass.config_entries.async_entries("ps5_connect")
        primary = entries[0].entry_id == entry.entry_id
        suffix = "" if primary else f"-{entry.entry_id.lower()}"
        path, dashboard = PATH + suffix, DASHBOARD + suffix
        title = "PS5 Connect" if primary else entry.title
        if frontend.async_panel_exists(hass, path):
            return
        if not entry.options.get("show_panel", True):
            return
        await panel_custom.async_register_panel(
            hass, frontend_url_path=path,
            webcomponent_name=PANEL_NAME,
            sidebar_title=title,
            sidebar_icon="mdi:controller-classic", module_url=PANEL_URL,
            config={"entry": entry.entry_id, "player": player, "library": sensor,
                    "setup": setup, "art": "/ps5-connect-art",
                    "start_button": _start_button(hass, registry, entry),
                    "dashboard": {"path": dashboard, "title": title, "module": PANEL_URL}},
            require_admin=False,
        )

        async def sync_sidebar(event=None):
            if event and event.data.get("url_path") != dashboard:
                return
            visible = not await _has_dashboard(hass, dashboard, entry.entry_id)
            panel = hass.data[frontend.DATA_PANELS].get(path)
            if (not panel or panel.show_in_sidebar == visible
                    or (panel.config or {}).get("entry") != entry.entry_id):
                return
            frontend.async_register_built_in_panel(
                hass, panel.component_name, frontend_url_path=path,
                sidebar_title=panel.sidebar_title, sidebar_icon=panel.sidebar_icon,
                config=panel.config, require_admin=panel.require_admin,
                show_in_sidebar=visible, update=True,
            )

        @callback
        def remove():
            frontend.async_remove_panel(hass, path, warn_if_unknown=False)

        entry.async_on_unload(remove)
        entry.async_on_unload(hass.bus.async_listen(EVENT_LOVELACE_UPDATED, sync_sidebar))
        await sync_sidebar()

    entry.async_on_unload(async_at_start(hass, install))
