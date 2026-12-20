"""The reader: front step -> row crops -> model -> policy.

read_tab: the whole list, policy B4 (no known names).
read_teams: U6 union: snap the rows to the known names, then add the read of
each row that did not snap when the model is sure of it.
"""

import time
from collections.abc import Iterable
from dataclasses import dataclass

import numpy as np

from prism.overlay.tabcap.reader import model
from prism.overlay.tabcap.reader.decode import decode, posterior
from prism.overlay.tabcap.reader.front import front, norm_crop, regions_of, valid
from prism.overlay.tabcap.reader.front.guiscale import Array
from prism.overlay.tabcap.reader.policy import RowRead, candidates, policy_b4
from prism.overlay.tabcap.reader.snap import snap
from prism.overlay.tabcap.screenshot import Screenshot, Team

# Min sequence posterior of a row read that did not snap. Train (out-of-fold
# reads): 0 wrong teams, and fewer misread names than 0 (next.md step 3)
TAU = 0.7


@dataclass(frozen=True, slots=True)
class _Rows:
    finder: str
    tab_found: bool
    rows: list[RowRead]
    logits: list[Array]
    front_ms: float
    regions_ms: float  # name regions of the rows
    model_ms: float  # row crops + model runs
    decode_ms: float


def _ms(start: float) -> float:
    return (time.perf_counter() - start) * 1000


def _rows(rgb: Array) -> _Rows:
    """Row reads and their model logits"""
    start = time.perf_counter()
    finder, tab, prows = front(rgb)
    front_ms = _ms(start)
    if tab is None:
        return _Rows(finder, False, [], [], front_ms, 0.0, 0.0, 0.0)
    k = tab.k
    start = time.perf_counter()
    regions = regions_of(rgb, prows, k)
    regions_ms = _ms(start)
    rows, logits = [], []
    model_ms = decode_ms = 0.0
    for r in regions:
        row = r.prow.row
        start = time.perf_counter()
        lg = model.logits(norm_crop(rgb, row.y, row.x0, row.x1, k))
        model_ms += _ms(start)
        start = time.perf_counter()
        rows.append(RowRead(decode(lg), row.col, row.y))
        decode_ms += _ms(start)
        logits.append(lg)
    return _Rows(finder, True, rows, logits, front_ms, regions_ms, model_ms, decode_ms)


def read_tab(rgb: Array) -> list[tuple[str, Team | None]]:
    """(name, team | None) per player in the tab list; no known names"""
    return policy_b4(_rows(rgb).rows)


@dataclass(frozen=True, slots=True)
class PlayerRead:
    name: str
    team: Team | None  # None: respawning, spectator or no token
    snapped: bool  # True: a known name; False: a new name read from the row


@dataclass(frozen=True, slots=True)
class ReadResult:
    teams: dict[str, Team]
    # In row order. NPC rows above the team rows are not players
    players: list[PlayerRead]
    unread: int  # player rows that gave no name
    finder: str  # front step finder that gave the rows
    tab_found: bool
    rows: list[RowRead]  # raw model reads
    timing_ms: dict[str, float]


def read_teams(image: Screenshot, known: Iterable[str]) -> dict[str, Team]:
    """{name: team}: the known names that snap, plus names that are not
    known (the caller decides what to do with those)"""
    return read_teams_timed(image, known).teams


def read_teams_timed(image: Screenshot, known: Iterable[str]) -> ReadResult:
    """read_teams, with the players (also the rows with no team), the raw
    rows and the time of each step"""
    start = time.perf_counter()
    rgb = np.asarray(image.convert("RGB"))
    convert_ms = _ms(start)
    r = _rows(rgb)
    start = time.perf_counter()
    players, unread = _players(r.rows, r.logits, known)
    return ReadResult(
        teams={p.name: p.team for p in players if p.team},
        players=players,
        unread=unread,
        finder=r.finder,
        tab_found=r.tab_found,
        rows=r.rows,
        timing_ms={
            "convert": convert_ms,
            "front": r.front_ms,
            "regions": r.regions_ms,
            "model": r.model_ms,
            "policy_snap": r.decode_ms + _ms(start),
        },
    )


def _players(
    rows: list[RowRead], logits: list[Array], known: Iterable[str]
) -> tuple[list[PlayerRead], int]:
    """U6 union on the team rows, then on the rows with no team. Team rows go
    first so that the no-team rows do not change the teams."""
    cands = candidates(rows)
    names = sorted(set(known))
    by_row: dict[int, PlayerRead] = {}
    taken: set[str] = set()
    for group in ([c for c in cands if c[1]], [c for c in cands if not c[1]]):
        free = [n for n in names if n not in taken]
        for a, j in snap([n for _, _, n in group], free):
            i, t, _ = group[a]
            by_row[i] = PlayerRead(free[j], t, snapped=True)
            taken.add(free[j])
        for i, t, n in group:
            if i in by_row or n in taken or not valid(n):
                continue
            if posterior(logits[i]) >= TAU:
                by_row[i] = PlayerRead(n, t, snapped=False)
                taken.add(n)
    players = [by_row[i] for i, _, _ in cands if i in by_row]
    return players, len(cands) - len(players)
