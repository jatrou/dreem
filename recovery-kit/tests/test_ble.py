import importlib.util
import json
import shlex
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


MODULE_PATH = Path(__file__).resolve().parents[1] / "tools" / "ble.py"
spec = importlib.util.spec_from_file_location("dreem_ble", MODULE_PATH)
ble = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ble)


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.artifact = base / "firmware.bin"
        self.artifact.write_bytes(b"firmware-test-data")
        size, sha = ble.file_digest(self.artifact)
        self.config = {
            "headband_uuid": "12345678-1234-1234-1234-123456789abc",
            "version": "1.2.3",
            "sha256": sha,
            "bytes": size,
            "firmware_name": "firmware.bin",
        }
        self.events = [
            {"event": name, "run_id": "prior", "headband_uuid": self.config["headband_uuid"],
             "version": "1.2.3", "sha256": sha, "bytes": size, "time": "2026-10-29T12:00:00Z"}
            for name in ("firmware_transfer_completed", "downloaded_acknowledged", "override_disarmed")
        ]
        self.evidence = base / "evidence.json"
        self.data = {
            "config": self.config,
            "events": self.events,
            "arm": {"headband_uuid": self.config["headband_uuid"], "sha256": sha, "run_id": "fresh",
                    "armed_epoch": time.time() - 60, "expires_epoch": time.time() + 3600},
            "watcher_active": True,
            "exported_at": datetime.now(timezone.utc).isoformat(),
        }

    def validate(self):
        self.evidence.write_text(json.dumps(self.data), encoding="utf-8")
        return ble.validate_firmware_evidence(
            self.evidence, self.artifact, self.config["headband_uuid"], "1.2.3"
        )

    def test_accepts_prior_ack_and_fresh_arm(self):
        self.assertEqual(self.validate()["current_run"], "fresh")

    def test_rejects_same_run_reused(self):
        self.data["arm"]["run_id"] = "prior"
        with self.assertRaisesRegex(ble.GuardError, "no prior run"):
            self.validate()

    def test_rejects_missing_ack(self):
        self.events.pop(1)
        with self.assertRaisesRegex(ble.GuardError, "downloaded ACK"):
            self.validate()

    def test_rejects_hash_mismatch(self):
        self.artifact.write_bytes(b"different")
        with self.assertRaisesRegex(ble.GuardError, "SHA-256"):
            self.validate()

    def test_rejects_inactive_watcher(self):
        self.data["watcher_active"] = False
        with self.assertRaisesRegex(ble.GuardError, "active watcher"):
            self.validate()

    def test_rejects_expired_arm(self):
        self.data["arm"]["expires_epoch"] = time.time() - 1
        with self.assertRaisesRegex(ble.GuardError, "lease is not active"):
            self.validate()

    def test_rejects_stale_export(self):
        self.data["exported_at"] = "2020-01-01T00:00:00Z"
        with self.assertRaisesRegex(ble.GuardError, "older than five minutes"):
            self.validate()

    def test_evidence_is_consumed_once_without_overwrite(self):
        self.validate()
        before = self.evidence.read_bytes()
        marker = ble.consume_evidence(self.evidence)
        self.assertFalse(self.evidence.exists())
        self.assertEqual(marker.read_bytes(), before)
        self.evidence.write_bytes(b"replacement")
        with self.assertRaisesRegex(ble.GuardError, "already been consumed"):
            ble.consume_evidence(self.evidence)
        self.assertEqual(marker.read_bytes(), before)
        self.assertEqual(self.evidence.read_bytes(), b"replacement")

    def test_adb_failure_still_leaves_firmware_evidence_consumed(self):
        self.validate()
        argv = ["--device", "serial", "--address", "AA:BB:CC:DD:EE:FF", "firmware",
                "--evidence", str(self.evidence), "--artifact", str(self.artifact),
                "--target-uuid", self.config["headband_uuid"], "--target-version", "1.2.3"]
        with patch.object(ble.sys, "stdin", SimpleNamespace(isatty=lambda: True)), \
                patch("builtins.input", return_value=ble.AUTH_PHRASE), \
                patch.object(ble.subprocess, "run", return_value=SimpleNamespace(returncode=1, stderr="")):
            self.assertEqual(ble.run(argv), 2)
        self.assertFalse(self.evidence.exists())
        self.assertTrue(self.evidence.with_name(self.evidence.name + ".consumed").exists())


class LauncherTests(unittest.TestCase):
    def test_remote_shell_quotes_secret_and_uses_integer_security_extra(self):
        secret = "a b'; $(touch /tmp/unsafe) #"
        command = ble.adb_command("serial", "AA:BB:CC:DD:EE:FF", "wifi",
                                  [("password", secret), ("security", "2")])
        self.assertEqual(command[:4], ["adb", "-s", "serial", "shell"])
        self.assertEqual(shlex.split(command[4])[-6:],
                         ["--es", "password", secret, "--ei", "security", "2"])

    def test_status_plan_does_not_call_adb(self):
        with patch.object(ble.subprocess, "run") as adb:
            self.assertEqual(ble.run(["--device", "serial", "--address", "AA:BB:CC:DD:EE:FF",
                                      "--plan", "status"]), 0)
            adb.assert_not_called()

    def test_invalid_address_does_not_call_adb(self):
        with patch.object(ble.subprocess, "run") as adb:
            self.assertEqual(ble.run(["--device", "serial", "--address", "bad", "status"]), 2)
            adb.assert_not_called()

    def test_wifi_plan_does_not_prompt_or_call_adb(self):
        with patch.object(ble.subprocess, "run") as adb, patch.object(ble.getpass, "getpass") as prompt:
            self.assertEqual(ble.run(["--device", "serial", "--address", "AA:BB:CC:DD:EE:FF",
                                      "--plan", "wifi", "--ssid", "Example"]), 0)
            adb.assert_not_called()
            prompt.assert_not_called()


class AndroidSafetySourceTests(unittest.TestCase):
    """Source invariant check; no Android phone or BLE simulator is available here."""

    @classmethod
    def setUpClass(cls):
        cls.source = (MODULE_PATH.parents[1] / "android" / "src" / "com" / "codex"
                      / "dreemble" / "MainActivity.java").read_text(encoding="utf-8")

    def test_inflight_write_is_aborted_before_retry_requeue(self):
        start = self.source.index("private void retryConnectPreservingQueue(")
        end = self.source.index("private void abortWrite(", start)
        body = self.source[start:end]
        self.assertLess(body.index("current.kind == Operation.KIND_WRITE"),
                        body.index("queue.addFirst(current)"))
        self.assertLess(body.index("abortWrite("), body.index("queue.addFirst(current)"))
        abort = self.source[end:self.source.index("private void closeGatt()", end)]
        for required in ("finished = true", "queue.clear()", "current = null", "releaseGatt()"):
            self.assertIn(required, abort)

    def test_completed_state_guards_delayed_reconnect_and_rebuild(self):
        for signature in ("private void startBle()", "private void connect(BluetoothDevice device)",
                          "private void buildOperations()", "private void startNextOperation()",
                          "public void onServicesDiscovered("):
            start = self.source.index(signature)
            self.assertIn("finished", self.source[start:start + 220], signature)


if __name__ == "__main__":
    unittest.main()
