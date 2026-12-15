"""Controller models and their reports. Pure functions: no Bumble, no USB, no sockets, no link keys.

Measured on a PS5 Pro (10.20), 2026-11-14:
- DualSense: the console reads features 0x05 (calibration), 0x09 (pairing), 0x0B and 0x20 (firmware), moves the
  controller to its second radio ("C2") and accepts full 0x31 input reports there.
- DualShock 4: everything stays on the first link; the console reads 0x06 (firmware) before 0x02/0x05 (calibration)
  and then accepts 0x11 input reports.
"""
import struct
import time
import zlib

DUALSENSE = 'dualsense'
DUALSHOCK4 = 'dualshock4'

# Feature reports the emulation must be able to answer, with their size including the HIDP header (0xA3 + id).
FEATURE_SIZES = {
    DUALSENSE: {5: 42, 9: 21, 11: 43, 32: 65},
    DUALSHOCK4: {2: 38, 5: 42, 6: 54, 0xa3: 50, 0x12: 17, 0x81: 8},
}
PRODUCT_IDS = {DUALSENSE: (0x0ce6,), DUALSHOCK4: (0x05c4, 0x09cc)}
DEFAULT_PRODUCT = {DUALSENSE: 0x0ce6, DUALSHOCK4: 0x05c4}
# How long the console keeps accepting buttons after the link opens (measured: ~24 s DualSense, ~33 s DS4), minus a
# safety margin. A sequence that does not fit is refused before anything is sent.
INPUT_WINDOW = {DUALSENSE: 22.0, DUALSHOCK4: 30.0}
DISPLAY_NAME = {DUALSENSE: 'DualSense', DUALSHOCK4: 'DualShock 4'}


def controller_type(info):
    kind = info.get('type', DUALSENSE)
    if kind not in FEATURE_SIZES:
        raise ValueError(f'unsupported controller type: {kind}')
    return kind


def validate_feature(report, pdu, kind=DUALSENSE):
    sizes = FEATURE_SIZES.get(kind)
    if sizes is None or report not in sizes or len(pdu) != sizes[report] or pdu[:2] != bytes([0xa3, report]):
        raise ValueError(f'feature report {report:#04x}: wrong header or length')
    if kind == DUALSHOCK4 and report in (5, 6):
        if int.from_bytes(pdu[-4:], 'little') != zlib.crc32(pdu[:-4]) & 0xffffffff:
            raise ValueError(f'feature report {report:#04x}: wrong CRC')


def mac_text(little_endian):
    return ':'.join(f'{v:02X}' for v in bytes(little_endian)[::-1])


def ds4_features(usb):
    """From the reports a DS4 gives over USB (0x02, 0xA3, 0x12, optional 0x81), the set it gives over Bluetooth.

    0x05 is the calibration reordered for Bluetooth plus a CRC, 0x06 the firmware report plus a CRC. Nothing is ever
    written to the controller (no SET_FEATURE), so its pairing with the console is kept.
    Returns (controller address, paired host address or None, features).
    """
    for report in (2, 0xa3, 0x12):
        validate_feature(report, usb[report], DUALSHOCK4)
    address = usb[0x12][2:8]
    if address in (bytes(6), bytes([255]) * 6):
        raise ValueError('the DS4 did not report a valid address')
    host = usb[0x12][11:17]
    if 0x81 in usb:
        validate_feature(0x81, usb[0x81], DUALSHOCK4)
        if usb[0x81][2:8] != address:
            raise ValueError('the DS4 identity reports do not match')
    calibration = bytearray(usb[2][1:])
    calibration[0] = 5
    for dest, src in [(7, 7), (9, 11), (11, 15), (13, 9), (15, 13), (17, 17)]:
        calibration[dest:dest + 2] = usb[2][src + 1:src + 3]
    calibration += struct.pack('<I', zlib.crc32(b'\xa3' + calibration) & 0xffffffff)
    firmware = bytearray(usb[0xa3][1:])
    firmware[0] = 6
    firmware += struct.pack('<I', zlib.crc32(b'\xa3' + firmware) & 0xffffffff)
    features = dict(usb)
    features.update({5: b'\xa3' + calibration, 6: b'\xa3' + firmware})
    features.setdefault(0x81, b'\xa3\x81' + address)
    for report, pdu in features.items():
        validate_feature(report, pdu, DUALSHOCK4)
    paired_host = None if host in (bytes(6), bytes([255]) * 6) else mac_text(host)
    return mac_text(address), paired_host, features


def ds4_input(seq, full, b0=8, b1=0, b2=0, timestamp=None):
    """A DS4 input report: the short 0x01 before the console switched it to full mode, 0x11 after."""
    if not full:
        return bytes([1, 128, 128, 128, 128, b0, b1, (b2 & 3) | ((seq & 63) << 2), 0, 0])
    packet = bytearray(78)
    packet[:3] = b'\x11\xc0\x00'
    packet[3:7] = bytes([128] * 4)
    packet[7], packet[8], packet[9] = b0, b1, (b2 & 3) | ((seq & 63) << 2)
    timestamp = time.monotonic() if timestamp is None else timestamp
    struct.pack_into('<H', packet, 12, int(timestamp * 187500) & 0xffff)
    struct.pack_into('<h', packet, 25, 8192)
    packet[32] = 10
    packet[-4:] = struct.pack('<I', zlib.crc32(b'\xa1' + packet[:-4]) & 0xffffffff)
    return bytes(packet)


def dualsense_input(seq, full, b0=8, b1=0, b2=0, timestamp=None):
    """A DualSense input report: the short 0x01 before calibration, the full 0x31 (with CRC) after."""
    if not full:
        return bytes([1, 128, 128, 128, 128, b0, b1, (b2 & 3) | ((seq & 63) << 2), 0, 0])
    body = bytearray(63)
    body[:4] = bytes([128] * 4)
    body[6] = seq & 63
    body[7], body[8], body[9] = b0, b1, b2
    timestamp = time.monotonic() if timestamp is None else timestamp
    struct.pack_into('<I', body, 27, int(timestamp * 3000000) & 0xffffffff)
    body[52] = 0x15
    packet = bytearray([0x31, ((seq & 15) << 4) | 1]) + body + bytes(9)
    packet += struct.pack('<I', zlib.crc32(b'\xa1' + packet) & 0xffffffff)
    return bytes(packet)


# --- Button sequences ---------------------------------------------------------------------------------------------
# Tokens separated by spaces: [Nx]button[:hold_ms] or wait:ms. Each press is held hold_ms (default 100) and followed by
# GAP_MS released.
FACE = {'square': (0, 0x10), 'cross': (0, 0x20), 'x': (0, 0x20), 'circle': (0, 0x40), 'o': (0, 0x40),
        'triangle': (0, 0x80), 'l1': (1, 0x01), 'r1': (1, 0x02), 'l2': (1, 0x04), 'r2': (1, 0x08),
        'create': (1, 0x10), 'share': (1, 0x10), 'options': (1, 0x20), 'l3': (1, 0x40), 'r3': (1, 0x80),
        'ps': (2, 0x01), 'touchpad': (2, 0x02)}
HAT = {'up': 0, 'right': 2, 'down': 4, 'left': 6}
TAP_MS = 100
GAP_MS = 250


def parse_sequence(text):
    steps = []
    for tok in text.lower().split():
        if tok.startswith('wait:'):
            steps.append(('wait', None, int(tok[5:])))
            continue
        n = 1
        head, sep, rest = tok.partition('x')
        if sep and head.isdigit() and rest:
            n, tok = int(head), rest
        name, _, hold = tok.partition(':')
        if name not in FACE and name not in HAT:
            raise ValueError(f'unknown button: {name}')
        hold_ms = int(hold) if hold else TAP_MS
        if not 20 <= hold_ms <= 5000 or not 1 <= n <= 30:
            raise ValueError(f'out of range: {tok}')
        steps += [('press', name, hold_ms)] * n
    if not steps:
        raise ValueError('empty sequence')
    return steps


def plan_seconds(steps):
    return sum(ms if kind == 'wait' else ms + GAP_MS for kind, _, ms in steps) / 1000


def button_state(name):
    state = [8, 0, 0]
    if name in HAT:
        state[0] = HAT[name]
    else:
        idx, bit = FACE[name]
        state[idx] |= bit
    return tuple(state)
