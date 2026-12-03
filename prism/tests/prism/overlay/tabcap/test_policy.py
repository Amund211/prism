import pytest

from prism.overlay.state import OverlayState
from prism.overlay.tabcap.policy import (
    CAPTURE_DELAYS_MS,
    burst_origin,
    known_names,
)


def test_capture_delays_ms() -> None:
    # One capture once the list shows, and one retry
    assert CAPTURE_DELAYS_MS == (150, 300)


def test_known_names() -> None:
    state = OverlayState(
        party_members=frozenset(("p",)),
        lobby_players=frozenset(("b", "a")),
        alive_players=frozenset(("a", "c")),
        own_username="me",
    )
    assert known_names(state) == ["a", "b", "c", "me", "p"]
    assert known_names(OverlayState()) == []


@pytest.mark.parametrize(
    "pressed_at, last_capture, result",
    (
        # No capture yet: count from the press
        (10.0, None, 10.0),
        # Last capture long ago: count from the press
        (10.0, 5.0, 10.0),
        # First capture at 10.15 is exactly 0.3 s after the last one
        (10.0, 9.85, 10.0),
        # Tap at 9.85 took a capture at 10.0, press again at 10.05:
        # first capture at 10.3 instead of 10.2
        (10.05, 10.0, 10.15),
    ),
)
def test_burst_origin(
    pressed_at: float, last_capture: float | None, result: float
) -> None:
    assert burst_origin(
        pressed_at=pressed_at, last_capture=last_capture
    ) == pytest.approx(result)
