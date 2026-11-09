#!/usr/bin/env python3
"""Allot an owner-operated Dreem headset and rotate its device password.

The input and output files contain account/device credentials. Keep both mode
0600 and outside source control. This is the Linux replacement for the
original provisioning helper.
"""

from __future__ import annotations

import argparse
import base64
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import tempfile
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


APP_HEADERS = {
    "x-app-version": "2.15.1",
    "x-app-build-code": "478",
    "x-app-os": "10",
    "Accept-Language": "en",
}


class ProvisionError(RuntimeError):
    pass


def request_json(
    method: str,
    url: str,
    headers: dict[str, str],
    body: object | None = None,
    *,
    empty_body: bool = False,
) -> dict[str, Any]:
    data: bytes | None = None
    request_headers = dict(headers)
    if body is not None:
        data = json.dumps(body, separators=(",", ":")).encode("utf-8")
        request_headers["Content-Type"] = "application/json"
    elif empty_body:
        data = b""

    request = Request(url, data=data, headers=request_headers, method=method)
    try:
        with urlopen(request, timeout=30) as response:
            status = response.status
            response_headers = dict(response.headers.items())
            raw = response.read()
    except HTTPError as error:
        status = error.code
        response_headers = dict(error.headers.items())
        raw = error.read()
    except URLError as error:
        raise ProvisionError(f"request failed for {url}: {error.reason}") from error

    if not raw:
        parsed: object | None = None
    else:
        try:
            parsed = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError):
            parsed = raw.decode("utf-8", errors="replace")
    return {"status": status, "headers": response_headers, "body": parsed}


def require_mapping(value: object, description: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ProvisionError(f"{description} is missing or is not a JSON object")
    return value


def decode_jwt_payload(token: str) -> dict[str, Any]:
    parts = token.split(".")
    if len(parts) < 2:
        raise ProvisionError("device token is not a JWT")
    payload = parts[1]
    payload += "=" * (-len(payload) % 4)
    try:
        decoded = base64.urlsafe_b64decode(payload)
        return require_mapping(json.loads(decoded), "JWT payload")
    except (ValueError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ProvisionError("could not decode the device JWT payload") from error


def load_json(path: Path) -> dict[str, Any]:
    try:
        return require_mapping(json.loads(path.read_text(encoding="utf-8-sig")), str(path))
    except OSError as error:
        raise ProvisionError(f"could not read {path}: {error}") from error
    except json.JSONDecodeError as error:
        raise ProvisionError(f"invalid JSON in {path}: {error}") from error


def write_private_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            json.dump(value, output, indent=2)
            output.write("\n")
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
        os.chmod(path, 0o600)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def nested(mapping: dict[str, Any], *keys: str) -> Any:
    value: Any = mapping
    for key in keys:
        value = require_mapping(value, ".".join(keys))[key]
    return value


def provision(args: argparse.Namespace) -> dict[str, Any]:
    account = load_json(args.account_secret)
    try:
        account_token = str(nested(account, "token", "body", "token"))
        user_id = str(nested(account, "token", "body", "user_id"))
    except (KeyError, TypeError) as error:
        raise ProvisionError(
            "account file must contain token.body.token and token.body.user_id"
        ) from error

    headset_mac = args.headset_mac
    headset_id = args.headset_id
    if (not headset_mac or not headset_id) and args.output_secret.is_file():
        previous = load_json(args.output_secret)
        headset = require_mapping(previous.get("headset"), "previous headset")
        headset_mac = headset_mac or str(headset.get("mac", ""))
        headset_id = headset_id or str(headset.get("id", ""))
    if not headset_mac or not headset_id:
        raise ProvisionError(
            "--headset-mac and --headset-id are required when no previous output exists"
        )

    app_headers = {**APP_HEADERS, "Authorization": f"Bearer {account_token}"}
    query = urlencode({"dreemer": user_id})
    before = request_json(
        "GET",
        f"https://api.rythm.co/v1/dreem/dreemer/allotment/?{query}",
        app_headers,
    )
    results = before.get("body")
    if isinstance(results, dict):
        results = results.get("results")
    already = isinstance(results, list) and any(
        isinstance(item, dict)
        and (item.get("device") == headset_id or item.get("headband") == headset_id)
        for item in results
    )

    create: dict[str, Any] | None = None
    if not already:
        create = request_json(
            "POST",
            "https://api.rythm.co/v1/dreem/dreemer/allotment/",
            app_headers,
            {"dreemer": user_id, "device": headset_id},
        )
        if create["status"] not in (200, 201, 204):
            raise ProvisionError(f"Rythm allotment failed with HTTP {create['status']}")

    rotation = request_json(
        "POST",
        "https://api.rythm.co/v1/dreem/headband/headband/update_password/",
        app_headers,
        {"headband_mac": headset_mac},
    )
    rotation_body = rotation.get("body")
    device_password = (
        rotation_body.get("password") if isinstance(rotation_body, dict) else None
    )
    if rotation["status"] != 200 or not isinstance(device_password, str) or not device_password:
        raise ProvisionError(f"Rythm D905 rotation failed with HTTP {rotation['status']}")

    basic = base64.b64encode(f"{headset_mac}:{device_password}".encode()).decode()
    login_headers = {**APP_HEADERS, "Authorization": f"Basic {basic}"}
    login = request_json(
        "POST", "https://login.rythm.co/token/", login_headers, empty_body=True
    )
    login_body = login.get("body")
    device_token = login_body.get("token") if isinstance(login_body, dict) else None
    if login["status"] not in (200, 201) or not isinstance(device_token, str):
        raise ProvisionError(f"Rythm device login failed with HTTP {login['status']}")
    claims = decode_jwt_payload(device_token)

    profiles = (
        ("legacy_app", "2.15.1", "478", "10"),
        ("beacon_app", "1.0.4", "104", "10"),
        ("auth_only", None, None, None),
    )
    probes = []
    for name, version, build, os_version in profiles:
        headers = {
            "Authorization": f"Bearer {device_token}",
            "Accept-Language": "en",
        }
        if version is not None:
            headers.update(
                {
                    "x-app-version": version,
                    "x-app-build-code": str(build),
                    "x-app-os": str(os_version),
                }
            )
        response = request_json(
            "GET", "https://api.rythm.co/v1/dreem/headband/firmware/", headers
        )
        probes.append({"profile": name, "response": response})

    result = {
        "createdAt": datetime.now(timezone.utc).isoformat(),
        "account": {"email": account.get("email"), "user_id": user_id},
        "headset": {"id": headset_id, "mac": headset_mac},
        "allotment": {
            "already_allotted": already,
            "before": before,
            "create": create,
        },
        "device_password": device_password,
        "device_login": login,
        "device_claims": claims,
        "firmware_probes": probes,
    }
    write_private_json(args.output_secret, result)
    return {
        "user_id": user_id,
        "allotment_created": not already,
        "allotment_status": before["status"] if create is None else create["status"],
        "password_rotated": True,
        "password_length": len(device_password),
        "device_login_status": login["status"],
        "device_permissions": claims.get("permissions"),
        "firmware_probes": [
            {
                "profile": probe["profile"],
                "status": probe["response"]["status"],
                "detail": (
                    probe["response"]["body"].get("detail")
                    if isinstance(probe["response"]["body"], dict)
                    else None
                ),
            }
            for probe in probes
        ],
        "saved_to": str(args.output_secret),
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--account-secret", type=Path, default=Path("private/account.json")
    )
    parser.add_argument(
        "--output-secret", type=Path, default=Path("private/device-session.json")
    )
    parser.add_argument("--headset-mac", default="")
    parser.add_argument("--headset-id", default="")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        summary = provision(args)
    except (ProvisionError, KeyError, OSError) as error:
        print(f"error: {error}", file=os.sys.stderr)
        return 1
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
