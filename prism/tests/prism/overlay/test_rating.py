from collections.abc import Mapping

import pytest

from prism.overlay.rating import group_by_teams, rate_tags
from prism.overlay.tabcap.screenshot import Team
from prism.player import Player, Tags
from tests.prism.overlay.utils import make_player


def test_rate_tags() -> None:
    # Assert the possible tags are ordered in the specified order
    order = (
        Tags(sniping="high", cheating="high"),
        Tags(sniping="high", cheating="medium"),
        Tags(sniping="medium", cheating="high"),
        Tags(sniping="high", cheating="none"),
        Tags(sniping="medium", cheating="medium"),
        Tags(sniping="none", cheating="high"),
        Tags(sniping="medium", cheating="none"),
        Tags(sniping="none", cheating="medium"),
        Tags(sniping="none", cheating="none"),
    )

    assert sorted(reversed(order), key=rate_tags, reverse=True) == list(order)


p1, p2, p3, p4, p5, p6 = (make_player("player", f"Player{i}") for i in range(1, 7))
me = make_player("player", "Me")


@pytest.mark.parametrize(
    "players, teams, party_members, result",
    (
        ([], {}, set(), []),
        # No teams: the order stays
        ([p1, p2, p3], {}, set(), [p1, p2, p3]),
        # Each team takes the place of its best player
        (
            [p1, p2, p3, p4],
            {"Player1": "red", "Player2": "blue", "Player3": "red", "Player4": "blue"},
            set(),
            [p1, p3, p2, p4],
        ),
        (
            [p1, p2, p3, p4, p5],
            {"Player1": "red", "Player2": "blue", "Player4": "blue", "Player5": "red"},
            set(),
            [p1, p5, p2, p4, p3],
        ),
        # A player with no team is a team of one
        (
            [p1, p2, p3],
            {"Player1": "red", "Player3": "red"},
            set(),
            [p1, p3, p2],
        ),
        (
            [p1, p2, p3],
            {"Player2": "red", "Player3": "red"},
            set(),
            [p1, p2, p3],
        ),
        # The team of the party stays last, also with teammates not in the party
        (
            [p1, p2, p3, me],
            {"Player1": "green", "Player2": "red", "Player3": "green", "Me": "green"},
            {"Me"},
            [p2, p1, p3, me],
        ),
        (
            [p1, p2, p3, me],
            {"Player1": "red", "Player3": "red"},
            {"Me"},
            [p1, p3, p2, me],
        ),
        # Party members in two teams: both teams last, in sort order
        (
            [p1, p2, p3, p4, me, p6],
            {
                "Player1": "blue",
                "Player2": "red",
                "Player3": "blue",
                "Player4": "green",
                "Me": "blue",
                "Player6": "green",
            },
            {"Me", "Player6"},
            [p2, p1, p3, me, p4, p6],
        ),
    ),
)
def test_group_by_teams(
    players: list[Player],
    teams: Mapping[str, Team],
    party_members: set[str],
    result: list[Player],
) -> None:
    assert (
        group_by_teams(
            players,
            team_of=lambda player: teams.get(player.username),
            party_members=party_members,
        )
        == result
    )
