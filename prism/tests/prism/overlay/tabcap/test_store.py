import contextlib
import json
import os
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest
from PIL import Image

from prism.overlay.tabcap.capture import Monitor
from prism.overlay.tabcap.reader.policy import RowRead
from prism.overlay.tabcap.reader.read import PlayerRead
from prism.overlay.tabcap.store import (
    Capture,
    CaptureStore,
    StoredFile,
    files_to_delete,
    make_record,
    stem,
)

PRESSED_AT = datetime(2026, 12, 3, 13, 30, 12, 481_999, tzinfo=UTC)
# Epoch seconds of PRESSED_AT
PRESSED_EPOCH = PRESSED_AT.timestamp()


@pytest.mark.parametrize(
    "pressed_at, delay_ms, expected",
    (
        (PRESSED_AT, 150, "20261203T133012.481Z-150ms"),
        (PRESSED_AT, 300, "20261203T133012.481Z-300ms"),
        # Local time is stored as UTC
        (
            datetime(
                2026, 12, 3, 14, 30, 12, 5_000, tzinfo=timezone(timedelta(hours=1))
            ),
            150,
            "20261203T133012.005Z-150ms",
        ),
    ),
)
def test_stem(pressed_at: datetime, delay_ms: int, expected: str) -> None:
    assert stem(pressed_at, delay_ms) == expected


def test_make_record() -> None:
    record = make_record(
        prism_version="v1.2.3",
        model_sha256="abc",
        pressed_at=PRESSED_AT,
        planned_delay_ms=150,
        actual_delay_ms=152.34,
        attempt=0,
        held_start=True,
        since_start_ms=652.34,
        monitors=(Monitor(0, 0, 3840, 1080), Monitor(0, 0, 1920, 1080)),
        image_size=(3840, 1080),
        known=["Player1", "Player2"],
        finder="grid",
        tab_found=True,
        rows=[RowRead("① Player1 20", 0, 212), RowRead("② Player9 3", 1, 224)],
        teams={"Player1": "red"},
        players=[
            PlayerRead("Player1", "red", True),
            PlayerRead("Player9", None, False),
        ],
        unread=2,
        error=None,
        timing_ms={"grab": 9.123, "read": 74.85},
    )
    assert record == {
        "schema": 3,
        "prism_version": "v1.2.3",
        "model_sha256": "abc",
        "pressed_at": "2026-12-03T13:30:12.481Z",
        "planned_delay_ms": 150,
        "actual_delay_ms": 152.3,
        "attempt": 0,
        "held_start": True,
        "since_start_ms": 652.3,
        "monitors": [
            {"left": 0, "top": 0, "width": 3840, "height": 1080},
            {"left": 0, "top": 0, "width": 1920, "height": 1080},
        ],
        "image_size": [3840, 1080],
        "known": ["Player1", "Player2"],
        "finder": "grid",
        "tab_found": True,
        "rows": [
            {"y": 212, "col": 0, "text": "① Player1 20"},
            {"y": 224, "col": 1, "text": "② Player9 3"},
        ],
        "teams": {"Player1": "red"},
        "players": [
            {"name": "Player1", "team": "red", "snapped": True},
            {"name": "Player9", "team": None, "snapped": False},
        ],
        "unread": 2,
        "error": None,
        "timing_ms": {"grab": 9.1, "read": 74.8},
    }
    # Must be valid JSON
    json.dumps(record)


def test_make_record_outside_a_game() -> None:
    record = make_record(
        prism_version="v1.2.3",
        model_sha256="abc",
        pressed_at=PRESSED_AT,
        planned_delay_ms=150,
        actual_delay_ms=150.0,
        attempt=0,
        held_start=False,
        since_start_ms=None,
        monitors=(),
        image_size=(0, 0),
        known=[],
        finder=None,
        tab_found=False,
        rows=[],
        teams={},
        players=[],
        unread=0,
        error=None,
        timing_ms={},
    )
    assert record["held_start"] is False
    assert record["since_start_ms"] is None


def f(name: str, size: int = 10, age_s: float = 0) -> StoredFile:
    """A stored file `age_s` seconds older than its press"""
    return StoredFile(name, size, PRESSED_EPOCH + age_s)


def delete(
    files: list[StoredFile],
    now_after_press_s: float = 0,
    *,
    max_age_s: float = 1000,
    max_bytes: int = 1000,
    max_pairs: int = 1000,
) -> list[str]:
    return files_to_delete(
        files,
        now=PRESSED_EPOCH + now_after_press_s,
        max_age_s=max_age_s,
        max_bytes=max_bytes,
        max_pairs=max_pairs,
        orphan_age_s=100,
    )


A = "20261203T133012.481Z-150ms"
B = "20261203T133012.481Z-300ms"
C = "20261203T133100.000Z-150ms"


def pair(s: str, size: int = 10) -> list[StoredFile]:
    return [f(f"{s}.png", size), f(f"{s}.json", 1)]


def test_files_to_delete_nothing() -> None:
    assert delete([*pair(A), *pair(B), *pair(C)]) == []
    assert delete([]) == []


def test_files_to_delete_age() -> None:
    # A and B are 61 s old, C is 13 s old
    files = [*pair(C), *pair(A), *pair(B)]
    assert delete(files, now_after_press_s=61, max_age_s=60) == [
        f"{A}.json",
        f"{A}.png",
        f"{B}.json",
        f"{B}.png",
    ]


def test_files_to_delete_pairs() -> None:
    files = [*pair(C), *pair(B), *pair(A)]
    # Oldest first: A and B have the same press, A sorts first
    assert delete(files, max_pairs=2) == [f"{A}.json", f"{A}.png"]
    assert delete(files, max_pairs=0) == [
        f"{A}.json",
        f"{A}.png",
        f"{B}.json",
        f"{B}.png",
        f"{C}.json",
        f"{C}.png",
    ]


def test_files_to_delete_bytes() -> None:
    files = [*pair(A, 100), *pair(B, 100), *pair(C, 100)]
    # 303 bytes in all
    assert delete(files, max_bytes=303) == []
    assert delete(files, max_bytes=302) == [f"{A}.json", f"{A}.png"]
    assert delete(files, max_bytes=101) == [
        f"{A}.json",
        f"{A}.png",
        f"{B}.json",
        f"{B}.png",
    ]


def test_files_to_delete_incomplete() -> None:
    files = [
        # Old: deleted
        f(f"{A}.png.tmp", age_s=0),
        f(f"{A}.png", age_s=0),
        # New: may still be in writing
        f(f"{B}.png", age_s=50),
        f(f"{B}.json.tmp", age_s=50),
        *pair(C),
    ]
    assert delete(files, now_after_press_s=101) == [f"{A}.png", f"{A}.png.tmp"]


def test_files_to_delete_incomplete_counts_bytes() -> None:
    # A new PNG in writing counts to the size, but is not deleted for it
    files = [*pair(A, 100), f(f"{B}.png", 500)]
    assert delete(files, max_bytes=500) == [f"{A}.json", f"{A}.png"]


def test_files_to_delete_json_only() -> None:
    # A JSON with no PNG is a pair too
    assert delete([f(f"{A}.json")], max_pairs=0) == [f"{A}.json"]


def test_files_to_delete_other_files() -> None:
    # Never delete files that are not ours
    files = [f("notes.txt", 10_000), f("20261203T133012.481Z.png", 10_000)]
    assert (
        delete(files, max_bytes=0, max_pairs=0, max_age_s=0, now_after_press_s=1e6)
        == []
    )


def capture(s: str = A) -> Capture:
    return Capture(stem=s, image=Image.new("RGB", (8, 4), "red"), record={"a": 1})


def make_store(directory: Path, **kwargs: int) -> CaptureStore:
    # No age limit: the stems have fixed dates, and prune uses the real time
    return CaptureStore(directory, max_age_s=float("inf"), **kwargs)


def test_write(tmp_path: Path) -> None:
    store = make_store(tmp_path / "captures")
    store.write(capture())
    assert sorted(p.name for p in (tmp_path / "captures").iterdir()) == [
        f"{A}.json",
        f"{A}.png",
    ]
    assert json.loads((tmp_path / "captures" / f"{A}.json").read_text()) == {"a": 1}
    with Image.open(tmp_path / "captures" / f"{A}.png") as image:
        assert image.size == (8, 4)
        assert image.getpixel((0, 0)) == (255, 0, 0)


def test_write_low_disk_space(tmp_path: Path) -> None:
    store = make_store(tmp_path, min_free_bytes=1 << 62)
    store.write(capture())
    assert list(tmp_path.iterdir()) == []


def test_prune(tmp_path: Path) -> None:
    store = make_store(tmp_path, max_pairs=1)
    store.write(capture(A))
    store.write(capture(C))
    (tmp_path / "notes.txt").write_text("not ours")
    (tmp_path / "subdir").mkdir()
    store.prune()
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        f"{C}.json",
        f"{C}.png",
        "notes.txt",
        "subdir",
    ]


def test_prune_delete_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A file that cannot be deleted (e.g. locked on Windows) is skipped"""
    store = make_store(tmp_path, max_pairs=0)
    store.write(capture(A))
    store.write(capture(C))
    unlink = Path.unlink

    def locked_a_png(self: Path, missing_ok: bool = False) -> None:
        if self.name == f"{A}.png":
            raise PermissionError("locked")
        unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", locked_a_png)
    store.prune()
    assert sorted(p.name for p in tmp_path.iterdir()) == [f"{A}.png"]


class _GoneEntry:
    """A scandir entry for a file deleted after the scan"""

    name = f"{A}.png"

    def is_file(self) -> bool:
        return True

    def stat(self) -> os.stat_result:
        raise FileNotFoundError(self.name)


def test_prune_file_gone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = make_store(tmp_path, max_pairs=0)
    store.write(capture(C))
    scandir = os.scandir

    @contextlib.contextmanager
    def scandir_with_gone(path: Path) -> Iterator[list[object]]:
        with scandir(path) as it:
            yield [_GoneEntry(), *it]

    monkeypatch.setattr(os, "scandir", scandir_with_gone)
    store.prune()
    monkeypatch.undo()
    assert list(tmp_path.iterdir()) == []


def test_prune_missing_dir(tmp_path: Path) -> None:
    make_store(tmp_path / "missing").prune()


def test_submit_full_queue(tmp_path: Path) -> None:
    store = make_store(tmp_path, queue_size=1)
    assert store.submit(capture(A))
    # Not started: nothing takes from the queue
    assert not store.submit(capture(B))


def test_thread(tmp_path: Path) -> None:
    store = make_store(tmp_path / "captures", prune_every=1, max_pairs=1)
    store.start()
    assert store.submit(capture(A))
    assert store.submit(capture(C))
    store.join()
    assert sorted(p.name for p in (tmp_path / "captures").iterdir()) == [
        f"{C}.json",
        f"{C}.png",
    ]


def test_thread_survives_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = make_store(tmp_path, prune_every=1)
    write = store.write

    def fail_on_a(c: Capture) -> None:
        if c.stem == A:
            raise OSError("disk error")
        write(c)

    def fail_prune() -> None:
        raise OSError("disk error")

    monkeypatch.setattr(store, "write", fail_on_a)
    monkeypatch.setattr(store, "prune", fail_prune)
    store.start()
    assert store.submit(capture(A))
    assert store.submit(capture(C))
    store.join()
    assert sorted(p.name for p in tmp_path.iterdir()) == [f"{C}.json", f"{C}.png"]
