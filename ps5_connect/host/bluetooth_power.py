"""Bounded Bluetooth verification and power-on for the configured console.

The radio session and its recovery watchdog come from the bundled ps5ctl
runtime. This module exposes only a selected, previously saved identity.
"""

from __future__ import annotations

import re
import threading
import time
from pathlib import Path

import ddp
from ps5ctl.bt.records import check_identity, controller_dir, validate_mac
from ps5ctl.bt.session import SessionRefused, run as run_session


IDENTITY = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,31}\Z")


class BluetoothPowerError(ValueError):
    """An action could not be verified without exposing identity secrets."""


class BluetoothPower:
    def __init__(self, data: Path, adapter: int = 0):
        self.data = Path(data)
        self.adapter = adapter
        self.action_lock = threading.Lock()

    def _identity(self, name: str) -> tuple[dict, str]:
        if not isinstance(name, str) or not IDENTITY.fullmatch(name):
            raise BluetoothPowerError("Choose a saved controller identity")
        folder = controller_dir(self.data, name)
        if self.data.is_symlink() or folder.is_symlink():
            raise BluetoothPowerError("Controller identity storage is not regular")
        try:
            info, _ = check_identity(folder)
            paired_host = validate_mac(info.get("paired_host"))
        except (OSError, ValueError, KeyError) as exc:
            raise BluetoothPowerError("The controller identity or its console key is incomplete") from exc
        return info, paired_host

    def status(self, name: str) -> dict:
        info, _ = self._identity(name)
        return {"ready": True, "name": name, "type": info["type"]}

    def verify(self, name: str) -> dict:
        _, console_bt = self._identity(name)
        if not self.action_lock.acquire(blocking=False):
            raise BluetoothPowerError("Another Bluetooth power action is running")
        try:
            summary = run_session(self.data, name, "verify", console_bt,
                                  adapter=self.adapter, max_wait=40, timeout=150)
        except (SessionRefused, OSError, ValueError) as exc:
            raise BluetoothPowerError(str(exc)) from exc
        finally:
            self.action_lock.release()
        if not (summary.get("ok") and summary.get("authenticated")
                and summary.get("input_ready") and summary.get("adapter_restored")):
            raise BluetoothPowerError(summary.get("error") or "Bluetooth verification did not complete")
        return {"verified": True, "name": name, "type": summary.get("type")}

    def dismiss_recovery_notice(self, name: str) -> dict:
        _, console_bt = self._identity(name)
        if not self.action_lock.acquire(blocking=False):
            raise BluetoothPowerError("Another Bluetooth power action is running")
        try:
            summary = run_session(self.data, name, "cross", console_bt,
                                  adapter=self.adapter, max_wait=40, timeout=150)
        except (SessionRefused, OSError, ValueError) as exc:
            raise BluetoothPowerError(str(exc)) from exc
        finally:
            self.action_lock.release()
        if not (summary.get("ok") and summary.get("x_sent")
                and summary.get("adapter_restored")):
            raise BluetoothPowerError(summary.get("error") or "The recovery notice was not dismissed")
        return {"cross_sent": True}

    def start(self, console_ip: str, name: str) -> dict:
        _, console_bt = self._identity(name)
        if not self.action_lock.acquire(blocking=False):
            raise BluetoothPowerError("Another Bluetooth power action is running")
        try:
            state = ddp.state(console_ip)
            if state == "on":
                return {"on": True, "source": "already_on", "controller": name}
            started = time.monotonic()
            try:
                wake = run_session(self.data, name, "wake", console_bt,
                                   console_ip=console_ip, adapter=self.adapter,
                                   max_wait=40, timeout=150)
            except (SessionRefused, OSError, ValueError) as exc:
                raise BluetoothPowerError(str(exc)) from exc
            if not wake.get("ok"):
                raise BluetoothPowerError(wake.get("error") or "The controller did not wake the console")

            on = threading.Event()
            early = {}

            def repair_notice():
                remaining = max(0, 68 - (time.monotonic() - started))
                if on.wait(remaining):
                    return
                try:
                    early["result"] = run_session(
                        self.data, name, "early-cross", console_bt,
                        console_ip=console_ip, adapter=self.adapter,
                        max_wait=40, timeout=150)
                except (SessionRefused, OSError, ValueError) as exc:
                    early["error"] = str(exc)

            repair = None
            if state != "rest":
                repair = threading.Thread(target=repair_notice, daemon=True)
                repair.start()
            deadline = started + 120
            state = "unknown"
            while time.monotonic() < deadline:
                state = ddp.state(console_ip, tries=1)
                if state == "on":
                    on.set()
                    break
                time.sleep(2)
            if repair is not None:
                repair.join(timeout=180)
                if repair.is_alive():
                    raise BluetoothPowerError("Bluetooth recovery check did not finish")
            if state != "on":
                raise BluetoothPowerError("The console did not confirm that it turned on")
            return {"on": True, "source": "bluetooth_wake", "controller": name,
                    "repair_cross_sent": early.get("result", {}).get("x_sent") is True,
                    "boot_seconds": round(time.monotonic() - started, 1)}
        finally:
            self.action_lock.release()
