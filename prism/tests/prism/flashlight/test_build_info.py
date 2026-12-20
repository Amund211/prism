import sys
from collections.abc import Iterator
from types import SimpleNamespace

import pytest

from prism.flashlight import build_info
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


def test_module_absent(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "prism._build_info", None)
    assert build_info.load_module() is None
    assert get_build_info() is None
    assert get_client_time(1766000000) is None


def test_module_present(monkeypatch: pytest.MonkeyPatch) -> None:
    module = SimpleNamespace(BUILD="abc.def", KEY=KEY, KEY_ID="prism:1")
    monkeypatch.setitem(sys.modules, "prism._build_info", module)
    assert get_build_info() == "abc.def"
    assert get_client_time(1766000000) == EXPECTED_TIME
