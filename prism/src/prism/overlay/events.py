from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import Enum, auto, unique
from typing import Literal, Union

from prism.overlay.tabcap.screenshot import Team

PartyRole = Literal["leader", "moderators", "members"]
BedwarsDuelType = Literal["regular", "rush"]


@unique
class EventType(Enum):
    # Initialization
    INITIALIZE_AS = auto()  # Initialize as the given username

    # Server
    SERVER_CONNECT = auto()  # You connect to a multiplayer server
    SINGLEPLAYER_START = auto()  # You start a singleplayer world

    # New nickname (/nick reuse)
    NEW_NICKNAME = auto()

    # Lobby join/leave
    LOBBY_SWAP = auto()  # You join a new lobby
    LOBBY_JOIN = auto()  # Someone joins your lobby
    LOBBY_LEAVE = auto()  # Someone leaves your lobby

    CHAT_MESSAGE = auto()  # Someone sends a message in chat

    # /who
    LOBBY_LIST = auto()  # You get a list of all players in your lobby

    # Party join/leave
    PARTY_ATTACH = auto()  # You join a party
    PARTY_DETACH = auto()  # You leave a party
    PARTY_JOIN = auto()  # Someone joins your party
    PARTY_LEAVE = auto()  # Someone leaves your party

    # /party list (/pl)
    PARTY_LIST_INCOMING = auto()  # The header of the party table
    PARTY_ROLE_LIST = auto()  # List of members or moderators, or the leader

    # Games
    BEDWARS_GAME_STARTING_SOON = auto()  # A bedwars game is starting soon
    START_BEDWARS_GAME = auto()  # A bedwars game has started
    BEDWARS_FINAL_KILL = auto()  # A final kill in bedwars
    BEDWARS_DISCONNECT = auto()  # A player disconnected in bedwars
    BEDWARS_RECONNECT = auto()  # A player reconnected in bedwars
    END_BEDWARS_GAME = auto()  # A bedwars game has ended
    BEDWARS_DUEL_TYPE = auto()  # The type of the bedwars duel that just started
    END_BEDWARS_DUEL = auto()  # A bedwars duel has ended

    # Commands /w !<command>
    WHISPER_COMMAND_SET_NICK = auto()

    # Teams read from a screenshot of the tab list
    TABCAP_READ = auto()


@dataclass
class InitializeAsEvent:
    username: str
    event_type: Literal[EventType.INITIALIZE_AS] = EventType.INITIALIZE_AS


@dataclass
class NewNicknameEvent:
    nick: str
    event_type: Literal[EventType.NEW_NICKNAME] = EventType.NEW_NICKNAME


@dataclass
class LobbySwapEvent:
    event_type: Literal[EventType.LOBBY_SWAP] = EventType.LOBBY_SWAP


@dataclass
class LobbyJoinEvent:
    username: str
    player_count: int
    player_cap: int
    event_type: Literal[EventType.LOBBY_JOIN] = EventType.LOBBY_JOIN


@dataclass
class LobbyLeaveEvent:
    username: str
    event_type: Literal[EventType.LOBBY_LEAVE] = EventType.LOBBY_LEAVE


@dataclass
class ChatMessageEvent:
    username: str
    message: str
    event_type: Literal[EventType.CHAT_MESSAGE] = EventType.CHAT_MESSAGE


@dataclass
class LobbyListEvent:
    usernames: list[str]
    event_type: Literal[EventType.LOBBY_LIST] = EventType.LOBBY_LIST


@dataclass
class PartyAttachEvent:
    username: str  # Leader
    event_type: Literal[EventType.PARTY_ATTACH] = EventType.PARTY_ATTACH


@dataclass
class PartyDetachEvent:
    event_type: Literal[EventType.PARTY_DETACH] = EventType.PARTY_DETACH


@dataclass
class PartyJoinEvent:
    usernames: list[str]
    event_type: Literal[EventType.PARTY_JOIN] = EventType.PARTY_JOIN


@dataclass
class PartyLeaveEvent:
    usernames: list[str]
    event_type: Literal[EventType.PARTY_LEAVE] = EventType.PARTY_LEAVE


@dataclass
class PartyListIncomingEvent:
    event_type: Literal[EventType.PARTY_LIST_INCOMING] = EventType.PARTY_LIST_INCOMING


@dataclass
class PartyMembershipListEvent:
    usernames: list[str]
    role: PartyRole  # The users' roles
    event_type: Literal[EventType.PARTY_ROLE_LIST] = EventType.PARTY_ROLE_LIST


@dataclass
class BedwarsGameStartingSoonEvent:
    seconds: int
    event_type: Literal[EventType.BEDWARS_GAME_STARTING_SOON] = (
        EventType.BEDWARS_GAME_STARTING_SOON
    )


@dataclass
class StartBedwarsGameEvent:
    is_bedwars_duel: bool
    event_type: Literal[EventType.START_BEDWARS_GAME] = EventType.START_BEDWARS_GAME


@dataclass
class BedwarsFinalKillEvent:
    dead_player: str
    raw_message: str
    event_type: Literal[EventType.BEDWARS_FINAL_KILL] = EventType.BEDWARS_FINAL_KILL


@dataclass
class BedwarsDisconnectEvent:
    username: str
    event_type: Literal[EventType.BEDWARS_DISCONNECT] = EventType.BEDWARS_DISCONNECT


@dataclass
class BedwarsReconnectEvent:
    username: str
    event_type: Literal[EventType.BEDWARS_RECONNECT] = EventType.BEDWARS_RECONNECT


@dataclass
class EndBedwarsGameEvent:
    event_type: Literal[EventType.END_BEDWARS_GAME] = EventType.END_BEDWARS_GAME


@dataclass
class BedwarsDuelTypeEvent:
    duel_type: BedwarsDuelType
    event_type: Literal[EventType.BEDWARS_DUEL_TYPE] = EventType.BEDWARS_DUEL_TYPE


@dataclass
class EndBedwarsDuelEvent:
    event_type: Literal[EventType.END_BEDWARS_DUEL] = EventType.END_BEDWARS_DUEL


@unique
class WhisperCommandType(Enum):
    SET_NICK = auto()


@dataclass
class WhisperCommandSetNickEvent:
    nick: str
    username: str | None
    event_type: Literal[EventType.WHISPER_COMMAND_SET_NICK] = (
        EventType.WHISPER_COMMAND_SET_NICK
    )


@dataclass
class ServerConnectEvent:
    host: str
    event_type: Literal[EventType.SERVER_CONNECT] = EventType.SERVER_CONNECT


@dataclass
class SingleplayerStartEvent:
    event_type: Literal[EventType.SINGLEPLAYER_START] = EventType.SINGLEPLAYER_START


@dataclass
class TabcapReadEvent:
    game_start: float | None  # last_game_start at the time of the screenshot
    teams: Mapping[str, Team]
    # The Tab press. Its reads are of the same pixels, so they repeat a misread
    press_id: int
    # All player rows read, also those with no team (respawning, spectator)
    players: Mapping[str, Team | None] = field(default_factory=dict)
    # Player rows that gave no name
    unread: int = 0
    event_type: Literal[EventType.TABCAP_READ] = EventType.TABCAP_READ


ClientEvent = Union[InitializeAsEvent, ServerConnectEvent, SingleplayerStartEvent]

# Events from the overlay itself, not from the log
InternalEvent = TabcapReadEvent

ChatEvent = Union[
    NewNicknameEvent,
    LobbySwapEvent,
    LobbyJoinEvent,
    LobbyLeaveEvent,
    ChatMessageEvent,
    LobbyListEvent,
    PartyAttachEvent,
    PartyDetachEvent,
    PartyJoinEvent,
    PartyLeaveEvent,
    PartyListIncomingEvent,
    PartyMembershipListEvent,
    BedwarsGameStartingSoonEvent,
    StartBedwarsGameEvent,
    BedwarsFinalKillEvent,
    BedwarsDisconnectEvent,
    BedwarsReconnectEvent,
    EndBedwarsGameEvent,
    BedwarsDuelTypeEvent,
    EndBedwarsDuelEvent,
    WhisperCommandSetNickEvent,
]

Event = Union[ClientEvent, ChatEvent, InternalEvent]
