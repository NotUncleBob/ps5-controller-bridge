"""Read-only DS4 USB capture on Windows. Importing opens no devices."""
from pathlib import Path
import json
import os
from bt_models import ds4_features


def load_capture(folder):
    folder = Path(folder)
    reports = {rid: (folder / f'feature-{rid:02x}-usb.bin').read_bytes() for rid in (2, 0xa3, 0x12)}
    if (folder / 'feature-81-usb.bin').exists():
        reports[0x81] = (folder / 'feature-81-usb.bin').read_bytes()
    info = json.loads((folder / 'metadata.json').read_text(encoding='utf-8'))
    return prepare(info, reports)


def prepare(info, reports):
    if info.get('vendor') != 0x054c or info.get('product') not in (0x05c4, 0x09cc):
        raise ValueError('Capture does not identify a supported Sony DualShock 4')
    address, features = ds4_features(reports)
    return dict(address=address, name='Wireless Controller', type='dualshock4',
                product_id=info['product'], capture_transport='usb',
                derived_features=['0x05', '0x06'] + ([] if 0x81 in reports else ['0x81'])), features


def capture():
    """GetFeature only: no host, key or firmware writes."""
    if os.name != 'nt':
        raise RuntimeError('USB capture requires Windows; use import-ds4 for an existing capture')
    import ctypes as c
    from ctypes import wintypes as w
    hid = c.WinDLL('hid', use_last_error=True)
    setup = c.WinDLL('setupapi', use_last_error=True)
    kernel = c.WinDLL('kernel32', use_last_error=True)

    class GUID(c.Structure):
        _fields_ = [('a', w.DWORD), ('b', w.WORD), ('d', w.WORD), ('tail', c.c_ubyte * 8)]
    class INTERFACE(c.Structure):
        _fields_ = [('size', w.DWORD), ('guid', GUID), ('flags', w.DWORD), ('reserved', c.c_void_p)]
    class ATTR(c.Structure):
        _fields_ = [('size', w.ULONG), ('vendor', w.USHORT), ('product', w.USHORT), ('version', w.USHORT)]

    setup.SetupDiGetClassDevsW.restype = w.HANDLE
    setup.SetupDiGetClassDevsW.argtypes = [c.POINTER(GUID), w.LPCWSTR, w.HWND, w.DWORD]
    setup.SetupDiEnumDeviceInterfaces.argtypes = [w.HANDLE, c.c_void_p, c.POINTER(GUID), w.DWORD, c.POINTER(INTERFACE)]
    setup.SetupDiGetDeviceInterfaceDetailW.argtypes = [w.HANDLE, c.POINTER(INTERFACE), c.c_void_p, w.DWORD, c.POINTER(w.DWORD), c.c_void_p]
    setup.SetupDiDestroyDeviceInfoList.argtypes = [w.HANDLE]
    kernel.CreateFileW.restype = w.HANDLE
    kernel.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, c.c_void_p, w.DWORD, w.DWORD, w.HANDLE]
    kernel.CloseHandle.argtypes = [w.HANDLE]
    hid.HidD_GetAttributes.argtypes = [w.HANDLE, c.POINTER(ATTR)]
    hid.HidD_GetFeature.argtypes = [w.HANDLE, c.c_void_p, w.ULONG]
    hid.HidD_GetPreparsedData.argtypes = [w.HANDLE, c.POINTER(c.c_void_p)]
    hid.HidD_FreePreparsedData.argtypes = [c.c_void_p]
    hid.HidP_GetCaps.argtypes = [c.c_void_p, c.c_void_p]
    hid.HidD_GetHidGuid.argtypes = [c.POINTER(GUID)]
    hid.HidD_GetHidGuid.restype = None
    for function in (hid.HidD_GetAttributes, hid.HidD_GetFeature, hid.HidD_GetPreparsedData, hid.HidD_FreePreparsedData):
        function.restype = c.c_ubyte  # HID BOOLEAN is one byte.
    guid = GUID()
    hid.HidD_GetHidGuid(c.byref(guid))
    devices = setup.SetupDiGetClassDevsW(c.byref(guid), None, None, 0x12)
    invalid = c.c_void_p(-1).value
    if devices == invalid:
        raise c.WinError(c.get_last_error())
    matches = []
    try:
        index = 0
        while True:
            entry = INTERFACE()
            entry.size = c.sizeof(entry)
            if not setup.SetupDiEnumDeviceInterfaces(devices, None, c.byref(guid), index, c.byref(entry)):
                if c.get_last_error() != 259:
                    raise c.WinError(c.get_last_error())
                break
            index += 1
            required = w.DWORD()
            setup.SetupDiGetDeviceInterfaceDetailW(devices, c.byref(entry), None, 0, c.byref(required), None)
            detail = c.create_string_buffer(required.value)
            c.cast(detail, c.POINTER(w.DWORD))[0] = 8 if c.sizeof(c.c_void_p) == 8 else 6
            if setup.SetupDiGetDeviceInterfaceDetailW(devices, c.byref(entry), detail, required.value, None, None):
                path = c.wstring_at(c.addressof(detail) + 4)
                if any(f'vid_054c&pid_{pid:04x}' in path.lower() for pid in (0x05c4, 0x09cc)):
                    matches.append(path)
    finally:
        setup.SetupDiDestroyDeviceInfoList(devices)
    if len(matches) != 1:
        raise ValueError(f'Connect exactly one supported DS4 by USB; found {len(matches)} interfaces')
    handle = kernel.CreateFileW(matches[0], 0, 3, None, 3, 0, None)
    if handle == invalid:
        raise c.WinError(c.get_last_error())
    try:
        attributes = ATTR()
        attributes.size = c.sizeof(attributes)
        if not hid.HidD_GetAttributes(handle, c.byref(attributes)):
            raise c.WinError(c.get_last_error())
        preparsed = c.c_void_p()
        if not hid.HidD_GetPreparsedData(handle, c.byref(preparsed)):
            raise c.WinError(c.get_last_error())
        try:
            caps = c.create_string_buffer(64)
            if hid.HidP_GetCaps(preparsed, caps) != 0x110000:
                raise RuntimeError('Could not read DS4 HID capabilities')
            maximum = int.from_bytes(caps.raw[8:10], 'little')
        finally:
            hid.HidD_FreePreparsedData(preparsed)
        reports = {}
        for rid, size in [(2, 37), (0xa3, 49), (0x12, 16), (0x81, 7)]:
            buffer = c.create_string_buffer(max(maximum, size))
            buffer[0] = bytes([rid])
            if hid.HidD_GetFeature(handle, buffer, len(buffer)):
                reports[rid] = b'\xa3' + buffer.raw[:size]
            elif rid != 0x81:
                raise RuntimeError(f'Could not read DS4 report {rid:#x}; Windows error {c.get_last_error()}')
        return prepare(dict(vendor=attributes.vendor, product=attributes.product), reports)
    finally:
        kernel.CloseHandle(handle)
