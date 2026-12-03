"""Snap read names to the known names (one-to-one).

Own Levenshtein (no rapidfuzz) and own Hungarian (no scipy): the inputs are
small, so plain Python is fast enough, and it keeps the native deps of the
build small.
"""

import math
from collections.abc import Sequence

import numpy as np

from prism.overlay.tabcap.reader.front import clean
from prism.overlay.tabcap.reader.front.guiscale import Array

MAX_COST = 0.34
MARGIN = 0.08
CASE_PENALTY = 0.04


def levenshtein(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def normalized(a: str, b: str) -> float:
    """Levenshtein / longer length, 0 for two empty strings (as rapidfuzz)"""
    n = max(len(a), len(b))
    return levenshtein(a, b) / n if n else 0.0


def cost(text: str, name: str) -> float:
    t = clean(text)
    return min(normalized(t, name), normalized(t.lower(), name.lower()) + CASE_PENALTY)


def _hungarian(c: list[list[float]]) -> list[tuple[int, int]]:
    """Min-cost (row, col) pairs that match every row (rows <= cols).
    Shortest augmenting paths with potentials: O(rows^2 cols)."""
    n, m = len(c), len(c[0])
    u = [0.0] * (n + 1)
    v = [0.0] * (m + 1)
    # 1-based: row matched to col j, 0 for none. Col 0 is the path root.
    p = [0] * (m + 1)
    way = [0] * (m + 1)
    for i in range(1, n + 1):
        p[0] = i
        j0 = 0
        minv = [math.inf] * (m + 1)
        used = [False] * (m + 1)
        while p[j0]:
            used[j0] = True
            i0, delta, j1 = p[j0], math.inf, 0
            for j in range(1, m + 1):
                if not used[j]:
                    cur = c[i0 - 1][j - 1] - u[i0] - v[j]
                    if cur < minv[j]:
                        minv[j], way[j] = cur, j0
                    if minv[j] < delta:
                        delta, j1 = minv[j], j
            for j in range(m + 1):
                if used[j]:
                    u[p[j]] += delta
                    v[j] -= delta
                else:
                    minv[j] -= delta
            j0 = j1
        while j0:
            j1 = way[j0]
            p[j0] = p[j1]
            j0 = j1
    return sorted((p[j] - 1, j - 1) for j in range(1, m + 1) if p[j])


def linear_sum_assignment(c: Array) -> list[tuple[int, int]]:
    """Min-cost one-to-one (row, col) pairs, sorted by row, as scipy's"""
    if c.shape[0] <= c.shape[1]:
        return _hungarian(c.tolist())
    return sorted((i, j) for j, i in _hungarian(c.T.tolist()))


def assign(c: Array, max_cost: float, margin: float) -> list[tuple[int, int]]:
    """Hungarian reads x names; keep pairs under max_cost with a clear margin
    over the next-best name for that read and next-best read for that name"""
    out = []
    for i, j in linear_sum_assignment(c):
        v = c[i, j]
        if v > max_cost:
            continue
        row_alt = np.delete(c[i], j).min() if c.shape[1] > 1 else np.inf
        col_alt = np.delete(c[:, j], i).min() if c.shape[0] > 1 else np.inf
        if min(row_alt, col_alt) - v < margin:
            continue
        out.append((int(i), int(j)))
    return out


def snap(names: Sequence[str], known: Sequence[str]) -> list[tuple[int, int]]:
    """(index in names, index in known) for each read name that snaps"""
    if not names or not known:
        return []
    c = np.array([[cost(n, k) for k in known] for n in names])
    return assign(c, MAX_COST, MARGIN)
