import pytest

from prism.flashlight.auth.errors import CredentialRejectedError
from prism.overlay.controller import OverlayController
from prism.overlay.output.cells import InfoCellValue
from prism.overlay.output.overlay.run_overlay import (
    SIGNIN_SUGGESTION_TEXT,
    get_inactive_info_cell,
    get_microsoft_signin_ended_info_cell,
    get_signin_suggestion_info_cell,
    get_stat_list,
)
from prism.overlay.player_cache import PlayerCache
from prism.overlay.server import Server
from prism.player import KnownPlayer, PendingPlayer, Player
from tests.prism.auth_utils import (
    make_auth_manager,
    make_microsoft_auth_manager,
    make_session,
)
from tests.prism.overlay.utils import (
    create_controller,
    create_state,
    make_player,
    make_settings,
)

paul = make_player("player", "Paul")
kynes = make_player("player", "Liet", nick="Kynes")
liet = make_player("player", "Liet")
piter = make_player("nick", "Piter")
leto = make_player("pending", "Leto")


def make_player_cache(*players: Player) -> PlayerCache:
    cache = PlayerCache()
    for player in players:
        if isinstance(player, PendingPlayer):
            _, set_pending = cache.get_cached_player_or_set_pending(player.username)
            assert set_pending
            continue

        username = player.username
        if isinstance(player, KnownPlayer) and player.nick is not None:
            username = player.nick

        cache.set_cached_player(username, player, cache.current_genus)
    return cache


FULL_CACHE = make_player_cache(paul, kynes, liet, piter, leto)


def test_get_stat_list_no_redraw() -> None:
    assert get_stat_list(create_controller()) is None


@pytest.mark.parametrize(
    "controller, expected_requested_stats, result",
    (
        # No players in the lobby
        (create_controller(), set(), []),
        (
            # Cache miss -> Request and return pending
            create_controller(state=create_state(lobby_players={"Paul"})),
            {"Paul"},
            [make_player("pending", "Paul")],
        ),
        # Different kinds of players
        (
            create_controller(
                state=create_state(lobby_players={"Paul"}), player_cache=FULL_CACHE
            ),
            set(),
            [paul],
        ),
        (
            create_controller(
                state=create_state(lobby_players={"Kynes"}), player_cache=FULL_CACHE
            ),
            set(),
            [kynes],
        ),
        (
            create_controller(
                state=create_state(lobby_players={"Liet"}), player_cache=FULL_CACHE
            ),
            set(),
            [liet],
        ),
        (
            create_controller(
                state=create_state(lobby_players={"Leto"}), player_cache=FULL_CACHE
            ),
            set(),
            [leto],
        ),
        (
            # Cache miss -> Request and return pending
            create_controller(state=create_state(lobby_players={"Leto"})),
            {"Leto"},
            [leto],
        ),
        (
            # Bunch of players, properly sorted
            create_controller(
                state=create_state(lobby_players={"Paul", "Kynes", "Piter", "Leto"}),
                player_cache=FULL_CACHE,
            ),
            set(),
            [piter, kynes, paul, leto],
        ),
        (
            # Only show alive players
            create_controller(
                settings=make_settings(hide_dead_players=True),
                state=create_state(
                    lobby_players={"Paul", "Kynes", "Piter", "Leto"},
                    alive_players={"Paul", "Kynes"},
                ),
                player_cache=FULL_CACHE,
            ),
            set(),
            [kynes, paul],
        ),
        (
            # Show all players
            create_controller(
                settings=make_settings(hide_dead_players=False),
                state=create_state(
                    lobby_players={"Paul", "Kynes", "Piter", "Leto"},
                    alive_players={"Paul", "Kynes"},
                ),
                player_cache=FULL_CACHE,
            ),
            set(),
            [piter, kynes, paul, leto],
        ),
        (
            # Sort correctly wrt party
            create_controller(
                state=create_state(
                    lobby_players={"Paul", "Kynes", "Piter", "Leto"},
                    party_members={"Piter", "Paul"},
                    own_username="Paul",
                ),
                player_cache=FULL_CACHE,
            ),
            set(),
            [kynes, leto, piter, paul],
        ),
        (
            # Cache miss on all
            create_controller(
                state=create_state(lobby_players={"Paul", "Kynes", "Piter", "Leto"}),
            ),
            {"Paul", "Kynes", "Piter", "Leto"},
            [
                make_player("pending", "Kynes"),
                make_player("pending", "Leto"),
                make_player("pending", "Paul"),
                make_player("pending", "Piter"),
            ],
        ),
        (
            # Duplicate nicked player
            create_controller(
                state=create_state(
                    lobby_players={"Liet", "Kynes"},
                    party_members={"Liet"},
                    own_username="Liet",
                ),
                player_cache=FULL_CACHE,
            ),
            set(),
            [kynes],
        ),
        (
            # Duplicate nicked player, but nicked is pending
            create_controller(
                state=create_state(
                    lobby_players={"Liet", "Kynes"},
                    party_members={"Liet"},
                    own_username="Liet",
                ),
                player_cache=make_player_cache(liet),
            ),
            {"Kynes"},
            # We don't know that Kynes denicks to Liet, so we show both
            [make_player("pending", "Kynes"), liet],
        ),
        (
            # Duplicate nicked player, but un-nicked is pending
            create_controller(
                state=create_state(
                    lobby_players={"Liet", "Kynes"},
                    party_members={"Liet"},
                    own_username="Liet",
                ),
                player_cache=make_player_cache(kynes),
            ),
            {"Liet"},
            # Even though Liet is still pending, we know that the username matches
            # with Kynes, so we can remove Liet
            [kynes],
        ),
        (
            # Group by teams: nicked players by nick, names with no case
            create_controller(
                state=create_state(
                    lobby_players={"Paul", "Kynes", "Piter", "Leto"},
                    teams={"piter": "red", "Kynes": "blue", "PAUL": "red"},
                ),
                player_cache=FULL_CACHE,
            ),
            set(),
            [piter, paul, kynes, leto],
        ),
        (
            # Group by teams off
            create_controller(
                settings=make_settings(tabcap_group_by_teams=False),
                state=create_state(
                    lobby_players={"Paul", "Kynes", "Piter", "Leto"},
                    teams={"Piter": "red", "Kynes": "blue", "Paul": "red"},
                ),
                player_cache=FULL_CACHE,
            ),
            set(),
            [piter, kynes, paul, leto],
        ),
        (
            # Reading the player list off
            create_controller(
                settings=make_settings(tabcap_enabled=False),
                state=create_state(
                    lobby_players={"Paul", "Kynes", "Piter", "Leto"},
                    teams={"Piter": "red", "Kynes": "blue", "Paul": "red"},
                ),
                player_cache=FULL_CACHE,
            ),
            set(),
            [piter, kynes, paul, leto],
        ),
    ),
)
def test_get_stat_list(
    controller: OverlayController,
    expected_requested_stats: set[str],
    result: list[Player],
) -> None:
    controller.redraw_event.set()

    assert get_stat_list(controller) == result
    requested_stats = {
        controller.requested_stats_queue.get_nowait()
        for _ in range(controller.requested_stats_queue.qsize())
    }
    assert requested_stats == expected_requested_stats


def test_no_signin_ended_info_cell_while_signed_in() -> None:
    manager, _, _, _ = make_microsoft_auth_manager(
        microsoft_results=[make_session(tier="microsoft")]
    )
    manager.reconcile()

    assert get_microsoft_signin_ended_info_cell(manager) is None


def test_signin_ended_info_cell_until_dismissed() -> None:
    manager, _, _, _ = make_microsoft_auth_manager(
        microsoft_results=[CredentialRejectedError("401")],
        anonymous_results=[make_session()],
    )
    manager.reconcile()

    assert get_microsoft_signin_ended_info_cell(manager) == InfoCellValue(
        text="Microsoft sign-in ended - sign in again in settings",
        color="orange",
        url=None,
    )

    manager.dismiss_signin_ended()

    assert get_microsoft_signin_ended_info_cell(manager) is None


def test_signin_suggestion_info_cell_until_dismissed() -> None:
    manager, _, _ = make_auth_manager(login_results=[make_session()])
    manager.reconcile()
    assert get_signin_suggestion_info_cell(manager) is None

    manager.note_rate_limited()

    assert get_signin_suggestion_info_cell(manager) == InfoCellValue(
        text=SIGNIN_SUGGESTION_TEXT, color="light blue", url=None
    )

    manager.dismiss_signin_suggestion()

    assert get_signin_suggestion_info_cell(manager) is None


@pytest.mark.parametrize(
    "server, only_activate_on_hypixel, text",
    (
        (None, True, None),
        (Server.from_host("mc.hypixel.net"), True, None),
        (Server.from_host("1.2.3.4"), True, None),
        (Server.from_host("bedwarspractice.club"), False, None),
        (
            Server.from_host("bedwarspractice.club"),
            True,
            "Inactive: not on Hypixel (bedwarspractice.club). See settings.",
        ),
        (
            Server.singleplayer(),
            True,
            "Inactive: not on Hypixel (singleplayer). See settings.",
        ),
    ),
)
def test_inactive_info_cell(
    server: Server | None, only_activate_on_hypixel: bool, text: str | None
) -> None:
    controller = create_controller(
        state=create_state(server=server),
        settings=make_settings(only_activate_on_hypixel=only_activate_on_hypixel),
    )
    assert get_inactive_info_cell(controller) == (
        None if text is None else InfoCellValue(text=text, color="light blue", url=None)
    )
