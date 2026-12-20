import base64
import json
import sys
from collections.abc import Iterator
from types import SimpleNamespace

import pytest

from prism.flashlight import build_info, build_info_defaults
from prism.flashlight.build_info import (
    build_info_from,
    client_time_from,
    get_build_info,
    get_client_time,
)

KEY = "AQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQE="
# Shared with flashlight/internal/clientbuild tests
EXPECTED_TIME = "prism.1.1766000000.1-jiy0IUhftI3Tq3yJ2KgdUZEqjAuZz8tOjthAR5DC0"


@pytest.fixture(autouse=True)
def clear_cache() -> Iterator[None]:
    build_info.load_module.cache_clear()
    yield
    build_info.load_module.cache_clear()


def test_client_time_from() -> None:
    assert client_time_from(KEY, "prism:1", 1766000000.7) == EXPECTED_TIME


@pytest.mark.parametrize(
    "key, key_id",
    (
        (None, "prism:1"),
        (KEY, None),
        (123, "prism:1"),
        (KEY, 1),
        ("not base64!", "prism:1"),
        ("", "prism:1"),
        (KEY, "prism"),
        (KEY, ":1"),
        (KEY, "prism:"),
        (KEY, "pri.sm:1"),
        (KEY, "prism:1:2"),
    ),
)
def test_client_time_from_bad_values(key: object, key_id: object) -> None:
    assert client_time_from(key, key_id, 1766000000) is None


@pytest.mark.parametrize(
    "module, expected",
    (
        (None, None),
        (SimpleNamespace(), None),
        (SimpleNamespace(BUILD=123), None),
        (SimpleNamespace(BUILD=""), None),
        (SimpleNamespace(BUILD="abc.def"), "abc.def"),
    ),
)
def test_build_info_from(module: object, expected: str | None) -> None:
    assert build_info_from(module) == expected


def test_default_build_info(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "prism._build_info", None)
    assert build_info.load_module() is build_info_defaults
    assert get_build_info() == build_info_defaults.BUILD
    assert get_client_time(1766000000) == client_time_from(
        build_info_defaults.KEY, "prism:0", 1766000000
    )


def test_default_build_info_for_empty_module(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "prism._build_info", SimpleNamespace())
    assert build_info.load_module() is build_info_defaults
    assert get_build_info() == build_info_defaults.BUILD


def test_default_build_info_values() -> None:
    assert build_info_defaults.KEY_ID == "prism:0"
    client_time = client_time_from(
        build_info_defaults.KEY, build_info_defaults.KEY_ID, 1766000000
    )
    assert client_time is not None
    assert client_time.startswith("prism.0.1766000000.")

    encoded, _, mac = build_info_defaults.BUILD.partition(".")
    payload = json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))
    assert payload["c"] == "prism"
    assert payload["k"] == "prism:0"
    assert len(mac) == 43


def test_module_present(monkeypatch: pytest.MonkeyPatch) -> None:
    module = SimpleNamespace(BUILD="abc.def", KEY=KEY, KEY_ID="prism:1")
    monkeypatch.setitem(sys.modules, "prism._build_info", module)
    assert get_build_info() == "abc.def"
    assert get_client_time(1766000000) == EXPECTED_TIME
