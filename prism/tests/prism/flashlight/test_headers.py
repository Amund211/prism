import sys
from collections.abc import Iterator
from types import SimpleNamespace

import pytest

from prism import VERSION_STRING
from prism.flashlight import build_info, build_info_defaults
from prism.flashlight.build_info import client_time_from
from prism.flashlight.headers import make_flashlight_client_headers


@pytest.fixture(autouse=True)
def default_build_info(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setitem(sys.modules, "prism._build_info", None)
    build_info.load_module.cache_clear()
    yield
    build_info.load_module.cache_clear()


def test_make_flashlight_client_headers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("prism.flashlight.headers.time.time", lambda: 1766000000)
    assert make_flashlight_client_headers() == {
        "X-Client-Type": "prism",
        "X-Client-Version": VERSION_STRING,
        "X-Client-Build": build_info_defaults.BUILD,
        "X-Client-Time": client_time_from(
            build_info_defaults.KEY, "prism:0", 1766000000
        ),
    }


def test_make_flashlight_client_headers_with_build_info(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(
        sys.modules,
        "prism._build_info",
        SimpleNamespace(
            BUILD="abc.def",
            KEY="AQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQE=",
            KEY_ID="prism:1",
        ),
    )
    monkeypatch.setattr("prism.flashlight.headers.time.time", lambda: 1766000000)
    assert make_flashlight_client_headers() == {
        "X-Client-Type": "prism",
        "X-Client-Version": VERSION_STRING,
        "X-Client-Build": "abc.def",
        "X-Client-Time": (
            "prism.1.1766000000.1-jiy0IUhftI3Tq3yJ2KgdUZEqjAuZz8tOjthAR5DC0"
        ),
    }


def test_make_flashlight_client_headers_returns_fresh_dict() -> None:
    # Callers merge and mutate the result, so it must not share state
    first = make_flashlight_client_headers()
    first["X-User-Id"] = "mutated"
    assert "X-User-Id" not in make_flashlight_client_headers()
