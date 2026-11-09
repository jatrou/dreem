import importlib.util
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

try:
    from mitmproxy import http
except ImportError:
    http = None


@unittest.skipUnless(http is not None, "mitmproxy is required")
class FirmwareProxyTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        module_path = Path(__file__).resolve().parents[1] / "experiments/backend/capture_firmware_proxy.py"
        spec = importlib.util.spec_from_file_location("synthetic_firmware_proxy", module_path)
        self.proxy = importlib.util.module_from_spec(spec)
        with mock.patch.dict(os.environ, {
            "DREEM_PROXY_CAPTURE_DIR": self.directory.name,
            "DREEM_RECOVERY_ARMED": "1",
            "DREEM_RECOVERY_HEADBAND_UUID": "owned-test-headset",
            "DREEM_RECOVERY_FIRMWARE_URL": "https://recovery.example/firmware.tar.bz2",
            "DREEM_RECOVERY_LATEST_VERSION": "4.7.17+PRODUCTION",
            "DREEM_RECOVERY_SKIP_CONTENT": "1",
        }):
            spec.loader.exec_module(self.proxy)

    def flow(self, path, method="GET"):
        return SimpleNamespace(
            request=http.Request.make(method, "https://recovery.example" + path),
            response=None, metadata={}, id="synthetic-flow",
        )

    def test_query_bypass_restores_api_path_and_returns_owned_download(self):
        flow = self.flow("/?.rythm.co/v1/dreem/headband/headband/owned-test-headset/download/")
        self.proxy.request(flow)
        self.assertEqual(flow.request.path, "/v1/dreem/headband/headband/owned-test-headset/download/")
        self.assertEqual(flow.response.status_code, 200)
        self.assertEqual(flow.response.json()["url"], self.proxy.RECOVERY_FIRMWARE_URL)

    def test_other_headsets_and_write_methods_are_never_overridden(self):
        for headset, method in (("another-headset", "GET"), ("owned-test-headset", "POST")):
            with self.subTest(headset=headset, method=method):
                flow = self.flow(f"/v1/dreem/headband/headband/{headset}/download/", method)
                self.proxy.request(flow)
                self.assertIsNone(flow.response)

    def test_disarmed_proxy_only_restores_path(self):
        self.proxy.RECOVERY_ARMED = False
        flow = self.flow("/?.rythm.co/v1/dreem/headband/headband/owned-test-headset/latest/")
        self.proxy.request(flow)
        self.assertIsNone(flow.response)
        self.assertTrue(flow.request.path.startswith("/v1/dreem/"))

    def test_headset_metadata_updates_both_version_fields(self):
        flow = self.flow("/v1/dreem/headband/headband/owned-test-headset/")
        flow.response = http.Response.make(200, json.dumps({
            "firmware": {"version": "old"},
            "batch": {"firmware": {"version": "old"}},
        }), {"Content-Type": "application/json"})
        self.proxy.response(flow)
        body = flow.response.json()
        self.assertEqual(body["firmware"]["version"], self.proxy.RECOVERY_LATEST_VERSION)
        self.assertEqual(body["batch"]["firmware"]["version"], self.proxy.RECOVERY_LATEST_VERSION)

    def test_content_details_skip_can_be_disabled(self):
        path = "/v1/dreem/headband/configuration/owned-test-headset/content_details/"
        flow = self.flow(path)
        self.proxy.request(flow)
        self.assertEqual(flow.response.json(), [])
        self.proxy.RECOVERY_SKIP_CONTENT = False
        passthrough = self.flow(path)
        self.proxy.request(passthrough)
        self.assertIsNone(passthrough.response)


if __name__ == "__main__":
    unittest.main()
