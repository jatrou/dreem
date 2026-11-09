"""Capture normalized API traffic with an opt-in, headset-scoped recovery override."""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

from mitmproxy import http


CAPTURE_DIR = Path(os.environ["DREEM_PROXY_CAPTURE_DIR"])
CAPTURE_DIR.mkdir(parents=True, exist_ok=True)
URL_PATTERN = re.compile(rb"https://[^\s\"'<>]+")
BYPASS_QUERY_PREFIX = "/?.rythm.co"
RECOVERY_ARMED = os.environ.get("DREEM_RECOVERY_ARMED", "0") == "1"
RECOVERY_HEADBAND_UUID = os.environ.get("DREEM_RECOVERY_HEADBAND_UUID", "")
RECOVERY_FIRMWARE_URL = os.environ.get("DREEM_RECOVERY_FIRMWARE_URL", "")
RECOVERY_LATEST_VERSION = os.environ.get("DREEM_RECOVERY_LATEST_VERSION", "")
RECOVERY_SKIP_CONTENT = os.environ.get("DREEM_RECOVERY_SKIP_CONTENT", "1") == "1"

if RECOVERY_ARMED and (
    not RECOVERY_HEADBAND_UUID
    or not RECOVERY_FIRMWARE_URL
    or not RECOVERY_LATEST_VERSION
):
    raise RuntimeError(
        "recovery override armed without a headset UUID, firmware URL, and latest version"
    )


def _safe_name(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", value).strip("_")
    return cleaned[:100] or "root"


def _download_presigned(url: str, stem: str) -> None:
    digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:16]
    destination = CAPTURE_DIR / f"{stem}_{digest}.download"
    metadata = CAPTURE_DIR / f"{stem}_{digest}.download.json"
    if destination.exists() or metadata.exists():
        return

    result: dict[str, Any] = {"url_sha256": hashlib.sha256(url.encode()).hexdigest()}
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "DreemFirmwareCapture/1"})
        with urllib.request.urlopen(request, timeout=30) as response, destination.open("wb") as output:
            while chunk := response.read(1024 * 1024):
                output.write(chunk)
        result.update({"ok": True, "bytes": destination.stat().st_size})
    except Exception as exc:  # The failure details are evidence too.
        destination.unlink(missing_ok=True)
        result.update({"ok": False, "error": repr(exc)})

    metadata.write_text(json.dumps(result, indent=2), encoding="utf-8")


def request(flow: http.HTTPFlow) -> None:
    """Restore the API path hidden in the hostname-validator bypass query."""
    original_path = flow.request.path
    if original_path.startswith(BYPASS_QUERY_PREFIX + "/"):
        flow.metadata["validator_bypass_original_path"] = original_path
        flow.request.path = original_path[len(BYPASS_QUERY_PREFIX) :]

    # Also support the earlier tunnel-root configuration used by manual tests.
    if not flow.request.path.startswith("/v1/dreem/"):
        flow.request.path = "/v1/dreem" + flow.request.path

    expected_download_path = (
        f"/v1/dreem/headband/headband/{RECOVERY_HEADBAND_UUID}/download/"
    )
    expected_latest_path = (
        f"/v1/dreem/headband/headband/{RECOVERY_HEADBAND_UUID}/latest/"
    )
    expected_content_details_path = (
        f"/v1/dreem/headband/configuration/{RECOVERY_HEADBAND_UUID}/content_details/"
    )
    request_path = flow.request.path.split("?", 1)[0]
    if (
        RECOVERY_ARMED
        and RECOVERY_SKIP_CONTENT
        and flow.request.method == "GET"
        and request_path == expected_content_details_path
    ):
        flow.metadata["dreem_recovery_content_skip"] = True
        flow.response = http.Response.make(
            200,
            b"[]",
            {
                "Content-Type": "application/json",
                "Cache-Control": "no-store",
            },
        )
        return

    if (
        RECOVERY_ARMED
        and flow.request.method == "GET"
        and request_path == expected_latest_path
    ):
        body = json.dumps(
            {"version": RECOVERY_LATEST_VERSION, "is_latest": False}
        ).encode("utf-8")
        flow.metadata["dreem_recovery_latest_override"] = True
        flow.response = http.Response.make(
            200,
            body,
            {
                "Content-Type": "application/json",
                "Cache-Control": "no-store",
            },
        )
        return

    if (
        RECOVERY_ARMED
        and flow.request.method == "GET"
        and request_path == expected_download_path
    ):
        body = json.dumps({"url": RECOVERY_FIRMWARE_URL}).encode("utf-8")
        flow.metadata["dreem_recovery_override"] = True
        flow.response = http.Response.make(
            200,
            body,
            {
                "Content-Type": "application/json",
                "Cache-Control": "no-store",
            },
        )


def response(flow: http.HTTPFlow) -> None:
    if flow.response is None:
        return

    expected_headband_path = (
        f"/v1/dreem/headband/headband/{RECOVERY_HEADBAND_UUID}/"
    )
    request_path = flow.request.path.split("?", 1)[0]
    if (
        RECOVERY_ARMED
        and flow.request.method == "GET"
        and request_path == expected_headband_path
        and flow.response.status_code == 200
    ):
        try:
            payload = flow.response.json()
            payload["firmware"]["version"] = RECOVERY_LATEST_VERSION
            payload["batch"]["firmware"]["version"] = RECOVERY_LATEST_VERSION
        except (KeyError, TypeError, ValueError) as exc:
            raise RuntimeError(
                "exact recovery headband response did not contain firmware version fields"
            ) from exc
        flow.response.text = json.dumps(payload)
        flow.response.headers["Cache-Control"] = "no-store"
        flow.metadata["dreem_recovery_headband_version_override"] = True

    body = flow.response.raw_content or b""
    request_url = flow.request.pretty_url
    content_type = flow.response.headers.get("content-type", "")
    firmware_related = "firmware" in request_url.lower()
    if "json" in content_type.lower() and b"firmware" in body.lower():
        firmware_related = True
    if not firmware_related:
        return

    stamp = f"{int(time.time() * 1000)}_{flow.id[:8]}"
    path_name = _safe_name(flow.request.path.split("?", 1)[0])
    stem = f"{stamp}_{flow.request.method}_{path_name}"

    event = {
        "request": {
            "method": flow.request.method,
            "url": request_url,
            "headers": dict(flow.request.headers.items(multi=True)),
            "body_bytes": len(flow.request.raw_content or b""),
        },
        "response": {
            "status_code": flow.response.status_code,
            "headers": dict(flow.response.headers.items(multi=True)),
            "body_bytes": len(body),
            "sha256": hashlib.sha256(body).hexdigest(),
        },
    }
    (CAPTURE_DIR / f"{stem}.json").write_text(
        json.dumps(event, indent=2), encoding="utf-8"
    )
    (CAPTURE_DIR / f"{stem}.body").write_bytes(body)

    for raw_url in URL_PATTERN.findall(body):
        url = raw_url.decode("utf-8", errors="replace").replace("\\u0026", "&")
        lowered = url.lower()
        if "amazonaws.com" not in lowered:
            continue
        if "x-amz-" not in lowered and "awsaccesskeyid=" not in lowered:
            continue
        threading.Thread(
            target=_download_presigned,
            args=(url, stem),
            daemon=True,
        ).start()
