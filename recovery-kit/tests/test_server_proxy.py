import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import types
import unittest
from unittest.mock import patch


PROXY = Path(__file__).resolve().parents[1] / "server" / "proxy.py"
UUID = "12345678-1234-1234-1234-123456789abc"


class Response:
    def __init__(self, status_code, body):
        self.status_code = status_code
        self.body = body
        self.headers = {}
        self.text = body.decode() if isinstance(body, bytes) else body

    @classmethod
    def make(cls, status, body, headers):
        response = cls(status, body)
        response.headers.update(headers)
        return response

    def json(self):
        return json.loads(self.text)


class Flow:
    def __init__(self, path, method="GET", response=None):
        self.request = types.SimpleNamespace(path=path, method=method)
        self.response = response
        self.metadata = {}


class ProxyTests(unittest.TestCase):
    def test_exact_override_forward_and_ack(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            config = {"runtime_root": str(root), "headband_uuid": UUID, "sha256": "a" * 64,
                      "version": "4.7.11+PRODUCTION", "firmware_url": "https://ota.example.org/firmware/bundle.tar.bz2", "skip_content": False}
            config_file = root / "config.json"
            config_file.write_text(json.dumps(config))
            (root / "state").mkdir()
            marker = root / "state" / "armed.json"
            fake_http = types.SimpleNamespace(Response=Response, HTTPFlow=Flow)
            with patch.dict(sys.modules, {"mitmproxy": types.SimpleNamespace(http=fake_http)}), patch.dict(os.environ, {"DREEM_OTA_CONFIG": str(config_file)}):
                spec = importlib.util.spec_from_file_location("dreem_ota_proxy_test", PROXY)
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
            exact = f"/v1/dreem/headband/headband/{UUID}/download/"
            unrelated = "/v1/dreem/headband/headband/99999999-1234-1234-1234-123456789abc/download/"
            flow = Flow(exact)
            module.request(flow)
            self.assertIsNone(flow.response)
            marker.write_text(json.dumps({"headband_uuid": UUID, "sha256": "a" * 64, "run_id": "run-one", "expires_epoch": time.time() + 100}))
            flow = Flow("/?.rythm.co" + exact)
            module.request(flow)
            self.assertEqual(flow.request.path, exact)
            self.assertEqual(flow.response.json()["url"], config["firmware_url"])
            other = Flow(unrelated)
            module.request(other)
            self.assertIsNone(other.response)
            wrong_method = Flow(f"/v1/dreem/headband/headband/{UUID}/downloaded/", "GET", Response(200, b"{}"))
            module.request(wrong_method)
            module.response(wrong_method)
            ack = Flow(f"/v1/dreem/headband/headband/{UUID}/downloaded/", "POST", Response(200, b"{}"))
            module.request(ack)
            module.response(ack)
            events = [json.loads(line) for line in (root / "events" / "proxy.jsonl").read_text().splitlines()]
            self.assertEqual(events[-1]["event"], "downloaded_acknowledged")
            self.assertEqual(events[-1]["run_id"], "run-one")
            self.assertEqual(events[-2]["event"], "downloaded_unexpected_method")
            self.assertNotIn("headers", events[-1])
            marker.write_text(json.dumps({"headband_uuid": UUID, "sha256": "a" * 64, "run_id": "run-one", "expires_epoch": time.time() - 1}))
            expired = Flow(exact)
            module.request(expired)
            self.assertIsNone(expired.response)


if __name__ == "__main__":
    unittest.main()
