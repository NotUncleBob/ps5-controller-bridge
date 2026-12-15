"""One Bluetooth session as a controller already paired with the console. Runs as its own process:

    python -m ps5ctl.bt.emulate --data DIR --controller NAME --console-bt AA:BB:.. MODE [options]

Modes:
    wake         page the console as the controller (powers it on from off or rest); no buttons
    verify       connect, authenticate, open the encrypted HID channel; no buttons
    cross        one ✕ once the console accepts input
    sequence     a button sequence (--sequence), refused before connecting if it does not fit the input window
    interactive  accept single button commands on stdin for up to 20 s, closing after 3 s idle
    early-cross  connect, wait until the console accepts input, poll DDP (--console-ip) and press ✕ the moment it
                 answers "200" (the "wasn't turned off properly" notice is already up then); --dry-run: no press

Every line on stdout is a JSON event; the last one is {"stage": "summary", "ok": ..., ...}. The link record (key) is
never printed. The adapter always goes back to BlueZ with its own address (radio.py: finally + watchdog).
"""
import argparse
import asyncio
import contextlib
import json
import logging
import os
import socket
import struct
import sys
import time
import zlib
from pathlib import Path

from .models import (DEFAULT_PRODUCT, DUALSHOCK4, FACE, FEATURE_SIZES, GAP_MS, HAT, INPUT_WINDOW, button_state, ds4_input,
                     dualsense_input, parse_sequence, plan_seconds, validate_feature)
from .radio import Adapter, AdapterError, radio_session
from .records import check_identity, controller_dir, mac_bytes_le, record_path, validate_mac

EVENTS = {}


def out(**data):
    EVENTS[data.get('stage')] = data
    print(json.dumps(data, ensure_ascii=False), flush=True)


def ddp_on(ip):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(0.25)
    try:
        s.sendto(b'SRCH * HTTP/1.1\ndevice-discovery-protocol-version:00030010\n', (ip, 9302))
        return s.recvfrom(2048)[0].startswith(b'HTTP/1.1 200')
    except OSError:
        return False
    finally:
        s.close()


class Pad:
    """A DualSense: the console reads 0x05/0x09/0x0B/0x20, then calls back from its second radio (C2)."""

    def __init__(self, dev, ctx):
        from bumble import hid
        self.hid_mod = hid
        self.dev = dev
        self.ctx = ctx
        self.folder = ctx.folder
        self.hid = hid.Device(dev)
        opened = self.hid.on_l2cap_channel_open

        def channel_open(ch):
            out(stage='hid_channel_open', psm=ch.psm, peer=str(ch.connection.peer_address))
            opened(ch)
        self.hid.on_l2cap_channel_open = channel_open
        self.full = False
        self.calibrated = False
        self.firmware_ready = True
        self.x_sent = False
        self.seq = 0
        self.auth_requests = 0
        self.outputs = 0
        self.hid.register_get_report_cb(self.get_report)
        self.hid.register_set_report_cb(self.set_report)
        self.hid.on(self.hid.EVENT_INTERRUPT_DATA, self.on_output)

    def on_output(self, pdu):
        self.outputs += 1
        if len(pdu) >= 17 and pdu[1] == 0x31 and pdu[3] == 0x97 and not getattr(self, 'handover_target', None):
            self.handover_target = ':'.join(f'{b:02X}' for b in pdu[10:16][::-1])
            out(stage='console_handover_target', address=self.handover_target)

    def ok(self, data=b''):
        return self.hid_mod.Device.GetSetStatus(data=data, status=self.hid_mod.Device.GetSetReturn.SUCCESS)

    def unsupported(self):
        return self.hid_mod.Device.GetSetStatus(status=self.hid_mod.Device.GetSetReturn.ERR_UNSUPPORTED_REQUEST)

    def get_report(self, rid, kind, size):
        out(stage='feature_get', report=hex(rid))
        path = self.folder / f'feature-{rid:02x}.bin'
        if rid not in (5, 9, 0x0b, 0x20) or not path.exists():
            return self.unsupported()
        packet = bytearray(path.read_bytes()[1:])
        if rid == 9:  # the pairing report names the host: the console, not whoever paired the controller last
            packet[10:16] = mac_bytes_le(self.ctx.console_bt)
            packet[-4:] = struct.pack('<I', zlib.crc32(b'\xa3' + packet[:-4]) & 0xffffffff)
        if rid in (5, 0x20):
            self.full = True
        if rid == 5:
            self.calibrated = True
        return self.ok(bytes(packet[1:]))

    def set_report(self, rid, kind, size, data):
        out(stage='feature_set', report=hex(rid), length=size)
        if rid in (3, 0xf0, 0xf1, 0xf2):
            self.auth_requests += 1
        # The real controller is not there to answer the console's challenge: never fake a successful one.
        return self.unsupported()

    def state_report(self, b0=8, b1=0, b2=0):
        self.seq = (self.seq + 1) & 63
        return dualsense_input(self.seq, self.full, b0, b1, b2)

    def idle(self):
        self.hid.send_data(self.state_report())

    def ready(self, ch):
        """True once the console accepts buttons on this channel."""
        if ch is None or ch.connection is None or not ch.connection.is_encrypted:
            return False
        # The DualSense's play link comes from another console address (C2) and is ready after calibration.
        return str(ch.connection.peer_address).split('/')[0] != self.ctx.console_bt and self.full

    async def wait_ready(self, seconds):
        start = time.monotonic()
        while time.monotonic() - start < seconds:
            ch = self.hid.l2cap_intr_channel
            if self.ready(ch):
                out(stage='input_ready', seconds=round(time.monotonic() - start, 1), peer=str(ch.connection.peer_address))
                return True
            if ch is not None and ch.connection is not None and ch.connection.is_encrypted:
                self.idle()
            await asyncio.sleep(.05)
        return False

    async def wait_calibration(self, seconds=10):
        # Buttons sent before the console reads the calibration report are ignored (measured).
        end = time.monotonic() + seconds
        while not self.calibrated and time.monotonic() < end:
            self.idle()
            await asyncio.sleep(.05)
        if not self.calibrated:
            raise TimeoutError('the console never read the calibration report; no buttons sent')

    async def hold_state(self, seconds, state, start, budget):
        end = time.monotonic() + seconds
        while True:
            if time.monotonic() - start > budget:
                raise TimeoutError('the sequence went past the input window; stopped')
            self.hid.send_data(self.state_report(*state))
            left = end - time.monotonic()
            if left <= 0:
                return
            await asyncio.sleep(min(.05, left))

    async def press(self, name, hold_ms, start, budget):
        await self.hold_state(hold_ms / 1000, button_state(name), start, budget)
        await self.hold_state(GAP_MS / 1000, (8, 0, 0), start, budget)
        if name in ('cross', 'x'):
            self.x_sent = True

    async def run_sequence(self, text, budget):
        steps = parse_sequence(text)
        await self.wait_calibration()
        await asyncio.sleep(.3)
        start = time.monotonic()
        out(stage='sequence_started', steps=len(steps), planned_s=round(plan_seconds(steps), 2), budget_s=budget)
        for i, (kind, name, ms) in enumerate(steps, 1):
            if kind == 'wait':
                await self.hold_state(ms / 1000, (8, 0, 0), start, budget)
                continue
            await self.press(name, ms, start, budget)
            out(stage='sequence_step', index=i, button=name, hold_ms=ms, elapsed_s=round(time.monotonic() - start, 2))
        out(stage='sequence_done', elapsed_s=round(time.monotonic() - start, 2))


class DualShock4Pad(Pad):
    """A DS4: everything on the first link; the console reads 0x06 (firmware) before 0x02/0x05 (calibration)."""

    def __init__(self, dev, ctx):
        super().__init__(dev, ctx)
        self.firmware_ready = False

    def get_report(self, rid, kind, size):
        out(stage='feature_get', report=hex(rid))
        path = self.folder / f'feature-{rid:02x}.bin'
        if rid not in FEATURE_SIZES[DUALSHOCK4] or not path.exists():
            return self.unsupported()
        packet = path.read_bytes()
        validate_feature(rid, packet, DUALSHOCK4)
        if rid in (2, 5, 6):
            self.full = True
        if rid in (2, 5):
            self.calibrated = True
        if rid == 6:
            self.firmware_ready = True
        return self.ok(packet[2:])

    def state_report(self, b0=8, b1=0, b2=0):
        self.seq = (self.seq + 1) & 63
        return ds4_input(self.seq, self.full, b0, b1, b2)

    def ready(self, ch):
        if ch is None or ch.connection is None or not ch.connection.is_encrypted:
            return False
        return self.firmware_ready and self.calibrated


class NativeRadio:
    """Bumble on a raw HCI user channel socket."""

    def __init__(self, adapter):
        from bumble.transport.common import ParserSource
        self.sock = adapter.user_socket()
        self.sock.setblocking(False)
        self.source = ParserSource()
        self.reader = asyncio.create_task(self.read())

    async def read(self):
        loop = asyncio.get_running_loop()
        while True:
            data = await loop.sock_recv(self.sock, 4096)
            if not data:
                return
            self.source.parser.feed_data(data)

    def on_packet(self, packet):
        self.sock.send(packet)

    async def close(self):
        self.reader.cancel()
        try:
            await self.reader
        except asyncio.CancelledError:
            pass
        self.sock.close()


async def connect_or_accept(connect, existing, incoming, errors, target, timeout=5):
    """Reuses only the expected peer; recovers from 0x0B (connection already exists) without sending buttons."""
    def matching(connection):
        return connection is not None and str(connection.peer_address).split('/')[0].upper() == target.upper()
    connection = existing()
    if matching(connection):
        return connection
    try:
        return await connect()
    except errors as exc:
        if getattr(exc, 'error_code', None) != 0x0B:
            raise
        connection = existing()
        if matching(connection):
            return connection
        if incoming is not None:
            connection = await asyncio.wait_for(asyncio.shield(incoming), timeout)
            if matching(connection):
                return connection
            raise RuntimeError('incoming connection from another device') from exc
        raise RuntimeError('connection already exists (0x0B): is the real controller on? Turn it off') from exc


async def session(ctx):
    from bumble import core, hci
    from bumble.core import PhysicalTransport
    from bumble.device import Device, DeviceConfiguration
    from bumble.keys import MemoryKeyStore, PairingKeys
    from bumble.pairing import PairingConfig, PairingDelegate
    from .sdp import sdp_records

    class NoNewPairing(PairingDelegate):
        async def accept(self):
            return False

        async def confirm(self, auto=False):
            return False

        async def compare_numbers(self, number, digits):
            return False

    radio = NativeRadio(ctx.adapter)
    pad = None
    try:
        cfg = DeviceConfiguration(
            name='Wireless Controller' if ctx.kind == DUALSHOCK4 else 'DualSense Wireless Controller',
            class_of_device=0x2508, classic_enabled=True, le_enabled=False, classic_sc_enabled=False,
            classic_smp_enabled=False, classic_accept_any=False, discoverable=False)
        dev = Device.from_config_with_hci(cfg, radio.source, radio)
        pad = (DualShock4Pad if ctx.kind == DUALSHOCK4 else Pad)(dev, ctx)
        dev.sdp_service_records = sdp_records(ctx.descriptor, ctx.product_id)
        dev.pairing_config_factory = lambda _: PairingConfig(
            sc=False, mitm=False, bonding=False, delegate=NoNewPairing(io_capability=PairingDelegate.NO_OUTPUT_NO_INPUT))
        await asyncio.wait_for(dev.power_on(), 20)
        await switch_to_controller_address(dev, hci, ctx.original, ctx.pad)

        original_send = dev.host.send_command

        async def checked_send(command, *args, **kwargs):
            if isinstance(command, hci.HCI_Create_Connection_Command):
                command.allow_role_switch = 0
                command.page_scan_repetition_mode = 1
            result = await original_send(command, *args, **kwargs)
            if command.op_code in (0x080f, 0x0c1c, 0x0c1a, 0x0c19):
                rp = result.return_parameters
                raw = rp if isinstance(rp, bytes) else getattr(rp, 'data', b'')
                status = getattr(rp, 'status', raw[0] if raw else None)
                if status != 0:
                    raise AdapterError(f'radio setting {command.op_code:#06x} was not accepted')
            return result
        dev.host.send_command = checked_send
        original_async = dev.send_async_command

        async def faithful_page(command, *args, **kwargs):
            if isinstance(command, hci.HCI_Create_Connection_Command):
                command = hci.HCI_Create_Connection_Command(
                    bd_addr=command.bd_addr, packet_type=command.packet_type, page_scan_repetition_mode=1,
                    reserved=0, clock_offset=0, allow_role_switch=0)
            return await original_async(command, *args, **kwargs)
        dev.send_async_command = faithful_page
        # Link policy (role switch + sniff), page scan timing, page scan on: what the real controller allows.
        await dev.host.send_command(hci.HCI_Command(struct.pack('<H', 0x0005), op_code=0x080f))
        await dev.host.send_command(hci.HCI_Command(struct.pack('<HH', 0x0400, 0x0120), op_code=0x0c1c))
        await dev.host.send_command(hci.HCI_Command(bytes([2]), op_code=0x0c1a))
        await dev.host.send_command(hci.HCI_Command(b'', op_code=0x0c19))

        dev.keystore = MemoryKeyStore()
        key = ctx.record[16:32]
        base = int(ctx.console_bt.replace(':', ''), 16)
        # The console's second radio answers from a neighbouring address.
        peers = [':'.join(f'{v:02X}' for v in n.to_bytes(6, 'big')) for n in (base, base ^ 1, base + 1)]
        for peer in peers:
            for name in (peer, str(hci.Address(peer, hci.AddressType.PUBLIC_DEVICE))):
                await dev.keystore.update(name, PairingKeys(link_key=PairingKeys.Key(key, False)))

        def connected(c):
            out(stage='console_link', peer=str(c.peer_address))
            if str(c.peer_address).split('/')[0] != ctx.console_bt:
                pad.full = False
                pad.calibrated = False
            c.on(c.EVENT_CONNECTION_AUTHENTICATION, lambda: out(stage='console_authenticated'))
            c.on(c.EVENT_DISCONNECTION, lambda reason: out(stage='console_disconnected', reason=int(reason)))
        dev.on(dev.EVENT_CONNECTION, connected)
        accept_tasks = [asyncio.create_task(dev.accept(hci.Address(peer, hci.AddressType.PUBLIC_DEVICE), timeout=65))
                        for peer in peers]
        try:
            await asyncio.sleep(.1)
            out(stage='calling_console', address=ctx.console_bt)
            conn = await connect_or_accept(
                lambda: dev.connect(ctx.console_bt, transport=PhysicalTransport.BR_EDR, timeout=12),
                lambda: next((c for c in dev.connections.values()
                              if str(c.peer_address).split('/')[0] == ctx.console_bt), None),
                accept_tasks[0], (hci.HCI_Error, core.ConnectionError), ctx.console_bt, timeout=12)
            if ctx.mode == 'wake':
                # From rest mode the console may wake and drop the link before encryption: being paged is enough.
                try:
                    await asyncio.wait_for(conn.authenticate(), 8)
                except Exception as exc:  # noqa: BLE001
                    out(stage='wake_authentication_skipped', error=f'{type(exc).__name__}: {exc}')
                out(stage='wake_done')
                await asyncio.sleep(1)
                return pad
            await asyncio.wait_for(conn.authenticate(), 8)
            await asyncio.wait_for(conn.encrypt(), 8)
            out(stage='link_encrypted')
            await run_mode(pad, ctx)
        finally:
            for task in accept_tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*accept_tasks, return_exceptions=True)
        return pad
    finally:
        if pad is not None:
            out(stage='session_stats', x_sent=pad.x_sent, auth_requests=pad.auth_requests)
        await radio.close()


async def run_mode(pad, ctx):
    loop = asyncio.get_running_loop()
    ready_wait = 25 if ctx.mode == 'early-cross' else 20
    if not await pad.wait_ready(ready_wait):
        raise TimeoutError('the console never made the controller ready for input; nothing pressed')
    if ctx.mode == 'verify':
        out(stage='verified')
        return
    if ctx.mode == 'interactive':
        await pad.wait_calibration()
        reader = asyncio.StreamReader(limit=512)
        protocol = asyncio.StreamReaderProtocol(reader)
        transport, _ = await loop.connect_read_pipe(lambda: protocol, sys.stdin.buffer)
        budget = min(20.0, ctx.budget - 1)
        out(stage='interactive_ready', remaining_seconds=round(budget, 1))
        pending = asyncio.create_task(reader.readline())
        start = last = None
        reason = 'closed'
        try:
            while True:
                now = time.monotonic()
                if start is not None and now - start >= budget:
                    reason = 'time_limit'
                    break
                if last is not None and now - last >= 3:
                    reason = 'idle_limit'
                    break
                done, _ = await asyncio.wait((pending,), timeout=.05)
                if not done:
                    pad.idle()
                    continue
                line = pending.result()
                if not line:
                    break
                pending = asyncio.create_task(reader.readline())
                try:
                    command = json.loads(line)
                except (ValueError, UnicodeDecodeError):
                    command = None
                if not isinstance(command, dict):
                    out(stage='button_rejected', error='Invalid button command')
                    continue
                if command.get('command') == 'close':
                    break
                button = command.get('button')
                request_id = command.get('id')
                if (not isinstance(button, str) or
                        button not in FACE and button not in HAT or
                        type(request_id) is not int or not 1 <= request_id <= 1000):
                    out(stage='button_rejected', id=request_id, error='Invalid button')
                    continue
                cycle_started = start is None
                if cycle_started:
                    start = time.monotonic()
                elif time.monotonic() - start + 0.35 >= budget:
                    reason = 'time_limit'
                    break
                await pad.press(button, 100, start, budget)
                last = time.monotonic()
                idle_remaining = max(0, 3.0 - (time.monotonic() - last))
                out(stage='button_sent', id=request_id, button=button,
                    cycle_started=cycle_started,
                    remaining_seconds=round(max(0, budget - (last - start)), 3),
                    idle_seconds=3,
                    idle_remaining_seconds=round(idle_remaining, 3))
        finally:
            pending.cancel()
            await asyncio.gather(pending, return_exceptions=True)
            transport.close()
            with contextlib.suppress(Exception):
                pad.idle()
        out(stage='interactive_done', reason=reason)
        return
    if ctx.mode == 'early-cross':
        start = time.monotonic()
        while time.monotonic() - start < 15:
            pad.idle()
            if await loop.run_in_executor(None, ddp_on, ctx.console_ip):
                break
            await asyncio.sleep(.05)
        else:
            raise TimeoutError('DDP did not say "on" within 15 s of the controller being ready; nothing pressed')
        out(stage='early_cross_ddp_on', wait_s=round(time.monotonic() - start, 1))
        if ctx.dry_run:
            out(stage='dry_run_nothing_pressed')
            await asyncio.sleep(1)
            return
        await pad.press('cross', 150, time.monotonic(), ctx.budget)
        out(stage='cross_sent')
        await asyncio.sleep(1)
        return
    if ctx.mode == 'cross':
        await pad.wait_calibration()
        await pad.press('cross', 150, time.monotonic(), ctx.budget)
        out(stage='cross_sent')
        await asyncio.sleep(1)
        return
    if ctx.mode == 'sequence':
        await pad.run_sequence(ctx.sequence, ctx.budget)
        await asyncio.sleep(1)
        return
    raise ValueError(f'unknown mode {ctx.mode}')


class Context:
    pass


async def switch_to_controller_address(dev, hci, original_address, controller_address):
    """Change the active public address and confirm Bumble reads back the controller identity."""
    if bytes(dev.public_address.address_bytes) != mac_bytes_le(original_address):
        raise AdapterError('the adapter does not have the address it had before the session')
    try:
        await dev.host.send_command(
            hci.HCI_Command(mac_bytes_le(controller_address), op_code=0xfc01))
    except Exception as exc:  # noqa: BLE001
        raise AdapterError(f'this adapter cannot take another address (vendor command 0xFC01): {exc}') from exc
    await asyncio.wait_for(dev.power_on(), 20)
    if bytes(dev.public_address.address_bytes) != mac_bytes_le(controller_address):
        raise AdapterError('the adapter did not take the controller address')
    out(stage='controller_identity_active', address=controller_address)


def build_context(args):
    ctx = Context()
    ctx.mode = args.mode
    ctx.data = Path(args.data)
    ctx.folder = controller_dir(args.data, args.controller)
    info, ctx.descriptor = check_identity(ctx.folder)
    ctx.record = record_path(ctx.folder).read_bytes()
    ctx.kind = info['type']
    ctx.pad = info['address']
    ctx.product_id = info.get('product_id') or DEFAULT_PRODUCT[ctx.kind]
    ctx.console_bt = validate_mac(args.console_bt or info.get('paired_host') or '')
    ctx.console_ip = args.console_ip
    ctx.dry_run = args.dry_run
    ctx.budget = min(float(args.budget or INPUT_WINDOW[ctx.kind]), INPUT_WINDOW[ctx.kind])
    ctx.sequence = args.sequence
    if ctx.mode == 'sequence':
        planned = plan_seconds(parse_sequence(ctx.sequence or ''))
        if planned > ctx.budget - 1:
            raise ValueError(f'the sequence needs {planned:.1f} s; this controller allows {ctx.budget - 1:.0f} s')
    if ctx.mode == 'early-cross' and not ctx.console_ip:
        raise ValueError('early-cross needs --console-ip')
    ctx.adapter = Adapter(args.data, args.adapter)
    return ctx


def summarize(ctx, error):
    restored = 'adapter_restored' in EVENTS
    stats = EVENTS.get('session_stats', {})
    mode = ctx.mode if ctx else None
    if error is None:
        done = {'wake': 'wake_done', 'verify': 'verified', 'cross': 'cross_sent', 'sequence': 'sequence_done',
                'interactive': 'interactive_done',
                'early-cross': 'dry_run_nothing_pressed' if ctx and ctx.dry_run else 'cross_sent'}.get(mode)
        ok = done in EVENTS
    else:
        ok = False
    # Waking from rest can authenticate and wake the console before encryption is refused.
    if mode == 'wake' and error and 'console_link' in EVENTS and 'COMMAND_DISALLOWED' in error:
        ok, error = True, None
    return dict(stage='summary', ok=bool(ok and restored), mode=mode,
                controller=getattr(ctx, 'pad', None), type=getattr(ctx, 'kind', None),
                linked='console_link' in EVENTS, authenticated='console_authenticated' in EVENTS,
                input_ready='input_ready' in EVENTS, x_sent=bool(stats.get('x_sent')),
                adapter_restored=restored, error=error or (None if restored else 'the adapter was not restored'))


def main(argv=None):
    p = argparse.ArgumentParser(prog='python -m ps5ctl.bt.emulate')
    p.add_argument('mode', choices=['wake', 'verify', 'cross', 'sequence', 'interactive', 'early-cross'])
    p.add_argument('--data', required=True)
    p.add_argument('--controller', required=True)
    p.add_argument('--console-bt', default='')
    p.add_argument('--console-ip', default='')
    p.add_argument('--adapter', type=int, default=0)
    p.add_argument('--sequence', default='')
    p.add_argument('--budget', type=float, default=0)
    p.add_argument('--dry-run', action='store_true')
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.WARNING)
    os.umask(0o077)
    from . import radio as radio_module
    radio_module.out = out  # the adapter's events count for the summary too
    ctx, error = None, None
    start = time.monotonic()
    try:
        ctx = build_context(args)
        seconds = 60 if ctx.mode in ('sequence', 'early-cross', 'interactive') else 45
        with radio_session(ctx.adapter, ctx.data, seconds + 40):
            ctx.original = ctx.adapter.saved()['address']
            asyncio.run(asyncio.wait_for(session(ctx), seconds))
    except Exception as exc:  # noqa: BLE001
        error = f'{type(exc).__name__}: {exc}'
        out(stage='failed', error=error)
    summary = summarize(ctx, error)
    summary['seconds'] = round(time.monotonic() - start, 1)
    print(json.dumps(summary, ensure_ascii=False), flush=True)
    return 0 if summary['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
