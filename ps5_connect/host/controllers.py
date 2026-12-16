"""Read-only inventory of private controller identities in the app data directory."""

from __future__ import annotations

import json
import hashlib
import os
import re
import secrets
import shutil
import stat
import threading
from pathlib import Path


NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,31}\Z")
TYPES = {"dualsense", "dualshock4"}
_lock = threading.Lock()


def _backup_name(backup_id: str) -> str:
    if not isinstance(backup_id, str) or not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9._-]{0,31}-[0-9a-f]{16}", backup_id):
        raise ControllerProfilesError("Invalid controller backup ID")
    return backup_id.rsplit("-", 1)[0]


class ControllerProfilesError(ValueError):
    """Controller profile storage is not safe to inspect."""


def prepare_usb_controller(root: Path, *, console_ip: str | None = None,
                           has_jailbreak: bool = False,
                           allow_temporary_cleanup: bool = False) -> dict:
    """Read a DS4 over USB, then fetch its PS5 Bluetooth record when possible."""
    from ps5ctl.bt import ds4_usb
    from ps5ctl.bt.records import check_identity, save_identity

    root = Path(root)
    if root.name != "controllers" or root.is_symlink():
        raise ControllerProfilesError("Invalid controller storage")
    if type(has_jailbreak) is not bool or type(allow_temporary_cleanup) is not bool:
        raise ControllerProfilesError("Invalid controller setup options")
    with _lock:
        try:
            info, features = ds4_usb.read()
        except (ValueError, OSError) as exc:
            raise ControllerProfilesError("usb_read_failed") from exc
        if not info.get("paired_host"):
            raise ControllerProfilesError("usb_not_paired")
        profile = None
        for row in list_controller_profiles(root):
            if row["type"] != "dualshock4" or row["format"] != "ps5ctl":
                continue
            folder = root / row["name"]
            try:
                if any(file.is_symlink() for file in folder.iterdir()):
                    continue
                existing, _ = check_identity(folder, need_record=False)
            except (OSError, ValueError, KeyError, TypeError):
                continue
            if (existing.get("address") == info["address"]
                    and existing.get("paired_host") == info["paired_host"]):
                profile = row
                break
        if profile is None:
            # The lab importer may still need its original name later.
            name = "ds4-usb"
            suffix = 1
            while (root / name).exists() or (root / name).is_symlink():
                suffix += 1
                name = f"ds4-usb-{suffix}"
            save_identity(root.parent, name, info, features, replace=False)
            check_identity(root / name, need_record=False)
            profile = {"name": name, "type": "dualshock4", "format": "ps5ctl",
                       "has_record": False}

        if not has_jailbreak or profile["has_record"]:
            return {"prepared": True, "profile": profile}
        if not isinstance(console_ip, str) or not console_ip:
            raise ControllerProfilesError("console_ip_required")

        from ps5ctl import loader
        from ps5ctl.bt import keyread
        try:
            loader.ensure(console_ip, 9021,
                          allow_temporary_cleanup=allow_temporary_cleanup, on_event=None)
            keyread.refresh(root.parent, profile["name"], console_ip, 9021, 9055)
        except loader.LoaderError as exc:
            code = ("loader_manager_confirmation_required"
                    if "needs approval" in str(exc) else "loader_unavailable")
            raise ControllerProfilesError(code) from exc
        except keyread.KeyReadError as exc:
            code = "console_pairing_missing" if "no pairing" in str(exc) else "bluetooth_key_read_failed"
            raise ControllerProfilesError(code) from exc
        except (OSError, ValueError) as exc:
            raise ControllerProfilesError("bluetooth_key_read_failed") from exc

        verified = next((row for row in list_controller_profiles(root)
                         if row["name"] == profile["name"] and row["has_record"]), None)
        if verified is None:
            raise ControllerProfilesError("bluetooth_key_read_failed")
        return {"prepared": True, "profile": verified}


def list_controller_profiles(root: Path) -> list[dict]:
    """Return only display metadata; never include addresses, keys or HID reports."""
    root = Path(root)
    if root.is_symlink():
        raise ControllerProfilesError("Controller profile storage is not a regular directory")
    if not root.exists():
        return []
    if not root.is_dir():
        raise ControllerProfilesError("Controller profile storage is not a regular directory")
    try:
        folders = sorted(root.iterdir())
    except OSError as exc:
        raise ControllerProfilesError("Controller profile storage is unavailable") from exc
    rows = []
    for folder in folders:
        if not NAME.fullmatch(folder.name) or folder.is_symlink() or not folder.is_dir():
            continue
        info = None
        profile_format = None
        for metadata, candidate_format in (("controller.json", "ps5ctl"),
                                           ("profile.json", "bridge")):
            info_file = folder / metadata
            if info_file.is_symlink():
                continue
            try:
                info_stat = info_file.stat()
                if not stat.S_ISREG(info_stat.st_mode) or info_stat.st_size > 4096:
                    continue
                info = json.loads(info_file.read_text(encoding="utf-8"))
                profile_format = candidate_format
                break
            except (OSError, UnicodeDecodeError, ValueError):
                continue
        if not isinstance(info, dict) or not isinstance(info.get("type"), str) or info["type"] not in TYPES:
            continue
        record = folder / ("record.bin" if profile_format == "ps5ctl" else "bt-controller.bin")
        try:
            record_stat = record.stat()
            ready = (not record.is_symlink() and stat.S_ISREG(record_stat.st_mode)
                     and record_stat.st_size == 1000)
        except OSError:
            ready = False
        rows.append({"name": folder.name, "type": info["type"],
                     "format": profile_format, "has_record": ready})
    return rows


def _manifest(folder: Path) -> dict[str, str]:
    """Check a small, flat private profile and fingerprint every file."""
    if folder.is_symlink() or not folder.is_dir():
        raise ControllerProfilesError("Invalid controller profile directory")
    try:
        children = list(folder.iterdir())
        if not children or len(children) > 32:
            raise ControllerProfilesError("Invalid controller profile contents")
        manifest = {}
        total = 0
        for child in children:
            if child.is_symlink() or not child.is_file():
                raise ControllerProfilesError("Invalid controller profile contents")
            descriptor = os.open(child, os.O_RDONLY | os.O_NOFOLLOW)
            try:
                info = os.fstat(descriptor)
                if not stat.S_ISREG(info.st_mode) or info.st_size > 1024 * 1024:
                    raise ControllerProfilesError("Invalid controller profile file")
                total += info.st_size
                if total > 2 * 1024 * 1024:
                    raise ControllerProfilesError("Controller profile is too large")
                with os.fdopen(descriptor, "rb", closefd=False) as stream:
                    digest = hashlib.sha256(stream.read()).hexdigest()
                manifest[child.name] = digest
            finally:
                os.close(descriptor)
        if not ("controller.json" in manifest or "profile.json" in manifest):
            raise ControllerProfilesError("Controller profile metadata is missing")
        return manifest
    except OSError as exc:
        raise ControllerProfilesError("Controller profile is unavailable") from exc


def _sync_directory(folder: Path) -> None:
    descriptor = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def archive_controller_profile(root: Path, name: str) -> dict:
    """Remove a profile from the active inventory by archiving it intact."""
    if not isinstance(name, str) or not NAME.fullmatch(name):
        raise ControllerProfilesError("Invalid controller profile name")
    root = Path(root)
    with _lock:
        if root.is_symlink() or not root.is_dir():
            raise ControllerProfilesError("Controller profile storage is unavailable")
        source = root / name
        if not any(row["name"] == name for row in list_controller_profiles(root)):
            raise ControllerProfilesError("Controller profile was not found")
        before = _manifest(source)
        backups = root.parent / "controller_backups"
        if backups.is_symlink():
            raise ControllerProfilesError("Controller backup storage is invalid")
        backups.mkdir(mode=0o700, exist_ok=True)
        if not backups.is_dir():
            raise ControllerProfilesError("Controller backup storage is invalid")
        os.chmod(backups, 0o700)
        backup_id = name + "-" + secrets.token_hex(8)
        archive = backups / backup_id
        if archive.exists() or archive.is_symlink():
            raise ControllerProfilesError("Controller backup already exists")
        try:
            os.rename(source, archive)
            try:
                _sync_directory(root)
                _sync_directory(backups)
                if _manifest(archive) != before:
                    raise ControllerProfilesError("Controller backup verification failed")
            except Exception:
                os.rename(archive, source)
                _sync_directory(backups)
                _sync_directory(root)
                raise
        except OSError as exc:
            raise ControllerProfilesError("Controller backup could not be completed") from exc
        return {"removed": True, "name": name, "backup_id": backup_id}


def restore_controller_profile(root: Path, backup_id: str) -> dict:
    """Publish a verified copy while retaining the private archive."""
    name = _backup_name(backup_id)
    root = Path(root)
    with _lock:
        backups = root.parent / "controller_backups"
        archive = backups / backup_id
        source = root / name
        if (root.is_symlink() or not root.is_dir() or backups.is_symlink()
                or not backups.is_dir() or archive.is_symlink() or not archive.is_dir()):
            raise ControllerProfilesError("Controller backup was not found")
        if source.exists() or source.is_symlink():
            raise ControllerProfilesError("An active controller already has this name")
        before = _manifest(archive)
        stage = root / (".restore-" + secrets.token_hex(8))
        published = False
        try:
            shutil.copytree(archive, stage, symlinks=True)
            if _manifest(stage) != before:
                raise ControllerProfilesError("Controller restore verification failed")
            os.rename(stage, source)
            published = True
            _sync_directory(root)
            if _manifest(source) != before:
                raise ControllerProfilesError("Controller restore verification failed")
        except Exception:
            if published:
                os.rename(source, stage)
                _sync_directory(root)
            raise
        finally:
            if stage.exists():
                shutil.rmtree(stage)
        return {"restored": True, "name": name, "backup_id": backup_id}


def check_controller_backups(root: Path, backup_ids: list[str]) -> list[str]:
    """Preflight a setup restore without publishing identities."""
    if (not isinstance(backup_ids, list) or len(backup_ids) > 32
            or any(not isinstance(value, str) for value in backup_ids)
            or len(backup_ids) != len(set(backup_ids))):
        raise ControllerProfilesError("Invalid controller backup list")
    names = [_backup_name(value) for value in backup_ids]
    if len(names) != len(set(names)):
        raise ControllerProfilesError("Controller backups contain duplicate names")
    if not names:
        return []
    root = Path(root)
    backups = root.parent / "controller_backups"
    with _lock:
        if (root.is_symlink() or not root.is_dir() or backups.is_symlink()
                or not backups.is_dir()):
            raise ControllerProfilesError("Controller backup storage is unavailable")
        for name, backup_id in zip(names, backup_ids):
            archive = backups / backup_id
            source = root / name
            if source.exists() or source.is_symlink():
                raise ControllerProfilesError("An active controller already has this name")
            _manifest(archive)
    return names
