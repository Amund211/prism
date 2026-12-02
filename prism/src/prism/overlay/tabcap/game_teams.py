"""Teams read from tab screenshots, for the current game"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Self

from prism.overlay.tabcap.screenshot import Team


@dataclass(frozen=True, slots=True)
class GameTeams:
    """Immutable: replace the whole object to update it from another thread"""

    game_start: float | None = None
    teams: Mapping[str, Team] = field(default_factory=lambda: MappingProxyType({}))

    def update(self, game_start: float | None, new: Mapping[str, Team]) -> Self:
        """Add a read: the newest team wins per player, a new game starts empty"""
        old = self.teams if game_start == self.game_start else {}
        return type(self)(game_start, MappingProxyType({**old, **new}))

    def for_game(self, game_start: float | None) -> Mapping[str, Team]:
        if game_start != self.game_start:
            return {}
        return self.teams
