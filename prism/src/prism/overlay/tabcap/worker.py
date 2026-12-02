"""
Take a screenshot on each Tab press and read the teams from it. The image
stays in memory only.

The pynput callbacks only set state and put on a queue. All capture and
recognition work happens on the worker thread.
"""

import logging
import os
import queue
import sys
import threading
import time
from collections.abc import Callable
from typing import TYPE_CHECKING

from prism.overlay.state import OverlayState
from prism.overlay.tabcap.capture import Grabber, RawCapture
from prism.overlay.tabcap.policy import (
    CAPTURE_DELAYS_MS,
    known_names,
    should_start_burst,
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
    # Lazy: cv2, onnxruntime, numpy, scipy and PIL are not in the macOS build
    import cv2

    from prism.overlay.tabcap.reader import read_teams

    # cv2 uses all cores by default
    cv2.setNumThreads(1)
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
    def __init__(self, get_state: Callable[[], OverlayState]) -> None:
        self.get_state = get_state

        self._presses: queue.Queue[float] = queue.Queue(maxsize=1)
        self._released = threading.Event()
        self._busy = False
        self._last_burst_start: float | None = None

    def start(self) -> None:
        threading.Thread(target=self._run, name="TabcapWorker", daemon=True).start()

    # pynput thread
    def on_tab_press(self) -> None:
        now = time.monotonic()
        self._released.clear()
        if not should_start_burst(
            now=now, last_burst_start=self._last_burst_start, busy=self._busy
        ):
            return
        self._busy = True
        self._last_burst_start = now
        try:
            self._presses.put_nowait(now)
        except queue.Full:
            self._busy = False

    # pynput thread
    def on_tab_release(self) -> None:
        self._released.set()

    def _run(self) -> None:
        try:
            grabber = Grabber()
            read_teams = _load_read_teams()
        except Exception:
            logger.exception("Tabcap: failed to start")
            return

        while True:
            pressed_at = self._presses.get()
            try:
                self._burst(grabber, read_teams, pressed_at)
            except Exception:
                logger.exception("Tabcap: burst failed")
            finally:
                self._busy = False

    def _burst(
        self, grabber: Grabber, read_teams: "ReadTeams", pressed_at: float
    ) -> None:
        known = known_names(self.get_state())

        for delay_ms in CAPTURE_DELAYS_MS:
            remaining = pressed_at + delay_ms / 1000 - time.monotonic()
            if self._released.wait(max(remaining, 0)):
                return

            if _read(read_teams, grabber.grab_all(), known):
                return


def _read(
    read_teams: "ReadTeams", capture: RawCapture, known: list[str]
) -> dict[str, Team]:  # pragma: nocover
    start = time.monotonic()
    bbox = capture.monitors[0]
    teams = read_teams(from_bgra(capture.bgra, bbox.width, bbox.height), known)
    logger.info(
        f"Tabcap: {len(teams)} teams of {len(known)} known, "
        f"read {(time.monotonic() - start) * 1000:.0f} ms"
    )
    return teams
