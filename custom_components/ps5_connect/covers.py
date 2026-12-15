"""Fetch only installed application icons. Never replace a user's existing artwork."""

import asyncio
from io import BytesIO
from pathlib import Path
from zlib import crc32
from struct import unpack_from
import re

from .ava_wire import APP_ROOTS, MAX_COVER_CHUNKS, RpcError


def valid_png(data):
    if not data.startswith(b"\x89PNG\r\n\x1a\n") or len(data) < 45:
        return False
    width, height = unpack_from(">II", data, 16)
    if data[12:16] != b"IHDR" or not (0 < width <= 4096 and 0 < height <= 4096):
        return False
    i = 8
    pixels = False
    while i + 12 <= len(data):
        end = i + 8 + unpack_from(">I", data, i)[0]
        if end + 4 > len(data) or crc32(data[i+4:end]) != unpack_from(">I", data, end)[0]:
            return False
        kind = data[i+4:i+8]
        pixels |= kind == b"IDAT"
        i = end + 4
        if kind == b"IEND":
            return pixels and i == len(data)
    return False


def as_png(data):
    if valid_png(data):
        return bytes(data)
    if data.startswith(b"\xff\xd8"):
        from PIL import Image
        try:
            with Image.open(BytesIO(data), formats=["JPEG"]) as image:
                if max(image.size) <= 4096:
                    output = BytesIO()
                    image.convert("RGB").save(output, "PNG")
                    return output.getvalue()
        except (OSError, ValueError, Image.DecompressionBombError):
            pass
    return None


async def fetch_icon(session, tid):
    for root in APP_ROOTS:
        data = bytearray()
        try:
            for _ in range(MAX_COVER_CHUNKS):
                chunk, eof = await session.rpc(38, (root, tid, len(data)))
                data.extend(chunk)
                if eof or not chunk:
                    png = await asyncio.to_thread(as_png, data)
                    if png:
                        return png
                    break
        except RpcError:
            continue
    return None


def missing_icons(folder, ids):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    return [tid for tid in ids if re.fullmatch("[A-Z]{4}[0-9]{5}", tid)
            and not (folder / f"{tid}.png").exists()]


def save_icon(folder, tid, data):
    if not re.fullmatch("[A-Z]{4}[0-9]{5}", tid) or not valid_png(data):
        raise ValueError("Invalid icon")
    try:
        with (Path(folder) / f"{tid}.png").open("xb") as stream:
            stream.write(data)
    except FileExistsError:
        return False
    return True
