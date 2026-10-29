"""Optional real mitmdump test with localhost-only synthetic upstream."""

import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import time
import unittest
from urllib.request import Request, urlopen


PROXY = Path(__file__).resolve().parents[1] / "server" / "proxy.py"
UUID = "12345678-1234-1234-1234-123456789abc"


def free_port():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


class SyntheticAPI(BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps({"upstream": True, "path": self.path,
                           "firmware": {"version": "old"}, "batch": {"firmware": {"version": "old"}}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        self.send_response(204)
        self.end_headers()

    def log_message(self, *args):
        pass


@unittest.skipUnless(shutil.which("mitmdump"), "mitmdump not installed")
class RealProxyTests(unittest.TestCase):
    def test_real_addon_localhost_only(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "state").mkdir()
            (root / "events").mkdir()
            (root / "proxy-state").mkdir()
            firmware_url = "https://ota.example.org/firmware/bundle.tar.bz2"
            config = {"runtime_root": str(root), "headband_uuid": UUID, "sha256": hashlib.sha256(b"fixture").hexdigest(),
                      "version": "4.7.11+PRODUCTION", "firmware_url": firmware_url, "skip_content": False}
            config_file = root / "config.json"
            config_file.write_text(json.dumps(config))
            upstream_port = free_port()
            proxy_port = free_port()
            upstream = ThreadingHTTPServer(("127.0.0.1", upstream_port), SyntheticAPI)
            import threading
            thread = threading.Thread(target=upstream.serve_forever, daemon=True)
            thread.start()
            env = os.environ.copy()
            env["DREEM_OTA_CONFIG"] = str(config_file)
            process = subprocess.Popen([
                shutil.which("mitmdump"), "--mode", f"reverse:http://127.0.0.1:{upstream_port}",
                "--listen-host", "127.0.0.1", "--listen-port", str(proxy_port),
                "-s", str(PROXY), "--set", f"confdir={root / 'proxy-state'}",
            ], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
            try:
                for _ in range(100):
                    try:
                        with socket.create_connection(("127.0.0.1", proxy_port), timeout=0.1):
                            break
                    except OSError:
                        if process.poll() is not None:
                            self.fail("mitmdump exited during startup: " + process.stderr.read())
                        time.sleep(0.05)
                else:
                    self.fail("mitmdump did not listen on localhost")
                exact = f"/v1/dreem/headband/headband/{UUID}/download/"
                base = f"http://127.0.0.1:{proxy_port}"
                self.assertTrue(json.load(urlopen(base + exact))["upstream"])
                now = time.time()
                (root / "state" / "armed.json").write_text(json.dumps({"headband_uuid": UUID, "sha256": config["sha256"], "run_id": "synthetic-run", "expires_epoch": now + 100}))
                self.assertEqual(json.load(urlopen(base + exact))["url"], firmware_url)
                self.assertEqual(json.load(urlopen(base + "/?.rythm.co" + exact.replace("download/", "latest/")))["version"], config["version"])
                wrong = exact.replace(UUID, "99999999-1234-1234-1234-123456789abc")
                self.assertTrue(json.load(urlopen(base + wrong))["upstream"])
                ack = Request(base + exact.replace("download/", "downloaded/"), data=b"{}", method="POST")
                self.assertEqual(urlopen(ack).status, 204)
                events = [json.loads(line) for line in (root / "events" / "proxy.jsonl").read_text().splitlines()]
                self.assertTrue(any(event["event"] == "downloaded_acknowledged" and event["run_id"] == "synthetic-run" for event in events))
            finally:
                process.terminate()
                try:
                    process.communicate(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.communicate()
                upstream.shutdown()
                upstream.server_close()


if __name__ == "__main__":
    unittest.main()
