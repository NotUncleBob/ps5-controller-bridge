"""AVA1 v1 control channel, Noise XX initiator and display-code pairing."""

import hmac
from hashlib import blake2b
from secrets import token_bytes
from struct import pack

from cryptography.hazmat.primitives.asymmetric.x25519 import (
    X25519PrivateKey, X25519PublicKey,
)
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305


def digest(data, key=b""):
    return blake2b(data, key=key, digest_size=32).digest()


def split(chain, material=b""):
    """Noise HKDF with two 64-byte outputs."""
    prk = hmac.digest(chain, material, "blake2b")
    first = hmac.digest(prk, b"\x01", "blake2b")
    return first, hmac.digest(prk, first + b"\x02", "blake2b")


def nonce(counter):
    return pack("<IQ", 0, counter)


def exchange(private, public):
    # cryptography rejects all-zero X25519 shared secrets.
    return private.exchange(X25519PublicKey.from_public_bytes(public))


class Noise:
    """Single-use Noise_XX_25519_ChaChaPoly_BLAKE2b handshake."""

    def __init__(self, identity, ephemeral=None, prologue=b"AVA1 v1"):
        self.static = X25519PrivateKey.from_private_bytes(identity)
        self.e = X25519PrivateKey.from_private_bytes(ephemeral or token_bytes(32))
        self.chain = self.h = b"Noise_XX_25519_ChaChaPoly_BLAKE2b".ljust(64, b"\0")
        self.mix(prologue)

    def mix(self, data):
        self.h = blake2b(self.h + data).digest()
        return data

    def key(self, material):
        self.chain, key = split(self.chain, material)
        return ChaCha20Poly1305(key[:32])

    def first(self, payload):
        return self.mix(self.e.public_key().public_bytes_raw()) + self.mix(payload)

    def second(self, msg):
        if len(msg) < 96:
            raise ValueError("Short Noise response")
        self.remote_e = self.mix(msg[:32])
        ee = self.key(exchange(self.e, self.remote_e))
        self.peer = ee.decrypt(nonce(0), msg[32:80], self.h)
        self.mix(msg[32:80])
        self.es = self.key(exchange(self.e, self.peer))
        info = self.es.decrypt(nonce(0), msg[80:], self.h)
        self.mix(msg[80:])
        return info

    def third(self, payload):
        public = self.static.public_key().public_bytes_raw()
        prefix = self.mix(self.es.encrypt(nonce(1), public, self.h))
        se = self.key(exchange(self.static, self.remote_e))
        return prefix + self.mix(se.encrypt(nonce(0), payload, self.h))

    def lanes(self):
        return tuple(ChaCha20Poly1305(digest(b"AVA1 lane" + bytes(34), key[:32]))
                     for key in split(self.chain))


def generator(transcript, code):
    """Elligator2 u-coordinate per AVA1 section 4.6."""
    if len(code) != 6 or not code.isascii() or not code.isdecimal():
        raise ValueError("Expected six digits")
    hidden = digest(b"AVA1 CPace" + transcript + code.encode("ascii"))
    r = int.from_bytes(hidden, "little") & ((1 << 254) - 1)
    p = 2**255 - 19
    w = -486662 * pow(1 + 2*r*r, p-2, p) % p
    gw = w * (w*w + 486662*w + 1) % p
    u = w if pow(gw, (p-1)//2, p) != p-1 else (-w-486662) % p
    return u.to_bytes(32, "little")


class PairProof:
    def __init__(self, transcript, code, scalar=None):
        self.h = transcript
        self.scalar = X25519PrivateKey.from_private_bytes(scalar or token_bytes(32))
        self.public = exchange(self.scalar, generator(transcript, code))

    def proofs(self, remote):
        shared = exchange(self.scalar, remote)
        key = digest(b"AVA1 CPace K" + self.h + shared + self.public + remote)
        return digest(b"client" + self.h, key), digest(b"server" + self.h, key)
