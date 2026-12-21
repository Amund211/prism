import logging
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from typing import Literal, Self

from prism.overlay.events import BedwarsDuelType
from prism.overlay.server import Server, server_is_active
from prism.overlay.tabcap.screenshot import Team

logger = logging.getLogger(__name__)


# None: not in a duel. "unknown": in a duel, the type is not known yet
BedwarsDuelState = Literal["unknown"] | BedwarsDuelType | None

# Longer than the time windows after a game start (requeue, autohide, duel type)
GUESSED_SECONDS_IN_GAME = 60


@dataclass(frozen=True, slots=True)
class OverlayState:
    """
    Dataclass holding the state of the overlay

    NOTE: Don't store any mutable data, as shallow copies are performed on this class.
    """

    party_members: frozenset[str] = frozenset()
    lobby_players: frozenset[str] = frozenset()
    alive_players: frozenset[str] = frozenset()
    last_game_start: float | None = None
    out_of_sync: bool = False
    in_queue: bool = False
    own_username: str | None = None
    bedwars_duel: BedwarsDuelState = None
    server: Server | None = None  # None: no connect line seen
    # Tabcap reads for this game. Use only for names in the lobby: /who wins
    # As (name, team) pairs, so the state stays hashable
    teams: frozenset[tuple[str, Team]] = frozenset()
    # New names from a tabcap read with unread rows, as (name, press id) pairs.
    # Added when a read of another press agrees
    tab_pending: frozenset[tuple[str, int]] = frozenset()
    # A /who reply in this game: tabcap then gives teams only
    who_in_game: bool = False
    # Lobby names that only tabcap gave. Not known names for the reader: a
    # misread would make the real row snap to it
    tab_only: frozenset[str] = frozenset()
    now_func: Callable[[], float] = field(default=time.monotonic, compare=False)

    @property
    def missing_party_members(self) -> frozenset[str]:
        """
        Return the party members that are not in the lobby

        Used to get candidates for manually denicking a nicked player
        """
        # TODO: Remove usernams known to be in the lobby.
        #       Currently we add the username of all party members to the lobby at the
        #       start of a queue, so we don't know if they are in the lobby or not.
        #       In the future we could keep track of this, and still remove username we
        #       *know* are in the lobby.
        return self.party_members

    def join_queue(self) -> Self:
        """
        Join a queue by setting in_queue = True, and leave any game

        A game has no end line when you queue again after you are eliminated.

        NOTE: Can modify the lobby, so call this before making any changes.
              Callers must also return redraw=True for this reason.
        """
        if self.in_queue:
            return self

        if self.in_game:
            logger.info("Joining a new queue from a game. Leaving it")
            new_state = self.clear_lobby().leave_game().set_out_of_sync(False)
        elif self.lobby_players != self.alive_players:
            # This is a new queue and we have dirty state from a previous game
            # Clear the lobby
            logger.info("Joining a new queue and clearing the lobby due to dirty state")
            new_state = self.clear_lobby()
        else:
            # This is a new queue, but lobby_players and alive_players are in sync
            # This should not happen.
            if self.lobby_players:
                # Only log when keeping the lobby has an effect
                logger.warning(
                    "Joining a new queue with lobby_players and alive_players in "
                    "sync. Setting in_queue, but keeping the current lobby "
                    f"{self.lobby_players=}"
                )
            new_state = self

        # Assume all your current party members are in the lobby
        logger.info(f"Adding {self.party_members=} to the lobby")
        for party_member in self.party_members:
            new_state = new_state.add_to_lobby(party_member)

        return replace(new_state, in_queue=True)

    def leave_queue(self) -> Self:
        """
        Leave a queue by setting in_queue = False

        NOTE: The game starting counts as leaving the queue.
        """
        logger.info("Leaving the queue")
        return replace(self, in_queue=False)

    def join_game(self) -> Self:
        """Join a bedwars game"""
        logger.info("Joining game")
        return replace(
            self,
            last_game_start=self.now_func(),
            bedwars_duel=None,
            teams=frozenset(),
            tab_pending=frozenset(),
            who_in_game=False,
            tab_only=frozenset(),
        )

    def guess_game(self) -> Self:
        """
        Join a game that is already running, if not in a game

        Call this on lines that only show in a game: a rejoin has no start line.
        """
        if self.in_game:
            return self

        logger.info("Got an in-game line outside a game. Guessing the game start")
        new_state = self.leave_queue().join_game().set_out_of_sync(True)
        return replace(
            new_state, last_game_start=self.now_func() - GUESSED_SECONDS_IN_GAME
        )

    def join_duel(self) -> Self:
        """Join a bedwars duel of unknown type"""
        logger.info("Joining duel")
        return replace(self.join_game(), bedwars_duel="unknown")

    def set_bedwars_duel_type(self, duel_type: BedwarsDuelType) -> Self:
        """Set the type of the current bedwars duel"""
        logger.info(f"Setting bedwars duel type {duel_type}")
        return replace(self, bedwars_duel=duel_type)

    def leave_game(self) -> Self:
        """Leave a bedwars game or duel"""
        logger.info("Leaving game")
        return replace(
            self,
            last_game_start=None,
            bedwars_duel=None,
            teams=frozenset(),
            tab_pending=frozenset(),
            who_in_game=False,
            tab_only=frozenset(),
        )

    def _is_current_read(self, game_start: float | None) -> bool:
        """True if a tabcap read is from this game"""
        if game_start is None:
            logger.debug("Tabcap: dropping a read from outside a game")
            return False
        if game_start != self.last_game_start:
            logger.info("Tabcap: dropping a read from an old game")
            return False
        return True

    def add_teams(self, game_start: float | None, teams: Mapping[str, Team]) -> Self:
        """Add a tabcap read from the game game_start. The newest read wins"""
        if not self._is_current_read(game_start):
            return self

        new_teams = frozenset({**dict(self.teams), **teams}.items())
        if new_teams == self.teams:
            return self

        return replace(self, teams=new_teams)

    def add_players(
        self,
        game_start: float | None,
        press_id: int,
        players: Mapping[str, Team | None],
        unread: int,
    ) -> Self:
        """
        Put the players of a tabcap read (also rows with no team) in the lobby

        A read with no unread rows is the lobby. Else known names are added, and a
        new name only if a read of an earlier press in this game also had it: a
        misread can show another real player.
        """
        if not players or self.who_in_game or not self._is_current_read(game_start):
            return self

        read = frozenset(players)
        known = self.lobby_players | self.alive_players | self.party_members
        if unread == 0:
            dead = self.lobby_players - self.alive_players
            new_state = replace(
                self,
                lobby_players=read,
                alive_players=read - dead,
                tab_pending=frozenset(),
                out_of_sync=False,
                tab_only=read - (known - self.tab_only),
            )
        else:
            pending = dict(self.tab_pending)
            new = read - known
            confirmed = {
                name for name in new if pending.get(name, press_id) != press_id
            }
            add = (read & known) - self.lobby_players | confirmed
            new_state = self
            for username in add:
                new_state = new_state.add_to_lobby(username)
            # Keep the first press of a pending name
            new_pending = {name: press_id for name in new - confirmed} | {
                name: pid for name, pid in pending.items() if name not in add
            }
            new_state = replace(
                new_state,
                tab_pending=frozenset(new_pending.items()),
                tab_only=self.tab_only | confirmed,
            )

        return self if new_state == self else new_state

    @property
    def in_game(self) -> float | None:
        """Return True if the player is currently in a game"""
        return self.last_game_start is not None

    @property
    def time_in_game(self) -> float | None:
        """Time in seconds since the last game started"""
        if self.last_game_start is None:
            return None
        return self.now_func() - self.last_game_start

    def add_to_party(self, username: str) -> Self:
        """Add the given username to the party"""
        return replace(self, party_members=self.party_members | {username})

    def remove_from_party(self, username: str) -> Self:
        """Remove the given username from the party"""
        if username not in self.party_members:
            logger.warning(
                f"Tried removing {username} from the party, but they were not in it!"
            )
            return self

        return replace(self, party_members=self.party_members - {username})

    def clear_party(self) -> Self:
        """Remove all players from the party, except for yourself"""
        logger.info("Clearing the party")

        new_party: frozenset[str]
        if self.own_username is None:
            logger.warning("Own username is not set, party is now empty")
            new_party = frozenset()
        else:
            new_party = frozenset({self.own_username})

        return replace(self, party_members=new_party)

    def add_to_lobby(self, username: str) -> Self:
        """Add the given username to the lobby"""
        state = self._confirm(username)
        return replace(
            state,
            lobby_players=state.lobby_players | {username},
            alive_players=state.alive_players | {username},
        )

    def _confirm(self, username: str) -> Self:
        """
        A source other than tabcap gave this name

        Some letters differ only in size in the game font, so a tabcap name that
        differs only in case is a misread: keep this spelling.
        """
        same = {
            name for name in self.tab_only if name.casefold() == username.casefold()
        }
        if not same:
            return self
        misread = same - {username}
        return replace(
            self,
            tab_only=self.tab_only - same,
            lobby_players=self.lobby_players - misread,
            alive_players=self.alive_players - misread,
        )

    def set_lobby(self, new_lobby: Iterable[str]) -> Self:
        """Set the lobby to be the given lobby"""
        new_lobby_set = frozenset(new_lobby)
        return replace(
            self,
            lobby_players=new_lobby_set,
            alive_players=new_lobby_set,
            tab_only=frozenset(),
        )

    def set_who_lobby(self, new_lobby: Iterable[str]) -> Self:
        """Set the lobby from a /who reply. It wins over tabcap for the game"""
        return replace(
            self.set_lobby(new_lobby), who_in_game=self.last_game_start is not None
        )

    def clear_lobby(self) -> Self:
        """Remove all players from the lobby"""
        # Don't include yourself in the new lobby.
        # Your name usually appears as a join message anyway, and you may be nicked
        return self.set_lobby([])

    def mark_dead(self, username: str) -> Self:
        """Mark the given username as dead"""
        state = self._confirm(username)
        if username not in state.alive_players:
            # If the player was missing from lobby_players (due to missing /who)
            # we now know that they are, in fact, in the lobby, so simply add them
            return replace(state, lobby_players=state.lobby_players | {username})

        return replace(state, alive_players=state.alive_players - {username})

    def mark_alive(self, username: str) -> Self:
        """Mark the given username as alive"""
        state = self._confirm(username)

        if username in state.alive_players:
            logger.warning(
                f"Tried marking {username} as alive, but they were already alive!"
            )
            new_state = state
        else:
            new_state = replace(state, alive_players=state.alive_players | {username})

        if username not in state.lobby_players:
            logger.warning(
                f"Marked {username} as alive, but they were not in the lobby! "
                "Adding them to the lobby."
            )
            new_state = replace(
                new_state, lobby_players=state.lobby_players | {username}
            )

        return new_state

    def is_active(self, only_hypixel: bool) -> bool:
        """Return True if the overlay should process chat events"""
        return not only_hypixel or server_is_active(self.server)

    def set_server(self, server: Server) -> Self:
        """
        Set the current server

        Entering an inactive server clears the lobby, queue and game.
        The party is kept, as Hypixel keeps it for a while after you leave.
        Active -> active keeps the state so rejoining a game in progress works.
        """
        logger.info(f"Setting server {server}")
        new_state = replace(self, server=server)

        if server_is_active(server):
            return new_state

        return replace(
            new_state.clear_lobby().leave_queue().leave_game(), out_of_sync=False
        )

    def set_out_of_sync(self, out_of_sync: bool) -> Self:
        """Set out_of_sync"""
        if self.out_of_sync != out_of_sync:
            return replace(self, out_of_sync=out_of_sync)

        return self
