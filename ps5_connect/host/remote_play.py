"""Local Remote Play registration through the bundled rp client."""

from __future__ import annotations

import base64
import binascii
import fcntl
import hashlib
import ipaddress
import logging
import os
import re
import secrets
import stat
import subprocess
import threading
import time
from pathlib import Path

import ddp


NAME = re.compile(r"[A-Za-z0-9._-]{1,32}\Z")
KEY = re.compile(r"[0-9a-fA-F]{32}\Z")
PIN = re.compile(r"[0-9]{8}\Z")
PASSCODE = re.compile(r"[0-9]{4}\Z")
YOUTUBE_ICON_PATHS = (
    Path("/homeassistant/www/ps5_connect/PPSA01650-y2jb.png"),
    Path("/homeassistant/www/ps5_connect/PPSA01650.png"),
    Path(__file__).resolve().parent / "assets" / "youtube.png",
)
MAX_ALT_COVER_SIZE = 4 * 1024 * 1024
MATCH_TRACE = re.compile(r"^PS5_CONNECT_MATCH route=(fila|biblioteca) signature=(alt[1-8]|scan|ocr)$")
TRACE_EVENT = re.compile(r"^PS5_CONNECT_TRACE stage=([a-z_]+) reason=([a-z_]+) count=([0-9]{1,6})$")
TRACE_REASONS = {
    "frame_stability": {"stable", "deadline_expired", "fresh_frame_timeout", "session_quit",
                         "stable_pairs_exhausted", "overlay_change_timeout",
                         "roi_changed", "invalid_frame"},
    "name_read": {"ocr_exact", "ocr_mismatch", "deadline_expired", "notice_overlay", "stale_label",
                  "retry_exhausted", "invalid_input"},
    "selection_row": {"confirmed", "confirmed_art", "confirmed_ocr", "confirmed_index", "unconfirmed",
                      "fresh_frame_timeout", "focus_missing", "ocr_mismatch"},
    "selection_library": {"confirmed", "confirmed_art", "confirmed_ocr", "confirmed_index", "unconfirmed",
                           "fresh_frame_timeout", "focus_missing", "ocr_mismatch"},
    "title_search": {"not_found", "unconfirmed_candidate", "home_navigation_failed", "row_capture_failed",
                     "row_unavailable", "library_capture_failed", "candidate_confirmed"},
    "open_row": {"tap_requested", "tap_returned", "launch_unverified"},
    "open_library": {"page_tap_requested", "page_confirmed", "page_not_open", "launch_tap_requested",
                     "launch_tap_returned"},
    "remote_session": {"peer_quit", "local_stop"},
    "rejection_capture": {"invalid_frame", "memory_error", "unavailable", "write_failed", "saved"},
}


def alternate_row_covers(title: str | None, category: str) -> list[str]:
    """Return distinct Y2JB and standard YouTube artwork for the YouTube media tile."""
    if category not in ("app", "media") or not isinstance(title, str) or title.strip().casefold() != "youtube":
        return []
    paths = []
    seen = set()
    for path in YOUTUBE_ICON_PATHS:
        try:
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode) or not 45 <= info.st_size <= MAX_ALT_COVER_SIZE:
                continue
            digest = hashlib.sha256(path.read_bytes()).digest()
        except OSError:
            continue
        if digest in seen:
            continue
        seen.add(digest)
        paths.append(str(path))
    return paths


def youtube_match_trace(report: str, covers: list[str]) -> tuple[str, str] | None:
    """Return the last validated YouTube route and the matched artwork label."""
    match = None
    for line in report.splitlines():
        candidate = MATCH_TRACE.fullmatch(line.strip())
        if candidate:
            match = candidate.groups()
    if match is None:
        return None
    route, signature = match
    if signature.startswith("alt"):
        index = int(signature[3:]) - 1
        if index >= len(covers):
            return None
        artwork = Path(covers[index]).stem
    else:
        artwork = signature
    return route, artwork


def safe_trace_events(report: str) -> list[str]:
    """Keep only finite, structured navigation events; never forward Remote Play's raw output."""
    events = []
    for line in report.splitlines():
        candidate = TRACE_EVENT.fullmatch(line.strip())
        if candidate is None:
            continue
        stage, reason, _count = candidate.groups()
        if reason in TRACE_REASONS.get(stage, ()):
            events.append(line.strip())
    return events[-40:]


def _output_text(report: str | bytes | None) -> str:
    if isinstance(report, bytes):
        return report.decode("utf-8", errors="replace")
    return report if isinstance(report, str) else ""


def session_failure(report: str) -> str:
    """Classify only the last attempt. Never forward the client's raw output."""
    last = report.rsplit("reintento en ", 1)[-1]
    if "no aceptó ese código" in last:
        return "passcode_rejected"
    if "no se ingresó uno válido" in last:
        return "passcode_required"
    if "sigue ocupado" in last:
        return "busy"
    if "no abrió la sesión" in last:
        return "no_session"
    if "0x80108b12" in last.lower():
        return "not_allowed"
    reason = re.search(r"Reported Application Reason: (0x[\da-fA-F]{1,8}|0) ", last)
    if reason:
        logging.getLogger("ps5_connect.host").warning("Remote Play response: %s", reason[1])
        return "request_rejected"
    for message, code in (
        ("Session request connect failed", "connect_failed"),
        ("Failed to send session request", "send_failed"),
        ("Failed to receive session request response", "no_answer"),
        ("Failed to parse session request response", "invalid_response"),
        ("Nonce invalid", "invalid_response"),
        ("no respondió a la solicitud de sesión", "request_failed"),
        ("no conectó", "connect_failed"),
    ):
        if message in last:
            return code
    return "failed"


class RemotePlayError(ValueError):
    """A safe message suitable for the setup screen."""


class RemotePlayActionError(RemotePlayError):
    def __init__(self, message: str, code: str):
        super().__init__(message)
        self.code = code


def private_ipv4(value: str) -> str:
    try:
        ip = ipaddress.IPv4Address(value)
    except (ipaddress.AddressValueError, TypeError) as exc:
        raise RemotePlayError("Choose the console's local IPv4 address") from exc
    if not ip.is_private or ip.is_loopback or ip.is_multicast or ip.is_unspecified:
        raise RemotePlayError("Choose the console's local IPv4 address")
    return str(ip)


def paired_profiles(raw: str) -> list[str]:
    """Return names only; never expose registration keys or passcodes."""
    names = []
    for line in raw.splitlines():
        fields = line.split()
        if (len(fields) >= 4 and NAME.fullmatch(fields[0])
                and KEY.fullmatch(fields[2]) and KEY.fullmatch(fields[3])):
            names.append(fields[0])
    return list(dict.fromkeys(names))


class RemotePlay:
    def __init__(self, data: Path, binary: str = "/usr/local/bin/rp") -> None:
        self.data = Path(data)
        self.binary = binary
        self._lock = threading.Lock()

    @property
    def credentials(self) -> Path:
        return self.data / ".credentials"

    def profiles(self) -> list[str]:
        if self.data.is_symlink() or self.credentials.is_symlink():
            raise RemotePlayError("Remote Play storage is not a regular directory")
        try:
            return paired_profiles(self.credentials.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return []
        except OSError as exc:
            raise RemotePlayError("Cannot read Remote Play pairings") from exc

    def confirm_home(self, console_ip: str, profile: str, language: str = "eng") -> dict:
        return self._control(console_ip, profile, "gohome", None, language)

    def verify_session(self, console_ip: str, profile: str, language: str = "eng",
                       passcode: str | None = None) -> dict:
        """Authenticate a saved pairing without pressing a console button."""
        if passcode is not None and (not isinstance(passcode, str) or not PASSCODE.fullmatch(passcode)):
            raise RemotePlayError("Invalid profile access code")
        if self._control(console_ip, profile, "200ms", None, language,
                         passcode=passcode).get("confirmed") is not True:
            raise RemotePlayError("Remote Play session was not confirmed")
        return {"verified": True, "profile": profile}

    def open_title(self, console_ip: str, profile: str, title: str,
                   language: str = "eng", *, category: str = "game",
                   index: int | None = None) -> dict:
        if not isinstance(title, str) or not 1 <= len(title.strip()) <= 120:
            raise RemotePlayError("Choose a saved title")
        if category not in ("game", "media", "app") or (index is not None and
                (type(index) is not int or not 1 <= index <= 2000)):
            raise RemotePlayError("Invalid scanned title position")
        return self._control(console_ip, profile, "open", title.strip(), language,
                             category=category, index=index)

    def _control(self, console_ip: str, profile: str, action: str,
                 title: str | None, language: str, *, category: str = "game",
                 index: int | None = None, passcode: str | None = None) -> dict:
        console_ip = private_ipv4(console_ip)
        if not isinstance(profile, str) or not NAME.fullmatch(profile) or profile not in self.profiles():
            raise RemotePlayError("Selected Remote Play profile is not paired")
        if language not in ("eng", "spa", "deu", "fra", "ita", "nld"):
            raise RemotePlayError("Unsupported Remote Play OCR language")
        covers = self.data / "covers" / profile
        if self.data.is_symlink() or covers.is_symlink():
            raise RemotePlayError("Remote Play storage is not regular")
        args = [self.binary, "-v", "--host", console_ip, profile, action]
        if action == "open":
            args.extend((category, title))
            if index is not None:
                args.append(f"@{index}")
        env = {"HOME": str(self.data), "RP_COVERS": str(covers),
               "RP_OCR_LANG": language, "LANG": "C.UTF-8",
               "PATH": os.environ.get("PATH", "/usr/bin:/bin")}
        if action == "open":
            rejection_capture = self.data / "last-visual-rejection.png"
            try:
                existing_capture = rejection_capture.lstat()
            except FileNotFoundError:
                capture_path_safe = True
            except OSError:
                capture_path_safe = False
            else:
                capture_path_safe = (stat.S_ISREG(existing_capture.st_mode) and
                                     getattr(existing_capture, "st_nlink", 1) == 1)
            if capture_path_safe:
                env["RP_REJECTION_CAPTURE_PATH"] = str(rejection_capture)
            else:
                logging.getLogger("ps5_connect.host").warning(
                    "Visual rejection capture disabled: unsafe destination"
                )
        alternates: list[str] = []
        if action == "open":
            alternates = alternate_row_covers(title, category)
            if alternates:
                # Newlines separate paths; app artwork paths cannot contain newlines.
                alternate_paths = "\n".join(alternates)
                env["RP_ROW_ALT_COVER"] = alternate_paths
                env["RP_LIBRARY_ALT_COVER"] = alternate_paths
        # Only an explicit edit overrides the stored code. Never put it in argv or env.
        if passcode is not None:
            env["RP_LOGIN_STDIN"] = "1"
        with (self.data / "rp.lock").open("a") as lock_file:
            try:
                fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise RemotePlayActionError("Another Remote Play action is running", "busy") from exc
            try:
                result = subprocess.run(args, **({"input": passcode + "\n"} if passcode is not None
                                                 else {"stdin": subprocess.DEVNULL}),
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                        text=True, encoding="utf-8", errors="replace",
                                        env=env, timeout=240 if action == "open" else 90, check=False)
            except subprocess.TimeoutExpired as exc:
                if action == "open":
                    logger = logging.getLogger("ps5_connect.host")
                    for event in safe_trace_events(_output_text(exc.stderr)):
                        logger.info("Remote Play trace %s", event)
                    logger.warning("Remote Play action timed out; rejection capture was not confirmed")
                raise RemotePlayActionError("Remote Play did not finish", "failed") from exc
            except OSError as exc:
                raise RemotePlayActionError("Remote Play did not finish", "failed") from exc
        if action == "open":
            for event in safe_trace_events(result.stderr or ""):
                logging.getLogger("ps5_connect.host").info("Remote Play trace %s", event)
        if action == "open" and category in ("app", "media") and title and title.casefold() == "youtube":
            trace = youtube_match_trace(result.stderr or "", alternates)
            if trace:
                route, artwork = trace
                logging.getLogger("ps5_connect.host").info(
                    "YouTube visual match route=%s artwork=%s", route, artwork
                )
        if result.returncode:
            code = session_failure(result.stderr or "")
            raise RemotePlayActionError("Remote Play could not confirm the selected screen", code)
        return {"confirmed": True, "action": action}

    def _wake_credential(self, profile: str) -> int:
        """Read the selected profile's registration key without returning it to the API."""
        if not isinstance(profile, str) or not NAME.fullmatch(profile):
            raise RemotePlayError("Invalid Remote Play profile name")
        if self.data.is_symlink() or self.credentials.is_symlink():
            raise RemotePlayError("Remote Play storage is not a regular directory")
        try:
            info = self.credentials.stat()
            if not stat.S_ISREG(info.st_mode) or info.st_size > 65536:
                raise RemotePlayError("Remote Play credentials are not a regular file")
            lines = self.credentials.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError) as exc:
            raise RemotePlayError("Cannot read Remote Play pairings") from exc
        matches = [fields for line in lines if (fields := line.split()) and
                   len(fields) >= 4 and fields[0] == profile and
                   KEY.fullmatch(fields[2]) and KEY.fullmatch(fields[3])]
        if len(matches) != 1:
            raise RemotePlayError("Selected Remote Play profile is not paired")
        try:
            raw = bytes.fromhex(matches[0][2]).rstrip(b"\0").decode("ascii")
            if not re.fullmatch(r"[0-9a-fA-F]{1,32}", raw):
                raise ValueError("Invalid key")
            return int(raw, 16)
        except (ValueError, UnicodeDecodeError) as exc:
            raise RemotePlayError("Remote Play wake credential is invalid") from exc

    def wake_from_rest(self, console_ip: str, profile: str) -> dict:
        """Wake only a console that reports rest mode; verify that it becomes on."""
        console_ip = private_ipv4(console_ip)
        credential = self._wake_credential(profile)
        current = ddp.state(console_ip)
        if current == "on":
            return {"on": True, "source": "already_on"}
        if current != "rest":
            raise RemotePlayError("Console did not report rest mode; full shutdown needs Bluetooth")
        ddp.wake(console_ip, credential)
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            time.sleep(2)
            if ddp.state(console_ip, tries=1) == "on":
                return {"on": True, "source": "remote_play_wake"}
        raise RemotePlayError("Console did not turn on after Remote Play wake")

    def pair(self, console_ip: str, profile: str, account_id_b64: str,
             pin: str, passcode: str = "") -> dict:
        """Register one new profile; existing pairings require an explicit reset."""
        console_ip = private_ipv4(console_ip)
        if not isinstance(profile, str) or not NAME.fullmatch(profile):
            raise RemotePlayError("Invalid Remote Play profile name")
        if not isinstance(account_id_b64, str):
            raise RemotePlayError("Invalid account ID")
        try:
            account_id = base64.b64decode(account_id_b64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise RemotePlayError("Invalid account ID") from exc
        if len(account_id) != 8:
            raise RemotePlayError("Invalid account ID")
        if not isinstance(pin, str) or not PIN.fullmatch(pin):
            raise RemotePlayError("Enter the eight-digit Remote Play PIN")
        if not isinstance(passcode, str) or (passcode and not PASSCODE.fullmatch(passcode)):
            raise RemotePlayError("The profile code needs four digits")
        if not self._lock.acquire(blocking=False):
            raise RemotePlayError("Another Remote Play action is running")
        try:
            if self.data.is_symlink() or self.credentials.is_symlink():
                raise RemotePlayError("Remote Play storage is not a regular directory")
            self.data.mkdir(mode=0o700, parents=True, exist_ok=True)
            with (self.data / "rp.lock").open("a") as lock_file:
                try:
                    fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError as exc:
                    raise RemotePlayError("Another Remote Play action is running") from exc
                if profile in self.profiles():
                    raise RemotePlayError("This profile is already paired; remove it before pairing again")
                payload = f"{profile}\n{account_id_b64}\n{pin}\n{passcode}\n"
                try:
                    result = subprocess.run(
                        [self.binary, "--host", console_ip, "add"], input=payload,
                        text=True, capture_output=True, timeout=120, check=False,
                        env={"HOME": str(self.data), "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                             "LANG": "C.UTF-8"},
                    )
                except (OSError, subprocess.TimeoutExpired) as exc:
                    raise RemotePlayError("Remote Play did not complete; check the console") from exc
                if result.returncode or profile not in self.profiles():
                    raise RemotePlayError("Remote Play pairing was not verified; check the console")
                return {"paired": True, "profile": profile}
        finally:
            self._lock.release()

    def remove(self, profile: str) -> dict:
        """Back up the credential file, then remove one explicitly named profile."""
        if not isinstance(profile, str) or not NAME.fullmatch(profile):
            raise RemotePlayError("Invalid Remote Play profile name")
        if not self._lock.acquire(blocking=False):
            raise RemotePlayError("Another Remote Play action is running")
        try:
            if self.data.is_symlink() or self.credentials.is_symlink():
                raise RemotePlayError("Remote Play storage is not a regular directory")
            with (self.data / "rp.lock").open("a") as lock_file:
                try:
                    fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError as exc:
                    raise RemotePlayError("Another Remote Play action is running") from exc
                try:
                    info = self.credentials.stat()
                    if not stat.S_ISREG(info.st_mode) or info.st_size > 65536:
                        raise RemotePlayError("Remote Play credentials are not a regular file")
                    original = self.credentials.read_bytes()
                except FileNotFoundError as exc:
                    raise RemotePlayError("Remote Play profile is not paired") from exc
                try:
                    names = paired_profiles(original.decode("utf-8"))
                except UnicodeDecodeError as exc:
                    raise RemotePlayError("Remote Play credentials cannot be read") from exc
                if profile not in names:
                    raise RemotePlayError("Remote Play profile is not paired")
                kept = b"".join(line for line in original.splitlines(keepends=True)
                                if line.split(maxsplit=1)[:1] != [profile.encode("ascii")])
                backup_id = self._replace_with_backup(original, kept)
                return {"removed": True, "profile": profile, "backup_id": backup_id}
        finally:
            self._lock.release()

    def _replace_with_backup(self, original: bytes, replacement: bytes) -> str:
        """Persist and read back a private backup before replacing credentials."""
        backup_dir = self.data / "backups"
        if backup_dir.is_symlink():
            raise RemotePlayError("Remote Play backup storage is not a directory")
        backup_dir.mkdir(mode=0o700, exist_ok=True)
        os.chmod(backup_dir, 0o700)
        backup_id = "credentials-" + secrets.token_hex(8)
        backup = backup_dir / backup_id
        with os.fdopen(os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                              0o600), "wb") as output:
            output.write(original)
            output.flush()
            os.fsync(output.fileno())
        if backup.read_bytes() != original:
            raise RemotePlayError("Remote Play backup could not be verified")
        directory = os.open(backup_dir, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
        temporary = self.data / (".credentials." + secrets.token_hex(8) + ".tmp")
        try:
            with os.fdopen(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                                  0o600), "wb") as output:
                output.write(replacement)
                output.flush()
                os.fsync(output.fileno())
            os.replace(temporary, self.credentials)
            directory = os.open(self.data, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            temporary.unlink(missing_ok=True)
        if self.credentials.read_bytes() != replacement:
            raise RemotePlayError("Remote Play credential change could not be verified")
        return backup_id

    def clear_all(self) -> dict:
        """Reset local Remote Play state after a verified private backup."""
        if not self._lock.acquire(blocking=False):
            raise RemotePlayError("Another Remote Play action is running")
        try:
            if self.data.is_symlink() or self.credentials.is_symlink():
                raise RemotePlayError("Remote Play storage is not a regular directory")
            if not self.data.exists():
                return {"reset": True, "profiles_removed": 0, "backup_id": None}
            with (self.data / "rp.lock").open("a") as lock_file:
                try:
                    fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError as exc:
                    raise RemotePlayError("Another Remote Play action is running") from exc
                try:
                    info = self.credentials.stat()
                    if not stat.S_ISREG(info.st_mode) or info.st_size > 65536:
                        raise RemotePlayError("Remote Play credentials are not a regular file")
                    original = self.credentials.read_bytes()
                except FileNotFoundError:
                    return {"reset": True, "profiles_removed": 0, "backup_id": None}
                if not original:
                    return {"reset": True, "profiles_removed": 0, "backup_id": None}
                try:
                    count = len(paired_profiles(original.decode("utf-8")))
                except UnicodeDecodeError as exc:
                    raise RemotePlayError("Remote Play credentials cannot be read") from exc
                backup_id = self._replace_with_backup(original, b"")
                return {"reset": True, "profiles_removed": count,
                        "backup_id": backup_id}
        finally:
            self._lock.release()

    def restore(self, backup_id: str) -> dict:
        """Restore a private credential backup after backing up any newer state."""
        if not isinstance(backup_id, str) or not re.fullmatch(r"credentials-[0-9a-f]{16}", backup_id):
            raise RemotePlayError("Invalid Remote Play backup ID")
        if not self._lock.acquire(blocking=False):
            raise RemotePlayError("Another Remote Play action is running")
        try:
            backup_dir = self.data / "backups"
            backup = backup_dir / backup_id
            if self.data.is_symlink() or self.credentials.is_symlink() or backup_dir.is_symlink() or backup.is_symlink():
                raise RemotePlayError("Remote Play storage is not a regular directory")
            with (self.data / "rp.lock").open("a") as lock_file:
                try:
                    fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError as exc:
                    raise RemotePlayError("Another Remote Play action is running") from exc
                try:
                    info = backup.stat()
                    if not stat.S_ISREG(info.st_mode) or info.st_size > 65536:
                        raise RemotePlayError("Invalid Remote Play backup")
                    restored = backup.read_bytes()
                except FileNotFoundError as exc:
                    raise RemotePlayError("Remote Play backup was not found") from exc
                try:
                    paired_profiles(restored.decode("utf-8"))
                except UnicodeDecodeError as exc:
                    raise RemotePlayError("Invalid Remote Play backup") from exc
                current = self.credentials.read_bytes() if self.credentials.exists() else b""
                if current == restored:
                    return {"restored": True, "backup_id": backup_id,
                            "previous_backup_id": None}
                previous_backup_id = self._replace_with_backup(current, restored)
                return {"restored": True, "backup_id": backup_id,
                        "previous_backup_id": previous_backup_id}
        finally:
            self._lock.release()
