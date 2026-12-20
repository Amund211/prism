"""Unit tests of the tab-list reader after the front step: decode, model,
policy B4, snap, U6 union. test_samples.py scores the whole reader on the
fixtures."""

import hashlib
import importlib.util
import json
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from prism.overlay.tabcap.reader import model, read
from prism.overlay.tabcap.reader.decode import (
    CHARS_K,
    KIND_TOKEN,
    TEAM_TOKEN,
    decode,
    posterior,
)
from prism.overlay.tabcap.reader.front.ping import head_x
from prism.overlay.tabcap.reader.policy import (
    RowRead,
    candidates,
    has_health,
    policy_b4,
    split_row,
)
from prism.overlay.tabcap.reader.snap import (
    assign,
    cost,
    levenshtein,
    normalized,
    snap,
)


def one_hot(text: str, blank_at: tuple[int, ...] = ()) -> np.ndarray:
    """C x T logits whose best path is text, with blanks at the given steps"""
    ids = [CHARS_K.index(c) + 1 for c in text]
    for t in blank_at:
        ids.insert(t, 0)
    lg = np.zeros((len(CHARS_K) + 1, len(ids)), np.float32)
    lg[ids, np.arange(len(ids))] = PEAK
    return lg


PEAK = 20.0  # peaky, as the model: other chars fall under the beam prune


def test_charset() -> None:
    assert len(CHARS_K) == 77
    assert CHARS_K.endswith(" ①②③④⑤⑥⑦⑧⑨⑩")
    assert list(TEAM_TOKEN.values()) == [
        "red",
        "blue",
        "green",
        "yellow",
        "aqua",
        "white",
        "pink",
        "gray",
    ]


@pytest.mark.parametrize(
    "text, blank_at, expected",
    (
        ("", (), ""),
        ("AAb", (), "Ab"),  # repeats merge
        ("AAb", (1,), "AAb"),  # a blank splits a repeat
        ("①ab 3", (0, 0, 6), "①ab 3"),
        ("⑩x", (), "⑩x"),
    ),
)
def test_decode(text: str, blank_at: tuple[int, ...], expected: str) -> None:
    assert decode(one_hot(text, blank_at)) == expected


def unsure(text: str, step: int, other: str) -> np.ndarray:
    """one_hot(text), but at one step the model is split between two chars"""
    lg = one_hot(text)
    lg[CHARS_K.index(other) + 1, step] = PEAK
    return lg


def test_posterior() -> None:
    assert posterior(one_hot("① Player1 20")) > 0.99
    # Two reads of the same probability
    assert posterior(unsure("① Player1 20", 3, "z")) == pytest.approx(0.5, abs=0.01)
    assert posterior(one_hot("")) > 0.99
    # Flat logits: every read is as likely, paths merge and chars repeat
    assert 0 < posterior(np.zeros((len(CHARS_K) + 1, 3), np.float32)) < 0.2


def test_sidecar() -> None:
    side = json.loads(model.SIDECAR.read_text(encoding="utf-8"))
    assert hashlib.sha256(model.MODEL.read_bytes()).hexdigest() == side["sha256"]
    assert model.sha256() == side["sha256"]
    assert side["model"] == model.MODEL.name
    assert side["charset"] == CHARS_K
    assert side["tokens"] == {"team": TEAM_TOKEN, "kind": KIND_TOKEN}
    assert side["crop"]["height"] == 20


# find_spec, not importorskip: the import must come after model.session() sets
# ORT_DISABLE_TELEMETRY
@pytest.mark.skipif(
    importlib.util.find_spec("onnxruntime") is None,
    reason="onnxruntime is not installed on macOS",
)
def test_model() -> None:
    assert model.session() is model.session()  # loaded once
    crop = np.full((20, 40, 3), 255, np.uint8)
    lg = model.logits(crop)
    assert lg.shape == (len(CHARS_K) + 1, 20)  # T = W / 2


@pytest.mark.parametrize(
    "text, expected",
    (
        ("① Player1 20", ("red", "Player1")),
        ("  ⑧ [MVP+] Player1 3 ", ("gray", "Player1")),
        ("⑨ Player1 20", (None, "Player1")),  # kind token: no team
        ("Player1 ② 20", (None, "Player1")),  # token not first: dropped
        ("① 20", ("red", "20")),  # one word: not health
        ("① Player 1", ("red", "Player")),
        ("", (None, "")),
    ),
)
def test_split_row(text: str, expected: tuple[str | None, str]) -> None:
    assert split_row(text) == expected


@pytest.mark.parametrize(
    "text, expected",
    (
        ("① Player1 20", True),
        ("① Player1 40", True),
        ("① Player1 41", False),
        ("① Player1", False),
        ("20", False),
        # str.isdigit is true for the token, and int() raises on it
        ("① Player1 ①", False),
    ),
)
def test_has_health(text: str, expected: bool) -> None:
    assert has_health(text) == expected


def test_policy_b4() -> None:
    rows = [
        RowRead("abcdefgh1", 0, 10),  # NPC: no token, above the team rows
        RowRead("⑩ Spec_1", 0, 20),  # kind token, no NPC name: kept, no team
        RowRead("① Player1 20", 0, 30),
        RowRead("① [VIP] Player2 18", 0, 40),
        RowRead("② Player3 7", 0, 50),
        RowRead("③ Player1 12", 0, 60),  # dup: the first read wins
        RowRead("④ ab 20", 0, 70),  # invalid name
        RowRead("Player4 ⑤", 0, 80),  # token not first: no team
        RowRead("zyxwvuts1", 1, 5),  # NPC name in a column with no team row
    ]
    assert policy_b4(rows) == [
        ("Spec_1", None),
        ("Player1", "red"),
        ("Player2", "red"),
        ("Player3", "blue"),
        ("Player4", None),
        ("zyxwvuts1", None),
    ]


def test_candidates() -> None:
    rows = [
        RowRead("abcdefgh1", 0, 10),  # NPC: dropped
        RowRead("① Player1 20", 0, 30),
        RowRead("① ab 20", 0, 40),  # invalid name: kept
        RowRead("② Player2 7", 0, 50),
        RowRead("③ Player1 12", 0, 60),  # dup: kept
    ]
    assert candidates(rows) == [
        (1, "red", "Player1"),
        (2, "red", "ab"),
        (3, "blue", "Player2"),
        (4, "green", "Player1"),
    ]
    assert candidates(rows[:3]) == []  # gate: 1 good team row


def test_policy_b4_gate() -> None:
    rows = [
        RowRead("① Player1 20", 0, 30),
        RowRead("① Player2 20", 0, 40),
        RowRead("② Player3", 0, 50),  # no health: not a gate row
        RowRead("② ab 20", 0, 60),  # invalid name: not a gate row
    ]
    assert policy_b4(rows) == []
    assert policy_b4([]) == []


@pytest.mark.parametrize(
    "a, b, expected",
    (
        ("", "", 0),
        ("abc", "", 3),
        ("", "abc", 3),
        ("kitten", "sitting", 3),
        ("Player1", "Player1", 0),
        ("Player1", "player1", 1),
        ("ab", "ba", 2),
    ),
)
def test_levenshtein(a: str, b: str, expected: int) -> None:
    assert levenshtein(a, b) == expected
    assert levenshtein(b, a) == expected


def test_normalized_and_cost() -> None:
    assert normalized("", "") == 0.0
    assert normalized("abcd", "abce") == 0.25
    assert cost("Player1", "Player1") == 0.0
    assert cost("[MVP] Play er1", "Player1") == 0.0
    # Case only: lower-case distance + 0.04 beats 2/7
    assert cost("PLayer1", "player1") == pytest.approx(0.04)
    assert cost("abc", "xyz") == 1.0


def test_assign() -> None:
    c = np.array([[0.0, 0.5], [0.5, 0.1]])
    assert assign(c, 0.34, 0.08) == [(0, 0), (1, 1)]
    # Over max cost
    assert assign(np.array([[0.4]]), 0.34, 0.08) == []
    # No margin to the next-best name of the read
    assert assign(np.array([[0.1, 0.15]]), 0.34, 0.08) == []
    # No margin to the next-best read of the name
    assert assign(np.array([[0.1], [0.15]]), 0.34, 0.08) == []


def test_snap() -> None:
    names = ["Alpha_1", "Brav_22", "zzzzzz"]
    known = ["Bravo_22", "Alpha_1", "Charlie"]
    assert snap(names, known) == [(0, 1), (1, 0)]
    assert snap(names, []) == []
    assert snap([], known) == []


def fake_front(
    monkeypatch: pytest.MonkeyPatch,
    texts: list[str | np.ndarray],
    tab: bool = True,
) -> None:
    """Rows whose model logits read the texts (or are the given logits)"""
    rows = [
        SimpleNamespace(y=4 + 12 * i, x0=2, x1=30, col=0) for i in range(len(texts))
    ]
    regions = [SimpleNamespace(prow=SimpleNamespace(row=r)) for r in rows]
    tab_ = SimpleNamespace(k=1) if tab else None
    monkeypatch.setattr(read, "front", lambda rgb: ("grid", tab_, []))
    monkeypatch.setattr(read, "regions_of", lambda rgb, prows, k: regions)
    monkeypatch.setattr(read, "norm_crop", lambda rgb, y, x0, x1, k: y)
    lg = {
        r.y: t if isinstance(t, np.ndarray) else one_hot(t) for r, t in zip(rows, texts)
    }
    monkeypatch.setattr(model, "logits", lambda crop: lg[crop])


def test_read_tab(monkeypatch: pytest.MonkeyPatch) -> None:
    rgb = np.zeros((48, 40, 3), np.uint8)
    fake_front(monkeypatch, ["① Player1 20", "② Player2 20", "② Player3 9"])
    assert read.read_tab(rgb) == [
        ("Player1", "red"),
        ("Player2", "blue"),
        ("Player3", "blue"),
    ]


def test_read_tab_no_tab(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_front(monkeypatch, [], tab=False)
    assert read.read_tab(np.zeros((48, 40, 3), np.uint8)) == []


def test_read_teams(monkeypatch: pytest.MonkeyPatch) -> None:
    image = Image.new("RGB", (40, 48))
    fake_front(
        monkeypatch,
        [
            "① Alpha_1 20",
            "② Bravo_23 20",
            "② Charli 9",  # snaps to Charlie
            "③ Delta_4 20",  # not known, sure read: added
            unsure("④ Echo_56 20", 3, "z"),  # not known, unsure: dropped
            "④ ab 20",  # not known, invalid name: dropped
            "⑨ Fox_678 20",  # no team: dropped
        ],
    )
    # (one_hot texts have no repeated chars: CTC merges them)
    assert read.read_teams(image, ["Charlie", "Alpha_1", "Alpha_1"]) == {
        "Alpha_1": "red",
        "Charlie": "blue",
        "Bravo_23": "blue",
        "Delta_4": "green",
    }


def test_read_teams_no_known(monkeypatch: pytest.MonkeyPatch) -> None:
    image = Image.new("RGB", (40, 48))
    fake_front(monkeypatch, ["① Alpha_1 20", "② Bravo_23 20", "② Charli 9"])
    assert read.read_teams(image, []) == {
        "Alpha_1": "red",
        "Bravo_23": "blue",
        "Charli": "blue",
    }


def test_read_teams_snap_first(monkeypatch: pytest.MonkeyPatch) -> None:
    """A known name takes its read, so the raw read is not added again"""
    image = Image.new("RGB", (40, 48))
    fake_front(monkeypatch, ["① Alpha_1 20", "② Bravo_23 20", "② Charli 9"])
    assert read.read_teams(image, ["Charlie"]) == {
        "Charlie": "blue",
        "Alpha_1": "red",
        "Bravo_23": "blue",
    }


def test_read_teams_timed(monkeypatch: pytest.MonkeyPatch) -> None:
    image = Image.new("RGB", (40, 48))
    fake_front(monkeypatch, ["① Alpha_1 20", "② Bravo_23 20", "② Charli 9"])
    result = read.read_teams_timed(image, ["Charlie"])
    assert result.teams == read.read_teams(image, ["Charlie"])
    assert result.finder == "grid"
    assert result.tab_found
    assert result.rows == [
        RowRead("① Alpha_1 20", 0, 4),
        RowRead("② Bravo_23 20", 0, 16),
        RowRead("② Charli 9", 0, 28),
    ]
    assert set(result.timing_ms) == {
        "convert",
        "front",
        "regions",
        "model",
        "policy_snap",
    }
    assert all(t >= 0 for t in result.timing_ms.values())


def test_read_teams_timed_no_tab(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_front(monkeypatch, [], tab=False)
    result = read.read_teams_timed(Image.new("RGB", (40, 48)), ["Charlie"])
    assert result.teams == {}
    assert not result.tab_found
    assert result.rows == []
    assert result.players == []
    assert result.unread == 0


def test_read_teams_timed_players(monkeypatch: pytest.MonkeyPatch) -> None:
    image = Image.new("RGB", (40, 48))
    fake_front(
        monkeypatch,
        [
            "⑨ Golf_7 20",  # no team, snaps to Golf_78
            "① Alpha_1 20",
            "② Charli 9",  # snaps to Charlie
            "③ Delta_4 20",  # not known, sure read
            unsure("④ Echo_56 20", 3, "z"),  # not known, unsure: unread
            "④ ab 20",  # invalid name: unread
            "⑩ Fox_678",  # no team, not known, sure read
            unsure("⑩ Hotel_9", 3, "z"),  # no team, unsure: unread
        ],
    )
    result = read.read_teams_timed(image, ["Charlie", "Alpha_1", "Golf_78"])
    assert result.players == [
        read.PlayerRead("Golf_78", None, snapped=True),
        read.PlayerRead("Alpha_1", "red", snapped=True),
        read.PlayerRead("Charlie", "blue", snapped=True),
        read.PlayerRead("Delta_4", "green", snapped=False),
        read.PlayerRead("Fox_678", None, snapped=False),
    ]
    assert result.unread == 3
    assert result.teams == {"Alpha_1": "red", "Charlie": "blue", "Delta_4": "green"}


def test_read_teams_timed_no_team_snap_after_teams(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A team row snaps first: a no-team row does not take its known name"""
    image = Image.new("RGB", (40, 48))
    fake_front(
        monkeypatch,
        ["⑨ Alpha_1", "① Alpha_1 20", "② Bravo_23 20", "② Charli 9"],
    )
    result = read.read_teams_timed(image, ["Alpha_1"])
    assert result.players == [
        read.PlayerRead("Alpha_1", "red", snapped=True),
        read.PlayerRead("Bravo_23", "blue", snapped=False),
        read.PlayerRead("Charli", "blue", snapped=False),
    ]
    # The no-team row reads a name that is already taken
    assert result.unread == 1


def test_read_teams_timed_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_front(monkeypatch, ["① Alpha_1 20", "② Bravo_23"])
    result = read.read_teams_timed(Image.new("RGB", (40, 48)), ["Alpha_1"])
    assert result.tab_found
    assert result.players == []
    assert result.unread == 0


def test_read_teams_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    image = Image.new("RGB", (40, 48))
    fake_front(monkeypatch, ["① Alpha_1 20", "② Bravo_23"])
    assert read.read_teams(image, ["Alpha_1"]) == {}


def test_read_tab_real_front() -> None:
    # A black image has no tab list
    assert read.read_tab(np.zeros((120, 200, 3), np.uint8)) == []


@pytest.mark.parametrize("px0", (0, 1))
def test_head_x_at_left_edge(px0: int) -> None:
    # A false ping match at the left edge has no room for heads
    assert head_x(np.zeros((40, 200, 3), np.uint8), [0], 2, px0) is None
