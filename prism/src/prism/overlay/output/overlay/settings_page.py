import functools
import logging
import string
import sys
import tkinter as tk
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

from prism.overlay.behaviour import update_settings
from prism.overlay.controller import OverlayController
from prism.overlay.directories import TABCAP_CAPTURES_DIR
from prism.overlay.keybinds import AlphanumericKey, Key
from prism.overlay.microsoft_account import (
    MANAGE_SIGNINS_URL,
    AccountView,
    MicrosoftAccount,
)
from prism.overlay.output.cells import (
    ALL_COLUMN_NAMES_ORDERED,
    DEFAULT_COLUMN_ORDER,
    ColumnName,
    str_is_column_name,
)
from prism.overlay.output.config import (
    DEFAULT_BBLR_CONFIG,
    DEFAULT_BEDS_CONFIG,
    DEFAULT_FINALS_CONFIG,
    DEFAULT_FKDR_CONFIG,
    DEFAULT_INDEX_CONFIG,
    DEFAULT_KDR_CONFIG,
    DEFAULT_KILLS_CONFIG,
    DEFAULT_SESSIONTIME_CONFIG,
    DEFAULT_STARS_CONFIG,
    DEFAULT_WINS_CONFIG,
    DEFAULT_WINSTREAK_CONFIG,
    DEFAULT_WLR_CONFIG,
    RatingConfig,
    RatingConfigCollection,
    default_levels_for_sort_order,
)
from prism.overlay.output.overlay.gui_components import (
    InfoIcon,
    KeybindSelector,
    OrderedMultiSelect,
    ScrollableFrame,
    ToggleButton,
    Tooltip,
)
from prism.overlay.output.overlay.stats_table_preview import StatsTablePreview
from prism.overlay.output.overlay.utils import open_url
from prism.overlay.settings import NickValue, Settings, SettingsDict
from prism.overlay.tabcap.worker import capture_supported
from prism.overlay.thread_count import recommend_stats_thread_count
from prism.player import KnownPlayer, Player
from prism.utils import is_uuid

logger = logging.getLogger(__name__)

if TYPE_CHECKING:  # pragma: nocover
    from prism.overlay.output.overlay.stats_overlay import StatsOverlay


class SupportSection:  # pragma: nocover
    def __init__(self, parent: "SettingsPage") -> None:
        self.frame = parent.make_section("Support and Feedback")

        discord_button = tk.Button(
            self.frame,
            text="Join the Discord!",
            font=("Consolas", 14),
            foreground="white",
            background="#5865F2",
            command=functools.partial(open_url, "https://discord.gg/k4FGUnEHYg"),
            relief="flat",
            cursor="hand2",
        )
        discord_button.pack(side=tk.TOP)
        parent.make_widgets_scrollable(discord_button)


class MicrosoftAccountSection:  # pragma: nocover
    """Sign in and out of Microsoft. Acts at once - not part of on_save."""

    def __init__(self, parent: "SettingsPage", account: MicrosoftAccount) -> None:
        self.account = account
        self.frame = parent.make_section("Microsoft account")
        self.frame.columnconfigure(0, weight=1)

        def make_label(row: int, font_size: int, color: str = "white") -> tk.Label:
            label = tk.Label(
                self.frame,
                font=("Consolas", font_size),
                foreground=color,
                background="black",
                justify=tk.CENTER,
                wraplength=400,
            )
            label.grid(row=row, column=0, columnspan=2)
            return label

        self.info_label = make_label(0, 12)
        self.status_label = make_label(1, 10)
        self.message_label = make_label(2, 10, color="orange")

        self.start_url_variable = tk.StringVar()
        self.start_url_entry = tk.Entry(
            self.frame,
            textvariable=self.start_url_variable,
            state="readonly",
            readonlybackground="black",
            foreground="white",
        )
        self.start_url_entry.grid(row=3, column=0, sticky=tk.W + tk.E)
        self.copy_button = tk.Button(
            self.frame,
            text="COPY LINK",
            font=("Consolas", 10),
            foreground="white",
            background="black",
            command=self._copy_start_url,
            relief="flat",
            cursor="hand2",
        )
        self.copy_button.grid(row=3, column=1, padx=(5, 0))

        buttons_frame = tk.Frame(self.frame, background="black")
        buttons_frame.grid(row=4, column=0, columnspan=2, pady=(3, 0))
        self.primary_button = tk.Button(
            buttons_frame,
            font=("Consolas", 12),
            foreground="white",
            background="#2F2F2F",
            disabledforeground="gray",
            relief="flat",
            cursor="hand2",
        )
        self.primary_button.pack(side=tk.LEFT)
        self.manage_button = tk.Button(
            buttons_frame,
            text="Manage sign-ins",
            font=("Consolas", 12),
            foreground="white",
            background="black",
            command=functools.partial(open_url, MANAGE_SIGNINS_URL),
            relief="flat",
            cursor="hand2",
        )

        self.confirm_frame = tk.Frame(self.frame, background="black")
        self.confirm_frame.grid(row=5, column=0, columnspan=2)
        confirm_label = tk.Label(
            self.confirm_frame,
            text=(
                "This also signs out every browser and other overlay "
                "signed in to this account. Sign out?"
            ),
            font=("Consolas", 10),
            foreground="orange",
            background="black",
            justify=tk.CENTER,
            wraplength=400,
        )
        confirm_label.pack(side=tk.TOP)
        confirm_buttons_frame = tk.Frame(self.confirm_frame, background="black")
        confirm_buttons_frame.pack(side=tk.TOP)
        confirm_yes_button = tk.Button(
            confirm_buttons_frame,
            text="Sign out everywhere",
            font=("Consolas", 10),
            foreground="white",
            background="#8B0000",
            command=self._confirm_sign_out,
            relief="flat",
            cursor="hand2",
        )
        confirm_yes_button.pack(side=tk.LEFT)
        confirm_no_button = tk.Button(
            confirm_buttons_frame,
            text="Keep me signed in",
            font=("Consolas", 10),
            foreground="white",
            background="black",
            command=lambda: self._set_confirming(False),
            relief="flat",
            cursor="hand2",
        )
        confirm_no_button.pack(side=tk.LEFT, padx=(5, 0))

        parent.make_widgets_scrollable(
            self.info_label,
            self.status_label,
            self.message_label,
            self.start_url_entry,
            self.copy_button,
            buttons_frame,
            self.primary_button,
            self.manage_button,
            self.confirm_frame,
            confirm_label,
            confirm_buttons_frame,
            confirm_yes_button,
            confirm_no_button,
        )

        self._confirming = False
        # Rendered on page open, so the name lookup waits until it is needed
        self._rendered: tuple[AccountView, bool] | None = None

    def page_opened(self) -> None:
        self._confirming = False
        self.account.page_opened()
        self.update()

    def update(self) -> None:
        """Show the latest state. Called from the overlay's update loop."""
        view = self.account.view()
        if not view.signed_in or not view.can_sign_out:
            self._confirming = False

        if self._rendered == (view, self._confirming):
            return
        self._rendered = (view, self._confirming)
        self._render(view)

    def _set_confirming(self, confirming: bool) -> None:
        self._confirming = confirming
        self.update()

    def _confirm_sign_out(self) -> None:
        self._confirming = False
        self.account.sign_out()
        self.update()

    def _copy_start_url(self) -> None:
        self.frame.clipboard_clear()
        self.frame.clipboard_append(self.start_url_variable.get())

    @staticmethod
    def _show(widget: tk.Label, text: str | None) -> None:
        if text is None:
            widget.grid_remove()
        else:
            widget.configure(text=text)
            widget.grid()

    def _render(self, view: AccountView) -> None:
        if view.signed_in:
            self.info_label.configure(text=f"Signed in as {view.name}")
            self.primary_button.configure(
                text="Sign out everywhere",
                command=lambda: self._set_confirming(True),
                state=(
                    tk.NORMAL
                    if view.can_sign_out and not self._confirming
                    else tk.DISABLED
                ),
            )
            self.manage_button.pack(side=tk.LEFT, padx=(5, 0))
        else:
            self.info_label.configure(
                text=(
                    "Sign in with your Minecraft account to get increased "
                    "usage limits."
                )
            )
            if view.can_cancel:
                self.primary_button.configure(
                    text="Cancel", command=self.account.cancel_sign_in, state=tk.NORMAL
                )
            else:
                self.primary_button.configure(
                    text="Sign in with Microsoft",
                    command=self.account.sign_in,
                    state=tk.NORMAL if view.can_sign_in else tk.DISABLED,
                )
            self.manage_button.pack_forget()

        self._show(self.status_label, view.status)
        self._show(self.message_label, view.message)

        if view.start_url is None:
            self.start_url_variable.set("")
            self.start_url_entry.grid_remove()
            self.copy_button.grid_remove()
        else:
            self.start_url_variable.set(view.start_url)
            self.start_url_entry.grid()
            self.copy_button.grid()

        if self._confirming:
            self.confirm_frame.grid()
        else:
            self.confirm_frame.grid_remove()


@dataclass(frozen=True, slots=True)
class UrchinSettings:
    """Settings for the UrchinSection"""

    urchin_api_key: str | None


class UrchinSection:  # pragma: nocover
    def __init__(self, parent: "SettingsPage") -> None:
        self.frame = parent.make_section(
            "Urchin API",
            info=(
                "Prism uses the Urchin API to check if players are known cheaters or "
                "snipers.\n\nThis works out of the box, but you can provide your own "
                "API key to get access to your private tags.\n\n"
                "Visit https://urchin.ws/ for more information."
            ),
        )
        self.frame.columnconfigure(0, weight=0)

        api_key_label = tk.Label(
            self.frame,
            text="API key/URL: ",
            font=("Consolas", 12),
            foreground="white",
            background="black",
        )
        api_key_label.grid(row=1, column=0, sticky=tk.E)

        self.urchin_api_key_variable = tk.StringVar()
        self.urchin_api_key_entry = tk.Entry(
            self.frame, show="*", textvariable=self.urchin_api_key_variable
        )

        self.urchin_api_key_entry.grid(row=1, column=1, sticky=tk.W + tk.E)
        self.frame.columnconfigure(1, weight=1)

        show_button = tk.Button(
            self.frame,
            text="SHOW",
            font=("Consolas", 10),
            foreground="black",
            background="gray",
            activebackground="red",
            command=lambda: self.urchin_api_key_entry.config(show=""),
            relief="flat",
            cursor="hand2",
        )
        show_button.grid(row=1, column=2, padx=(5, 0))

        paste_button = tk.Button(
            self.frame,
            text="PASTE",
            font=("Consolas", 10),
            foreground="white",
            background="black",
            command=self._paste_from_clipboard,
            relief="flat",
            cursor="hand2",
        )
        paste_button.grid(row=1, column=3, padx=(5, 0))

        clear_button = tk.Button(
            self.frame,
            text="X",
            font=("Consolas", 10),
            foreground="red",
            background="black",
            command=lambda: self.urchin_api_key_variable.set(""),
            relief="flat",
            cursor="hand2",
        )
        clear_button.grid(row=1, column=4, padx=(5, 0))

        parent.make_widgets_scrollable(
            api_key_label,
            self.urchin_api_key_entry,
            show_button,
            paste_button,
            clear_button,
        )

    def _paste_from_clipboard(self) -> None:
        """Paste the API key from clipboard into the entry field"""
        # Hide the key again in case it was shown
        self.urchin_api_key_entry.config(show="*")

        try:
            clipboard_content = self.urchin_api_key_entry.clipboard_get()
        except tk.TclError:
            # Clipboard is empty or contains non-text data
            logger.exception("Failed to get clipboard content for urchin API key/URL")
        else:
            potential_key = self._potential_key_from_raw_string(clipboard_content)
            if is_uuid(potential_key):
                self.urchin_api_key_variable.set(potential_key)
            else:
                self.urchin_api_key_variable.set("**INVALID KEY/URL**")
                self.urchin_api_key_entry.config(show="")

    def set(self, settings: UrchinSettings) -> None:
        """Set the state of this section"""
        self.urchin_api_key_entry.config(show="*")
        self.urchin_api_key_variable.set(settings.urchin_api_key or "")

    def _potential_key_from_raw_string(self, value: str) -> str:
        value = value.strip().lower()

        if "key=" in value:
            # Handle:
            # https://urchin.ws/cubelify?id={{id}}&name={{name}}&sources={{sources}}&key=01234567-89ab-cdef-0123-456789abcdef
            value = value.split("key=")[-1]

        return "".join(c for c in value if c in string.hexdigits + "-")

    def get(self) -> UrchinSettings:
        """Get the state of this section"""
        value = self.urchin_api_key_variable.get()

        value = self._potential_key_from_raw_string(value)

        key = value if is_uuid(value) else None

        return UrchinSettings(
            urchin_api_key=key,
        )


@dataclass(frozen=True, slots=True)
class GeneralSettings:
    """Settings for the GeneralSettingSection"""

    autodenick_teammates: bool
    autoselect_logfile: bool
    only_activate_on_hypixel: bool
    show_on_tab: bool
    show_on_tab_keybind: Key
    check_for_updates: bool
    include_patch_updates: bool
    use_included_certs: bool


class GeneralSettingSection:  # pragma: nocover
    def __init__(self, parent: "SettingsPage") -> None:
        self.frame = parent.make_section("General Settings")
        self.frame.columnconfigure(0, weight=0)

        autodenick_label = tk.Label(
            self.frame,
            text="Autodenick teammates: ",
            font=("Consolas", 12),
            foreground="white",
            background="black",
        )
        autodenick_label.grid(row=0, column=0, sticky=tk.E)
        self.autodenick_teammates_toggle = ToggleButton(self.frame)
        self.autodenick_teammates_toggle.button.grid(row=0, column=1)
        parent.make_widgets_scrollable(
            autodenick_label,
            self.autodenick_teammates_toggle.button,
        )

        autoselect_label = tk.Label(
            self.frame,
            text="Autoselect logfile: ",
            font=("Consolas", 12),
            foreground="white",
            background="black",
        )
        autoselect_label.grid(row=1, column=0, sticky=tk.E)
        self.autoselect_logfile_toggle = ToggleButton(self.frame)
        self.autoselect_logfile_toggle.button.grid(row=1, column=1)
        parent.make_widgets_scrollable(
            autoselect_label,
            self.autoselect_logfile_toggle.button,
        )

        only_activate_on_hypixel_label = tk.Label(
            self.frame,
            text="Only activate on Hypixel: ",
            font=("Consolas", 12),
            foreground="white",
            background="black",
        )
        only_activate_on_hypixel_label.grid(row=2, column=0, sticky=tk.E)
        self.only_activate_on_hypixel_toggle = ToggleButton(self.frame)
        self.only_activate_on_hypixel_toggle.button.grid(row=2, column=1)
        parent.make_widgets_scrollable(
            only_activate_on_hypixel_label,
            self.only_activate_on_hypixel_toggle.button,
        )

        def disable_keybind_selector(enabled: bool) -> None:
            self.show_on_tab_keybind_selector.button.config(
                state=tk.NORMAL if enabled else tk.DISABLED,
                cursor="hand2" if enabled else "arrow",
            )

        show_on_tab_label = tk.Label(
            self.frame,
            text="Show overlay on tab: ",
            font=("Consolas", 12),
            foreground="white",
            background="black",
        )
        show_on_tab_label.grid(row=3, column=0, sticky=tk.E)
        self.show_on_tab_toggle = ToggleButton(
            self.frame, toggle_callback=disable_keybind_selector
        )
        self.show_on_tab_toggle.button.grid(row=3, column=1)
        parent.make_widgets_scrollable(
            show_on_tab_label,
            self.show_on_tab_toggle.button,
        )

        show_on_tab_hotkey_label = tk.Label(
            self.frame,
            text="Show on tab hotkey: ",
            font=("Consolas", 12),
            foreground="white",
            background="black",
        )
        show_on_tab_hotkey_label.grid(row=4, column=0, sticky=tk.E)
        self.show_on_tab_keybind_selector = KeybindSelector(self.frame)
        self.show_on_tab_keybind_selector.button.grid(row=4, column=1)
        parent.make_widgets_scrollable(
            show_on_tab_hotkey_label,
            self.show_on_tab_keybind_selector.button,
        )

        def disable_include_patch_updates_toggle(enabled: bool) -> None:
            self.include_patch_updates_toggle.button.config(
                state=tk.NORMAL if enabled else tk.DISABLED,
                cursor="hand2" if enabled else "arrow",
            )

        check_for_updates_label = tk.Label(
            self.frame,
            text="Check for major version updates: ",
            font=("Consolas", 12),
            foreground="white",
            background="black",
        )
        check_for_updates_label.grid(row=5, column=0, sticky=tk.E)
        self.check_for_updates_toggle = ToggleButton(
            self.frame, toggle_callback=disable_include_patch_updates_toggle
        )
        self.check_for_updates_toggle.button.grid(row=5, column=1)
        parent.make_widgets_scrollable(
            check_for_updates_label,
            self.check_for_updates_toggle.button,
        )

        include_patch_updates_label = tk.Label(
            self.frame,
            text="Check for minor version updates: ",
            font=("Consolas", 12),
            foreground="white",
            background="black",
        )
        include_patch_updates_label.grid(row=6, column=0, sticky=tk.E)
        self.include_patch_updates_toggle = ToggleButton(self.frame)
        self.include_patch_updates_toggle.button.grid(row=6, column=1)
        parent.make_widgets_scrollable(
            include_patch_updates_label,
            self.include_patch_updates_toggle.button,
        )

        use_included_certs_label = tk.Label(
            self.frame,
            text="Use included ssl certificates:\n*Requires restart*",
            font=("Consolas", 10),
            foreground="white",
            background="black",
        )
        use_included_certs_label.grid(row=7, column=0, sticky=tk.E)
        self.use_included_certs_toggle = ToggleButton(self.frame)
        self.use_included_certs_toggle.button.grid(row=7, column=1)
        parent.make_widgets_scrollable(
            use_included_certs_label,
            self.use_included_certs_toggle.button,
        )

        if sys.platform == "darwin":
            self.show_on_tab_toggle.button.config(state=tk.DISABLED, cursor="arrow")
            self.show_on_tab_keybind_selector.button.config(
                state=tk.DISABLED, cursor="arrow"
            )

            show_on_tab_disabled_label = tk.Label(
                self.frame,
                text="SHOW ON TAB IS NOT AVAILABLE ON MAC",
                font=("Consolas", 12),
                foreground="red",
                background="black",
            )
            show_on_tab_disabled_label.grid(row=9, column=0, columnspan=2)
            parent.make_widgets_scrollable(show_on_tab_disabled_label)

    def set(self, settings: GeneralSettings) -> None:
        """Set the state of this section"""
        self.autodenick_teammates_toggle.set(settings.autodenick_teammates)
        self.autoselect_logfile_toggle.set(settings.autoselect_logfile)
        self.only_activate_on_hypixel_toggle.set(settings.only_activate_on_hypixel)
        self.show_on_tab_toggle.set(settings.show_on_tab)
        self.show_on_tab_keybind_selector.set_key(settings.show_on_tab_keybind)
        self.check_for_updates_toggle.set(settings.check_for_updates)
        self.include_patch_updates_toggle.set(settings.include_patch_updates)
        self.use_included_certs_toggle.set(settings.use_included_certs)

    def get(self) -> GeneralSettings:
        """Get the state of this section"""
        return GeneralSettings(
            autodenick_teammates=self.autodenick_teammates_toggle.enabled,
            autoselect_logfile=self.autoselect_logfile_toggle.enabled,
            only_activate_on_hypixel=self.only_activate_on_hypixel_toggle.enabled,
            show_on_tab=self.show_on_tab_toggle.enabled,
            show_on_tab_keybind=self.show_on_tab_keybind_selector.key,
            check_for_updates=self.check_for_updates_toggle.enabled,
            include_patch_updates=self.include_patch_updates_toggle.enabled,
            use_included_certs=self.use_included_certs_toggle.enabled,
        )


@dataclass(frozen=True, slots=True)
class AutoWhoSettings:
    """Settings for the AutoWhoSection"""

    autowho: bool
    chat_hotkey: Key
    autowho_delay: float


class AutoWhoSection:  # pragma: nocover
    def __init__(self, parent: "SettingsPage") -> None:
        if sys.platform == "darwin":
            # Autowho is not supported on macOS
            # I don't have a mac machine to test this on, and even if it did work, the
            # chat_hotkey keybind selector would still crash due to the keyboard
            # listener issues.
            return

        self.frame = parent.make_section(
            "AutoWho", "Automatically type /who at the start of the game"
        )
        self.frame.columnconfigure(0, weight=0)

        def set_interactivity(enabled: bool) -> None:
            state: Literal["normal", "disabled"] = tk.NORMAL if enabled else tk.DISABLED
            cursor = "hand2" if enabled else "arrow"
            self.chat_keybind_selector.button.config(
                state=state,
                cursor=cursor,
            )
            self.autowho_delay_scale.config(
                state=state,
                cursor=cursor,
                foreground="white" if enabled else "gray",
            )
            self.reset_autowho_delay_button.config(
                state=state,
                cursor=cursor,
            )

        autowho_label = tk.Label(
            self.frame,
            text="Enable AutoWho: ",
            font=("Consolas", 12),
            foreground="white",
            background="black",
        )
        autowho_label.grid(row=0, column=0, sticky=tk.E)
        self.autowho_toggle = ToggleButton(
            self.frame, toggle_callback=set_interactivity
        )
        self.autowho_toggle.button.grid(row=0, column=1)
        parent.make_widgets_scrollable(
            autowho_label,
            self.autowho_toggle.button,
        )

        chat_hotkey_label = tk.Label(
            self.frame,
            text="Chat hotkey: ",
            font=("Consolas", 12),
            foreground="white",
            background="black",
        )
        chat_hotkey_label.grid(row=1, column=0, sticky=tk.E)
        self.chat_keybind_selector = KeybindSelector(self.frame)
        self.chat_keybind_selector.button.grid(row=1, column=1)
        parent.make_widgets_scrollable(
            chat_hotkey_label,
            self.chat_keybind_selector.button,
        )

        autowho_delay_label = tk.Label(
            self.frame,
            text="Autowho delay (s): ",
            font=("Consolas", 12),
            foreground="white",
            background="black",
        )
        autowho_delay_label.grid(row=2, column=0, sticky=tk.E)

        self.autowho_delay_variable = tk.DoubleVar(value=2)
        self.autowho_delay_scale = tk.Scale(
            self.frame,
            from_=0.1,
            to=5,
            resolution=0.1,
            orient=tk.HORIZONTAL,
            length=200,
            foreground="white",
            background="black",
            variable=self.autowho_delay_variable,
        )
        self.autowho_delay_scale.grid(row=2, column=1)

        self.reset_autowho_delay_button = tk.Button(
            self.frame,
            text="Reset",
            font=("Consolas", 14),
            foreground="white",
            background="black",
            command=functools.partial(self.autowho_delay_variable.set, 2),
            relief="flat",
            cursor="hand2",
        )
        self.reset_autowho_delay_button.grid(row=2, column=2)

        parent.make_widgets_scrollable(
            autowho_delay_label,
            self.autowho_delay_scale,
            self.reset_autowho_delay_button,
        )

    def clamp_autowho_delay(self, autowho_delay: float) -> float:
        """Clamp the autowho_delay to a valid range"""
        return min(5, max(0.1, autowho_delay))

    def set(self, settings: AutoWhoSettings) -> None:
        """Set the state of this section"""
        if sys.platform == "darwin":  # Not supported on macOS
            return

        self.autowho_toggle.set(settings.autowho)
        self.chat_keybind_selector.set_key(settings.chat_hotkey)
        self.autowho_delay_variable.set(settings.autowho_delay)

    def get(self) -> AutoWhoSettings:
        """Get the state of this section"""
        if sys.platform == "darwin":  # Not supported on macOS
            return AutoWhoSettings(
                autowho=False,
                chat_hotkey=AlphanumericKey("t", "t"),
                autowho_delay=2.0,
            )

        return AutoWhoSettings(
            autowho=self.autowho_toggle.enabled,
            chat_hotkey=self.chat_keybind_selector.key,
            autowho_delay=self.clamp_autowho_delay(self.autowho_delay_variable.get()),
        )


@dataclass(frozen=True, slots=True)
class PlayerListSettings:
    """Settings for the PlayerListSection"""

    tabcap_enabled: bool
    tabcap_add_players: bool
    tabcap_group_by_teams: bool
    tabcap_store_captures: bool


class PlayerListSection:  # pragma: nocover
    def __init__(self, parent: "SettingsPage") -> None:
        self.supported = capture_supported()

        self.frame = parent.make_section(
            "Read the player list",
            info=(
                "When you press the show on tab hotkey, Prism takes a screenshot and "
                "reads the players and teams from the player list.\n\n"
                "The screenshot is read on your computer and is never uploaded. Prism "
                "only looks up the stats of the players it finds, the same as for "
                "players from chat."
            ),
        )
        self.frame.columnconfigure(0, weight=0)

        tabcap_enabled_label = tk.Label(
            self.frame,
            text="Read the player list: ",
            font=("Consolas", 12),
            foreground="white",
            background="black",
        )
        tabcap_enabled_label.grid(row=0, column=0, sticky=tk.E)
        self.tabcap_enabled_toggle = ToggleButton(
            self.frame, toggle_callback=self._enable_buttons
        )
        self.tabcap_enabled_toggle.button.grid(row=0, column=1)
        parent.make_widgets_scrollable(
            tabcap_enabled_label,
            self.tabcap_enabled_toggle.button,
        )

        tabcap_add_players_label = tk.Label(
            self.frame,
            text="Add players from the list: ",
            font=("Consolas", 12),
            foreground="white",
            background="black",
        )
        tabcap_add_players_label.grid(row=1, column=0, sticky=tk.E)
        self.tabcap_add_players_toggle = ToggleButton(self.frame)
        self.tabcap_add_players_toggle.button.grid(row=1, column=1)
        parent.make_widgets_scrollable(
            tabcap_add_players_label,
            self.tabcap_add_players_toggle.button,
        )

        tabcap_group_by_teams_label = tk.Label(
            self.frame,
            text="Group players by team: ",
            font=("Consolas", 12),
            foreground="white",
            background="black",
        )
        tabcap_group_by_teams_label.grid(row=2, column=0, sticky=tk.E)
        self.tabcap_group_by_teams_toggle = ToggleButton(self.frame)
        self.tabcap_group_by_teams_toggle.button.grid(row=2, column=1)
        parent.make_widgets_scrollable(
            tabcap_group_by_teams_label,
            self.tabcap_group_by_teams_toggle.button,
        )

        tabcap_store_captures_label = tk.Label(
            self.frame,
            text="Keep screenshots: ",
            font=("Consolas", 12),
            foreground="white",
            background="black",
        )
        tabcap_store_captures_label.grid(row=3, column=0, sticky=tk.E)
        self.tabcap_store_captures_toggle = ToggleButton(self.frame)
        self.tabcap_store_captures_toggle.button.grid(row=3, column=1)
        parent.make_info_icon(
            self.frame,
            "Saves each screenshot, and what Prism read from it, on your computer. "
            "This helps to find out why a player list was read wrong.\n\n"
            "The screenshots show all your monitors, not only the game. They are "
            "never uploaded. Prism deletes them after 30 days, or earlier if they "
            "use more than 2 GB.\n\n"
            f"Folder: {TABCAP_CAPTURES_DIR}",
        ).grid(row=3, column=2, padx=(5, 0))
        parent.make_widgets_scrollable(
            tabcap_store_captures_label,
            self.tabcap_store_captures_toggle.button,
        )

        # No captures on macOS, Wayland, or with no display
        if not self.supported:
            self.tabcap_enabled_toggle.button.config(state=tk.DISABLED, cursor="arrow")
            self._enable_buttons(False)

            not_supported_label = tk.Label(
                self.frame,
                text="NOT AVAILABLE ON MAC OR WAYLAND",
                font=("Consolas", 12),
                foreground="red",
                background="black",
            )
            not_supported_label.grid(row=10, column=0, columnspan=2)
            parent.make_widgets_scrollable(not_supported_label)

    def _enable_buttons(self, enabled: bool) -> None:
        """Enable the sub-settings if the parent is on and capture works here"""
        enabled = enabled and self.supported
        state: Literal["normal", "disabled"] = tk.NORMAL if enabled else tk.DISABLED
        cursor: Literal["hand2", "arrow"] = "hand2" if enabled else "arrow"
        self.tabcap_add_players_toggle.button.config(state=state, cursor=cursor)
        self.tabcap_group_by_teams_toggle.button.config(state=state, cursor=cursor)
        self.tabcap_store_captures_toggle.button.config(state=state, cursor=cursor)

    def set(self, settings: PlayerListSettings) -> None:
        """Set the state of this section"""
        self.tabcap_enabled_toggle.set(settings.tabcap_enabled)
        self.tabcap_add_players_toggle.set(settings.tabcap_add_players)
        self.tabcap_group_by_teams_toggle.set(settings.tabcap_group_by_teams)
        self.tabcap_store_captures_toggle.set(settings.tabcap_store_captures)

    def get(self) -> PlayerListSettings:
        """Get the state of this section"""
        return PlayerListSettings(
            tabcap_enabled=self.tabcap_enabled_toggle.enabled,
            tabcap_add_players=self.tabcap_add_players_toggle.enabled,
            tabcap_group_by_teams=self.tabcap_group_by_teams_toggle.enabled,
            tabcap_store_captures=self.tabcap_store_captures_toggle.enabled,
        )


@dataclass(frozen=True, slots=True)
class DiscordSettings:
    """Settings for the DiscordSection"""

    discord_rich_presence: bool
    discord_show_username: bool
    discord_show_session_stats: bool
    discord_show_party: bool


class DiscordSection:  # pragma: nocover
    def __init__(self, parent: "SettingsPage") -> None:
        self.frame = parent.make_section(
            "Discord Settings",
            info=(
                "Go to Discord settings -> Activity Privacy and enable "
                "Display current activity as a status message.\n\nMake sure to start "
                "the overlay before any other application that sets your status "
                "(like Lunar client)."
            ),
        )
        self.frame.columnconfigure(0, weight=0)

        discord_rich_presence_label = tk.Label(
            self.frame,
            text="Set discord activity: ",
            font=("Consolas", 12),
            foreground="white",
            background="black",
        )
        discord_rich_presence_label.grid(row=1, column=0, sticky=tk.E)
        self.discord_rich_presence_toggle = ToggleButton(
            self.frame, toggle_callback=self._enable_buttons
        )
        self.discord_rich_presence_toggle.button.grid(row=1, column=1)
        parent.make_widgets_scrollable(
            discord_rich_presence_label,
            self.discord_rich_presence_toggle.button,
        )

        discord_show_username_label = tk.Label(
            self.frame,
            text="Show username: ",
            font=("Consolas", 12),
            foreground="white",
            background="black",
        )
        discord_show_username_label.grid(row=2, column=0, sticky=tk.E)
        self.discord_show_username_toggle = ToggleButton(self.frame)
        self.discord_show_username_toggle.button.grid(row=2, column=1)
        parent.make_widgets_scrollable(
            discord_show_username_label,
            self.discord_show_username_toggle.button,
        )

        discord_show_session_stats_label = tk.Label(
            self.frame,
            text="Show session stats: ",
            font=("Consolas", 12),
            foreground="white",
            background="black",
        )
        discord_show_session_stats_label.grid(row=3, column=0, sticky=tk.E)
        self.discord_show_session_stats_toggle = ToggleButton(self.frame)
        self.discord_show_session_stats_toggle.button.grid(row=3, column=1)
        parent.make_widgets_scrollable(
            discord_show_session_stats_label,
            self.discord_show_session_stats_toggle.button,
        )

        discord_show_party_label = tk.Label(
            self.frame,
            text="Show party: ",
            font=("Consolas", 12),
            foreground="white",
            background="black",
        )
        discord_show_party_label.grid(row=4, column=0, sticky=tk.E)
        self.discord_show_party_toggle = ToggleButton(self.frame)
        self.discord_show_party_toggle.button.grid(row=4, column=1)
        parent.make_widgets_scrollable(
            discord_show_party_label,
            self.discord_show_party_toggle.button,
        )

    def _enable_buttons(self, enabled: bool) -> None:
        """Set the state of the settings buttons to `enabled`"""
        state: Literal["normal", "disabled"] = tk.NORMAL if enabled else tk.DISABLED
        cursor: Literal["hand2", "arrow"] = "hand2" if enabled else "arrow"
        self.discord_show_username_toggle.button.config(state=state, cursor=cursor)
        self.discord_show_session_stats_toggle.button.config(state=state, cursor=cursor)
        self.discord_show_party_toggle.button.config(state=state, cursor=cursor)

    def set(self, settings: DiscordSettings) -> None:
        """Set the state of this section"""
        self.discord_rich_presence_toggle.set(settings.discord_rich_presence)
        self.discord_show_username_toggle.set(settings.discord_show_username)
        self.discord_show_session_stats_toggle.set(settings.discord_show_session_stats)
        self.discord_show_party_toggle.set(settings.discord_show_party)

    def get(self) -> DiscordSettings:
        """Get the state of this section"""
        return DiscordSettings(
            discord_rich_presence=self.discord_rich_presence_toggle.enabled,
            discord_show_username=self.discord_show_username_toggle.enabled,
            discord_show_session_stats=self.discord_show_session_stats_toggle.enabled,
            discord_show_party=self.discord_show_party_toggle.enabled,
        )


@dataclass(frozen=True, slots=True)
class PerformanceSettings:
    """Settings for the PerformanceSection"""

    stats_thread_count: int


class PerformanceSection:  # pragma: nocover
    def __init__(self, parent: "SettingsPage") -> None:
        self.frame = parent.make_section("Performance Settings")
        self.frame.columnconfigure(0, weight=0)

        stats_thread_count_label = tk.Label(
            self.frame,
            text="Stats threads:\n*Requires restart*",
            font=("Consolas", 10),
            foreground="white",
            background="black",
        )
        stats_thread_count_label.grid(row=6, column=0, sticky=tk.E)

        self.stats_thread_count_variable = tk.IntVar(value=2)
        stats_thread_count_scale = tk.Scale(
            self.frame,
            from_=1,
            to=16,
            orient=tk.HORIZONTAL,
            length=200,
            foreground="white",
            background="black",
            variable=self.stats_thread_count_variable,
        )
        stats_thread_count_scale.grid(row=6, column=1)

        reset_button = tk.Button(
            self.frame,
            text="Reset",
            font=("Consolas", 14),
            foreground="white",
            background="black",
            command=functools.partial(
                self.stats_thread_count_variable.set, recommend_stats_thread_count()
            ),
            relief="flat",
            cursor="hand2",
        )
        reset_button.grid(row=6, column=2)

        parent.make_info_icon(
            self.frame,
            "How many players the overlay tries to download stats for at the same "
            "time. Try decreasing this if the overlay is lagging.",
        ).grid(row=6, column=3, padx=(5, 0))

        parent.make_widgets_scrollable(
            stats_thread_count_label,
            stats_thread_count_scale,
            reset_button,
        )

    def clamp_stats_thread_count(self, stats_thread_count: int) -> int:
        """Clamp the stats_thread_count to a valid range"""
        return min(16, max(1, stats_thread_count))

    def set(self, settings: PerformanceSettings) -> None:
        """Set the state of this section"""
        self.stats_thread_count_variable.set(
            self.clamp_stats_thread_count(settings.stats_thread_count)
        )

    def get(self) -> PerformanceSettings:
        """Get the state of this section"""
        return PerformanceSettings(
            stats_thread_count=self.clamp_stats_thread_count(
                self.stats_thread_count_variable.get()
            )
        )


@dataclass(frozen=True, slots=True)
class DisplaySettings:
    """Settings for the DisplaySection"""

    sort_order: ColumnName
    hide_dead_players: bool
    hide_from_screen_capture: bool
    autohide_timeout: int


class DisplaySection:  # pragma: nocover
    def __init__(
        self,
        parent: "SettingsPage",
        trace_for_preview: Callable[[tk.Variable], None],
    ) -> None:
        self.frame = parent.make_section(
            "Display Settings", "Customize the stats table display"
        )
        self.frame.columnconfigure(0, weight=0)

        sort_order_label = tk.Label(
            self.frame,
            text="Sort order: ",
            font=("Consolas", 12),
            foreground="white",
            background="black",
        )
        sort_order_label.grid(row=0, column=0, sticky=tk.E)

        sort_choices = tuple(
            filter(lambda column: column != "tags", ALL_COLUMN_NAMES_ORDERED)
        )
        self.sort_order_variable = tk.StringVar(value="")
        trace_for_preview(self.sort_order_variable)
        self.sort_order_menu = tk.OptionMenu(
            self.frame, self.sort_order_variable, *sort_choices
        )
        self.sort_order_menu.grid(row=0, column=1)
        parent.make_widgets_scrollable(sort_order_label, self.sort_order_menu)

        hide_dead_players_label = tk.Label(
            self.frame,
            text="Hide dead players: ",
            font=("Consolas", 12),
            foreground="white",
            background="black",
        )
        hide_dead_players_label.grid(row=1, column=0, sticky=tk.E)
        self.hide_dead_players_toggle = ToggleButton(self.frame)
        self.hide_dead_players_toggle.button.grid(row=1, column=1)
        parent.make_widgets_scrollable(
            hide_dead_players_label, self.hide_dead_players_toggle.button
        )

        hide_from_screen_capture_label = tk.Label(
            self.frame,
            text="Hide from screen capture: ",
            font=("Consolas", 12),
            foreground="white",
            background="black",
        )
        hide_from_screen_capture_label.grid(row=2, column=0, sticky=tk.E)
        self.hide_from_screen_capture_toggle = ToggleButton(self.frame)
        self.hide_from_screen_capture_toggle.button.grid(row=2, column=1)
        parent.make_info_icon(
            self.frame,
            "Hides the overlay from screenshots, OBS and screen share. This helps "
            "Prism read the player list, because the overlay does not cover it.\n\n"
            "Windows only.",
        ).grid(row=2, column=2, padx=(5, 0), sticky=tk.W)
        parent.make_widgets_scrollable(
            hide_from_screen_capture_label,
            self.hide_from_screen_capture_toggle.button,
        )
        if sys.platform != "win32":
            self.hide_from_screen_capture_toggle.button.config(
                state=tk.DISABLED, cursor="arrow"
            )

        autohide_timeout_label = tk.Label(
            self.frame,
            text="Autohide timeout (s): ",
            font=("Consolas", 12),
            foreground="white",
            background="black",
        )
        autohide_timeout_label.grid(row=6, column=0, sticky=tk.E)

        self.autohide_timeout_variable = tk.IntVar(value=8)
        autohide_timeout_scale = tk.Scale(
            self.frame,
            from_=1,
            to=20,
            orient=tk.HORIZONTAL,
            length=200,
            foreground="white",
            background="black",
            variable=self.autohide_timeout_variable,
        )
        autohide_timeout_scale.grid(row=6, column=1)

        reset_autohide_timeout_button = tk.Button(
            self.frame,
            text="Reset",
            font=("Consolas", 14),
            foreground="white",
            background="black",
            command=functools.partial(self.autohide_timeout_variable.set, 8),
            relief="flat",
            cursor="hand2",
        )
        reset_autohide_timeout_button.grid(row=6, column=2)

        parent.make_widgets_scrollable(
            autohide_timeout_label,
            autohide_timeout_scale,
            reset_autohide_timeout_button,
        )

    def clamp_autohide_timeout(self, autohide_timeout: int) -> int:
        """Clamp the autohide_timeout to a valid range"""
        return min(20, max(1, autohide_timeout))

    def set(self, settings: DisplaySettings) -> None:
        """Set the state of this section"""
        self.sort_order_variable.set(settings.sort_order)
        self.hide_dead_players_toggle.set(settings.hide_dead_players)
        self.hide_from_screen_capture_toggle.set(settings.hide_from_screen_capture)
        self.autohide_timeout_variable.set(settings.autohide_timeout)

    def get(self, fallback_sort_order: ColumnName) -> DisplaySettings:
        """Get the state of this section"""
        sort_order: str | ColumnName = self.sort_order_variable.get()

        if not str_is_column_name(sort_order):
            logger.error(
                f"Tried saving invalid sort order {sort_order} "
                f"Falling back to {fallback_sort_order}."
            )
            sort_order = fallback_sort_order

        return DisplaySettings(
            sort_order=sort_order,
            hide_dead_players=self.hide_dead_players_toggle.enabled,
            hide_from_screen_capture=self.hide_from_screen_capture_toggle.enabled,
            autohide_timeout=self.clamp_autohide_timeout(
                self.autohide_timeout_variable.get()
            ),
        )


@dataclass(frozen=True, slots=True)
class ColumnSettings:
    """Settings for the ColumnSection"""

    column_order: tuple[ColumnName, ...]


class ColumnSection:  # pragma: nocover
    def __init__(
        self,
        parent: "SettingsPage",
        on_change: Callable[[], None],
    ) -> None:
        self.frame = parent.make_section(
            "Column Settings", "Select which columns to show and their order"
        )

        self.column_order_selection = OrderedMultiSelect(
            self.frame,
            ALL_COLUMN_NAMES_ORDERED,
            reset_items=DEFAULT_COLUMN_ORDER,
            on_change=on_change,
        )
        self.column_order_selection.frame.pack(side=tk.TOP, fill=tk.BOTH)

        parent.make_widgets_scrollable(
            self.column_order_selection.frame,
            self.column_order_selection.listbox,
            self.column_order_selection.toggle_frame,
            *(toggle.button for toggle in self.column_order_selection.toggles.values()),
            self.column_order_selection.reset_button,
        )

    def set(self, settings: ColumnSettings) -> None:
        """Set the state of this section"""
        self.column_order_selection.set_selection(settings.column_order)
        pass

    def get(self) -> ColumnSettings:
        """Get the state of this section"""
        selection = self.column_order_selection.get_selection()

        if not all(str_is_column_name(column) for column in selection):
            logger.error(f"Got non-column names from selection {selection}!")

        column_order = tuple(filter(str_is_column_name, selection))

        if not column_order:
            column_order = DEFAULT_COLUMN_ORDER

        return ColumnSettings(column_order=column_order)


@dataclass(frozen=True, slots=True)
class GraphicsSettings:
    """Settings for the GraphicsSection"""

    alpha_hundredths: int


class GraphicsSection:  # pragma: nocover
    def __init__(self, parent: "SettingsPage") -> None:
        self.parent = parent
        self.frame = parent.make_section("Graphics")
        self.frame.columnconfigure(0, weight=0)

        self.alpha_hundredths_variable = tk.IntVar(value=80)
        self.alpha_hundredths_variable.trace_add("write", self.set_window_alpha)
        alpha_label = tk.Label(
            self.frame,
            text="Alpha: ",
            font=("Consolas", 12),
            foreground="white",
            background="black",
        )
        alpha_label.grid(row=0, column=0, sticky=tk.E)

        alpha_scale = tk.Scale(
            self.frame,
            from_=10,
            to=100,
            orient=tk.HORIZONTAL,
            length=200,
            foreground="white",
            background="black",
            variable=self.alpha_hundredths_variable,
        )
        alpha_scale.grid(row=0, column=1)

        parent.make_widgets_scrollable(alpha_label, alpha_scale)

    def set_window_alpha(self, *args: Any, **kwargs: Any) -> None:
        self.parent.overlay.window.set_alpha_hundredths(
            self.clamp_alpha(self.alpha_hundredths_variable.get())
        )

    def clamp_alpha(self, alpha_hundredths: int) -> int:
        """Clamp the alpha_hundredths to a valid range"""
        return min(100, max(10, alpha_hundredths))

    def set(self, settings: GraphicsSettings) -> None:
        """Set the state of this section"""
        self.alpha_hundredths_variable.set(self.clamp_alpha(settings.alpha_hundredths))

    def get(self) -> GraphicsSettings:
        """Get the state of this section"""
        return GraphicsSettings(
            alpha_hundredths=self.clamp_alpha(self.alpha_hundredths_variable.get())
        )


class RatingConfigEditor:  # pragma: nocover
    """Component to edit one rating config"""

    def __init__(
        self,
        parent: "StatsSetting",
        name: str,
        default: RatingConfig,
        trace_for_preview: Callable[[tk.Variable], None],
        on_change: Callable[[], None],
    ) -> None:
        self.frame = parent.make_rating_config_section()
        self.default = default

        name_label = tk.Label(
            self.frame,
            text=name,
            font=("Consolas", 12),
            foreground="white",
            background="black",
        )
        name_label.pack(side=tk.TOP, pady=(5, 0))

        first_frame = tk.Frame(self.frame, background="black")
        first_frame.pack(side=tk.TOP, fill=tk.X, pady=(5, 0))
        for i in range(4):
            first_frame.columnconfigure(i, weight=1)

        levels_frame = tk.Frame(self.frame, background="black")
        levels_frame.pack(side=tk.TOP, fill=tk.X, pady=(5, 5))
        for i in range(5):
            levels_frame.columnconfigure(i, weight=1)

        reset_button = tk.Button(
            self.frame,
            text="Reset",
            font=("Consolas", 14),
            foreground="white",
            background="black",
            command=functools.partial(self.set, default),
            relief="flat",
            cursor="hand2",
        )
        reset_button.pack(side=tk.TOP, pady=(0, 5))

        parent.parent.make_widgets_scrollable(
            name_label, first_frame, levels_frame, reset_button
        )

        color_by_level_label = tk.Label(
            first_frame,
            text="Color by level: ",
            font=("Consolas", 10),
            foreground="white",
            background="black",
        )
        color_by_level_label.grid(row=0, column=0, sticky=tk.E)

        def on_rate_by_level_toggled(enabled: bool) -> None:
            self._set_component_state()
            on_change()

        self.rate_by_level_toggle = ToggleButton(
            first_frame, toggle_callback=on_rate_by_level_toggled
        )
        self.rate_by_level_toggle.button.grid(row=0, column=1, sticky=tk.W)
        parent.parent.make_widgets_scrollable(
            color_by_level_label, self.rate_by_level_toggle.button
        )

        decimals_label = tk.Label(
            first_frame,
            text="Decimals: ",
            font=("Consolas", 10),
            foreground="white",
            background="black",
        )
        decimals_label.grid(row=0, column=2, sticky=tk.E)

        self.decimals_variable = tk.StringVar(value=str(default.decimals))
        trace_for_preview(self.decimals_variable)
        self.decimals_spinbox = tk.Spinbox(
            first_frame,
            from_=0,
            to=6,
            width=2,
            textvariable=self.decimals_variable,
        )
        self.decimals_spinbox.grid(row=0, column=3, sticky=tk.W)
        parent.parent.make_widgets_scrollable(decimals_label, self.decimals_spinbox)

        sort_ascending_label = tk.Label(
            first_frame,
            text="Sort order:",
            font=("Consolas", 10),
            foreground="white",
            background="black",
        )
        sort_ascending_label.grid(row=1, column=0, sticky=tk.E)

        def on_sort_descending_toggled(enabled: bool) -> None:
            self._set_component_state(flip_levels=True)
            on_change()

        self.sort_descending_toggle = ToggleButton(
            first_frame,
            toggle_callback=on_sort_descending_toggled,
            enabled_config={"text": "Descending"},
            disabled_config={
                "text": "Ascending ",
                "background": "dodger blue",
                "activebackground": "deep sky blue",
            },
        )
        self.sort_descending_toggle.button.grid(row=1, column=1, sticky=tk.W)
        parent.parent.make_widgets_scrollable(
            sort_ascending_label, self.sort_descending_toggle.button
        )

        levels_label = tk.Label(
            levels_frame,
            text="Levels:",
            font=("Consolas", 10),
            foreground="white",
            background="black",
        )
        levels_label.grid(row=2, column=0, columnspan=1)
        parent.parent.make_widgets_scrollable(levels_label)

        self.level_entry_variables = [tk.StringVar() for i in range(4)]
        for level_var in self.level_entry_variables:
            trace_for_preview(level_var)
        self.level_entries = [
            tk.Entry(levels_frame, textvariable=level_entry_variable, width=10)
            for i, level_entry_variable in enumerate(self.level_entry_variables)
        ]
        self.less_than_or_greater_than_labels: list[tk.Label] = []
        for i, (classification, level_entry) in enumerate(
            zip(("Meh", "Decent", "Good", "Scary"), self.level_entries, strict=True)
        ):
            classification_label = tk.Label(
                levels_frame,
                text=classification,
                font=("Consolas", 10),
                foreground="white",
                background="black",
            )
            classification_label.grid(row=1, column=2 * i + 1)
            parent.parent.make_widgets_scrollable(classification_label)

            level_entry.grid(row=2, column=2 * i + 1)

            if i <= 2:
                less_than_or_greater_than_label = tk.Label(
                    levels_frame,
                    text="≤",
                    font=("Consolas", 10),
                    foreground="white",
                    background="black",
                )
                less_than_or_greater_than_label.grid(row=2, column=2 * (i + 1))
                self.less_than_or_greater_than_labels.append(
                    less_than_or_greater_than_label
                )
                parent.parent.make_widgets_scrollable(less_than_or_greater_than_label)

        parent.parent.make_widgets_scrollable(levels_label, *self.level_entries)

    def _set_component_state(self, flip_levels: bool = False) -> None:
        """Disable level entries when not rating by level"""
        state = self.get()
        # Disable level entries when not rating by level
        for level_entry in self.level_entries:
            level_entry.config(state=tk.NORMAL if state.rate_by_level else tk.DISABLED)

        # Display the order the levels should be in depending on sort order
        for less_than_or_greater_than_label in self.less_than_or_greater_than_labels:
            less_than_or_greater_than_label.config(
                text="≥" if state.sort_ascending else "≤"
            )

        if flip_levels:
            # Flip the levels when changing sort order
            old_levels = [level_entry.get() for level_entry in self.level_entries]
            for new_level, level_entry_variable in zip(
                reversed(old_levels), self.level_entry_variables
            ):
                level_entry_variable.set(new_level)

    def set(self, rating_config: RatingConfig) -> None:
        """Set the state of this section"""
        self.rate_by_level_toggle.set(
            rating_config.rate_by_level, disable_toggle_callback=True
        )
        self.decimals_variable.set(str(rating_config.decimals))
        self.sort_descending_toggle.set(
            not rating_config.sort_ascending, disable_toggle_callback=True
        )
        for level_value, level_entry_variable in zip(
            rating_config.levels, self.level_entry_variables
        ):
            level_entry_variable.set(f"{level_value:.1f}")

        if len(rating_config.levels) != 4:
            logger.warning(
                f"Levels with non-standard length set, {rating_config.levels}"
            )

        self._set_component_state()

    def _get_levels(self, sort_ascending: bool) -> tuple[float, ...]:
        """Get the levels from the entries. Fallback to the default."""
        valid_characters = frozenset(string.digits + ".")

        default_levels = default_levels_for_sort_order(self.default, sort_ascending)

        levels: list[float] = []
        for level_entry_variable, default_level in zip(
            self.level_entry_variables, default_levels, strict=True
        ):
            value = level_entry_variable.get()
            clean_value = "".join(
                filter(
                    lambda char: char in valid_characters,
                    value.strip().replace(",", "."),
                )
            )
            try:
                float_value = float(clean_value)
            except ValueError:
                logger.info(
                    f"Failed parsing float from {value}. "
                    f"Falling back to {default_level}."
                )
                float_value = default_level

            levels.append(float_value)

        return tuple(levels)

    def get(self) -> RatingConfig:
        """Get the state of this section"""
        raw_decimals = self.decimals_variable.get()
        try:
            decimals = int(raw_decimals)
        except ValueError:
            logger.exception(
                f"Failed parsing int from {raw_decimals}. "
                f"Falling back to {self.default.decimals}."
            )
            decimals = self.default.decimals

        sort_ascending = not self.sort_descending_toggle.enabled

        return RatingConfig(
            self.rate_by_level_toggle.enabled,
            self._get_levels(sort_ascending),
            decimals,
            sort_ascending,
        )


class StatsSetting:  # pragma: nocover
    def __init__(
        self,
        parent: "SettingsPage",
        trace_for_preview: Callable[[tk.Variable], None],
        on_change: Callable[[], None],
    ) -> None:
        self.parent = parent
        self.frame = parent.make_section("Stats Settings")
        self.frame.columnconfigure(0, weight=0)

        def make_editor(name: str, default: RatingConfig) -> RatingConfigEditor:
            return RatingConfigEditor(
                self,
                name,
                default,
                trace_for_preview=trace_for_preview,
                on_change=on_change,
            )

        self.sessiontime_editor = make_editor("sessiontime", DEFAULT_SESSIONTIME_CONFIG)
        self.stars_editor = make_editor("stars", DEFAULT_STARS_CONFIG)
        self.index_editor = make_editor("index", DEFAULT_INDEX_CONFIG)
        self.fkdr_editor = make_editor("fkdr", DEFAULT_FKDR_CONFIG)
        self.kdr_editor = make_editor("kdr", DEFAULT_KDR_CONFIG)
        self.bblr_editor = make_editor("bblr", DEFAULT_BBLR_CONFIG)
        self.wlr_editor = make_editor("wlr", DEFAULT_WLR_CONFIG)
        self.winstreak_editor = make_editor("winstreak", DEFAULT_WINSTREAK_CONFIG)
        self.kills_editor = make_editor("kills", DEFAULT_KILLS_CONFIG)
        self.finals_editor = make_editor("finals", DEFAULT_FINALS_CONFIG)
        self.beds_editor = make_editor("beds", DEFAULT_BEDS_CONFIG)
        self.wins_editor = make_editor("wins", DEFAULT_WINS_CONFIG)

    def make_rating_config_section(self) -> tk.Frame:
        config_section_frame = tk.Frame(
            self.frame, background="black", highlightthickness=1
        )
        config_section_frame.pack(side=tk.TOP, fill=tk.X, pady=(5, 0))
        self.parent.make_widgets_scrollable(config_section_frame)

        return config_section_frame

    def set(self, rating_configs: RatingConfigCollection) -> None:
        """Set the state of this section"""
        self.sessiontime_editor.set(rating_configs.sessiontime)
        self.stars_editor.set(rating_configs.stars)
        self.index_editor.set(rating_configs.index)
        self.fkdr_editor.set(rating_configs.fkdr)
        self.kdr_editor.set(rating_configs.kdr)
        self.bblr_editor.set(rating_configs.bblr)
        self.wlr_editor.set(rating_configs.wlr)
        self.winstreak_editor.set(rating_configs.winstreak)
        self.kills_editor.set(rating_configs.kills)
        self.finals_editor.set(rating_configs.finals)
        self.beds_editor.set(rating_configs.beds)
        self.wins_editor.set(rating_configs.wins)

    def get(self) -> RatingConfigCollection:
        """Get the state of this section"""
        return RatingConfigCollection(
            stars=self.stars_editor.get(),
            index=self.index_editor.get(),
            fkdr=self.fkdr_editor.get(),
            kdr=self.kdr_editor.get(),
            bblr=self.bblr_editor.get(),
            wlr=self.wlr_editor.get(),
            winstreak=self.winstreak_editor.get(),
            kills=self.kills_editor.get(),
            finals=self.finals_editor.get(),
            beds=self.beds_editor.get(),
            wins=self.wins_editor.get(),
            sessiontime=self.sessiontime_editor.get(),
        )


class SettingsPage:  # pragma: nocover
    """Settings page for the overlay"""

    def __init__(
        self,
        parent: tk.Misc,
        overlay: "StatsOverlay",
        controller: OverlayController,
        microsoft_account: MicrosoftAccount,
    ) -> None:
        """Set up a frame containing the settings page for the overlay"""
        # Gates preview refreshes. Off during widget construction (var traces
        # fire before all sections exist) and during set_content
        self._preview_active = False

        self.frame = tk.Frame(parent, background="black")

        self.overlay = overlay
        self.controller = controller

        # Frame for the save and cancel buttons
        self.controls_frame = tk.Frame(self.frame, background="black")
        self.controls_frame.pack(
            side=tk.BOTTOM, expand=True, fill=tk.X, padx=5, pady=(3, 0)
        )

        # Save button
        save_button = tk.Button(
            self.controls_frame,
            text="Save",
            font=("Consolas", 14),
            foreground="white",
            background="black",
            command=self.on_save,
            relief="flat",
            cursor="hand2",
        )
        save_button.pack(side=tk.RIGHT)

        # Cancel button
        cancel_button = tk.Button(
            self.controls_frame,
            text="Cancel",
            font=("Consolas", 14),
            foreground="white",
            background="black",
            command=lambda: self.overlay.switch_page("main"),
            relief="flat",
            cursor="hand2",
        )
        cancel_button.pack(side=tk.RIGHT, padx=(0, 5))

        # A frame for the settings
        self.settings_frame_wrapper = tk.Frame(self.frame, background="black")
        self.scrollable_settings_frame = ScrollableFrame(
            self.settings_frame_wrapper, max_height=600
        )
        self.scrollable_settings_frame.container_frame.pack(side=tk.TOP, fill=tk.BOTH)

        self.preview = StatsTablePreview(
            parent=self.frame,
            get_rating_configs=lambda: self.stats_section.get(),
            get_column_order=lambda: self.column_section.get().column_order,
            get_sort_order=lambda: self.display_section.get(
                fallback_sort_order="fkdr"
            ).sort_order,
            get_current_player=self._get_current_player_for_preview,
        )

        # Placed on the canvas, not in its content, so it does not scroll
        self.preview_button = tk.Button(
            self.scrollable_settings_frame.canvas,
            font=("Consolas", 14),
            foreground="white",
            background="#3F3F3F",
            command=self._toggle_preview,
            relief="flat",
            cursor="hand2",
            padx=6,
            pady=0,
        )
        self.preview_button.place(relx=1, x=-5, y=5, anchor=tk.NE)
        self.preview_button_tooltip = Tooltip(self.preview_button, "")
        self.make_widgets_scrollable(self.preview_button)

        SupportSection(self)
        self.microsoft_account_section = MicrosoftAccountSection(
            self, microsoft_account
        )
        self.general_settings_section = GeneralSettingSection(self)
        self.autowho_section = AutoWhoSection(self)
        self.player_list_section = PlayerListSection(self)
        self.display_section = DisplaySection(
            self, trace_for_preview=self._trace_for_preview
        )
        self.column_section = ColumnSection(self, on_change=self._refresh_preview)
        self.urchin_section = UrchinSection(self)
        self.discord_section = DiscordSection(self)
        self.performance_section = PerformanceSection(self)
        self.graphics_section = GraphicsSection(self)
        self.stats_section = StatsSetting(
            self,
            trace_for_preview=self._trace_for_preview,
            on_change=self._refresh_preview,
        )

        self.settings_frame_wrapper.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        self._set_preview_shown(self.controller.settings.show_settings_preview)

        self._preview_active = True

    def poll(self) -> None:
        """Show state changed by other threads. Called while the page is open."""
        self.microsoft_account_section.update()

    def _toggle_preview(self) -> None:
        """Show/hide the preview. Saved in on_save"""
        self._set_preview_shown(not self._preview_shown)

    def _set_preview_shown(self, shown: bool) -> None:
        self._preview_shown = shown
        if shown:
            # Before the settings, which take all the space that is left
            self.preview.frame.pack(
                side=tk.RIGHT,
                fill=tk.Y,
                padx=(5, 0),
                before=self.settings_frame_wrapper,
            )
        else:
            self.preview.frame.pack_forget()
        self.preview_button.configure(text="»" if shown else "«")
        self.preview_button_tooltip.text = (
            "Hide the stats table preview" if shown else "Show the stats table preview"
        )

    def _trace_for_preview(self, var: tk.Variable) -> None:
        """Attach a write-trace that refreshes the preview when `var` changes."""
        var.trace_add("write", lambda *_: self._refresh_preview())

    def _refresh_preview(self) -> None:
        """Re-render the preview from the current in-progress settings."""
        if not self._preview_active:
            return
        self.preview.refresh()

    def _get_current_player_for_preview(self) -> Player | None:
        """Look up the current player in the long-term cache, no fetch.

        Returns None if the user hasn't been identified yet (no game played
        in this session), if the cache misses, or if the cached entry isn't
        a KnownPlayer (a Pending/Nicked/Unknown entry would render as a
        single placeholder cell row, which adds noise without showing stats).
        """
        username = self.controller.state.own_username
        if username is None:
            return None
        cached = self.controller.player_cache.get_cached_player(
            username, long_term=True
        )
        if not isinstance(cached, KnownPlayer):
            return None
        return cached

    def make_widgets_scrollable(self, *widgets: tk.Widget) -> None:
        """Make the given widgets scroll the settings page"""
        for widget in widgets:
            self.scrollable_settings_frame.register_scrollarea(widget)

    def make_info_icon(self, frame: tk.Frame, text: str) -> tk.Label:
        """Make an icon that shows `text` on hover. The caller must place it"""
        label = InfoIcon(frame, text).label
        self.make_widgets_scrollable(label)
        return label

    def make_section(
        self,
        section_header: str,
        subtitle: str | None = None,
        *,
        info: str | None = None,
    ) -> tk.Frame:
        """Make a settings section with a header and a frame for the settings"""
        header_frame = tk.Frame(
            self.scrollable_settings_frame.content_frame, background="black"
        )
        header_frame.pack(side=tk.TOP, pady=(5, 0))
        label = tk.Label(
            header_frame,
            text=section_header,
            font=("Consolas", 14),
            foreground="white",
            background="black",
        )
        label.pack(side=tk.LEFT)
        self.make_widgets_scrollable(header_frame, label)

        if info is not None:
            self.make_info_icon(header_frame, info).pack(side=tk.LEFT, padx=(5, 0))

        if subtitle is not None:
            subtitle_label = tk.Label(
                self.scrollable_settings_frame.content_frame,
                text=subtitle,
                font=("Consolas", 10),
                foreground="white",
                background="black",
            )
            subtitle_label.pack(side=tk.TOP, pady=(0, 5))
            self.make_widgets_scrollable(subtitle_label)

        section_frame = tk.Frame(
            self.scrollable_settings_frame.content_frame, background="black"
        )
        section_frame.pack(side=tk.TOP, fill=tk.X, padx=5, pady=(0, 10))
        self.make_widgets_scrollable(section_frame)

        return section_frame

    def set_content(self, settings: Settings) -> None:
        """Set the content of the page to the values from `settings`"""
        self.scrollable_settings_frame.scroll_to_top()

        self._preview_active = False
        try:
            self._apply_settings(settings)
        finally:
            self._preview_active = True
        self._refresh_preview()

    def _apply_settings(self, settings: Settings) -> None:
        with settings.mutex:
            self.urchin_section.set(
                UrchinSettings(
                    urchin_api_key=settings.urchin_api_key,
                )
            )
            self.general_settings_section.set(
                GeneralSettings(
                    autodenick_teammates=settings.autodenick_teammates,
                    autoselect_logfile=settings.autoselect_logfile,
                    only_activate_on_hypixel=settings.only_activate_on_hypixel,
                    show_on_tab=settings.show_on_tab,
                    show_on_tab_keybind=settings.show_on_tab_keybind,
                    check_for_updates=settings.check_for_updates,
                    include_patch_updates=settings.include_patch_updates,
                    use_included_certs=settings.use_included_certs,
                )
            )
            self.autowho_section.set(
                AutoWhoSettings(
                    autowho=settings.autowho,
                    chat_hotkey=settings.chat_hotkey,
                    autowho_delay=settings.autowho_delay,
                )
            )
            self.player_list_section.set(
                PlayerListSettings(
                    tabcap_enabled=settings.tabcap_enabled,
                    tabcap_add_players=settings.tabcap_add_players,
                    tabcap_group_by_teams=settings.tabcap_group_by_teams,
                    tabcap_store_captures=settings.tabcap_store_captures,
                )
            )
            self.performance_section.set(
                PerformanceSettings(stats_thread_count=settings.stats_thread_count)
            )
            self.display_section.set(
                DisplaySettings(
                    sort_order=settings.sort_order,
                    hide_dead_players=settings.hide_dead_players,
                    hide_from_screen_capture=settings.hide_from_screen_capture,
                    autohide_timeout=settings.autohide_timeout,
                )
            )
            self.column_section.set(ColumnSettings(column_order=settings.column_order))

            self.discord_section.set(
                DiscordSettings(
                    discord_rich_presence=settings.discord_rich_presence,
                    discord_show_username=settings.discord_show_username,
                    discord_show_session_stats=settings.discord_show_session_stats,
                    discord_show_party=settings.discord_show_party,
                )
            )
            self.graphics_section.set(
                GraphicsSettings(alpha_hundredths=settings.alpha_hundredths)
            )
            self.stats_section.set(settings.rating_configs)
            self._set_preview_shown(settings.show_settings_preview)

    def on_open(self) -> None:
        """Show the latest account state when the user opens the settings page"""
        self.microsoft_account_section.page_opened()

    def on_close(self) -> None:
        """Reset window alpha when leaving settings page"""
        self.overlay.window.set_alpha_hundredths(
            self.controller.settings.alpha_hundredths
        )
        # Set to False to stop the listeners
        self.general_settings_section.show_on_tab_keybind_selector.set(False)
        if sys.platform != "darwin":  # Not present on mac
            self.autowho_section.chat_keybind_selector.set(False)

    def on_save(self) -> None:
        """Handle the user saving their settings"""
        old_show_on_tab_keybind = self.controller.settings.show_on_tab_keybind

        user_id = self.controller.settings.user_id
        hypixel_api_key = self.controller.settings.hypixel_api_key

        urchin_settings = self.urchin_section.get()
        general_settings = self.general_settings_section.get()
        autowho_settings = self.autowho_section.get()
        player_list_settings = self.player_list_section.get()

        performance_settings = self.performance_section.get()

        display_settings = self.display_section.get(
            fallback_sort_order=self.controller.settings.sort_order
        )
        column_settings = self.column_section.get()

        discord_settings = self.discord_section.get()

        known_nicks: dict[str, NickValue] = {}
        # TODO: Add section to edit known nicks
        with self.controller.settings.mutex:
            known_nicks = self.controller.settings.known_nicks.copy()
            last_version = self.controller.settings.last_version
            greatest_version = self.controller.settings.greatest_version

        # "Secret" settings, not editable in the GUI
        disable_overrideredirect = self.controller.settings.disable_overrideredirect
        hide_with_alpha = self.controller.settings.hide_with_alpha

        graphics_settings = self.graphics_section.get()

        rating_configs = self.stats_section.get()

        new_settings = SettingsDict(
            user_id=user_id,
            hypixel_api_key=hypixel_api_key,
            urchin_api_key=urchin_settings.urchin_api_key,
            sort_order=display_settings.sort_order,
            column_order=column_settings.column_order,
            rating_configs=rating_configs.to_dict(),
            known_nicks=known_nicks,
            autodenick_teammates=general_settings.autodenick_teammates,
            autoselect_logfile=general_settings.autoselect_logfile,
            only_activate_on_hypixel=general_settings.only_activate_on_hypixel,
            autohide_timeout=display_settings.autohide_timeout,
            show_on_tab=general_settings.show_on_tab,
            show_on_tab_keybind=general_settings.show_on_tab_keybind.to_dict(),
            tabcap_enabled=player_list_settings.tabcap_enabled,
            tabcap_add_players=player_list_settings.tabcap_add_players,
            tabcap_group_by_teams=player_list_settings.tabcap_group_by_teams,
            tabcap_store_captures=player_list_settings.tabcap_store_captures,
            autowho=autowho_settings.autowho,
            autowho_delay=autowho_settings.autowho_delay,
            chat_hotkey=autowho_settings.chat_hotkey.to_dict(),
            check_for_updates=general_settings.check_for_updates,
            include_patch_updates=general_settings.include_patch_updates,
            use_included_certs=general_settings.use_included_certs,
            stats_thread_count=performance_settings.stats_thread_count,
            discord_rich_presence=discord_settings.discord_rich_presence,
            discord_show_username=discord_settings.discord_show_username,
            discord_show_session_stats=discord_settings.discord_show_session_stats,
            discord_show_party=discord_settings.discord_show_party,
            hide_dead_players=display_settings.hide_dead_players,
            hide_from_screen_capture=display_settings.hide_from_screen_capture,
            disable_overrideredirect=disable_overrideredirect,
            hide_with_alpha=hide_with_alpha,
            alpha_hundredths=graphics_settings.alpha_hundredths,
            show_settings_preview=self._preview_shown,
            last_version=last_version,
            greatest_version=greatest_version,
        )

        with self.controller.settings.mutex:
            update_settings(new_settings, self.controller)

        self.overlay.window.apply_display_affinity()

        # Setup/stop tab listener
        # NOTE: This happens outside of update_settings, so care must be taken if
        #       update_settings is called somewhere else to also setup/stop the listener
        if self.overlay.tabcap_behavior.listener:
            self.overlay.setup_tab_listener(
                restart=general_settings.show_on_tab_keybind != old_show_on_tab_keybind
            )
        else:
            self.overlay.stop_tab_listener()

        # Go back to the main content
        self.overlay.switch_page("main")
