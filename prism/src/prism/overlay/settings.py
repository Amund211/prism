import logging
import threading
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Self, TextIO, TypedDict, TypeVar

import toml

from prism import VERSION_STRING
from prism.overlay.keybinds import (
    AlphanumericKeyDict,
    Key,
    KeyDict,
    SpecialKeyDict,
    construct_key,
    construct_key_dict,
)
from prism.overlay.output.cells import (
    DEFAULT_COLUMN_ORDER,
    ColumnName,
    object_is_column_name,
)
from prism.overlay.output.config import (
    RatingConfigCollection,
    RatingConfigCollectionDict,
    safe_read_rating_config_collection_dict,
)
from prism.utils import is_uuid
from prism.version import CURRENT_VERSION_INFO, VersionInfo

PLACEHOLDER_API_KEY = "insert-your-key-here"


logger = logging.getLogger(__name__)


class NickValue(TypedDict):
    """Value for a key in known_nicks"""

    uuid: str
    comment: str  # Usually the original ign


class SettingsDict(TypedDict):
    """Complete dict of settings"""

    user_id: str
    hypixel_api_key: str | None
    urchin_api_key: str | None
    sort_order: ColumnName
    column_order: tuple[ColumnName, ...]
    rating_configs: RatingConfigCollectionDict
    known_nicks: dict[str, NickValue]
    autodenick_teammates: bool
    autoselect_logfile: bool
    only_activate_on_hypixel: bool
    autohide_timeout: int
    show_on_tab: bool
    show_on_tab_keybind: KeyDict
    tabcap_enabled: bool
    tabcap_add_players: bool
    tabcap_group_by_teams: bool
    tabcap_store_captures: bool
    autowho: bool
    autowho_delay: float
    chat_hotkey: KeyDict
    check_for_updates: bool
    include_patch_updates: bool
    use_included_certs: bool
    stats_thread_count: int
    discord_rich_presence: bool
    discord_show_username: bool
    discord_show_session_stats: bool
    discord_show_party: bool
    hide_dead_players: bool
    hide_from_screen_capture: bool
    disable_overrideredirect: bool
    hide_with_alpha: bool
    alpha_hundredths: int
    show_settings_preview: bool
    last_version: str
    greatest_version: str


@dataclass(frozen=True, slots=True)
class TabcapBehavior:
    """What tabcap does, from the settings and the platform"""

    listener: bool
    read: bool
    add_players: bool
    group_by_teams: bool
    store: bool


@dataclass
class Settings:
    """Class holding user settings for the application"""

    user_id: str
    hypixel_api_key: str | None
    urchin_api_key: str | None
    sort_order: ColumnName
    column_order: tuple[ColumnName, ...]
    rating_configs: RatingConfigCollection
    known_nicks: dict[str, NickValue]
    autodenick_teammates: bool
    autoselect_logfile: bool
    only_activate_on_hypixel: bool
    autohide_timeout: int
    show_on_tab: bool
    show_on_tab_keybind: Key
    tabcap_enabled: bool
    tabcap_add_players: bool
    tabcap_group_by_teams: bool
    tabcap_store_captures: bool
    autowho: bool
    autowho_delay: float
    chat_hotkey: Key
    check_for_updates: bool
    include_patch_updates: bool
    use_included_certs: bool
    stats_thread_count: int
    discord_rich_presence: bool
    discord_show_username: bool
    discord_show_session_stats: bool
    discord_show_party: bool
    hide_dead_players: bool
    hide_from_screen_capture: bool
    disable_overrideredirect: bool
    hide_with_alpha: bool
    alpha_hundredths: int
    show_settings_preview: bool
    last_version: str
    greatest_version: str

    write_settings_file_utf8: Callable[[], TextIO] = field(compare=False, repr=False)

    mutex: threading.Lock = field(
        default_factory=threading.Lock, init=False, compare=False, repr=False
    )

    @property
    def sort_ascending(self) -> bool:
        """Return True if the sort order is ascending for the current sort column"""
        return self.rating_configs.sort_ascending_for(self.sort_order)

    def tabcap_behavior(self, *, capture_supported: bool) -> TabcapBehavior:
        """Sub-settings apply only when the player list is read"""
        read = self.tabcap_enabled and capture_supported
        return TabcapBehavior(
            listener=self.show_on_tab or read,
            read=read,
            add_players=read and self.tabcap_add_players,
            group_by_teams=read and self.tabcap_group_by_teams,
            store=read and self.tabcap_store_captures,
        )

    @classmethod
    def from_dict(
        cls, source: SettingsDict, write_settings_file_utf8: Callable[[], TextIO]
    ) -> Self:
        return cls(
            user_id=source["user_id"],
            hypixel_api_key=source["hypixel_api_key"],
            urchin_api_key=source["urchin_api_key"],
            sort_order=source["sort_order"],
            column_order=source["column_order"],
            rating_configs=RatingConfigCollection.from_dict(source["rating_configs"]),
            known_nicks=source["known_nicks"],
            autodenick_teammates=source["autodenick_teammates"],
            autoselect_logfile=source["autoselect_logfile"],
            only_activate_on_hypixel=source["only_activate_on_hypixel"],
            autohide_timeout=source["autohide_timeout"],
            show_on_tab=source["show_on_tab"],
            show_on_tab_keybind=construct_key(source["show_on_tab_keybind"]),
            tabcap_enabled=source["tabcap_enabled"],
            tabcap_add_players=source["tabcap_add_players"],
            tabcap_group_by_teams=source["tabcap_group_by_teams"],
            tabcap_store_captures=source["tabcap_store_captures"],
            autowho=source["autowho"],
            autowho_delay=source["autowho_delay"],
            chat_hotkey=construct_key(source["chat_hotkey"]),
            check_for_updates=source["check_for_updates"],
            include_patch_updates=source["include_patch_updates"],
            use_included_certs=source["use_included_certs"],
            stats_thread_count=source["stats_thread_count"],
            discord_rich_presence=source["discord_rich_presence"],
            discord_show_username=source["discord_show_username"],
            discord_show_session_stats=source["discord_show_session_stats"],
            discord_show_party=source["discord_show_party"],
            hide_dead_players=source["hide_dead_players"],
            hide_from_screen_capture=source["hide_from_screen_capture"],
            disable_overrideredirect=source["disable_overrideredirect"],
            hide_with_alpha=source["hide_with_alpha"],
            alpha_hundredths=source["alpha_hundredths"],
            show_settings_preview=source["show_settings_preview"],
            write_settings_file_utf8=write_settings_file_utf8,
            last_version=source["last_version"],
            greatest_version=source["greatest_version"],
        )

    def to_dict(self) -> SettingsDict:
        return {
            "user_id": self.user_id,
            "hypixel_api_key": self.hypixel_api_key,
            "urchin_api_key": self.urchin_api_key,
            "sort_order": self.sort_order,
            "column_order": self.column_order,
            "rating_configs": self.rating_configs.to_dict(),
            "known_nicks": self.known_nicks,
            "autodenick_teammates": self.autodenick_teammates,
            "autoselect_logfile": self.autoselect_logfile,
            "only_activate_on_hypixel": self.only_activate_on_hypixel,
            "autohide_timeout": self.autohide_timeout,
            "show_on_tab": self.show_on_tab,
            "show_on_tab_keybind": self.show_on_tab_keybind.to_dict(),
            "tabcap_enabled": self.tabcap_enabled,
            "tabcap_add_players": self.tabcap_add_players,
            "tabcap_group_by_teams": self.tabcap_group_by_teams,
            "tabcap_store_captures": self.tabcap_store_captures,
            "autowho": self.autowho,
            "autowho_delay": self.autowho_delay,
            "chat_hotkey": self.chat_hotkey.to_dict(),
            "check_for_updates": self.check_for_updates,
            "include_patch_updates": self.include_patch_updates,
            "use_included_certs": self.use_included_certs,
            "stats_thread_count": self.stats_thread_count,
            "discord_rich_presence": self.discord_rich_presence,
            "discord_show_username": self.discord_show_username,
            "discord_show_session_stats": self.discord_show_session_stats,
            "discord_show_party": self.discord_show_party,
            "hide_dead_players": self.hide_dead_players,
            "hide_from_screen_capture": self.hide_from_screen_capture,
            "disable_overrideredirect": self.disable_overrideredirect,
            "hide_with_alpha": self.hide_with_alpha,
            "alpha_hundredths": self.alpha_hundredths,
            "show_settings_preview": self.show_settings_preview,
            "last_version": self.last_version,
            "greatest_version": self.greatest_version,
        }

    def update_from(self, new_settings: SettingsDict) -> None:
        """Update the settings from the settings dict"""
        self.user_id = new_settings["user_id"]
        self.hypixel_api_key = new_settings["hypixel_api_key"]
        self.urchin_api_key = new_settings["urchin_api_key"]
        self.sort_order = new_settings["sort_order"]
        self.column_order = new_settings["column_order"]
        self.rating_configs = RatingConfigCollection.from_dict(
            new_settings["rating_configs"]
        )
        self.known_nicks = new_settings["known_nicks"]
        self.autodenick_teammates = new_settings["autodenick_teammates"]
        self.autoselect_logfile = new_settings["autoselect_logfile"]
        self.only_activate_on_hypixel = new_settings["only_activate_on_hypixel"]
        self.autohide_timeout = new_settings["autohide_timeout"]
        self.show_on_tab = new_settings["show_on_tab"]
        self.show_on_tab_keybind = construct_key(new_settings["show_on_tab_keybind"])
        self.tabcap_enabled = new_settings["tabcap_enabled"]
        self.tabcap_add_players = new_settings["tabcap_add_players"]
        self.tabcap_group_by_teams = new_settings["tabcap_group_by_teams"]
        self.tabcap_store_captures = new_settings["tabcap_store_captures"]
        self.autowho = new_settings["autowho"]
        self.autowho_delay = new_settings["autowho_delay"]
        self.chat_hotkey = construct_key(new_settings["chat_hotkey"])
        self.check_for_updates = new_settings["check_for_updates"]
        self.include_patch_updates = new_settings["include_patch_updates"]
        self.use_included_certs = new_settings["use_included_certs"]
        self.stats_thread_count = new_settings["stats_thread_count"]
        self.discord_rich_presence = new_settings["discord_rich_presence"]
        self.discord_show_username = new_settings["discord_show_username"]
        self.discord_show_session_stats = new_settings["discord_show_session_stats"]
        self.discord_show_party = new_settings["discord_show_party"]
        self.hide_dead_players = new_settings["hide_dead_players"]
        self.hide_from_screen_capture = new_settings["hide_from_screen_capture"]
        self.disable_overrideredirect = new_settings["disable_overrideredirect"]
        self.hide_with_alpha = new_settings["hide_with_alpha"]
        self.alpha_hundredths = new_settings["alpha_hundredths"]
        self.show_settings_preview = new_settings["show_settings_preview"]
        self.last_version = new_settings["last_version"]
        self.greatest_version = new_settings["greatest_version"]

    def flush_to_disk(self) -> None:
        # toml.load(path) uses encoding='utf-8'
        with self.write_settings_file_utf8() as f:
            toml.dump(self.to_dict(), f)
        logger.info(f"Wrote settings to disk: {self}")


# Generic type for value_or_default
ValueType = TypeVar("ValueType")


def value_or_default(value: ValueType | None, *, default: ValueType) -> ValueType:
    return value if value is not None else default


def api_key_is_valid(key: str) -> bool:
    """Return True if given key is a valid API key"""
    # Very permissive validity checks - no guarantee for validity
    return key != PLACEHOLDER_API_KEY and len(key) > 5


def read_settings(read_file: Callable[[], TextIO]) -> Mapping[str, object]:
    with read_file() as f:
        return toml.load(f)


def get_boolean_setting(
    incomplete_settings: Mapping[str, object],
    key: str,
    settings_updated: bool,
    *,
    default: bool,
) -> tuple[bool, bool]:
    """Return value, settings_updated"""
    value = incomplete_settings.get(key, None)

    if not isinstance(value, bool):
        return default, True

    return value, settings_updated


def fill_missing_settings(
    incomplete_settings: Mapping[str, object],
    default_stats_thread_count: int,
) -> tuple[SettingsDict, bool]:
    """Get settings from `incomplete_settings` and fill with defaults if missing"""
    settings_updated = False

    last_version = incomplete_settings.get("last_version", None)
    if last_version != VERSION_STRING:
        settings_updated = True
    last_version = VERSION_STRING

    greatest_version = incomplete_settings.get("greatest_version", None)
    if greatest_version is None or not isinstance(greatest_version, str):
        settings_updated = True
        greatest_version = VERSION_STRING
    else:
        # We have a current greatest version
        greatest_version_info = VersionInfo.parse(greatest_version)
        if greatest_version_info is None:
            settings_updated = True
            greatest_version = VERSION_STRING
        elif greatest_version_info.update_available(
            CURRENT_VERSION_INFO, ignore_patch_bumps=False
        ):
            settings_updated = True
            greatest_version = VERSION_STRING

    user_id = incomplete_settings.get("user_id", None)
    if not isinstance(user_id, str) or len(user_id) < 3:
        settings_updated = True
        user_id = uuid.uuid4().hex

    hypixel_api_key = incomplete_settings.get("hypixel_api_key", None)
    if hypixel_api_key is not None and (
        not isinstance(hypixel_api_key, str) or not api_key_is_valid(hypixel_api_key)
    ):
        settings_updated = True
        hypixel_api_key = None

    urchin_api_key = incomplete_settings.get("urchin_api_key", None)
    if not isinstance(urchin_api_key, str) or not is_uuid(urchin_api_key):
        settings_updated |= urchin_api_key is not None
        urchin_api_key = None

    sort_order: ColumnName | object = incomplete_settings.get("sort_order", None)
    if not object_is_column_name(sort_order):
        sort_order = "index"
        settings_updated = True

    raw_column_order = incomplete_settings.get("column_order", None)
    if isinstance(raw_column_order, (list, tuple)):
        column_order = tuple(filter(object_is_column_name, raw_column_order))
        settings_updated |= len(raw_column_order) != len(column_order)
    else:
        # Found no columns
        column_order = ()

    # No valid column_names provided
    if not column_order:
        column_order = DEFAULT_COLUMN_ORDER
        settings_updated = True

    (
        rating_configs_dict,
        rating_configs_updated,
    ) = safe_read_rating_config_collection_dict(
        incomplete_settings.get("rating_configs", None)
    )
    settings_updated |= rating_configs_updated

    known_nicks_source = incomplete_settings.get("known_nicks", None)
    if not isinstance(known_nicks_source, dict):
        settings_updated = True
        known_nicks_source = {}

    known_nicks: dict[str, NickValue] = {}
    for key, value in known_nicks_source.items():
        if not isinstance(key, str):
            settings_updated = True
            continue

        if not isinstance(value, dict):
            settings_updated = True
            continue

        nick_uuid = value.get("uuid", None)
        comment = value.get("comment", None)

        if not isinstance(nick_uuid, str) or not isinstance(comment, str):
            settings_updated = True
            continue

        known_nicks[key] = NickValue(uuid=nick_uuid, comment=comment)

    autodenick_teammates, settings_updated = get_boolean_setting(
        incomplete_settings, "autodenick_teammates", settings_updated, default=True
    )

    autoselect_logfile, settings_updated = get_boolean_setting(
        incomplete_settings, "autoselect_logfile", settings_updated, default=True
    )

    only_activate_on_hypixel, settings_updated = get_boolean_setting(
        incomplete_settings, "only_activate_on_hypixel", settings_updated, default=True
    )

    autohide_timeout = incomplete_settings.get("autohide_timeout", None)
    if not isinstance(autohide_timeout, int) or not 1 <= autohide_timeout <= 20:
        settings_updated = True
        autohide_timeout = 8

    show_on_tab, settings_updated = get_boolean_setting(
        incomplete_settings, "show_on_tab", settings_updated, default=True
    )

    show_on_tab_keybind: KeyDict
    sot_keybind_source = incomplete_settings.get("show_on_tab_keybind", None)
    if (
        # Invalid type
        not isinstance(sot_keybind_source, dict)
        # Failed parsing to key dict
        or (sot_keybind_key_dict := construct_key_dict(sot_keybind_source)) is None
    ):
        settings_updated = True
        # Special key with name tab and vk None is replaced with the real representation
        # for tab in the listener
        show_on_tab_keybind = SpecialKeyDict(name="tab", vk=None, key_type="special")
    else:
        show_on_tab_keybind = sot_keybind_key_dict

    tabcap_enabled, settings_updated = get_boolean_setting(
        incomplete_settings, "tabcap_enabled", settings_updated, default=True
    )

    tabcap_add_players, settings_updated = get_boolean_setting(
        incomplete_settings, "tabcap_add_players", settings_updated, default=True
    )

    tabcap_group_by_teams, settings_updated = get_boolean_setting(
        incomplete_settings, "tabcap_group_by_teams", settings_updated, default=True
    )

    tabcap_store_captures, settings_updated = get_boolean_setting(
        incomplete_settings, "tabcap_store_captures", settings_updated, default=False
    )

    autowho, settings_updated = get_boolean_setting(
        incomplete_settings, "autowho", settings_updated, default=True
    )

    autowho_delay = incomplete_settings.get("autowho_delay", None)
    if not isinstance(autowho_delay, (int, float)) or not 0.09 <= autowho_delay <= 5.0:
        settings_updated = True
        autowho_delay = 2.0

    chat_hotkey: KeyDict
    chat_hotkey_source = incomplete_settings.get("chat_hotkey", None)
    if (
        # Invalid type
        not isinstance(chat_hotkey_source, dict)
        # Failed parsing to key dict
        or (chat_hotkey_dict := construct_key_dict(chat_hotkey_source)) is None
    ):
        settings_updated = True
        chat_hotkey = AlphanumericKeyDict(name="t", char="t", key_type="alphanumeric")
    else:
        chat_hotkey = chat_hotkey_dict

    check_for_updates, settings_updated = get_boolean_setting(
        incomplete_settings, "check_for_updates", settings_updated, default=True
    )

    include_patch_updates, settings_updated = get_boolean_setting(
        incomplete_settings, "include_patch_updates", settings_updated, default=False
    )

    use_included_certs, settings_updated = get_boolean_setting(
        incomplete_settings, "use_included_certs", settings_updated, default=True
    )

    stats_thread_count = incomplete_settings.get("stats_thread_count", None)
    if not isinstance(stats_thread_count, int) or not 1 <= stats_thread_count <= 16:
        settings_updated = True
        stats_thread_count = default_stats_thread_count

    discord_rich_presence, settings_updated = get_boolean_setting(
        incomplete_settings, "discord_rich_presence", settings_updated, default=True
    )

    discord_show_username, settings_updated = get_boolean_setting(
        incomplete_settings, "discord_show_username", settings_updated, default=True
    )

    discord_show_session_stats, settings_updated = get_boolean_setting(
        incomplete_settings,
        "discord_show_session_stats",
        settings_updated,
        default=True,
    )

    discord_show_party, settings_updated = get_boolean_setting(
        incomplete_settings, "discord_show_party", settings_updated, default=False
    )

    hide_dead_players, settings_updated = get_boolean_setting(
        incomplete_settings, "hide_dead_players", settings_updated, default=True
    )

    hide_from_screen_capture, settings_updated = get_boolean_setting(
        incomplete_settings, "hide_from_screen_capture", settings_updated, default=True
    )

    disable_overrideredirect, settings_updated = get_boolean_setting(
        incomplete_settings, "disable_overrideredirect", settings_updated, default=False
    )

    hide_with_alpha, settings_updated = get_boolean_setting(
        incomplete_settings, "hide_with_alpha", settings_updated, default=False
    )

    alpha_hundredths = incomplete_settings.get("alpha_hundredths", None)
    if not isinstance(alpha_hundredths, int) or not 10 <= alpha_hundredths <= 100:
        settings_updated = True
        alpha_hundredths = 80

    show_settings_preview, settings_updated = get_boolean_setting(
        incomplete_settings, "show_settings_preview", settings_updated, default=True
    )

    return {
        "user_id": user_id,
        "hypixel_api_key": hypixel_api_key,
        "urchin_api_key": urchin_api_key,
        "sort_order": sort_order,
        "column_order": column_order,
        "rating_configs": rating_configs_dict,
        "known_nicks": known_nicks,
        "autodenick_teammates": autodenick_teammates,
        "autoselect_logfile": autoselect_logfile,
        "only_activate_on_hypixel": only_activate_on_hypixel,
        "autohide_timeout": autohide_timeout,
        "show_on_tab": show_on_tab,
        "show_on_tab_keybind": show_on_tab_keybind,
        "tabcap_enabled": tabcap_enabled,
        "tabcap_add_players": tabcap_add_players,
        "tabcap_group_by_teams": tabcap_group_by_teams,
        "tabcap_store_captures": tabcap_store_captures,
        "autowho": autowho,
        "autowho_delay": autowho_delay,
        "chat_hotkey": chat_hotkey,
        "check_for_updates": check_for_updates,
        "include_patch_updates": include_patch_updates,
        "use_included_certs": use_included_certs,
        "stats_thread_count": stats_thread_count,
        "discord_rich_presence": discord_rich_presence,
        "discord_show_username": discord_show_username,
        "discord_show_session_stats": discord_show_session_stats,
        "discord_show_party": discord_show_party,
        "hide_dead_players": hide_dead_players,
        "hide_from_screen_capture": hide_from_screen_capture,
        "disable_overrideredirect": disable_overrideredirect,
        "hide_with_alpha": hide_with_alpha,
        "alpha_hundredths": alpha_hundredths,
        "show_settings_preview": show_settings_preview,
        "last_version": last_version,
        "greatest_version": greatest_version,
    }, settings_updated


def get_settings(
    read_settings_file_utf8: Callable[[], TextIO],
    write_settings_file_utf8: Callable[[], TextIO],
    default_stats_thread_count: int,
    update_settings: Callable[[Settings, Mapping[str, object]], tuple[Settings, bool]],
) -> Settings:
    """
    Read the stored settings into a Settings object

    Calls get_api_key if it is missing
    NOTE: Will write to the path if the API key is missing
    """
    try:
        incomplete_settings = read_settings(read_settings_file_utf8)
    except Exception as e:
        # Error either in reading or parsing file
        incomplete_settings = {}
        logger.warning("Error reading settings file, using all defaults.", exc_info=e)

    settings_dict, settings_updated = fill_missing_settings(
        incomplete_settings, default_stats_thread_count
    )

    settings = Settings.from_dict(
        settings_dict, write_settings_file_utf8=write_settings_file_utf8
    )

    settings, post_update = update_settings(settings, incomplete_settings)

    if settings_updated or post_update:
        settings.flush_to_disk()

    logger.info(f"Read settings from disk: {settings}")
    return settings
