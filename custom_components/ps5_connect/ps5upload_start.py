"""Start or update the verified console service using its official ELF."""

import asyncio
import hashlib
import ipaddress
import re
import socket
from time import monotonic
from urllib.parse import urlsplit

from aiohttp import ClientError, ClientTimeout

from .api import EngineError
from .ava_wire import address
from .release_status import LATEST_URL, newer, version

AVA_PORT = 9120
LOADER_PORT = 9021
MAX_ELF_SIZE = 64 * 1024 * 1024


class LoaderUnavailable(EngineError):
    """The existing loader has not started listening yet."""


def release_asset(release):
    """Accept one stable asset at the expected official release URL."""
    if (not isinstance(release, dict) or release.get("draft")
            or release.get("prerelease")):
        raise EngineError("No stable console service release is available")
    tag = release.get("tag_name")
    target = version(tag)
    if target is None:
        raise EngineError("Invalid console service release version")
    name = f"ps5upload-{target}.elf"
    assets = release.get("assets")
    item = next((asset for asset in assets if isinstance(asset, dict)
                 and asset.get("name") == name), None) if isinstance(assets, list) else None
    if item is None:
        raise EngineError("The stable release has no console service ELF")
    url, size, digest = (item.get(key) for key in
                         ("browser_download_url", "size", "digest"))
    try:
        parsed = urlsplit(url) if isinstance(url, str) else None
    except ValueError:
        parsed = None
    expected = f"/phantomptr/ps5upload/releases/download/{tag}/{name}"
    if (parsed is None or parsed.scheme != "https" or parsed.netloc != "github.com"
            or parsed.path != expected or parsed.query or parsed.fragment
            or type(size) is not int or not 4 <= size <= MAX_ELF_SIZE
            or (digest is not None and (not isinstance(digest, str)
                                        or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest)))):
        raise EngineError("console service release asset metadata is invalid")
    return {"version": target, "url": url, "size": size, "digest": digest}


async def _listening(host, port):
    try:
        _, writer = await asyncio.wait_for(asyncio.open_connection(host, port), 3)
    except ConnectionRefusedError:
        return False
    except (OSError, TimeoutError):
        return None
    writer.close()
    try:
        await writer.wait_closed()
    except OSError:
        pass
    return True


def _send_official_elf(host, image):
    if not image.startswith(b"\x7fELF") or len(image) > MAX_ELF_SIZE:
        raise EngineError("Invalid console service ELF")
    try:
        sock = socket.create_connection((host, LOADER_PORT), timeout=3)
    except OSError as exc:
        raise LoaderUnavailable("The existing ELF loader is not available on the console") from exc
    try:
        with sock:
            sock.settimeout(60)
            for start in range(0, len(image), 65536):
                sock.sendall(image[start:start + 65536])
            sock.shutdown(socket.SHUT_WR)
    except OSError as exc:
        raise EngineError("ELF transfer to the existing loader failed") from exc


def _validate_console(console):
    host, port = address(console)
    try:
        ip = ipaddress.IPv4Address(host)
    except ipaddress.AddressValueError as exc:
        raise EngineError("Use the console's local IPv4 address") from exc
    if (not ip.is_private or ip.is_loopback or ip.is_link_local
            or ip.is_multicast or ip.is_unspecified or port != AVA_PORT):
        raise EngineError("Use the console's local IPv4 address and default AVA port")
    return host


async def _download_official_elf(session):
    try:
        async with session.get(
            LATEST_URL, timeout=ClientTimeout(total=10), allow_redirects=False,
            headers={"User-Agent": "HomeAssistant-PS5Connect"},
        ) as response:
            if response.status != 200:
                raise EngineError("Could not read the latest stable console service release")
            asset = release_asset(await response.json())
        async with session.get(
            asset["url"], timeout=ClientTimeout(total=120), allow_redirects=True,
            headers={"User-Agent": "HomeAssistant-PS5Connect"},
        ) as response:
            if response.status != 200 or (response.content_length is not None
                                          and response.content_length != asset["size"]):
                raise EngineError("Downloaded ELF differs from release metadata")
            image = bytearray()
            async for chunk in response.content.iter_chunked(65536):
                image.extend(chunk)
                if len(image) > MAX_ELF_SIZE:
                    raise EngineError("Console service ELF exceeds the size limit")
    except (ClientError, TimeoutError, ValueError) as exc:
        raise EngineError("Could not download the official console service ELF") from exc
    if (len(image) != asset["size"] or not image.startswith(b"\x7fELF")
            or (asset["digest"] and hashlib.sha256(image).hexdigest()
                != asset["digest"].partition(":")[2])):
        raise EngineError("Console service ELF did not pass size and checksum checks")
    return asset, bytes(image)


async def _send_when_loader_ready(host, image):
    loader_deadline = monotonic() + 60
    while True:
        try:
            await asyncio.to_thread(_send_official_elf, host, image)
            return
        except LoaderUnavailable:
            if monotonic() >= loader_deadline:
                raise
            await asyncio.sleep(2)


async def start_ps5upload(session, console):
    host = _validate_console(console)
    listening = await _listening(host, AVA_PORT)
    if listening is True:
        return {"listening": True, "already_running": True}
    if listening is None:
        raise EngineError("The console did not respond; the service was not sent")
    asset, image = await _download_official_elf(session)
    loader_deadline = monotonic() + 60
    while True:
        listening = await _listening(host, AVA_PORT)
        if listening is True:
            return {"listening": True, "already_running": True}
        if listening is None:
            raise EngineError("The console did not respond; the service was not sent")
        try:
            await asyncio.to_thread(_send_official_elf, host, image)
            break
        except LoaderUnavailable:
            if monotonic() >= loader_deadline:
                raise
            await asyncio.sleep(2)
    deadline = monotonic() + 60
    while monotonic() < deadline:
        if await _listening(host, AVA_PORT) is True:
            return {"listening": True, "already_running": False,
                    "version": asset["version"]}
        await asyncio.sleep(1)
    raise EngineError("The ELF was sent but the console service did not become available")


async def update_ps5upload(session, console, current_version):
    """Force-send the latest verified ELF, even while the previous version responds."""
    host = _validate_console(console)
    asset, image = await _download_official_elf(session)
    if newer(current_version, asset["version"]) is not True:
        raise EngineError("No newer console service version is available")
    await _send_when_loader_ready(host, image)
    deadline = monotonic() + 60
    while monotonic() < deadline:
        if await _listening(host, AVA_PORT) is True:
            return {"updated": True, "version": asset["version"]}
        await asyncio.sleep(1)
    raise EngineError("The ELF was sent but the console service did not become available")
