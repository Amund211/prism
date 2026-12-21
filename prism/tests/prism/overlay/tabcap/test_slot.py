from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from prism.overlay.state import OverlayState
from prism.overlay.tabcap.capture import RawCapture
from prism.overlay.tabcap.policy import CAPTURE_DELAYS_MS, HELD_START_DELAYS_MS
from prism.overlay.tabcap.reader import PlayerRead, ReadResult
from prism.overlay.tabcap.slot import (
    FINISH,
    Press,
    PressReads,
    PressSlot,
    Read,
    Shot,
    press_held_to_game,
)

WALL = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)


def press(press_id: int) -> Press:
    return Press(press_id, float(press_id), WALL, OverlayState())


def shot(press_id: int, attempt: int) -> Shot:
    return Shot(
        press=press(press_id),
        attempt=attempt,
        delay_ms=(150, 300)[attempt],
        actual_delay_ms=151.0,
        grab_ms=10.0,
        grabbed_at=1.0,
        capture=RawCapture(b"", 0, 0, ()),
        game_start=None,
        known=["a"],
    )


def test_press_delays() -> None:
    assert press(1).delays_ms == CAPTURE_DELAYS_MS
    held = Press(1, 1.0, WALL, OverlayState(), held_start=True)
    assert held.delays_ms == HELD_START_DELAYS_MS


def test_press_held_to_game() -> None:
    # The game started 0.25 s ago
    state = OverlayState(last_game_start=99.75)
    assert press_held_to_game(1, state, 100.0, WALL) == Press(
        1, 99.75, WALL - timedelta(seconds=0.25), state, held_start=True
    )


def test_press_held_to_guessed_game() -> None:
    # The start was guessed: the game is already running
    state = OverlayState(last_game_start=40.0)
    assert press_held_to_game(1, state, 100.0, WALL) == Press(1, 100.0, WALL, state)


def test_since_start_ms() -> None:
    # The grab started at 1.0 - 0.010 s, the game at 0.5 s
    assert shot(1, 0).since_start_ms is None
    assert replace(shot(1, 0), game_start=0.5).since_start_ms == pytest.approx(490.0)


def test_empty() -> None:
    slot = PressSlot()
    assert slot.next_action(None) is None
    assert not slot.wants_grab(1)
    assert slot.accept(press(1)) is None


def test_one_press_one_shot() -> None:
    slot = PressSlot()
    slot.accept(press(1))
    assert slot.wants_grab(1)
    assert slot.next_action(None) is None  # Not grabbed yet

    slot.put(shot(1, 0))
    action = slot.next_action(None)
    assert action == Read(shot(1, 0))
    assert slot.next_action(1) is None  # The retry can still come

    # Done before +300 ms: the retry is not grabbed
    slot.finished(1)
    assert not slot.wants_grab(1)
    assert not slot.put(shot(1, 1))
    assert slot.next_action(None) is None


def test_retry() -> None:
    slot = PressSlot()
    slot.accept(press(1))
    slot.put(shot(1, 0))
    assert slot.next_action(None) == Read(shot(1, 0))
    assert slot.wants_grab(1)
    assert slot.put(shot(1, 1))
    slot.grabs_over(1)
    assert slot.next_action(1) == Read(shot(1, 1))
    assert slot.next_action(1) == FINISH


def test_released_before_retry() -> None:
    slot = PressSlot()
    slot.accept(press(1))
    slot.put(shot(1, 0))
    assert slot.next_action(None) == Read(shot(1, 0))
    slot.grabs_over(1)
    assert slot.next_action(1) == FINISH


def test_released_before_first_shot() -> None:
    slot = PressSlot()
    slot.accept(press(1))
    slot.grabs_over(1)
    assert slot.next_action(None) is None
    # The press is gone, so a new press does not replace it
    assert slot.accept(press(2)) is None


def test_newest_press_wins() -> None:
    slot = PressSlot()
    slot.accept(press(1))
    slot.put(shot(1, 0))
    slot.put(shot(1, 1))
    # Press 1 was not read: it is dropped with its images
    assert slot.accept(press(2)) == 1
    assert not slot.wants_grab(1)
    assert not slot.put(shot(1, 1))
    slot.grabs_over(1)  # Old press: no effect
    assert slot.wants_grab(2)

    slot.put(shot(2, 0))
    assert slot.next_action(None) == Read(shot(2, 0))


def test_new_press_while_reading() -> None:
    slot = PressSlot()
    slot.accept(press(1))
    slot.put(shot(1, 0))
    assert slot.next_action(None) == Read(shot(1, 0))
    slot.put(shot(1, 1))

    # Press 1 was taken by the reader, so it is not a dropped press
    assert slot.accept(press(2)) is None
    # The reader ends press 1 with what it has
    assert slot.next_action(1) == FINISH
    slot.finished(1)  # Old press: no effect
    assert slot.next_action(None) is None
    slot.put(shot(2, 0))
    assert slot.next_action(None) == Read(shot(2, 0))


def test_finished_clears_images() -> None:
    slot = PressSlot()
    slot.accept(press(1))
    slot.put(shot(1, 0))
    slot.finished(1)
    assert slot.next_action(None) is None
    assert not slot.wants_grab(1)


def result(tab_found: bool, teams: int) -> ReadResult:
    return ReadResult(
        teams={f"p{i}": "red" for i in range(teams)},
        players=[PlayerRead(f"p{i}", "red", True) for i in range(teams)],
        unread=0,
        finder="f",
        tab_found=tab_found,
        rows=[],
        timing_ms={},
    )


def test_press_reads() -> None:
    reads = PressReads()
    assert not reads.tab_found
    assert reads.read is None

    no_tab = result(False, 0)
    reads = reads.add(100.0, ["a"], no_tab)
    assert not reads.tab_found
    assert reads.read == (100.0, ["a"], no_tab)

    found = result(True, 0)
    reads = reads.add(100.0, ["a", "b"], found)
    assert reads.tab_found
    assert reads.read == (100.0, ["a", "b"], found)

    # A failed retry must not replace a read with a tab list
    reads = reads.add(100.0, ["c"], None)
    assert reads.tab_found
    assert reads.read == (100.0, ["a", "b"], found)


def test_press_reads_failed_first() -> None:
    reads = PressReads().add(None, [], None)
    assert reads.read == (None, [], None)
    assert not reads.tab_found


def test_needs_retry() -> None:
    reads = PressReads()
    assert reads.needs_retry  # Nothing read yet
    assert reads.add(1.0, [], None).needs_retry
    assert reads.add(1.0, [], result(True, 0)).needs_retry
    assert not reads.add(1.0, [], result(True, 1)).needs_retry
