import logging
import math
import time
from collections.abc import Iterable

from prism.flashlight.auth.manager import AuthManager
from prism.overlay.behaviour import get_cached_player_or_enqueue_request, should_redraw
from prism.overlay.controller import OverlayController
from prism.overlay.directories import CACHE_DIR
from prism.overlay.microsoft_account import MicrosoftAccount
from prism.overlay.output.cells import InfoCellValue
from prism.overlay.output.overlay.stats_overlay import StatsOverlay
from prism.overlay.output.overlay.utils import (
    OverlayRowData,
    player_to_row,
    team_of,
    teams_by_name,
    with_team_color,
)
from prism.overlay.rating import group_by_teams, sort_players
from prism.overlay.tabcap.store import CaptureStore
from prism.overlay.tabcap.worker import TabcapWorker, capture_supported
from prism.overlay.threading import start_threads
from prism.overlay.visibility import Visibility, get_visibility
from prism.player import KnownPlayer, Player

logger = logging.getLogger(__name__)


def get_stat_list(controller: OverlayController) -> list[Player] | None:
    """
    Get an updated list of stats of the players in the lobby. None if no updates
    """
    redraw = should_redraw(controller)

    if not redraw:
        return None

    # Get the cached stats for the players in the lobby
    players: list[Player] = []

    # Store a persistent view to the current state
    state = controller.state

    displayed_players = (
        state.alive_players
        if controller.settings.hide_dead_players
        else state.lobby_players
    )

    # Players who are present in the lobby twice - once nicked and once unnicked
    duplicate_nicked_usernames = []

    for player in displayed_players:
        # Use the short term cache in queue to refresh stats between games
        # When we are not in queue (in game) use the long term cache, as we don't
        # want to refetch all the stats when someone gets final killed
        cached_stats = get_cached_player_or_enqueue_request(
            controller, player, long_term=not state.in_queue
        )

        if (
            isinstance(cached_stats, KnownPlayer)
            and cached_stats.nick is not None
            and cached_stats.username in displayed_players
        ):
            # We requested a player by their nick, and got a known player back
            # If their real username is also in the lobby, we have a duplicate
            duplicate_nicked_usernames.append(cached_stats.username)

        players.append(cached_stats)

    def should_remove(player: Player) -> bool:
        """
        Return True if the player is a duplicate, and is the unnicked version.

        This version will have come from the party_members set.
        """
        if player.username not in duplicate_nicked_usernames:
            return False

        if isinstance(player, KnownPlayer):
            return player.nick is None

        return True

    # Filter out duplicate nicks
    players = [player for player in players if not should_remove(player)]

    sorted_stats = sort_players(
        players,
        state.party_members,
        controller.settings.sort_order,
        controller.settings.sort_ascending,
    )

    # Teams exist only where capture is supported, so no platform check here
    if controller.settings.tabcap_behavior(capture_supported=True).group_by_teams:
        teams = teams_by_name(state.teams)
        sorted_stats = group_by_teams(
            sorted_stats,
            team_of=lambda player: team_of(player, teams),
            party_members=state.party_members,
        )

    return sorted_stats


def get_microsoft_signin_ended_info_cell(auth: AuthManager) -> InfoCellValue | None:
    """An info cell telling the user flashlight ended their Microsoft sign-in"""
    if not auth.microsoft_signin_ended:
        return None
    return InfoCellValue(
        text="Microsoft sign-in ended - sign in again in settings",
        color="orange",
        url=None,
    )


SIGNIN_SUGGESTION_TEXT = (
    "Tip: sign in with Microsoft in settings to get increased usage limits"
)


def get_signin_suggestion_info_cell(auth: AuthManager) -> InfoCellValue | None:
    """An info cell suggesting Microsoft sign-in, when anonymous is too limited"""
    if not auth.suggest_signin:
        return None
    return InfoCellValue(text=SIGNIN_SUGGESTION_TEXT, color="light blue", url=None)


def get_inactive_info_cell(controller: OverlayController) -> InfoCellValue | None:
    """An info cell telling the user the overlay ignores chat on this server"""
    state = controller.state
    if state.is_active(controller.settings.only_activate_on_hypixel):
        return None

    host = state.server.host if state.server is not None else None
    return InfoCellValue(
        text=f"Inactive: not on Hypixel ({host or 'singleplayer'}). See settings.",
        color="light blue",
        url=None,
    )


def run_overlay(
    controller: OverlayController,
    loglines: Iterable[str],
    auth: AuthManager,
    microsoft_account: MicrosoftAccount,
) -> None:  # pragma: nocover
    """Run the overlay"""
    start_threads(controller, loglines, auth)

    def get_new_data() -> (
        tuple[Visibility, list[InfoCellValue], list[OverlayRowData] | None]
    ):
        # Store a persistent view to the current state
        state = controller.state

        new_players = get_stat_list(controller)
        # Read after get_stat_list took the redraw flag, so a new read is not lost
        teams = teams_by_name(controller.state.teams)
        new_rows = (
            [
                with_team_color(
                    player_to_row(player, controller.settings.rating_configs),
                    team_of(player, teams),
                )
                for player in new_players
            ]
            if new_players is not None
            else None
        )

        info_cells = []

        for notice in controller.flashlight_notices:
            if not notice.active:
                continue
            if (
                notice.severity == "update"
                and not controller.settings.check_for_updates
            ):
                continue
            if notice.severity == "info":
                color = "light blue"
            elif notice.severity == "update":
                color = "light green"
            elif notice.severity == "warning":
                color = "orange"
            else:
                color = "red" if time.monotonic() % 2 > 1 else "white"
            info_cells.append(
                InfoCellValue(
                    text=notice.message,
                    color=color,
                    url=notice.url,
                )
            )

        if state.out_of_sync:
            info_cells.append(
                InfoCellValue(
                    text="Overlay out of sync. Use /who", color="orange", url=None
                )
            )

        inactive_cell = get_inactive_info_cell(controller)
        if inactive_cell is not None:
            info_cells.append(inactive_cell)

        signin_ended_cell = get_microsoft_signin_ended_info_cell(auth)
        if signin_ended_cell is not None:
            info_cells.append(signin_ended_cell)

        signin_suggestion_cell = get_signin_suggestion_info_cell(auth)
        if signin_suggestion_cell is not None:
            info_cells.append(signin_suggestion_cell)

        if controller.urchin_api_key_invalid:
            info_cells.append(
                InfoCellValue(
                    text=(
                        "Invalid Urchin API key - using default\n"
                        "Update or remove the key in the settings menu."
                    ),
                    color="red" if time.monotonic() % 2 > 1 else "white",
                    url=None,
                )
            )

        block_duration_seconds = max(
            controller._winstreak_provider.seconds_until_unblocked,
            controller._player_provider.seconds_until_unblocked,
        )

        if block_duration_seconds > 0:
            pause = math.ceil(block_duration_seconds)
            info_cells.append(
                InfoCellValue(
                    text=f"Too many requests. Slowing down. ({pause}s)",
                    color="yellow",
                    url=None,
                )
            )

        if controller.missing_local_issuer_certificate:
            info_cells.append(
                InfoCellValue(
                    text=(
                        "SSL certificate error.\n"
                        "Change the 'Use included ssl certificates' setting\n"
                        "in the settings menu and *RESTART* the overlay."
                    ),
                    color="red",
                    url=None,
                )
            )

        visibility = get_visibility(
            state,
            wants_shown=controller.wants_shown,
            autohide_timeout=controller.settings.autohide_timeout,
        )

        return visibility, info_cells, new_rows

    tabcap = None
    if capture_supported():
        # Started also when storing is off: it still deletes old captures
        store = CaptureStore(CACHE_DIR / "tabcap" / "captures")
        store.start()
        tabcap = TabcapWorker(
            lambda: controller.state,
            controller.state_events.put,
            store=store,
            store_enabled=lambda: controller.settings.tabcap_behavior(
                capture_supported=True
            ).store,
        )
        tabcap.start()
    else:
        logger.info("Tabcap: screen capture not supported here")

    overlay = StatsOverlay(
        column_order=controller.settings.column_order,
        controller=controller,
        microsoft_account=microsoft_account,
        get_new_data=get_new_data,
        poll_interval=100,
        start_hidden=False,
        tabcap=tabcap,
    )
    overlay.run()
