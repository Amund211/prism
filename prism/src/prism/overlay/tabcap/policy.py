"""When to take tab-list screenshots, and what to read from them"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from prism.overlay.state import OverlayState
from prism.overlay.tabcap.screenshot import Team

# Delays after the Tab press. The game draws the list from ~30 ms. The retry
# runs only if the first read finds no team. Stops when Tab is released.
CAPTURE_DELAYS_MS = (150, 300)

# Run limits per game: the most information for the least lag in the game
MAX_TAB_READS = 4
# Presses in a row with no tab list. Likely a wrong key, so stop for the game.
# Known limit: the listener is global, so Alt+Tab, Tab in chat or in other
# apps also count.
MAX_NO_TAB_STREAK = 5
# Reads with a tab list that did not give a lobby name
MAX_TRIES = 2


@dataclass(frozen=True, slots=True)
class RunRecord:
    """The tabcap runs of one game"""

    game_start: float | None
    tab_reads: int = 0
    no_tab_streak: int = 0
    # (casefolded name, reads with a tab list that did not give it)
    tries: frozenset[tuple[str, int]] = frozenset()


def _for_game(record: RunRecord, game_start: float | None) -> RunRecord:
    if record.game_start == game_start:
        return record
    return RunRecord(game_start)


def known_names(state: OverlayState) -> list[str]:
    """Names the recognition can match rows against"""
    names = state.lobby_players | state.alive_players | state.party_members
    if state.own_username is not None:
        names |= {state.own_username}
    return sorted(names)


def should_run(record: RunRecord, state: OverlayState) -> bool:
    """Take screenshots for this Tab press?"""
    if state.last_game_start is None:
        # add_teams drops reads from outside a game
        return False

    record = _for_game(record, state.last_game_start)

    if record.tab_reads >= MAX_TAB_READS:
        return False
    if record.no_tab_streak >= MAX_NO_TAB_STREAK:
        return False

    if record.tab_reads == 0:
        return True

    with_team = {name.casefold() for name, _ in state.teams}
    tries = dict(record.tries)
    return any(
        name not in with_team and tries.get(name, 0) < MAX_TRIES
        for name in (name.casefold() for name in state.lobby_players)
    )


def after_read(
    record: RunRecord,
    *,
    game_start: float | None,
    tab_found: bool,
    known: Iterable[str],
    teams: Mapping[str, Team],
) -> RunRecord:
    """The record after the screenshots of one Tab press"""
    record = _for_game(record, game_start)

    if not tab_found:
        return RunRecord(
            game_start,
            tab_reads=record.tab_reads,
            no_tab_streak=record.no_tab_streak + 1,
            tries=record.tries,
        )

    read = {name.casefold() for name in teams}
    tries = dict(record.tries)
    for name in {name.casefold() for name in known} - read:
        tries[name] = tries.get(name, 0) + 1

    return RunRecord(
        game_start, tab_reads=record.tab_reads + 1, tries=frozenset(tries.items())
    )
