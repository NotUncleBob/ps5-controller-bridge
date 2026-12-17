"""Private loopback client for the PS5 Connect Home Assistant app."""

from __future__ import annotations

import json
import re
from urllib.parse import quote
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .ava_wire import address


HOST_API = "http://127.0.0.1:8724"
VERIFY_ERRORS = {
    "passcode_required": "Este perfil requiere un código de acceso. Introduce los cuatro botones y vuelve a verificar.",
    "passcode_rejected": "La PS5 rechazó el código de acceso. Corrige los cuatro botones antes de volver a verificar.",
    "busy": "Hay otra sesión en curso. Ciérrala y espera unos segundos antes de verificar.",
    "no_session": "La PS5 no abrió la sesión. Revisa si hay un aviso pendiente en la pantalla de la consola.",
    "no_answer": "La PS5 no respondió a la solicitud de sesión. Comprueba Uso a distancia en la consola. El emparejamiento sigue guardado.",
    "request_rejected": "La PS5 rechazó la solicitud de sesión. Revisa el perfil y los avisos en la consola.",
    "send_failed": "No se pudo enviar la solicitud. Comprueba la conexión con la PS5.",
    "invalid_response": "La PS5 devolvió una respuesta que no se pudo leer. Vuelve a probar más tarde.",
    "request_failed": "No se pudo iniciar la sesión. Revisa Uso a distancia en la PS5.",
    "not_allowed": "La PS5 rechazó la sesión de este perfil (0x80108b12). Comprueba el perfil en la consola.",
    "connect_failed": "No se pudo conectar con la PS5. Comprueba Uso a distancia en la consola.",
}


class HostError(ValueError):
    """Local host app unavailable or unable to complete an operation."""


class HostConsoleMismatch(HostError):
    """The local app belongs to another console."""


def _request(path: str, payload: dict | None = None, *, timeout: int = 8) -> dict:
    request = Request(
        HOST_API + path,
        data=json.dumps(payload).encode("utf-8") if payload is not None else None,
        headers={"Content-Type": "application/json"} if payload is not None else {},
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            result = json.load(response)
    except HTTPError as exc:
        if exc.code == 400:
            if path == "/api/controllers/usb/prepare":
                try:
                    reason = json.loads(exc.read(4096)).get("error")
                except (OSError, ValueError, AttributeError):
                    reason = None
                if reason == "usb_not_paired":
                    raise HostError("USB: Empareja primero el DualShock 4 con la PS5 y vuelve a conectarlo aquí.") from exc
                if reason == "loader_manager_confirmation_required":
                    raise HostError("USB_TEMPORARY_LOADER_APPROVAL_REQUIRED") from exc
                if reason == "loader_unavailable":
                    raise HostError("USB: No se encontró el loader de la PS5. Comprueba que esté liberada y vuelve a intentarlo.") from exc
                if reason == "console_pairing_missing":
                    raise HostError("USB: La PS5 no tiene un registro Bluetooth para este mando. Empareja el mando con la consola y vuelve a intentarlo.") from exc
                if reason == "bluetooth_key_read_failed":
                    raise HostError("USB: Se leyó el mando, pero no se pudo obtener su registro Bluetooth desde la PS5. Comprueba la conexión y vuelve a intentarlo.") from exc
                raise HostError("USB: No se pudo leer el DualShock 4. Revisa el cable de datos y vuelve a intentarlo.") from exc
            if path == "/api/rp/verify":
                try:
                    reason = json.loads(exc.read(4096)).get("reason")
                except (OSError, ValueError, AttributeError):
                    reason = None
                detail = VERIFY_ERRORS.get(reason) if isinstance(reason, str) else None
                raise HostError("Uso a distancia: " + (detail or
                                "No se pudo verificar la sesión. El perfil sigue emparejado.")) from exc
            if path.startswith("/api/bt/"):
                try:
                    reason = json.loads(exc.read(4096)).get("error")
                except (OSError, ValueError, AttributeError):
                    reason = None
                raise HostError(reason if isinstance(reason, str) and len(reason) <= 240
                                else "Bluetooth controller action was refused") from exc
            message = ("Controller backup check was refused" if path == "/api/controllers/check-backups"
                       else "Old controller import was refused; check the identity" if path == "/api/controllers/lab/import"
                       else "Controller archive or restore was refused; check the identity" if path in ("/api/controllers/archive", "/api/controllers/restore")
                       else "Remote Play removal was refused; check the profile" if path == "/api/rp/remove"
                       else "Remote Play reset or restore was refused" if path in ("/api/rp/reset", "/api/rp/restore")
                       else "Remote Play wake was refused; check rest mode and the paired profile" if path == "/api/rp/wake"
                       else "Remote Play pairing was refused; check the profile and PIN")
            raise HostError(message) from exc
        raise HostError("PS5 Connect host app returned an error") from exc
    except (URLError, TimeoutError, OSError, ValueError) as exc:
        raise HostError("PS5 Connect host app is not available") from exc
    if not isinstance(result, dict) or result.get("ok") is not True:
        raise HostError("PS5 Connect host app returned an invalid result")
    return result


def remote_play_profiles() -> list[str]:
    result = _request("/api/rp/profiles", timeout=3)
    profiles = result.get("profiles")
    if not isinstance(profiles, list) or any(not isinstance(name, str) for name in profiles):
        raise HostError("PS5 Connect host app returned invalid pairings")
    return profiles


def start_slow_scan(console_ip: str, profile: str, language: str) -> dict:
    result = _request("/api/rp/scan/start", {
        "console_ip": console_ip, "profile": profile, "language": language,
    })
    if result.get("started") is not True or result.get("profile") != profile:
        raise HostError("Remote Play library scan did not start")
    return result


def slow_scan_status(console: str, profile: str) -> dict:
    result = _request("/api/rp/scan/status?profile=" + quote(profile, safe=""))
    if result.get("console_ip") != address(console)[0] or result.get("profile") != profile or result.get("state") not in (
            "idle", "running", "complete", "error"):
        raise HostError("Remote Play library scan status is invalid")
    return result


def slow_titles(console: str, profile: str) -> dict:
    result = _request("/api/rp/titles?profile=" + quote(profile, safe=""))
    rows = result.get("titles")
    if (result.get("console_ip") != address(console)[0]
            or not isinstance(rows, list) or len(rows) > 4000
            or type(result.get("complete")) is not bool
            or any(not isinstance(row, dict) or row.get("category") not in ("game", "media")
                   or type(row.get("index")) is not int or not 1 <= row["index"] <= 2000
                   or not isinstance(row.get("name"), str) for row in rows)):
        raise HostError("Remote Play library is invalid")
    return result


def open_scanned_title(console_ip: str, profile: str, title_id: str,
                       title_name: str, language: str = "eng") -> dict:
    result = _request("/api/rp/open", {
        "console_ip": console_ip, "profile": profile, "title_id": title_id,
        "title_name": title_name, "language": language,
    }, timeout=250)
    if result.get("confirmed") is not True or result.get("title_id") != title_id:
        raise HostError("Remote Play did not confirm the selected title")
    return {"confirmed": True, "title_id": title_id}


def prepare_controller_usb(console: str, has_jailbreak: bool = False,
                           allow_temporary_cleanup: bool = False) -> dict:
    if type(has_jailbreak) is not bool or type(allow_temporary_cleanup) is not bool:
        raise HostError("USB: Las opciones de preparación del mando no son válidas.")
    console_ip, _ = address(console)
    result = _request("/api/controllers/usb/prepare", {
        "console_ip": console_ip, "has_jailbreak": has_jailbreak,
        "allow_temporary_cleanup": allow_temporary_cleanup,
    }, timeout=55)
    row = result.get("profile")
    if (result.get("prepared") is not True or not isinstance(row, dict)
            or not isinstance(row.get("name"), str)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,31}", row["name"])
            or row.get("type") != "dualshock4" or row.get("format") != "ps5ctl"
            or type(row.get("has_record")) is not bool):
        raise HostError("USB: No se pudo comprobar el mando guardado.")
    if has_jailbreak and not row["has_record"]:
        raise HostError("USB: Se leyó el mando, pero no se obtuvo su registro Bluetooth de la PS5.")
    return {"prepared": True, "profile": {k: row[k] for k in ("name", "type", "format", "has_record")}}


def controller_profiles() -> list[dict]:
    result = _request("/api/controllers", timeout=3)
    profiles = result.get("profiles")
    if (not isinstance(profiles, list) or any(
            not isinstance(row, dict) or not isinstance(row.get("name"), str)
            or row.get("type") not in ("dualsense", "dualshock4")
            or row.get("format") not in ("ps5ctl", "bridge")
            or type(row.get("has_record")) is not bool for row in profiles)):
        raise HostError("PS5 Connect host app returned invalid controller profiles")
    return profiles


def lab_controller_profiles() -> list[dict]:
    result = _request("/api/controllers/lab", timeout=5)
    profiles = result.get("profiles")
    if (not isinstance(profiles, list) or any(
            not isinstance(row, dict) or not isinstance(row.get("name"), str)
            or row.get("type") not in ("dualsense", "dualshock4") for row in profiles)):
        raise HostError("Old controller profiles could not be listed")
    return profiles


def import_lab_controller(name: str) -> dict:
    result = _request("/api/controllers/lab/import", {"name": name, "confirmed": True},
                      timeout=20)
    if result.get("imported") is not True or result.get("name") != name:
        raise HostError("Old controller profile could not be verified after import")
    return {"imported": True, "name": name, "type": result.get("type")}


def bluetooth_status(name: str) -> dict:
    result = _request("/api/bt/status?name=" + quote(name, safe=""), timeout=12)
    if result.get("name") != name or result.get("ready") is not True or result.get("type") not in (
            "dualsense", "dualshock4"):
        raise HostError("Bluetooth controller identity is not ready")
    return {"name": name, "ready": True, "type": result["type"]}


def verify_bluetooth(console_ip: str, name: str) -> dict:
    result = _request("/api/bt/verify", {
        "console_ip": console_ip, "name": name, "confirmed": True,
    }, timeout=170)
    if result.get("name") != name or result.get("verified") is not True:
        raise HostError("Bluetooth controller verification did not finish")
    return {"name": name, "verified": True, "type": result.get("type")}


def start_bluetooth(console_ip: str, name: str, profile: str,
                    title: str | None, language: str = "eng") -> dict:
    result = _request("/api/bt/start", {
        "console_ip": console_ip, "name": name, "profile": profile,
        "title": title, "category": "app", "language": language,
    }, timeout=540)
    if (result.get("on") is not True or result.get("controller") != name
            or result.get("source") not in ("already_on", "bluetooth_wake")
            or (result.get("source") != "already_on"
                and (result.get("remote_play_confirmed") is not True
                     or result.get("application_opened") is not (title is not None)))):
        raise HostError("Bluetooth power-on was not confirmed")
    return {"on": True, "controller": name, "source": result["source"],
            "boot_seconds": result.get("boot_seconds"),
            "repair_cross_sent": result.get("repair_cross_sent") is True,
            "remote_play_confirmed": result.get("remote_play_confirmed") is True,
            "application_opened": result.get("application_opened") is True}


def open_bluetooth_live(console_ip: str, name: str) -> dict:
    result = _request("/api/bt/live/open", {
        "console_ip": console_ip, "name": name, "confirmed": True,
    }, timeout=12)
    token = result.get("session_id")
    if (result.get("name") != name or not isinstance(token, str)
            or not re.fullmatch(r"[0-9a-f]{32}", token)
            or result.get("type") not in ("dualsense", "dualshock4")):
        raise HostError("Bluetooth controller session was not confirmed")
    return {"session_id": token, "name": name, "type": result["type"]}


def press_bluetooth_live(session_id: str, button: str) -> dict:
    result = _request("/api/bt/live/press", {
        "session_id": session_id, "button": button,
    }, timeout=95)
    if (result.get("sent") is not True or result.get("button") != button
            or type(result.get("cycle_started")) is not bool
            or type(result.get("remaining_seconds")) not in (int, float)
            or not 0 <= result["remaining_seconds"] <= 20
            or result.get("idle_seconds") != 3
            or type(result.get("idle_remaining_seconds")) not in (int, float)
            or not 0 <= result["idle_remaining_seconds"] <= 3):
        raise HostError("Bluetooth button was not confirmed")
    return {"sent": True, "button": button,
            "cycle_started": result["cycle_started"],
            "remaining_seconds": result["remaining_seconds"],
            "idle_seconds": result["idle_seconds"],
            "idle_remaining_seconds": result["idle_remaining_seconds"]}


def close_bluetooth_live(session_id: str) -> dict:
    result = _request("/api/bt/live/close", {"session_id": session_id}, timeout=18)
    if result.get("closed") is not True or result.get("adapter_restored") is not True:
        raise HostError("Bluetooth session did not confirm adapter restoration")
    return {"closed": True, "adapter_restored": True}


def archive_controller(name: str) -> dict:
    result = _request("/api/controllers/archive", {"name": name, "confirmed": True})
    if (result.get("removed") is not True or result.get("name") != name
            or not isinstance(result.get("backup_id"), str)):
        raise HostError("Controller archive was not verified")
    return {"removed": True, "name": name, "backup_id": result["backup_id"]}


def restore_controller(backup_id: str) -> dict:
    result = _request("/api/controllers/restore",
                      {"backup_id": backup_id, "confirmed": True})
    name = backup_id.rsplit("-", 1)[0]
    if (result.get("restored") is not True or result.get("backup_id") != backup_id
            or result.get("name") != name):
        raise HostError("Controller restore was not verified")
    return {"restored": True, "name": name, "backup_id": backup_id}


def check_controller_backups(backup_ids: list[str]) -> list[str]:
    result = _request("/api/controllers/check-backups", {"backup_ids": backup_ids})
    names = result.get("names")
    if (not isinstance(names, list) or len(names) != len(backup_ids)
            or any(not isinstance(name, str) for name in names)):
        raise HostError("Controller backup preflight was not verified")
    return names


def host_status() -> dict:
    # /api/state performs two 1.5 s DDP probes when the console is silent.
    return _request("/api/state", timeout=7)


def require_host_console(console: str) -> dict:
    """Refuse to manage local pairings from an unrelated HA entry."""
    expected, _ = address(console)
    host = host_status()
    if host.get("console_ip") != expected:
        raise HostConsoleMismatch("PS5 Connect host app is configured for another console")
    return host


def pair_remote_play(console_ip: str, profile: str, account_id_b64: str,
                     pin: str, passcode: str = "") -> dict:
    result = _request("/api/rp/pair", {
        "console_ip": console_ip, "profile": profile,
        "account_id_b64": account_id_b64, "pin": pin,
        "passcode": passcode,
    }, timeout=125)
    if result.get("paired") is not True or result.get("profile") != profile:
        raise HostError("Remote Play pairing was not verified")
    return {"paired": True, "profile": profile}


def verify_remote_play(console_ip: str, profile: str, language: str = "eng",
                       passcode: str | None = None) -> dict:
    payload = {"console_ip": console_ip, "profile": profile, "language": language}
    if passcode is not None:
        payload["passcode"] = passcode
    result = _request("/api/rp/verify", payload, timeout=120)
    if result.get("verified") is not True or result.get("profile") != profile:
        raise HostError("Remote Play session was not verified")
    return {"verified": True, "profile": profile}


def wake_from_rest(console_ip: str, profile: str) -> dict:
    result = _request("/api/rp/wake", {"console_ip": console_ip, "profile": profile},
                      timeout=55)
    if result.get("on") is not True or result.get("source") not in (
            "already_on", "remote_play_wake"):
        raise HostError("Remote Play wake was not verified")
    return {"on": True, "source": result["source"]}


def remove_remote_play(profile: str) -> dict:
    result = _request("/api/rp/remove", {"profile": profile, "confirmed": True})
    if (result.get("removed") is not True or result.get("profile") != profile
            or not isinstance(result.get("backup_id"), str)):
        raise HostError("Remote Play removal was not verified")
    return {"removed": True, "profile": profile,
            "backup_id": result["backup_id"]}


def reset_remote_play() -> dict:
    result = _request("/api/rp/reset", {"confirmed": True})
    if (result.get("reset") is not True
            or not isinstance(result.get("profiles_removed"), int)
            or result.get("backup_id") is not None
            and not isinstance(result.get("backup_id"), str)):
        raise HostError("Remote Play reset was not verified")
    return {"reset": True, "profiles_removed": result["profiles_removed"],
            "backup_id": result["backup_id"]}


def restore_remote_play(backup_id: str) -> dict:
    result = _request("/api/rp/restore", {"backup_id": backup_id, "confirmed": True})
    if result.get("restored") is not True or result.get("backup_id") != backup_id:
        raise HostError("Remote Play restore was not verified")
    return {"restored": True, "backup_id": backup_id,
            "previous_backup_id": result.get("previous_backup_id")}
