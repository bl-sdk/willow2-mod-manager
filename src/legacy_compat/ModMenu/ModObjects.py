# ruff: noqa: N802, D103, N999

from __future__ import annotations

import copy
import inspect
import json
from abc import ABCMeta
from dataclasses import dataclass, field
from enum import Enum, Flag, IntEnum, auto
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast, override

from legacy_compat import legacy_compat
from mods_base import (
    SETTINGS_DIR,
    AbstractCommand,
    BaseOption,
    ButtonOption,
    Game,
    GroupedOption,
    HookType,
    KeybindType,
    Mod,
    ModType,
    deregister_mod,
    register_mod,
)

from . import HookManager, KeybindManager, Options
from .NetworkManager import NetworkArgsDict, RegisterNetworkMethods, UnregisterNetworkMethods
lazy from .SettingsManager import LoadModSettings

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence


__all__: tuple[str, ...] = (
    "EnabledSaveType",
    "Game",
    "ModPriorities",
    "ModTypes",
    "Mods",
    "RegisterMod",
    "SDKMod",
)


# Wrapper class to auto register the new mod object when a legacy mod is added to the list
class _LegacyModList(list["SDKMod"]):
    @override
    def append(self, mod: SDKMod) -> None:
        super().append(mod)
        register_mod(mod.new_mod_obj)

    @override
    def remove(self, mod: SDKMod) -> None:
        super().remove(mod)
        deregister_mod(mod.new_mod_obj)


Mods = _LegacyModList()  # pyright: ignore[reportGeneralTypeIssues]


def RegisterMod(mod: SDKMod) -> None:
    Mods.append(mod)
    LoadModSettings(mod)


class ModPriorities(IntEnum):
    High = 10
    Standard = 0
    Low = -10
    Library = Low


class ModTypes(Flag):
    NONE = 0
    Utility = auto()
    Content = auto()
    Gameplay = auto()
    Library = auto()
    All = Utility | Content | Gameplay | Library


class EnabledSaveType(Enum):
    NotSaved = auto()
    LoadWithSettings = auto()
    LoadOnMainMenu = auto()


@dataclass
class _NewMod(Mod):
    settings_file: Path = None  # type: ignore
    legacy_mod: _LegacyMod = None  # type: ignore
    suppress_mod_option_changed: bool = field(init=False, default=False)

    @property
    @override
    def name(self) -> str:
        return self.legacy_mod.Name

    @name.setter
    def name(self, val: str) -> None:  # pyright: ignore[reportIncompatibleVariableOverride]
        self.legacy_mod.Name = val

    @property
    @override
    def author(self) -> str:
        return self.legacy_mod.Author

    @author.setter
    def author(self, val: str) -> None:  # pyright: ignore[reportIncompatibleVariableOverride]
        self.legacy_mod.Author = val

    @property
    @override
    def description(self) -> str:
        return self.legacy_mod.Description

    @description.setter
    def description(self, val: str) -> None:  # pyright: ignore[reportIncompatibleVariableOverride]
        self.legacy_mod.Description = val

    @property
    @override
    def version(self) -> str:
        return self.legacy_mod.Version

    @version.setter
    def version(self, val: str) -> None:  # pyright: ignore[reportIncompatibleVariableOverride]
        self.legacy_mod.Version = val

    @property
    @override
    def mod_type(self) -> ModType:
        return (
            ModType.Library
            if self.legacy_mod.Priority <= ModPriorities.Library
            else ModType.Standard
        )

    @mod_type.setter
    def mod_type(self, val: ModType) -> None:  # pyright: ignore[reportIncompatibleVariableOverride]
        match val:
            case ModType.Standard:
                self.legacy_mod.Priority = ModPriorities.Standard
            case ModType.Library:
                self.legacy_mod.Priority = ModPriorities.Library

    @property
    @override
    def supported_games(self) -> Game:
        return self.legacy_mod.SupportedGames

    @supported_games.setter
    def supported_games(self, val: Game) -> None:  # pyright: ignore[reportIncompatibleVariableOverride]
        self.legacy_mod.SupportedGames = val

    # Unlike options, binds can have an external persistent state, so we need to keep our list of
    # binds around to reuse them when possible
    _last_seen_legacy_binds: list[KeybindManager.Keybind] = field(
        default_factory=list[KeybindManager.Keybind],
    )
    _cached_keybinds: list[KeybindType] = field(default_factory=list[KeybindType])

    @property
    @override
    def keybinds(self) -> Sequence[KeybindType]:
        current_legacy_binds = list(self.legacy_mod.Keybinds)

        # For some reason we get called in init before our field has been initialized
        try:
            self._cached_keybinds  # noqa: B018
            self._last_seen_legacy_binds  # noqa: B018
        except AttributeError:
            self._cached_keybinds = []
            self._last_seen_legacy_binds = []

        if current_legacy_binds == self._last_seen_legacy_binds:
            return self._cached_keybinds
        self._last_seen_legacy_binds = current_legacy_binds

        for bind in self._cached_keybinds:
            bind.disable()
        self._cached_keybinds = [
            KeybindManager.convert_to_new_style_keybind(bind, self.legacy_mod)
            for bind in self.legacy_mod.Keybinds
        ]
        if self.is_enabled:
            for bind in self._cached_keybinds:
                bind.enable()
        return self._cached_keybinds

    @keybinds.setter
    def keybinds(self, val: Sequence[KeybindType]) -> None:  # pyright: ignore[reportIncompatibleVariableOverride]
        raise NotImplementedError("Unable to set keybinds on legacy sdk mod")

    @property
    @override
    def options(self) -> Sequence[BaseOption]:
        options = Options.convert_option_list_to_new_style_options(
            self.legacy_mod.Options,
            self.legacy_mod,
        )

        extra_settings_inputs: list[ButtonOption] = []
        for action in self.legacy_mod.SettingsInputs.values():
            if action in {"Enable", "Disable"}:
                continue

            def on_press(_: ButtonOption, action: str = action) -> None:
                with legacy_compat():
                    self.legacy_mod.SettingsInputPressed(action)

            extra_settings_inputs.append(ButtonOption(action, on_press=on_press))

        if extra_settings_inputs:
            options.insert(0, GroupedOption("Actions", extra_settings_inputs))

        return options

    @options.setter
    def options(self, val: Sequence[BaseOption]) -> None:  # pyright: ignore[reportIncompatibleVariableOverride]
        raise NotImplementedError("Unable to set options on legacy sdk mod")

    hooks: Sequence[HookType] = ()
    commands: Sequence[AbstractCommand] = ()

    _enabling_locked: bool = False

    @property
    @override
    def enabling_locked(self) -> bool:
        if not self._enabling_locked:
            return False

        # If not explicitly locked, also lock if we don't have an enable or disable action
        return len({"Enable", "Disable"}.intersection(self.legacy_mod.SettingsInputs.values())) == 0

    @enabling_locked.setter
    def enabling_locked(self, val: bool) -> None:  # pyright: ignore[reportIncompatibleVariableOverride]
        self._enabling_locked = val

    @property
    @override
    def auto_enable(self) -> bool:
        # During the default save mod settings function, return true for both types of saving,
        # to make sure that we add it to the settings file
        if inspect.stack()[1].function == "default_save_mod_settings":
            return self.legacy_mod.SaveEnabledState != EnabledSaveType.NotSaved

        # At all other times, treat load on main menu as *not* auto enabled, so that we can manually
        # implement it (inside LoadModSettings), rather than having mods_base load it immediately.
        return self.legacy_mod.SaveEnabledState == EnabledSaveType.LoadWithSettings

    @auto_enable.setter
    def auto_enable(self, val: bool) -> None:  # pyright: ignore[reportIncompatibleVariableOverride]
        self.legacy_mod.SaveEnabledState = (
            EnabledSaveType.LoadWithSettings if val else EnabledSaveType.NotSaved
        )

    def __init__(self, legacy_mod: _LegacyMod) -> None:
        self.legacy_mod = legacy_mod

        # `inspect.getfile` relies on the modules being in `sys.path`, so we have to grab this now,
        # before we remove them.
        self.settings_file = SETTINGS_DIR / (  # pyright: ignore[reportIncompatibleVariableOverride]
            Path(inspect.getfile(self.legacy_mod.__class__)).parent.name + ".json"
        )

        # Deliberately not calling super here, since we want to make sure the legacy mod has a
        # reference to this object first
        # It's called in the metaclass instead

    @override
    def load_settings(self) -> None:
        # We don't want to call mod option changed while loading settings, need to mark that
        self.suppress_mod_option_changed = True
        try:
            super().load_settings()
        finally:
            self.suppress_mod_option_changed = False

    @override
    def get_status(self) -> str:
        if Game.get_current() not in self.supported_games:
            return "<font color='#ffff00'>Incompatible</font>"

        match self.legacy_mod.Status:
            case None:
                if self.is_enabled:
                    return "<font color='#00ff00'>Enabled</font>"
                return "<font color='#ff0000'>Disabled</font>"
            case "Enabled":
                return "<font color='#00ff00'>Enabled</font>"
            case "Disabled":
                return "<font color='#ff0000'>Disabled</font>"
            case _:
                return self.legacy_mod.Status


class _LegacyModMeta(ABCMeta):
    legacy_clone_attributes: tuple[str, ...] = (
        "Author",
        "Description",
        "Version",
        "SupportedGames",
        "Types",
        "Priority",
        "SaveEnabledState",
        "Status",
        "SettingsInputs",
        "Options",
        "Keybinds",
        "server_functions",
        "client_functions",
        "_is_enabled",
    )

    def __init__(
        cls,
        name: str,
        bases: tuple[type, ...],
        attrs: dict[str, Any],
        /,
        **kwargs: Any,
    ) -> None:
        super().__init__(name, bases, attrs, **kwargs)

        for attr_name in _LegacyModMeta.legacy_clone_attributes:
            setattr(cls, attr_name, copy.copy(getattr(cls, attr_name)))

    def __call__(cls, *args: Any, **kwargs: Any) -> _LegacyMod:
        instance: _LegacyMod = super().__call__(*args, **kwargs)
        new_mod = _NewMod(instance)
        instance.new_mod_obj = new_mod
        new_mod.__post_init__()

        # Swap the enable/disable functions around
        original_enable = instance.Enable
        original_disable = instance.Disable

        # On enabling the new mod, we want to run the old mod function too
        def on_enable() -> None:
            with legacy_compat():
                original_enable()

                # And even though this was deprecated, some mods still rely on the changed events
                # fired after the mod was enabled
                for option in instance.Options:
                    if isinstance(option, Options.Value):
                        instance.ModOptionChanged(option, option.CurrentValue)  # type: ignore

                # If this is a load on main menu mod, we're treating it as if auto enable is off
                # everywhere *except* the settings file. This means the enable call won't
                # automatically save that we're enabled, since it thinks auto enable is off.
                if instance.SaveEnabledState == EnabledSaveType.LoadOnMainMenu:
                    new_mod.save_settings()

        def on_disable() -> None:
            with legacy_compat():
                original_disable()

            if instance.SaveEnabledState == EnabledSaveType.LoadOnMainMenu:
                new_mod.save_settings()

        new_mod.on_enable = on_enable
        new_mod.on_disable = on_disable

        # In case some of the old mod logic calls enable, we need to redirect that to the new enable
        instance.Enable = new_mod.enable  # pyrefly: ignore[method-assign]
        instance.Disable = new_mod.disable  # pyrefly: ignore[method-assign]

        return instance


type _OptionsBase = Options.Base


class _LegacyMod(metaclass=_LegacyModMeta):
    Name: str
    Author: str = "Unknown"
    Description: str = ""
    Version: str = "Unknown Version"

    SupportedGames: Game = Game.BL2 | Game.TPS | Game.AoDK
    Types: ModTypes = ModTypes.NONE
    Priority: int = ModPriorities.Standard
    SaveEnabledState: EnabledSaveType = EnabledSaveType.NotSaved

    Status: str | None = None
    SettingsInputs: dict[str, str] = {"Enter": "Enable"}  # noqa: RUF012 - mistake in the original we're stuck with
    Options: Sequence[_OptionsBase] = []
    Keybinds: Sequence[KeybindManager.Keybind] = []

    server_functions: set[Callable[..., None]] = set()  # noqa: RUF012
    client_functions: set[Callable[..., None]] = set()  # noqa: RUF012

    _is_enabled: bool | None = None

    new_mod_obj: _NewMod

    @property
    def IsEnabled(self) -> bool:
        return self.new_mod_obj.is_enabled

    @IsEnabled.setter
    def IsEnabled(self, val: bool) -> None:
        self.new_mod_obj.is_enabled = val

    def Enable(self) -> None:
        HookManager.RegisterHooks(self)
        RegisterNetworkMethods(self)

    def Disable(self) -> None:
        HookManager.RemoveHooks(self)
        UnregisterNetworkMethods(self)

    def SettingsInputPressed(self, action: str) -> None:
        pass

    def GameInputPressed(
        self,
        bind: KeybindManager.Keybind,
        event: KeybindManager.InputEvent,
    ) -> None:
        pass

    def ModOptionChanged(self, option: _OptionsBase, new_value: Any) -> None:
        pass

    @staticmethod
    def NetworkSerialize(arguments: NetworkArgsDict) -> str:
        return json.dumps(arguments)

    @staticmethod
    def NetworkDeserialize(serialized: str) -> NetworkArgsDict:
        return cast(NetworkArgsDict, json.loads(serialized))


SDKMod = _LegacyMod
