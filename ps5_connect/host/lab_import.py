"""Read-only import of an earlier ps5-bt-lab controller identity."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

from ps5ctl.bt.models import DUALSHOCK4, FEATURE_SIZES, PRODUCT_IDS, controller_type, ds4_features, validate_feature
from ps5ctl.bt.records import (check_identity, controller_dir, install_record,
                               save_identity, validate_mac, validate_name,
                               validate_record)


LAB_ROOT = Path("/homeassistant/ps5-bt-lab/mandos")


def _read_regular(path: Path, maximum: int) -> bytes:
    if path.is_symlink():
        raise ValueError("An old controller file is a link")
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= maximum:
            raise ValueError("An old controller file has an invalid size")
        with os.fdopen(descriptor, "rb", closefd=False) as stream:
            data = stream.read(maximum + 1)
        if len(data) != info.st_size:
            raise ValueError("An old controller file changed while reading")
        return data
    finally:
        os.close(descriptor)


def _source(root: Path, name: str) -> tuple[dict, dict[int, bytes], bytes]:
    validate_name(name)
    if root.is_symlink() or not root.is_dir():
        raise ValueError("The old controller folder is unavailable")
    folder = root / name
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError("The old controller identity is unavailable")
    old = json.loads(_read_regular(folder / "mando.json", 4096))
    if not isinstance(old, dict):
        raise ValueError("The old controller metadata is invalid")
    kind = controller_type(old)
    address = validate_mac(old["address"])
    product_id = old.get("product_id", 0x05c4 if kind == DUALSHOCK4 else 0x0ce6)
    if type(product_id) is not int or product_id not in PRODUCT_IDS[kind]:
        raise ValueError("The old controller model is unsupported")
    features = {}
    for report, size in FEATURE_SIZES[kind].items():
        pdu = _read_regular(folder / f"feature-{report:02x}.bin", size)
        validate_feature(report, pdu, kind)
        features[report] = pdu
    if kind == DUALSHOCK4:
        reported, host, _ = ds4_features({rid: features[rid] for rid in
                                          (2, 0xa3, 0x12, 0x81)})
        if reported != address or not host:
            raise ValueError("The old controller has no matching console pairing")
    else:
        host = validate_mac(old.get("paired_host"))
    record = _read_regular(folder / "bt-controller.bin", 1000)
    validate_record(record, address)
    info = {"address": address, "type": kind, "name": old.get("name", "Wireless Controller"),
            "product_id": product_id, "source": "ps5-bt-lab", "paired_host": host}
    return info, features, record


def available(root: Path = LAB_ROOT) -> list[dict]:
    if root.is_symlink() or not root.is_dir():
        return []
    result = []
    try:
        folders = sorted(root.iterdir())
    except OSError:
        return []
    for folder in folders:
        try:
            info, _, _ = _source(root, folder.name)
        except (OSError, ValueError, KeyError, TypeError, UnicodeDecodeError):
            continue
        result.append({"name": folder.name, "type": info["type"]})
    return result


def import_profile(data: Path, name: str, root: Path = LAB_ROOT) -> dict:
    info, features, record = _source(root, name)
    if data.is_symlink() or (data / "controllers").is_symlink():
        raise ValueError("Controller destination is not a regular directory")
    destination = controller_dir(data, name)
    if destination.exists() or destination.is_symlink():
        raise ValueError("An identity with that name already exists")
    save_identity(data, name, info, features, replace=False)
    install_record(destination, record)
    verified, _ = check_identity(destination)
    if verified["address"] != info["address"] or verified.get("paired_host") != info["paired_host"]:
        raise ValueError("The imported controller could not be verified")
    return {"imported": True, "name": name, "type": info["type"]}
