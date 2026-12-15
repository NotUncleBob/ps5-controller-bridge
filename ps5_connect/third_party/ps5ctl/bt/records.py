"""Controller identities on disk: validation and atomic publication. Never prints or returns key material.

    <data>/controllers/<name>/controller.json   address, type, product_id, paired host, notes
    <data>/controllers/<name>/feature-XX.bin    the reports the emulation answers with
    <data>/controllers/<name>/record.bin        the console's link record for this controller (secret, 0600)
    <data>/controllers/<name>/record.bin.previous

Only `record.bin` is secret: it carries the link key the console shares with that controller.
"""
import hashlib
import json
import os
import re
import shutil
import tempfile
import uuid
from pathlib import Path

from .models import DUALSHOCK4, FEATURE_SIZES, PRODUCT_IDS, controller_type, validate_feature

RECORD_SIZE = 1000
DESCRIPTOR_OFFSET = 256


def validate_name(name):
    if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,31}', name):
        raise ValueError('invalid controller name')
    return name


def validate_mac(mac):
    if not isinstance(mac, str) or not re.fullmatch(r'(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}', mac):
        raise ValueError('invalid Bluetooth address')
    return mac.upper()


def mac_bytes_le(mac):
    return bytes.fromhex(validate_mac(mac).replace(':', ''))[::-1]


def hid_descriptor_end(data, start=0):
    i, depth = start, 0
    while i < len(data):
        b = data[i]
        if b == 0xFE:
            if i + 3 > len(data) or i + 3 + data[i + 1] > len(data):
                raise ValueError('truncated HID long item')
            i += 3 + data[i + 1]
            continue
        size = (0, 1, 2, 4)[b & 3]
        if i + 1 + size > len(data):
            raise ValueError('truncated HID item')
        if b & 0xFC == 0xA0:
            depth += 1
        elif b & 0xFC == 0xC0:
            if depth == 0 or size:
                raise ValueError('invalid HID end of collection')
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1 + size
    raise ValueError('HID descriptor without end of collection')


def validate_record(record, mac):
    """The console's 1000-byte record for `mac`; returns the HID descriptor it stores (needed for SDP)."""
    if len(record) != RECORD_SIZE or record[:6] != mac_bytes_le(mac):
        raise ValueError('link record of the wrong size or for another controller')
    if record[DESCRIPTOR_OFFSET:DESCRIPTOR_OFFSET + 6] != bytes.fromhex('05010905a101'):
        raise ValueError('unrecognised HID descriptor in the link record')
    return record[DESCRIPTOR_OFFSET:hid_descriptor_end(record, DESCRIPTOR_OFFSET)]


def controllers_dir(data):
    return Path(data) / 'controllers'


def controller_dir(data, name):
    return controllers_dir(data) / validate_name(name)


def _write_private(path, data):
    fd, tmp = tempfile.mkstemp(prefix='.tmp-', dir=Path(path).parent)
    try:
        with os.fdopen(fd, 'wb') as f:
            os.chmod(tmp, 0o600)
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def load_info(folder):
    folder = Path(folder)
    native = folder / 'controller.json'
    metadata = native if native.is_file() else folder / 'profile.json'
    if metadata.is_symlink():
        raise ValueError('controller metadata cannot be a link')
    info = json.loads(metadata.read_text(encoding='utf-8'))
    info['address'] = validate_mac(info['address'])
    info['type'] = controller_type(info)
    # Older bridge profiles use the same feature reports and console record
    # under different names. Their DS4 pairing host is stored in report 0x12.
    if metadata.name == 'profile.json' and info['type'] == DUALSHOCK4 and not info.get('paired_host'):
        report = (folder / 'feature-12.bin').read_bytes()
        validate_feature(0x12, report, DUALSHOCK4)
        if report[2:8] != mac_bytes_le(info['address']):
            raise ValueError('bridge feature report belongs to another controller')
        host = report[11:17]
        if host not in (bytes(6), bytes([255]) * 6):
            info['paired_host'] = ':'.join(f'{part:02X}' for part in host[::-1])
    return info


def record_path(folder):
    folder = Path(folder)
    native = folder / 'controller.json'
    return folder / ('record.bin' if native.is_file() else 'bt-controller.bin')


def check_identity(folder, need_record=True):
    """Everything the emulation needs, validated before the adapter is touched. Returns (info, descriptor)."""
    folder = Path(folder)
    info = load_info(folder)
    for report in FEATURE_SIZES[info['type']]:
        validate_feature(report, (folder / f'feature-{report:02x}.bin').read_bytes(), info['type'])
    descriptor = None
    if need_record:
        record = record_path(folder)
        if record.is_symlink():
            raise ValueError('link record cannot be a link')
        if not record.exists():
            raise ValueError('no link record yet: read the key from the console first')
        descriptor = validate_record(record.read_bytes(), info['address'])
    return info, descriptor


def save_identity(data, name, info, features, replace=False):
    """Publishes a new identity (no record yet) atomically; an existing one is kept as <name>.previous-<id>."""
    validate_name(name)
    info = dict(info)
    info['address'] = validate_mac(info['address'])
    kind = controller_type(info)
    if kind == DUALSHOCK4 and info.get('product_id') not in PRODUCT_IDS[DUALSHOCK4]:
        raise ValueError('unsupported DS4 model')
    if set(features) != set(FEATURE_SIZES[kind]):
        raise ValueError('incomplete set of feature reports')
    for report, pdu in features.items():
        validate_feature(report, pdu, kind)
    if kind == DUALSHOCK4:
        address = mac_bytes_le(info['address'])
        if any(features[rid][2:8] != address for rid in (0x12, 0x81)):
            raise ValueError('the feature reports belong to another controller')
    root = controllers_dir(data)
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    target = root / name
    if target.is_symlink():
        raise ValueError('the controller folder cannot be a link')
    stage = Path(tempfile.mkdtemp(prefix=f'.{name}-new-', dir=root))
    backup = None
    try:
        for report, pdu in features.items():
            _write_private(stage / f'feature-{report:02x}.bin', pdu)
        _write_private(stage / 'controller.json', json.dumps(info, indent=1).encode())
        if target.exists():
            if not replace:
                raise ValueError(f'a controller called "{name}" exists already')
            # Same controller again (e.g. a DS4 read once more): keep its record, the console's key did not change.
            old_record = target / 'record.bin'
            try:
                same = load_info(target)['address'] == info['address']
            except (OSError, ValueError, KeyError):
                same = False
            if same and old_record.exists():
                shutil.copy2(old_record, stage / 'record.bin')
            backup = target.with_name(f'.{name}.previous-{uuid.uuid4().hex[:8]}')
            os.replace(target, backup)
        os.replace(stage, target)
    except BaseException:
        if backup is not None and not target.exists():
            os.replace(backup, target)
        raise
    finally:
        if stage.exists():
            shutil.rmtree(stage)
    return dict(name=name, address=info['address'], type=kind, kept_record=(target / 'record.bin').exists())


def install_record(folder, record):
    """Validates the record against the controller's address and installs it, keeping the previous one."""
    folder = Path(folder)
    info = load_info(folder)
    validate_record(record, info['address'])
    target = folder / 'record.bin'
    old = target.read_bytes() if target.exists() else None
    if old is not None:
        _write_private(folder / 'record.bin.previous', old)
    _write_private(target, record)
    # A fingerprint that does not reveal the key: lets the user see "same as before" without exposing anything.
    return dict(bytes=len(record), changed=old != record,
                key_changed=old is not None and old[16:32] != record[16:32],
                fingerprint=hashlib.sha256(b'ps5ctl-record' + record).hexdigest()[:12])


def list_identities(data):
    out = []
    root = controllers_dir(data)
    if not root.is_dir():
        return out
    for folder in sorted(root.iterdir()):
        if folder.name.startswith('.') or not folder.is_dir():
            continue
        try:
            info = load_info(folder)
        except (OSError, ValueError, KeyError):
            continue
        status = folder / 'status.json'
        try:
            last = json.loads(status.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            last = {}
        out.append(dict(name=folder.name, address=info['address'], type=info['type'],
                        product_id=info.get('product_id'), source=info.get('source'),
                        paired_host=info.get('paired_host'), has_record=(folder / 'record.bin').exists(),
                        last_verify=last.get('verify'), last_key=last.get('key')))
    return out


def note_status(data, name, **fields):
    """Remembers the last verify / key read of a controller (no secrets) for the dashboard."""
    path = controller_dir(data, name) / 'status.json'
    try:
        current = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        current = {}
    current.update(fields)
    _write_private(path, json.dumps(current, indent=1).encode())
