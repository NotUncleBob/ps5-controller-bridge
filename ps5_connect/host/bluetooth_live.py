"""Short-lived Bluetooth address cycles for the on-screen gamepad."""

from __future__ import annotations

import contextlib
import json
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
IDLE_SECONDS = 3.0
MAX_CYCLE_SECONDS = 20.0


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
        self._console_bt = None
        self._summary = None
        self._watcher = None
        self._ready = False
        self._next_id = 0
        self._cycle_started_at = None
        self._last_press_at = None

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
            if self._token is not None:
                raise BluetoothLiveError("A controller session is already open")
            self._token = secrets.token_hex(16)
            self._name = name
            self._console_bt = console_bt
            self._summary = None
            self._next_id = 0
            self._cycle_started_at = None
            self._last_press_at = None
            # Keep the adapter under its original address until the first press.
            return {"session_id": self._token, "name": name, "type": info["type"]}

    def _finish_cycle_locked(self):
        proc, events = self._proc, self._events
        if proc is None:
            return
        if proc.poll() is None:
            try:
                proc.stdin.write('{"command":"close"}\n')
                proc.stdin.flush()
                self._receive(events, {"interactive_done"}, 8)
            except (OSError, ValueError):
                # The idle or maximum timer may already have closed the worker.
                pass
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self._terminate(proc)
            raise BluetoothLiveError("The controller cycle did not close")
        if self._watcher is not None:
            self._watcher.join(timeout=3)
            if self._watcher.is_alive():
                raise BluetoothLiveError("The controller cycle is still restoring the adapter")
        summary = self._summary or {}
        if not summary.get("adapter_restored"):
            raise BluetoothLiveError("The adapter restoration was not confirmed")
        self._proc = self._events = self._watcher = None
        self._summary = None
        self._ready = False
        self._cycle_started_at = self._last_press_at = None

    def _start_cycle_locked(self):
        now = time.monotonic()
        if self._proc is not None:
            active = self._proc.poll() is None
            expired = (self._cycle_started_at is not None and
                       (now - self._last_press_at >= IDLE_SECONDS or
                        now - self._cycle_started_at >= MAX_CYCLE_SECONDS))
            if active and self._ready and not expired:
                return False
            self._finish_cycle_locked()

        if not self.power.action_lock.acquire(blocking=False):
            raise BluetoothLiveError("Another Bluetooth action is running")
        proc = None
        watcher_started = False
        try:
            # The live pad starts a fresh address cycle after its 3 s idle close,
            # so it does not use the power-on session cooldown.
            proc = open_interactive(self.power.data, self._name, self._console_bt,
                                    adapter=self.power.adapter, rate_limit=False)
            events = queue.Queue()
            self._proc, self._events = proc, events
            self._summary, self._ready = None, False
            watcher = threading.Thread(target=self._watch, args=(proc, events), daemon=True)
            watcher.start()
            watcher_started = True
            self._watcher = watcher
            self._receive(events, {"interactive_ready"}, 50)
            if proc.poll() is not None:
                raise BluetoothLiveError("The controller cycle ended before it became ready")
            self._ready = True
            return True
        except (SessionRefused, OSError, ValueError, KeyError, RuntimeError) as exc:
            self._terminate(proc)
            if not watcher_started:
                if proc is not None:
                    with contextlib.suppress(subprocess.TimeoutExpired):
                        proc.wait(timeout=3)
                self.power.action_lock.release()
            elif self._watcher is not None:
                self._watcher.join(timeout=3)
            self._proc = self._events = self._watcher = None
            self._summary = None
            self._ready = False
            raise BluetoothLiveError(str(exc)) from exc

    def press(self, token: str, button: str) -> dict:
        if not isinstance(button, str) or button not in BUTTONS:
            raise BluetoothLiveError("Choose a button shown on the controller")
        with self._io:
            if not isinstance(token, str) or token != self._token:
                raise BluetoothLiveError("Unknown controller session")
            cycle_started = self._start_cycle_locked()
            proc, events = self._proc, self._events
            if not self._ready or proc is None or proc.poll() is not None:
                raise BluetoothLiveError("The controller cycle ended before the button was sent")
            self._next_id = self._next_id % 1000 + 1
            request_id = self._next_id
            try:
                proc.stdin.write(json.dumps({"id": request_id, "button": button}) + "\n")
                proc.stdin.flush()
                event = self._receive(events, {"button_sent", "button_rejected"}, 4)
            except (OSError, ValueError) as exc:
                self._terminate(proc)
                raise BluetoothLiveError(str(exc)) from exc
            if (event.get("stage") != "button_sent" or event.get("id") != request_id
                    or event.get("button") != button):
                self._terminate(proc)
                raise BluetoothLiveError("The button was not confirmed; the cycle was closed")
            cycle_started_event = event.get("cycle_started")
            remaining = event.get("remaining_seconds")
            idle_remaining = event.get("idle_remaining_seconds")
            if (type(cycle_started_event) is not bool
                    or type(remaining) not in (int, float)
                    or not 0 <= remaining <= MAX_CYCLE_SECONDS
                    or type(idle_remaining) not in (int, float)
                    or not 0 <= idle_remaining <= IDLE_SECONDS):
                self._terminate(proc)
                raise BluetoothLiveError("The controller cycle returned invalid deadlines")
            now = time.monotonic()
            if cycle_started_event:
                self._cycle_started_at = now - (MAX_CYCLE_SECONDS - float(remaining))
            elif self._cycle_started_at is None:
                raise BluetoothLiveError("The controller cycle did not report its start")
            self._last_press_at = now - (IDLE_SECONDS - idle_remaining)
            return {"sent": True, "button": button,
                    "cycle_started": cycle_started_event,
                    "remaining_seconds": remaining,
                    "idle_seconds": IDLE_SECONDS,
                    "idle_remaining_seconds": idle_remaining}

    def close(self, token: str) -> dict:
        with self._io:
            if not isinstance(token, str) or token != self._token:
                raise BluetoothLiveError("Unknown controller session")
            try:
                self._finish_cycle_locked()
            finally:
                self._token = self._name = self._console_bt = None
                self._cycle_started_at = self._last_press_at = None
            return {"closed": True, "adapter_restored": True}
