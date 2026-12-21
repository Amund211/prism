"""Hide the prism window from screen capture on Windows"""

import logging
import sys
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: nocover
    import tkinter as tk

logger = logging.getLogger(__name__)

WDA_NONE = 0x0
WDA_EXCLUDEFROMCAPTURE = 0x11

# Windows 10 2004, the first build with WDA_EXCLUDEFROMCAPTURE
# Older builds show a black box instead (WDA_MONITOR), which is worse
_MIN_EXCLUDE_BUILD = 19041

_GA_ROOT = 2


def wanted_display_affinity(
    hide: bool, platform: str, windows_build: int | None
) -> int | None:
    """The affinity to set, or None to make no call"""
    if platform != "win32" or windows_build is None:
        return None
    if windows_build < _MIN_EXCLUDE_BUILD:
        return None
    return WDA_EXCLUDEFROMCAPTURE if hide else WDA_NONE


def set_display_affinity(root: "tk.Misc", hide: bool) -> None:  # pragma: nocover
    """Set the display affinity of the top level window of root"""
    if sys.platform != "win32":
        return

    # .build is the build the exe manifest declares, not the real OS build
    affinity = wanted_display_affinity(
        hide, sys.platform, sys.getwindowsversion().platform_version[2]
    )
    if affinity is None:
        return

    import ctypes
    from ctypes import wintypes

    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.GetAncestor.restype = wintypes.HWND
        user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        user32.SetWindowDisplayAffinity.restype = wintypes.BOOL
        user32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]

        # winfo_id is the Tk client window; the affinity needs the top level
        hwnd = user32.GetAncestor(root.winfo_id(), _GA_ROOT)
        if not hwnd:
            logger.warning("Failed to get the top level window for display affinity")
            return

        if not user32.SetWindowDisplayAffinity(hwnd, affinity):
            logger.warning(
                f"SetWindowDisplayAffinity({affinity:#x}) failed: "
                f"error {ctypes.get_last_error()}"
            )
            return
    except Exception:
        logger.exception("Failed to set display affinity")
        return

    logger.debug(f"Set display affinity {affinity:#x}")
