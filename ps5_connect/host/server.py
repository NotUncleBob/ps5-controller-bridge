"""Local host service for console discovery and Remote Play registration."""

from __future__ import annotations

import base64
import hashlib
import html
import ipaddress
import json
import logging
import os
import stat
import struct
import threading
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import ddp
from library_scan import SlowLibrary
from lab_import import available as available_lab_profiles, import_profile as import_lab_profile
from bluetooth_power import BluetoothPower, BluetoothPowerError
from bluetooth_live import BluetoothLive, BluetoothLiveError
from controllers import (ControllerProfilesError, archive_controller_profile, check_controller_backups,
                         list_controller_profiles, prepare_usb_controller, restore_controller_profile)
from remote_play import RemotePlay, RemotePlayActionError, RemotePlayError

VERSION = "0.3.40"
NAVIGATION = Path(__file__).with_name("navigation.js").read_text(encoding="utf-8")
NAVIGATION_HASH = base64.b64encode(hashlib.sha256(NAVIGATION.encode()).digest()).decode()
OPTIONS = Path(os.environ.get("PS5_CONNECT_OPTIONS", "/data/options.json"))
RP_DATA = Path(os.environ.get("PS5_CONNECT_RP_DATA", "/data/remote_play"))
CONTROLLER_DATA = Path(os.environ.get("PS5_CONNECT_CONTROLLER_DATA", "/data/controllers"))
RP_BINARY = os.environ.get("PS5_CONNECT_RP_BINARY", "/usr/local/bin/rp")
MAX_REJECTION_CAPTURE_SIZE = 16 * 1024 * 1024
MAX_REJECTION_DECODED_SIZE = 64 * 1024 * 1024
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
SLOW_LIBRARY = SlowLibrary(RP_DATA, RP_BINARY)
BLUETOOTH_POWER = BluetoothPower(CONTROLLER_DATA.parent)
BLUETOOTH_LIVE = BluetoothLive(BLUETOOTH_POWER)


def _valid_png(data: bytes) -> bool:
    if not data.startswith(PNG_SIGNATURE):
        return False
    offset = len(PNG_SIGNATURE)
    saw_header = saw_data = False
    width = height = 0
    image_data = bytearray()
    while offset + 12 <= len(data):
        length = struct.unpack_from(">I", data, offset)[0]
        end = offset + 12 + length
        if end > len(data):
            return False
        kind = data[offset + 4:offset + 8]
        chunk = data[offset + 8:offset + 8 + length]
        expected_crc = struct.unpack_from(">I", data, offset + 8 + length)[0]
        if zlib.crc32(kind + chunk) & 0xFFFFFFFF != expected_crc:
            return False
        if not saw_header:
            if kind != b"IHDR" or length != 13:
                return False
            width, height = struct.unpack_from(">II", chunk)
            if not width or not height or width > 8192 or height > 8192:
                return False
            if chunk[8:] != b"\x08\x02\x00\x00\x00":  # RGB24, no interlace, as written by rp's encoder.
                return False
            saw_header = True
        elif kind == b"IHDR":
            return False
        if kind == b"IDAT":
            saw_data = True
            image_data.extend(chunk)
        if kind == b"IEND":
            if length != 0 or not saw_data or end != len(data):
                return False
            expected = (width * 3 + 1) * height
            if expected > MAX_REJECTION_DECODED_SIZE:
                return False
            try:
                decoder = zlib.decompressobj()
                pixels = decoder.decompress(bytes(image_data), expected + 1)
                if len(pixels) > expected or decoder.unconsumed_tail:
                    return False
                pixels += decoder.flush(expected + 1 - len(pixels))
            except zlib.error:
                return False
            if len(pixels) != expected or not decoder.eof or decoder.unused_data or decoder.unconsumed_tail:
                return False
            stride = width * 3 + 1
            return all(pixels[y * stride] <= 4 for y in range(height))
        offset = end
    return False


def _read_rejection_png(path: Path) -> bytes | None:
    """Read a bounded, regular PNG through one no-follow descriptor."""
    if not all(hasattr(os, flag) for flag in ("O_NOFOLLOW", "O_DIRECTORY", "O_NONBLOCK")):
        return None
    fd = None
    directory_fd = None
    try:
        flags = os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK
        directory_fd = os.open(path.parent, flags | os.O_DIRECTORY)
        directory = os.fstat(directory_fd)
        if not stat.S_ISDIR(directory.st_mode):
            return None
        fd = os.open(path.name, flags, dir_fd=directory_fd)
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not 0 < info.st_size <= MAX_REJECTION_CAPTURE_SIZE:
            return None
        with os.fdopen(fd, "rb") as capture:
            fd = None
            body = capture.read(MAX_REJECTION_CAPTURE_SIZE + 1)
        if len(body) != info.st_size or not _valid_png(body):
            return None
        return body
    except OSError:
        return None
    finally:
        if fd is not None:
            os.close(fd)
        if directory_fd is not None:
            os.close(directory_fd)
CAPABILITIES = {
    "ddp_status": True,
    "ddp_discovery": True,
    "remote_play": False,
    "rest_wake": False,
    "controller_profiles": True,
    "controller_usb": True,
    "library_scan": False,
    "bluetooth": False,
    "controller_live": False,
    "power": False,
}
LOGGER = logging.getLogger("ps5_connect.host")


def capabilities() -> dict:
    registered = Path(RP_BINARY).is_file()
    radio = Path("/sys/class/bluetooth/hci0").exists()
    return {**CAPABILITIES, "remote_play": registered, "rest_wake": registered,
            "library_scan": registered, "bluetooth": radio, "controller_live": radio,
            "power": radio and configured_ip() is not None}


def configured_ip(path: Path = OPTIONS) -> str | None:
    try:
        options = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    candidate = options.get("console_ip", "")
    try:
        address = ipaddress.IPv4Address(candidate)
    except (ipaddress.AddressValueError, TypeError):
        return None
    if not address.is_private or address.is_loopback or address.is_multicast or address.is_unspecified:
        return None
    return str(address)


def snapshot(path: Path = OPTIONS) -> dict:
    ip = configured_ip(path)
    return {
        "ok": True,
        "version": VERSION,
        "console_ip": ip,
        "console_state": ddp.state(ip) if ip else "not_configured",
        "capabilities": capabilities(),
    }


def page(title: str, content: str) -> bytes:
    style = """<style>
*{box-sizing:border-box}
body{font:16px/1.5 system-ui;margin:0;min-height:100dvh;background:#0a1124;color:#f3f6ff}
main{max-width:760px;margin:auto;padding:clamp(18px,5vw,42px)}
.card{background:#18243d;border:1px solid #3b5276;border-radius:22px;padding:clamp(22px,5vw,34px)}
h1{font-size:clamp(29px,5vw,38px);line-height:1.15;margin:0 0 16px}
h2{font-size:19px;margin:0 0 8px}p{margin:0 0 14px}
a{color:#a2d4ff}a:focus-visible{outline:3px solid #81caff;outline-offset:3px}
.eyebrow{font-size:12px;font-weight:800;letter-spacing:.12em;text-transform:uppercase;color:#8fc9ff}
.primary{display:block;width:100%;font:inherit;cursor:pointer;border:0;margin:22px 0 16px;padding:15px 18px;min-height:52px;border-radius:13px;
background:#a2d4ff;color:#071633;font-weight:750;text-align:center;text-decoration:none}
.primary[hidden]{display:none}.primary:hover{background:#c2e4ff}.small{font-size:14px;color:#c4d1e6}
.status{margin:22px 0;padding:16px;border-radius:14px;background:#101c31;border:1px solid #344f75}
.status strong{display:block;font-size:18px}.status span{color:#c4d1e6;font-size:14px}
button.status{display:block;width:100%;text-align:left;color:inherit;font:inherit;cursor:pointer;border-color:#77baff}
button.status:hover,button.status:focus-visible{background:#203758;outline:2px solid #a2d4ff}
button.status .action{display:block;color:#a2d4ff;font-weight:700;margin-top:8px}
ul{padding-left:22px}li{margin:.65rem 0}
</style>"""
    return (
        '<!doctype html><html lang="es"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f'<title>{html.escape(title)}</title>{style}'
        f'</head><body><main><div class="card"><h1>PS5 Connect</h1>{content}'
        '</div></main></body></html>'
    ).encode('utf-8')


class Handler(BaseHTTPRequestHandler):
    server_version = f"PS5Connect/{VERSION}"
    sys_version = ""

    def log_message(self, format: str, *args: object) -> None:
        LOGGER.info("%s %s", self.client_address[0], format % args)

    def send_bytes(self, code: int, body: bytes, content_type: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if content_type.startswith("text/html"):
            self.send_header("Content-Security-Policy",
                             "default-src 'none'; style-src 'unsafe-inline'; "
                             f"script-src 'sha256-{NAVIGATION_HASH}'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, data: dict, code: int = 200) -> None:
        self.send_bytes(code, json.dumps(data, ensure_ascii=False).encode("utf-8"),
                        "application/json; charset=utf-8")

    def do_GET(self) -> None:
        if getattr(self.server, "ingress", False) and self.client_address[0] not in (
                "172.30.32.2", "127.0.0.1", "::1"):
            self.send_json({"ok": False, "error": "ingress_only"}, 403)
            return
        route = self.path.split("?", 1)[0]
        if route == "/diagnostics/last-rejection.png":
            if not getattr(self.server, "ingress", False):
                self.send_json({"ok": False, "error": "not_found"}, 404)
                return
            body = _read_rejection_png(RP_DATA / "last-visual-rejection.png")
            if body is None:
                self.send_json({"ok": False, "error": "not_found"}, 404)
                return
            self.send_bytes(200, body, "image/png")
        elif route == "/health":
            self.send_json({"ok": True, "service": "ps5_connect_host", "version": VERSION})
        elif route == "/api/state":
            self.send_json(snapshot())
        elif route == "/api/discover":
            self.send_json({"ok": True, "consoles": ddp.discover(), "capabilities": capabilities()})
        elif route == "/api/rp/profiles":
            if getattr(self.server, "ingress", False):
                self.send_json({"ok": False, "error": "local_only"}, 403)
                return
            try:
                self.send_json({"ok": True, "profiles": RemotePlay(RP_DATA, RP_BINARY).profiles()})
            except RemotePlayError as exc:
                self.send_json({"ok": False, "error": str(exc)}, 409)
        elif route in ("/api/rp/titles", "/api/rp/scan/status"):
            if getattr(self.server, "ingress", False):
                self.send_json({"ok": False, "error": "local_only"}, 403)
                return
            profile = parse_qs(urlsplit(self.path).query).get("profile", [""])[0]
            try:
                result = (SLOW_LIBRARY.titles(profile, configured_ip()) if route == "/api/rp/titles"
                          else SLOW_LIBRARY.status(profile))
                self.send_json({"ok": True, "console_ip": configured_ip(), **result})
            except RemotePlayError as exc:
                self.send_json({"ok": False, "error": str(exc)}, 400)
        elif route == "/api/controllers":
            if getattr(self.server, "ingress", False):
                self.send_json({"ok": False, "error": "local_only"}, 403)
                return
            try:
                self.send_json({"ok": True,
                                "profiles": list_controller_profiles(CONTROLLER_DATA)})
            except ControllerProfilesError as exc:
                self.send_json({"ok": False, "error": str(exc)}, 409)
        elif route == "/api/controllers/lab":
            if getattr(self.server, "ingress", False):
                self.send_json({"ok": False, "error": "local_only"}, 403)
                return
            self.send_json({"ok": True, "profiles": available_lab_profiles()})
        elif route == "/api/bt/status":
            if getattr(self.server, "ingress", False):
                self.send_json({"ok": False, "error": "local_only"}, 403)
                return
            name = parse_qs(urlsplit(self.path).query).get("name", [""])[0]
            try:
                self.send_json({"ok": True, **BLUETOOTH_POWER.status(name)})
            except ValueError as exc:
                self.send_json({"ok": False, "error": str(exc)}, 400)
        elif route in ("/", "/index.html"):
            current = snapshot()
            status = {
                "on": "PS5 encendida",
                "rest": "PS5 en reposo",
                "unknown": "Sin respuesta de la PS5",
                "not_configured": "Dirección IP pendiente",
            }.get(current["console_state"], "Estado de consola no disponible")
            ip = html.escape(current["console_ip"] or "sin configurar")
            details = (f'<strong>{html.escape(status)}</strong>'
                       f'<span>Dirección de la consola: {ip}</span>')
            if current["console_state"] == "on" and current["console_ip"]:
                details = (f'<button type="button" class="status" id="detected" data-ip="{ip}">'
                           f'{details}<span class="action" id="console-action">Abrir PS5 Connect →</span></button>')
            else:
                details = f'<div class="status">{details}</div>'
            diagnostic_link = ('<p class="small"><a href="diagnostics/last-rejection.png">'
                               'Ver última captura de rechazo (pantalla completa)</a></p>'
                               if getattr(self.server, "ingress", False) else "")
            content = (
                '<p class="eyebrow">Servicio de conexión</p>'
                '<p id="instructions" role="status">Abre PS5 Connect en el menú lateral de Home Assistant. '
                'Si no aparece, añade la integración desde Dispositivos y servicios.</p>'
                f'{details}'
                f'{diagnostic_link}'
                '<button type="button" class="primary" id="open-panel" hidden></button>'
                '<p class="small"><a href="discover">Buscar consolas en la red local</a></p>'
                f'<script>{NAVIGATION}</script>'
            )
            self.send_bytes(200, page("PS5 Connect", content), "text/html; charset=utf-8")
        elif route == "/discover":
            consoles = ddp.discover()
            items = "".join(
                f"<li>{html.escape(item['name'] or 'PS5')} — "
                f"{html.escape(item['ip'])} ({html.escape(item['state'])})</li>"
                for item in consoles
            ) or "<li>No se detectó una consola.</li>"
            self.send_bytes(200, page("Consolas", "<h2>Consolas detectadas</h2>"
                                       f"<ul>{items}</ul><a href=\"./\">Volver</a>"),
                            "text/html; charset=utf-8")
        else:
            self.send_json({"ok": False, "error": "not_found"}, 404)

    def do_POST(self) -> None:
        if getattr(self.server, "ingress", False) or self.client_address[0] not in ("127.0.0.1", "::1"):
            self.send_json({"ok": False, "error": "local_only"}, 403)
            return
        route = self.path.split("?", 1)[0]
        if route not in ("/api/rp/pair", "/api/rp/verify", "/api/rp/wake", "/api/rp/remove", "/api/rp/scan/start",
                         "/api/rp/open",
                         "/api/bt/verify", "/api/bt/start",
                         "/api/bt/live/open", "/api/bt/live/press", "/api/bt/live/close",
                         "/api/rp/reset", "/api/rp/restore", "/api/controllers/archive",
                         "/api/controllers/restore", "/api/controllers/check-backups",
                         "/api/controllers/lab/import", "/api/controllers/usb/prepare"):
            self.send_json({"ok": False, "error": "not_found"}, 404)
            return
        try:
            failure_stage = "request"
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 4096:
                raise ValueError("Invalid request length")
            request = json.loads(self.rfile.read(length))
            if not isinstance(request, dict):
                raise ValueError("Invalid request body")
            if route in ("/api/bt/live/open", "/api/bt/live/press", "/api/bt/live/close"):
                if route == "/api/bt/live/open":
                    if request.get("console_ip") != configured_ip():
                        raise ValueError("The local app is configured for another console")
                    if request.get("confirmed") is not True:
                        raise ValueError("Confirm that the physical controller is turned off")
                    result = BLUETOOTH_LIVE.open(request.get("name"))
                elif route == "/api/bt/live/press":
                    result = BLUETOOTH_LIVE.press(request.get("session_id"),
                                                  request.get("button"))
                else:
                    result = BLUETOOTH_LIVE.close(request.get("session_id"))
            elif route in ("/api/bt/verify", "/api/bt/start"):
                if request.get("console_ip") != configured_ip():
                    raise ValueError("The local app is configured for another console")
                if route == "/api/bt/verify":
                    if request.get("confirmed") is not True:
                        raise ValueError("Confirm that the physical controller is turned off")
                    result = BLUETOOTH_POWER.verify(request.get("name"))
                else:
                    failure_stage = "bluetooth_wake"
                    result = BLUETOOTH_POWER.start(request.get("console_ip"), request.get("name"))
                    if result.get("source") != "already_on":
                        profile = request.get("profile")
                        title = request.get("title")
                        language = request.get("language", "eng")
                        category = request.get("category", "game")
                        client = RemotePlay(RP_DATA, RP_BINARY)
                        failure_stage = "remote_play_open" if title is not None else "remote_play_home"
                        for attempt in range(3):
                            try:
                                confirmation = (client.open_title(
                                    request["console_ip"], profile, title, language,
                                    category=category)
                                    if title is not None else client.confirm_home(
                                        request["console_ip"], profile, language))
                                result.update(remote_play_confirmed=confirmation["confirmed"],
                                              application_opened=title is not None)
                                break
                            except RemotePlayActionError as exc:
                                if exc.code != "no_session" or attempt == 2:
                                    raise
                                BLUETOOTH_POWER.dismiss_recovery_notice(request["name"])
            elif route == "/api/rp/scan/start":
                if request.get("console_ip") != configured_ip():
                    raise ValueError("The local app is configured for another console")
                result = SLOW_LIBRARY.start(request.get("console_ip"),
                                            request.get("profile"),
                                            request.get("language", "eng"))
            elif route == "/api/rp/verify":
                if request.get("console_ip") != configured_ip():
                    raise ValueError("The local app is configured for another console")
                try:
                    result = RemotePlay(RP_DATA, RP_BINARY).verify_session(
                        request["console_ip"], request.get("profile"),
                        request.get("language", "eng"), request.get("passcode"))
                except RemotePlayActionError as exc:
                    LOGGER.warning("Remote Play verification failed: %s", exc.code)
                    self.send_json({"ok": False, "reason": exc.code, "error": str(exc)}, 400)
                    return
            elif route == "/api/rp/open":
                if request.get("console_ip") != configured_ip():
                    raise ValueError("The local app is configured for another console")
                profile = request.get("profile")
                title_id = request.get("title_id")
                selected = SLOW_LIBRARY.resolve_title(
                    profile, request["console_ip"], title_id,
                    request.get("title_name"))
                confirmation = RemotePlay(RP_DATA, RP_BINARY).open_title(
                    request["console_ip"], profile, selected["name"],
                    request.get("language", "eng"), category=selected["category"],
                    index=selected["index"])
                result = {"confirmed": confirmation["confirmed"],
                          "title_id": title_id}
            elif route == "/api/controllers/usb/prepare":
                console_ip = configured_ip()
                if not console_ip or request.get("console_ip") != console_ip:
                    raise ValueError("The local app is configured for another console")
                has_jailbreak = request.get("has_jailbreak", False)
                allow_temporary_cleanup = request.get("allow_temporary_cleanup", False)
                if type(has_jailbreak) is not bool or type(allow_temporary_cleanup) is not bool:
                    raise ValueError("Invalid USB setup options")
                result = prepare_usb_controller(
                    CONTROLLER_DATA, console_ip=console_ip, has_jailbreak=has_jailbreak,
                    allow_temporary_cleanup=allow_temporary_cleanup)
            elif route == "/api/controllers/check-backups":
                result = {"names": check_controller_backups(
                    CONTROLLER_DATA, request.get("backup_ids"))}
            elif route == "/api/controllers/lab/import":
                if request.get("confirmed") is not True:
                    raise ValueError("Confirmation is required")
                result = import_lab_profile(CONTROLLER_DATA.parent,
                                            request.get("name"))
            elif route in ("/api/controllers/archive", "/api/controllers/restore"):
                if request.get("confirmed") is not True:
                    raise ValueError("Confirmation is required")
                result = (archive_controller_profile(CONTROLLER_DATA, request.get("name"))
                          if route == "/api/controllers/archive" else
                          restore_controller_profile(CONTROLLER_DATA, request.get("backup_id")))
            else:
                client = RemotePlay(RP_DATA, RP_BINARY)
                if route == "/api/rp/wake":
                    result = client.wake_from_rest(request.get("console_ip"),
                                                   request.get("profile"))
                elif route in ("/api/rp/remove", "/api/rp/reset", "/api/rp/restore"):
                    if request.get("confirmed") is not True:
                        raise ValueError("Confirmation is required")
                    if route == "/api/rp/remove":
                        result = client.remove(request.get("profile"))
                    elif route == "/api/rp/reset":
                        result = client.clear_all()
                    else:
                        result = client.restore(request.get("backup_id"))
                else:
                    result = client.pair(
                        request.get("console_ip"), request.get("profile"),
                        request.get("account_id_b64"), request.get("pin"),
                        request.get("passcode", ""))
        except RemotePlayActionError as exc:
            if route == "/api/bt/start":
                LOGGER.warning("Bluetooth start failed stage=%s reason=%s", failure_stage, exc.code)
            self.send_json({"ok": False, "error": str(exc)}, 400)
            return
        except BluetoothPowerError as exc:
            if route == "/api/bt/start":
                LOGGER.warning("Bluetooth start failed stage=%s reason=bluetooth_failed", failure_stage)
            self.send_json({"ok": False, "error": str(exc)}, 400)
            return
        except (RemotePlayError, ControllerProfilesError, BluetoothLiveError, ValueError) as exc:
            self.send_json({"ok": False, "error": str(exc)}, 400)
            return
        except OSError:
            if route == "/api/bt/start":
                LOGGER.warning("Bluetooth start failed stage=%s reason=local_io", failure_stage)
            self.send_json({"ok": False, "error": "Local profile storage is unavailable"}, 503)
            return
        self.send_json({"ok": True, **result})


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    api_port = int(os.environ.get("PS5_CONNECT_API_PORT", "8724"))
    ingress_port = int(os.environ.get("INGRESS_PORT", "0"))
    api = ThreadingHTTPServer(("127.0.0.1", api_port), Handler)
    api.ingress = False
    if ingress_port:
        ingress = ThreadingHTTPServer(("0.0.0.0", ingress_port), Handler)
        ingress.ingress = True
        threading.Thread(target=api.serve_forever, daemon=True).start()
        LOGGER.info("API on 127.0.0.1:%s; ingress on port %s", api_port, ingress_port)
        ingress.serve_forever(poll_interval=0.5)
    else:
        LOGGER.info("API on 127.0.0.1:%s (no ingress port)", api_port)
        api.serve_forever(poll_interval=0.5)


if __name__ == "__main__":
    main()
