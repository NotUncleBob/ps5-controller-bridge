"""Read-only status of the latest stable PS5Upload release."""

import asyncio
import re
from time import monotonic

from aiohttp import ClientError, ClientTimeout

LATEST_URL = "https://api.github.com/repos/phantomptr/ps5upload/releases/latest"
RELEASES_URL = "https://github.com/phantomptr/ps5upload/releases"


def version(value):
    match = re.fullmatch(
        r"[vV]?(\d{1,8}\.\d{1,8}\.\d{1,8})(?:\+[\w.-]+)?",
        str(value).strip(),
    )
    return match[1] if match else None


def newer(installed, latest):
    current, target = version(installed), version(latest)
    if current is None or target is None:
        return None
    return tuple(map(int, current.split("."))) < tuple(map(int, target.split(".")))


class ReleaseStatus:
    def __init__(self):
        self.latest = None
        self.next_check = 0
        self.lock = asyncio.Lock()

    async def refresh(self, session):
        async with self.lock:
            if monotonic() < self.next_check:
                return False
            self.next_check = monotonic() + 900
            try:
                async with session.get(
                    LATEST_URL, timeout=ClientTimeout(total=10),
                    allow_redirects=False,
                    headers={"User-Agent": "HomeAssistant-PS5Connect"},
                ) as response:
                    if response.status != 200:
                        return False
                    data = await response.json()
            except (ClientError, TimeoutError, ValueError):
                return False
            if not isinstance(data, dict) or data.get("draft") or data.get("prerelease"):
                return False
            latest = version(data.get("tag_name"))
            if latest is None:
                return False
            changed = latest != self.latest
            self.latest = latest
            self.next_check = monotonic() + 21600
            return changed
