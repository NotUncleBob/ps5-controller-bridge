"""Provision the integration-owned Home Assistant YAML package safely."""

import logging
import os
import re
import tempfile
from hashlib import sha256
from pathlib import Path


PACKAGE_NAME = "ps5_connect.yaml"
PACKAGE_TEMPLATE = Path(__file__).with_name("ps5_connect.package.yaml")
LOGGER = logging.getLogger(__name__)
ENTITY_DOMAINS = {
    "CONSOLE_PLAYER": "media_player",
    "POWER_SENSOR": "sensor",
    "POWER_SWITCH": "switch",
    "CONSOLE_REMOTE": "remote",
}
MANAGED_MARKER = "# PS5 Connect managed package sha256="


def _normalize_package(content):
    content = content.replace("\r\n", "\n")
    if content.startswith(MANAGED_MARKER):
        content = content.partition("\n")[2]
    for token, domain in ENTITY_DOMAINS.items():
        pattern = rf"(?m)(entity_id:\s*){re.escape(domain)}\.[a-z0-9_]+"
        content = re.sub(pattern, rf"\1@@{token}@@", content)
    return content


def render_package(template, entity_ids):
    """Fill the four entity references using Home Assistant's entity registry."""
    rendered = template
    for token, domain in ENTITY_DOMAINS.items():
        entity_id = entity_ids.get(token.lower())
        if not isinstance(entity_id, str) or not re.fullmatch(
                rf"{re.escape(domain)}\.[a-z0-9_]+", entity_id):
            raise ValueError(f"Missing or invalid {domain} entity ID")
        marker = f"@@{token}@@"
        if marker not in rendered:
            raise ValueError(f"The package template is missing {marker}")
        rendered = rendered.replace(marker, entity_id)
    if "@@" in rendered:
        raise ValueError("The package template has unresolved markers")
    digest = sha256(rendered.encode("utf-8")).hexdigest()
    return f"{MANAGED_MARKER}{digest}\n{rendered}"


def is_official_package(content, source_path=PACKAGE_TEMPLATE):
    """Recognize the shipped package even after its entity IDs were rendered."""
    content = content.replace("\r\n", "\n")
    if content.startswith(MANAGED_MARKER):
        marker, _, body = content.partition("\n")
        return marker.removeprefix(MANAGED_MARKER) == sha256(
            body.encode("utf-8")).hexdigest()
    source = Path(source_path).read_text(encoding="utf-8")
    return _normalize_package(content) == _normalize_package(source)


def ensure_package(config_dir, entity_ids, source_path=PACKAGE_TEMPLATE):
    """Create or update the shipped package; preserve any user modifications."""
    root = Path(config_dir)
    folder = root / "packages"
    destination = folder / PACKAGE_NAME
    if root.is_symlink() or folder.is_symlink() or destination.is_symlink():
        raise ValueError("Linked package path outside the Home Assistant config")

    template = Path(source_path).read_text(encoding="utf-8")
    rendered = render_package(template, entity_ids)
    if destination.exists():
        if not destination.is_file():
            raise ValueError("The PS5 Connect package path is not a regular file")
        current = destination.read_text(encoding="utf-8")
        if not is_official_package(current, source_path):
            raise ValueError("The PS5 Connect package has local modifications")
        if current == rendered:
            return False

    folder.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
                "w", encoding="utf-8", newline="\n", dir=folder,
                prefix=f".{PACKAGE_NAME}.", suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(rendered)
        os.replace(temporary, destination)
    except Exception:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
        raise
    return True


async def async_install_package(hass, entry):
    """Install the generated package and reload YAML when it changes."""
    from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
    from homeassistant.helpers import entity_registry as er

    registry = er.async_get(hass)
    entity_ids = {
        "console_player": registry.async_get_entity_id(
            "media_player", "ps5_connect", entry.entry_id),
        "power_sensor": registry.async_get_entity_id(
            "sensor", "ps5_connect", entry.entry_id + "_power_state"),
        "power_switch": registry.async_get_entity_id(
            "switch", "ps5_connect", entry.entry_id + "_power"),
        "console_remote": registry.async_get_entity_id(
            "remote", "ps5_connect", entry.entry_id + "_remote"),
    }
    if any(value is None for value in entity_ids.values()):
        raise ValueError("PS5 Connect entities are not registered yet")

    changed = await hass.async_add_executor_job(
        ensure_package, hass.config.config_dir, entity_ids)
    if not changed:
        return False

    async def reload_yaml(_event=None):
        if not hass.services.has_service("homeassistant", "reload_all"):
            LOGGER.warning("Could not reload the regenerated PS5 Connect package")
            return
        try:
            await hass.services.async_call(
                "homeassistant", "reload_all", {}, blocking=True)
        except Exception:
            LOGGER.exception("Could not reload the regenerated PS5 Connect package")

    if hass.is_running:
        await reload_yaml()
    else:
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, reload_yaml)
    return True
