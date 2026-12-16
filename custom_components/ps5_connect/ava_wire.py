"""Bounded AVA1 control session for PS5Upload. No data lanes or generic RPC."""

import asyncio
from contextlib import contextmanager
from hmac import compare_digest
import json
import re
from secrets import token_bytes
from struct import pack, unpack_from
from time import monotonic_ns
from urllib.parse import urlsplit

from cryptography.exceptions import InvalidTag

from .api import EngineError
from .ava_crypto import Noise, PairProof, digest, nonce

END = bytes(2)
MAX_BODY = 65536
FILE_CHUNK = 57344
MAX_COVER_CHUNKS = 80
MAX_COVER_OFFSET = (MAX_COVER_CHUNKS - 1) * FILE_CHUNK
MAX_AVATAR_OFFSET = 524288
APP_ROOTS = ("/user/appmeta", "/user/app", "/mnt/ext0/user/app", "/mnt/ext1/user/app")
AVATAR_PATH = re.compile(
    r"/system_data/priv/cache/profile/0x[0-9A-F]{8}/(?:avatar|picture)\.png\Z"
)


class RpcError(EngineError):
    """The console rejected one RPC while the channel remained usable."""


class AvaTransportError(EngineError):
    """A temporary socket or timeout failure interrupted an AVA1 request."""


class AvaProtocolError(EngineError):
    """The AVA1 peer returned malformed or unauthenticated data."""


class PairingError(EngineError):
    """An explicit pairing action is needed."""


@contextmanager
def translate_errors():
    try:
        yield
    except (OSError, EOFError) as exc:
        raise AvaTransportError(f"AVA1 communication failed ({type(exc).__name__})") from exc
    except (ValueError, InvalidTag, OverflowError) as exc:
        raise AvaProtocolError(f"Invalid AVA1 response ({type(exc).__name__})") from exc


def address(console):
    url = urlsplit("//" + console)
    if (not url.hostname or url.username or url.path or url.query or url.fragment
            or any(c.isspace() for c in console) or url.port == 0):
        raise ValueError("Invalid console address")
    return url.hostname, url.port or 9120


def header(kind, flags, channel, size):
    prefix = pack("<2sBBII", b"A1", kind, flags, channel, size)
    crc = 0xFFFFFFFF
    for byte in prefix:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ (0x82F63B78 if crc & 1 else 0)
    return prefix + pack("<I", crc ^ 0xFFFFFFFF)


def blob(value):
    return pack("<I", len(value)) + value


class Reader:
    def __init__(self, body):
        self.data = body
        self.pos = 0

    def take(self, size):
        if size > len(self.data) - self.pos:
            raise ValueError("Truncated message")
        self.pos += size
        return self.data[self.pos-size:self.pos]

    def number(self, size):
        return int.from_bytes(self.take(size), "little")

    def binary(self):
        return self.take(self.number(4))

    def text(self):
        return self.take(self.number(2)).decode("utf-8")

    def end(self):
        extensions = {}
        for _ in range(self.number(2)):
            tag = self.number(2)
            if tag in extensions:
                raise ValueError("Duplicate extension")
            extensions[tag] = self.binary()
        if self.pos != len(self.data):
            raise ValueError("Trailing bytes")
        return extensions


class Session:
    def __init__(self, console, identity, peer=None):
        self.console, self.identity, self.peer = console, identity, peer
        self.writer = self.heartbeat = self.expiry = None
        self.tx = self.rx = None
        self.sent = self.received = self.channel = 0
        self.paired = False

    def close(self):
        if self.expiry:
            self.expiry.cancel()
        if self.heartbeat:
            self.heartbeat.cancel()
        if self.writer:
            self.writer.close()

    async def send(self, kind, channel, body):
        if self.tx:
            head = header(kind, 1, channel, len(body)+16)
            body = self.tx.encrypt(nonce(self.sent), body, head[:12])
            self.sent += 1
        else:
            head = header(kind, 0, channel, len(body))
        self.writer.write(head + body)
        await self.writer.drain()

    async def keep_alive(self):
        seq = 0
        try:
            while True:
                await asyncio.sleep(2)
                seq += 1
                await self.send(9, 0, pack("<IQH", seq, monotonic_ns()//1000, 0))
        except (OSError, RuntimeError):
            self.writer.close()

    async def receive(self, expected, channel):
        while True:
            async with asyncio.timeout(12):
                raw = await self.reader.readexactly(16)
                kind, flags, cid, size = unpack_from("<BBII", raw, 2)
                if (raw != header(kind, flags, cid, size) or size > MAX_BODY
                        or flags & 1 != int(self.rx is not None)):
                    raise ValueError("Invalid AVA1 frame")
                body = await self.reader.readexactly(size)
            if self.rx:
                body = self.rx.decrypt(nonce(self.received), body, raw[:12])
                self.received += 1
            msg = Reader(body)
            if kind == 11:
                status = msg.number(2)
                if status in (1, 2):
                    raise PairingError("Open the pairing window on a trusted client")
                raise EngineError(f"AVA1 error {status}")
            if kind in (9, 10) and self.rx and cid == 0:
                msg.take(12)
                msg.end()
                if kind == 9:
                    await self.send(10, 0, body)
                continue
            if kind == expected and cid == channel:
                return msg
            if not flags & 2:
                raise ValueError("Unexpected AVA1 frame")

    async def start(self):
        try:
            with translate_errors():
                async with asyncio.timeout(10):
                    self.reader, self.writer = await asyncio.open_connection(*address(self.console))
                    await self.handshake()
            self.heartbeat = asyncio.create_task(self.keep_alive())
            if not self.paired:
                self.expiry = asyncio.get_running_loop().call_later(60, self.close)
        except BaseException:
            self.close()
            raise

    async def handshake(self):
        noise = Noise(self.identity)
        hello = noise.first(pack("<HHQH", 1, 1, 0, 0))
        await self.send(1, 0, blob(hello) + END)
        response = await self.receive(2, 0)
        info = Reader(noise.second(response.binary()))
        response.end()
        if self.peer is not None and not compare_digest(noise.peer, self.peer):
            raise PairingError("Console identity changed")
        if info.number(2) != 1 or not info.number(8) & 2:
            raise EngineError("AVA1 management unavailable")
        info.take(16)
        commitment = info.take(32)
        info.end()
        name = b"Home Assistant"
        client = token_bytes(16) + pack("<HH", 1, 1) + blob(pack("<H", len(name)) + name)
        await self.send(3, 0, blob(noise.third(client)) + END)
        self.tx, self.rx = noise.lanes()
        welcome = await self.receive(4, 0)
        known = welcome.number(1)
        if not compare_digest(digest(welcome.take(16)), commitment):
            raise ValueError("Bad pairing commitment")
        welcome.end()
        if known not in (0, 1) or (not known and self.peer is not None):
            raise PairingError("Pairing required")
        self.paired = bool(known)
        self.peer, self.transcript = noise.peer, noise.h

    async def request(self, kind, expected, payload):
        self.channel += 1
        await self.send(kind, self.channel, payload + END)
        return await self.receive(expected, self.channel)

    async def pair(self, code):
        if self.paired or self.writer.is_closing():
            raise PairingError("Pairing session expired")
        try:
            with translate_errors():
                async with asyncio.timeout(10):
                    proof = PairProof(self.transcript, code)
                    answer = await self.request(13, 14, proof.public)
                    client, server = proof.proofs(answer.take(32))
                    answer.end()
                    result = await self.request(5, 6, client)
                    accepted, mac = result.number(1), result.take(32)
                    result.end()
                    if accepted != 1 or not compare_digest(mac, server):
                        raise PairingError("Pairing denied")
                    self.paired = True
                    self.expiry.cancel()
        except BaseException:
            self.close()
            raise

    async def rpc(self, method, args=None):
        if not self.paired or method not in (1, 33, 38, 50, 51, 53, 56, 57, 59,
                                             80, 88, 90, 136, 137):
            raise EngineError("Unsupported AVA1 operation or missing pairing")
        if method == 80 and args not in ({"action": "standby"}, {"action": "shutdown"},
                                         {"action": "reboot"}):
            raise EngineError("Invalid console power action")
        with translate_errors():
            async with asyncio.timeout(60 if method == 50 else 20):
                text = b"" if args is None else json.dumps(args, separators=(",", ":")).encode()
                payload = b"" if method == 1 else blob(text) + END
                if method == 38:
                    if len(args) == 2:
                        avatar_path, offset = args
                        if not isinstance(avatar_path, str) or not AVATAR_PATH.fullmatch(avatar_path):
                            raise EngineError("Invalid avatar request")
                        path = avatar_path.encode()
                        max_offset = MAX_AVATAR_OFFSET
                    else:
                        root, tid, offset = args
                        if root not in APP_ROOTS or not re.fullmatch("[A-Z]{4}[0-9]{5}", tid):
                            raise EngineError("Invalid cover request")
                        suffix = "icon0.png" if root == APP_ROOTS[0] else "sce_sys/icon0.png"
                        path = f"{root}/{tid}/{suffix}".encode()
                        max_offset = MAX_COVER_OFFSET
                    if not isinstance(offset, int) or offset < 0 or offset > max_offset:
                        raise EngineError("Invalid file offset")
                    payload = pack("<H", len(path)) + path + pack("<QIIH", offset, FILE_CHUNK, 0, 0)
                if method == 33:
                    root, offset = args
                    if root not in APP_ROOTS:
                        raise EngineError("Not an application directory")
                    payload = pack("<H", len(root)) + root.encode() + pack("<IHH", offset, 256, 0)
                reply = await self.request(96, 97, pack("<H", method) + blob(payload))
                status, data = reply.number(2), Reader(reply.binary())
                reply.end()
                if status:
                    raise RpcError(f"AVA1 method {method} returned status {status}")
                if method == 38:
                    chunk, eof = data.binary(), data.number(1)
                    data.end()
                    return chunk, bool(eof)
                if method == 33:
                    records = Reader(data.binary())
                    names = []
                    while records.pos < len(records.data):
                        item = Reader(records.binary())
                        names.append(item.text())
                        item.take(9)
                        item.end()
                    data.number(4)
                    more = bool(data.number(1))
                    data.end()
                    return names, more
                if method == 1:
                    info = {k: data.text() for k in ("version", "platform", "name")}
                    data.end()
                    return info
                raw = data.binary()
                extensions = data.end()
                value = json.loads(raw) if raw else {}
                if not isinstance(value, dict) or value.get("ok") is False:
                    raise EngineError(f"AVA1 method {method} failed")
                # A successful status query may report a failed or expired PIN.
                # Preserve the account comparison, but never offer that PIN again.
                if method == 137 and value.get("state") in ("failed", "timeout"):
                    value["pin"] = ""
                    value["seconds_left"] = 0
                    value["err"] = ("El PIN caducó." if value["state"] == "timeout"
                                    else "La consola no confirmó el emparejamiento.")
                elif value.get("err"):
                    raise EngineError(f"AVA1 method {method} failed")
                if extensions.get(1, b"\0") != b"\0":
                    value["truncated"] = True
                return value
