"""Offline validation and exclusive radio ownership. Never log bond material."""
import asyncio
import contextlib
import os
from pathlib import Path
import re
import subprocess
import sys
import uuid

LAB = Path(os.environ.get('PS5_BRIDGE_STATE_DIR', '/var/lib/ps5-controller-bridge'))


def validate_mac(value):
    if not isinstance(value, str) or not re.fullmatch(r'(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}', value):
        raise ValueError('Invalid Bluetooth address')
    if value.upper() in ('00:00:00:00:00:00', 'FF:FF:FF:FF:FF:FF'):
        raise ValueError('Invalid Bluetooth address')
    return value.upper()


def hid_descriptor_end(data, start=0):
    i, depth = start, 0
    while i < len(data):
        item = data[i]
        if item == 0xfe:
            if i + 3 > len(data) or i + 3 + data[i + 1] > len(data):
                raise ValueError('Truncated HID long item')
            i += 3 + data[i + 1]
            continue
        size = (0, 1, 2, 4)[item & 3]
        if i + 1 + size > len(data):
            raise ValueError('Truncated HID item')
        if item & 0xfc == 0xa0:
            depth += 1
        elif item & 0xfc == 0xc0:
            if not depth or size:
                raise ValueError('Invalid HID collection end')
            depth -= 1
            if not depth:
                return i + 1
        i += 1 + size
    raise ValueError('Unclosed HID collection')


def validate_record(record, mac):
    mac = validate_mac(mac)
    if len(record) != 1000 or record[:6] != bytes.fromhex(mac.replace(':', ''))[::-1]:
        raise ValueError('Registry record size or controller identity mismatch')
    if record[256:262] != bytes.fromhex('05010905a101'):
        raise ValueError('Unrecognized HID descriptor')
    return record[256:hid_descriptor_end(record, 256)]


class RadioLease:
    """The watchdog inherits this same open description and retains flock."""
    def __init__(self):
        self.root = LAB
        self.marker = LAB / ('.restored-' + uuid.uuid4().hex)

    def __enter__(self):
        import fcntl
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        if self.root.is_symlink() or self.root.stat().st_uid != os.getuid() or self.root.stat().st_mode & 0o077:
            raise ValueError('State directory must be owned by this user with mode 0700')
        fd = os.open(self.root / '.radio.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        self.file = os.fdopen(fd, 'a')
        try:
            fcntl.flock(self.file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.file.close()
            raise RuntimeError('Radio is owned by another session or its recovery watchdog') from None
        return self

    def __exit__(self, *args):
        self.file.close()  # LOCK_UN would also release the watchdog's inherited lock.


@contextlib.contextmanager
def radio_session(lab, timeout=100):
    with RadioLease() as lease:
        lab.DONE = lease.marker
        lab.prepare_restore()
        environment = dict(os.environ, PS5_BRIDGE_RESTORE=lab.restore_snapshot())
        fd = os.open(lease.root / 'watchdog.log', os.O_CREAT | os.O_APPEND | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, 'a') as log:
            monitor = subprocess.Popen(
                [sys.executable, lab.__file__, '--watchdog', str(os.getpid()),
                 str(lease.file.fileno()), str(lease.marker), str(timeout)],
                env=environment, pass_fds=(lease.file.fileno(),), stdin=subprocess.DEVNULL,
                stdout=log, stderr=log, start_new_session=True)
        try:
            yield
        finally:
            try:
                lab.restore()
            except BaseException:
                lease.marker.with_suffix('.recover').touch(mode=0o600)
                raise
            else:
                monitor.wait(timeout=6)


async def connect_or_accept(connect, existing, incoming, errors, target, timeout=5):
    def matching(connection):
        return connection is not None and str(connection.peer_address).split('/')[0].upper() == target.upper()
    connection = existing()
    if matching(connection):
        return connection
    try:
        connection = await connect()
        if not matching(connection):
            raise RuntimeError('Unexpected outgoing peer')
        return connection
    except errors as exc:
        if getattr(exc, 'error_code', None) != 0x0b:
            raise
        connection = existing()
        if matching(connection):
            return connection
        connection = await asyncio.wait_for(asyncio.shield(incoming), timeout)
        if not matching(connection):
            raise RuntimeError('Unexpected incoming peer')
        return connection
