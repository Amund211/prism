from dataclasses import replace

import pytest

from prism.overlay.state import OverlayState
from prism.overlay.tabcap.policy import (
    CAPTURE_DELAYS_MS,
    HELD_START_DELAYS_MS,
    MAX_TAB_READS,
    MAX_TRIES,
    NO_TAB_BUDGET,
    NO_TAB_HINT_STREAK,
    NO_TAB_REFILL_SECONDS,
    RunRecord,
    after_read,
    known_names,
    should_run,
)
from prism.overlay.tabcap.screenshot import Team

GAME = 100.0
NOW = 1000.0
LOBBY = frozenset(("Alice", "Bob"))


def test_capture_delays_ms() -> None:
    # One capture once the list shows, and one retry
    assert CAPTURE_DELAYS_MS == (150, 300)
    # After the game start, for Tab held across it. The list has teams
    # 0.2-0.3 s after the start line shows in chat.
    assert HELD_START_DELAYS_MS == (500, 1500)


def test_limits() -> None:
    assert MAX_TAB_READS == 4
    assert MAX_TRIES == 2
    assert NO_TAB_BUDGET == 3
    assert NO_TAB_REFILL_SECONDS == 20
    assert NO_TAB_HINT_STREAK == 5


def test_known_names() -> None:
    state = OverlayState(
        party_members=frozenset(("p",)),
        lobby_players=frozenset(("b", "a")),
        alive_players=frozenset(("a", "c")),
        own_username="me",
    )
    assert known_names(state) == ["a", "b", "c", "me", "p"]
    assert known_names(OverlayState()) == []


def test_known_names_leaves_out_tab_only_names() -> None:
    # A misread name would otherwise snap the real row to it for the game
    state = OverlayState(
        lobby_players=frozenset(("a", "b")),
        alive_players=frozenset(("a", "b")),
        tab_only=frozenset(("b",)),
    )
    assert known_names(state) == ["a"]


def state(
    lobby: frozenset[str] = LOBBY,
    teams: dict[str, Team] | None = None,
    game_start: float | None = GAME,
) -> OverlayState:
    return OverlayState(
        lobby_players=lobby,
        alive_players=lobby,
        last_game_start=game_start,
        teams=frozenset((teams or {}).items()),
    )


ALL_TEAMS: dict[str, Team] = {"Alice": "red", "Bob": "blue"}


@pytest.mark.parametrize(
    "record, overlay_state, now, result",
    (
        # Never outside a game: add_teams drops those reads
        (RunRecord(None), state(game_start=None), NOW, False),
        (RunRecord(GAME), state(game_start=None), NOW, False),
        # Need: no read with a tab list yet
        (RunRecord(GAME), state(teams=ALL_TEAMS), NOW, True),
        # Need: one read gave all teams
        (RunRecord(GAME, tab_reads=1), state(teams=ALL_TEAMS), NOW, False),
        # Need: teams match the lobby with no case
        (
            RunRecord(GAME, tab_reads=1),
            state(teams={"alice": "red", "BOB": "blue"}),
            NOW,
            False,
        ),
        # Need: a lobby name has no team, and fewer than MAX_TRIES tries
        (RunRecord(GAME, tab_reads=1), state(teams={"Alice": "red"}), NOW, True),
        (
            RunRecord(GAME, tab_reads=1, tries=frozenset({("bob", 1)})),
            state(teams={"Alice": "red"}),
            NOW,
            True,
        ),
        # Need: a lobby name has no team, but MAX_TRIES tries
        (
            RunRecord(GAME, tab_reads=2, tries=frozenset({("bob", 2)})),
            state(teams={"Alice": "red"}),
            NOW,
            False,
        ),
        # Need: a lobby name read with no team (respawning, spectator) is read.
        # A retry does not give its team.
        (
            RunRecord(GAME, tab_reads=1, last_names=frozenset({"alice", "bob"})),
            state(teams={"Alice": "red"}),
            NOW,
            False,
        ),
        # Need: teams of names that are not in the lobby do not count
        (
            RunRecord(GAME, tab_reads=1),
            state(teams={"Alice": "red", "Carol": "blue"}),
            NOW,
            True,
        ),
        # Need: no lobby (no /who), one read with a tab list is enough
        (RunRecord(GAME, tab_reads=1), state(lobby=frozenset()), NOW, False),
        # Cost: MAX_TAB_READS good reads per game
        (RunRecord(GAME, tab_reads=MAX_TAB_READS - 1), state(), NOW, True),
        (RunRecord(GAME, tab_reads=MAX_TAB_READS), state(), NOW, False),
        # Cost: no bad-read token left, and the refill takes
        # NO_TAB_REFILL_SECONDS
        (RunRecord(GAME, tokens=0.0, tokens_at=NOW), state(), NOW, False),
        (RunRecord(GAME, tokens=0.0, tokens_at=NOW), state(), NOW + 19, False),
        (RunRecord(GAME, tokens=0.0, tokens_at=NOW), state(), NOW + 20, True),
        (RunRecord(GAME, tokens=0.5, tokens_at=NOW), state(), NOW + 10, True),
        # The read thread checks at the press time, which can be before the
        # last after_read: no negative refill
        (RunRecord(GAME, tokens=1.0, tokens_at=NOW), state(), NOW - 1, True),
        # Cost: a long no-tab streak does not stop tabcap
        (RunRecord(GAME, no_tab_streak=10), state(), NOW, True),
        # A record of another game counts as a new record
        (RunRecord(GAME - 1, tab_reads=MAX_TAB_READS), state(), NOW, True),
        (RunRecord(GAME - 1, tokens=0.0, tokens_at=NOW), state(), NOW, True),
        (RunRecord(None, tab_reads=1), state(teams=ALL_TEAMS), NOW, True),
        # Need: the last read had rows with no name
        (RunRecord(GAME, tab_reads=1, unread=1), state(teams=ALL_TEAMS), NOW, True),
        # Need: a new name of the last read is not confirmed
        (
            RunRecord(GAME, tab_reads=1, unconfirmed=frozenset({"carol"})),
            state(teams=ALL_TEAMS),
            NOW,
            True,
        ),
        # Need: a new name that is now known (late /who) is confirmed
        (
            RunRecord(GAME, tab_reads=1, unconfirmed=frozenset({"alice"})),
            state(teams=ALL_TEAMS),
            NOW,
            False,
        ),
        # Cost: the budget stops reads that are not confirmed
        (
            RunRecord(GAME, tab_reads=MAX_TAB_READS, unread=1),
            state(teams=ALL_TEAMS),
            NOW,
            False,
        ),
    ),
)
def test_should_run(
    record: RunRecord, overlay_state: OverlayState, now: float, result: bool
) -> None:
    assert should_run(record, overlay_state, now) is result


@pytest.mark.parametrize(
    "record, game_start, tab_found, known, players, unread, result",
    (
        # No tab list: use a token, count the streak. The last read stays.
        (
            RunRecord(
                GAME,
                tab_reads=1,
                no_tab_streak=1,
                tries=frozenset({("bob", 1)}),
                last_names=frozenset({"alice", "carol"}),
                unconfirmed=frozenset({"carol"}),
                unread=1,
            ),
            GAME,
            False,
            ["Alice", "Bob"],
            [],
            0,
            RunRecord(
                GAME,
                tab_reads=1,
                no_tab_streak=2,
                tries=frozenset({("bob", 1)}),
                tokens=NO_TAB_BUDGET - 1,
                tokens_at=NOW,
                last_names=frozenset({"alice", "carol"}),
                unconfirmed=frozenset({"carol"}),
                unread=1,
            ),
        ),
        # No tab list: the refill counts before the token is used
        (
            RunRecord(GAME, tokens=0.0, tokens_at=NOW - 30),
            GAME,
            False,
            [],
            [],
            0,
            RunRecord(GAME, no_tab_streak=1, tokens=0.5, tokens_at=NOW),
        ),
        # Tab list: count the read, reset the streak, try each name not read.
        # The tokens do not change.
        (
            RunRecord(
                GAME,
                no_tab_streak=2,
                tries=frozenset({("bob", 1)}),
                tokens=1.0,
                tokens_at=NOW - 5,
            ),
            GAME,
            True,
            ["Alice", "Bob", "Carol"],
            [("alice", True)],
            0,
            RunRecord(
                GAME,
                tab_reads=1,
                tries=frozenset({("bob", 2), ("carol", 1)}),
                tokens=1.0,
                tokens_at=NOW - 5,
                last_names=frozenset({"alice"}),
            ),
        ),
        # Tab list: the first new names are not confirmed. Keep the unread rows.
        (
            RunRecord(GAME),
            GAME,
            True,
            ["Alice"],
            [("Alice", True), ("Carol", False)],
            2,
            RunRecord(
                GAME,
                tab_reads=1,
                last_names=frozenset({"alice", "carol"}),
                unconfirmed=frozenset({"carol"}),
                unread=2,
            ),
        ),
        # Tab list: new names in the read before are confirmed (no case). A
        # name of the read before that is missing now does not matter.
        (
            RunRecord(
                GAME,
                tab_reads=1,
                last_names=frozenset({"alice", "carol", "dave"}),
                unconfirmed=frozenset({"carol"}),
                unread=1,
            ),
            GAME,
            True,
            ["Alice"],
            [("Alice", True), ("CAROL", False), ("Erin", False)],
            0,
            RunRecord(
                GAME,
                tab_reads=2,
                last_names=frozenset({"alice", "carol", "erin"}),
                unconfirmed=frozenset({"erin"}),
            ),
        ),
        # A read of a new game starts a new record
        (
            RunRecord(
                GAME - 1,
                tab_reads=3,
                no_tab_streak=2,
                tries=frozenset({("bob", 1)}),
                tokens=0.0,
                tokens_at=NOW,
                last_names=frozenset({"carol"}),
                unconfirmed=frozenset({"carol"}),
                unread=1,
            ),
            GAME,
            True,
            ["Bob"],
            [("Carol", False)],
            0,
            RunRecord(
                GAME,
                tab_reads=1,
                tries=frozenset({("bob", 1)}),
                last_names=frozenset({"carol"}),
                unconfirmed=frozenset({"carol"}),
            ),
        ),
    ),
)
def test_after_read(
    record: RunRecord,
    game_start: float | None,
    tab_found: bool,
    known: list[str],
    players: list[tuple[str, bool]],
    unread: int,
    result: RunRecord,
) -> None:
    assert (
        after_read(
            record,
            game_start=game_start,
            now=NOW,
            tab_found=tab_found,
            teams_found=tab_found,
            known=known,
            players=players,
            unread=unread,
        )
        == result
    )


def test_after_read_no_teams() -> None:
    # A tab list with names and no teams: the pre-game list, or the first
    # frames after the game start. Not a good read, and its names are not
    # read. It uses a token, so a list the reader never gets teams from
    # cannot run on every press. It shows the key is right, so the no-tab
    # streak ends.
    record = RunRecord(
        GAME,
        tab_reads=1,
        no_tab_streak=2,
        tries=frozenset({("bob", 1)}),
        tokens=1.0,
        tokens_at=NOW - 5,
        last_names=frozenset({"alice"}),
        unconfirmed=frozenset({"alice"}),
        unread=1,
    )
    assert after_read(
        record,
        game_start=GAME,
        now=NOW,
        tab_found=True,
        teams_found=False,
        known=["Alice", "Bob"],
        players=[("Alice", True), ("Bob", True), ("Carol", False)],
        unread=0,
    ) == replace(record, no_tab_streak=0, tokens=0.25, tokens_at=NOW)

    # A new game starts a new record
    assert after_read(
        record,
        game_start=GAME + 1,
        now=NOW,
        tab_found=True,
        teams_found=False,
        known=["Alice"],
        players=[("Alice", True)],
        unread=0,
    ) == RunRecord(GAME + 1, tokens=NO_TAB_BUDGET - 1, tokens_at=NOW)
