"""The SDP records a Sony controller publishes (HID service + PnP), built from the descriptor the console stored."""
from bumble import sdp
from bumble.core import BT_HIDP_PROTOCOL_ID, BT_HUMAN_INTERFACE_DEVICE_SERVICE, BT_L2CAP_PROTOCOL_ID, UUID

VID = 0x054c


def sdp_records(descriptor: bytes, product_id: int) -> dict:
    de = sdp.DataElement
    a = sdp.ServiceAttribute
    hid = [
        a(0, de.unsigned_integer_32(65536)),
        a(1, de.sequence([de.uuid(BT_HUMAN_INTERFACE_DEVICE_SERVICE)])),
        a(4, de.sequence([de.sequence([de.uuid(BT_L2CAP_PROTOCOL_ID), de.unsigned_integer_16(17)]),
                          de.sequence([de.uuid(BT_HIDP_PROTOCOL_ID)])])),
        a(5, de.sequence([de.uuid(UUID.from_16_bits(4098))])),
        a(6, de.sequence([de.unsigned_integer_16(25966), de.unsigned_integer_16(106), de.unsigned_integer_16(256)])),
        a(9, de.sequence([de.sequence([de.uuid(BT_HUMAN_INTERFACE_DEVICE_SERVICE), de.unsigned_integer_16(257)])])),
        a(13, de.sequence([de.sequence([de.sequence([de.uuid(BT_L2CAP_PROTOCOL_ID), de.unsigned_integer_16(19)]),
                                        de.sequence([de.uuid(BT_HIDP_PROTOCOL_ID)])])])),
        a(256, de.text_string(b'Wireless Controller')),
        a(257, de.text_string(b'Game Controller')),
        a(258, de.text_string(b'Sony Interactive Entertainment')),
        a(513, de.unsigned_integer_16(273)),
        a(514, de.unsigned_integer_8(8)),
        a(515, de.unsigned_integer_8(0)),
        a(516, de.boolean(True)),
        a(517, de.boolean(True)),
        a(518, de.sequence([de.sequence([de.unsigned_integer_8(34), de.text_string(descriptor)])])),
        a(519, de.sequence([de.sequence([de.unsigned_integer_16(1033), de.unsigned_integer_16(256)])])),
        a(523, de.unsigned_integer_16(256)),
        a(524, de.unsigned_integer_16(3200)),
        a(525, de.boolean(False)),
        a(526, de.boolean(False)),
    ]
    pnp = [
        a(0, de.unsigned_integer_32(65537)),
        a(1, de.sequence([de.uuid(UUID.from_16_bits(4608))])),
        a(5, de.sequence([de.uuid(UUID.from_16_bits(4098))])),
        a(512, de.unsigned_integer_16(259)),
        a(513, de.unsigned_integer_16(VID)),
        a(514, de.unsigned_integer_16(product_id)),
        a(515, de.unsigned_integer_16(256)),
        a(516, de.boolean(True)),
        a(517, de.unsigned_integer_16(2)),
    ]
    return {65536: hid, 65537: pnp}
