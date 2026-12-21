import unittest.mock
from collections.abc import Iterable
from dataclasses import replace
from typing import Final

import pytest

from prism.overlay.controller import OverlayController
from prism.overlay.events import (
    BedwarsDisconnectEvent,
    BedwarsDuelTypeEvent,
    BedwarsFinalKillEvent,
    BedwarsGameStartingSoonEvent,
    BedwarsReconnectEvent,
    ChatMessageEvent,
    EndBedwarsDuelEvent,
    EndBedwarsGameEvent,
    Event,
    InitializeAsEvent,
    LobbyJoinEvent,
    LobbyLeaveEvent,
    LobbyListEvent,
    LobbySwapEvent,
    NewNicknameEvent,
    PartyAttachEvent,
    PartyDetachEvent,
    PartyJoinEvent,
    PartyLeaveEvent,
    PartyListIncomingEvent,
    PartyMembershipListEvent,
    ServerConnectEvent,
    SingleplayerStartEvent,
    StartBedwarsGameEvent,
    TabcapReadEvent,
    WhisperCommandSetNickEvent,
)
from prism.overlay.process_event import (
    fast_forward_state,
    parse_loglines,
    process_event,
    process_events,
    queue_loglines,
)
from prism.overlay.server import Server
from tests.prism.overlay.utils import (
    OWN_USERNAME,
    assert_controllers_equal,
    create_controller,
    create_dirty_state,
    create_state,
    get_queue_contents,
    make_settings,
)

HYPIXEL = Server.from_host("mc.hypixel.net")
OTHER = Server.from_host("bedwarspractice.club")
SINGLEPLAYER = Server.singleplayer()

process_event_test_cases_base: tuple[
    tuple[str, OverlayController, Event, OverlayController, bool], ...
] = (
    (
        "initialize",
        create_controller(state=create_state(own_username=None)),
        InitializeAsEvent("NewPlayer"),
        create_controller(state=create_state(own_username="NewPlayer")),
        True,
    ),
    (
        "re-initialize",
        create_controller(
            state=create_state(
                party_members={"OwnUsername", "Player1"},
                lobby_players={"OwnUsername", "Player1"},
                alive_players={"Player1"},
                out_of_sync=True,
                in_queue=True,
            )
        ),
        InitializeAsEvent("NewPlayer"),
        create_controller(state=create_state(own_username="NewPlayer")),
        True,
    ),
    (
        "re-initialize forgets the server",
        create_controller(state=create_state(server=OTHER)),
        InitializeAsEvent("NewPlayer"),
        create_controller(state=create_state(own_username="NewPlayer")),
        True,
    ),
    (
        "connect to hypixel keeps state",
        create_controller(
            wants_shown=True,
            autowho_event_set=True,
            state=create_dirty_state(),
        ),
        ServerConnectEvent("mc.hypixel.net"),
        create_controller(
            wants_shown=True,
            autowho_event_set=True,
            state=create_dirty_state(server=HYPIXEL),
        ),
        True,
    ),
    (
        "connect to other server clears state",
        create_controller(
            wants_shown=True,
            autowho_event_set=True,
            state=create_dirty_state(server=HYPIXEL),
        ),
        ServerConnectEvent("bedwarspractice.club"),
        create_controller(
            wants_shown=None,
            autowho_event_set=False,
            state=create_state(party_members={OWN_USERNAME, "Player2"}, server=OTHER),
        ),
        True,
    ),
    (
        "start singleplayer clears state",
        create_controller(
            wants_shown=True,
            autowho_event_set=True,
            state=create_dirty_state(server=HYPIXEL),
        ),
        SingleplayerStartEvent(),
        create_controller(
            wants_shown=None,
            autowho_event_set=False,
            state=create_state(
                party_members={OWN_USERNAME, "Player2"}, server=SINGLEPLAYER
            ),
        ),
        True,
    ),
    (
        "connect to other server when gate is off clears state",
        create_controller(
            settings=make_settings(only_activate_on_hypixel=False),
            wants_shown=True,
            state=create_dirty_state(),
        ),
        ServerConnectEvent("bedwarspractice.club"),
        create_controller(
            settings=make_settings(only_activate_on_hypixel=False),
            wants_shown=None,
            state=create_state(party_members={OWN_USERNAME, "Player2"}, server=OTHER),
        ),
        True,
    ),
    (
        "swap lobby",
        create_controller(
            wants_shown=True,
            state=create_state(
                party_members={"OwnUsername", "Player2"}, lobby_players={"RandomPlayer"}
            ),
        ),
        LobbySwapEvent(),
        create_controller(
            wants_shown=None,
            state=create_state(party_members={"OwnUsername", "Player2"}),
        ),
        True,
    ),
    (
        "swap lobby clears autowho",
        create_controller(autowho_event_set=True),
        LobbySwapEvent(),
        create_controller(autowho_event_set=False),
        True,  # TODO: Could be False
    ),
    (
        "lobby join solo",
        create_controller(wants_shown=True),
        LobbyJoinEvent("JooSGwsk", player_count=1, player_cap=8),
        create_controller(
            state=create_state(in_queue=True, lobby_players={OWN_USERNAME})
        ),
        True,
    ),
    (
        "lobby join doubles/fours",
        create_controller(wants_shown=False),
        LobbyJoinEvent("VNkQSmXugzD", player_count=1, player_cap=16),
        create_controller(
            state=create_state(in_queue=True, lobby_players={OWN_USERNAME})
        ),
        True,
    ),
    (
        "lobby leave",
        create_controller(state=create_state(lobby_players={"Player1"}, in_queue=True)),
        LobbyLeaveEvent("finTmD6Lq"),
        create_controller(state=create_state(lobby_players={"Player1"}, in_queue=True)),
        False,
    ),
    (
        "lobby leave out of queue",
        create_controller(
            wants_shown=True, state=create_state(lobby_players={"Player1"})
        ),
        LobbyLeaveEvent("idJfqPlA5T"),
        # TODO: Should the existing player get removed?
        create_controller(
            state=create_state(lobby_players={"Player1", OWN_USERNAME}, in_queue=True)
        ),
        True,
    ),
    (
        "chat message in queue",
        create_controller(state=create_state(in_queue=True)),
        ChatMessageEvent(username="Player1", message="Hello!"),
        create_controller(state=create_state(in_queue=True, lobby_players={"Player1"})),
        True,
    ),
    (
        "chat message out of queue",
        create_controller(state=create_state(in_queue=False)),
        ChatMessageEvent(username="Player1", message="Hello!"),
        create_controller(state=create_state(in_queue=False)),
        False,
    ),
    (
        "lobby list out of queue",
        create_controller(
            state=create_state(lobby_players={"PersonFromLastLobby"}, in_queue=False)
        ),
        LobbyListEvent([OWN_USERNAME, "Player1", "Player2"]),
        create_controller(
            # /who works only in a game: guess the start
            state=create_state(
                lobby_players={OWN_USERNAME, "Player1", "Player2"},
                last_game_start=-60,
                who_in_game=True,
            ),
            wants_shown=True,
        ),
        True,
    ),
    (
        # /who no longer works in queue, so this is a game with a missed start
        "lobby list in queue",
        create_controller(
            state=create_state(lobby_players={"PersonFromLastLobby"}, in_queue=True),
            wants_shown=False,
        ),  # Old members cleared
        LobbyListEvent([OWN_USERNAME, "Player1", "Player2"]),
        create_controller(
            state=create_state(
                lobby_players={OWN_USERNAME, "Player1", "Player2"},
                last_game_start=-60,
                who_in_game=True,
            ),
            wants_shown=True,
        ),
        True,
    ),
    (
        "lobby list early in game",
        create_controller(
            state=create_state(
                lobby_players={"PersonFromLastLobby"}, last_game_start=10
            ),
            wants_shown=None,
        ),  # Old members cleared
        LobbyListEvent([OWN_USERNAME, "Player1", "Player2"]),
        create_controller(
            state=create_state(
                lobby_players={OWN_USERNAME, "Player1", "Player2"},
                last_game_start=10,
                now_func=lambda: 11,
                who_in_game=True,
            ),
            wants_shown=None,
        ),
        True,
    ),
    (
        "lobby list late in game",
        create_controller(
            state=create_state(
                lobby_players={"PersonFromLastLobby"},
                last_game_start=10,
                now_func=lambda: 30,
            ),
            wants_shown=None,
        ),  # Old members cleared
        LobbyListEvent([OWN_USERNAME, "Player1", "Player2"]),
        create_controller(
            state=create_state(
                lobby_players={OWN_USERNAME, "Player1", "Player2"},
                last_game_start=10,
                who_in_game=True,
            ),
            wants_shown=True,
        ),
        True,
    ),
    (
        "party attach",
        create_controller(),
        PartyAttachEvent("Player2"),
        create_controller(state=create_state(party_members={"OwnUsername", "Player2"})),
        True,
    ),
    (
        "party detach",
        create_controller(state=create_state(party_members={"OwnUsername", "Player2"})),
        PartyDetachEvent(),
        create_controller(),
        True,
    ),
    (
        "party join multiple",
        create_controller(state=create_state(party_members={"OwnUsername", "Player2"})),
        PartyJoinEvent(["Player3", "Player4"]),
        create_controller(
            state=create_state(
                party_members={"OwnUsername", "Player2", "Player3", "Player4"}
            )
        ),
        True,
    ),
    (
        "party leave",
        create_controller(
            state=create_state(party_members={"OwnUsername", "Player2", "Player3"})
        ),
        PartyLeaveEvent(["Player3"]),
        create_controller(state=create_state(party_members={"OwnUsername", "Player2"})),
        True,
    ),
    (
        "party leave multiple",
        create_controller(
            state=create_state(party_members={"OwnUsername", "Player2", "Player3"})
        ),
        PartyLeaveEvent(["Player3", "Player2"]),
        create_controller(state=create_state(party_members={"OwnUsername"})),
        True,
    ),
    (
        "party list incoming",
        create_controller(
            state=create_state(party_members={"OwnUsername", "Player2", "Player3"})
        ),
        PartyListIncomingEvent(),
        create_controller(),
        False,
    ),
    (
        "party list moderators",
        create_controller(state=create_state(party_members={"OwnUsername"})),
        PartyMembershipListEvent(usernames=["Player1", "Player2"], role="moderators"),
        create_controller(
            state=create_state(party_members={"Player1", "Player2", "OwnUsername"})
        ),
        True,
    ),
    (
        "bedwars game starting soon",
        create_controller(),
        BedwarsGameStartingSoonEvent(seconds=5),
        create_controller(),
        False,  # No need to redraw the screen - only show the overlay
    ),
    (
        "bedwars game starting soon, already in queue",
        create_controller(state=create_state(in_queue=True)),
        BedwarsGameStartingSoonEvent(seconds=4),
        create_controller(state=create_state(in_queue=True)),
        False,  # No need to redraw the screen - only show the overlay
    ),
    (
        "start bedwars game",
        create_controller(
            wants_shown=False, state=create_state(in_queue=True, now_func=lambda: 1234)
        ),
        StartBedwarsGameEvent(is_bedwars_duel=False),
        create_controller(
            wants_shown=None,
            autowho_event_set=True,
            state=create_state(in_queue=False, out_of_sync=True, last_game_start=1234),
        ),
        False,  # No need to redraw the screen - only hide the overlay
    ),
    (
        "start bedwars duel",
        # No autowho until we know the duel type
        create_controller(wants_shown=True, state=create_state(now_func=lambda: 1234)),
        StartBedwarsGameEvent(is_bedwars_duel=True),
        create_controller(
            wants_shown=None,
            state=create_state(
                out_of_sync=True, last_game_start=1234, bedwars_duel="unknown"
            ),
        ),
        False,
    ),
    (
        "start bedwars game after a duel",
        create_controller(
            state=create_state(
                last_game_start=1, bedwars_duel="rush", now_func=lambda: 1234
            ),
        ),
        StartBedwarsGameEvent(is_bedwars_duel=False),
        create_controller(
            autowho_event_set=True,
            state=create_state(out_of_sync=True, last_game_start=1234),
        ),
        False,
    ),
    (
        "regular bedwars duel",
        create_controller(
            state=create_state(
                last_game_start=1234, bedwars_duel="unknown", now_func=lambda: 1234
            ),
        ),
        BedwarsDuelTypeEvent(duel_type="regular"),
        create_controller(
            autowho_event_set=True,
            state=create_state(
                last_game_start=1234, bedwars_duel="regular", now_func=lambda: 1234
            ),
        ),
        False,
    ),
    (
        "regular bedwars duel when not ready",
        create_controller(
            ready=False,
            state=create_state(
                last_game_start=1234, bedwars_duel="unknown", now_func=lambda: 1234
            ),
        ),
        BedwarsDuelTypeEvent(duel_type="regular"),
        create_controller(
            ready=False,
            state=create_state(
                last_game_start=1234, bedwars_duel="regular", now_func=lambda: 1234
            ),
        ),
        False,
    ),
    (
        "rush bedwars duel",
        create_controller(
            autowho_event_set=True,
            state=create_state(
                last_game_start=1234, bedwars_duel="unknown", now_func=lambda: 1234.5
            ),
        ),
        BedwarsDuelTypeEvent(duel_type="rush"),
        create_controller(
            state=create_state(
                last_game_start=1234, bedwars_duel="rush", now_func=lambda: 1234.5
            ),
        ),
        False,
    ),
    (
        "bedwars duel type more than 1s after the start",
        create_controller(
            state=create_state(
                last_game_start=1234, bedwars_duel="unknown", now_func=lambda: 1235
            ),
        ),
        BedwarsDuelTypeEvent(duel_type="regular"),
        create_controller(
            state=create_state(
                last_game_start=1234, bedwars_duel="unknown", now_func=lambda: 1235
            ),
        ),
        False,
    ),
    (
        "bedwars duel type when the type is known",
        create_controller(
            state=create_state(
                last_game_start=1234, bedwars_duel="rush", now_func=lambda: 1234
            ),
        ),
        BedwarsDuelTypeEvent(duel_type="regular"),
        create_controller(
            state=create_state(
                last_game_start=1234, bedwars_duel="rush", now_func=lambda: 1234
            ),
        ),
        False,
    ),
    (
        "bedwars duel type in a regular game",
        create_controller(
            state=create_state(last_game_start=1234, now_func=lambda: 1234),
        ),
        BedwarsDuelTypeEvent(duel_type="regular"),
        create_controller(
            state=create_state(last_game_start=1234, now_func=lambda: 1234),
        ),
        False,
    ),
    (
        "bedwars duel type not in a game",
        create_controller(),
        BedwarsDuelTypeEvent(duel_type="regular"),
        create_controller(),
        False,
    ),
    (
        "end bedwars duel",
        # The pin stays. No own stats refresh (game_ended_event)
        create_controller(
            wants_shown=True,
            autowho_event_set=True,
            state=create_state(
                lobby_players={"Player1"},
                out_of_sync=True,
                last_game_start=1234,
                bedwars_duel="regular",
            ),
        ),
        EndBedwarsDuelEvent(),
        create_controller(wants_shown=True),
        True,
    ),
    (
        "start bedwars game when not ready",
        # Got a start bedwars game event while fast forwarding -> don't autowho
        create_controller(
            ready=False,
            wants_shown=False,
            state=create_state(in_queue=True, now_func=lambda: 1234),
        ),
        StartBedwarsGameEvent(is_bedwars_duel=False),
        create_controller(
            ready=False,
            wants_shown=None,
            state=create_state(in_queue=False, out_of_sync=True, last_game_start=1234),
        ),
        False,
    ),
    (
        "final kill",
        create_controller(
            state=create_state(
                last_game_start=1,
                lobby_players={"Player1", "Player2"},
                alive_players={"Player1", "Player2"},
            )
        ),
        BedwarsFinalKillEvent(
            dead_player="Player1",
            raw_message="Player1 was killed by Player2. FINAL KILL!",
        ),
        create_controller(
            state=create_state(
                last_game_start=1,
                lobby_players={"Player1", "Player2"},
                alive_players={"Player2"},
            )
        ),
        True,
    ),
    (
        "final kill on already dead player",
        create_controller(
            state=create_state(
                last_game_start=1,
                lobby_players={"Player1", "Player2"},
                alive_players={"Player2"},
            )
        ),
        BedwarsFinalKillEvent(
            dead_player="Player1",
            raw_message="Player1 was killed by Player2. FINAL KILL!",
        ),
        create_controller(
            state=create_state(
                last_game_start=1,
                lobby_players={"Player1", "Player2"},
                alive_players={"Player2"},
            )
        ),
        True,  # TODO: Could be False
    ),
    (
        "disconnect",
        create_controller(
            state=create_state(
                last_game_start=1,
                lobby_players={"Player1", "Player2"},
                alive_players={"Player1", "Player2"},
            )
        ),
        BedwarsDisconnectEvent(username="Player1"),
        create_controller(
            state=create_state(
                last_game_start=1,
                lobby_players={"Player1", "Player2"},
                alive_players={"Player2"},
            )
        ),
        True,
    ),
    (
        "disconnect while not alive",
        create_controller(
            state=create_state(
                last_game_start=1,
                lobby_players={"Player1", "Player2"},
                alive_players={"Player2"},
            )
        ),
        BedwarsDisconnectEvent(username="Player1"),
        create_controller(
            state=create_state(
                last_game_start=1,
                lobby_players={"Player1", "Player2"},
                alive_players={"Player2"},
            )
        ),
        True,  # TODO: Could be False
    ),
    (
        "disconnect while not in lobby",
        create_controller(
            state=create_state(
                last_game_start=1, lobby_players={"Player2"}, alive_players={"Player2"}
            )
        ),
        BedwarsDisconnectEvent(username="Player1"),
        create_controller(
            state=create_state(
                last_game_start=1,
                lobby_players={"Player2", "Player1"},
                alive_players={"Player2"},
            )
        ),
        True,
    ),
    (
        "disconnect while not in lobby, but alive somehow",
        create_controller(
            state=create_state(
                last_game_start=1,
                lobby_players={"Player2"},
                alive_players={"Player1", "Player2"},
            )
        ),
        BedwarsDisconnectEvent(username="Player1"),
        create_controller(
            state=create_state(
                last_game_start=1, lobby_players={"Player2"}, alive_players={"Player2"}
            )
        ),
        True,
    ),
    (
        "reconnect",
        create_controller(
            state=create_state(
                last_game_start=1,
                lobby_players={"Player1", "Player2"},
                alive_players={"Player2"},
            )
        ),
        BedwarsReconnectEvent(username="Player1"),
        create_controller(
            state=create_state(
                last_game_start=1,
                lobby_players={"Player1", "Player2"},
                alive_players={"Player1", "Player2"},
            )
        ),
        True,
    ),
    (
        "disconnect while alive",
        create_controller(
            state=create_state(
                last_game_start=1,
                lobby_players={"Player1", "Player2"},
                alive_players={"Player2"},
            )
        ),
        BedwarsReconnectEvent(username="Player2"),
        create_controller(
            state=create_state(
                last_game_start=1,
                lobby_players={"Player1", "Player2"},
                alive_players={"Player2"},
            )
        ),
        True,  # TODO: Could be False
    ),
    (
        "reconnect while not in lobby",
        create_controller(
            state=create_state(
                last_game_start=1, lobby_players={"Player2"}, alive_players={"Player2"}
            )
        ),
        BedwarsReconnectEvent(username="Player1"),
        create_controller(
            state=create_state(
                last_game_start=1,
                lobby_players={"Player1", "Player2"},
                alive_players={"Player1", "Player2"},
            )
        ),
        True,
    ),
    (
        "reconnect while not in lobby, but alive somehow",
        create_controller(
            state=create_state(
                last_game_start=1,
                lobby_players={"Player2"},
                alive_players={"Player1", "Player2"},
            )
        ),
        BedwarsReconnectEvent(username="Player1"),
        create_controller(
            state=create_state(
                last_game_start=1,
                lobby_players={"Player1", "Player2"},
                alive_players={"Player1", "Player2"},
            )
        ),
        True,
    ),
    (
        "end bedwars game",
        create_controller(
            state=create_state(lobby_players={"a", "bunch", "of", "players"})
        ),
        EndBedwarsGameEvent(),
        create_controller(game_ended_event_set=True),
        True,
    ),
    (
        "bedwars game end clears autowho",
        create_controller(autowho_event_set=True),
        EndBedwarsGameEvent(),
        create_controller(autowho_event_set=False, game_ended_event_set=True),
        True,  # TODO: Could be False
    ),
    # Special cases
    (
        # New nickname when own username is unknown
        "new nickname unknown username",
        create_controller(state=create_state(own_username=None)),
        NewNicknameEvent("AmazingNick"),
        create_controller(state=create_state(own_username=None)),
        False,
    ),
    (
        # Party leave when own username is unknown
        "party leave unknown username",
        create_controller(
            state=create_state(party_members={"Player1", "Player2"}, own_username=None)
        ),
        PartyDetachEvent(),
        create_controller(state=create_state(own_username=None)),
        True,
    ),
    (
        # Lobby swap when own username is unknown
        "lobby swap unknown username",
        create_controller(
            wants_shown=False,
            state=create_state(lobby_players={"Player1", "Player2"}, own_username=None),
        ),
        LobbySwapEvent(),
        create_controller(wants_shown=None, state=create_state(own_username=None)),
        True,
    ),
    (
        # Player not in party leaves party
        "player not in party leaves party",
        create_controller(state=create_state(party_members={"OwnUsername", "Player2"})),
        PartyLeaveEvent(["RandomPlayer"]),
        create_controller(state=create_state(party_members={"OwnUsername", "Player2"})),
        # TODO: False,
        True,
    ),
    (
        # Player not in lobby leaves lobby
        "player not in lobby leaves lobby",
        create_controller(
            state=create_state(in_queue=True, lobby_players={"Player1", "Player2"})
        ),
        LobbyLeaveEvent("RandomPlayer"),
        create_controller(
            state=create_state(in_queue=True, lobby_players={"Player1", "Player2"})
        ),
        False,
    ),
    (
        "final kill on player not in lobby",
        create_controller(
            state=create_state(last_game_start=1, lobby_players={"Player2"})
        ),
        BedwarsFinalKillEvent(
            dead_player="Player1",
            raw_message="Player1 was killed by Player2. FINAL KILL!",
        ),
        create_controller(
            state=create_state(
                last_game_start=1,
                lobby_players={"Player2", "Player1"},
                alive_players={"Player2"},
            )
        ),
        True,
    ),
    (
        "final kill on player not in lobby, but alive somehow",
        create_controller(
            state=create_state(
                last_game_start=1,
                lobby_players={"Player2"},
                alive_players={"Player1", "Player2"},
            )
        ),
        BedwarsFinalKillEvent(
            dead_player="Player1",
            raw_message="Player1 was killed by Player2. FINAL KILL!",
        ),
        create_controller(
            state=create_state(
                last_game_start=1, lobby_players={"Player2"}, alive_players={"Player2"}
            )
        ),
        True,
    ),
    (
        # Small player cap -> not bedwars
        "player join non bedwars",
        create_controller(),
        LobbyJoinEvent("lll7a9UqaBV4h", player_count=2, player_cap=2),
        create_controller(),
        False,
    ),
    (
        "too few known players in lobby",
        create_controller(),
        LobbyJoinEvent("rkxyCRIUchq", player_count=5, player_cap=16),
        create_controller(
            state=create_state(in_queue=True, lobby_players={OWN_USERNAME})
        ),
        True,
    ),
    (
        "too many known players in lobby",
        create_controller(
            state=create_state(lobby_players={"PlayerA", "PlayerB"}, in_queue=True)
        ),
        LobbyJoinEvent("RoUmY6hqDeAZo", player_count=1, player_cap=16),
        create_controller(
            state=create_state(lobby_players={"PlayerA", "PlayerB"}, in_queue=True)
        ),
        False,
    ),
    (
        "too many known players in lobby, too few remaining",
        create_controller(
            state=create_state(
                lobby_players={"PlayerA", "PlayerB", "PlayerC"}, in_queue=True
            )
        ),
        LobbyJoinEvent("UgpXFdApWotX9", player_count=3, player_cap=16),
        create_controller(
            state=create_state(
                lobby_players={"PlayerA", "PlayerB", "PlayerC"}, in_queue=True
            )
        ),
        False,
    ),
    (
        "new queue with in-sync old lobby (weird)",
        create_controller(
            state=create_state(lobby_players={"PlayerA", "PlayerB"}, in_queue=False)
        ),
        LobbyJoinEvent("mY7r7eVmAP", player_count=8, player_cap=16),
        create_controller(
            state=create_state(
                lobby_players={"PlayerA", "PlayerB", OWN_USERNAME}, in_queue=True
            )
        ),
        True,
    ),
    (
        "new queue with lobby from previous game",
        create_controller(
            state=create_state(
                lobby_players={"PlayerA", "PlayerB"},
                alive_players={"PlayerB"},
                in_queue=False,
            )
        ),
        LobbyJoinEvent("oU9ivfVPB", player_count=8, player_cap=16),
        create_controller(
            state=create_state(in_queue=True, lobby_players={OWN_USERNAME})
        ),
        True,
    ),
    (
        "new queue with old lobby and too many players",
        create_controller(
            state=create_state(lobby_players={"PlayerA", "PlayerB"}, in_queue=False)
        ),
        LobbyJoinEvent("uTreXGQE", player_count=1, player_cap=16),
        create_controller(
            state=create_state(
                lobby_players={"PlayerA", "PlayerB", OWN_USERNAME}, in_queue=True
            )
        ),
        True,
    ),
    (
        "don't remove yourself from the party",
        create_controller(state=create_state()),
        PartyLeaveEvent(["OwnUsername"]),
        create_controller(state=create_state()),
        True,
    ),
    (
        "clear the party when you leave",
        create_controller(
            state=create_state(party_members={"OwnUsername", "abc", "def"})
        ),
        PartyLeaveEvent(["OwnUsername"]),
        create_controller(state=create_state()),
        True,
    ),
    (
        "party leave with no own_username",
        create_controller(state=create_state(own_username=None)),
        PartyLeaveEvent(["OwnUsername"]),
        create_controller(state=create_state(own_username=None)),
        True,
    ),
    (
        "requeue from a game you were eliminated from",
        create_controller(
            autowho_event_set=True,
            wants_shown=True,
            state=create_state(
                lobby_players={"Player1", "Player2"},
                last_game_start=1,
                out_of_sync=True,
                now_func=lambda: 11,
            ),
        ),
        LobbyJoinEvent("Player4", player_count=2, player_cap=16),
        create_controller(
            game_ended_event_set=True,
            state=create_state(lobby_players={OWN_USERNAME}, in_queue=True),
        ),
        True,
    ),
    (
        "tabcap read",
        create_controller(
            state=create_state(last_game_start=1, teams={"Player1": "red"})
        ),
        TabcapReadEvent(
            game_start=1, press_id=2, teams={"Player1": "blue", "Player2": "aqua"}
        ),
        create_controller(
            state=create_state(
                last_game_start=1, teams={"Player1": "blue", "Player2": "aqua"}
            )
        ),
        True,
    ),
    (
        "requeue from a duel: bedwars stats do not change",
        create_controller(
            autowho_event_set=True,
            state=create_state(
                last_game_start=1, bedwars_duel="regular", now_func=lambda: 11
            ),
        ),
        LobbyLeaveEvent("Player4"),
        create_controller(
            state=create_state(lobby_players={OWN_USERNAME}, in_queue=True)
        ),
        True,
    ),
    *(
        (
            f"late {type(event).__name__} right after the game start is ignored",
            create_controller(
                autowho_event_set=True,
                state=create_state(last_game_start=1, now_func=lambda: 10.9),
            ),
            event,
            create_controller(
                autowho_event_set=True, state=create_state(last_game_start=1)
            ),
            False,
        )
        for event in (
            LobbyJoinEvent("Player4", player_count=16, player_cap=16),
            LobbyLeaveEvent("Player4"),
        )
    ),
    (
        "tabcap read from an old game",
        create_controller(state=create_state(last_game_start=2)),
        TabcapReadEvent(game_start=1, press_id=2, teams={"Player1": "red"}),
        create_controller(state=create_state(last_game_start=2)),
        False,
    ),
    (
        "tabcap read with no teams",
        create_controller(state=create_state(last_game_start=1)),
        TabcapReadEvent(game_start=1, press_id=2, teams={}),
        create_controller(state=create_state(last_game_start=1)),
        False,
    ),
    (
        "tabcap clean read sets the lobby",
        create_controller(
            state=create_state(
                lobby_players={"Player1"}, last_game_start=1, out_of_sync=True
            )
        ),
        TabcapReadEvent(
            game_start=1,
            press_id=2,
            teams={"Player2": "red"},
            players={"Player2": "red", "Player3": None},
            unread=0,
        ),
        create_controller(
            state=create_state(
                lobby_players={"Player2", "Player3"},
                last_game_start=1,
                teams={"Player2": "red"},
                tab_only={"Player2", "Player3"},
            )
        ),
        True,
    ),
    (
        "tabcap read with unread rows keeps a new name pending",
        create_controller(state=create_state(last_game_start=1)),
        TabcapReadEvent(
            game_start=1,
            press_id=2,
            teams={"Player2": "red"},
            players={"Player2": "red"},
            unread=1,
        ),
        create_controller(
            state=create_state(
                last_game_start=1, teams={"Player2": "red"}, tab_pending={"Player2": 2}
            )
        ),
        True,
    ),
    (
        "tabcap does not add players when the setting is off",
        create_controller(
            settings=make_settings(tabcap_add_players=False),
            state=create_state(last_game_start=1, out_of_sync=True),
        ),
        TabcapReadEvent(
            game_start=1,
            press_id=2,
            teams={"Player2": "red"},
            players={"Player2": "red"},
            unread=0,
        ),
        create_controller(
            settings=make_settings(tabcap_add_players=False),
            state=create_state(
                last_game_start=1, out_of_sync=True, teams={"Player2": "red"}
            ),
        ),
        True,
    ),
)

process_event_test_ids = [test_case[0] for test_case in process_event_test_cases_base]
assert len(process_event_test_ids) == len(
    set(process_event_test_ids)
), "Test ids should be unique"

process_event_test_cases = [
    test_case[1:] for test_case in process_event_test_cases_base
]


@pytest.mark.parametrize(
    "initial_controller, event, target_controller, redraw",
    process_event_test_cases,
    ids=process_event_test_ids,
)
def test_process_event(
    initial_controller: OverlayController,
    event: Event,
    target_controller: OverlayController,
    redraw: bool,
) -> None:
    """Assert that process_event functions properly"""
    initial_controller.state, will_redraw = process_event(initial_controller, event)

    new_controller = initial_controller
    assert_controllers_equal(new_controller, target_controller)
    assert will_redraw == redraw


GATED_CHAT_EVENTS: Final = (
    NewNicknameEvent("AmazingNick"),
    LobbySwapEvent(),
    LobbyJoinEvent("Player4", player_count=4, player_cap=8),
    LobbyLeaveEvent("Player3"),
    ChatMessageEvent("Player3", "hi"),
    LobbyListEvent(["Player4", "Player5"]),
    PartyAttachEvent("Player6"),
    PartyDetachEvent(),
    PartyJoinEvent(["Player6"]),
    PartyLeaveEvent(["Player2"]),
    BedwarsGameStartingSoonEvent(seconds=5),
    StartBedwarsGameEvent(is_bedwars_duel=False),
    BedwarsFinalKillEvent(dead_player="Player2", raw_message="Player2 died"),
    BedwarsDisconnectEvent("Player2"),
    BedwarsReconnectEvent("Player2"),
    EndBedwarsGameEvent(),
    BedwarsDuelTypeEvent("regular"),
    EndBedwarsDuelEvent(),
    WhisperCommandSetNickEvent(nick="AmazingNick", username="Player2"),
)


@pytest.mark.parametrize("server", (OTHER, SINGLEPLAYER))
@pytest.mark.parametrize("event", GATED_CHAT_EVENTS)
def test_process_event_gated(server: Server, event: Event) -> None:
    def make() -> OverlayController:
        return create_controller(
            wants_shown=True,
            state=create_dirty_state(server=server),
        )

    controller = make()
    controller.state, will_redraw = process_event(controller, event)

    assert_controllers_equal(controller, make())
    assert not will_redraw


@pytest.mark.parametrize(
    "server, only_activate_on_hypixel",
    (
        (HYPIXEL, True),
        (Server.from_host("localhost"), True),
        (Server.from_host("1.2.3.4"), True),
        (OTHER, False),
        (SINGLEPLAYER, False),
    ),
)
@pytest.mark.parametrize("event", GATED_CHAT_EVENTS)
def test_process_event_not_gated(
    server: Server, only_activate_on_hypixel: bool, event: Event
) -> None:
    """Chat events are processed the same as on an unknown server"""

    def make(server: Server | None) -> OverlayController:
        return create_controller(
            settings=make_settings(only_activate_on_hypixel=only_activate_on_hypixel),
            wants_shown=True,
            state=create_dirty_state(server=server),
        )

    with (
        unittest.mock.patch("prism.overlay.process_event.set_nickname"),
        unittest.mock.patch("prism.overlay.process_event.bedwars_game_ended"),
    ):
        controller = make(server)
        controller.state, will_redraw = process_event(controller, event)

        unknown_controller = make(None)
        unknown_controller.state, unknown_will_redraw = process_event(
            unknown_controller, event
        )

    assert controller.state == replace(unknown_controller.state, server=server)
    assert controller.wants_shown == unknown_controller.wants_shown
    assert will_redraw == unknown_will_redraw


def test_fast_forward_state_other_server() -> None:
    # Real excerpt from a bedwarspractice.club session
    controller = create_controller(state=create_state(own_username=None))
    fast_forward_state(
        controller,
        (
            "[09:56:08] [Client thread/INFO]: Setting user: OwnUsername",
            "[09:56:25] [5zig Netty Bootstrap/INFO]: Connecting to 5zig.net:28499",
            "[09:56:54] [Client thread/INFO]: Connecting to bedwarspractice.club, 25565",  # noqa: E501
        ),
    )
    assert controller.state == create_state(server=OTHER)

    controller.wants_shown = True
    # Parses as a lobby swap, which would reset wants_shown if not gated
    fast_forward_state(
        controller,
        ("[09:57:12] [Client thread/INFO]: [CHAT] Sending you to your technique!",),
    )
    assert controller.state == create_state(server=OTHER)
    assert controller.wants_shown is True


def test_fast_forward_state_rejoin_game() -> None:
    # Real excerpt of rejoining a game in progress. The in-game state is artificial
    in_game_state = create_state(
        lobby_players={OWN_USERNAME, "Player1", "Player2"},
        last_game_start=1.0,
        server=HYPIXEL,
    )
    controller = create_controller(state=in_game_state)
    fast_forward_state(
        controller,
        (
            "[15:09:40] [Client thread/INFO]: [CHAT] Player1 was killed by Player2.",
            "[15:09:46] [Client thread/INFO]: Connecting to mc.hypixel.net, 25565",
            "[15:09:49] [Client thread/INFO]: [CHAT]                                      ",  # noqa: E501
            "[15:09:49] [Client thread/INFO]: [CHAT]        ",
            "[15:09:49] [Client thread/INFO]: [CHAT] To leave Bed Wars, type /lobby",
            "[15:09:49] [Client thread/INFO]: [CHAT] OwnUsername reconnected.",
            "[15:09:49] [Client thread/INFO]: [CHAT] OwnUsername fell into the void.",
            "[15:09:49] [Client thread/INFO]: [CHAT] You will respawn in 5 seconds!",
        ),
    )
    assert controller.state == in_game_state


@pytest.mark.parametrize(
    "event",
    (
        NewNicknameEvent("AmazingNick"),
        WhisperCommandSetNickEvent(nick="AmazingNick", username="MyIGN"),
    ),
)
def test_process_event_set_nickname(event: Event) -> None:
    """Assert that set_nickname is called properly"""
    username = "MyIGN"
    nick = "AmazingNick"

    controller = create_controller(state=create_state(own_username=username))

    with unittest.mock.patch(
        "prism.overlay.process_event.set_nickname"
    ) as patched_set_nickname:
        new_state, will_redraw = process_event(controller, event)

    patched_set_nickname.assert_called_once_with(
        nick=nick, username=username, controller=controller
    )
    assert not will_redraw  # set_nickname sets redraw_flag


def test_process_event_bedwars_game_ended() -> None:
    """
    Assert that bedwars_game_ended is called when EndBedwarsGameEvent is received
    """
    controller = create_controller()

    with unittest.mock.patch(
        "prism.overlay.process_event.bedwars_game_ended"
    ) as patched_bedwars_game_ended:
        new_state, will_redraw = process_event(controller, EndBedwarsGameEvent())

    patched_bedwars_game_ended.assert_called_once()

    # The overlay will redraw after the lobby has been cleared, not causing any
    # additional stats requests due to the cache clear.
    assert will_redraw


CHAT = "[Info: 2021-11-29 22:17:40.417869567: GameCallbacks.cpp(162)] Game/net.minecraft.client.gui.GuiNewChat (Client thread) Info [CHAT] "  # noqa: E501
INFO = "[Info: 2021-11-29 23:26:26.372869411: GameCallbacks.cpp(162)] Game/net.minecraft.client.Minecraft (Client thread) Info "  # noqa: E501

BEDWARS_DUELS_LOGLINES: Final = (
    f"{CHAT}Sending you to mini79AE!",
    f"{CHAT}       ",
    f"{CHAT}Me has joined (1/2)!",
    f"{CHAT}nAbhWHkw has joined (2/2)!",
    f"{CHAT}The game starts in 5 seconds!",
    f"{CHAT}The game starts in 4 seconds!",
    f"{CHAT}The game starts in 3 seconds!",
    f"{CHAT}The game starts in 2 seconds!",
    f"{CHAT}The game starts in 1 second!",
    f"{CHAT}▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",  # noqa: E501
    f"{CHAT}                             Bed Wars Duels",
    f"{CHAT}",
    f"{CHAT}      Protect your bed and destroy the enemy bed.",
    f"{CHAT}         Upgrade yourself by collecting Iron, Gold,",
    f"{CHAT}    Emerald and Diamond from generators to access",
    f"{CHAT}                          powerful upgrades.",
    f"{CHAT}",
    f"{CHAT}▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",  # noqa: E501
    f"{CHAT}You purchased Ladder",
    f"{CHAT}You purchased Wool",
    f"{CHAT}You purchased Wool",
    f"{CHAT}You purchased Wool",
    f"{CHAT}You purchased Wool",
    f"{CHAT}You purchased Wool",
    f"{CHAT}You don't have enough Iron! Need 1 more!",
    f"{CHAT}You don't have enough Iron! Need 1 more!",
    f"{CHAT}You don't have enough Iron! Need 1 more!",
    f"{CHAT}+12 tokens! (Time Played)",
    f"{CHAT}Player1 fell into the void.",
    f"{CHAT}If you get disconnected use /rejoin to join back in the game.",
    f"{CHAT}You purchased Wooden Pickaxe (Efficiency I)",
    f"{CHAT}You purchased Wooden Axe (Efficiency I)",
    f"{CHAT}You purchased Permanent Shears",
    f"{CHAT}You purchased Wool",
    f"{CHAT}You purchased Wool",
    f"{CHAT}+12 tokens! (Time Played)",
    f"{CHAT}",
    f"{CHAT}BED DESTRUCTION > Blue Bed was destroyed by Me!",
    f"{CHAT}",
    f"{CHAT}+24 tokens! (Bed Destroyed)",
    f"{CHAT}Player1 was knocked into the void by Me. FINAL KILL!",
    f"{CHAT}+4 Diamonds",
    f"{CHAT}Tokens just earned DOUBLED as a Guild Level Reward!",
    f"{CHAT}+12 tokens! (Final Kill)",
    f"{CHAT}▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",  # noqa: E501
    f"{CHAT}                         BedWars Duel - 01:57",
    f"{CHAT}",
    f"{CHAT}                   [MVP+] Me WINNER!  Player1",
    f"{CHAT}",
    f"{CHAT}                       13❤ - Damage Dealt - 6❤",
    f"{CHAT}                   33.3% - Melee Accuracy - 15.4%",
    f"{CHAT}                        88 - Blocks Placed - 24",
    f"{CHAT}                 3❤ - Health Regenerated - 0.5❤",
    f"{CHAT}§f                §e§lClick to view Player1's Inventory",
    f"{CHAT}",
    f"{CHAT}▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",  # noqa: E501
    f"{CHAT}",
    f"{CHAT}TEAM ELIMINATED > Blue Team has been eliminated!",
    f"{CHAT}",
    f"{CHAT}You were a player and a spectator, you are now a spectator.",
    f"{CHAT}§a§l▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",  # noqa: E501
    f"{CHAT}",
    f"{CHAT}YOU WON! Want to play again? CLICK HERE! ",
    f"{CHAT}",
)

BEDWARS_RUSH_DUELS_LOGLINES: Final = (
    f"{CHAT}Sending you to mini97BA!",
    f"{CHAT}       ",
    # The opponent was already in the lobby
    f"{CHAT}Me has joined (2/2)!",
    f"{CHAT}The game starts in 5 seconds!",
    f"{CHAT}The game starts in 4 seconds!",
    f"{CHAT}The game starts in 3 seconds!",
    f"{CHAT}The game starts in 2 seconds!",
    f"{CHAT}The game starts in 1 second!",
    f"{CHAT}▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",  # noqa: E501
    f"{CHAT}                             Bed Wars Duels",
    f"{CHAT}",
    f"{CHAT}     Destroy the enemy bed and then eliminate them!",
    f"{CHAT}",
    f"{CHAT}▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",  # noqa: E501
    f"{CHAT}",
    f"{CHAT}Player2 fell into the void.",
    f"{CHAT}Build height limit reached!",
    f"{CHAT}Me fell into the void.",
    f"{CHAT}You will respawn in 4 seconds!",
    f"{CHAT}You will respawn in 3 seconds!",
    f"{CHAT}You will respawn in 2 seconds!",
    f"{CHAT}You will respawn in 1 second!",
    f"{CHAT}You have respawned!",
    f"{CHAT}Player2 was knocked into the void by Me.",
    f"{CHAT}Me was knocked into the void by Player2.",
    f"{CHAT}You will respawn in 4 seconds!",
    f"{CHAT}You will respawn in 3 seconds!",
    f"{CHAT}You will respawn in 2 seconds!",
    f"{CHAT}You will respawn in 1 second!",
    f"{CHAT}You have respawned!",
    f"{CHAT}Tokens just earned DOUBLED as a Guild Level Reward!",
    f"{CHAT}+24 tokens! (Time Played)",
    f"{CHAT}Player2 was knocked into the void by Me.",
    f"{CHAT}If you get disconnected use /rejoin to join back in the game.",
    f"{CHAT}Player2 was knocked off a cliff by Me.",
    f"{CHAT}",
    f"{CHAT}BED DESTRUCTION > Blue Bed was destroyed by Me!",
    f"{CHAT}",
    f"{CHAT}+24 tokens! (Bed Destroyed)",
    f"{CHAT}Me was killed by Player2.",
    f"{CHAT}You will respawn in 4 seconds!",
    f"{CHAT}You will respawn in 3 seconds!",
    f"{CHAT}You will respawn in 2 seconds!",
    f"{CHAT}You will respawn in 1 second!",
    f"{CHAT}You have respawned!",
    f"{CHAT}Build height limit reached!",
    f"{CHAT}Build height limit reached!",
    f"{CHAT}Build height limit reached!",
    f"{CHAT}Player2 was knocked into the void by Me. FINAL KILL!",
    f"{CHAT}+6 tokens! (Final Kill)",
    f"{CHAT}▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",  # noqa: E501
    f"{CHAT}                         BedWars Duel - 01:21",
    f"{CHAT}",
    f"{CHAT}              [MVP+] Me WINNER!  [VIP] Player2",
    f"{CHAT}",
    f"{CHAT}                      33❤ - Damage Dealt - 28❤",
    f"{CHAT}                    30% - Melee Accuracy - 31.8%",
    f"{CHAT}                        59 - Blocks Placed - 66",
    f"{CHAT}                 3.5❤ - Health Regenerated - 1❤",
    f"{CHAT}§f              §e§lClick to view Player2's Inventory",
    f"{CHAT}",
    f"{CHAT}▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",  # noqa: E501
    f"{CHAT}",
    f"{CHAT}TEAM ELIMINATED > Blue Team has been eliminated!",
    f"{CHAT}",
    f"{CHAT}§a[VIP] Player2§f: gg",
    f"{CHAT}You were a player and a spectator, you are now a spectator.",
    f"{CHAT}§a§l▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",  # noqa: E501
    f"{CHAT}",
    f"{CHAT}YOU WON! Want to play again? CLICK HERE! ",
    f"{CHAT}",
    f"{CHAT}§aThis game has been recorded. §6Click here to watch the Replay!",
)

# Bed Wars Rush Duels with /who at the start, lost
BEDWARS_RUSH_DUELS_WHO_LOSS_LOGLINES: Final = (
    f"{CHAT}Sending you to mini6DV!",
    f"{CHAT}       ",
    f"{CHAT}Me has joined (2/2)!",
    f"{CHAT}The game starts in 5 seconds!",
    f"{CHAT}The game starts in 4 seconds!",
    f"{CHAT}The game starts in 3 seconds!",
    f"{CHAT}The game starts in 2 seconds!",
    f"{CHAT}The game starts in 1 second!",
    f"{CHAT}▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",  # noqa: E501
    f"{CHAT}                             Bed Wars Duels",
    f"{CHAT}",
    f"{CHAT}     Destroy the enemy bed and then eliminate them!",
    f"{CHAT}",
    f"{CHAT}▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",  # noqa: E501
    f"{CHAT}",
    f"{CHAT}ONLINE: Player3, Me",
    f"{CHAT}Player3 fell into the void.",
    f"{CHAT}Me was killed by Player3.",
    f"{CHAT}You will respawn in 4 seconds!",
    f"{CHAT}You will respawn in 3 seconds!",
    f"{CHAT}You will respawn in 2 seconds!",
    f"{CHAT}+12 tokens! (Time Played)",
    f"{CHAT}You will respawn in 1 second!",
    f"{CHAT}You have respawned!",
    f"{CHAT}Me was killed by Player3.",
    f"{CHAT}You will respawn in 4 seconds!",
    f"{CHAT}You will respawn in 3 seconds!",
    f"{CHAT}If you get disconnected use /rejoin to join back in the game.",
    f"{CHAT}You will respawn in 2 seconds!",
    f"{CHAT}You will respawn in 1 second!",
    f"{CHAT}You have respawned!",
    f"{CHAT}Me was killed by Player3.",
    f"{CHAT}You will respawn in 4 seconds!",
    f"{CHAT}You will respawn in 3 seconds!",
    f"{CHAT}You will respawn in 2 seconds!",
    f"{CHAT}You will respawn in 1 second!",
    f"{CHAT}You have respawned!",
    f"{CHAT}",
    f"{CHAT}BED DESTRUCTION > Your Bed was destroyed by Player3!",
    f"{CHAT}",
    f"{CHAT}Player3 was knocked into the void by Me.",
    f"{CHAT}Me was knocked into the void by Player3. FINAL KILL!",
    f"{CHAT}You have been eliminated!",
    f"{CHAT}▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",  # noqa: E501
    f"{CHAT}                         BedWars Duel - 01:11",
    f"{CHAT}",
    f"{CHAT}                 [MVP+] Me   Player3 WINNER!",
    f"{CHAT}",
    f"{CHAT}                      16❤ - Damage Dealt - 65❤",
    f"{CHAT}                    9.3% - Melee Accuracy - 27.1%",
    f"{CHAT}                        42 - Blocks Placed - 54",
    f"{CHAT}                  2❤ - Health Regenerated - 2❤",
    f"{CHAT}§f              §e§lClick to view Player3's Inventory",
    f"{CHAT}",
    f"{CHAT}▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",  # noqa: E501
    f"{CHAT}",
    f"{CHAT}TEAM ELIMINATED > Blue Team has been eliminated!",
    f"{CHAT}",
    f"{CHAT}§a§l▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",  # noqa: E501
    f"{CHAT}§7Player3§7: gg",
    f"{CHAT}§aThis game has been recorded. §6Click here to watch the Replay!",
    f"{CHAT}+25 Karma!",
    f"{CHAT}[MVP+] Me: gg",
)


def before_duel_end(loglines: tuple[str, ...]) -> tuple[str, ...]:
    """Return the loglines before the end of the duel"""
    end_index = next(i for i, line in enumerate(loglines) if "BedWars Duel - " in line)
    return loglines[:end_index]


FAST_FORWARD_STATE_CASES: Final = (
    (
        create_controller(state=create_state(own_username=None)),
        (
            f"{INFO}Setting user: Me",
            f"{CHAT}Party Moderators: Player1 ● [MVP+] Player2 ● ",
            f"{CHAT}XAjvE94RD7vM has joined (1/16)!",
            f"{CHAT}MCvlmdrj has joined (2/16)!",
            f"{CHAT}hhSWoTBsCEubb4 has joined (3/16)!",
            f"{CHAT}DH0Jtkt0d has joined (4/16)!",
            f"{CHAT}[MVP+] Player1: hows ur day?",
        ),
        create_controller(
            state=create_state(
                own_username="Me",
                party_members={"Me", "Player1", "Player2"},
                lobby_players={"Me", "Player1", "Player2", "Player1"},
                in_queue=True,
            )
        ),
    ),
    (
        # Excerpt from new multiver lunar logfile
        create_controller(state=create_state(own_username=None)),
        (
            "[16:54:00] [Client thread/INFO]: Setting user: Player595",  # Strange
            "[16:54:00] [Client thread/INFO]: (Session ID is token:0:Player595)",
            "[16:54:12] [Client thread/INFO]: [LC Accounts] Loaded content for [YourIGN] Token IAT",  # noqa: E501
            "[16:54:12] [Client thread/INFO]: [LC Accounts] Starting Refreshing YourIGN with -4241459972ms till expired (Valid: false).",  # noqa: E501
            "[16:54:15] [Client thread/INFO]: [LC Accounts] Finishing Refreshing YourIGN (Valid: true).",  # noqa: E501
            "[16:54:15] [Client thread/INFO]: [LC Accounts] Logging into account YourIGN ",  # noqa: E501
            "[16:54:15] [Client thread/INFO]: [LC] Setting user: YourIGN",
            "[16:54:15] [Client thread/INFO]: [LC Accounts] Able to login YourIGN",
            "[16:54:17] [WebSocketConnectReadThread-73/INFO]: [LC Assets] Connection established as YourIGN",  # noqa: E501
            "[16:54:59] [Client thread/INFO]: Connecting to mc.hypixel.net, 25565",
            "[16:55:01] [Client thread/INFO]: [CHAT]                                      ",  # noqa: E501
            "[16:55:01] [Client thread/INFO]: [CHAT]                          ",
            "[16:55:01] [Client thread/INFO]: [CHAT] --------------  Guild: Message Of The Day  --------------",  # noqa: E501
        ),
        create_controller(state=create_state(own_username="YourIGN", server=HYPIXEL)),
    ),
    (
        # Ensure game starts in lucky blocks
        create_controller(
            state=create_state(
                now_func=lambda: 1.5,
                in_queue=True,
                lobby_players={
                    "OwnUsername",
                    "2",
                    "3",
                    "4",
                    "5",
                    "6",
                    "7",
                    "8",
                    "9",
                    "10",
                    "11",
                    "12",
                    "13",
                    "14",
                    "15",
                },
            )
        ),
        (
            "[16:12:39] [Client thread/INFO]: [CHAT] ObqbE8fS has joined (16/16)!",  # noqa: E501
            "[16:12:40] [Client thread/INFO]: [CHAT] ▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",  # noqa: E501
            "[16:12:40] [Client thread/INFO]: [CHAT]                        Bed Wars Lucky Blocks",  # noqa: E501
            "[16:12:40] [Client thread/INFO]: [CHAT] ",
            "[16:12:40] [Client thread/INFO]: [CHAT]     Collect Lucky Blocks from resource generators",  # noqa: E501
            "[16:12:40] [Client thread/INFO]: [CHAT]        to receive random loot! Break them to reveal",  # noqa: E501
            "[16:12:40] [Client thread/INFO]: [CHAT]                              their contents!",  # noqa: E501
            "[16:12:40] [Client thread/INFO]: [CHAT] ",
            "[16:12:40] [Client thread/INFO]: [CHAT] ▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",  # noqa: E501
        ),
        create_controller(
            autowho_event_set=True,
            state=create_state(
                last_game_start=1.5,
                in_queue=False,
                out_of_sync=True,
                lobby_players={
                    "OwnUsername",
                    "2",
                    "3",
                    "4",
                    "5",
                    "6",
                    "7",
                    "8",
                    "9",
                    "10",
                    "11",
                    "12",
                    "13",
                    "14",
                    "15",
                },
            ),
        ),
    ),
    (
        create_controller(state=create_state(own_username=None)),
        (
            f"{INFO}Setting user: Me",
            f"{CHAT}Party Moderators: Player1 ● [MVP+] Player2 ● ",
            f"{CHAT}IL7pCI has joined (1/12)!",
            f"{CHAT}AjR1XhdMEqf06k has joined (2/12)!",
            f"{CHAT}0KFTnl has joined (3/12)!",
            f"{CHAT}WSmZb1XNM has joined (4/12)!",
            f"{CHAT}NMSP1Ml0 has joined (5/12)!",
            f"{CHAT}hGYMEkWjDb42I has joined (6/12)!",
            f"{CHAT}F3S2iUH2mbuBxH has joined (7/12)!",
            f"{CHAT}pOUkBao1Cl has joined (8/12)!",
            f"{CHAT}§7Someone1§7: any1 wanna party?",
            f"{CHAT}GZlkCqQPa3UKH8 has joined (9/12)!",
            f"{CHAT}GUidHWzaN91VGk has joined (10/12)!",
            f"{CHAT}t2jcO9qz has joined (11/12)!",
            f"{CHAT}ygIvIo has joined (12/12)!",
            f"{CHAT}▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",  # noqa: E501
            f"{CHAT}                                  Bed Wars",
            f"{CHAT}",
            f"{CHAT}     Protect your bed and destroy the enemy beds.",
            f"{CHAT}      Upgrade yourself and your team by collecting",
            f"{CHAT}    Iron, Gold, Emerald and Diamond from generators",
            f"{CHAT}                  to access powerful upgrades.",
            f"{CHAT}",
            f"{CHAT}▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",  # noqa: E501
            f"{CHAT}Someone1 was killed by Player1. FINAL KILL!",
            f"{CHAT}ONLINE: Player100, Player200, Me, Player400, Player500, Player600, Player700, Player800, Player900, Player1000, Player1100, Player1200",  # noqa: E501
            f"{CHAT}▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",  # noqa: E501
            f"{CHAT}                                  Bed Wars",
            f"{CHAT}",
            f"{CHAT}                          Pink - [MVP+] Me",
            f"{CHAT}",
            f"{CHAT}                   1st Killer - [MVP+] Me - 7",
            f"{CHAT}               2nd Killer - [MVP+] Player200 - 3",
            f"{CHAT}                 3rd Killer - [MVP+] Someone1 - 3",
            f"{CHAT}",
            f"{CHAT}▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",  # noqa: E501
            f"{CHAT}+37 coins! (Win)",
            f"{CHAT}+50 Bed Wars Experience (Position Bonus)",
            f"{CHAT}The game starts in 1 seconds!",
            f"{CHAT}▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",  # noqa: E501
            f"{CHAT}                                  Bed Wars",
            f"{CHAT}",
            f"{CHAT}     Protect your bed and destroy the enemy beds.",
            f"{CHAT}      Upgrade yourself and your team by collecting",
            f"{CHAT}    Iron, Gold, Emerald and Diamond from generators",
            f"{CHAT}                  to access powerful upgrades.",
            f"{CHAT}",
            f"{CHAT}▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",  # noqa: E501
            f"{CHAT}ONLINE: Player1, Player2, Me, Player4, Player5, Player6, Player7, Player8, Player9, Player10, Player11, Player12",  # noqa: E501
        ),
        create_controller(
            game_ended_event_set=True,
            autowho_event_set=True,
            state=create_state(
                own_username="Me",
                party_members={"Me", "Player1", "Player2"},
                lobby_players={
                    "Me",
                    "Player1",
                    "Player2",
                    "Player4",
                    "Player5",
                    "Player6",
                    "Player7",
                    "Player8",
                    "Player9",
                    "Player10",
                    "Player11",
                    "Player12",
                },
                last_game_start=0,
                in_queue=False,
                who_in_game=True,
            ),
        ),
    ),
    (
        create_controller(state=create_state(own_username=None)),
        (
            f"{INFO}Setting user: MYIGN",
            f"{CHAT}ONLINE: Player1, Player2, MYIGN, Player4",
            f"{CHAT}Of6neF has joined (4/12)!",
        ),
        # Old log: /who in the queue guesses a game, and the join leaves it
        create_controller(
            game_ended_event_set=True,
            state=create_state(
                own_username="MYIGN", lobby_players={"MYIGN"}, in_queue=True
            ),
        ),
    ),
    (
        create_controller(state=create_state(own_username=None)),
        (
            f"{INFO}Setting user: Me",
            f"{CHAT}ONLINE: Player1, Player2, Me, Player4",
            f"{CHAT}EIfDv has joined (4/12)!",
        ),
        create_controller(
            game_ended_event_set=True,
            state=create_state(own_username="Me", lobby_players={"Me"}, in_queue=True),
        ),
    ),
    (
        create_controller(wants_shown=True),
        (
            f"{INFO}Setting user: Me",
            f"{CHAT}Party Moderators: Teammate1 ● [MVP+] Teammate2 ● ",
            f"{CHAT}gWpaeB2pjU4pu5 has joined (1/12)!",
            f"{CHAT}jzYOXLjWBDmds4 has joined (2/12)!",
            f"{CHAT}1xNyc has joined (3/12)!",
            f"{CHAT}TJYv has joined (4/12)!",
            f"{CHAT}dDlSuj has joined (5/12)!",
            f"{CHAT}GHsw8HrKf has joined (6/12)!",
            f"{CHAT}6Ty0CVMl4llLl7 has joined (7/12)!",
            f"{CHAT}4c9buS0oDKCo has joined (8/12)!",
            f"{CHAT}§7Someone1§7: any1 wanna party?",
            f"{CHAT}Eq1NdJ6 has joined (9/12)!",
            f"{CHAT}ULCU0ovR has joined (10/12)!",
            f"{CHAT}t4R67KT has joined (11/12)!",
            f"{CHAT}6m0uKCGuo0i has joined (12/12)!",
            f"{CHAT}▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",  # noqa: E501
            f"{CHAT}                                  Bed Wars",
            f"{CHAT}",
            f"{CHAT}     Protect your bed and destroy the enemy beds.",
            f"{CHAT}      Upgrade yourself and your team by collecting",
            f"{CHAT}    Iron, Gold, Emerald and Diamond from generators",
            f"{CHAT}                  to access powerful upgrades.",
            f"{CHAT}",
            f"{CHAT}▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",  # noqa: E501
            f"{CHAT}Someone0 was killed by Player1. FINAL KILL!",
            f"{CHAT}Someone1 disconnected.",
            f"{CHAT}Someone2 disconnected.",
            f"{CHAT}Someone3 disconnected.",
            f"{CHAT}Someone4 disconnected.",
            f"{CHAT}Someone5 disconnected.",
            f"{CHAT}Someone6 disconnected.",
            f"{CHAT}Someone7 disconnected.",
            f"{CHAT}Someone1 reconnected.",
            f"{CHAT}Someone2 reconnected.",
            f"{CHAT}Someone3 reconnected.",
            f"{CHAT}Someone8 disconnected.",
            f"{CHAT}Player1 disconnected.",
            f"{CHAT}Teammate2 disconnected.",
        ),
        create_controller(
            autowho_event_set=True,
            state=create_state(
                own_username="Me",
                party_members={"Teammate1", "Teammate2", "Me"},
                lobby_players={
                    "Me",
                    "Teammate1",
                    "Teammate2",
                    "Someone0",
                    "Someone1",
                    "Someone2",
                    "Someone3",
                    "Someone4",
                    "Someone5",
                    "Someone6",
                    "Someone7",
                    "Someone8",
                    "Player1",
                },
                alive_players={"Me", "Teammate1", "Someone1", "Someone2", "Someone3"},
                last_game_start=0,
                out_of_sync=True,
                in_queue=False,
            ),
        ),
    ),
    (
        # Disconnect right before game starts, then rejoin
        create_controller(state=create_state(in_queue=True)),
        (
            f"{CHAT}ONLINE: Player1, Player2, Player3, Player4, Player5, Player6, Player7, OwnUsername",  # noqa: E501
            f"{CHAT}The game starts in 5 seconds!",
            f"{CHAT}The game starts in 4 seconds!",
            f"{CHAT}The game starts in 3 seconds!",
            f"{CHAT}The game starts in 2 seconds!",
            f"{CHAT}The game starts in 1 second!",
            f"{CHAT}                                     ",
            f"{CHAT}                         ",
            f"{CHAT}Sending you to mini10AR!",
        ),
        create_controller(),  # TODO: Keep the lobby?
    ),
    (
        # Disconnect during the game, then rejoin
        create_controller(state=create_state(in_queue=True)),
        (
            f"{CHAT}ONLINE: Player1, Player2, Player3, Player4, Player5, Player6, Player7, OwnUsername",  # noqa: E501
            f"{CHAT}The game starts in 5 seconds!",
            f"{CHAT}The game starts in 4 seconds!",
            f"{CHAT}The game starts in 3 seconds!",
            f"{CHAT}The game starts in 2 seconds!",
            f"{CHAT}The game starts in 1 second!",
            f"{CHAT}▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",  # noqa: E501
            f"{CHAT}                                  Bed Wars",
            f"{CHAT}",
            f"{CHAT}     Protect your bed and destroy the enemy beds.",
            f"{CHAT}      Upgrade yourself and your team by collecting",
            f"{CHAT}    Iron, Gold, Emerald and Diamond from generators",
            f"{CHAT}                  to access powerful upgrades.",
            f"{CHAT}",
            f"{CHAT}▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",  # noqa: E501
            f"{CHAT}                                     ",
            f"{CHAT}                         ",
            f"{CHAT}Sending you to mini10AR!",
        ),
        create_controller(),  # TODO: Keep the lobby?
    ),
    (
        create_controller(
            state=create_state(
                lobby_players={"OwnUsername", "Player1", "Player2"},
                alive_players={"OwnUsername", "Player2"},
                in_queue=False,
            ),
            wants_shown=True,
        ),
        (
            f"{CHAT}ONLINE: OwnUsername, Player2",
            f"{CHAT}Player2 was killed by OwnUsername. FINAL KILL!",
            f"{CHAT}▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",  # noqa: E501
            f"{CHAT}                                  Bed Wars",
            f"{CHAT}",
            f"{CHAT}                          Pink - [MVP+] Me",
            f"{CHAT}",
            f"{CHAT}                   1st Killer - [MVP+] Me - 7",
            f"{CHAT}               2nd Killer - [MVP+] Player2 - 3",
            f"{CHAT}                 3rd Killer - [MVP+] Someone3 - 3",
            f"{CHAT}",
            f"{CHAT}▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",  # noqa: E501
            f"{CHAT}lV4Za9p has joined (1/12)!",
        ),
        create_controller(
            state=create_state(in_queue=True, lobby_players={OWN_USERNAME}),
            game_ended_event_set=True,
            wants_shown=None,
        ),
    ),
    # Don't set in_queue in sumo
    (
        create_controller(state=create_state(in_queue=False)),
        (
            f"{CHAT}wm3EcJCi has joined (1/2)!",
            f"{CHAT}LCvmX8z has joined (2/2)!",
        ),
        create_controller(state=create_state(in_queue=False)),
    ),
    (
        create_controller(state=create_state(in_queue=False)),
        (
            f"{CHAT}wm3EcJCi has joined (1/2)!",
            f"{CHAT}LCvmX8z has joined (2/2)!",
            f"{CHAT}The game starts in 5 seconds!",
            f"{CHAT}The game starts in 4 seconds!",
            f"{CHAT}The game starts in 3 seconds!",
            f"{CHAT}The game starts in 2 seconds!",
            f"{CHAT}The game starts in 1 second!",
            f"{CHAT}Your party was split for balancing purposes.",
        ),
        create_controller(state=create_state(in_queue=False)),
    ),
    (
        create_controller(state=create_state(in_queue=False)),
        (
            f"{CHAT}wm3EcJCi has joined (1/2)!",
            f"{CHAT}LCvmX8z has joined (2/2)!",
            f"{CHAT}The game starts in 5 seconds!",
            f"{CHAT}The game starts in 4 seconds!",
            f"{CHAT}The game starts in 3 seconds!",
            f"{CHAT}The game starts in 2 seconds!",
            f"{CHAT}The game starts in 1 second!",
            f"{CHAT}Your party was split for balancing purposes.",
            f"{CHAT}▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",
            f"{CHAT}                                 Sumo Duel",
            f"{CHAT}",
            f"{CHAT}                     Eliminate your opponents!",
            f"{CHAT}",
            f"{CHAT}                         Opponent: [MVP+] iCiara",
            f"{CHAT}",
            f"{CHAT}▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",
            f"{CHAT}No stats will be affected in this round!",
            f"{CHAT}iCiara was killed by Skydeaf.",
            f"{CHAT}▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",
            f"{CHAT}                           Sumo Duel - 00:06",
            f"{CHAT}",
            f"{CHAT}                 [VIP] Skydeaf WINNER!  [MVP+] iCiara",
            f"{CHAT}",
            f"{CHAT}                     50% - Melee Accuracy - 40%",
            f"{CHAT}",
            f"{CHAT}▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",
            f"{CHAT}[GAME] [VIP] Skydeaf: gg",
            f"{CHAT}§7[SPECTATOR] §4§6✫ §4§lSumo Legend§r §b[MVP§f+§b] iCiara§f: gg",
            f"{CHAT}+10 Karma!",
            f"{CHAT}Your stats did not change because you dueled someone in your party!",  # noqa: E501
            f"{CHAT}Sending you to mini37CP!",
        ),
        create_controller(state=create_state(in_queue=False)),
    ),
    # Bed Wars Duels: the end of the duel clears the state
    (
        create_controller(state=create_state(now_func=lambda: 2.5)),
        BEDWARS_DUELS_LOGLINES,
        create_controller(state=create_state()),
    ),
    (
        create_controller(state=create_state(now_func=lambda: 2.5)),
        before_duel_end(BEDWARS_DUELS_LOGLINES),
        create_controller(
            autowho_event_set=True,
            state=create_state(
                lobby_players={"Player1"},
                alive_players=set(),
                out_of_sync=True,
                last_game_start=2.5,
                bedwars_duel="regular",
            ),
        ),
    ),
    # Rush duels: never autowho
    (
        create_controller(state=create_state(now_func=lambda: 2.5)),
        BEDWARS_RUSH_DUELS_LOGLINES,
        create_controller(state=create_state()),
    ),
    (
        create_controller(state=create_state(now_func=lambda: 2.5)),
        before_duel_end(BEDWARS_RUSH_DUELS_LOGLINES),
        create_controller(
            state=create_state(
                lobby_players={"Player2"},
                alive_players=set(),
                out_of_sync=True,
                last_game_start=2.5,
                bedwars_duel="rush",
            ),
        ),
    ),
    # Rush duels with an early /who: not pinned
    (
        create_controller(state=create_state(now_func=lambda: 2.5)),
        BEDWARS_RUSH_DUELS_WHO_LOSS_LOGLINES,
        create_controller(state=create_state()),
    ),
    (
        create_controller(state=create_state(now_func=lambda: 2.5)),
        before_duel_end(BEDWARS_RUSH_DUELS_WHO_LOSS_LOGLINES),
        create_controller(
            state=create_state(
                lobby_players={"Me", "Player3"},
                alive_players={"Player3"},
                last_game_start=2.5,
                bedwars_duel="rush",
                who_in_game=True,
            ),
        ),
    ),
    (
        # Regular queue, start
        create_controller(state=create_state(now_func=lambda: 3.5)),
        (
            f"{CHAT}hhSWoTBsCEubb4 has joined (16/16)!",
            f"{CHAT}[MVP+] Player1: hows ur day?",
            f"{CHAT}[MVP+] Leaving: I'm going to leave",
            f"{CHAT}MCvlmdrj has quit!",
            f"{CHAT}The game starts in 1 second!",
            f"{CHAT}▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",  # noqa: E501
            f"{CHAT}                                  Bed Wars",
            f"{CHAT}",
            f"{CHAT}     Protect your bed and destroy the enemy beds.",
            f"{CHAT}      Upgrade yourself and your team by collecting",
            f"{CHAT}    Iron, Gold, Emerald and Diamond from generators",
            f"{CHAT}                  to access powerful upgrades.",
            f"{CHAT}",
            f"{CHAT}▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",  # noqa: E501
            f"{CHAT}[SHOUT] [RED] [VIP+] Player2: some chat message",
        ),
        create_controller(
            autowho_event_set=True,
            state=create_state(
                lobby_players={
                    OWN_USERNAME,
                    "Player1",
                    "Player2",
                    "Leaving",  # Still left in the lobby until user does /who
                },
                out_of_sync=True,
                last_game_start=3.5,
            ),
        ),
    ),
    (
        # Regular queue, start, end
        create_controller(state=create_state()),
        (
            f"{CHAT}hhSWoTBsCEubb4 has joined (16/16)!",
            f"{CHAT}[MVP+] Player1: hows ur day?",
            f"{CHAT}[MVP+] Leaving: I'm going to leave",
            f"{CHAT}MCvlmdrj has quit!",
            f"{CHAT}The game starts in 1 second!",
            f"{CHAT}▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",  # noqa: E501
            f"{CHAT}                                  Bed Wars",
            f"{CHAT}",
            f"{CHAT}     Protect your bed and destroy the enemy beds.",
            f"{CHAT}      Upgrade yourself and your team by collecting",
            f"{CHAT}    Iron, Gold, Emerald and Diamond from generators",
            f"{CHAT}                  to access powerful upgrades.",
            f"{CHAT}",
            f"{CHAT}▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",  # noqa: E501
            f"{CHAT}[SHOUT] [RED] [VIP+] Player2: some chat message",
            f"{CHAT}▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",  # noqa: E501
            f"{CHAT}                                  Bed Wars",
            f"{CHAT}",
            f"{CHAT}                          Pink - [MVP+] Me",
            f"{CHAT}",
            f"{CHAT}                   1st Killer - [MVP+] Me - 7",
            f"{CHAT}               2nd Killer - [MVP+] Player2 - 3",
            f"{CHAT}                 3rd Killer - [MVP+] Someone3 - 3",
            f"{CHAT}",
            f"{CHAT}▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",  # noqa: E501
        ),
        create_controller(
            state=create_state(),
            game_ended_event_set=True,
        ),
    ),
    (
        # Regular queue, start and /who
        create_controller(state=create_state(now_func=lambda: 1.5)),
        (
            f"{CHAT}hhSWoTBsCEubb4 has joined (16/16)!",
            f"{CHAT}[MVP+] Player2: hows ur day?",
            f"{CHAT}[MVP+] Leaving: I'm going to leave",
            f"{CHAT}MCvlmdrj has quit!",
            f"{CHAT}The game starts in 1 second!",
            f"{CHAT}▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",  # noqa: E501
            f"{CHAT}                                  Bed Wars",
            f"{CHAT}",
            f"{CHAT}     Protect your bed and destroy the enemy beds.",
            f"{CHAT}      Upgrade yourself and your team by collecting",
            f"{CHAT}    Iron, Gold, Emerald and Diamond from generators",
            f"{CHAT}                  to access powerful upgrades.",
            f"{CHAT}",
            f"{CHAT}▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",  # noqa: E501
            f"{CHAT}ONLINE: Player1, Player2, Player3, Player4, Player5, Player6, Player7, Player8, Player9, Player10, Player11, Player12, Player13, Player14, Player15",  # noqa: E501
            f"{CHAT}[SHOUT] [RED] [VIP+] Player2: some chat message",
        ),
        create_controller(
            autowho_event_set=True,
            state=create_state(
                lobby_players={
                    "Player1",
                    "Player2",
                    "Player3",
                    "Player4",
                    "Player5",
                    "Player6",
                    "Player7",
                    "Player8",
                    "Player9",
                    "Player10",
                    "Player11",
                    "Player12",
                    "Player13",
                    "Player14",
                    "Player15",
                },
                last_game_start=1.5,
                who_in_game=True,
            ),
        ),
    ),
    (
        # A late player joins right after the game start: still in the game
        create_controller(state=create_state(now_func=lambda: 1.5)),
        (
            f"{CHAT}▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",  # noqa: E501
            f"{CHAT}                                  Bed Wars",
            f"{CHAT}",
            f"{CHAT}     Protect your bed and destroy the enemy beds.",
            f"{CHAT}      Upgrade yourself and your team by collecting",
            f"{CHAT}    Iron, Gold, Emerald and Diamond from generators",
            f"{CHAT}                  to access powerful upgrades.",
            f"{CHAT}",
            f"{CHAT}▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",  # noqa: E501
            f"{CHAT}Player1 has joined (16/16)!",
        ),
        create_controller(
            autowho_event_set=True,
            state=create_state(last_game_start=1.5, out_of_sync=True),
        ),
    ),
    (
        # Setting user clears state
        create_controller(),
        (
            f"{CHAT}hhSWoTBsCEubb4 has joined (16/16)!",
            f"{CHAT}[MVP+] Player2: hows ur day?",
            f"{CHAT}▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",  # noqa: E501
            f"{CHAT}                                  Bed Wars",
            f"{CHAT}",
            f"{CHAT}     Protect your bed and destroy the enemy beds.",
            f"{CHAT}      Upgrade yourself and your team by collecting",
            f"{CHAT}    Iron, Gold, Emerald and Diamond from generators",
            f"{CHAT}                  to access powerful upgrades.",
            f"{CHAT}",
            f"{CHAT}▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",  # noqa: E501
            f"{INFO}Setting user: MyUsername",
        ),
        create_controller(
            autowho_event_set=True, state=create_state(own_username="MyUsername")
        ),
    ),
)


@pytest.mark.parametrize(
    "initial_controller, loglines, target_controller", FAST_FORWARD_STATE_CASES
)
def test_fast_forward_state(
    initial_controller: OverlayController,
    loglines: Iterable[str],
    target_controller: OverlayController,
) -> None:
    fast_forward_state(initial_controller, loglines)

    new_controller = initial_controller
    assert_controllers_equal(new_controller, target_controller)


def test_process_events_requeue_after_eliminated() -> None:
    """Eliminated, then "Play again" before the game ends: no end line"""
    now = 1.5
    controller = create_controller(state=create_state(now_func=lambda: now))

    process_events(
        parse_loglines(
            (
                f"{CHAT}▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",  # noqa: E501
                f"{CHAT}                                  Bed Wars",
                f"{CHAT}",
                f"{CHAT}     Protect your bed and destroy the enemy beds.",
                f"{CHAT}      Upgrade yourself and your team by collecting",
                f"{CHAT}    Iron, Gold, Emerald and Diamond from generators",
                f"{CHAT}                  to access powerful upgrades.",
                f"{CHAT}",
                f"{CHAT}▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",  # noqa: E501
                f"{CHAT}Player1 was blasted to the moon by Player2. FINAL KILL!",
                f"{CHAT}You have been eliminated!",
            )
        ),
        controller,
    )
    now = 345.5  # 5:44 later, as in the log

    process_events(
        parse_loglines(
            (
                f"{CHAT}       ",
                f"{CHAT}Me has joined (2/16)!",
            )
        ),
        controller,
    )

    assert_controllers_equal(
        controller,
        create_controller(
            game_ended_event_set=True,
            redraw_event_set=True,
            state=create_state(lobby_players={OWN_USERNAME}, in_queue=True),
        ),
    )


def test_process_events_rejoin() -> None:
    """A rejoin has no start line: guess the start from the in-game lines"""
    controller = create_controller(
        state=create_state(own_username="Me", now_func=lambda: 100)
    )

    process_events(
        parse_loglines(
            (
                f"{CHAT}Sending you to mini72J!",
                f"{CHAT}       ",
                f"{CHAT}To leave Bed Wars, type /lobby",
                f"{CHAT}Me reconnected.",
            )
        ),
        controller,
    )
    assert controller.state == create_state(
        own_username="Me", lobby_players={"Me"}, last_game_start=40, out_of_sync=True
    )
    assert not controller.autowho_event.is_set()

    # Tabcap reads are from this game
    process_events(
        (
            TabcapReadEvent(
                40, {"Player2": "red"}, press_id=1, players={"Player2": "red"}, unread=0
            ),
        ),
        controller,
    )
    assert controller.state.teams == frozenset({("Player2", "red")})

    process_events(
        parse_loglines(
            (
                f"{CHAT}Player1 was killed by Player2.",
                f"{CHAT}ONLINE: Player3, Player4, Player5, Player6, Player2",
            )
        ),
        controller,
    )
    assert controller.state == create_state(
        own_username="Me",
        lobby_players={"Player2", "Player3", "Player4", "Player5", "Player6"},
        last_game_start=40,
        teams={"Player2": "red"},
        who_in_game=True,
    )
    assert controller.wants_shown is True


@pytest.mark.parametrize(
    "event",
    (
        BedwarsFinalKillEvent(dead_player="Player1", raw_message="Player1 died"),
        BedwarsDisconnectEvent("Player1"),
        BedwarsReconnectEvent("Player1"),
        LobbyListEvent(["Player1"]),
    ),
)
def test_process_event_in_game_line(event: Event) -> None:
    """Outside a game, guess the start. In a game, keep it"""
    controller = create_controller(state=create_state(now_func=lambda: 100))
    guessed, _ = process_event(controller, event)
    assert guessed.last_game_start == 40
    assert "Player1" in guessed.lobby_players

    controller.state = create_state(last_game_start=95, now_func=lambda: 100)
    kept, _ = process_event(controller, event)
    assert kept.last_game_start == 95


def test_process_events_final_kill_after_game_end() -> None:
    """
    Final kills just after the end line guess a game that is over

    NOTE: This is not the behavior we want, but we accept it: only 5 of ~5700 game
          ends in real logs have such lines, and the next lobby swap ends the game.
    """
    controller = create_controller(
        state=create_state(
            own_username="Me",
            lobby_players={"Me", "Player1"},
            last_game_start=1,
            now_func=lambda: 100,
        )
    )

    process_events(
        parse_loglines(
            (
                f"{CHAT}                    1st Killer - [MVP+] Player2 - 10",
                f"{CHAT}                   2nd Killer - [MVP+] Me - 6",
                f"{CHAT}                 3rd Killer - [MVP+] Player3 - 6",
                f"{CHAT}",
                f"{CHAT}▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬",  # noqa: E501
                f"{CHAT}+7 Slumber Tickets (Time Played)",
                f"{CHAT}+60 tokens! (Win)",
                f"{CHAT}+26 Slumber Tickets (Win)",
                f"{CHAT}",
                f"{CHAT}TEAM ELIMINATED > Yellow Team has been eliminated!",
                f"{CHAT}",
                f"{CHAT}",
                f"{CHAT}BED DESTRUCTION > Yellow Bed was destroyed by Player1!",
                f"{CHAT}",
                f"{CHAT}Player4 was killed by Player1. FINAL KILL!",
                f"{CHAT}Player5 was killed by Player1. FINAL KILL!",
                f"{CHAT}Player6 was killed by Player1. FINAL KILL!",
            )
        ),
        controller,
    )
    assert controller.state == create_state(
        own_username="Me",
        lobby_players={"Player4", "Player5", "Player6"},
        alive_players=set(),
        last_game_start=40,
        out_of_sync=True,
    )

    process_events(parse_loglines((f"{CHAT}Sending you to mini5CH!",)), controller)
    assert controller.state == create_state(own_username="Me")


def test_process_event_requeue_from_guessed_game() -> None:
    controller = create_controller(state=create_state(now_func=lambda: 100))
    process_events(
        (
            BedwarsReconnectEvent("Player1"),
            LobbyJoinEvent("VNkQSmXugzD", player_count=1, player_cap=16),
        ),
        controller,
    )
    assert controller.state == create_state(lobby_players={OWN_USERNAME}, in_queue=True)


@pytest.mark.parametrize(
    "loglines, resulting_controller",
    (
        (
            (f"{CHAT}You have 1 unclaimed leveling reward!",),
            create_controller(redraw_event_set=False),
        ),
        (
            (f"{CHAT}hhSWoTBsCEubb4 has joined (1/16)!",),
            create_controller(
                state=create_state(in_queue=True, lobby_players={OWN_USERNAME}),
                redraw_event_set=True,
            ),
        ),
        (
            (f"{CHAT}ONLINE: Player1, Player2",),
            create_controller(
                state=create_state(
                    lobby_players={"Player1", "Player2"},
                    last_game_start=-60,
                    who_in_game=True,
                ),
                redraw_event_set=True,
                wants_shown=True,
            ),
        ),
    ),
)
def test_process_events(
    loglines: tuple[str], resulting_controller: OverlayController
) -> None:
    controller = create_controller()

    process_events(parse_loglines(loglines), controller)
    assert_controllers_equal(controller, resulting_controller)


def test_parse_loglines() -> None:
    assert tuple(
        parse_loglines(
            (
                f"{CHAT}You have 1 unclaimed leveling reward!",
                f"{CHAT}ONLINE: Player1, Player2",
            )
        )
    ) == (LobbyListEvent(usernames=["Player1", "Player2"]),)


def test_queue_loglines() -> None:
    controller = create_controller()

    queue_loglines(
        (
            f"{CHAT}You have 1 unclaimed leveling reward!",
            f"{CHAT}ONLINE: Player1, Player2",
        ),
        controller,
    )

    assert get_queue_contents(controller.state_events) == (
        LobbyListEvent(usernames=["Player1", "Player2"]),
    )
    # Only the state thread changes the state
    assert controller.state == create_state()
    assert not controller.redraw_event.is_set()
