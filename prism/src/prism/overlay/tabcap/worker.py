"""
Take a screenshot on each Tab press and read the teams from it. The image
stays in memory only.

The pynput callbacks only set state and put on a queue. All capture and
recognition work happens on the worker thread.
"""

import logging
import os
import sys
import threading
import time
from collections.abc import Callable
from typing import TYPE_CHECKING

from prism.overlay.state import OverlayState
from prism.overlay.tabcap.capture import Grabber, RawCapture
from prism.overlay.tabcap.policy import (
    CAPTURE_DELAYS_MS,
    burst_origin,
    known_names,
)
from prism.overlay.tabcap.screenshot import Team, from_bgra

if TYPE_CHECKING:  # pragma: nocover
    from collections.abc import Iterable

    from prism.overlay.tabcap.screenshot import Screenshot

    ReadTeams = Callable[[Screenshot, Iterable[str]], dict[str, Team]]

logger = logging.getLogger(__name__)


def _load_read_teams() -> "ReadTeams":  # pragma: nocover
    # Use one BLAS thread, so recognition does not take every core from the game
    for var in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
        os.environ.setdefault(var, "1")
    # Lazy: cv2, onnxruntime, numpy and PIL are not in the macOS build
    import cv2

    from prism.overlay.tabcap.reader import read_teams
    from prism.overlay.tabcap.reader.model import session

    # cv2 uses all cores by default
    cv2.setNumThreads(1)
    # Fail here, not on each Tab press, if onnxruntime is missing (Python 3.15)
    session()
    return read_teams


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
        on_teams: Callable[[OverlayState, dict[str, Team]], None],
    ) -> None:
        self.get_state = get_state
        # Called on the worker thread with the state at Tab press
        self.on_teams = on_teams

        self._cond = threading.Condition()
        # Guarded by _cond. A hold is identified by its press number.
        self._held = False
        self._press_count = 0
        self._pending: tuple[int, float] | None = None
        # Worker thread only
        self._last_capture: float | None = None

    def start(self) -> None:
        threading.Thread(target=self._run, name="TabcapWorker", daemon=True).start()

    # pynput thread
    def on_tab_press(self) -> None:
        with self._cond:
            self._held = True
            self._press_count += 1
            # Replaces a press that the worker has not started yet
            self._pending = (self._press_count, time.monotonic())
            self._cond.notify()

    # pynput thread
    def on_tab_release(self) -> None:
        with self._cond:
            self._held = False
            self._cond.notify()

    def _run(self) -> None:
        try:
            grabber = Grabber()
            read_teams = _load_read_teams()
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
                press_id, pressed_at = self._pending
                self._pending = None
            try:
                self._burst(grabber, read_teams, press_id, pressed_at)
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
    ) -> None:
        state = self.get_state()
        known = known_names(state)
        origin = burst_origin(pressed_at=pressed_at, last_capture=self._last_capture)

        for delay_ms in CAPTURE_DELAYS_MS:
            if not self._wait_until(origin + delay_ms / 1000, press_id):
                return

            self._last_capture = time.monotonic()
            teams = _read(read_teams, grabber.grab_all(), known)
            if teams:
                self.on_teams(state, teams)
                return


def _read(
    read_teams: "ReadTeams", capture: RawCapture, known: list[str]
) -> dict[str, Team]:  # pragma: nocover
    start = time.monotonic()
    teams = read_teams(from_bgra(capture.bgra, capture.width, capture.height), known)
    logger.info(
        f"Tabcap: {len(teams)} teams of {len(known)} known, "
        f"read {(time.monotonic() - start) * 1000:.0f} ms"
    )
    return teams
