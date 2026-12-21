"""
Take a screenshot on each Tab press and read the teams from it. The image
is stored on disk only by the CaptureStore, when the setting is on.

The pynput callbacks only set state and put on a queue. All capture and
recognition work happens on the worker thread.
"""

import logging
import os
import sys
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from prism import VERSION_STRING
from prism.overlay.events import TabcapReadEvent
from prism.overlay.state import OverlayState
from prism.overlay.tabcap.capture import Grabber
from prism.overlay.tabcap.policy import (
    CAPTURE_DELAYS_MS,
    NO_TAB_HINT_STREAK,
    RunRecord,
    after_read,
    known_names,
    should_run,
)
from prism.overlay.tabcap.screenshot import from_bgra
from prism.overlay.tabcap.store import Capture, CaptureStore, make_record, stem

if TYPE_CHECKING:  # pragma: nocover
    from collections.abc import Iterable

    from prism.overlay.tabcap.reader import ReadResult
    from prism.overlay.tabcap.screenshot import Screenshot

    ReadTeams = Callable[[Screenshot, Iterable[str]], ReadResult]

logger = logging.getLogger(__name__)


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
        # Worker thread only
        self._record = RunRecord(None)
        self._model_sha256 = ""

    def start(self) -> None:
        threading.Thread(target=self._run, name="TabcapWorker", daemon=True).start()

    # pynput thread
    def on_tab_press(self) -> None:
        with self._cond:
            self._held = True
            self._press_count += 1
            # Replaces a press that the worker has not started yet
            self._pending = (self._press_count, time.monotonic(), datetime.now(UTC))
            self._cond.notify()

    # pynput thread
    def on_tab_release(self) -> None:
        with self._cond:
            self._held = False
            self._cond.notify()

    def _run(self) -> None:
        _lower_thread_priority()
        try:
            grabber = Grabber()
            read_teams, self._model_sha256 = _load_read_teams()
        except Exception:
            logger.exception("Tabcap: failed to start")
            return

        if sys.platform == "win32" and not grabber.thread_dpi_aware:
            # With display scaling, captures would be cropped or scaled
            logger.warning("Tabcap: disabled, thread is not DPI aware")
            grabber.close()
            return

        while True:
            with self._cond:
                self._cond.wait_for(lambda: self._pending is not None)
                assert self._pending is not None
                press_id, pressed_at, pressed_at_wall = self._pending
                self._pending = None
            try:
                self._burst(grabber, read_teams, press_id, pressed_at, pressed_at_wall)
            except Exception:
                logger.exception("Tabcap: burst failed")

    def _wait_until(self, at: float, press_id: int) -> bool:
        """Wait until `at`. Return False if the hold `press_id` ends first."""
        with self._cond:
            while self._held and self._press_count == press_id:
                remaining = at - time.monotonic()
                if remaining <= 0:
                    return True
                self._cond.wait(remaining)
            return False

    def _burst(
        self,
        grabber: Grabber,
        read_teams: "ReadTeams",
        press_id: int,
        pressed_at: float,
        pressed_at_wall: datetime,
    ) -> None:
        # A Tab held across the game start gives no read: the press is
        # skipped while the game id is None. We may capture again on the
        # game start while Tab is held.
        if not should_run(self._record, self.get_state(), time.monotonic()):
            logger.info("Tabcap: outside a game, no budget or no need, skipping")
            return

        tab_found = False
        read: tuple[float | None, list[str], "ReadResult | None"] | None = None
        for attempt, delay_ms in enumerate(CAPTURE_DELAYS_MS):
            if not self._wait_until(pressed_at + delay_ms / 1000, press_id):
                break

            # The game at the time of the screenshot, not at the press.
            # A press right at game start can still read None and the burst
            # stops. We may improve this: capture again while Tab is held
            # across the game start, or accept reads outside a detected game.
            state = self.get_state()
            known = known_names(state)
            result = self._capture(
                grabber,
                read_teams,
                known,
                pressed_at=pressed_at,
                pressed_at_wall=pressed_at_wall,
                attempt=attempt,
                delay_ms=delay_ms,
            )
            found = result is not None and result.tab_found
            tab_found = tab_found or found
            # A failed retry must not replace a read with a tab list
            if read is None or found:
                read = (state.last_game_start, known, result)
            if result is not None and result.teams:
                self.put_event(TabcapReadEvent(state.last_game_start, result.teams))
                break

        if read is None:
            return  # Released before the first screenshot

        game_start, known, result = read
        self._record = after_read(
            self._record,
            game_start=game_start,
            now=time.monotonic(),
            tab_found=tab_found,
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

    def _capture(
        self,
        grabber: Grabber,
        read_teams: "ReadTeams",
        known: list[str],
        *,
        pressed_at: float,
        pressed_at_wall: datetime,
        attempt: int,
        delay_ms: int,
    ) -> "ReadResult | None":
        """The read, or None if it failed"""
        actual_delay_ms = (time.monotonic() - pressed_at) * 1000
        start = time.perf_counter()
        capture = grabber.grab_all()
        grab_ms = _ms(start)

        start = time.perf_counter()
        image = from_bgra(capture.bgra, capture.width, capture.height)
        from_bgra_ms = _ms(start)

        start = time.perf_counter()
        result: "ReadResult | None" = None
        error = None
        try:
            result = read_teams(image, known)
        except Exception as e:
            logger.exception("Tabcap: read failed")
            error = repr(e)
        read_ms = _ms(start)

        teams = result.teams if result is not None else {}
        tab_found = result is not None and result.tab_found
        logger.info(
            f"Tabcap: {len(teams)} teams of {len(known)} known, read {read_ms:.0f} ms"
        )

        if self.store is not None and self.store_enabled():
            try:
                record = make_record(
                    prism_version=VERSION_STRING,
                    model_sha256=self._model_sha256,
                    pressed_at=pressed_at_wall,
                    planned_delay_ms=delay_ms,
                    actual_delay_ms=actual_delay_ms,
                    attempt=attempt,
                    monitors=capture.monitors,
                    image_size=(capture.width, capture.height),
                    known=known,
                    finder=result.finder if result is not None else None,
                    tab_found=tab_found,
                    rows=result.rows if result is not None else [],
                    teams=teams,
                    error=error,
                    timing_ms={
                        "grab": grab_ms,
                        "from_bgra": from_bgra_ms,
                        **(result.timing_ms if result is not None else {}),
                        "read": read_ms,
                    },
                )
                self.store.submit(
                    Capture(stem(pressed_at_wall, delay_ms), image, record)
                )
            except Exception:
                logger.exception("Tabcap: failed to queue the capture")

        return result


def _ms(start: float) -> float:  # pragma: nocover
    return (time.perf_counter() - start) * 1000
