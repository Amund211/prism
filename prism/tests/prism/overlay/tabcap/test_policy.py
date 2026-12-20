import pytest

from prism.overlay.state import OverlayState
from prism.overlay.tabcap.policy import (
    CAPTURE_DELAYS_MS,
    MAX_NO_TAB_STREAK,
    MAX_TAB_READS,
    MAX_TRIES,
    RunRecord,
    after_read,
    known_names,
    should_run,
)
from prism.overlay.tabcap.screenshot import Team

GAME = 100.0
LOBBY = frozenset(("Alice", "Bob"))


def test_capture_delays_ms() -> None:
    # One capture once the list shows, and one retry
    assert CAPTURE_DELAYS_MS == (150, 300)


def test_limits() -> None:
    assert MAX_TAB_READS == 4
    assert MAX_NO_TAB_STREAK == 5
    assert MAX_TRIES == 2


def test_known_names() -> None:
    state = OverlayState(
        party_members=frozenset(("p",)),
        lobby_players=frozenset(("b", "a")),
        alive_players=frozenset(("a", "c")),
        own_username="me",
    )
    assert known_names(state) == ["a", "b", "c", "me", "p"]
    assert known_names(OverlayState()) == []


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
    "record, overlay_state, result",
    (
        # No read with a tab list yet
        (RunRecord(GAME), state(teams=ALL_TEAMS), True),
        (RunRecord(GAME, no_tab_streak=2), state(teams=ALL_TEAMS), True),
        # One read gave all teams
        (RunRecord(GAME, tab_reads=1), state(teams=ALL_TEAMS), False),
        # Teams match the lobby with no case
        (
            RunRecord(GAME, tab_reads=1),
            state(teams={"alice": "red", "BOB": "blue"}),
            False,
        ),
        # A lobby name has no team, and fewer than MAX_TRIES tries
        (RunRecord(GAME, tab_reads=1), state(teams={"Alice": "red"}), True),
        (
            RunRecord(GAME, tab_reads=1, tries=frozenset({("bob", 1)})),
            state(teams={"Alice": "red"}),
            True,
        ),
        # A lobby name has no team, but MAX_TRIES tries
        (
            RunRecord(GAME, tab_reads=2, tries=frozenset({("bob", 2)})),
            state(teams={"Alice": "red"}),
            False,
        ),
        # Teams of names that are not in the lobby do not count
        (
            RunRecord(GAME, tab_reads=1),
            state(teams={"Alice": "red", "Carol": "blue"}),
            True,
        ),
        # No lobby (no /who): one read with a tab list is enough
        (RunRecord(GAME, tab_reads=1), state(lobby=frozenset()), False),
        # Budget: MAX_TAB_READS reads with a tab list
        (RunRecord(GAME, tab_reads=MAX_TAB_READS - 1), state(), True),
        (RunRecord(GAME, tab_reads=MAX_TAB_READS), state(), False),
        # Budget: MAX_NO_TAB_STREAK presses in a row with no tab list
        (RunRecord(GAME, no_tab_streak=MAX_NO_TAB_STREAK), state(), False),
        (
            RunRecord(GAME, tab_reads=1, no_tab_streak=MAX_NO_TAB_STREAK),
            state(),
            False,
        ),
        # A record of another game counts as a new record
        (RunRecord(GAME - 1, tab_reads=MAX_TAB_READS), state(), True),
        (
            RunRecord(None, no_tab_streak=MAX_NO_TAB_STREAK),
            state(teams=ALL_TEAMS),
            True,
        ),
        # Never outside a game: add_teams drops those reads
        (RunRecord(None), state(game_start=None), False),
        (RunRecord(GAME), state(game_start=None), False),
    ),
)
def test_should_run(
    record: RunRecord, overlay_state: OverlayState, result: bool
) -> None:
    assert should_run(record, overlay_state) is result


@pytest.mark.parametrize(
    "record, game_start, tab_found, known, teams, result",
    (
        # No tab list: count the streak only
        (
            RunRecord(
                GAME, tab_reads=1, no_tab_streak=1, tries=frozenset({("bob", 1)})
            ),
            GAME,
            False,
            ["Alice", "Bob"],
            {},
            RunRecord(
                GAME, tab_reads=1, no_tab_streak=2, tries=frozenset({("bob", 1)})
            ),
        ),
        # Tab list: count the read, reset the streak, try each name not read
        (
            RunRecord(GAME, no_tab_streak=2, tries=frozenset({("bob", 1)})),
            GAME,
            True,
            ["Alice", "Bob", "Carol"],
            {"alice": "red"},
            RunRecord(GAME, tab_reads=1, tries=frozenset({("bob", 2), ("carol", 1)})),
        ),
        # A read of a new game starts a new record
        (
            RunRecord(
                GAME - 1, tab_reads=3, no_tab_streak=2, tries=frozenset({("bob", 1)})
            ),
            GAME,
            True,
            ["Bob"],
            {},
            RunRecord(GAME, tab_reads=1, tries=frozenset({("bob", 1)})),
        ),
        (
            RunRecord(GAME, tab_reads=3),
            None,
            False,
            [],
            {},
            RunRecord(None, no_tab_streak=1),
        ),
    ),
)
def test_after_read(
    record: RunRecord,
    game_start: float | None,
    tab_found: bool,
    known: list[str],
    teams: dict[str, Team],
    result: RunRecord,
) -> None:
    assert (
        after_read(
            record,
            game_start=game_start,
            tab_found=tab_found,
            known=known,
            teams=teams,
        )
        == result
    )
