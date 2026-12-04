import logging
import queue
import sys
import threading
import time
from collections.abc import Iterable, Iterator

from prism.flashlight.auth.manager import AuthManager
from prism.flashlight.notices import IncludeVersionUpdates, get_flashlight_notices
from prism.overlay.behaviour import get_and_cache_player
from prism.overlay.controller import OverlayController
from prism.overlay.current_player import CurrentPlayerThread
from prism.overlay.events import Event
from prism.overlay.keybinds import AlphanumericKey
from prism.overlay.process_event import process_events, queue_loglines
from prism.overlay.rich_presence import RPCThread

logger = logging.getLogger(__name__)

# How hard the notice checker tries. Notices are fetched once per launch, so a
# single failure otherwise costs the user every notice - including the new-version
# prompt - until they restart.
NOTICE_FETCH_ATTEMPTS = 3
NOTICE_RETRY_DELAY_SECONDS = 30.0


class ReadLogfileThread(threading.Thread):  # pragma: nocover
    """Thread that reads from the logfile and queues the events"""

    def __init__(self, controller: OverlayController, loglines: Iterable[str]) -> None:
        super().__init__(daemon=True)  # Don't block the process from exiting
        self.controller = controller
        self.loglines = loglines

    def run(self) -> None:
        """Read self.loglines and put the events on the state queue"""
        try:
            queue_loglines(self.loglines, self.controller)
        except Exception:
            logger.exception("Exception caught in logfile thread. Exiting the overlay.")
            # Without state updates the overlay will stop working -> force quit
            sys.exit(1)


class UpdateStateThread(threading.Thread):  # pragma: nocover
    """Thread that takes events from the queue and updates the state"""

    def __init__(self, controller: OverlayController) -> None:
        super().__init__(daemon=True)  # Don't block the process from exiting
        self.controller = controller

    def run(self) -> None:
        """Process the queued events forever"""
        try:
            process_events(_forever(self.controller.state_events), self.controller)
        except Exception:
            logger.exception(
                "Exception caught in state update thread. Exiting the overlay."
            )
            # Without state updates the overlay will stop working -> force quit
            sys.exit(1)


def _forever(q: "queue.Queue[Event]") -> Iterator[Event]:  # pragma: nocover
    while True:
        yield q.get()


class GetStatsThread(threading.Thread):  # pragma: nocover
    """Thread that downloads and stores players' stats to cache"""

    def __init__(
        self,
        controller: OverlayController,
    ) -> None:
        super().__init__(daemon=True)  # Don't block the process from exiting
        self.controller = controller

    def run(self) -> None:
        """Get requested stats from the queue and download them"""
        try:
            while True:
                username = self.controller.requested_stats_queue.get()

                # Small optimization in case the player left or we switched lobbies
                # between first seeing them and now getting to the request
                # NOTE: We always allow own_username to enable the discord RPC thread
                #       to make requests to compute session stats
                state = self.controller.state
                if username in state.lobby_players or username == state.own_username:
                    get_and_cache_player(
                        username=username,
                        completed_queue=self.controller.completed_stats_queue,
                        controller=self.controller,
                    )
                else:
                    logger.info(f"Skipping get_stats for {username} because they left")
                    # Uncache the pending stats so that if we see them again we will
                    # issue another request, instead of waiting for this one.
                    self.controller.player_cache.uncache_player(username)

                self.controller.requested_stats_queue.task_done()
        except Exception:
            logger.exception("Exception caught in stats thread. Exiting.")
            # Since we spawn multiple stats threads at the start, we can afford some
            # casualties without the overlay completely breaking


class NoticeCheckerThread(threading.Thread):  # pragma: nocover
    """Check the flashlight API for any notices to show to the user"""

    def __init__(
        self,
        controller: OverlayController,
        auth: AuthManager,
    ) -> None:
        super().__init__(daemon=True)  # Don't block the process from exiting
        self.controller = controller
        self.auth = auth

    def run(self) -> None:
        """Fetch the notices and store them in the controller"""
        settings = self.controller.settings
        include_version_updates: IncludeVersionUpdates
        if not settings.check_for_updates:
            include_version_updates = "none"
        elif settings.include_patch_updates:
            include_version_updates = "all"
        else:
            include_version_updates = "minor"

        # Retried, because this thread runs once per launch and it is how users
        # learn that a new version exists. A single failure - a flaky network, or
        # the auth session not being established yet - used to mean no notices at
        # all until the next restart.
        for attempt in range(NOTICE_FETCH_ATTEMPTS):
            if attempt > 0:
                time.sleep(NOTICE_RETRY_DELAY_SECONDS)

            notices = get_flashlight_notices(
                auth=self.auth,
                user_id=settings.user_id,
                include_version_updates=include_version_updates,
            )
            if notices is not None:
                self.controller.flashlight_notices = notices
                return

        logger.warning(
            f"Giving up on fetching flashlight notices "
            f"after {NOTICE_FETCH_ATTEMPTS} attempts"
        )


class AutoWhoThread(threading.Thread):  # pragma: nocover
    """Thread that types /who on request, unless cancelled"""

    def __init__(self, controller: OverlayController) -> None:
        super().__init__(daemon=True)  # Don't block the process from exiting
        self.controller = controller

    def run(self) -> None:
        """Wait for requests, check if not cancelled, then type /who"""
        if sys.platform == "darwin":  # Not supported on macOS
            return

        try:
            from pynput.keyboard import Controller, Key, KeyCode

            keyboard = Controller()

            while True:
                # Wait until autowho is requested
                self.controller.autowho_event.wait()

                if not self.controller.settings.autowho:
                    self.controller.autowho_event.clear()
                    continue

                # NOTE: The delay must not be zero!
                # The bedwars game start event is parsed also at the end of a game.
                # We cancel this by parsing a bedwars game end event right after, but
                # need to give a bit of time for the state updater thread to process
                # this event so we don't send /who at the end of a game as well.
                time.sleep(self.controller.settings.autowho_delay)

                if not self.controller.autowho_event.is_set():
                    # Autowho was cancelled
                    continue

                self.controller.autowho_event.clear()

                chat_hotkey = self.controller.settings.chat_hotkey
                chat_keycode: KeyCode
                if isinstance(chat_hotkey, AlphanumericKey):
                    chat_keycode = KeyCode.from_char(chat_hotkey.char)
                elif chat_hotkey.vk is not None:
                    chat_keycode = KeyCode.from_vk(chat_hotkey.vk)
                else:
                    logger.error(f"Invalid chat hotkey {chat_hotkey}")
                    continue

                keyboard.tap(chat_keycode)
                time.sleep(0.1)
                keyboard.type("/who")
                keyboard.tap(Key.enter)
        except Exception:
            logger.exception("Exception caught in autowho thread. Exiting.")
            # We let the overlay keep working if the autowho thread dies


def start_threads(
    controller: OverlayController, loglines: Iterable[str], auth: AuthManager
) -> None:  # pragma: nocover
    """Spawn threads that perform the state updates and stats downloading"""

    # Spawn threads for reading the logfile and updating state
    UpdateStateThread(controller=controller).start()
    ReadLogfileThread(controller=controller, loglines=loglines).start()

    # Spawn threads for downloading stats
    for i in range(controller.settings.stats_thread_count):
        GetStatsThread(controller=controller).start()

    CurrentPlayerThread(controller=controller, sleep=time.sleep, timeout=15).start()

    RPCThread(controller=controller).start()

    AutoWhoThread(controller=controller).start()

    # Spawn thread to check for flashlight information
    NoticeCheckerThread(
        controller=controller,
        auth=auth,
    ).start()
