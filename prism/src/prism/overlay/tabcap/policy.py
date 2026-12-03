"""When to take tab-list screenshots, and what to read from them"""

from prism.overlay.state import OverlayState

# Delays after the Tab press. The game draws the list from ~30 ms. The retry
# runs only if the first read finds no team. Stops when Tab is released.
CAPTURE_DELAYS_MS = (150, 300)
# Min time from the last capture to the first capture of a new burst
MIN_CAPTURE_INTERVAL_SECONDS = 0.3


def known_names(state: OverlayState) -> list[str]:
    """Names the recognition can match rows against"""
    names = state.lobby_players | state.alive_players | state.party_members
    if state.own_username is not None:
        names |= {state.own_username}
    return sorted(names)


def burst_origin(*, pressed_at: float, last_capture: float | None) -> float:
    """
    Time that CAPTURE_DELAYS_MS count from: the press, or later so that the
    first capture comes MIN_CAPTURE_INTERVAL_SECONDS after the last capture.
    """
    if last_capture is None:
        return pressed_at
    first_delay = CAPTURE_DELAYS_MS[0] / 1000
    return max(pressed_at, last_capture + MIN_CAPTURE_INTERVAL_SECONDS - first_delay)
