"""Pairing setup never saves an identity before the console verifies it."""

import importlib.util
from pathlib import Path
import sys
import types
import unittest


ROOT = Path(__file__).resolve().parents[2] / "custom_components" / "ps5_connect"
package = types.ModuleType("onboarding_under_test")
package.__path__ = [str(ROOT)]
sys.modules[package.__name__] = package
wire = types.ModuleType("onboarding_under_test.ava_wire")


class PairingError(Exception):
    pass


wire.PairingError = PairingError
wire.Session = object
sys.modules[wire.__name__] = wire
spec = importlib.util.spec_from_file_location(
    "onboarding_under_test.ava_onboarding", ROOT / "ava_onboarding.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class FakeSession:
    instances = []

    def __init__(self, console, identity):
        self.console, self.identity = console, identity
        self.peer = bytes.fromhex("22" * 32)
        self.paired = False
        self.closed = False
        self.methods = []
        self.instances.append(self)

    async def start(self):
        pass

    async def pair(self, code):
        if code != "123456":
            raise PairingError("denied")
        self.paired = True

    async def rpc(self, method):
        self.methods.append(method)
        return {"version": "test"}

    def close(self):
        self.closed = True


class PairingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        FakeSession.instances.clear()
        self.manager = module.PairingManager(FakeSession)

    async def test_verified_code_returns_identity_and_closes_session(self):
        self.assertEqual(await self.manager.begin("entry", "console.local"),
                         {"paired": False, "code_required": True, "expires_in": 60})
        session = FakeSession.instances[-1]
        self.assertFalse(session.closed)
        result = await self.manager.finish("entry", "123456")
        self.assertEqual(result["identity"], session.identity.hex())
        self.assertEqual(result["peer"], session.peer.hex())
        self.assertEqual(session.methods, [1])
        self.assertTrue(session.closed)
        self.assertNotIn("entry", self.manager.pending)

    async def test_denied_code_discards_session(self):
        await self.manager.begin("entry", "console.local")
        session = FakeSession.instances[-1]
        with self.assertRaises(PairingError):
            await self.manager.finish("entry", "000000")
        self.assertTrue(session.closed)
        self.assertNotIn("entry", self.manager.pending)

    async def test_new_attempt_closes_previous_session(self):
        await self.manager.begin("entry", "console.local")
        first = FakeSession.instances[-1]
        await self.manager.begin("entry", "console.local")
        self.assertTrue(first.closed)
        self.assertFalse(FakeSession.instances[-1].closed)


if __name__ == "__main__":
    unittest.main()
