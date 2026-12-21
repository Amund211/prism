import pytest

from prism.overlay.platform.display_affinity import (
    WDA_EXCLUDEFROMCAPTURE,
    WDA_NONE,
    wanted_display_affinity,
)


@pytest.mark.parametrize(
    "hide, platform, windows_build, result",
    (
        (True, "win32", 19041, WDA_EXCLUDEFROMCAPTURE),
        (True, "win32", 26100, WDA_EXCLUDEFROMCAPTURE),
        (False, "win32", 19041, WDA_NONE),
        (False, "win32", 26100, WDA_NONE),
        # Older Windows: the flag is not supported, so do nothing
        (True, "win32", 19040, None),
        (False, "win32", 18363, None),
        (True, "win32", None, None),
        # Not Windows
        (True, "linux", None, None),
        (False, "linux", None, None),
        (True, "darwin", None, None),
    ),
)
def test_wanted_display_affinity(
    hide: bool, platform: str, windows_build: int | None, result: int | None
) -> None:
    assert wanted_display_affinity(hide, platform, windows_build) == result
