"""Synthetic fixtures, fake HID and subprocesses. No hardware access."""
import ast
import asyncio
import contextlib
import io
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bridge
import bt_common
import bt_models
import ds4_usb
import prepare_probe
from sequence import parse_sequence, plan_seconds

MAC = 'AA:BB:CC:DD:EE:01'


def reports():
    address = bytes.fromhex('01EEDDCCBBAA')
    return {2:b'\xa3\x02'+bytes(range(36)), 0xa3:b'\xa3\xa3'+bytes(range(48)),
            0x12:b'\xa3\x12'+address+bytes(9), 0x81:b'\xa3\x81'+address}


def record(length=364):
    data = bytearray(1000)
    data[:6] = bytes.fromhex('01EEDDCCBBAA')
    data[256:256+length] = bytes.fromhex('05010905a101') + bytes(length-7) + b'\xc0'
    return bytes(data)


class Formats(unittest.TestCase):
    def test_calibration_reorders_distinct_signed_endpoints(self):
        data = reports()
        raw = bytearray(data[2])
        for offset, value in zip((7,9,11,13,15,17), (123,-123,456,-456,789,-789)):
            struct.pack_into('<h', raw, offset+1, value)
        data[2] = bytes(raw)
        mac, features = bt_models.ds4_features(data)
        self.assertEqual(mac, MAC)
        # BT endpoint order is pitch+/-, yaw+/-, roll+/-.
        self.assertEqual([struct.unpack_from('<h', features[5], i+1)[0] for i in (7,9,11,13,15,17)],
                         [123,456,789,-123,-456,-789])
        self.assertEqual(features[6][2:-4], data[0xa3][2:])
        for rid, pdu in features.items():
            bt_models.validate_feature(rid, pdu, 'dualshock4')

    def test_crc_corruption_header_and_truncation_are_rejected(self):
        _, features = bt_models.ds4_features(reports())
        for rid in (5,6):
            corrupt = bytearray(features[rid]); corrupt[3] ^= 1
            for data in (corrupt, features[rid][:-1], b'\x00'+features[rid][1:]):
                with self.assertRaises(ValueError): bt_models.validate_feature(rid, data, 'dualshock4')

    def test_identity_mismatch_and_missing_optional_81(self):
        data = reports(); data[0x81] = b'\xa3\x81'+bytes(6)
        with self.assertRaises(ValueError): bt_models.ds4_features(data)
        del data[0x81]
        info, features = ds4_usb.prepare({'vendor':0x54c, 'product':0x5c4}, data)
        self.assertIn('0x81', info['derived_features'])
        self.assertEqual(features[0x81], reports()[0x81])

    def test_button_counter_timestamp_crc_and_release(self):
        packet = bt_models.ds4_input(65, True, 0x28, 0x10, 1, timestamp=2)
        self.assertEqual(len(packet), 78)
        self.assertEqual(packet[:3], b'\x11\xc0\x00')
        self.assertEqual(packet[7:10], bytes((0x28,0x10,5)))
        self.assertEqual(struct.unpack_from('<H', packet, 12)[0], 375000 & 65535)
        self.assertEqual(packet[-4:], struct.pack('<I', zlib.crc32(b'\xa1'+packet[:-4])))
        released = bt_models.ds4_input(2, True, timestamp=2)
        self.assertEqual((released[7], released[8], released[9]&3), (8,0,0))
        self.assertEqual(len(bt_models.ds4_input(0, False)), 10)

    def test_descriptor_lengths_nested_collections_and_long_items(self):
        for length in (312,320,364):
            self.assertEqual(len(bt_common.validate_record(record(length), MAC)), length)
        data = bytes.fromhex('a101a102fe02ffc0c0c0c0')
        self.assertEqual(bt_common.hid_descriptor_end(data), 11)
        for data in (b'\xa1', b'\xa1\x01', b'\xc0', b'\xfe\x05\x01', b'\xa1\x01\xc1\x00'):
            with self.assertRaises(ValueError): bt_common.hid_descriptor_end(data)
        with self.assertRaises(ValueError): bt_common.validate_record(record()[:-1], MAC)
        with self.assertRaises(ValueError): bt_common.validate_record(record(), 'AA:BB:CC:DD:EE:02')

    def test_sequence_bounds_before_any_runtime_import(self):
        steps = parse_sequence('ps wait:650 x wait:650 2xleft 2xright')
        self.assertEqual(len(steps), 8)
        self.assertAlmostEqual(plan_seconds(steps), 3.4)
        for text in ('0xx', '99xx', 'x:-1', 'wait:-1', 'x:2001', '50xx 50xx', 'wait:20001', 'bogus'):
            with self.assertRaises(ValueError): parse_sequence(text)
        self.assertNotIn('bumble', sys.modules)

    def test_probe_stamping_rejects_stale_or_ambiguous_source(self):
        elf = b'\x7fELF'+prepare_probe.STAMP
        self.assertNotIn(prepare_probe.STAMP, prepare_probe.stamp_probe(elf, '1'*32))
        for data, request in ((elf+elf, '1'*32), (elf,'../'), (b'bad','1'*32)):
            with self.assertRaises(ValueError): prepare_probe.stamp_probe(data, request)


class ProfileFiles(unittest.TestCase):
    def test_publication_rolls_back_after_midway_rename_failure(self):
        info, features = ds4_usb.prepare({'vendor':0x54c,'product':0x5c4}, reports())
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)/'pad'
            original = os.replace
            calls = []
            def replace(source, target):
                calls.append(target)
                if len(calls) == 2: raise OSError('injected')
                return original(source, target)
            with patch.object(bridge.os, 'replace', side_effect=replace), self.assertRaises(OSError):
                bridge.save_profile(root, info, features)
            self.assertFalse(root.exists())
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_round_trip_dry_run_refuses_record_replacement_and_never_logs_secret(self):
        info, features = ds4_usb.prepare({'vendor':0x54c,'product':0x5c4}, reports())
        with tempfile.TemporaryDirectory() as tmp:
            profile, source = Path(tmp)/'pad', Path(tmp)/'record.bin'
            bridge.save_profile(profile, info, features)
            source.write_bytes(record())
            self.assertEqual(bridge.attach_record(profile, source), 364)
            with self.assertRaises(FileExistsError): bridge.attach_record(profile, source)
            with self.assertRaises(ValueError): bridge.save_profile(profile, info, features)
            output = io.StringIO()
            with contextlib.redirect_stdout(output), patch.object(bridge.subprocess, 'run') as run:
                self.assertEqual(bridge.main(['session','--profile',str(profile),'--console',MAC,'--sequence','ps x']), 0)
            run.assert_not_called()
            self.assertTrue(json.loads(output.getvalue())['dry_run'])
            self.assertNotIn(MAC, output.getvalue())
            if os.name == 'posix':
                self.assertEqual(profile.stat().st_mode & 0o777, 0o700)
                self.assertTrue(all(p.stat().st_mode & 0o777 == 0o600 for p in profile.iterdir()))

    def test_invalid_input_does_not_create_profile_or_copy_record(self):
        info, features = ds4_usb.prepare({'vendor':0x54c,'product':0x5c4}, reports())
        with tempfile.TemporaryDirectory() as tmp:
            profile = Path(tmp)/'pad'
            with self.assertRaises(ValueError): bridge.save_profile(profile, info, {2:features[2]})
            self.assertFalse(profile.exists())
            bridge.save_profile(profile, info, features)
            source = Path(tmp)/'bad.bin'; source.write_bytes(b'secret invalid content')
            output = io.StringIO()
            with contextlib.redirect_stderr(output):
                self.assertEqual(bridge.main(['attach-record','--profile',str(profile),'--record',str(source)]), 1)
            self.assertNotIn('secret', output.getvalue())
            self.assertFalse((profile/'bt-controller.bin').exists())


class Recovery(unittest.TestCase):
    def test_restore_reinstates_original_address_alias_and_powered_false(self):
        source = (Path(__file__).parents[1]/'bridge_runtime.py').read_text(encoding='utf-8')
        function = next(n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name == 'restore_pass')
        props = {'Alias':('s','My adapter name'), 'Discoverable':('b',True), 'Pairable':('b',True), 'Powered':('b',False)}
        active = {'Powered':('b',False)}
        commands = []
        def bluez(name, signature, value):
            signature = {'boolean':'b','string':'s'}.get(signature, signature)
            active[name] = (signature, value == 'true' if signature == 'b' else value)
        def raw_command(sock, opcode, data=b''):
            commands.append((opcode,data))
            return bytes.fromhex(MAC.replace(':',''))[::-1] if opcode == 0x1009 else b''
        with tempfile.TemporaryDirectory() as tmp:
            ns = dict(guard=Mock(), bluez=bluez, user_socket=lambda:contextlib.nullcontext(Mock()), raw_command=raw_command,
                ORIGINAL=MAC, PROPERTIES=props, DONE=Path(tmp)/'done', json=json, time=time,
                subprocess=SimpleNamespace(run=Mock(return_value=SimpleNamespace(stdout=MAC))),
                bluez_get=lambda name:active[name], out=Mock())
            exec(compile(ast.Module(body=[function], type_ignores=[]), 'restore_pass', 'exec'), ns)
            ns['restore_pass']()
            self.assertEqual(active, props)
            self.assertIn((0xfc01,bytes.fromhex(MAC.replace(':',''))[::-1]), commands)
            self.assertEqual(json.loads(ns['DONE'].read_text()), {'restored':True})

    @unittest.skipUnless(os.name == 'posix', 'Linux flock')
    def test_same_state_directory_excludes_second_owner(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(bt_common, 'LAB', Path(tmp)):
            with bt_common.RadioLease():
                with self.assertRaises(RuntimeError):
                    with bt_common.RadioLease(): pass
            with bt_common.RadioLease(): pass

    @unittest.skipUnless(os.name == 'posix', 'Linux watchdog')
    def test_finally_restores_and_child_inherits_lock(self):
        with tempfile.TemporaryDirectory() as tmp:
            lease = SimpleNamespace(root=Path(tmp), marker=Path(tmp)/'done', file=SimpleNamespace(fileno=lambda:123))
            lab = SimpleNamespace(__file__='runtime.py', prepare_restore=Mock(), restore_snapshot=lambda:'{}', restore=Mock())
            with patch.object(bt_common, 'RadioLease', return_value=contextlib.nullcontext(lease)), patch.object(bt_common.subprocess, 'Popen') as popen:
                with self.assertRaisesRegex(RuntimeError,'injected'):
                    with bt_common.radio_session(lab): raise RuntimeError('injected')
                lab.restore.assert_called_once()
                self.assertEqual(popen.call_args.kwargs['pass_fds'], (123,))
                self.assertEqual(popen.call_args.kwargs['env']['PS5_BRIDGE_RESTORE'], '{}')
                popen.return_value.wait.assert_called_once()

    @unittest.skipUnless(os.name == 'posix', 'Linux watchdog')
    def test_failed_restore_signals_child_without_announcing_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            lease = SimpleNamespace(root=Path(tmp), marker=Path(tmp)/'done', file=SimpleNamespace(fileno=lambda:123))
            lab = SimpleNamespace(__file__='runtime.py', prepare_restore=Mock(), restore_snapshot=lambda:'{}', restore=Mock(side_effect=RuntimeError('failed')))
            with patch.object(bt_common, 'RadioLease', return_value=contextlib.nullcontext(lease)), patch.object(bt_common.subprocess, 'Popen') as popen:
                with self.assertRaises(RuntimeError):
                    with bt_common.radio_session(lab): pass
                self.assertTrue(lease.marker.with_suffix('.recover').exists())
                popen.return_value.wait.assert_not_called()


class HIDDevice:
    EVENT_INTERRUPT_DATA = 'interrupt'
    GetSetReturn = SimpleNamespace(SUCCESS=0, ERR_UNSUPPORTED_REQUEST=3)
    GetSetStatus = SimpleNamespace
    def __init__(self, dev):
        self.l2cap_intr_channel = SimpleNamespace(connection=dev.connection)
        self.sent = []
    def register_get_report_cb(self, callback): pass
    def register_set_report_cb(self, callback): pass
    def on_l2cap_channel_open(self, channel): pass
    def on(self, event, callback): pass
    def send_data(self, data): self.sent.append(data)


def pad_classes(root, kind, events):
    tree = ast.parse((Path(__file__).parents[1]/'bridge_runtime.py').read_text(encoding='utf-8'))
    classes = [n for n in tree.body if isinstance(n, ast.ClassDef) and n.name in ('Pad','DualShock4Pad')]
    ns = dict(asyncio=asyncio, contextlib=contextlib, struct=struct, time=time, os=os, zlib=zlib, ROOT=root,
        CONSOLE=MAC, KIND=kind, out=lambda **d:events.append(d), hid=SimpleNamespace(Device=HIDDevice),
        FEATURE_SIZES=bt_models.FEATURE_SIZES, ds4_input=bt_models.ds4_input, validate_feature=bt_models.validate_feature,
        parse_sequence=parse_sequence, plan_seconds=plan_seconds)
    exec(compile(ast.Module(body=classes, type_ignores=[]), 'real_hid_callbacks', 'exec'), ns)
    return ns


class Protocol(unittest.IsolatedAsyncioTestCase):
    async def test_ds4_requires_firmware_and_calibration_but_accepts_c1(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, events = Path(tmp), []
            _, features = bt_models.ds4_features(reports())
            for rid,data in features.items(): (root/f'feature-{rid:02x}.bin').write_bytes(data)
            ns = pad_classes(root, 'dualshock4', events)
            pad = ns['DualShock4Pad'](SimpleNamespace(connection=SimpleNamespace(peer_address=MAC+'/P', is_encrypted=True)))
            self.assertFalse(pad.firmware_ready)
            self.assertEqual(pad.get_report(6,3,0).data, features[6][2:])
            self.assertFalse(pad.calibrated)
            pad.get_report(2,3,0)
            with patch.dict(os.environ, {'PS5_DIAGNOSTIC_ONLY':'1'}, clear=True): await pad.one_x()
            self.assertIn('encrypted_HID_link_ready', [e['stage'] for e in events])
            self.assertFalse(pad.x_sent)
            self.assertEqual(pad.set_report(0xf0,3,4,b'abcd').status, 3)
            self.assertEqual(pad.auth_requests, 1)

    async def test_dualsense_c1_never_claims_input_readiness(self):
        with tempfile.TemporaryDirectory() as tmp:
            events = []; ns = pad_classes(Path(tmp), 'dualsense', events)
            pad = ns['Pad'](SimpleNamespace(connection=SimpleNamespace(peer_address=MAC, is_encrypted=True)))
            ticks = iter(range(30)); ns['time'] = SimpleNamespace(monotonic=lambda:next(ticks))
            with patch.dict(os.environ, {'PS5_DIAGNOSTIC_ONLY':'1'}, clear=True), patch.object(asyncio,'sleep',new=AsyncMock()): await pad.one_x()
            self.assertNotIn('encrypted_HID_link_ready', [e['stage'] for e in events])
            self.assertTrue(all(p[5] == 8 for p in pad.hid.sent))

    async def test_failed_sequence_sends_neutral_release_and_does_not_retry(self):
        with tempfile.TemporaryDirectory() as tmp:
            ns = pad_classes(Path(tmp), 'dualshock4', [])
            pad = ns['DualShock4Pad'](SimpleNamespace(connection=SimpleNamespace(peer_address=MAC, is_encrypted=True)))
            pad.full = pad.firmware_ready = pad.calibrated = True
            pad.run_sequence = AsyncMock(side_effect=TimeoutError('injected'))
            with patch.dict(os.environ, {'PS5_INPUT_SEQUENCE':'ps x'}, clear=True), self.assertRaises(TimeoutError): await pad.one_x()
            pad.run_sequence.assert_awaited_once()
            self.assertEqual((pad.hid.sent[-1][7], pad.hid.sent[-1][8], pad.hid.sent[-1][9]&3), (8,0,0))

    async def test_existing_connection_race_reuses_only_expected_peer(self):
        error = type('ConnectionError', (Exception,), {'error_code':0x0b})
        incoming = asyncio.get_running_loop().create_future()
        peer = SimpleNamespace(peer_address=MAC+'/P'); incoming.set_result(peer)
        connect = AsyncMock(side_effect=error())
        self.assertIs(await bt_common.connect_or_accept(connect, lambda:None, incoming, (error,), MAC), peer)
        wrong = asyncio.get_running_loop().create_future(); wrong.set_result(SimpleNamespace(peer_address='00:00:00:00:00:01'))
        with self.assertRaises(RuntimeError): await bt_common.connect_or_accept(connect, lambda:None, wrong, (error,), MAC)


if __name__ == '__main__': unittest.main()
