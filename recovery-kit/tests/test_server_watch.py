import importlib.util
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest


WATCH = Path(__file__).resolve().parents[1] / "server" / "watch.py"
spec = importlib.util.spec_from_file_location("dreem_ota_watch", WATCH)
watch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(watch)
UUID = "12345678-1234-1234-1234-123456789abc"


class WatchTests(unittest.TestCase):
    def test_transfer_requires_ack_before_disarm(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "state").mkdir()
            (root / "events").mkdir()
            access = root / "access.json"
            access.touch()
            config = {"runtime_root": str(root), "headband_uuid": UUID,
                      "client_ip": "192.0.2.42", "version": "4.7.11+PRODUCTION",
                      "sha256": "a" * 64, "bytes": 10,
                      "firmware_url": "https://ota.example.org/firmware/bundle.tar.bz2"}
            marker = root / "state" / "armed.json"
            result = []
            thread = threading.Thread(target=lambda: result.append(watch.watch(config, access, 6, 0.02)))
            thread.start()
            time.sleep(0.1)
            armed_epoch = time.time()
            marker.write_text(json.dumps({"headband_uuid": UUID, "sha256": "a" * 64, "run_id": "run-one", "armed_epoch": armed_epoch, "expires_epoch": armed_epoch + 100}))
            time.sleep(0.1)
            with access.open("a") as out:
                out.write(json.dumps({"ts": time.time(), "request": {"remote_ip": "192.0.2.42", "uri": "/firmware/bundle.tar.bz2", "method": "GET"}, "status": 200, "size": 10}) + "\n")
            time.sleep(0.2)
            self.assertTrue(marker.exists())
            events = (root / "events" / "watch.jsonl").read_text()
            self.assertIn("firmware_transfer_completed", events)
            with (root / "events" / "proxy.jsonl").open("a") as out:
                out.write(json.dumps({"event": "downloaded_acknowledged", "method": "POST", "status": 200, "run_id": "run-one", "time": time.time()}) + "\n")
            thread.join(5)
            self.assertEqual(result, [0])
            self.assertFalse(marker.exists())
            events = [json.loads(line)["event"] for line in (root / "events" / "watch.jsonl").read_text().splitlines()]
            self.assertEqual(events[-2:], ["downloaded_acknowledged", "override_disarmed"])

    def test_wrong_ip_or_size_not_accepted(self):
        config = {"client_ip": "192.0.2.42", "firmware_url": "https://ota.example.org/firmware/bundle.tar.bz2", "bytes": 10}
        entry = {"request": {"remote_ip": "192.0.2.43", "uri": "/firmware/bundle.tar.bz2", "method": "GET"}, "status": 200, "size": 10}
        self.assertFalse(watch.exact_transfer(entry, config))
        entry["request"]["remote_ip"] = "192.0.2.42"
        entry["size"] = 9
        self.assertFalse(watch.exact_transfer(entry, config))

    def test_timeout_disarms_without_ack(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "state").mkdir()
            (root / "events").mkdir()
            access = root / "access.json"
            access.touch()
            config = {"runtime_root": str(root), "headband_uuid": UUID,
                      "client_ip": "192.0.2.42", "version": "4.7.11+PRODUCTION",
                      "sha256": "a" * 64, "bytes": 10,
                      "firmware_url": "https://ota.example.org/firmware/bundle.tar.bz2"}
            marker = root / "state" / "armed.json"
            now = time.time()
            marker.write_text(json.dumps({"headband_uuid": UUID, "sha256": "a" * 64, "run_id": "run-two", "armed_epoch": now, "expires_epoch": now + 100}))
            def wrong_method():
                with (root / "events" / "proxy.jsonl").open("a") as output:
                    output.write(json.dumps({"event": "downloaded_acknowledged", "method": "GET", "status": 200, "run_id": "run-two", "time": time.time()}) + "\n")
            timer = threading.Timer(0.05, wrong_method)
            timer.start()
            result = watch.watch(config, access, 0.15, 0.01)
            timer.join()
            self.assertEqual(result, 2)
            self.assertFalse(marker.exists())
            events = [json.loads(line) for line in (root / "events" / "watch.jsonl").read_text().splitlines()]
            self.assertEqual(events[-1]["event"], "watch_timeout_disarmed")
            self.assertFalse(events[-1]["acknowledged"])


if __name__ == "__main__":
    unittest.main()
