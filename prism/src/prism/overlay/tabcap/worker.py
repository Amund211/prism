"""
Take a screenshot on each Tab press and read the teams from it. The image
is stored on disk only by the CaptureStore, when the setting is on.

The pynput callbacks only set state. The grab thread takes the screenshots at
the press + 150 / 300 ms, also while the read thread reads an earlier press.
It puts them in one slot, where the newest press wins. The read thread reads
them at a low priority.

A press outside a game waits while Tab is held. If a game starts, it grabs at
the start + 500 / 1500 ms.
"""

import logging
import os
import sys
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from prism import VERSION_STRING
from prism.overlay.events import TabcapReadEvent
from prism.overlay.state import OverlayState
from prism.overlay.tabcap.capture import Grabber
from prism.overlay.tabcap.policy import (
    NO_TAB_HINT_STREAK,
    RunRecord,
    after_read,
    known_names,
    should_run,
)
from prism.overlay.tabcap.screenshot import from_bgra
from prism.overlay.tabcap.slot import Action, Press, PressReads, PressSlot, Read, Shot
from prism.overlay.tabcap.store import Capture, CaptureStore, make_record, stem

if TYPE_CHECKING:  # pragma: nocover
    from collections.abc import Iterable

    from prism.overlay.tabcap.reader import ReadResult
    from prism.overlay.tabcap.screenshot import Screenshot

    ReadTeams = Callable[[Screenshot, Iterable[str]], ReadResult]

logger = logging.getLogger(__name__)

# How often a Tab held outside a game checks for the game start
GAME_POLL_SECONDS = 0.05


def _load_read_teams() -> tuple["ReadTeams", str]:  # pragma: nocover
    """The reader and the SHA-256 of its model"""
    # Use one BLAS thread, so recognition does not take every core from the game
    for var in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
        os.environ.setdefault(var, "1")
    # Lazy: cv2, onnxruntime, numpy and PIL are not in the macOS build
    import cv2

    from prism.overlay.tabcap.reader import read_teams_timed
    from prism.overlay.tabcap.reader.model import session, sha256

    # cv2 uses all cores by default
    cv2.setNumThreads(1)
    # Fail here, not on each Tab press, if onnxruntime is missing (Python 3.15)
    session()
    return read_teams_timed, sha256()


def _lower_thread_priority() -> None:  # pragma: nocover
    """Give the game the CPU first: reads can take a few hundred ms"""
    try:
        if sys.platform == "win32":
            import ctypes

            THREAD_PRIORITY_BELOW_NORMAL = -1
            kernel32 = ctypes.windll.kernel32
            kernel32.GetCurrentThread.restype = ctypes.c_void_p
            kernel32.SetThreadPriority.argtypes = [ctypes.c_void_p, ctypes.c_int]
            if not kernel32.SetThreadPriority(
                kernel32.GetCurrentThread(), THREAD_PRIORITY_BELOW_NORMAL
            ):
                logger.warning("Tabcap: SetThreadPriority failed")
        elif sys.platform == "linux":
            # Linux nice values are per thread
            tid = threading.get_native_id()
            os.setpriority(
                os.PRIO_PROCESS, tid, os.getpriority(os.PRIO_PROCESS, tid) + 5
            )
    except Exception:
        logger.exception("Tabcap: failed to lower the thread priority")


def capture_supported() -> bool:  # pragma: nocover
    if sys.platform == "win32":
        return True
    if sys.platform == "linux":
        wayland = (
            os.environ.get("XDG_SESSION_TYPE") == "wayland"
            or "WAYLAND_DISPLAY" in os.environ
        )
        return not wayland and "DISPLAY" in os.environ
    # macOS: no Tab listener (pynput crash), so no trigger
    return False


# The press being read, and its reads so far
Active = tuple[Press, PressReads]


class TabcapWorker:  # pragma: nocover
    def __init__(
        self,
        get_state: Callable[[], OverlayState],
        put_event: Callable[[TabcapReadEvent], None],
        store: CaptureStore | None = None,
        store_enabled: Callable[[], bool] = lambda: False,
    ) -> None:
        self.get_state = get_state
        # The state thread is the only writer of the state
        self.put_event = put_event
        self.store = store
        self.store_enabled = store_enabled

        self._cond = threading.Condition()
        # Guarded by _cond. A hold is identified by its press number.
        self._held = False
        self._press_count = 0
        # (press number, monotonic press time, wall press time)
        self._pending: tuple[int, float, datetime] | None = None
        self._slot = PressSlot()
        self._reader_ready = False
        # Written by the read thread only. The grab thread reads it at the
        # press: a frozen object, so a reference read is safe.
        self._record = RunRecord(None)
        self._model_sha256 = ""

    def start(self) -> None:
        # Not from the read thread: a Linux thread gets the nice value of
        # the thread that starts it
        threading.Thread(
            target=self._run_grabber, name="TabcapGrabber", daemon=True
        ).start()
        threading.Thread(
            target=self._run_reader, name="TabcapReader", daemon=True
        ).start()

    # pynput thread
    def on_tab_press(self) -> None:
        with self._cond:
            self._held = True
            self._press_count += 1
            # Replaces a press that the grab thread has not started yet
            self._pending = (self._press_count, time.monotonic(), datetime.now(UTC))
            self._cond.notify_all()

    # pynput thread
    def on_tab_release(self) -> None:
        with self._cond:
            self._held = False
            self._cond.notify_all()

    # Grab thread
    def _run_grabber(self) -> None:
        # Normal priority: the time of the grab matters, and a grab is short.
        # Grabber here: mss and the DPI awareness are per thread.
        try:
            grabber = Grabber()
        except Exception:
            logger.exception("Tabcap: failed to start the grab thread")
            return

        if sys.platform == "win32" and not grabber.thread_dpi_aware:
            # With display scaling, captures would be cropped or scaled
            logger.warning("Tabcap: disabled, thread is not DPI aware")
            grabber.close()
            return

        with self._cond:
            # Never set if the model fails to load
            self._cond.wait_for(lambda: self._reader_ready)
            # A press from before is too old to grab
            self._pending = None

        while True:
            with self._cond:
                self._cond.wait_for(lambda: self._pending is not None)
                assert self._pending is not None
                press_id, pressed_at, pressed_at_wall = self._pending
                self._pending = None
            try:
                self._grab_press(grabber, press_id, pressed_at, pressed_at_wall)
            except Exception:
                logger.exception("Tabcap: grab failed")

    def _wait_until(self, at: float, press_id: int) -> bool:
        """Wait until `at`. Return False if the hold `press_id` ends first."""
        with self._cond:
            while self._held and self._press_count == press_id:
                remaining = at - time.monotonic()
                if remaining <= 0:
                    return True
                self._cond.wait(remaining)
            return False

    def _wait_for_game(self, press_id: int) -> OverlayState | None:
        """The state once a game starts, or None if the hold ends first"""
        while True:
            state = self.get_state()
            if state.last_game_start is not None:
                return state
            with self._cond:
                if not (self._held and self._press_count == press_id):
                    return None
                self._cond.wait(GAME_POLL_SECONDS)

    def _grab_press(
        self,
        grabber: Grabber,
        press_id: int,
        pressed_at: float,
        pressed_at_wall: datetime,
    ) -> None:
        state = self.get_state()
        held_start = False
        if state.last_game_start is None:
            # Tab held across the game start: grab after the start
            held_state = self._wait_for_game(press_id)
            if held_state is None:
                logger.info("Tabcap: outside a game, skipping")
                return
            state = held_state
            assert state.last_game_start is not None
            held_start = True
            pressed_at = state.last_game_start
            pressed_at_wall = datetime.now(UTC) - timedelta(
                seconds=time.monotonic() - pressed_at
            )
            logger.info("Tabcap: Tab held across the game start")

        if not should_run(self._record, state, time.monotonic()):
            logger.info("Tabcap: no budget or no need, skipping")
            return

        press = Press(press_id, pressed_at, pressed_at_wall, state, held_start)
        with self._cond:
            dropped = self._slot.accept(press)
            self._cond.notify_all()
        if dropped is not None:
            logger.info("Tabcap: a newer press replaced an unread press")

        try:
            for attempt, delay_ms in enumerate(press.delays_ms):
                if not self._wait_until(pressed_at + delay_ms / 1000, press_id):
                    break
                with self._cond:
                    # Finished by the reader (no retry needed) or replaced
                    if not self._slot.wants_grab(press_id):
                        break

                # The game at the time of the screenshot, not at the press
                # or the read
                state = self.get_state()
                actual_delay_ms = (time.monotonic() - pressed_at) * 1000
                start = time.perf_counter()
                capture = grabber.grab_all()
                grab_ms = _ms(start)
                shot = Shot(
                    press=press,
                    attempt=attempt,
                    delay_ms=delay_ms,
                    actual_delay_ms=actual_delay_ms,
                    grab_ms=grab_ms,
                    grabbed_at=time.monotonic(),
                    capture=capture,
                    game_start=state.last_game_start,
                    known=known_names(state),
                )
                with self._cond:
                    self._slot.put(shot)
                    self._cond.notify_all()
        finally:
            with self._cond:
                self._slot.grabs_over(press_id)
                self._cond.notify_all()

    # Read thread
    def _run_reader(self) -> None:
        _lower_thread_priority()
        try:
            read_teams, self._model_sha256 = _load_read_teams()
        except Exception:
            logger.exception("Tabcap: failed to start")
            return

        with self._cond:
            self._reader_ready = True
            self._cond.notify_all()

        active: Active | None = None
        while True:
            active_id = active[0].id if active is not None else None
            with self._cond:
                action = self._cond.wait_for(lambda: self._slot.next_action(active_id))
            assert action is not None
            press_id = action.shot.press.id if isinstance(action, Read) else active_id
            try:
                active = self._step(read_teams, active, action)
            except Exception:
                logger.exception("Tabcap: read failed")
                if press_id is not None:
                    self._end(press_id)
                active = None

    def _step(
        self, read_teams: "ReadTeams", active: Active | None, action: Action
    ) -> Active | None:
        """Do `action`. The press still being read, if any."""
        if not isinstance(action, Read):
            assert active is not None
            self._finish(*active)
            return None

        shot = action.shot
        if active is None:
            # The record may have changed since the press: check it again,
            # with the state and the time of the press
            if not should_run(self._record, shot.press.state, shot.press.at):
                logger.info("Tabcap: no budget or no need after the last read")
                self._end(shot.press.id)
                return None
            active = (shot.press, PressReads())

        press, reads = active
        result = self._read(read_teams, shot)
        reads = reads.add(shot.game_start, shot.known, result)
        if result is not None and result.players:
            self.put_event(
                TabcapReadEvent(
                    shot.game_start,
                    result.teams,
                    press_id=press.id,
                    players={p.name: p.team for p in result.players},
                    unread=result.unread,
                )
            )

        if reads.needs_retry and shot.attempt + 1 < len(press.delays_ms):
            return (press, reads)
        self._finish(press, reads)
        return None

    def _end(self, press_id: int) -> None:
        """Take the press out of the slot: no more grabs or reads of it"""
        with self._cond:
            self._slot.finished(press_id)
            self._cond.notify_all()

    def _finish(self, press: Press, reads: PressReads) -> None:
        """One record update per press"""
        self._end(press.id)
        if reads.read is None:
            return

        game_start, known, result = reads.read
        self._record = after_read(
            self._record,
            game_start=game_start,
            now=time.monotonic(),
            tab_found=reads.tab_found,
            teams_found=reads.has_teams,
            known=known,
            players=(
                [(p.name, p.snapped) for p in result.players]
                if result is not None
                else []
            ),
            unread=result.unread if result is not None else 0,
        )
        if self._record.no_tab_streak == NO_TAB_HINT_STREAK:
            logger.warning(
                f"Tabcap: no tab list in {NO_TAB_HINT_STREAK} presses in a row. "
                "Is the show on tab key the key of the player list in the game?"
            )

    def _read(self, read_teams: "ReadTeams", shot: Shot) -> "ReadResult | None":
        """The read, or None if it failed"""
        queue_ms = (time.monotonic() - shot.grabbed_at) * 1000
        capture = shot.capture

        start = time.perf_counter()
        image = from_bgra(capture.bgra, capture.width, capture.height)
        from_bgra_ms = _ms(start)

        start = time.perf_counter()
        result: "ReadResult | None" = None
        error = None
        try:
            result = read_teams(image, shot.known)
        except Exception as e:
            logger.exception("Tabcap: read failed")
            error = repr(e)
        read_ms = _ms(start)

        teams = result.teams if result is not None else {}
        tab_found = result is not None and result.tab_found
        players = result.players if result is not None else []
        unread = result.unread if result is not None else 0
        logger.info(
            f"Tabcap: {len(players)} players in {len(set(teams.values()))} teams, "
            f"{unread} unread, {len(shot.known)} known names, "
            f"grab at +{shot.actual_delay_ms:.0f} ms, "
            f"queue {queue_ms:.0f} ms, read {read_ms:.0f} ms"
        )

        if self.store is not None and self.store_enabled():
            try:
                record = make_record(
                    prism_version=VERSION_STRING,
                    model_sha256=self._model_sha256,
                    pressed_at=shot.press.at_wall,
                    planned_delay_ms=shot.delay_ms,
                    actual_delay_ms=shot.actual_delay_ms,
                    attempt=shot.attempt,
                    held_start=shot.press.held_start,
                    since_start_ms=shot.since_start_ms,
                    monitors=capture.monitors,
                    image_size=(capture.width, capture.height),
                    known=shot.known,
                    finder=result.finder if result is not None else None,
                    tab_found=tab_found,
                    rows=result.rows if result is not None else [],
                    teams=teams,
                    players=players,
                    unread=unread,
                    error=error,
                    timing_ms={
                        "grab": shot.grab_ms,
                        # From the end of the grab to the start of the read
                        "queue": queue_ms,
                        "from_bgra": from_bgra_ms,
                        **(result.timing_ms if result is not None else {}),
                        "read": read_ms,
                    },
                )
                self.store.submit(
                    Capture(stem(shot.press.at_wall, shot.delay_ms), image, record)
                )
            except Exception:
                logger.exception("Tabcap: failed to queue the capture")

        return result


def _ms(start: float) -> float:  # pragma: nocover
    return (time.perf_counter() - start) * 1000
