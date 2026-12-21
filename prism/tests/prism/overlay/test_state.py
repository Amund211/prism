import logging
from collections.abc import Callable, Mapping

import pytest

from prism.overlay.server import Server
from prism.overlay.state import BedwarsDuelState, OverlayState
from prism.overlay.tabcap.screenshot import Team
from tests.prism.overlay.utils import OWN_USERNAME, create_dirty_state, create_state

HYPIXEL = Server.from_host("mc.hypixel.net")
OTHER = Server.from_host("bedwarspractice.club")
SINGLEPLAYER = Server.singleplayer()


@pytest.mark.parametrize(
    "before, after",
    (
        (create_state(), create_state()),
        (create_state(party_members={"OwnUsername", "Player2"}), create_state()),
        (
            OverlayState(party_members=frozenset(), own_username="OwnUsername"),
            create_state(),
        ),
        (
            create_state(own_username=None, party_members=set()),
            create_state(own_username=None, party_members=set()),
        ),
    ),
)
def test_clear_party(before: OverlayState, after: OverlayState) -> None:
    assert before.clear_party() == after


@pytest.mark.parametrize(
    "state, time_in_game",
    (
        (create_state(), None),
        (create_state(last_game_start=0, now_func=lambda: 10), 10),
        (create_state(last_game_start=1234, now_func=lambda: 1234 + 12345), 12345),
    ),
)
def test_time_in_game(state: OverlayState, time_in_game: float | None) -> None:
    assert state.time_in_game == time_in_game


@pytest.mark.parametrize(
    "before, transition, after",
    (
        (
            create_state(now_func=lambda: 5),
            OverlayState.join_duel,
            create_state(last_game_start=5, bedwars_duel="unknown", now_func=lambda: 5),
        ),
        (
            create_state(
                last_game_start=1,
                bedwars_duel="rush",
                now_func=lambda: 5,
                teams={"Player1": "red"},
            ),
            OverlayState.join_game,
            create_state(last_game_start=5, now_func=lambda: 5),
        ),
        (
            create_state(last_game_start=1, bedwars_duel="unknown"),
            lambda state: state.set_bedwars_duel_type("regular"),
            create_state(last_game_start=1, bedwars_duel="regular"),
        ),
        (
            create_state(
                last_game_start=1, bedwars_duel="rush", teams={"Player1": "red"}
            ),
            OverlayState.leave_game,
            create_state(),
        ),
    ),
)
def test_bedwars_duel_transitions(
    before: OverlayState,
    transition: Callable[[OverlayState], OverlayState],
    after: OverlayState,
) -> None:
    assert transition(before) == after


def test_guess_game() -> None:
    state = create_state(lobby_players={"Player1"}, in_queue=True, now_func=lambda: 100)
    assert state.guess_game() == create_state(
        lobby_players={"Player1"}, last_game_start=40, out_of_sync=True
    )


@pytest.mark.parametrize("bedwars_duel", (None, "rush"))
def test_guess_game_in_game(bedwars_duel: BedwarsDuelState) -> None:
    state = create_state(
        last_game_start=95,
        bedwars_duel=bedwars_duel,
        teams={"Player1": "red"},
        now_func=lambda: 100,
    )
    assert state.guess_game() is state


@pytest.mark.parametrize(
    "before, after",
    (
        (create_state(), create_state(lobby_players={OWN_USERNAME}, in_queue=True)),
        (
            create_state(out_of_sync=True),
            create_state(lobby_players={OWN_USERNAME}, in_queue=True, out_of_sync=True),
        ),
        # Requeue from a game you were eliminated from: no end line, so leave it
        (
            create_state(
                lobby_players={"Player1"},
                alive_players=set(),
                last_game_start=1,
                bedwars_duel="regular",
                out_of_sync=True,
            ),
            create_state(lobby_players={OWN_USERNAME}, in_queue=True),
        ),
        # The old game's lobby is cleared, also when it looks clean
        (
            create_state(lobby_players={"Player1"}, last_game_start=1),
            create_state(lobby_players={OWN_USERNAME}, in_queue=True),
        ),
        (
            create_state(lobby_players={"Player1"}),
            create_state(lobby_players={"Player1", OWN_USERNAME}, in_queue=True),
        ),
    ),
)
def test_join_queue(before: OverlayState, after: OverlayState) -> None:
    assert before.join_queue() == after


def test_add_teams() -> None:
    state = create_state(last_game_start=1, teams={"Player1": "red", "Player2": "blue"})
    # The newest read wins for each player
    assert state.add_teams(1, {"Player2": "green", "Player3": "aqua"}) == (
        create_state(
            last_game_start=1,
            teams={"Player1": "red", "Player2": "green", "Player3": "aqua"},
        )
    )


@pytest.mark.parametrize(
    "state, game_start, teams",
    (
        # From another game
        (create_state(last_game_start=2), 1, {"Player1": "red"}),
        (create_state(), 1, {"Player1": "red"}),
        (create_state(last_game_start=1), None, {"Player1": "red"}),
        # Not in a game
        (create_state(), None, {"Player1": "red"}),
        # No change
        (create_state(last_game_start=1), 1, {}),
        (
            create_state(last_game_start=1, teams={"Player1": "red"}),
            1,
            {"Player1": "red"},
        ),
    ),
)
def test_add_teams_no_change(
    state: OverlayState, game_start: float | None, teams: Mapping[str, Team]
) -> None:
    assert state.add_teams(game_start, teams) is state


@pytest.mark.parametrize(
    "game_start, level",
    (
        # Reads in a lobby are common: debug only
        (None, logging.DEBUG),
        # A read from an old game is rare
        (1, logging.INFO),
    ),
)
def test_add_teams_drop_log_level(
    game_start: float | None, level: int, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG, logger="prism.overlay.state")
    create_state(last_game_start=2).add_teams(game_start, {"Player1": "red"})
    assert [record.levelno for record in caplog.records] == [level]


@pytest.mark.parametrize(
    "state, players, unread, after",
    (
        # Clean read: the lobby is the read, also the rows with no team.
        # Dead players stay dead (a spectator row).
        (
            create_state(
                party_members={OWN_USERNAME, "Player2"},
                lobby_players={OWN_USERNAME, "Player2", "Player3", "Player6"},
                alive_players={OWN_USERNAME, "Player2", "Player3"},
                last_game_start=1,
                out_of_sync=True,
                teams={"Player3": "red"},
            ),
            {OWN_USERNAME: "red", "Player4": "blue", "Player5": None, "Player6": None},
            0,
            create_state(
                party_members={OWN_USERNAME, "Player2"},
                lobby_players={OWN_USERNAME, "Player4", "Player5", "Player6"},
                alive_players={OWN_USERNAME, "Player4", "Player5"},
                last_game_start=1,
                teams={"Player3": "red"},
                tab_only={"Player4", "Player5"},
            ),
        ),
        # Clean read: clears the pending names
        (
            create_state(last_game_start=1, tab_pending={"Player4": 1}),
            {"Player5": "red"},
            0,
            create_state(
                lobby_players={"Player5"}, last_game_start=1, tab_only={"Player5"}
            ),
        ),
        # Clean read: a tab-only name read again stays tab-only. A misread that a
        # later read does not show goes away.
        (
            create_state(
                lobby_players={"Player1", "Pl4yer2"},
                last_game_start=1,
                tab_only={"Player1", "Pl4yer2"},
            ),
            {"Player1": "red", "Player2": "red"},
            0,
            create_state(
                lobby_players={"Player1", "Player2"},
                last_game_start=1,
                tab_only={"Player1", "Player2"},
            ),
        ),
        # Unread rows: known names are added, new names wait for a read of
        # another press
        (
            create_state(
                party_members={OWN_USERNAME, "Player2"},
                lobby_players={OWN_USERNAME, "Player3"},
                last_game_start=1,
                out_of_sync=True,
                tab_pending={"Player4": 1, "Player6": 1},
            ),
            {"Player2": "red", "Player4": "red", "Player5": None},
            1,
            create_state(
                party_members={OWN_USERNAME, "Player2"},
                lobby_players={OWN_USERNAME, "Player2", "Player3", "Player4"},
                last_game_start=1,
                out_of_sync=True,
                tab_pending={"Player5": 2, "Player6": 1},
                tab_only={"Player4"},
            ),
        ),
        # A dead player that is read again stays dead
        (
            create_state(
                lobby_players={"Player2"}, alive_players=set(), last_game_start=1
            ),
            {"Player2": None},
            1,
            create_state(
                lobby_players={"Player2"}, alive_players=set(), last_game_start=1
            ),
        ),
    ),
)
def test_add_players(
    state: OverlayState,
    players: Mapping[str, Team | None],
    unread: int,
    after: OverlayState,
) -> None:
    assert state.add_players(1, 2, players, unread) == after


@pytest.mark.parametrize(
    "state, game_start, players, unread",
    (
        (create_state(last_game_start=2), 1, {"Player1": "red"}, 0),
        (create_state(last_game_start=1), None, {"Player1": "red"}, 0),
        (create_state(), None, {"Player1": "red"}, 0),
        # A read with no players is no lobby
        (create_state(lobby_players={"Player1"}, last_game_start=1), 1, {}, 0),
        # /who in this game wins: tabcap gives teams only
        (
            create_state(
                lobby_players={"Player1"}, last_game_start=1, who_in_game=True
            ),
            1,
            {"Player2": "red"},
            0,
        ),
        # Already in the lobby
        (
            create_state(lobby_players={"Player1"}, last_game_start=1),
            1,
            {"Player1": "red"},
            1,
        ),
        # The retry of the same press repeats a misread: no confirm
        (
            create_state(last_game_start=1, tab_pending={"Player1": 2}),
            1,
            {"Player1": "red"},
            1,
        ),
    ),
)
def test_add_players_no_change(
    state: OverlayState,
    game_start: float | None,
    players: Mapping[str, Team | None],
    unread: int,
) -> None:
    assert state.add_players(game_start, 2, players, unread) is state


@pytest.mark.parametrize(
    "transition",
    (
        lambda state: state.add_to_lobby("Player1"),
        lambda state: state.mark_dead("Player1"),
        lambda state: state.mark_alive("Player1"),
        lambda state: state.set_lobby(["Player1"]),
        OverlayState.clear_lobby,
    ),
)
def test_other_source_confirms_tab_only_name(
    transition: Callable[[OverlayState], OverlayState],
) -> None:
    state = create_state(
        lobby_players={"Player1", "Player2"},
        alive_players={"Player2"},
        last_game_start=1,
        tab_only={"Player1"},
    )
    assert transition(state).tab_only == frozenset()


@pytest.mark.parametrize(
    "transition, lobby, alive",
    (
        (
            lambda state: state.add_to_lobby("Player1"),
            {"Player1", "Player2"},
            {"Player1", "Player2"},
        ),
        (
            lambda state: state.mark_dead("Player1"),
            {"Player1", "Player2"},
            {"Player2"},
        ),
        (
            lambda state: state.mark_alive("Player1"),
            {"Player1", "Player2"},
            {"Player1", "Player2"},
        ),
    ),
)
def test_other_source_replaces_case_misread(
    transition: Callable[[OverlayState], OverlayState],
    lobby: set[str],
    alive: set[str],
) -> None:
    # Some letters differ only in size in the game font: keep the chat spelling
    state = create_state(
        lobby_players={"player1", "Player2"}, last_game_start=1, tab_only={"player1"}
    )
    assert transition(state) == create_state(
        lobby_players=lobby, alive_players=alive, last_game_start=1
    )


def test_who_lobby_outside_a_game() -> None:
    state = create_state(lobby_players={"Player1"})
    assert state.set_who_lobby(["Player3"]) == create_state(lobby_players={"Player3"})


def test_who_lobby() -> None:
    state = create_state(
        lobby_players={"Player1"},
        last_game_start=1,
        out_of_sync=True,
        tab_pending={"Player2": 1},
        teams={"Player1": "red"},
    )
    assert state.set_who_lobby(["Player3"]) == create_state(
        lobby_players={"Player3"},
        last_game_start=1,
        out_of_sync=True,
        tab_pending={"Player2": 1},
        teams={"Player1": "red"},
        who_in_game=True,
    )


@pytest.mark.parametrize(
    "transition", (OverlayState.join_game, OverlayState.leave_game)
)
def test_game_change_clears_tabcap_lobby(
    transition: Callable[[OverlayState], OverlayState],
) -> None:
    state = create_state(
        lobby_players={"Player3"},
        last_game_start=1,
        tab_pending={"Player2": 1},
        who_in_game=True,
        tab_only={"Player3"},
    )
    after = transition(state)
    assert after.tab_pending == frozenset()
    assert not after.who_in_game
    assert after.tab_only == frozenset()


def test_set_lobby_keeps_teams() -> None:
    state = create_state(last_game_start=1, teams={"Player1": "red"})
    assert state.set_lobby(["Player2"]).teams == {("Player1", "red")}


def test_state_is_hashable() -> None:
    assert hash(create_dirty_state()) == hash(create_dirty_state())


def test_join_queue_in_queue() -> None:
    # We avoid this case by checking in_queue before calling join_queue
    state = create_state(in_queue=True)
    assert state.join_queue() is state


@pytest.mark.parametrize(
    "state, expected",
    (
        (
            create_state(party_members={OWN_USERNAME, "A", "B", "C"}),
            {OWN_USERNAME, "A", "B", "C"},
        ),
        (
            create_state(
                party_members={OWN_USERNAME, "A", "B", "C"}, lobby_players={"A"}
            ),
            # TODO: Remove A
            {OWN_USERNAME, "A", "B", "C"},
        ),
        (
            create_state(
                party_members={OWN_USERNAME, "A", "B", "C"},
                lobby_players={"A"},
                alive_players=set(),
            ),
            # TODO: Remove A
            {OWN_USERNAME, "A", "B", "C"},
        ),
    ),
)
def test_missing_party_members(state: OverlayState, expected: set[str]) -> None:
    assert state.missing_party_members == expected


@pytest.mark.parametrize(
    "before, server, after",
    (
        # Active -> active keeps state (rejoin a game in progress)
        (create_dirty_state(), HYPIXEL, create_dirty_state(server=HYPIXEL)),
        (
            create_dirty_state(server=HYPIXEL),
            HYPIXEL,
            create_dirty_state(server=HYPIXEL),
        ),
        # Entering an inactive server clears all but the party
        *(
            (
                create_dirty_state(server=from_server),
                to_server,
                create_state(party_members={OWN_USERNAME, "Player2"}, server=to_server),
            )
            for from_server in (None, HYPIXEL, OTHER, SINGLEPLAYER)
            for to_server in (OTHER, SINGLEPLAYER)
        ),
        # Inactive -> active keeps the (already clean) state
        (
            create_state(server=OTHER),
            HYPIXEL,
            create_state(server=HYPIXEL),
        ),
    ),
)
def test_set_server(before: OverlayState, server: Server, after: OverlayState) -> None:
    assert before.set_server(server) == after


@pytest.mark.parametrize(
    "server, only_hypixel, active",
    (
        (None, True, True),
        (HYPIXEL, True, True),
        (Server.from_host("localhost"), True, True),
        (Server.from_host("1.2.3.4"), True, True),
        (OTHER, True, False),
        (SINGLEPLAYER, True, False),
        (OTHER, False, True),
        (SINGLEPLAYER, False, True),
    ),
)
def test_is_active(server: Server | None, only_hypixel: bool, active: bool) -> None:
    assert create_state(server=server).is_active(only_hypixel) == active
