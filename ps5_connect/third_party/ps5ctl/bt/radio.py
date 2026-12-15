"""Taking a Bluetooth adapter away from BlueZ for a session, and always giving it back.

While a session runs the adapter answers to the controller's address (Broadcom/Cypress vendor command 0xFC01, as the
Raspberry Pi's internal adapter). Before that its own address, alias and power state are saved in
<data>/bt/adapter.json; `restore()` puts them back and hands the adapter to BlueZ again. A watchdog process holds the
same lock: if the session dies, it restores the adapter. One session at a time per data folder.

Measured (2026-11-14, Pi 4, CYW43455): after 7 sessions in ~16 minutes the chip stopped answering (HCI 0x0c03
timeouts) until the host rebooted. The rate limit lives in session.py; `health()` here reports a dead adapter.
"""
import contextlib
import fcntl
import json
import os
import signal
import socket
import struct
import subprocess
import sys
import time
import uuid
from pathlib import Path

HCIDEVDOWN = 0x400448ca
HCI_CHANNEL_USER = 1


def out(**data):
    print(json.dumps(data, ensure_ascii=False), flush=True)


class AdapterError(RuntimeError):
    pass


class Adapter:
    def __init__(self, data, index=0):
        self.index = int(index)
        self.name = f'hci{self.index}'
        self.state_dir = Path(data) / 'bt'
        self.state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.state_file = self.state_dir / 'adapter.json'
        self.marker = None

    # --- BlueZ over D-Bus (dbus-send, no Python D-Bus binding needed) ---------------------------------------------
    def _dbus(self, method, *args, timeout=8):
        return subprocess.run(['dbus-send', '--system', '--print-reply', '--dest=org.bluez', f'/org/bluez/{self.name}',
                               f'org.freedesktop.DBus.Properties.{method}', 'string:org.bluez.Adapter1', *args],
                              capture_output=True, text=True, timeout=timeout)

    def bluez_get(self, prop):
        r = self._dbus('Get', f'string:{prop}')
        if r.returncode:
            raise AdapterError(f'BlueZ does not know {self.name}: {r.stderr.strip()}')
        text = r.stdout.strip().splitlines()[-1].strip()
        # e.g. 'variant       string "DC:A6:32:..."' or 'variant       boolean true'
        value = text.split(None, 2)[-1]
        return value.strip('"')

    def bluez_set(self, prop, signature, value):
        for _ in range(12):
            r = self._dbus('Set', f'string:{prop}', f'variant:{signature}:{value}')
            if not r.returncode:
                return
            if 'org.bluez.Error.Busy' not in r.stderr:
                break
            time.sleep(.5)
        if prop == 'Powered' and value == 'false' and 'org.bluez.Error.Busy' in r.stderr:
            self._down()
            return
        raise AdapterError(f'BlueZ {prop} failed: {r.stderr.strip()}')

    # --- Raw HCI -----------------------------------------------------------------------------------------------------
    def exists(self):
        return Path(f'/sys/class/bluetooth/{self.name}').exists()

    def _down(self):
        with socket.socket(socket.AF_BLUETOOTH, socket.SOCK_RAW, socket.BTPROTO_HCI) as ctl:
            try:
                fcntl.ioctl(ctl, HCIDEVDOWN, self.index)
            except OSError as exc:
                if exc.errno != 114:  # EALREADY
                    raise

    def user_socket(self):
        if not self.exists():
            raise AdapterError(f'there is no Bluetooth adapter {self.name}')
        for attempt in range(4):
            s = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_RAW, socket.BTPROTO_HCI)
            try:
                s.bind((self.index, HCI_CHANNEL_USER))
                return s
            except OSError as exc:
                s.close()
                if exc.errno != 16 or attempt == 3:  # EBUSY: still up
                    raise
                self._down()
                time.sleep(.4)

    @staticmethod
    def raw_command(s, opcode, payload=b'', timeout=3):
        s.settimeout(timeout)
        s.send(struct.pack('<BHB', 1, opcode, len(payload)) + payload)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            s.settimeout(max(.01, deadline - time.monotonic()))
            event = s.recv(4096)
            if len(event) >= 7 and event[:2] == b'\x04\x0e' and struct.unpack_from('<H', event, 4)[0] == opcode:
                if event[6]:
                    raise AdapterError(f'HCI {opcode:#06x} status {event[6]:#04x}')
                return event[7:]
        raise TimeoutError(f'HCI {opcode:#06x} got no answer')

    # --- Saved state -------------------------------------------------------------------------------------------------
    def saved(self):
        try:
            return json.loads(self.state_file.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return None

    def _save(self, state):
        tmp = self.state_file.with_suffix('.tmp')
        tmp.write_text(json.dumps(state), encoding='utf-8')
        os.replace(tmp, self.state_file)

    def health(self):
        """The adapter as BlueZ sees it, without taking it: {'ok', 'address', 'powered', 'error'}."""
        if not self.exists():
            return dict(ok=False, adapter=self.name, error=f'no adapter {self.name}')
        try:
            address, powered = self.bluez_get('Address'), self.bluez_get('Powered') == 'true'
        except (AdapterError, OSError, subprocess.TimeoutExpired) as exc:
            return dict(ok=False, adapter=self.name, error=str(exc))
        saved = self.saved() or {}
        dirty = bool(saved.get('dirty'))
        ok = powered and not dirty
        error = None
        if dirty:
            error = 'a previous session did not give the adapter back; it will be restored first'
        elif not powered:
            error = (f'{self.name} is powered off in BlueZ. If it stays off, the chip may have hung: check '
                     '`dmesg` for "0x0c03 failed" and restart the host')
        return dict(ok=ok, adapter=self.name, address=address, powered=powered, dirty=dirty, error=error)

    def take(self):
        """Saves the adapter's identity (unless a dirty state from a crashed session is still there) and powers it
        off in BlueZ. Returns the original address."""
        saved = self.saved()
        if saved and saved.get('dirty') and saved.get('address'):
            out(stage='adapter_restoring_previous_session')
            self.restore()
            saved = self.saved()
        address = self.bluez_get('Address')
        alias = self.bluez_get('Alias')
        state = dict(index=self.index, address=address.upper(), alias=alias, dirty=True, since=time.time())
        self._save(state)
        self.bluez_set('Powered', 'boolean', 'false')
        out(stage='adapter_reserved', adapter=self.name)
        return state['address']

    def restore(self):
        """Puts the saved address back and hands the adapter to BlueZ (powered, saved alias, not discoverable)."""
        state = self.saved()
        if not state or not state.get('address'):
            raise AdapterError('no saved adapter state to restore')
        original = state['address']
        for attempt in range(2):
            try:
                self._restore_pass(original, state.get('alias'))
                break
            except AdapterError as exc:
                # BlueZ can keep the cached address of the first Index Added; a second pass refreshes it.
                if attempt or 'verification' not in str(exc):
                    raise
                out(stage='adapter_refreshing_bluez_identity')
        state['dirty'] = False
        state['restored'] = time.time()
        self._save(state)
        if self.marker is not None:
            Path(self.marker).write_text('restored')
        out(stage='adapter_restored', adapter=self.name)

    def _restore_pass(self, original, alias):
        with contextlib.suppress(AdapterError):
            self.bluez_set('Powered', 'boolean', 'false')
        wanted = bytes.fromhex(original.replace(':', ''))[::-1]
        with self.user_socket() as s:
            self.raw_command(s, 0x0c03)
            self.raw_command(s, 0xfc01, wanted)
            self.raw_command(s, 0x0c03)
            if self.raw_command(s, 0x1009) != wanted:
                raise AdapterError('the original adapter address did not come back')
        self.bluez_set('Powered', 'boolean', 'true')
        if alias:
            self.bluez_set('Alias', 'string', alias)
        self.bluez_set('Discoverable', 'boolean', 'false')
        self.bluez_set('Pairable', 'boolean', 'false')
        for _ in range(24):
            try:
                if self.bluez_get('Address').upper() == original:
                    return
            except AdapterError:
                pass
            time.sleep(.25)
        raise AdapterError('BlueZ address verification failed')


class Lease:
    """The data folder's Bluetooth lock. The watchdog inherits the same open file, so the lock outlives the owner
    while the watchdog restores the adapter."""

    def __init__(self, data):
        self.dir = Path(data) / 'bt'
        self.dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.marker = self.dir / f'.restored-{uuid.uuid4().hex}'
        self.file = None

    def __enter__(self):
        self.file = open(self.dir / 'lock', 'a')
        try:
            fcntl.flock(self.file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.file.close()
            raise AdapterError('busy: another Bluetooth session (or its watchdog) holds the adapter') from None
        # Markers of finished sessions (their watchdogs are gone once we hold the lock).
        for old in self.dir.glob('.restored-*'):
            old.unlink(missing_ok=True)
        return self

    def __exit__(self, *args):
        # No LOCK_UN: it would also release the watchdog's inherited copy while it may still be recovering. The marker
        # stays: the watchdog may look at it once more before it exits.
        self.file.close()


def busy(data):
    """True while a session or its watchdog holds the lock."""
    path = Path(data) / 'bt' / 'lock'
    if not path.exists():
        return False
    with open(path, 'a') as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return True
        return False


@contextlib.contextmanager
def radio_session(adapter, data, timeout):
    """Holds the lock, starts the watchdog, takes the adapter; always restores it on the way out."""
    with Lease(data) as lease:
        adapter.marker = lease.marker
        log = open(lease.dir / 'watchdog.log', 'a')
        with log:
            monitor = subprocess.Popen(
                [sys.executable, '-m', 'ps5ctl.bt.radio', '--watchdog', str(os.getpid()), str(lease.file.fileno()),
                 str(lease.marker), str(int(timeout)), str(adapter.index), str(data)],
                pass_fds=(lease.file.fileno(),), stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                start_new_session=True, env=dict(os.environ, PYTHONPATH=os.pathsep.join(sys.path)))
        try:
            adapter.take()
            yield
        finally:
            try:
                adapter.restore()
            except BaseException:
                lease.marker.with_suffix('.recover').touch()  # the watchdog keeps the lock and retries
                raise
            else:
                with contextlib.suppress(subprocess.TimeoutExpired):
                    monitor.wait(timeout=5)


def watchdog(pid, lock_fd, marker, seconds, index, data):
    os.fstat(lock_fd)  # inherited from the owner; kept open through the recovery
    marker = Path(marker)
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if marker.exists():
            return
        if marker.with_suffix('.recover').exists():
            break
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            break
        time.sleep(1)
    try:
        cmd = Path(f'/proc/{pid}/cmdline').read_bytes()
        if b'ps5ctl' in cmd:
            os.kill(pid, signal.SIGTERM)
            time.sleep(4)
            if not marker.exists():
                os.kill(pid, signal.SIGKILL)
    except (ProcessLookupError, FileNotFoundError, PermissionError):
        pass
    adapter = Adapter(data, index)
    if not marker.exists() and (adapter.saved() or {}).get('dirty'):
        adapter.marker = marker
        adapter.restore()


if __name__ == '__main__':
    if len(sys.argv) == 8 and sys.argv[1] == '--watchdog':
        watchdog(int(sys.argv[2]), int(sys.argv[3]), sys.argv[4], int(sys.argv[5]), int(sys.argv[6]), sys.argv[7])
