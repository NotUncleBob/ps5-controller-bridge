"""Pure controller reports: no USB, sockets or bonding keys."""
import struct
import time
import zlib

FEATURE_SIZES = {
    'dualsense': {5: 42, 9: 21, 11: 43, 32: 65},
    'dualshock4': {2: 38, 5: 42, 6: 54, 0xa3: 50, 0x12: 17, 0x81: 8},
}


def controller_type(info):
    kind = info.get('type', 'dualsense')
    if kind not in FEATURE_SIZES:
        raise ValueError('Unsupported controller type')
    return kind


def validate_feature(report, pdu, kind='dualsense'):
    sizes = FEATURE_SIZES.get(kind)
    if sizes is None or report not in sizes or len(pdu) != sizes[report] or pdu[:2] != bytes([0xa3, report]):
        raise ValueError('Invalid HIDP feature header or length')
    if kind == 'dualshock4' and report in (5, 6):
        if int.from_bytes(pdu[-4:], 'little') != zlib.crc32(pdu[:-4]) & 0xffffffff:
            raise ValueError('Invalid DS4 feature CRC')


def ds4_features(usb):
    """Derive 0x05/06 by reordering calibration and adding CRC; never re-pair."""
    for report in (2, 0xa3, 0x12):
        validate_feature(report, usb[report], 'dualshock4')
    address = usb[0x12][2:8]
    if address in (bytes(6), bytes([255]) * 6):
        raise ValueError('Invalid DS4 identity')
    if 0x81 in usb:
        validate_feature(0x81, usb[0x81], 'dualshock4')
        if usb[0x81][2:8] != address:
            raise ValueError('DS4 identity reports disagree')
    calibration = bytearray(usb[2][1:])
    calibration[0] = 5
    for dest, src in [(7, 7), (9, 11), (11, 15), (13, 9), (15, 13), (17, 17)]:
        calibration[dest:dest+2] = usb[2][src+1:src+3]
    calibration += struct.pack('<I', zlib.crc32(b'\xa3' + calibration) & 0xffffffff)
    firmware = bytearray(usb[0xa3][1:])
    firmware[0] = 6
    firmware += struct.pack('<I', zlib.crc32(b'\xa3' + firmware) & 0xffffffff)
    features = dict(usb)
    features.update({5: b'\xa3' + calibration, 6: b'\xa3' + firmware})
    features.setdefault(0x81, b'\xa3\x81' + address)
    for report, pdu in features.items():
        validate_feature(report, pdu, 'dualshock4')
    return ':'.join(f'{v:02X}' for v in address[::-1]), features


def ds4_input(seq, full, b0=8, b1=0, b2=0, timestamp=None):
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
