import argparse
import base64
import json
import os
import io
from pathlib import Path
import tempfile
import threading
import time
import subprocess
import unittest
from unittest import mock

from experiments.backend import recovery_download_watch as watcher
from tools import provision_rythm_device_session as provisioner
from tools import dreem_recovery_access as access


def jwt(payload: dict[str, object]) -> str:
    encoded = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    return f"header.{encoded}.signature"


class ProvisionLinuxHelperTests(unittest.TestCase):
    def test_provision_writes_private_session_without_printing_secrets(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            account_path = root / "account.json"
            output_path = root / "device-session.json"
            account_path.write_text(
                json.dumps(
                    {
                        "email": "owner@example.invalid",
                        "token": {
                            "body": {"token": "account-token", "user_id": "user-1"}
                        },
                    }
                ),
                encoding="utf-8",
            )
            device_token = jwt({"permissions": ["owner"]})

            def fake_request(method, url, headers, body=None, *, empty_body=False):
                if "allotment/?" in url:
                    return {
                        "status": 200,
                        "headers": {},
                        "body": {"results": [{"device": "headset-1"}]},
                    }
                if url.endswith("update_password/"):
                    return {
                        "status": 200,
                        "headers": {},
                        "body": {"password": "rotated-secret"},
                    }
                if url.endswith("/token/"):
                    self.assertTrue(empty_body)
                    return {
                        "status": 200,
                        "headers": {},
                        "body": {"token": device_token},
                    }
                if url.endswith("/firmware/"):
                    return {"status": 404, "headers": {}, "body": {"detail": "retired"}}
                self.fail(f"unexpected request: {method} {url}")

            args = argparse.Namespace(
                account_secret=account_path,
                output_secret=output_path,
                headset_mac="00:11:22:33:44:55",
                headset_id="headset-1",
            )
            with mock.patch.object(provisioner, "request_json", side_effect=fake_request):
                summary = provisioner.provision(args)

            saved = json.loads(output_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["device_password"], "rotated-secret")
            self.assertEqual(saved["device_claims"]["permissions"], ["owner"])
            self.assertNotIn("rotated-secret", json.dumps(summary))
            if os.name == "posix":
                self.assertEqual(output_path.stat().st_mode & 0o777, 0o600)


class RecoveryDownloadWatchTests(unittest.TestCase):
    def test_timeout_disarms_override(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            env_file = root / "recovery.env"
            access_log = root / "access.jsonl"
            env_file.write_text(
                "DREEM_RECOVERY_ARMED=1\n"
                "DREEM_RECOVERY_FIRMWARE_URL=https://recovery.example/fw.tar.bz2\n"
                "DREEM_RECOVERY_FIRMWARE_BYTES=10\n"
                "DREEM_RECOVERY_REMOTE_IPS=192.0.2.1\n",
                encoding="utf-8",
            )
            access_log.touch()
            args = argparse.Namespace(
                access_log=access_log, env_file=env_file, event_log=None,
                remote_ip=None, deadline_seconds=0,
                service_name="unused.service", no_restart=True,
            )
            with mock.patch.object(watcher, "parse_args", return_value=args):
                self.assertEqual(watcher.main(), 2)
            self.assertEqual(watcher.load_env(env_file)["DREEM_RECOVERY_ARMED"], "0")

    def test_disarm_atomically_updates_environment_without_restart(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            env_file = Path(td) / "recovery.env"
            env_file.write_text(
                "DREEM_RECOVERY_ARMED=1\nDREEM_RECOVERY_FIRMWARE_BYTES=10\n",
                encoding="utf-8",
            )
            watcher.disarm(env_file, None)
            self.assertIn(
                "DREEM_RECOVERY_ARMED=0", env_file.read_text(encoding="utf-8")
            )
            if os.name == "posix":
                self.assertEqual(env_file.stat().st_mode & 0o777, 0o600)

    def test_remote_ip_environment_accepts_spaces_and_commas(self) -> None:
        self.assertEqual(
            watcher.parse_remote_ips(
                None, {"DREEM_RECOVERY_REMOTE_IPS": "192.0.2.1, 192.0.2.2"}
            ),
            {"192.0.2.1", "192.0.2.2"},
        )

    def test_main_disarms_after_exact_caddy_download_event(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            env_file = root / "recovery.env"
            access_log = root / "access.jsonl"
            event_log = root / "events.jsonl"
            env_file.write_text(
                "\n".join(
                    (
                        "DREEM_RECOVERY_ARMED=1",
                        "DREEM_RECOVERY_FIRMWARE_URL=https://recovery.example/secret/fw.tar.bz2",
                        "DREEM_RECOVERY_FIRMWARE_BYTES=10",
                        "DREEM_RECOVERY_REMOTE_IPS=192.0.2.1",
                    )
                )
                + "\n",
                encoding="utf-8",
            )
            access_log.write_text("", encoding="utf-8")
            args = argparse.Namespace(
                access_log=access_log,
                env_file=env_file,
                event_log=event_log,
                remote_ip=None,
                deadline_seconds=2,
                service_name="unused.service",
                no_restart=True,
            )

            def append_download() -> None:
                time.sleep(0.1)
                with access_log.open("a", encoding="utf-8") as output:
                    output.write(
                        json.dumps(
                            {
                                "request": {
                                    "remote_ip": "192.0.2.1",
                                    "uri": "/secret/fw.tar.bz2",
                                    "method": "GET",
                                },
                                "status": 200,
                                "size": 10,
                            }
                        )
                        + "\n"
                    )

            writer = threading.Thread(target=append_download)
            writer.start()
            try:
                with mock.patch.object(watcher, "parse_args", return_value=args):
                    self.assertEqual(watcher.main(), 0)
            finally:
                writer.join()
            self.assertIn("DREEM_RECOVERY_ARMED=0", env_file.read_text())
            events = [json.loads(line) for line in event_log.read_text().splitlines()]
            self.assertEqual(events[-1]["event"], "override_disarmed")


class RecoveryAccessTests(unittest.TestCase):
    def test_wifi_credentials_use_stdin_not_host_process_arguments(self) -> None:
        with mock.patch.object(access, "run", return_value=subprocess.CompletedProcess([], 0)) as run:
            access.adb_shell_script(["adb", "-s", "synthetic-phone"], ["am", "start", "--es", "password", "private value"])
        self.assertEqual(run.call_args.args[0], ["adb", "-s", "synthetic-phone", "shell", "sh"])
        self.assertIn("'private value'", run.call_args.kwargs["input"])

    def test_failed_launch_does_not_disclose_android_diagnostics(self) -> None:
        with mock.patch.object(access, "run", return_value=subprocess.CompletedProcess([], 1, "sensitive", "sensitive")):
            with self.assertRaisesRegex(access.AccessError, "^Android helper launch failed$"):
                access.adb_shell_script(["adb"], ["am", "start"])

    def test_wake_only_does_not_require_headset_ip(self) -> None:
        with mock.patch("sys.argv", ["dreem_recovery_access.py", "--wake-only"]):
            self.assertTrue(access.parse_args().wake_only)

    def test_subprocess_error_is_redacted(self) -> None:
        args = argparse.Namespace(wake_only=True, headset_address="00:11:22:33:44:55", wifi_ssid="test", phone_model="", adb_serial=None, wake_timeout=1)
        with mock.patch.object(access, "parse_args", return_value=args), mock.patch.object(access, "wake_wifi", side_effect=subprocess.CalledProcessError(1, ["sensitive-argument"])), mock.patch("sys.stderr", new_callable=io.StringIO) as stderr:
            self.assertEqual(access.main(), 1)
        self.assertNotIn("sensitive-argument", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
