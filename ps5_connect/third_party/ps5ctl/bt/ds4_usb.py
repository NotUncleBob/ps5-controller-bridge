"""Preparing a DualShock 4 from a USB cable on Linux, read-only.

GET_FEATURE 0x02 (calibration), 0xA3 (firmware), 0x12 and 0x81 (identity: its address and its paired host's) through
hidraw or, when the container cannot open hidraw, USB HID GET_REPORT. No SET_FEATURE: the controller's pairing with
the console and its key stay as they are. The USB fallback temporarily detaches the kernel HID driver and restores it.
Measured 2026-11-14: a DS4 (054C:05C4) on the Home Assistant Pi gave reports byte-identical to a Windows capture.
"""
import errno
import fcntl
import os
from pathlib import Path

from .models import DUALSHOCK4, PRODUCT_IDS, ds4_features

SIZES = [(0x02, 37), (0xA3, 49), (0x12, 16), (0x81, 7)]


def _hidiocgfeature(length):
    return (3 << 30) | (length << 16) | (ord('H') << 8) | 0x07


def find():
    """[(device node, product id)] of Sony DS4s plugged in over USB (HID bus 0003)."""
    found = []
    for node in sorted(Path('/sys/class/hidraw').glob('hidraw*')):
        try:
            uevent = (node / 'device' / 'uevent').read_text()
        except OSError:
            continue
        hid_id = next((x.split('=', 1)[1] for x in uevent.splitlines() if x.startswith('HID_ID=')), '')
        parts = hid_id.split(':')
        if (len(parts) == 3 and int(parts[0], 16) == 3 and int(parts[1], 16) == 0x054C
                and int(parts[2], 16) in PRODUCT_IDS[DUALSHOCK4]):
            found.append((Path('/dev') / node.name, int(parts[2], 16)))
    return found


def _read_hidraw(fd):
    reports = {}
    for rid, length in SIZES:
        buf = bytearray(length)
        buf[0] = rid
        try:
            fcntl.ioctl(fd, _hidiocgfeature(length), buf, True)
        except OSError as exc:
            if rid == 0x81:
                continue  # optional: derived from 0x12
            raise ValueError(f'cannot read report {rid:#04x}: {exc.strerror}') from exc
        reports[rid] = b'\xa3' + bytes(buf)
    return reports


def _read_usb(product):
    """Use the mapped USB bus when a container's device policy blocks hidraw."""
    try:
        import usb.core
        import usb.util
    except ImportError as exc:
        raise ValueError('USB HID access needs PyUSB when hidraw is blocked') from exc

    devices = list(usb.core.find(find_all=True, idVendor=0x054c, idProduct=product))
    if len(devices) != 1:
        raise ValueError(f'USB bus has {len(devices)} matching DualShock 4 devices, expected one')
    device = devices[0]
    interface = 0  # DS4 USB HID interface, for both 05C4 and 09CC
    detached = False
    claimed = False
    try:
        if device.is_kernel_driver_active(interface):
            device.detach_kernel_driver(interface)
            detached = True
        usb.util.claim_interface(device, interface)
        claimed = True
        reports = {}
        for rid, length in SIZES:
            try:
                report = bytes(device.ctrl_transfer(0xa1, 0x01, 0x0300 | rid, interface,
                                                    length, timeout=1500))
            except usb.core.USBError as exc:
                if rid == 0x81:
                    continue
                raise ValueError(f'cannot read USB report {rid:#04x}: {exc}') from exc
            if len(report) != length or report[0] != rid:
                raise ValueError(f'USB report {rid:#04x} has an unexpected length or ID')
            reports[rid] = b'\xa3' + report
        return reports
    except usb.core.USBError as exc:
        raise ValueError(f'cannot access the DualShock 4 USB interface: {exc}') from exc
    finally:
        try:
            if claimed:
                usb.util.release_interface(device, interface)
        finally:
            try:
                if detached:
                    device.attach_kernel_driver(interface)
            finally:
                usb.util.dispose_resources(device)


def read():
    """Returns (info, features) for the one DS4 plugged in; raises ValueError with a plain message otherwise."""
    pads = find()
    if len(pads) != 1:
        raise ValueError(f'plug exactly one DualShock 4 in with a USB cable (found {len(pads)})')
    node, product = pads[0]
    try:
        fd = os.open(node, os.O_RDWR)
    except OSError as exc:
        if exc.errno in (errno.EPERM, errno.EACCES, errno.ENOENT):
            reports = _read_usb(product)
        else:
            raise ValueError(f'cannot open {node}: {exc.strerror}') from exc
    else:
        try:
            reports = _read_hidraw(fd)
        finally:
            os.close(fd)
    address, host, features = ds4_features(reports)
    info = dict(address=address, name='Wireless Controller', type=DUALSHOCK4, product_id=product, source='usb',
                paired_host=host)
    return info, features
