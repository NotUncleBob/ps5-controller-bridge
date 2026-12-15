"""Short lived, single controller session for the on-screen gamepad."""

from __future__ import annotations

import json
import contextlib
import queue
import secrets
import subprocess
import threading
import time

from ps5ctl.bt.session import SessionRefused, open_interactive

from bluetooth_power import BluetoothPower, BluetoothPowerError


BUTTONS = frozenset(("left", "up", "right", "down", "cross", "circle",
                     "square", "triangle", "l1", "l2", "r1", "r2",
                     "create", "options", "ps"))


class BluetoothLiveError(ValueError):
    """An interactive controller action was refused or could not be confirmed."""


class BluetoothLive:
    def __init__(self, power: BluetoothPower):
        self.power = power
        self._io = threading.Lock()
        self._proc = None
        self._events = None
        self._token = None
        self._name = None
        self._summary = None
        self._watcher = None
        self._ready = False
        self._next_id = 0

    def _watch(self, proc, events):
        try:
            for line in proc.stdout:
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if isinstance(event, dict):
                    if event.get("stage") == "summary":
                        self._summary = event
                    events.put(event)
            proc.wait()
        finally:
            self._ready = False
            events.put({"stage": "process_closed"})
            self.power.action_lock.release()

    @staticmethod
    def _terminate(proc):
        if proc is not None and proc.poll() is None:
            with contextlib.suppress(OSError):
                proc.terminate()

    def _receive(self, events, expected: set[str], timeout: float) -> dict:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                event = events.get(timeout=max(0.01, deadline - time.monotonic()))
            except queue.Empty:
                break
            stage = event.get("stage")
            if stage in expected:
                return event
            if stage == "summary":
                error = event.get("error")
                detail = error[:180] if isinstance(error, str) else "the session ended"
                raise BluetoothLiveError("Bluetooth session ended: " + detail)
            if stage == "process_closed":
                raise BluetoothLiveError("Bluetooth session ended before the button was confirmed")
        raise BluetoothLiveError("Bluetooth session did not confirm the action in time")

    def open(self, name: str) -> dict:
        try:
            info, console_bt = self.power._identity(name)
        except BluetoothPowerError as exc:
            raise BluetoothLiveError(str(exc)) from exc
        with self._io:
            if not self.power.action_lock.acquire(blocking=False):
                raise BluetoothLiveError("Another Bluetooth action is running")
            proc = None
            watcher_started = False
            try:
                proc = open_interactive(self.power.data, name, console_bt,
                                        adapter=self.power.adapter)
                events = queue.Queue()
                self._proc, self._events = proc, events
                self._token, self._name = secrets.token_hex(16), name
                self._summary, self._ready, self._next_id = None, False, 0
                watcher = threading.Thread(target=self._watch, args=(proc, events), daemon=True)
                watcher.start()
                watcher_started = True
                self._watcher = watcher
                ready = self._receive(events, {"interactive_ready"}, 50)
                if proc.poll() is not None:
                    raise BluetoothLiveError("The controller session ended before it became ready")
                self._ready = True
                return {"session_id": self._token, "name": name, "type": info["type"],
                        "remaining_seconds": ready["remaining_seconds"]}
            except (SessionRefused, OSError, ValueError, KeyError, RuntimeError) as exc:
                self._terminate(proc)
                if not watcher_started:
                    if proc is not None:
                        with contextlib.suppress(subprocess.TimeoutExpired):
                            proc.wait(timeout=3)
                    self.power.action_lock.release()
                elif self._watcher is not None:
                    self._watcher.join(timeout=3)
                raise BluetoothLiveError(str(exc)) from exc

    def press(self, token: str, button: str) -> dict:
        if not isinstance(button, str) or button not in BUTTONS:
            raise BluetoothLiveError("Choose a button shown on the controller")
        with self._io:
            proc, events = self._proc, self._events
            if (not isinstance(token, str) or token != self._token or
                    not self._ready or proc is None or proc.poll() is not None):
                raise BluetoothLiveError("The controller session ended; open it again")
            self._next_id = self._next_id % 1000 + 1
            request_id = self._next_id
            try:
                proc.stdin.write(json.dumps({"id": request_id, "button": button}) + "\n")
                proc.stdin.flush()
                event = self._receive(events, {"button_sent", "button_rejected"}, 3)
            except (OSError, ValueError) as exc:
                self._terminate(proc)
                raise BluetoothLiveError(str(exc)) from exc
            if event.get("stage") != "button_sent" or event.get("id") != request_id or event.get("button") != button:
                self._terminate(proc)
                raise BluetoothLiveError("The button was not confirmed; the session was closed")
            return {"sent": True, "button": button,
                    "remaining_seconds": event.get("remaining_seconds", 0)}

    def close(self, token: str) -> dict:
        with self._io:
            proc, events = self._proc, self._events
            if not isinstance(token, str) or token != self._token or proc is None:
                raise BluetoothLiveError("Unknown controller session")
            if proc.poll() is None:
                try:
                    proc.stdin.write('{"command":"close"}\n')
                    proc.stdin.flush()
                    self._receive(events, {"interactive_done"}, 8)
                except (OSError, ValueError):
                    # The session may have reached its idle limit while closing.
                    # Let its normal radio cleanup finish before judging the summary.
                    pass
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self._terminate(proc)
                raise BluetoothLiveError("The controller session did not close")
            if self._watcher is not None:
                self._watcher.join(timeout=2)
            summary = self._summary or {}
            if not summary.get("adapter_restored"):
                raise BluetoothLiveError("The adapter restoration was not confirmed")
            return {"closed": True, "adapter_restored": True}
