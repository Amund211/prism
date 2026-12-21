"""
Stored tabcap captures: one PNG + JSON pair per screenshot, local only.

A writer thread does all disk work, so the Tab listener and the reader do
none. Each file is written to `<name>.tmp`, then renamed: a crash never
leaves a part file with a final name. The JSON is written last, so a pair
is complete when its JSON exists.
"""

import json
import logging
import os
import queue
import re
import shutil
import threading
import time
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from prism.overlay.tabcap.capture import Monitor

if TYPE_CHECKING:  # pragma: nocover
    from prism.overlay.tabcap.reader.policy import RowRead
    from prism.overlay.tabcap.reader.read import PlayerRead
    from prism.overlay.tabcap.screenshot import Screenshot

logger = logging.getLogger(__name__)

# 2: players and unread. 3: held_start and since_start_ms
SCHEMA = 3

MAX_AGE_SECONDS = 30 * 24 * 3600
MAX_BYTES = 2 * 1024**3
MAX_PAIRS = 10_000
# Skip writes when the disk is this full
MIN_FREE_BYTES = 2 * 1024**3
# A .tmp file or a PNG with no JSON this old is left from a crash
ORPHAN_AGE_SECONDS = 3600
PRUNE_EVERY = 50
QUEUE_SIZE = 4

_STAMP_FORMAT = "%Y%m%dT%H%M%S.%fZ"
_NAME_RE = re.compile(r"^(\d{8}T\d{6}\.\d{3}Z-\d+ms)\.(png|json)(\.tmp)?$")


def stem(pressed_at: datetime, delay_ms: int) -> str:
    """File name without extension: UTC press time + planned delay"""
    utc = pressed_at.astimezone(UTC)
    return f"{utc:%Y%m%dT%H%M%S}.{utc.microsecond // 1000:03d}Z-{delay_ms}ms"


def _press_epoch(file_stem: str) -> float:
    stamp = file_stem.split("-", 1)[0]
    return datetime.strptime(stamp, _STAMP_FORMAT).replace(tzinfo=UTC).timestamp()


def make_record(
    *,
    prism_version: str,
    model_sha256: str,
    pressed_at: datetime,
    planned_delay_ms: int,
    actual_delay_ms: float,
    attempt: int,
    held_start: bool,
    since_start_ms: float | None,
    monitors: Sequence[Monitor],
    image_size: tuple[int, int],
    known: Sequence[str],
    finder: str | None,
    tab_found: bool,
    rows: Iterable["RowRead"],
    teams: Mapping[str, str],
    players: Iterable["PlayerRead"],
    unread: int,
    error: str | None,
    timing_ms: Mapping[str, float],
) -> dict[str, object]:
    """The JSON record of one screenshot"""
    utc = pressed_at.astimezone(UTC)
    return {
        "schema": SCHEMA,
        "prism_version": prism_version,
        "model_sha256": model_sha256,
        "pressed_at": f"{utc:%Y-%m-%dT%H:%M:%S}.{utc.microsecond // 1000:03d}Z",
        "planned_delay_ms": planned_delay_ms,
        "actual_delay_ms": round(actual_delay_ms, 1),
        "attempt": attempt,
        "held_start": held_start,
        "since_start_ms": (
            round(since_start_ms, 1) if since_start_ms is not None else None
        ),
        "monitors": [
            {"left": m.left, "top": m.top, "width": m.width, "height": m.height}
            for m in monitors
        ],
        "image_size": list(image_size),
        "known": list(known),
        "finder": finder,
        "tab_found": tab_found,
        "rows": [{"y": r.y, "col": r.col, "text": r.text} for r in rows],
        "teams": dict(teams),
        "players": [
            {"name": p.name, "team": p.team, "snapped": p.snapped} for p in players
        ],
        "unread": unread,
        "error": error,
        "timing_ms": {k: round(v, 1) for k, v in timing_ms.items()},
    }


@dataclass(frozen=True, slots=True)
class StoredFile:
    name: str
    size: int
    mtime: float


def files_to_delete(
    files: Iterable[StoredFile],
    *,
    now: float,
    max_age_s: float,
    max_bytes: int,
    max_pairs: int,
    orphan_age_s: float,
) -> list[str]:
    """
    Names to delete: files left from a crash, then the oldest pairs until
    all limits hold. JSON first in a pair, so a stop mid-delete leaves an
    orphan PNG, not a pair with no image. Other files are never touched.
    """
    pairs: dict[str, list[StoredFile]] = {}
    orphans: list[StoredFile] = []
    total = 0
    for f in files:
        m = _NAME_RE.match(f.name)
        if m is None:
            continue
        total += f.size
        if m.group(3):
            orphans.append(f)
        else:
            pairs.setdefault(m.group(1), []).append(f)

    complete = {}
    for s, group in pairs.items():
        if any(f.name.endswith(".json") for f in group):
            complete[s] = group
        else:
            orphans.extend(group)

    out = []
    for f in sorted(orphans, key=lambda f: f.name):
        if now - f.mtime > orphan_age_s:
            out.append(f.name)
            total -= f.size

    count = len(complete)
    for s in sorted(complete):
        if (
            now - _press_epoch(s) <= max_age_s
            and total <= max_bytes
            and count <= max_pairs
        ):
            break
        for f in sorted(complete[s], key=lambda f: not f.name.endswith(".json")):
            out.append(f.name)
            total -= f.size
        count -= 1
    return out


@dataclass(frozen=True, slots=True)
class Capture:
    stem: str
    image: "Screenshot"
    record: Mapping[str, object]


class CaptureStore:
    def __init__(
        self,
        directory: Path,
        *,
        max_age_s: float = MAX_AGE_SECONDS,
        max_bytes: int = MAX_BYTES,
        max_pairs: int = MAX_PAIRS,
        min_free_bytes: int = MIN_FREE_BYTES,
        prune_every: int = PRUNE_EVERY,
        queue_size: int = QUEUE_SIZE,
    ) -> None:
        self.directory = directory
        self.max_age_s = max_age_s
        self.max_bytes = max_bytes
        self.max_pairs = max_pairs
        self.min_free_bytes = min_free_bytes
        self.prune_every = prune_every
        self._queue: queue.Queue[Capture] = queue.Queue(maxsize=queue_size)

    def start(self) -> None:
        threading.Thread(target=self._run, name="TabcapStore", daemon=True).start()

    def submit(self, capture: Capture) -> bool:
        """Queue a capture to write. Never blocks: drops it if the queue is full"""
        try:
            self._queue.put_nowait(capture)
        except queue.Full:
            logger.warning(f"Tabcap store: queue full, dropped {capture.stem}")
            return False
        return True

    def join(self) -> None:
        """Wait until all submitted captures are handled"""
        self._queue.join()

    def _run(self) -> None:
        self._safe_prune()
        writes = 0
        while True:
            capture = self._queue.get()
            try:
                self.write(capture)
                writes += 1
                if writes % self.prune_every == 0:
                    self._safe_prune()
            except Exception:
                logger.exception(f"Tabcap store: failed to write {capture.stem}")
            finally:
                self._queue.task_done()

    def _safe_prune(self) -> None:
        try:
            self.prune()
        except Exception:
            logger.exception("Tabcap store: failed to prune")

    def write(self, capture: Capture) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        free = shutil.disk_usage(self.directory).free
        if free < self.min_free_bytes:
            logger.warning(f"Tabcap store: {free} bytes free, skipped {capture.stem}")
            return

        png = self.directory / f"{capture.stem}.png"
        png_tmp = png.with_name(f"{png.name}.tmp")
        capture.image.save(png_tmp, format="PNG", compress_level=1)
        os.replace(png_tmp, png)

        record = self.directory / f"{capture.stem}.json"
        record_tmp = record.with_name(f"{record.name}.tmp")
        record_tmp.write_text(json.dumps(capture.record, indent=2), encoding="utf-8")
        os.replace(record_tmp, record)

    def prune(self) -> None:
        try:
            with os.scandir(self.directory) as it:
                entries = list(it)
        except FileNotFoundError:
            return
        files = []
        for e in entries:
            try:
                if not e.is_file():
                    continue
                st = e.stat()
            except OSError:
                # Deleted since the scan
                continue
            files.append(StoredFile(e.name, st.st_size, st.st_mtime))
        names = files_to_delete(
            files,
            now=time.time(),
            max_age_s=self.max_age_s,
            max_bytes=self.max_bytes,
            max_pairs=self.max_pairs,
            orphan_age_s=ORPHAN_AGE_SECONDS,
        )
        deleted = 0
        for name in names:
            # One locked file (e.g. open in a viewer) must not stop the rest
            try:
                (self.directory / name).unlink(missing_ok=True)
            except OSError as e:
                logger.warning(f"Tabcap store: failed to delete {name}: {e}")
                continue
            deleted += 1
        if deleted:
            logger.info(f"Tabcap store: deleted {deleted} files")
