"""mitmproxy reverse addon: forward production API, override one armed headset.

The addon records only method, route class, status, and time. It never stores
headers, bodies, URLs with queries, tokens, or production credentials.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import time

from mitmproxy import http


CONFIG_PATH = Path(os.environ.get("DREEM_OTA_CONFIG", "/var/lib/dreem-ota/config.json"))
CONFIG = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
ROOT = Path(CONFIG["runtime_root"])
MARKER = ROOT / "state" / "armed.json"
EVENTS = ROOT / "events" / "proxy.jsonl"
UUID = CONFIG["headband_uuid"]
PREFIX = f"/v1/dreem/headband/headband/{UUID}/"
LATEST = PREFIX + "latest/"
DOWNLOAD = PREFIX + "download/"
DOWNLOADED = PREFIX + "downloaded/"
HEADBAND = PREFIX
CONTENT = f"/v1/dreem/headband/configuration/{UUID}/content_details/"


def current_arm() -> dict | None:
    try:
        marker = json.loads(MARKER.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(marker, dict):
        return None
    if marker.get("headband_uuid") != UUID or marker.get("sha256") != CONFIG["sha256"]:
        return None
    if not isinstance(marker.get("expires_epoch"), (int, float)) or time.time() >= marker["expires_epoch"]:
        return None
    return marker


def record(event: str, status: int, run_id: str | None, method: str | None = None) -> None:
    payload = {"event": event, "time": time.time(), "status": status}
    if run_id:
        payload["run_id"] = run_id
    if method:
        payload["method"] = method
    EVENTS.parent.mkdir(parents=True, exist_ok=True)
    with EVENTS.open("a", encoding="utf-8") as target:
        target.write(json.dumps(payload, sort_keys=True) + "\n")
    os.chmod(EVENTS, 0o600)


def request(flow: http.HTTPFlow) -> None:
    original = flow.request.path
    if original.startswith("/?.rythm.co/"):
        flow.request.path = original[len("/?.rythm.co") :]
    if not flow.request.path.startswith("/v1/dreem/"):
        flow.request.path = "/v1/dreem" + flow.request.path
    path = flow.request.path.split("?", 1)[0]
    arm = current_arm()
    if arm is None:
        return
    flow.metadata["dreem_ota_run_id"] = arm["run_id"]
    if flow.request.method != "GET":
        return
    body = None
    if path == LATEST:
        body = {"version": CONFIG["version"], "is_latest": False}
    elif path == DOWNLOAD:
        body = {"url": CONFIG["firmware_url"]}
    elif path == CONTENT and CONFIG["skip_content"]:
        body = []
    if body is not None:
        flow.response = http.Response.make(200, json.dumps(body).encode(), {"Content-Type": "application/json", "Cache-Control": "no-store"})
        flow.metadata["dreem_ota_override"] = True


def response(flow: http.HTTPFlow) -> None:
    if flow.response is None:
        return
    path = flow.request.path.split("?", 1)[0]
    run_id = flow.metadata.get("dreem_ota_run_id")
    if run_id and path == HEADBAND and flow.request.method == "GET" and flow.response.status_code == 200:
        try:
            body = flow.response.json()
            body["firmware"]["version"] = CONFIG["version"]
            body["batch"]["firmware"]["version"] = CONFIG["version"]
        except (KeyError, TypeError, ValueError) as exc:
            raise RuntimeError("exact headset response lacked expected firmware fields") from exc
        flow.response.text = json.dumps(body)
        flow.response.headers["Cache-Control"] = "no-store"
        record("headband_version_overridden", 200, run_id)
    if path == LATEST:
        record("latest_response", flow.response.status_code, run_id)
    elif path == DOWNLOAD:
        record("download_url_response", flow.response.status_code, run_id)
    elif path == DOWNLOADED:
        # This response was forwarded to api.rythm.co; the status is the
        # production API's response, not an invented local acknowledgement.
        if flow.request.method == "POST" and 200 <= flow.response.status_code < 300:
            record("downloaded_acknowledged", flow.response.status_code, run_id, flow.request.method)
        elif flow.request.method != "POST":
            record("downloaded_unexpected_method", flow.response.status_code, run_id, flow.request.method)
        else:
            record("downloaded_rejected", flow.response.status_code, run_id, flow.request.method)
