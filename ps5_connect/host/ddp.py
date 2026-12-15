"""PS5 discovery and credentialed rest-mode wake over DDP.

The status and discovery routines are adapted from
rp-ps5-homeassistant/rp_ps5/backend/ps5ctl/console.py at 4b38b6e.
The wake packet is accepted only through a locally paired Remote Play profile.
"""

from __future__ import annotations

import socket
import time

DDP_PORT = 9302
DDP_VERSION = "00030010"
SEARCH = (
    f"SRCH * HTTP/1.1\ndevice-discovery-protocol-version:{DDP_VERSION}\n"
).encode("ascii")


def parse_response(data: bytes) -> tuple[int | None, dict[str, str]]:
    lines = data.decode("utf-8", "replace").splitlines()
    try:
        code = int(lines[0].split()[1]) if lines and lines[0].startswith("HTTP/") else None
    except (IndexError, ValueError):
        code = None
    fields = dict(line.split(":", 1) for line in lines[1:] if ":" in line)
    return code, fields


def query(ip: str, timeout: float = 1.5) -> tuple[int | None, dict[str, str]]:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as channel:
        channel.settimeout(timeout)
        try:
            channel.sendto(SEARCH, (ip, DDP_PORT))
            data, peer = channel.recvfrom(4096)
            if peer[0] != ip:
                return None, {}
        except OSError:
            return None, {}
    return parse_response(data)


def state(ip: str, tries: int = 2) -> str:
    """Return on, rest, or unknown when DDP has no conclusive response."""
    for _ in range(tries):
        code, _ = query(ip)
        if code == 200:
            return "on"
        if code == 620:
            return "rest"
    return "unknown"


def wake(ip: str, credential: int) -> None:
    """Send one Remote Play wake packet; the caller must verify the resulting state."""
    if not isinstance(credential, int) or credential < 0:
        raise ValueError("Invalid Remote Play wake credential")
    packet = (
        "WAKEUP * HTTP/1.1\nclient-type:vr\nauth-type:R\nmodel:w\napp-type:r\n"
        f"user-credential:{credential}\n"
        f"device-discovery-protocol-version:{DDP_VERSION}\n"
    ).encode("ascii")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as channel:
        channel.sendto(packet, (ip, DDP_PORT))


def discover(wait: float = 2.0) -> list[dict[str, str]]:
    seen: dict[str, dict[str, str]] = {}
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as channel:
        channel.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        channel.settimeout(0.3)
        try:
            channel.sendto(SEARCH, ("255.255.255.255", DDP_PORT))
        except OSError:
            return []
        deadline = time.monotonic() + wait
        while time.monotonic() < deadline:
            try:
                packet, peer = channel.recvfrom(4096)
            except OSError:
                continue
            code, fields = parse_response(packet)
            if code not in (200, 620):
                continue
            seen[peer[0]] = {
                "ip": peer[0],
                "name": fields.get("host-name", ""),
                "type": fields.get("host-type", ""),
                "state": "on" if code == 200 else "rest",
            }
    return list(seen.values())
