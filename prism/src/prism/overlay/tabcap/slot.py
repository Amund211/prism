"""
The hand-off from the grab thread to the read thread: one slot that holds the
newest Tab press and its screenshots (newest wins). No locks here: the worker
guards the slot with its condition.
"""

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Final

from prism.overlay.state import OverlayState
from prism.overlay.tabcap.capture import RawCapture
from prism.overlay.tabcap.policy import (
    CAPTURE_DELAYS_MS,
    HELD_START_DELAYS_MS,
    HELD_START_MAX_SECONDS,
)

if TYPE_CHECKING:  # pragma: nocover
    from prism.overlay.tabcap.reader import ReadResult


@dataclass(frozen=True, slots=True)
class Press:
    id: int
    at: float  # monotonic
    at_wall: datetime
    # The state at the press, to check should_run again before the read
    state: OverlayState
    # Tab held across the game start: `at` is the game start
    held_start: bool = False

    @property
    def delays_ms(self) -> tuple[int, ...]:
        return HELD_START_DELAYS_MS if self.held_start else CAPTURE_DELAYS_MS


def press_held_to_game(
    press_id: int, state: OverlayState, now: float, now_wall: datetime
) -> Press:
    """The press for a Tab held outside a game until state got in a game"""
    assert state.last_game_start is not None
    since_start = now - state.last_game_start
    if since_start > HELD_START_MAX_SECONDS:
        # A guessed start: the game is running, so the list is ready
        return Press(press_id, now, now_wall, state)

    return Press(
        press_id,
        state.last_game_start,
        now_wall - timedelta(seconds=since_start),
        state,
        held_start=True,
    )


@dataclass(frozen=True, slots=True)
class Shot:
    press: Press
    attempt: int
    delay_ms: int  # planned
    actual_delay_ms: float  # grab start - press
    grab_ms: float
    grabbed_at: float  # monotonic, at the end of the grab
    capture: RawCapture
    # The game and the names at the time of the screenshot, not at the read
    game_start: float | None
    known: list[str]

    @property
    def since_start_ms(self) -> float | None:
        """Grab start - game start"""
        if self.game_start is None:
            return None
        return (self.grabbed_at - self.game_start) * 1000 - self.grab_ms


@dataclass(frozen=True, slots=True)
class Read:
    shot: Shot


class _Finish:
    """End the active press: after_read with what it has"""


FINISH: Final = _Finish()

Action = Read | _Finish


class PressSlot:
    def __init__(self) -> None:
        self._press: Press | None = None
        self._shots: dict[int, Shot] = {}
        self._taken = False  # The reader took a shot of the press
        self._grabbing = False

    # Grab thread
    def accept(self, press: Press) -> int | None:
        """Make `press` the newest. The id of a press dropped before its read."""
        dropped = self._press.id if self._press and not self._taken else None
        self._press = press
        self._shots = {}
        self._taken = False
        self._grabbing = True
        return dropped

    def wants_grab(self, press_id: int) -> bool:
        """False once the press is replaced or finished"""
        return self._press is not None and self._press.id == press_id

    def put(self, shot: Shot) -> bool:
        if not self.wants_grab(shot.press.id):
            return False
        self._shots[shot.attempt] = shot
        return True

    def grabs_over(self, press_id: int) -> None:
        if self._press is None or self._press.id != press_id:
            return
        self._grabbing = False
        if not self._taken and not self._shots:
            # Released before the first screenshot
            self._press = None

    # Read thread
    def next_action(self, active: int | None) -> Action | None:
        """
        What the reader does next. `active` is the press the reader has read
        a shot of and not finished. None: wait.
        """
        if active is not None and (self._press is None or self._press.id != active):
            return FINISH  # Replaced by a newer press
        if self._press is None:
            return None
        if self._shots:
            self._taken = True
            return Read(self._shots.pop(min(self._shots)))
        if active is not None and not self._grabbing:
            return FINISH  # No retry will come
        return None

    def finished(self, press_id: int) -> None:
        if self._press is not None and self._press.id == press_id:
            self._press = None
            self._shots = {}


@dataclass(frozen=True, slots=True)
class PressReads:
    """The reads of one press, for one after_read"""

    tab_found: bool = False
    has_teams: bool = False
    # (game start, known, result) of the read to keep
    read: "tuple[float | None, list[str], ReadResult | None] | None" = None

    @property
    def needs_retry(self) -> bool:
        """Read the next screenshot of the press if no read gave teams"""
        return not self.has_teams

    def add(
        self, game_start: float | None, known: list[str], result: "ReadResult | None"
    ) -> "PressReads":
        found = result is not None and result.tab_found
        return replace(
            self,
            tab_found=self.tab_found or found,
            has_teams=self.has_teams or (result is not None and bool(result.teams)),
            # A failed retry must not replace a read with a tab list
            read=(
                (game_start, known, result) if self.read is None or found else self.read
            ),
        )
