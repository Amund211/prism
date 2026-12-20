import dataclasses
import logging
import webbrowser
from collections.abc import Iterable, Mapping

from prism.overlay.output.cell_renderer import RenderedStats, render_stats
from prism.overlay.output.cells import CellValue
from prism.overlay.output.color import MinecraftColor
from prism.overlay.output.config import RatingConfigCollection
from prism.overlay.tabcap.screenshot import Team
from prism.player import KnownPlayer, NickedPlayer, Player, UnknownPlayer

logger = logging.getLogger(__name__)


OverlayRowData = tuple[str | None, RenderedStats]

TEAM_COLORS: dict[Team, str] = {
    "red": MinecraftColor.RED,
    "blue": MinecraftColor.BLUE,
    "green": MinecraftColor.GREEN,
    "yellow": MinecraftColor.YELLOW,
    "aqua": MinecraftColor.AQUA,
    "white": MinecraftColor.WHITE,
    "pink": MinecraftColor.LIGHT_PURPLE,
    # The tab list uses dark gray, which is hard to read on the overlay
    "gray": MinecraftColor.GRAY,
}


def tab_name(player: Player) -> str:
    """The name of the player in the tab list"""
    if isinstance(player, KnownPlayer) and player.nick is not None:
        return player.nick
    return player.username


def teams_by_name(teams: Iterable[tuple[str, Team]]) -> dict[str, Team]:
    """Teams keyed by the lowercase name"""
    return {name.lower(): team for name, team in teams}


def team_of(player: Player, teams: Mapping[str, Team]) -> Team | None:
    """The team of the player; no case, as Hypixel can differ from the lobby"""
    return teams.get(tab_name(player).lower())


def with_team_color(row: OverlayRowData, team: Team | None) -> OverlayRowData:
    """Color the username by team (white if unknown)"""
    nickname, stats = row
    color = MinecraftColor.WHITE if team is None else TEAM_COLORS[team]
    username = CellValue.monochrome(stats.username.text, color)
    return nickname, dataclasses.replace(stats, username=username)


def player_to_row(
    player: Player,
    rating_configs: RatingConfigCollection,
) -> OverlayRowData:
    """Create an OverlayRowData from a Player instance"""
    if isinstance(player, NickedPlayer) or (
        isinstance(player, KnownPlayer) and player.nick is not None
    ):
        nickname = player.nick
    elif isinstance(player, UnknownPlayer):
        # Allow users to manually denick unknown players
        # If an error occurs while getting a player's stats, the user should not have to
        # wait for the stats to get refetched before being allowed to set a denick
        nickname = player.username
    else:
        nickname = None

    return nickname, render_stats(player, rating_configs)


def open_url(url: str) -> None:  # pragma: no coverage
    """Open the given url in the user's browser"""
    try:
        webbrowser.open(url)
    except webbrowser.Error:
        logger.exception(f"Error opening {url=}!")
