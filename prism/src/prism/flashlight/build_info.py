"""Build info sent to flashlight. Experimental and not in use yet."""

import base64
import binascii
import functools
import hashlib
import hmac
import importlib
from types import ModuleType

from prism.flashlight import build_info_defaults


@functools.cache
def load_module() -> ModuleType:
    try:
        module = importlib.import_module("prism._build_info")
    except ImportError:
        return build_info_defaults
    if build_info_from(module) is None:
        return build_info_defaults
    return module


def build_info_from(module: object) -> str | None:
    value = getattr(module, "BUILD", None)
    if not isinstance(value, str) or not value:
        return None
    return value


def client_time_from(key: object, key_id: object, now: float) -> str | None:
    if not isinstance(key, str) or not isinstance(key_id, str):
        return None

    parts = key_id.split(":")
    if len(parts) != 2 or not all(parts) or "." in key_id:
        return None

    try:
        raw_key = base64.b64decode(key, validate=True)
    except binascii.Error, ValueError:
        return None
    if not raw_key:
        return None

    timestamp = str(int(now))
    mac = hmac.new(
        raw_key, f"t1:{key_id}:{timestamp}".encode(), hashlib.sha256
    ).digest()
    encoded_mac = base64.urlsafe_b64encode(mac).rstrip(b"=").decode()
    return f"{parts[0]}.{parts[1]}.{timestamp}.{encoded_mac}"


def get_build_info() -> str | None:
    return build_info_from(load_module())


def get_client_time(now: float) -> str | None:
    module = load_module()
    return client_time_from(
        getattr(module, "KEY", None), getattr(module, "KEY_ID", None), now
    )
