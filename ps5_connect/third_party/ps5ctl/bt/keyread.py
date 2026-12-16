"""Reading a controller's current link record from the console (needs the jailbreak's ELF loader).

The read-only probe (ps5ctl/probe/bt_record_probe.c) gets a one-time request stamped into its copy: nonce, controller
address and a TCP port. It is sent to the ELF loader (port 9021 by default); it reads the console's Bluetooth registry,
listens once on that port and sends back a JSON header plus the 1000-byte record. Nothing is written on the console.
"""
import json
import re
import secrets
import socket
import time
from importlib import resources

from .. import loader
from .records import install_record, load_info, note_status, controller_dir, validate_record

STAMP_RE = re.compile(rb'PS5CTL_REQ:0{32}:0{12}:0{5}')
DEFAULT_LOADER_PORT = 9021
DEFAULT_PROBE_PORT = 9055


class KeyReadError(RuntimeError):
    pass


def probe_elf():
    return resources.files('ps5ctl.probe').joinpath('bt_record_probe.elf').read_bytes()


def stamped(elf, nonce, mac, port):
    if len(STAMP_RE.findall(elf)) != 1:
        raise KeyReadError('the probe ELF has no request slot (rebuild ps5ctl/probe)')
    stamp = f'PS5CTL_REQ:{nonce}:{mac.replace(":", "").upper()}:{port:05d}'.encode()
    return STAMP_RE.sub(stamp, elf, count=1)


def loader_answers(ip, port=DEFAULT_LOADER_PORT, timeout=3):
    try:
        return loader.probe(ip, port, connect_timeout=timeout, reply_timeout=timeout) == 'healthy'
    except loader.LoaderError:
        return False


def _receive(ip, port, deadline):
    last = None
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((ip, port), timeout=3) as s:
                s.settimeout(10)
                data = b''
                while True:
                    chunk = s.recv(4096)
                    if not chunk:
                        return data
                    data += chunk
                    if len(data) > 8192:
                        raise KeyReadError('the probe sent more than expected')
        except OSError as exc:
            last = exc
            time.sleep(.5)
    raise KeyReadError(f'the probe never answered on port {port} ({last})')


def read_record(ip, mac, loader_port=DEFAULT_LOADER_PORT, probe_port=DEFAULT_PROBE_PORT):
    """Returns (record bytes, header dict). Raises KeyReadError with a plain explanation."""
    if not loader_answers(ip, loader_port):
        raise KeyReadError(f'the console has no jailbreak loaded right now (its ELF loader on port {loader_port} '
                           'does not answer). Load the jailbreak and try again.')
    nonce = secrets.token_hex(16)
    elf = stamped(probe_elf(), nonce, mac, probe_port)
    with socket.create_connection((ip, loader_port), timeout=10) as s:
        s.sendall(elf)
    data = _receive(ip, probe_port, time.monotonic() + 20)
    head, sep, record = data.partition(b'\n')
    try:
        header = json.loads(head)
    except ValueError as exc:
        raise KeyReadError('the probe answered something unreadable') from exc
    if not sep or header.get('request') != nonce or header.get('target') != mac.replace(':', '').upper():
        raise KeyReadError('the answer does not belong to this request')
    if header.get('error') == 'not_found':
        raise KeyReadError(f'the console has no pairing with {mac}: pair the controller with the console first')
    if not header.get('ok') or header.get('matching') != 1 or len(record) != 1000:
        raise KeyReadError(f'the probe did not return a single complete record ({header.get("error")})')
    validate_record(record, mac)
    return record, header


def refresh(data, name, ip, loader_port=DEFAULT_LOADER_PORT, probe_port=DEFAULT_PROBE_PORT):
    """Reads the current record of controller `name` and installs it. Returns a summary without secrets."""
    folder = controller_dir(data, name)
    info = load_info(folder)
    record, header = read_record(ip, info['address'], loader_port, probe_port)
    result = install_record(folder, record)
    result.update(slot=header.get('slot'), controller=name, address=info['address'])
    note_status(data, name, key=dict(at=time.time(), slot=header.get('slot'), changed=result['changed'],
                                     key_changed=result['key_changed']))
    return result
