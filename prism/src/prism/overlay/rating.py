import functools
import operator
from collections.abc import Callable, Sequence, Set
from typing import TYPE_CHECKING, Literal, assert_never

from prism.player import KnownPlayer, Player, Tags

if TYPE_CHECKING:  # pragma: no coverage
    from prism.overlay.output.cells import ColumnName
    from prism.overlay.tabcap.screenshot import Team

GamemodeName = Literal["overall", "solo", "doubles", "threes", "fours"]


def rate_tags(tags: Tags) -> int:
    """Convert Tags to a numeric rating for sorting purposes"""
    # Uses magic weights picked to ensure the correct order (see test)
    rating = 0
    if tags.sniping == "high":
        rating += 22
    elif tags.sniping == "medium":
        rating += 10

    if tags.cheating == "high":
        rating += 13
    elif tags.cheating == "medium":
        rating += 5

    return rating


def rate_player(
    player: Player, party_members: Set[str], column: "ColumnName", sort_ascending: bool
) -> tuple[bool, bool, int, str | int | float]:
    """Used as a key function for sorting"""
    is_enemy = player.username not in party_members

    # The value of the stat to sort by
    # NOTE: When column="username" we set stat=0 so that we instead rely on
    #       the fallback sorting by username to order the list.
    #       If we added the username here we would get reverse alphabetical
    stat: int | float | None

    tags_rating = 0

    if isinstance(player, KnownPlayer):
        if player.tags is not None:
            tags_rating = rate_tags(player.tags)

        if column == "username":
            stat = 0
        elif column == "stars":
            stat = player.stars
        elif column == "index":
            stat = player.stats.index
        elif column == "fkdr":
            stat = player.stats.fkdr
        elif column == "kdr":
            stat = player.stats.kdr
        elif column == "bblr":
            stat = player.stats.bblr
        elif column == "wlr":
            stat = player.stats.wlr
        elif column == "kills":
            stat = player.stats.kills
        elif column == "finals":
            stat = player.stats.finals
        elif column == "beds":
            stat = player.stats.beds
        elif column == "wins":
            stat = player.stats.wins
        elif column == "winstreak":
            stat = player.stats.winstreak
        elif column == "sessiontime":
            stat = player.sessiontime_seconds
        elif column == "tags":  # pragma: no coverage
            # NOTE: Should not be needed, and should be disabled in the UI
            stat = tags_rating
        else:  # pragma: no coverage
            assert_never(column)

        if stat is None:
            # Missing stats sorted to the top
            stat = float("-inf") if sort_ascending else float("inf")
        # Invert the value to sort ascending with a descending sort
        if sort_ascending:
            stat *= -1
    else:
        # Unknown players are always sorted last
        stat = 0 if column == "username" else float("-inf")

    return (is_enemy, player.stats_unknown, tags_rating, stat)


def group_by_teams(
    players: Sequence[Player],
    team_of: "Callable[[Player], Team | None]",
    party_members: Set[str],
) -> list[Player]:
    """
    Put players of the same team next to each other.

    `players` must be sorted. A team takes the place of its best player.
    A player with no team is a team of one.
    Teams with a party member go last, as `sort_players` puts the party last.
    """
    groups: dict[object, list[Player]] = {}
    for index, player in enumerate(players):
        team = team_of(player)
        groups.setdefault(index if team is None else team, []).append(player)

    def has_party_member(group: list[Player]) -> bool:
        return any(player.username in party_members for player in group)

    # Stable sort: the order of the best players stays within each part
    ordered = sorted(groups.values(), key=has_party_member)
    return [player for group in ordered for player in group]


def sort_players(
    players: list[Player],
    party_members: Set[str],
    column: "ColumnName",
    sort_ascending: bool,
) -> list[Player]:
    """
    Sort the players by the given column according to `sort_ascending`.

    Orders party members last.
    Orders players with missing stats first (nick/error, *not* pending).
    Falls back to alpabetical by username.
    """
    return list(
        sorted(
            sorted(players, key=operator.attrgetter("username")),
            key=functools.partial(
                rate_player,
                party_members=party_members,
                column=column,
                sort_ascending=sort_ascending,
            ),
            reverse=True,
        )
    )
