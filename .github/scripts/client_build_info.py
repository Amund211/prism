"""Write optional client build info for prism and rainbow builds.

Reads CLIENT_BUILD_KEY (base64) and CLIENT_TIME_KEY ("<version> <base64>")
from the environment. Missing values are skipped, so builds without them
(forks, local builds) simply ship without build info.
"""

import argparse
import base64
import hashlib
import hmac
import json
import os
import sys
import time


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def make_build(
    build_key: bytes,
    client: str,
    version: str,
    os_name: str,
    sha: str,
    built_at: int,
    key_id: str,
) -> str:
    payload = json.dumps(
        {
            "c": client,
            "v": version,
            "os": os_name,
            "sha": sha,
            "t": built_at,
            "k": key_id,
        },
        separators=(",", ":"),
    )
    encoded = b64url(payload.encode())
    mac = hmac.new(build_key, f"b1:{encoded}".encode(), hashlib.sha256).digest()
    return f"{encoded}.{b64url(mac)}"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--client", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--os", default="")
    parser.add_argument("--sha", default="")
    parser.add_argument("--time", type=int, default=None)
    parser.add_argument("--format", choices=("python", "dotenv"), required=True)
    args = parser.parse_args()

    raw_build_key = os.environ.get("CLIENT_BUILD_KEY", "").strip()
    raw_time_key = os.environ.get("CLIENT_TIME_KEY", "").strip()

    values: dict[str, str] = {}

    key_id = ""
    if raw_time_key:
        fields = raw_time_key.split()
        if len(fields) != 2:
            sys.exit("CLIENT_TIME_KEY must be '<version> <base64 key of 32+ bytes>'")
        key_version, encoded_key = fields
        key = base64.b64decode(encoded_key, validate=True)
        if len(key) < 32:
            sys.exit("CLIENT_TIME_KEY must be '<version> <base64 key of 32+ bytes>'")
        key_id = f"{args.client}:{key_version}"
        values["KEY"] = encoded_key
        values["KEY_ID"] = key_id

    if raw_build_key:
        build_key = base64.b64decode(raw_build_key, validate=True)
        if len(build_key) < 32:
            sys.exit("CLIENT_BUILD_KEY must be a base64 key of 32+ bytes")
        built_at = args.time if args.time is not None else int(time.time())
        values["BUILD"] = make_build(
            build_key, args.client, args.version, args.os, args.sha, built_at, key_id
        )

    if args.format == "python":
        for name, value in values.items():
            print(f"{name} = {value!r}")
    else:
        for name, value in values.items():
            print(f"VITE_CLIENT_{name}={value}")


if __name__ == "__main__":
    main()
