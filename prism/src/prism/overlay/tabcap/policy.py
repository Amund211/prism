"""When to take tab-list screenshots, and what to read from them"""

from collections.abc import Iterable
from dataclasses import dataclass, replace

from prism.overlay.state import OverlayState

# Delays after the Tab press. The game draws the list from ~30 ms. The retry
# runs only if the first read finds no team. Stops when Tab is released.
CAPTURE_DELAYS_MS = (150, 300)
# Delays after the game start, for a Tab press held across it. In video, the
# list has teams 0.2-0.3 s after the start line shows in chat; prism sees the
# line a bit later.
HELD_START_DELAYS_MS = (500, 1500)
# The worker sees a real start in well under a second. An older start is guessed.
HELD_START_MAX_SECONDS = 5

# Run limits: the most information for the least lag in the game.
# Good reads (tab list found) per game. Then we are satisfied.
MAX_TAB_READS = 4
# Reads with a tab list that did not give a lobby name
MAX_TRIES = 2
# Bad reads (no tab list) use a token. Tokens come back over time, so a burst
# of bad reads only pauses tabcap. The Tab listener is global, so Alt+Tab and
# Tab in chat or in other apps can give bad reads.
NO_TAB_BUDGET = 3
NO_TAB_REFILL_SECONDS = 20
# Bad reads in a row before the worker logs a hint about the key
NO_TAB_HINT_STREAK = 5


@dataclass(frozen=True, slots=True)
class RunRecord:
    """The tabcap runs of one game. Times are monotonic seconds."""

    game_start: float | None
    tab_reads: int = 0
    # (casefolded name, reads with a tab list that did not give it)
    tries: frozenset[tuple[str, int]] = frozenset()
    # Bad-read tokens left at tokens_at
    tokens: float = NO_TAB_BUDGET
    tokens_at: float = 0.0
    no_tab_streak: int = 0
    # The last read with a tab list (casefolded names)
    last_names: frozenset[str] = frozenset()
    # New (not snapped) names of the last read that the read before did not give
    unconfirmed: frozenset[str] = frozenset()
    unread: int = 0


def _for_game(record: RunRecord, game_start: float | None) -> RunRecord:
    if record.game_start == game_start:
        return record
    return RunRecord(game_start)


def _tokens(record: RunRecord, now: float) -> float:
    # now can be before tokens_at: the read thread checks at the press time
    refill = max(0.0, now - record.tokens_at) / NO_TAB_REFILL_SECONDS
    return min(NO_TAB_BUDGET, record.tokens + refill)


def known_names(state: OverlayState) -> list[str]:
    """Names the recognition can match rows against"""
    names = (
        state.lobby_players | state.alive_players | state.party_members
    ) - state.tab_only
    if state.own_username is not None:
        names |= {state.own_username}
    return sorted(names)


def _can_afford(record: RunRecord, now: float) -> bool:
    """Cost: the same for all read modes"""
    return record.tab_reads < MAX_TAB_READS and _tokens(record, now) >= 1


def _wants_read(record: RunRecord, state: OverlayState) -> bool:
    """Need: would a read give new information?"""
    if record.tab_reads == 0:
        return True

    # The last read is not confirmed. A new name that is now known (late /who)
    # needs no second read.
    known = {name.casefold() for name in known_names(state)}
    if record.unread > 0 or record.unconfirmed - known:
        return True

    # A name read with no team (respawning, spectator) is read: a retry gives
    # no team
    read = {name.casefold() for name, _ in state.teams} | record.last_names
    tries = dict(record.tries)
    return any(
        name not in read and tries.get(name, 0) < MAX_TRIES
        for name in (name.casefold() for name in state.lobby_players)
    )


def should_run(record: RunRecord, state: OverlayState, now: float) -> bool:
    """Take screenshots for this Tab press?"""
    if state.last_game_start is None:
        # add_teams drops reads from outside a game
        return False

    record = _for_game(record, state.last_game_start)
    return _can_afford(record, now) and _wants_read(record, state)


def after_read(
    record: RunRecord,
    *,
    game_start: float | None,
    now: float,
    tab_found: bool,
    teams_found: bool,
    known: Iterable[str],
    players: Iterable[tuple[str, bool]],
    unread: int,
) -> RunRecord:
    """
    The record after the screenshots of one Tab press

    teams_found: a read gave at least one team
    players: (name, snapped to a known name), also the rows with no team
    unread: player rows that gave no name
    """
    record = _for_game(record, game_start)

    if not tab_found:
        return replace(
            record,
            tokens=_tokens(record, now) - 1,
            tokens_at=now,
            no_tab_streak=record.no_tab_streak + 1,
        )

    if not teams_found:
        # A list with no teams is from before the teams are set (pre-game, or
        # the first frames after the start). Its names must not count as read.
        # A token limits a list the reader never gets teams from.
        return replace(
            record,
            tokens=_tokens(record, now) - 1,
            tokens_at=now,
            no_tab_streak=0,
        )

    players = [(name.casefold(), snapped) for name, snapped in players]
    # A name with no team (respawning, spectator) is read: a retry gives no team
    read = frozenset(name for name, _ in players)
    tries = dict(record.tries)
    for name in {name.casefold() for name in known} - read:
        tries[name] = tries.get(name, 0) + 1

    new = {name for name, snapped in players if not snapped}
    return replace(
        record,
        tab_reads=record.tab_reads + 1,
        tries=frozenset(tries.items()),
        no_tab_streak=0,
        last_names=read,
        unconfirmed=frozenset(new - record.last_names),
        unread=unread,
    )
