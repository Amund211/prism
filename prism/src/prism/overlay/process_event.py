import logging
from collections.abc import Iterable, Iterator
from dataclasses import replace

from prism.overlay.behaviour import bedwars_game_ended, set_nickname
from prism.overlay.controller import OverlayController
from prism.overlay.events import Event, EventType
from prism.overlay.parsing import parse_logline
from prism.overlay.server import Server, server_is_active
from prism.overlay.state import OverlayState

logger = logging.getLogger(__name__)


# Late players of the game itself can join 0-1 s after the start line.
# NOTE: During fast_forward_state the time in game is ~0, so a requeue is missed.
MIN_SECONDS_IN_GAME_TO_REQUEUE = 10

# Hypixel sends these only in a game. /who gives no list in a pre-game lobby.
IN_GAME_EVENTS = (
    EventType.LOBBY_LIST,
    EventType.BEDWARS_FINAL_KILL,
    EventType.BEDWARS_DISCONNECT,
    EventType.BEDWARS_RECONNECT,
)


def join_new_queue(
    controller: OverlayController, state: OverlayState
) -> tuple[OverlayState, bool]:
    """Join a new queue from a lobby join/leave. Return the state and redraw"""
    time_in_game = state.time_in_game
    if time_in_game is not None:
        if time_in_game < MIN_SECONDS_IN_GAME_TO_REQUEUE:
            logger.info("Ignoring a lobby join/leave right after the game start")
            return state, False

        # Requeue from a game you were eliminated from: the game has no end line
        if state.bedwars_duel is None:
            bedwars_game_ended(controller)
        if controller.ready:
            controller.autowho_event.clear()

    # Reset the users preference for showing the overlay
    controller.wants_shown = None
    # join_queue may change the lobby -> redraw
    return state.join_queue(), True


def process_event(
    controller: OverlayController, event: Event
) -> tuple[OverlayState, bool]:
    """Return an updated OverlayState, and a boolean flag redraw"""
    # Store a persistent view to the current state
    state = controller.state

    if event.event_type is EventType.INITIALIZE_AS:
        # Initializing means the player restarted/switched accounts -> clear the state
        logger.info(f"Playing as {event.username}. Cleared party and lobby.")

        new_state = replace(state, own_username=event.username, server=None)
        return (
            new_state.clear_party()
            .clear_lobby()
            .leave_queue()
            .leave_game()
            .set_out_of_sync(False),
            True,
        )

    if event.event_type in (EventType.SERVER_CONNECT, EventType.SINGLEPLAYER_START):
        server = (
            Server.from_host(event.host)
            if event.event_type is EventType.SERVER_CONNECT
            else Server.singleplayer()
        )
        logger.info(f"Connected to {server}")

        if not server_is_active(server):
            if controller.ready:
                controller.autowho_event.clear()
            controller.wants_shown = None

        return state.set_server(server), True

    if event.event_type is EventType.TABCAP_READ:
        new_state = state.add_teams(event.game_start, event.teams)
        if controller.settings.tabcap_behavior(capture_supported=True).add_players:
            new_state = new_state.add_players(
                event.game_start, event.press_id, event.players, event.unread
            )
        return new_state, new_state is not state

    # All remaining events are chat events
    if not state.is_active(controller.settings.only_activate_on_hypixel):
        return state, False

    if event.event_type in IN_GAME_EVENTS:
        state = state.guess_game()

    if event.event_type is EventType.NEW_NICKNAME:
        # User got a new nickname
        logger.info(f"Setting new nickname {event.nick}={state.own_username}")
        if state.own_username is None:
            logger.warning(
                f"Own username is not set, could not add denick entry for {event.nick}."
            )
            return state, False

        set_nickname(
            username=state.own_username, nick=event.nick, controller=controller
        )

        # set_nickname sets redraw_flag
        return state, False

    if event.event_type is EventType.LOBBY_SWAP:
        # Changed lobby -> clear the lobby
        logger.info("Received lobby swap. Clearing the lobby")

        if controller.ready:
            controller.autowho_event.clear()

        # Leaving the queue to a new lobby
        # Reset the users preference for showing the overlay
        controller.wants_shown = None

        return (
            state.clear_lobby().set_out_of_sync(False).leave_queue().leave_game(),
            True,
        )

    if event.event_type is EventType.LOBBY_LIST:
        # Results from /who -> override lobby_players
        logger.info(
            f"Updating lobby players from who command: '{', '.join(event.usernames)}'"
        )

        # Show the overlay when you type /who
        # If the game has just started (the overlay is still shown, but automatically
        # hiding soon), we let the overlay automatically hide itself
        # If the game has not just started, we assume the user wants the overlay
        # permanently shown, so we set the preference
        # TODO: Setting for hide_timeout
        time_in_game = state.time_in_game
        if (
            time_in_game is None
            or controller.settings.autohide_timeout - time_in_game < 1
        ):
            # The overlay will be hidden in less than a second
            controller.wants_shown = True

        # Doing /who while in game, we only get the alive players, so the lobby may
        # still be out of sync. We ignore that here to avoid getting stuck with an
        # out of sync warning for an entire game
        # Also: We set the entire lobby, and not just the alive players here to avoid
        # issues where you type /who at the start of a new queue, when the overlay
        # missed that you left the game (e.g. a requeue during fast_forward_state)
        return state.set_out_of_sync(False).set_who_lobby(event.usernames), True

    if event.event_type is EventType.LOBBY_JOIN:
        # NOTE: Usernames from these events are anonymized by Hypixel
        if event.player_cap < 8:
            logger.debug("Gamemode has too few players to be bedwars. Skipping.")
            return state, False

        if state.in_queue:
            # Performance optimization to not have to redraw
            return state, False

        return join_new_queue(controller, state)

    if event.event_type is EventType.LOBBY_LEAVE:
        # Someone left the lobby -> Remove them from the lobby
        logger.info(f"{event.username} left your lobby")

        if state.in_queue:
            # Performance optimization to not have to redraw
            return state, False

        return join_new_queue(controller, state)

    if event.event_type is EventType.PARTY_DETACH:
        # Leaving the party -> remove all but yourself from the party
        logger.info("Leaving the party, clearing all members")

        return state.clear_party(), True

    if event.event_type is EventType.PARTY_ATTACH:
        # You joined a player's party -> add them to your party

        logger.info(f"Joined {event.username}'s party")

        # Make sure the party is clean to start with
        return state.clear_party().add_to_party(event.username), True

    if event.event_type is EventType.PARTY_JOIN:
        # Someone joined your party -> add them to your party
        new_state = state
        for username in event.usernames:
            new_state = new_state.add_to_party(username)

        logger.info(f"{', '.join(event.usernames)} joined your party")

        return new_state, True

    if event.event_type is EventType.PARTY_LEAVE:
        if state.own_username in event.usernames:
            # You left the party -> clear the party instead
            return state.clear_party(), True

        new_state = state

        # Someone left your party -> remove them from your party
        for username in event.usernames:
            new_state = new_state.remove_from_party(username)

        logger.info(f"{', '.join(event.usernames)} left your party")

        return new_state, True

    if event.event_type is EventType.PARTY_LIST_INCOMING:
        # This is a response from /pl (/party list)
        # In the following lines we will get all the party members -> clear the party

        logger.debug(
            "Receiving response from /pl -> clearing party and awaiting further data"
        )

        # No need to redraw as we're waiting for further input
        return state.clear_party(), False

    if event.event_type is EventType.PARTY_ROLE_LIST:
        logger.info(f"Adding party {event.role} {', '.join(event.usernames)} from /pl")

        new_state = state
        for username in event.usernames:
            new_state = new_state.add_to_party(username)

        return new_state, True

    if event.event_type is EventType.BEDWARS_GAME_STARTING_SOON:
        # Bedwars game is starting soon
        logger.info(f"Bedwars game starting soon {event.seconds} second(s)")

        return state, False

    if event.event_type is EventType.START_BEDWARS_GAME:
        # Bedwars game has started
        logger.info(f"Bedwars game starting (duel={event.is_bedwars_duel})")

        if event.is_bedwars_duel:
            # Rush duels have the same title. Wait for BEDWARS_DUEL_TYPE to autowho.
            controller.wants_shown = None
            return state.leave_queue().join_duel().set_out_of_sync(True), False

        if controller.ready:
            controller.autowho_event.set()

        # Leaving the queue and starting a game
        # Reset the users preference for showing the overlay
        controller.wants_shown = None

        return state.leave_queue().join_game().set_out_of_sync(True), False

    if event.event_type is EventType.BEDWARS_FINAL_KILL:
        # Bedwars final kill
        logger.info(f"Final kill: {event.dead_player} - {event.raw_message}")

        return state.mark_dead(event.dead_player), True

    if event.event_type is EventType.BEDWARS_DISCONNECT:
        # Bedwars disconnect
        logger.info(f"Player disconnected: {event.username}")

        return state.mark_dead(event.username), True

    if event.event_type is EventType.BEDWARS_RECONNECT:
        # Bedwars reconnect
        logger.info(f"Player reconnected: {event.username}")

        return state.mark_alive(event.username), True

    if event.event_type is EventType.END_BEDWARS_GAME:
        # Bedwars game has ended
        logger.info("Bedwars game ended")
        bedwars_game_ended(controller)

        if controller.ready:
            controller.autowho_event.clear()

        return state.clear_lobby().set_out_of_sync(False).leave_game(), True

    if event.event_type is EventType.BEDWARS_DUEL_TYPE:
        # The banner description comes in the same tick as the title.
        # Ignore it if it does not belong to a duel that just started (fail closed).
        time_in_game = state.time_in_game
        if state.bedwars_duel != "unknown" or time_in_game is None or time_in_game >= 1:
            logger.info(f"Ignoring bedwars duel type {event.duel_type}")
            return state, False

        logger.info(f"Bedwars duel type {event.duel_type}")

        if controller.ready:
            if event.duel_type == "regular":
                controller.autowho_event.set()
            else:
                # Never autowho in rush duels
                controller.autowho_event.clear()

        return state.set_bedwars_duel_type(event.duel_type), False

    if event.event_type is EventType.END_BEDWARS_DUEL:
        # No bedwars_game_ended, as bedwars stats do not change in duels
        logger.info("Bedwars duel ended")

        if controller.ready:
            controller.autowho_event.clear()

        return state.clear_lobby().set_out_of_sync(False).leave_game(), True

    if event.event_type is EventType.WHISPER_COMMAND_SET_NICK:
        # User set a nick with /w !nick=username
        logger.info(f"Setting nick from whisper command {event.nick}={event.username}")

        # NOTE: Make sure not to deadlock
        set_nickname(username=event.username, nick=event.nick, controller=controller)

        # set_nickname sets redraw_flag
        return state, False

    if event.event_type is EventType.CHAT_MESSAGE:
        if state.in_queue or state.in_game:
            # The player has revealed themselves in the pre-game lobby/queue
            # Add them to the lobby
            return state.add_to_lobby(event.username), True
        return state, False


def parse_loglines(loglines: Iterable[str]) -> Iterator[Event]:
    """The events in the loglines"""
    for line in loglines:
        event = parse_logline(line)
        if event is not None:
            yield event


def fast_forward_state(controller: OverlayController, loglines: Iterable[str]) -> None:
    """
    Process the state changes for each logline without outputting anything

    NOTE: Caller must ensure exclusive write-access to controller.state
    """
    logger.info("Fast forwarding state")
    for event in parse_loglines(loglines):
        controller.state, redraw = process_event(controller, event)
    logger.info("Done fast forwarding state")


def queue_loglines(loglines: Iterable[str], controller: OverlayController) -> None:
    """Put the events in the loglines on the state thread's queue"""
    for event in parse_loglines(loglines):
        controller.state_events.put(event)


def process_events(events: Iterable[Event], controller: OverlayController) -> None:
    """
    Update state and set the redraw event

    NOTE: Caller must ensure exclusive write-access to controller.state
    """
    for event in events:
        controller.state, redraw = process_event(controller, event)

        if redraw:
            # Tell the main thread we need a redraw
            controller.redraw_event.set()
