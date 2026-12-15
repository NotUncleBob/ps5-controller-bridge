"""Release comparison and safe read-only metadata handling."""

import importlib.util
from pathlib import Path
import unittest


SOURCE = Path(__file__).resolve().parents[2] / "custom_components" / "ps5_connect" / "release_status.py"
spec = importlib.util.spec_from_file_location("ps5_connect_release_status_test", SOURCE)
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)


class Response:
    def __init__(self, payload, status=200):
        self.payload = payload
        self.status = status

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False

    async def json(self):
        return self.payload


class Session:
    def __init__(self, response):
        self.response = response
        self.calls = 0

    def get(self, *_args, **_kwargs):
        self.calls += 1
        return self.response


class ReleaseStatusTests(unittest.IsolatedAsyncioTestCase):
    async def test_numeric_version_comparison(self):
        self.assertTrue(release.newer("13.1.9", "v13.1.10"))
        self.assertFalse(release.newer("13.2.0", "13.1.99"))
        self.assertIsNone(release.newer("unknown", "13.2.0"))

    async def test_accepts_stable_release_and_caches_it(self):
        status = release.ReleaseStatus()
        session = Session(Response({"tag_name": "v13.1.38", "draft": False,
                                    "prerelease": False}))
        self.assertTrue(await status.refresh(session))
        self.assertEqual(status.latest, "13.1.38")
        self.assertFalse(await status.refresh(session))
        self.assertEqual(session.calls, 1)

    async def test_rejects_prerelease_and_unexpected_version(self):
        for payload in ({"tag_name": "v13.1.39", "prerelease": True},
                        {"tag_name": "unsafe/path"}):
            status = release.ReleaseStatus()
            self.assertFalse(await status.refresh(Session(Response(payload))))
            self.assertIsNone(status.latest)


if __name__ == "__main__":
    unittest.main()
