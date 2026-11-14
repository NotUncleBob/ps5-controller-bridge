"""Experimental bounded single-radio session. Keep bond material private."""
import asyncio
import contextlib
import fcntl
import json
import logging
import os
from pathlib import Path
import signal
import socket
import struct
import subprocess
import sys
import time
import zlib

from bumble import core, hci, hid
from bumble.core import PhysicalTransport
from bumble.device import Device, DeviceConfiguration
from bumble.keys import MemoryKeyStore, PairingKeys
from bumble.pairing import PairingConfig, PairingDelegate
from bumble.transport.common import ParserSource
from lab_sdp import sdp_records
from bt_common import connect_or_accept, radio_session, validate_record, validate_mac
from bt_models import FEATURE_SIZES, controller_type, ds4_input, validate_feature
from sequence import parse_sequence, plan_seconds

ROOT = Path(os.environ.get('PS5_PAD_DIR', '.'))
ORIGINAL = None
PAD = None
KIND = 'dualsense'
PRODUCT_ID = 0x0ce6
CONSOLE = None
PROPERTIES = {}
DONE = ROOT/'one-x-restored.json'
RECORD = ROOT/'bt-controller.bin'


def configure_pad():
    global PAD, KIND, PRODUCT_ID, CONSOLE
    config = json.loads((ROOT/'profile.json').read_text(encoding='utf-8'))
    PAD = validate_mac(config['address'])
    CONSOLE = validate_mac(os.environ['PS5_BRIDGE_CONSOLE'])
    KIND = controller_type(config)
    PRODUCT_ID = config.get('product_id', 0x05c4 if KIND == 'dualshock4' else 0x0ce6)
    if PRODUCT_ID not in ((0x05c4, 0x09cc) if KIND == 'dualshock4' else (0x0ce6,)):
        raise ValueError('Unsupported controller product ID')


def bluez_get(prop):
    result = subprocess.run(['busctl', '--system', 'get-property', 'org.bluez', '/org/bluez/hci0',
        'org.bluez.Adapter1', prop], capture_output=True, text=True, check=True, timeout=8)
    signature, value = result.stdout.strip().split(' ', 1)
    return signature, json.loads(value)


def prepare_restore():
    global ORIGINAL, PROPERTIES
    guard()
    ORIGINAL = validate_mac(bluez_get('Address')[1])
    PROPERTIES = {name: bluez_get(name) for name in ('Powered', 'Alias', 'Discoverable', 'Pairable')}
    if PAD == ORIGINAL:
        raise ValueError('Controller identity equals adapter identity')


def restore_snapshot():
    return json.dumps({'address': ORIGINAL, 'properties': PROPERTIES})


def out(**data):
    print(json.dumps(data, ensure_ascii=False), flush=True)


def guard():
    p = str(Path('/sys/class/bluetooth/hci0/device').resolve())
    if '/serial' not in p or '/usb' in p:
        raise RuntimeError('hci0 is not the expected internal serial controller')


def bluez(prop, signature, value):
    for attempt in range(12):
        result = subprocess.run(['busctl', '--system', 'set-property', 'org.bluez',
            '/org/bluez/hci0', 'org.bluez.Adapter1', prop, {'boolean':'b','string':'s'}.get(signature,signature), str(value)],
            capture_output=True, text=True, timeout=8)
        if not result.returncode:
            return
        if 'org.bluez.Error.Busy' not in result.stderr:
            break
        time.sleep(.5)
    if prop=='Powered' and value=='false' and 'org.bluez.Error.Busy' in result.stderr:
        guard()
        with socket.socket(socket.AF_BLUETOOTH,socket.SOCK_RAW,socket.BTPROTO_HCI) as ctl:
            try:
                fcntl.ioctl(ctl,0x400448ca,0)
            except OSError as exc:
                if exc.errno!=114:
                    raise
        return
    if result.returncode:
        raise RuntimeError(f'BlueZ {prop} failed: {result.stderr.strip()}')


def user_socket():
    guard()
    for attempt in range(4):
        s=socket.socket(socket.AF_BLUETOOTH, socket.SOCK_RAW, socket.BTPROTO_HCI)
        try:
            s.bind((0,1))
            return s
        except OSError as exc:
            s.close()
            if exc.errno != 16 or attempt == 3:
                raise
            with socket.socket(socket.AF_BLUETOOTH, socket.SOCK_RAW, socket.BTPROTO_HCI) as ctl:
                try:
                    fcntl.ioctl(ctl, 0x400448ca, 0)
                except OSError as down:
                    if down.errno != 114:
                        raise
            time.sleep(.4)


def raw_command(s, opcode, payload=b''):
    s.settimeout(3)
    s.send(struct.pack('<BHB',1,opcode,len(payload))+payload)
    deadline=time.monotonic()+3
    while time.monotonic()<deadline:
        s.settimeout(max(.01,deadline-time.monotonic()))
        event=s.recv(4096)
        if len(event)>=7 and event[:2]==b'\x04\x0e' and struct.unpack_from('<H',event,4)[0]==opcode:
            if event[6]:
                raise RuntimeError(f'HCI {opcode:#x} status {event[6]:#x}')
            return event[7:]
    raise TimeoutError(f'HCI {opcode:#x}')


def restore_pass():
    guard()
    bluez('Powered','boolean','false')
    with user_socket() as s:
        raw_command(s,0x0c03)
        raw_command(s,0xfc01,bytes.fromhex(ORIGINAL.replace(':',''))[::-1])
        raw_command(s,0x0c03)
        address=raw_command(s,0x1009)
        if address != bytes.fromhex(ORIGINAL.replace(':',''))[::-1]:
            raise RuntimeError('Original controller address did not restore')
    bluez('Powered','boolean','true')
    for name in ('Alias', 'Discoverable', 'Pairable'):
        signature, value = PROPERTIES[name]
        bluez(name, signature, str(value).lower() if signature == 'b' else value)
    verified=False
    for _ in range(24):
        result=subprocess.run(['dbus-send','--system','--print-reply','--dest=org.bluez',
            '/org/bluez/hci0','org.freedesktop.DBus.Properties.Get',
            'string:org.bluez.Adapter1','string:Address'],capture_output=True,text=True,timeout=8)
        if ORIGINAL in result.stdout:
            verified=True
            break
        time.sleep(.25)
    if not verified:
        raise RuntimeError('BlueZ address verification failed')
    bluez('Powered','b',str(PROPERTIES['Powered'][1]).lower())
    for name, (signature, value) in PROPERTIES.items():
        if bluez_get(name) != (signature, value):
            raise RuntimeError('Adapter property restoration verification failed')
    DONE.write_text(json.dumps({'restored':True}))
    out(stage='bluetooth_restored', restored=True)


def restore():
    for attempt in range(2):
        try:
            restore_pass()
            return
        except RuntimeError as exc:
            if attempt or str(exc)!='BlueZ address verification failed':
                raise
            # BlueZ may receive Index Added before the kernel refreshes its
            # cached address. A second remove/add after initialization fixes
            # the object identity, without restarting the daemon or HA.
            out(stage='refreshing_BlueZ_cached_identity')


def watchdog(pid, lock_fd, marker, seconds):
    global DONE, ORIGINAL, PROPERTIES
    DONE = Path(marker)
    snapshot = json.loads(os.environ['PS5_BRIDGE_RESTORE'])
    ORIGINAL = validate_mac(snapshot['address'])
    PROPERTIES = snapshot['properties']
    # This descriptor is inherited from the owner; keep it open through recovery.
    os.fstat(lock_fd)
    deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        if DONE.exists():
            return
        if DONE.with_suffix('.recover').exists():
            break
        try:
            os.kill(pid,0)
        except ProcessLookupError:
            break
        time.sleep(1)
    try:
        cmd=Path(f'/proc/{pid}/cmdline').read_bytes()
        if b'bridge_runtime.py' in cmd:
            os.kill(pid,signal.SIGTERM)
            time.sleep(4)
            if not DONE.exists():
                os.kill(pid,signal.SIGKILL)
    except (ProcessLookupError,FileNotFoundError):
        pass
    if not DONE.exists():
        restore()


class NativeRadio:
    def __init__(self):
        self.sock=user_socket()
        self.sock.setblocking(False)
        self.source=ParserSource()
        self.reader=asyncio.create_task(self.read())

    async def read(self):
        loop=asyncio.get_running_loop()
        while True:
            data=await loop.sock_recv(self.sock,4096)
            if not data:
                return
            if len(data)>=9 and data[0]==4 and data[1]==0x14:
                out(stage='baseband_mode_change',status=data[3],handle=int.from_bytes(data[4:6],'little'),mode=data[6],interval=int.from_bytes(data[7:9],'little'))
            if len(data)>=13 and data[0]==4 and data[1]==4:
                out(stage='incoming_baseband_request',peer=':'.join(f'{v:02X}' for v in data[3:9][::-1]))
            if len(data)>=17 and data[0]==2 and (int.from_bytes(data[1:3],'little')>>12)&3 in (0,2) and data[7:9]==b'\x01\x00' and data[9] in (2,3):
                out(stage='L2CAP_connection_signal',handle=int.from_bytes(data[1:3],'little')&4095,code=data[9],fields=[int.from_bytes(data[i:i+2],'little') for i in range(13,min(len(data),21),2)])
            self.source.parser.feed_data(data)

    def on_packet(self,packet):
        self.sock.send(packet)

    async def close(self):
        self.reader.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await self.reader
        self.sock.close()


class NoNewPairing(PairingDelegate):
    async def accept(self):
        return False
    async def confirm(self,auto=False):
        return False
    async def compare_numbers(self,number,digits):
        return False


class Pad:
    def __init__(self,dev):
        self.dev=dev
        self.hid=hid.Device(dev)
        opened=self.hid.on_l2cap_channel_open
        def channel_open(ch):
            out(stage='HID_channel_open',psm=ch.psm,peer=str(ch.connection.peer_address),peer_mtu=ch.peer_mtu)
            opened(ch)
        self.hid.on_l2cap_channel_open=channel_open
        self.full=False
        self.calibrated=False
        self.x_sent=False
        self.seq=0
        self.auth_requests=0
        self.outputs=0
        self.hid.register_get_report_cb(self.get_report)
        self.hid.register_set_report_cb(self.set_report)
        self.hid.on(self.hid.EVENT_INTERRUPT_DATA,self.on_output)

    def on_output(self,pdu):
        self.outputs+=1
        if len(pdu)>=17 and pdu[1]==0x31 and pdu[3]==0x97:
            target=':'.join(f'{b:02X}' for b in pdu[10:16][::-1])
            if not getattr(self,'handover_target',None):
                self.handover_target=target
                out(stage='console_handover_target',address=target)
                # The console calls back from this address. Keep the initial
                # link and allow sniff/role switch; do not race its page.
        if self.outputs<=3:
            out(stage='console_output',report=hex(pdu[1]) if len(pdu)>1 else None,length=len(pdu))

    async def follow_handover(self,target):
        await asyncio.sleep(.25)
        try:
            out(stage='following_console_handover',address=target)
            c=await self.dev.connect(target,transport=PhysicalTransport.BR_EDR,timeout=10)
            await asyncio.wait_for(c.authenticate(),8)
            await asyncio.wait_for(c.encrypt(),8)
            out(stage='play_radio_connected',peer=str(c.peer_address),encrypted=c.is_encrypted)
        except Exception as exc:
            out(stage='handover_connection_result',error_type=type(exc).__name__)

    def get_report(self,rid,kind,size):
        out(stage='feature_get', report=hex(rid))
        p=ROOT/f'feature-{rid:02x}.bin'
        if rid in (5,9,0x0b,0x20) and p.exists():
            packet=bytearray(p.read_bytes()[1:])
            if rid==9:
                packet[10:16]=bytes.fromhex(CONSOLE.replace(':',''))[::-1]
                packet[-4:]=struct.pack('<I',zlib.crc32(b'\xa3'+packet[:-4])&0xffffffff)
            if rid in (5,0x20):
                self.full=True
            if rid==5:
                self.calibrated=True
            return hid.Device.GetSetStatus(data=bytes(packet[1:]),status=hid.Device.GetSetReturn.SUCCESS)
        return hid.Device.GetSetStatus(status=hid.Device.GetSetReturn.ERR_UNSUPPORTED_REQUEST)

    def set_report(self,rid,kind,size,data):
        out(stage='feature_set',report=hex(rid),length=size)
        if rid in (0xf0,0xf1,0xf2):
            self.auth_requests+=1
        # No real pad is online. Never fabricate a successful authentication.
        return hid.Device.GetSetStatus(status=hid.Device.GetSetReturn.ERR_UNSUPPORTED_REQUEST)

    def report(self,cross,hat=8):
        if hat not in (2,6,8):
            raise ValueError('Unsupported directional input')
        self.seq=(self.seq+1)&63
        buttons=hat|(0x20 if cross else 0)
        if not self.full:
            return bytes([1,128,128,128,128,buttons,0,self.seq<<2,0,0])
        body=bytearray(63)
        body[:4]=bytes([128]*4)
        body[6]=self.seq
        body[7]=buttons
        struct.pack_into('<I',body,27,int(time.monotonic()*3000000)&0xffffffff)
        body[52]=0x15
        packet=bytearray([0x31,((self.seq&15)<<4)|1])+body+bytes(9)
        packet+=struct.pack('<I',zlib.crc32(b'\xa1'+packet)&0xffffffff)
        return bytes(packet)

    # --- General sequences (2026-11-14, for the blind power menu without Remote Play) -------------------------------
    # Tokens separated by spaces: [N x]button[:hold_ms] or wait:ms. Buttons: cross circle square triangle l1 r1 l2 r2
    # create options l3 r3 ps touchpad up down left right. The whole plan must fit in PS5_SEQUENCE_BUDGET seconds
    # (default 22: the console stops accepting input ~24 s after the play link opens) or nothing is sent.
    FACE = {'square':(0,0x10),'cross':(0,0x20),'x':(0,0x20),'circle':(0,0x40),'o':(0,0x40),'triangle':(0,0x80),
            'l1':(1,0x01),'r1':(1,0x02),'l2':(1,0x04),'r2':(1,0x08),'create':(1,0x10),'options':(1,0x20),
            'l3':(1,0x40),'r3':(1,0x80),'ps':(2,0x01),'touchpad':(2,0x02),'share':(1,0x10)}
    HAT = {'up':0,'right':2,'down':4,'left':6}
    TAP_MS = 100
    GAP_MS = 250

    @classmethod
    def parse_sequence(cls,text):
        return parse_sequence(text)

    @classmethod
    def plan_seconds(cls,steps):
        return plan_seconds(steps)

    def state_report(self,b0=8,b1=0,b2=0):
        self.seq=(self.seq+1)&63
        if not self.full:
            return bytes([1,128,128,128,128,b0,b1,(b2&3)|(self.seq<<2),0,0])
        body=bytearray(63)
        body[:4]=bytes([128]*4)
        body[6]=self.seq
        body[7],body[8],body[9]=b0,b1,b2
        struct.pack_into('<I',body,27,int(time.monotonic()*3000000)&0xffffffff)
        body[52]=0x15
        packet=bytearray([0x31,((self.seq&15)<<4)|1])+body+bytes(9)
        packet+=struct.pack('<I',zlib.crc32(b'\xa1'+packet)&0xffffffff)
        return bytes(packet)

    async def hold_state(self,seconds,state,start,budget):
        end=time.monotonic()+seconds
        while True:
            if time.monotonic()-start>budget:
                raise TimeoutError('sequence went past the input window budget; stopped')
            self.hid.send_data(self.state_report(*state))
            left=end-time.monotonic()
            if left<=0:
                return
            await asyncio.sleep(min(.05,left))

    async def run_sequence(self,text):
        steps=self.parse_sequence(text)
        budget=float(os.environ.get('PS5_SEQUENCE_BUDGET','22'))
        planned=self.plan_seconds(steps)
        if planned>budget-1:
            raise ValueError(f'sequence needs {planned:.1f} s, more than the {budget:.0f} s window minus 1 s')
        # Measured 2026-11-14: buttons sent before the console reads the calibration report (0x05, which switches it
        # to the full 0x31 reports) are ignored; once it came 5 s after the play link opened. Wait for it (idle state).
        wait_end=time.monotonic()+10
        while not self.calibrated and time.monotonic()<wait_end:
            self.hid.send_data(self.state_report())
            await asyncio.sleep(.05)
        if not self.calibrated:
            raise TimeoutError('the console never read the calibration report (0x05); no buttons sent')
        out(stage='full_mode_ready')
        await asyncio.sleep(.3)
        start=time.monotonic()
        out(stage='sequence_started',steps=len(steps),planned_s=round(planned,2),budget_s=budget)
        for i,(kind,name,ms) in enumerate(steps,1):
            if kind=='wait':
                await self.hold_state(ms/1000,(8,0,0),start,budget)
                continue
            b=[8,0,0]
            if name in self.HAT:
                b[0]=self.HAT[name]
            else:
                idx,bit=self.FACE[name]
                b[idx]|=bit
            await self.hold_state(ms/1000,tuple(b),start,budget)
            await self.hold_state(self.GAP_MS/1000,(8,0,0),start,budget)
            if name in ('cross','x'):
                self.x_sent=True
            out(stage='sequence_step',index=i,button=name,hold_ms=ms,elapsed_s=round(time.monotonic()-start,2))
        self.sequence_done=True
        out(stage='sequence_done',elapsed_s=round(time.monotonic()-start,2))

    async def one_x(self):
        diagnostic=os.environ.get('PS5_DIAGNOSTIC_ONLY')=='1'
        deadline=time.monotonic()+(5 if diagnostic else 35)
        initial_logged=False
        while time.monotonic()<deadline:
            ch=self.hid.l2cap_intr_channel
            conn=ch.connection if ch is not None else None
            if ch is not None and conn is not None and conn.is_encrypted:
                if KIND != 'dualshock4' and str(conn.peer_address).split('/')[0]==CONSOLE:
                    if not initial_logged:
                        out(stage='initial_link_ready_waiting_for_play_link')
                        initial_logged=True
                    self.hid.send_data(self.report(False))
                    await asyncio.sleep(.05)
                    continue
                if KIND == 'dualshock4' and not (self.firmware_ready and self.calibrated):
                    self.hid.send_data(self.state_report())
                    await asyncio.sleep(.05)
                    continue
                out(stage='encrypted_HID_link_ready',peer=str(conn.peer_address))
                if diagnostic:
                    out(stage='diagnostic_no_button_sent')
                    return
                sequence=os.environ.get('PS5_INPUT_SEQUENCE','')
                if sequence:
                    try:
                        await self.run_sequence(sequence)
                    finally:
                        # Release also on timeout, cancellation or failed sequence.
                        with contextlib.suppress(Exception):
                            self.hid.send_data(self.state_report())
                    await asyncio.sleep(1)
                    return
                raise ValueError('Explicit sequence or neutral mode required')
            await asyncio.sleep(.05)
        if diagnostic:
            out(stage='diagnostic_complete_no_button_sent')
            return
        raise TimeoutError('No second/play HID link; no X was sent')


class DualShock4Pad(Pad):
    """DS4 uses C1 directly; wait for firmware 0x06 and calibration before input."""
    FACE = dict(Pad.FACE, share=(1, 0x10))

    def __init__(self, dev):
        super().__init__(dev)
        self.firmware_ready = False

    def get_report(self, rid, kind, size):
        out(stage='feature_get', report=hex(rid))
        path = ROOT / f'feature-{rid:02x}.bin'
        if rid not in FEATURE_SIZES['dualshock4'] or not path.exists():
            return hid.Device.GetSetStatus(status=hid.Device.GetSetReturn.ERR_UNSUPPORTED_REQUEST)
        packet = path.read_bytes()
        validate_feature(rid, packet, 'dualshock4')
        if rid in (2, 5, 6):
            self.full = True
        if rid in (2, 5):
            self.calibrated = True
        if rid == 6:
            self.firmware_ready = True
        return hid.Device.GetSetStatus(data=packet[2:], status=hid.Device.GetSetReturn.SUCCESS)

    def set_report(self, rid, kind, size, data):
        out(stage='feature_set', report=hex(rid), length=size)
        if rid in (3, 0xf0, 0xf1, 0xf2):
            self.auth_requests += 1
        return hid.Device.GetSetStatus(status=hid.Device.GetSetReturn.ERR_UNSUPPORTED_REQUEST)

    def state_report(self, b0=8, b1=0, b2=0):
        self.seq = (self.seq + 1) & 63
        return ds4_input(self.seq, self.full, b0, b1, b2)

    def report(self, cross, hat=8):
        return self.state_report(hat | (0x20 if cross else 0))


async def experiment():
    radio=NativeRadio()
    try:
        cfg=DeviceConfiguration(name='Wireless Controller' if KIND == 'dualshock4' else 'DualSense Wireless Controller',class_of_device=0x2508,
            classic_enabled=True,le_enabled=False,classic_sc_enabled=False,
            classic_smp_enabled=False,classic_accept_any=False,discoverable=False)
        dev=Device.from_config_with_hci(cfg,radio.source,radio)
        pad=(DualShock4Pad if KIND == 'dualshock4' else Pad)(dev)
        record=RECORD.read_bytes()
        descriptor=validate_record(record, PAD)
        dev.sdp_service_records=sdp_records(descriptor, PRODUCT_ID)
        sdp_request=dev.sdp_server.on_pdu
        def trace_sdp(data):
            out(stage='SDP_request',pdu=data[0],length=len(data),peer=str(dev.sdp_server.channel.connection.peer_address),peer_mtu=dev.sdp_server.channel.peer_mtu)
            sdp_request(data)
        dev.sdp_server.on_pdu=trace_sdp
        sdp_response=dev.sdp_server.send_response
        def trace_sdp_response(response):
            out(stage='SDP_response',length=len(bytes(response)),continuation=bool(getattr(response,'continuation_state',b'\x00')!=b'\x00'))
            sdp_response(response)
        dev.sdp_server.send_response=trace_sdp_response
        dev.pairing_config_factory=lambda _:PairingConfig(sc=False,mitm=False,bonding=False,
            delegate=NoNewPairing(io_capability=PairingDelegate.NO_OUTPUT_NO_INPUT))
        await asyncio.wait_for(dev.power_on(),20)
        if bytes(dev.public_address.address_bytes)!=bytes.fromhex(ORIGINAL.replace(':',''))[::-1]:
            raise RuntimeError('Unexpected original hci0 address')
        await dev.host.send_command(hci.HCI_Command(bytes.fromhex(PAD.replace(':',''))[::-1],op_code=0xfc01))
        await asyncio.wait_for(dev.power_on(),20)
        if bytes(dev.public_address.address_bytes)!=bytes.fromhex(PAD.replace(':',''))[::-1]:
            raise RuntimeError('Controller identity did not activate')
        out(stage='hci0_identity_active',address=PAD)
        original_send=dev.host.send_command
        async def faithful_send(command,*args,**kwargs):
            if isinstance(command,hci.HCI_Create_Connection_Command):
                command.allow_role_switch=0
                command.page_scan_repetition_mode=1
                out(stage='page_parameters',allow_role_switch=0,page_scan_repetition=1)
            result=await original_send(command,*args,**kwargs)
            if command.op_code in (0x080f,0x0c1c,0x0c1a,0x0c19):
                rp=result.return_parameters
                raw=rp if isinstance(rp,bytes) else getattr(rp,'data',b'')
                status=getattr(rp,'status',raw[0] if raw else None)
                out(stage='radio_command_result',opcode=hex(command.op_code),status=status)
                if status != 0:
                    raise RuntimeError('Radio setting was not accepted')
            return result
        dev.host.send_command=faithful_send
        original_async=dev.send_async_command
        async def faithful_page(command,*args,**kwargs):
            if isinstance(command,hci.HCI_Create_Connection_Command):
                command=hci.HCI_Create_Connection_Command(bd_addr=command.bd_addr,packet_type=command.packet_type,page_scan_repetition_mode=1,reserved=0,clock_offset=0,allow_role_switch=0)
                out(stage='page_parameters',allow_role_switch=0,page_scan_repetition=1)
            return await original_async(command,*args,**kwargs)
        dev.send_async_command=faithful_page
        await dev.host.send_command(hci.HCI_Command(struct.pack('<H',0x0005),op_code=0x080f))
        out(stage='link_policy_enabled',role_switch=True,sniff=True)
        await dev.host.send_command(hci.HCI_Command(struct.pack('<HH',0x0400,0x0120),op_code=0x0c1c))
        await dev.host.send_command(hci.HCI_Command(bytes([2]),op_code=0x0c1a))
        scan=await dev.host.send_command(hci.HCI_Command(b'',op_code=0x0c19))
        parameters=scan.return_parameters
        parameters=getattr(parameters,'data',parameters)
        out(stage='page_scan_enabled',value=parameters[1] if isinstance(parameters,bytes) and len(parameters)>1 else getattr(parameters,'scan_enable',None))
        dev.keystore=MemoryKeyStore()
        candidate=record[16:32]
        base=int(CONSOLE.replace(':',''),16)
        peers=[':'.join(f'{v:02X}' for v in n.to_bytes(6,'big')) for n in (base,base^1,base+1)]
        for peer in peers:
            for name in (peer,str(hci.Address(peer,hci.AddressType.PUBLIC_DEVICE))):
                await dev.keystore.update(name,PairingKeys(link_key=PairingKeys.Key(candidate,False)))
        async def provide_key(address):
            key=await dev.get_link_key(address)
            out(stage='console_link_key_requested',peer=str(address),candidate_provided=key is not None)
            return key
        dev.host.link_key_provider=provide_key
        def connected(c):
            out(stage='console_baseband_link',peer=str(c.peer_address))
            if str(c.peer_address).split('/')[0]!=CONSOLE:
                pad.full=False
                pad.calibrated=False
            c.on(c.EVENT_CONNECTION_AUTHENTICATION,lambda:out(stage='console_link_authenticated'))
            c.on(c.EVENT_CONNECTION_ENCRYPTION_CHANGE,lambda:out(stage='console_encryption',encrypted=c.is_encrypted))
            c.on(c.EVENT_DISCONNECTION,lambda reason:out(stage='console_disconnected',reason=int(reason)))
        dev.on(dev.EVENT_CONNECTION,connected)
        dev.host.on('role_change',lambda *a:out(stage='role_change',details=[str(x) for x in a]))
        accept_tasks=[asyncio.create_task(dev.accept(hci.Address(peer,hci.AddressType.PUBLIC_DEVICE),timeout=65)) for peer in peers]
        try:
            await asyncio.sleep(.1)
            out(stage='calling_console',address=CONSOLE)
            conn=await connect_or_accept(
                lambda: dev.connect(CONSOLE,transport=PhysicalTransport.BR_EDR,timeout=12),
                lambda: next((c for c in dev.connections.values()
                    if str(c.peer_address).split('/')[0] == CONSOLE), None),
                accept_tasks[0], (hci.HCI_Error, core.ConnectionError), CONSOLE, timeout=12)
            await asyncio.wait_for(conn.authenticate(),8)
            await asyncio.wait_for(conn.encrypt(),8)
            out(stage='candidate_link_key_validated',encrypted=conn.is_encrypted)
            await pad.one_x()
        finally:
            for task in accept_tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*accept_tasks,return_exceptions=True)
            out(stage='experiment_summary',x_sent=pad.x_sent,auth_requests=pad.auth_requests)
    finally:
        await radio.close()


def main():
    os.umask(0o077)
    try:
        configure_pad()
        guard()
        # Reject invalid material before reserving or resetting the adapter.
        validate_record(RECORD.read_bytes(), PAD)
        for report in FEATURE_SIZES[KIND]:
            validate_feature(report, (ROOT / f'feature-{report:02x}.bin').read_bytes(), KIND)
        sequence = os.environ.get('PS5_INPUT_SEQUENCE', '')
        steps = Pad.parse_sequence(sequence)
        if not sequence and os.environ.get('PS5_DIAGNOSTIC_ONLY') != '1':
            raise ValueError('Explicit sequence or neutral mode required')
        if Pad.plan_seconds(steps) > 20:
            raise ValueError('Sequence exceeds 20 seconds')
        seconds = 75
        with radio_session(sys.modules[__name__], seconds + 25):
            bluez('Powered','boolean','false')
            out(stage='hci0_temporarily_reserved')
            asyncio.run(asyncio.wait_for(experiment(), seconds))
    except Exception as exc:
        out(stage='experiment_failed',error_type=type(exc).__name__)
        raise SystemExit(1) from None


if __name__=='__main__':
    # Only our metadata events are emitted; dependency logs can contain PDUs.
    logging.disable(logging.CRITICAL)
    if len(sys.argv)>1 and sys.argv[1]=='--watchdog':
        watchdog(int(sys.argv[2]), int(sys.argv[3]), sys.argv[4], int(sys.argv[5]))
    else:
        main()
