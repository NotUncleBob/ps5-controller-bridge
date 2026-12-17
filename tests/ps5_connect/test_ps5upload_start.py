"""The setup can start only the official helper on an already liberated PS5."""

import hashlib
import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import AsyncMock, Mock, patch


ROOT = Path(__file__).resolve().parents[2] / "custom_components" / "ps5_connect"
package = types.ModuleType("ps5upload_start_test")
package.__path__ = [str(ROOT)]
sys.modules[package.__name__] = package
api = types.ModuleType(package.__name__ + ".api")


class EngineError(Exception):
    pass


api.EngineError = EngineError
sys.modules[api.__name__] = api
wire = types.ModuleType(package.__name__ + ".ava_wire")
wire.address = lambda console: (console, 9120)
sys.modules[wire.__name__] = wire
release = types.ModuleType(package.__name__ + ".release_status")
release.LATEST_URL = "https://api.github.com/repos/phantomptr/ps5upload/releases/latest"
release.version = lambda tag: tag.removeprefix("v") if isinstance(tag, str) and tag.startswith("v13.") else None
release.newer = lambda current, latest: (tuple(map(int, current.split("."))) <
                                         tuple(map(int, latest.split("."))))
sys.modules[release.__name__] = release
try:
    import aiohttp  # noqa: F401
except ImportError:
    aiohttp = types.ModuleType("aiohttp")
    aiohttp.ClientError = type("ClientError", (Exception,), {})
    aiohttp.ClientTimeout = lambda **_: None
    sys.modules["aiohttp"] = aiohttp
spec = importlib.util.spec_from_file_location(package.__name__ + ".ps5upload_start",
                                              ROOT / "ps5upload_start.py")
start = importlib.util.module_from_spec(spec)
spec.loader.exec_module(start)


def metadata(image):
    target = "13.1.38"
    return {"tag_name": "v" + target, "draft": False, "prerelease": False,
            "assets": [{"name": "ps5upload-" + target + ".elf", "size": len(image),
                        "digest": "sha256:" + hashlib.sha256(image).hexdigest(),
                        "browser_download_url": "https://github.com/phantomptr/ps5upload/"
                        "releases/download/v" + target + "/ps5upload-" + target + ".elf"}]}


class Response:
    def __init__(self, payload=None, image=None):
        self.status = 200
        self.payload = payload
        self.image = image
        self.content_length = len(image) if image is not None else None
        self.content = self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False

    async def json(self):
        return self.payload

    async def iter_chunked(self, _):
        yield self.image


class StartTests(unittest.IsolatedAsyncioTestCase):
    def test_accepts_only_official_stable_asset(self):
        image = b"\x7fELFtest"
        self.assertEqual(start.release_asset(metadata(image))["size"], len(image))
        for change in ({"prerelease": True}, {"draft": True}):
            with self.assertRaises(EngineError):
                start.release_asset({**metadata(image), **change})
        wrong = metadata(image)
        wrong["assets"][0]["browser_download_url"] = "https://example.com/file.elf"
        with self.assertRaises(EngineError):
            start.release_asset(wrong)

    async def test_running_app_is_not_sent_again(self):
        with patch.object(start, "_listening", AsyncMock(return_value=True)) as listening:
            result = await start.start_ps5upload(Mock(), "192.168.1.50")
        self.assertEqual(result, {"listening": True, "already_running": True})
        listening.assert_awaited_once_with("192.168.1.50", start.AVA_PORT)

    async def test_no_send_for_public_address_or_unreachable_console(self):
        with patch.object(start, "_listening", AsyncMock()) as listening:
            with self.assertRaises(EngineError):
                await start.start_ps5upload(Mock(), "8.8.8.8")
            listening.assert_not_awaited()
            listening.side_effect = [None]
            with self.assertRaises(EngineError):
                await start.start_ps5upload(Mock(), "192.168.1.50")

    async def test_download_is_verified_before_sending(self):
        image = b"\x7fELFofficial"
        session = Mock()
        session.get.side_effect = [Response(metadata(image)), Response(image=image)]
        with (patch.object(start, "_listening", AsyncMock(side_effect=[False, False, True])),
              patch.object(start.asyncio, "to_thread", AsyncMock()) as send):
            result = await start.start_ps5upload(session, "192.168.1.50")
        self.assertEqual(result["version"], "13.1.38")
        send.assert_awaited_once_with(start._send_official_elf, "192.168.1.50", image)

    async def test_update_sends_official_elf_even_when_old_service_is_running(self):
        image = b"\x7fELFofficial"
        session = Mock()
        session.get.side_effect = [Response(metadata(image)), Response(image=image)]
        with (patch.object(start, "_listening", AsyncMock(side_effect=[True, True])) as listening,
              patch.object(start.asyncio, "to_thread", AsyncMock()) as send):
            result = await start.update_ps5upload(session, "192.168.1.50", "13.1.37")
        self.assertEqual(result, {"updated": True, "version": "13.1.38"})
        send.assert_awaited_once_with(start._send_official_elf, "192.168.1.50", image)
        self.assertEqual(listening.await_args_list[0].args, ("192.168.1.50", start.AVA_PORT))

    async def test_update_rejects_checksum_mismatch_before_sending(self):
        image = b"\x7fELFofficial"
        altered = b"\x7fELFchanged!"
        self.assertEqual(len(image), len(altered))
        session = Mock()
        session.get.side_effect = [Response(metadata(image)), Response(image=altered)]
        with patch.object(start.asyncio, "to_thread", AsyncMock()) as send:
            with self.assertRaises(EngineError):
                await start.update_ps5upload(session, "192.168.1.50", "13.1.37")
        send.assert_not_awaited()

    async def test_update_does_not_send_same_or_older_release(self):
        image = b"\x7fELFofficial"
        session = Mock()
        session.get.side_effect = [Response(metadata(image)), Response(image=image)]
        with (patch.object(start, "_listening", AsyncMock()) as listening,
              patch.object(start.asyncio, "to_thread", AsyncMock()) as send):
            with self.assertRaises(EngineError):
                await start.update_ps5upload(session, "192.168.1.50", "13.1.38")
        listening.assert_not_awaited()
        send.assert_not_awaited()

    async def test_checksum_mismatch_never_reaches_loader(self):
        image = b"\x7fELFofficial"
        altered = b"\x7fELFaltered!"
        self.assertEqual(len(image), len(altered))
        session = Mock()
        session.get.side_effect = [Response(metadata(image)), Response(image=altered)]
        with (patch.object(start, "_listening", AsyncMock(side_effect=[False])),
              patch.object(start.asyncio, "to_thread", AsyncMock()) as send):
            with self.assertRaises(EngineError):
                await start.start_ps5upload(session, "192.168.1.50")
        send.assert_not_awaited()

    async def test_app_starting_during_download_is_not_sent_again(self):
        image = b"\x7fELFofficial"
        session = Mock()
        session.get.side_effect = [Response(metadata(image)), Response(image=image)]
        with (patch.object(start, "_listening", AsyncMock(side_effect=[False, True])),
              patch.object(start.asyncio, "to_thread", AsyncMock()) as send):
            result = await start.start_ps5upload(session, "192.168.1.50")
        self.assertEqual(result, {"listening": True, "already_running": True})
        send.assert_not_awaited()

    async def test_console_disappearing_during_download_is_not_sent(self):
        image = b"\x7fELFofficial"
        session = Mock()
        session.get.side_effect = [Response(metadata(image)), Response(image=image)]
        with (patch.object(start, "_listening", AsyncMock(side_effect=[False, None])),
              patch.object(start.asyncio, "to_thread", AsyncMock()) as send):
            with self.assertRaises(EngineError):
                await start.start_ps5upload(session, "192.168.1.50")
        send.assert_not_awaited()

    async def test_waits_for_existing_loader_without_empty_probe(self):
        image = b"\x7fELFofficial"
        session = Mock()
        session.get.side_effect = [Response(metadata(image)), Response(image=image)]
        with (patch.object(start, "_listening", AsyncMock(side_effect=[False, False, False, True])) as listening,
              patch.object(start.asyncio, "to_thread", AsyncMock(
                  side_effect=[start.LoaderUnavailable("not ready"), None])) as send,
              patch.object(start.asyncio, "sleep", AsyncMock()) as sleep):
            result = await start.start_ps5upload(session, "192.168.1.50")
        self.assertTrue(result["listening"])
        self.assertEqual(send.await_count, 2)
        sleep.assert_awaited_once_with(2)
        self.assertEqual([call.args[0] for call in listening.await_args_list],
                         ["192.168.1.50"] * 4)


if __name__ == "__main__":
    unittest.main()
