#!/usr/bin/env python3
"""Wake the locally isolated Dreem 2 and connect to its recovery shell.

Run this on the Linux host that has ADB access to the rooted Android phone.
The Wi-Fi passphrase is read from Android's root-only WifiConfigStore.xml and
passed through ADB stdin. The helper receives it in an Android Intent; use a
trusted phone and host, and keep Android diagnostic logs private.
"""

from __future__ import annotations

import argparse
import os
import select
import shlex
import socket
import subprocess
import sys
import time
import xml.etree.ElementTree as ET


DEFAULT_HEADSET_ADDRESS = os.environ.get("DREEM_HEADSET_ADDRESS", "")
DEFAULT_HEADSET_IP = os.environ.get("DREEM_HEADSET_IP", "")
DEFAULT_WIFI_SSID = os.environ.get("DREEM_WIFI_SSID", "")
DEFAULT_PHONE_MODEL = os.environ.get("DREEM_PHONE_MODEL", "")
DEFAULT_PORT = 2224
HELPER_PACKAGE = "com.codex.dreemble"
HELPER_ACTIVITY = "com.codex.dreemble/.MainActivity"
HELPER_LOG = "/sdcard/Android/data/com.codex.dreemble/files/dreem_ble_helper.log"
WIFI_CONFIG = "/data/misc/apexdata/com.android.wifi/WifiConfigStore.xml"


class AccessError(RuntimeError):
    pass


def run(
    argv: list[str],
    *,
    check: bool = True,
    text: bool = True,
    timeout: float | None = None,
    input: str | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        argv,
        check=check,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=text,
        timeout=timeout,
        input=input,
    )


def find_phone_serial(model: str, explicit: str | None) -> str:
    if explicit:
        return explicit
    result = run(["adb", "devices", "-l"])
    matches = []
    for line in result.stdout.splitlines():
        fields = line.split()
        model_matches = not model or f"model:{model}" in fields
        if len(fields) >= 2 and fields[1] == "device" and model_matches:
            matches.append(fields[0])
    if len(matches) != 1:
        selector = f" with model {model!r}" if model else ""
        raise AccessError(
            f"expected one connected ADB device{selector}; found {len(matches)}"
        )
    return matches[0]


def read_saved_wifi(adb: list[str], target_ssid: str) -> tuple[str, str]:
    result = run(
        adb + ["exec-out", "su", "-c", f"cat {shlex.quote(WIFI_CONFIG)}"],
        text=False,
    )
    root = ET.fromstring(result.stdout)
    for network in root.findall(".//Network"):
        values = {
            element.get("name"): element.text or ""
            for element in network.iter()
            if element.get("name")
        }
        ssid = values.get("SSID", "").strip('"')
        password = values.get("PreSharedKey", "").strip('"')
        if ssid == target_ssid and password:
            return ssid, password
    raise AccessError(f"saved Wi-Fi network {target_ssid!r} was not found on the phone")


def adb_shell_script(adb: list[str], words: list[str]) -> None:
    script = " ".join(shlex.quote(word) for word in words)
    result = run(adb + ["shell", "sh"], input=script + "\n", check=False)
    if result.returncode != 0:
        raise AccessError("Android helper launch failed")


def wake_wifi(
    *,
    headset_address: str,
    wifi_ssid: str,
    phone_model: str,
    adb_serial: str | None,
    queue_timeout: float,
) -> None:
    serial = find_phone_serial(phone_model, adb_serial)
    adb = ["adb", "-s", serial]
    ssid, password = read_saved_wifi(adb, wifi_ssid)

    run(adb + ["shell", "am", "force-stop", HELPER_PACKAGE], check=False)
    run(adb + ["shell", "rm", "-f", HELPER_LOG])

    command = [
        "am",
        "start",
        "-S",
        "-n",
        HELPER_ACTIVITY,
        "--es",
        "address",
        headset_address,
        "--es",
        "ssid",
        ssid,
        "--es",
        "password",
        password,
        "--ei",
        "security",
        "2",
        "--ez",
        "configureWifi",
        "true",
        "--ez",
        "wifiOnly",
        "true",
        "--ez",
        "scanOnlyConnect",
        "true",
        "--es",
        "wifiPayloadFormat",
        "framed",
        "--ei",
        "maxRetries",
        "300",
        "--el",
        "operationGapMillis",
        "250",
        "--ez",
        "skipGattRefresh",
        "true",
        "--ez",
        "skipMtuRequest",
        "true",
    ]
    adb_shell_script(adb, command)

    deadline = time.monotonic() + queue_timeout
    started = False
    try:
        while time.monotonic() < deadline:
            result = run(adb + ["shell", "cat", HELPER_LOG], check=False)
            log = result.stdout
            started = started or "start address=" in log
            queued = any(
                "write setWifiAuth " in line and "ok=true" in line
                for line in log.splitlines()
            )
            if started and queued:
                # writeCharacteristic() has queued the encrypted D102 frame.
                # Disconnect before the headset's firmware/server manager checks
                # whether BLE is busy.
                time.sleep(1.25)
                return
            time.sleep(0.4)
        raise AccessError("timed out before the helper queued the D102 Wi-Fi write")
    finally:
        run(adb + ["shell", "am", "force-stop", HELPER_PACKAGE], check=False)


def connect_with_retry(host: str, port: int, timeout: float) -> socket.socket:
    deadline = time.monotonic() + timeout
    last_error: OSError | None = None
    while time.monotonic() < deadline:
        try:
            sock = socket.create_connection((host, port), timeout=2)
            sock.settimeout(None)
            return sock
        except OSError as error:
            last_error = error
            time.sleep(1)
    raise AccessError(f"recovery shell did not become reachable: {last_error}")


def run_command(sock: socket.socket, command: str) -> int:
    sock.settimeout(3)
    sock.sendall(command.encode() + b"\nexit\n")
    output = bytearray()
    try:
        while True:
            chunk = sock.recv(65536)
            if not chunk:
                break
            output.extend(chunk)
    except socket.timeout:
        pass
    sys.stdout.buffer.write(output)
    sys.stdout.buffer.flush()
    return 0


def interactive(sock: socket.socket) -> int:
    print("Connected to the Dreem recovery shell. Type 'exit' to disconnect.")
    sys.stdout.flush()
    stdin_fd = sys.stdin.fileno()
    inputs = [sock, stdin_fd]
    while True:
        readable, _, _ = select.select(inputs, [], [])
        if sock in readable:
            chunk = sock.recv(65536)
            if not chunk:
                return 0
            sys.stdout.buffer.write(chunk)
            sys.stdout.buffer.flush()
        if stdin_fd in readable:
            chunk = os.read(stdin_fd, 65536)
            if not chunk:
                try:
                    sock.shutdown(socket.SHUT_WR)
                except OSError:
                    pass
                inputs.remove(stdin_fd)
                continue
            sock.sendall(chunk)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--headset-address",
        default=DEFAULT_HEADSET_ADDRESS,
        help="BLE MAC address; required only when Wi-Fi must be woken",
    )
    parser.add_argument(
        "--headset-ip",
        default=DEFAULT_HEADSET_IP,
    )
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--wifi-ssid", default=DEFAULT_WIFI_SSID)
    parser.add_argument("--phone-model", default=DEFAULT_PHONE_MODEL)
    parser.add_argument("--adb-serial")
    parser.add_argument("--command")
    parser.add_argument(
        "--wake-only",
        action="store_true",
        help="queue the D102 Wi-Fi write through Android, release GATT, and exit",
    )
    parser.add_argument("--wake-timeout", type=float, default=120)
    parser.add_argument("--connect-timeout", type=float, default=90)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        if args.wake_only:
            if not args.headset_address:
                raise AccessError(
                    "--headset-address or DREEM_HEADSET_ADDRESS is required to wake Wi-Fi"
                )
            if not args.wifi_ssid:
                raise AccessError(
                    "--wifi-ssid or DREEM_WIFI_SSID is required to wake Wi-Fi"
                )
            wake_wifi(
                headset_address=args.headset_address,
                wifi_ssid=args.wifi_ssid,
                phone_model=args.phone_model,
                adb_serial=args.adb_serial,
                queue_timeout=args.wake_timeout,
            )
            return 0
        if not args.headset_ip:
            raise AccessError("--headset-ip or DREEM_HEADSET_IP is required to connect")
        try:
            sock = socket.create_connection((args.headset_ip, args.port), timeout=2)
            sock.settimeout(None)
        except OSError:
            print("Recovery port is offline; waking headset Wi-Fi through the rooted phone.")
            if not args.headset_address:
                raise AccessError(
                    "--headset-address or DREEM_HEADSET_ADDRESS is required to wake Wi-Fi"
                )
            if not args.wifi_ssid:
                raise AccessError(
                    "--wifi-ssid or DREEM_WIFI_SSID is required to wake Wi-Fi"
                )
            wake_wifi(
                headset_address=args.headset_address,
                wifi_ssid=args.wifi_ssid,
                phone_model=args.phone_model,
                adb_serial=args.adb_serial,
                queue_timeout=args.wake_timeout,
            )
            sock = connect_with_retry(args.headset_ip, args.port, args.connect_timeout)

        with sock:
            if args.command is not None:
                return run_command(sock, args.command)
            return interactive(sock)
    except (AccessError, ET.ParseError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    except subprocess.SubprocessError:
        # Do not echo subprocess argv/stdout: Android commands may contain
        # credentials in their diagnostics.
        print("error: ADB command failed; inspect the trusted phone locally", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
