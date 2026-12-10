"""Versioned storage for persistent desktop-application preferences.

Preferences include display settings, form values, named presets, startup
behavior, and default run settings. The version 2 JSON document is written
atomically; callers supply defaults for optional values. Version 1 settings
are migrated where needed. Corrupt or unsupported files are preserved under
a timestamped name, and loading returns defaults with a warning.
"""

from __future__ import annotations

import json
import logging
import os
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final, cast

from fim.config.defaults import DEFAULT_PAIRWISE_MAX_DEMES
from fim.gui.jobs import MAX_RESERVED_PERCENT, JobPriority, MemoryReserveMode
from fim.paths import write_text_atomically
from fim.statistics.catalog import CATALOG

logger = logging.getLogger(__name__)

# Bumped whenever `GuiPreferences`'s on-disk shape changes incompatibly.
# A file whose own `schema_version` does not match this is treated
# exactly like a corrupt file (quarantined, defaults returned) rather
# than guessed at — the same policy `fim.persistence.manifest.
# CURRENT_SCHEMA_VERSION` already uses for run manifests.
CURRENT_SCHEMA_VERSION: Final = 2

# Version 1 files saved `max_generations` (and a since-retired window) as the
# explicit numbers the fixed defaults were (10000), in the last form,
# the Settings defaults and every named preset. Those defaults are now
# derived from the model ("auto"), and a saved 50 would silently override the
# derivation for every later run. A version 1 file is therefore read with
# that field set to `auto` wherever it was saved (a saved
# form must stay complete, or the whole form would be discarded); nothing
# else in the file is touched and nothing is quarantined.
LEGACY_SCHEMA_VERSION: Final = 1

# The ploidy a fresh configuration starts on when nothing is saved. Diploid,
# because that is what the botanists studying these plants have: a blank
# default blocked every first run until a ploidy was chosen.
DEFAULT_PLOIDY: Final = "2"
# The saved diagnostic logging levels (`gui.log_level`): only "debug",
# Settings' "Detailed"; absent means the usual level.
LOG_LEVELS: Final = ("debug",)
_DERIVED_FIELDS: Final = ("max_generations",)

# Injectable so a test can supply a fixed instant for the quarantine
# filename, matching `fim.paths.default_output_directory`'s own `Clock`
# parameter — a real caller never supplies this.
Clock = Callable[[], datetime]


RUN_GRAPH_KEYS: tuple[str, ...] = (
    "scatter",
    "trajectory",
    "alleleComposition",
    "frequencySpectrum",
    "ibd",
)
"""Every graph the Run card can show, in on-screen order (`run-graph-stage.js`'s
own `RUN_GRAPHS`, which this must stay in step with)."""

DEFAULT_RUN_GRAPHS: tuple[str, ...] = ("scatter", "trajectory")
"""What a fresh install shows together: the scatter and the trajectories."""

MAX_RUN_GRAPH_COLUMNS = 4
DEFAULT_RUN_GRAPH_COLUMNS = 2

SCATTER_STYLES: tuple[str, ...] = (
    "top-allele",
    "circles",
    "color",
    "badge",
    "color-badge",
    "density",
    "dots",
    "trail",
)
"""How the scatter plot draws its points (`scatter.js`'s own `SCATTER_STYLES`).
`circles` is the original encoding (radius grows with count). `top-allele`
(the default) draws every point small and muted, and each displayed deme's
own most-frequent allele separately, as a prominent marker sized by how many
sources' own top allele coincide (`fim.viz.scatter._panel`'s own
`highlighted_points`) -- Lou Jost's own fix for a pooled batch's "most
frequent" marker otherwise reading as one row chosen from the whole pool,
not each replicate's own top allele."""

DEFAULT_SCATTER_STYLE = "top-allele"

TRAJECTORY_DISPLAYS: tuple[str, ...] = (
    "every_generation",
    "trailing_mean",
    "cumulative_mean",
)
"""How the trajectory graph draws each statistic: its value at every
recorded generation (the noise drift leaves in it), its trailing mean over
the convergence window, or its cumulative mean from where averaging began
(the run's own estimate as it accumulates), both means with a
standard-error band (`run-view-completed.js`'s own `trailingMeanSeries`
and `cumulativeMeanSeries`)."""

DEFAULT_TRAJECTORY_DISPLAY = "every_generation"

TRAJECTORY_BAND_WIDTHS: tuple[int, ...] = (1, 2)
"""How wide the trajectory graph's bands are, in sigmas or standard errors.

One choice for every band: the sigma band of the "every generation" display
(the spread of the statistic over the evidence window) and the standard-error
band of the two averaged displays (design 6.8)."""

DEFAULT_TRAJECTORY_BAND_WIDTH = 2


def _parse_shown_statistics(gui: Mapping[str, Any]) -> tuple[str, ...] | None:
    """Read `gui.shown_statistics`: catalog keys, or `None` for the default.

    Unknown keys (a statistic a later version removed) are dropped rather
    than rejected. An empty list is kept: hiding every statistic is a
    choice, not a missing value.
    """
    raw = gui.get("shown_statistics")
    if raw is None:
        return None
    if not isinstance(raw, list) or not all(isinstance(key, str) for key in raw):
        raise ValueError("preferences 'gui.shown_statistics' must be a list of strings")
    wanted = set(raw)
    return tuple(entry.key for entry in CATALOG if entry.key in wanted)


def _parse_pairwise_max_demes(gui: Mapping[str, Any]) -> int:
    """Read `gui.pairwise_max_demes`: a positive integer."""
    value = gui.get("pairwise_max_demes", DEFAULT_PAIRWISE_MAX_DEMES)
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(
            "preferences 'gui.pairwise_max_demes' must be a positive integer"
        )
    return value


def _parse_reserved_cores(gui: Mapping[str, Any]) -> int:
    """Read `gui.reserved_cores`: a non-negative integer."""
    value = gui.get("reserved_cores", 0)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(
            "preferences 'gui.reserved_cores' must be a non-negative integer"
        )
    return value


def _parse_reserved_cores_percent(gui: Mapping[str, Any]) -> int | None:
    """Read `gui.reserved_cores_percent`: an optional percentage from 0 to 100."""
    value = gui.get("reserved_cores_percent")
    if value is None:
        return None
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or not 0 <= value <= MAX_RESERVED_PERCENT
    ):
        raise ValueError(
            "preferences 'gui.reserved_cores_percent' must be an integer "
            f"from 0 to {MAX_RESERVED_PERCENT}"
        )
    return value


def _parse_run_priority(gui: Mapping[str, Any]) -> JobPriority:
    """Read `gui.run_priority`: a supported child-worker priority."""
    value = gui.get("run_priority", "lower")
    if not isinstance(value, str) or value not in ("normal", "lower", "lowest"):
        raise ValueError(
            "preferences 'gui.run_priority' must be 'normal', 'lower', or 'lowest'"
        )
    return cast("JobPriority", value)


def _parse_memory_reserve(gui: Mapping[str, Any]) -> tuple[MemoryReserveMode, int]:
    """Read the automatic, GiB, or percentage memory-reserve setting."""
    mode = gui.get("memory_reserve_mode", "auto")
    value = gui.get("memory_reserve_value", 0)
    if mode not in ("auto", "gib", "percent"):
        raise ValueError(
            "preferences 'gui.memory_reserve_mode' must be auto, gib, or percent"
        )
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(
            "preferences 'gui.memory_reserve_value' must be a non-negative integer"
        )
    if mode == "auto" and value != 0:
        raise ValueError(
            "preferences 'gui.memory_reserve_value' must be zero in auto mode"
        )
    if mode == "percent" and value > MAX_RESERVED_PERCENT:
        raise ValueError(
            "preferences 'gui.memory_reserve_value' cannot exceed "
            f"{MAX_RESERVED_PERCENT} percent"
        )
    return cast("MemoryReserveMode", mode), value


def _parse_background_work_settings(
    gui: Mapping[str, Any],
) -> tuple[int, int | None, JobPriority, MemoryReserveMode, int]:
    """Read and validate priority and CPU/memory reserve settings."""
    reserved_cores = _parse_reserved_cores(gui)
    reserved_cores_percent = _parse_reserved_cores_percent(gui)
    if reserved_cores and reserved_cores_percent is not None:
        raise ValueError(
            "preferences 'gui.reserved_cores' and "
            "'gui.reserved_cores_percent' cannot both be set"
        )
    memory_reserve_mode, memory_reserve_value = _parse_memory_reserve(gui)
    return (
        reserved_cores,
        reserved_cores_percent,
        _parse_run_priority(gui),
        memory_reserve_mode,
        memory_reserve_value,
    )


def _parse_run_graphs(gui: Mapping[str, Any]) -> tuple[str, ...] | None:
    """Read `gui.run_graphs`: a list of known graph keys, or `None` for the default.

    Unknown keys (a graph a later version removed) are dropped rather than
    rejected, and a list left empty by that means "use the default".
    """
    raw = gui.get("run_graphs")
    if raw is None:
        return None
    if not isinstance(raw, list) or not all(isinstance(key, str) for key in raw):
        raise ValueError("preferences 'gui.run_graphs' must be a list of strings")
    kept = tuple(key for key in RUN_GRAPH_KEYS if key in raw)
    return kept or None


def _parse_run_graph_columns(gui: Mapping[str, Any]) -> int:
    """Read `gui.run_graph_columns`: an integer 1 to `MAX_RUN_GRAPH_COLUMNS`."""
    value = gui.get("run_graph_columns", DEFAULT_RUN_GRAPH_COLUMNS)
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or not 1 <= value <= MAX_RUN_GRAPH_COLUMNS
    ):
        raise ValueError(
            "preferences 'gui.run_graph_columns' must be an integer "
            f"from 1 to {MAX_RUN_GRAPH_COLUMNS}"
        )
    return value


def _parse_log_level(gui: Mapping[str, Any]) -> str | None:
    """Return the saved diagnostic logging level, or `None` for the usual one.

    Raises:
        ValueError: The saved value is not one of `LOG_LEVELS`.
    """
    log_level = gui.get("log_level")
    if log_level is not None and log_level not in LOG_LEVELS:
        raise ValueError("preferences 'gui.log_level' must be 'debug'")
    return log_level if log_level is None else str(log_level)


def _parse_band_width(gui: Mapping[str, Any]) -> int:
    """Read `gui.trajectory_band_width`: 1 or 2."""
    value = gui.get("trajectory_band_width", DEFAULT_TRAJECTORY_BAND_WIDTH)
    if isinstance(value, bool) or value not in TRAJECTORY_BAND_WIDTHS:
        raise ValueError("preferences 'gui.trajectory_band_width' must be 1 or 2")
    return int(value)


def _choice(
    gui: Mapping[str, Any], key: str, default: str, allowed: tuple[str, ...]
) -> str:
    """Return `gui[key]` (or `default`), requiring it to be one of `allowed`."""
    value = gui.get(key, default)
    if value not in allowed:
        options = ", ".join(repr(option) for option in allowed)
        raise ValueError(f"preferences 'gui.{key}' must be one of {options}")
    return str(value)


@dataclass(frozen=True, slots=True)
class GuiPreferences:
    """One loaded (or default) snapshot of the GUI's own preferences.

    Args:
        significant_digits: The View menu's display-rounding precision,
            or `None` if never saved — `Api.__init__` falls back to its
            own `_DEFAULT_DISPLAY_SIGNIFICANT_DIGITS` in that case.
        form_values: The model-input form's last successfully submitted
            values (`Api.start_run`'s own `values: dict[str, str]`
            argument, which already includes the Batch tab's
            `max_workers` field for a batch run), or `None` if no run
            has ever been started. Re-validated through `config_form.
            form_values_to_payload`/`SimulationParams.from_mapping` on
            load, exactly like a real submission — this store never
            carries its own copy of that validation.
        named_presets: The user's own saved configurations, name ->
            form values (the identical shape `form_values` above uses),
            or `None` if none have ever been saved. Re-validated on load
            exactly like `form_values` — see `with_named_preset`'s own
            docstring for how a name is added or overwritten.
        dark_mode_override: `"light"`, `"dark"`, or `None` to follow the
            OS-level preference (the app's own default) — never a
            stored `"system"` string, since absence already means that.
        log_level: `"debug"` for Settings' "Detailed" diagnostic
            logging (`fim.log` records DEBUG lines, for a problem
            report), or `None` for the usual level.
        welcome_dismissed: Whether the first-launch welcome panel
            (botanist GUI design doc `20260907-claude-sonnet-5-botanist-
            gui-redesign.md` §10) has already been shown and dismissed —
            `False` by default, distinct from `form_values is None`
            ("no run has ever completed"): a user who dismisses the
            panel via "Start from scratch" without ever running anything
            must not see it again on the next launch either.
        startup_behavior: `"restore"` to load the last valid submitted
            form at startup, or `"restart"` to use the starter form.
        default_run_settings: The Settings dialog's own execution/
            convergence-selection defaults (`config_form.
            DEFAULT_RUN_SETTING_FIELD_NAMES`' own keys), or `None` if
            never saved — `Api.get_default_run_settings` falls back to
            the starter values for that same key set in that case.
        results_location_override: The Settings dialog's own "Storage
            location" field (`20260918-claude-sonnet-5-configurable-
            storage-root-design.md`, `selby/restricted`, §7), or `None`
            if never saved — `fim.gui.app._apply_saved_results_
            location_override` applies it once, at the *next* launch
            (Option D1), never mid-session. `None` here means "no
            Settings override," not "results/ has no location at all" —
            `fim.paths.results_directory()` still has its own further
            fallback chain regardless.
        run_graphs: The graphs the Run card shows together, in
            `RUN_GRAPH_KEYS` order, or `None` for `DEFAULT_RUN_GRAPHS`.
        run_graph_columns: How many columns the shown graphs are laid out
            in (rows follow); 1 to `MAX_RUN_GRAPH_COLUMNS`.
        scatter_style: One of `SCATTER_STYLES`.
        trajectory_display: One of `TRAJECTORY_DISPLAYS`.
        trajectory_band_width: One of `TRAJECTORY_BAND_WIDTHS`.
        show_identity_recovery_trajectory: Whether the trajectory graph
            draws Whitlock's (1992) theoretical identity-recovery curve,
            `f_0` after a founder event — off by default. Unlike `shown_
            statistics`, this is not a catalog entry: the curve is a
            closed-form reference computed from `N`/`m` alone, not a
            measurement this run's own report carries, so it is a Run-
            card display choice (like `trajectory_display`) rather than
            a statistic to show or hide (`doc/statistics.md`, "Identity
            recovery").
        shown_statistics: The statistics shown (Settings, "Statistics
            shown"), as catalog keys in catalog order, or `None` for the
            catalog's own defaults. Every statistic is saved in each
            run's results whatever this holds; showing one of the
            expensive ones also sets `track_expensive_statistics` for
            later runs (`Api._merge_default_run_settings`).
        pairwise_max_demes: Largest deme count for which a run saves
            every deme pair's Nei identities (`pairwise.json`).
        memory_reserve_mode: `"auto"`, `"gib"`, or `"percent"`; automatic
            mode reserves the larger of 2 GiB and 10% of physical memory.
        memory_reserve_value: Whole GiB or percent, or zero in automatic mode.
        default_ploidy: `"2"` (the default: diploid) or `"1"`-`"4"`, or
            `""` when the botanist chose "Ask me each time" -- the
            ploidy a fresh configuration's form starts on (Settings'
            "Default ploidy"). A blank ploidy stops a run from starting
            ("ploidy must be chosen"), so a botanist who has not yet
            chosen gets diploid rather than a blocked form. Deliberately separate from
            `default_run_settings`: those are merged back into a
            submission at run time, which would overwrite a ploidy the
            botanist chose for this particular run; this only seeds a
            fresh form and is never applied afterwards.
    """

    significant_digits: int | None = None
    form_values: dict[str, str] | None = None
    named_presets: dict[str, dict[str, str]] | None = None
    dark_mode_override: str | None = None
    log_level: str | None = None
    welcome_dismissed: bool = False
    startup_behavior: str = "restore"
    default_run_settings: dict[str, str] | None = None
    results_location_override: str | None = None
    default_ploidy: str = DEFAULT_PLOIDY
    run_graphs: tuple[str, ...] | None = None
    run_graph_columns: int = DEFAULT_RUN_GRAPH_COLUMNS
    scatter_style: str = DEFAULT_SCATTER_STYLE
    trajectory_display: str = DEFAULT_TRAJECTORY_DISPLAY
    trajectory_band_width: int = DEFAULT_TRAJECTORY_BAND_WIDTH
    show_identity_recovery_trajectory: bool = False
    shown_statistics: tuple[str, ...] | None = None
    pairwise_max_demes: int = DEFAULT_PAIRWISE_MAX_DEMES
    reserved_cores: int = 0
    reserved_cores_percent: int | None = None
    run_priority: JobPriority = "lower"
    memory_reserve_mode: MemoryReserveMode = "auto"
    memory_reserve_value: int = 0

    def _run_card_dict(self) -> dict[str, Any]:
        """The Run card display choices that differ from their defaults."""
        result: dict[str, Any] = {}
        if self.run_graphs is not None:
            result["run_graphs"] = list(self.run_graphs)
        if self.run_graph_columns != DEFAULT_RUN_GRAPH_COLUMNS:
            result["run_graph_columns"] = self.run_graph_columns
        if self.scatter_style != DEFAULT_SCATTER_STYLE:
            result["scatter_style"] = self.scatter_style
        if self.trajectory_display != DEFAULT_TRAJECTORY_DISPLAY:
            result["trajectory_display"] = self.trajectory_display
        if self.trajectory_band_width != DEFAULT_TRAJECTORY_BAND_WIDTH:
            result["trajectory_band_width"] = self.trajectory_band_width
        if self.show_identity_recovery_trajectory:
            result["show_identity_recovery_trajectory"] = True
        if self.shown_statistics is not None:
            result["shown_statistics"] = list(self.shown_statistics)
        if self.pairwise_max_demes != DEFAULT_PAIRWISE_MAX_DEMES:
            result["pairwise_max_demes"] = self.pairwise_max_demes
        return result

    def _memory_reserve_dict(self) -> dict[str, Any]:
        """The memory reserve choices that differ from their defaults."""
        if self.memory_reserve_mode == "auto":
            return {}
        return {
            "memory_reserve_mode": self.memory_reserve_mode,
            "memory_reserve_value": self.memory_reserve_value,
        }

    def _diagnostics_dict(self) -> dict[str, Any]:
        """The diagnostic logging choice, when it differs from the default."""
        return {} if self.log_level is None else {"log_level": self.log_level}

    def to_dict(self) -> dict[str, Any]:
        """Return the on-disk JSON shape this preference set writes as."""
        gui: dict[str, Any] = {}
        if self.significant_digits is not None:
            gui["significant_digits"] = self.significant_digits
        if self.dark_mode_override is not None:
            gui["dark_mode_override"] = self.dark_mode_override
        if self.welcome_dismissed:
            gui["welcome_dismissed"] = True
        if self.startup_behavior != "restore":
            gui["startup_behavior"] = self.startup_behavior
        if self.results_location_override is not None:
            gui["results_location_override"] = self.results_location_override
        if self.reserved_cores != 0:
            gui["reserved_cores"] = self.reserved_cores
        if self.reserved_cores_percent is not None:
            gui["reserved_cores_percent"] = self.reserved_cores_percent
        if self.run_priority != "lower":
            gui["run_priority"] = self.run_priority
        gui.update(self._memory_reserve_dict())
        gui.update(self._diagnostics_dict())
        # Written whenever it differs from the default, including the blank
        # "Ask me each time" choice, which would otherwise be lost and read
        # back as diploid.
        if self.default_ploidy != DEFAULT_PLOIDY:
            gui["default_ploidy"] = self.default_ploidy
        gui.update(self._run_card_dict())
        result: dict[str, Any] = {"schema_version": CURRENT_SCHEMA_VERSION, "gui": gui}
        if self.form_values is not None:
            result["form"] = dict(self.form_values)
        if self.named_presets is not None:
            result["presets"] = {
                name: dict(values) for name, values in self.named_presets.items()
            }
        if self.default_run_settings is not None:
            result["default_run_settings"] = dict(self.default_run_settings)
        return result

    @staticmethod
    def from_dict(data: Mapping[str, Any]) -> GuiPreferences:
        """Parse the on-disk JSON shape `to_dict` writes.

        Raises:
            ValueError: `data["schema_version"]` is absent or does not
                equal `CURRENT_SCHEMA_VERSION`, or a field has the wrong
                shape — either way, the caller (`load_preferences`)
                treats this identically to malformed JSON: quarantine
                and fall back to defaults, never a partial, guessed-at
                merge of an unrecognized shape.
        """
        found_version = data.get("schema_version")
        if found_version not in (LEGACY_SCHEMA_VERSION, CURRENT_SCHEMA_VERSION):
            raise ValueError(
                f"unsupported preferences schema_version: {found_version!r}"
            )
        if found_version == LEGACY_SCHEMA_VERSION:
            data = _with_derived_fields_reset(data)
        gui = data.get("gui", {})
        if not isinstance(gui, Mapping):
            raise ValueError("preferences 'gui' section must be an object")
        dark_mode_override = gui.get("dark_mode_override")
        if dark_mode_override is not None and dark_mode_override not in (
            "light",
            "dark",
        ):
            raise ValueError(
                "preferences 'gui.dark_mode_override' must be 'light' or 'dark'"
            )
        startup_behavior = gui.get("startup_behavior", "restore")
        if startup_behavior not in ("restart", "restore"):
            raise ValueError(
                "preferences 'gui.startup_behavior' must be 'restart' or 'restore'"
            )
        results_location_override = gui.get("results_location_override")
        if results_location_override is not None and not isinstance(
            results_location_override, str
        ):
            raise ValueError(
                "preferences 'gui.results_location_override' must be a string"
            )
        default_ploidy = _choice(
            gui, "default_ploidy", DEFAULT_PLOIDY, ("", "1", "2", "3", "4")
        )
        form_values = data.get("form")
        if form_values is not None:
            if not isinstance(form_values, Mapping) or not all(
                isinstance(key, str) and isinstance(value, str)
                for key, value in form_values.items()
            ):
                raise ValueError("preferences 'form' section must be a str->str object")
            form_values = dict(form_values)
        named_presets = data.get("presets")
        if named_presets is not None:
            if not isinstance(named_presets, Mapping) or not all(
                isinstance(name, str)
                and isinstance(values, Mapping)
                and all(
                    isinstance(key, str) and isinstance(value, str)
                    for key, value in values.items()
                )
                for name, values in named_presets.items()
            ):
                raise ValueError(
                    "preferences 'presets' section must be a str->(str->str) object"
                )
            named_presets = {
                name: dict(values) for name, values in named_presets.items()
            }
        default_run_settings = data.get("default_run_settings")
        if default_run_settings is not None:
            if not isinstance(default_run_settings, Mapping) or not all(
                isinstance(key, str) and isinstance(value, str)
                for key, value in default_run_settings.items()
            ):
                raise ValueError(
                    "preferences 'default_run_settings' section must be a "
                    "str->str object"
                )
            default_run_settings = dict(default_run_settings)
        (
            reserved_cores,
            reserved_cores_percent,
            run_priority,
            memory_reserve_mode,
            memory_reserve_value,
        ) = _parse_background_work_settings(gui)
        return GuiPreferences(
            significant_digits=gui.get("significant_digits"),
            form_values=form_values,
            named_presets=named_presets,
            dark_mode_override=dark_mode_override,
            log_level=_parse_log_level(gui),
            welcome_dismissed=bool(gui.get("welcome_dismissed", False)),
            startup_behavior=startup_behavior,
            default_run_settings=default_run_settings,
            results_location_override=results_location_override,
            default_ploidy=default_ploidy,
            run_graphs=_parse_run_graphs(gui),
            run_graph_columns=_parse_run_graph_columns(gui),
            scatter_style=_choice(
                gui, "scatter_style", DEFAULT_SCATTER_STYLE, SCATTER_STYLES
            ),
            trajectory_display=_choice(
                gui,
                "trajectory_display",
                DEFAULT_TRAJECTORY_DISPLAY,
                TRAJECTORY_DISPLAYS,
            ),
            trajectory_band_width=_parse_band_width(gui),
            show_identity_recovery_trajectory=bool(
                gui.get("show_identity_recovery_trajectory", False)
            ),
            shown_statistics=_parse_shown_statistics(gui),
            pairwise_max_demes=_parse_pairwise_max_demes(gui),
            reserved_cores=reserved_cores,
            reserved_cores_percent=reserved_cores_percent,
            run_priority=run_priority,
            memory_reserve_mode=memory_reserve_mode,
            memory_reserve_value=memory_reserve_value,
        )

    def with_form_values(self, form_values: Mapping[str, str]) -> GuiPreferences:
        """Return a copy with `form_values` replaced — the common `start_run` update."""
        return replace(self, form_values=dict(form_values))

    def with_named_preset(
        self, name: str, form_values: Mapping[str, str]
    ) -> GuiPreferences:
        """Return a copy with one named preset added, or overwritten by the same name.

        Args:
            name: The preset's own display name — also its unique key;
                saving under a name that already exists silently
                overwrites it (the same "the newest save wins, no
                separate rename/overwrite prompt" convention a plain
                file save already uses).
            form_values: The current form's own values to remember —
                the identical shape `with_form_values` already takes.
        """
        updated = dict(self.named_presets) if self.named_presets is not None else {}
        updated[name] = dict(form_values)
        return replace(self, named_presets=updated)

    def without_named_preset(self, name: str) -> GuiPreferences:
        """Return a copy with one named preset removed, if it existed.

        A `name` that does not exist is a silent no-op, not an error —
        the GUI's own delete affordance only ever offers a name it just
        listed, so this can only race a preference file edited by hand
        or by a second launch, not a real user-facing mistake worth
        surfacing.
        """
        if self.named_presets is None or name not in self.named_presets:
            return self
        updated = dict(self.named_presets)
        del updated[name]
        return replace(self, named_presets=updated)

    def with_significant_digits(self, significant_digits: int) -> GuiPreferences:
        """Return a copy with `significant_digits` replaced.

        The `set_significant_digits` bridge method's own update.
        """
        return replace(self, significant_digits=significant_digits)

    def with_dark_mode_override(self, dark_mode_override: str | None) -> GuiPreferences:
        """Return a copy with `dark_mode_override` replaced.

        The `set_dark_mode_override` bridge method's own update.
        `None` returns to following the OS-level preference — a real,
        first-class choice (design §11.2 does not require an override to
        stay set forever), not merely "clear an error."
        """
        return replace(self, dark_mode_override=dark_mode_override)

    def with_log_level(self, log_level: str | None) -> GuiPreferences:
        """Return a copy with `log_level` replaced.

        The `set_diagnostic_logging` bridge method's own update: `"debug"`
        for detailed logging, `None` for the usual level.
        """
        return replace(self, log_level=log_level)

    def with_welcome_dismissed(self) -> GuiPreferences:
        """Return a copy with `welcome_dismissed` set.

        One-directional on purpose — nothing ever needs to show the
        first-launch welcome panel a second time, so there is no
        `without_welcome_dismissed`/parameterized setter the way
        `dark_mode_override` needs one to support returning to "follow
        the OS."
        """
        return replace(self, welcome_dismissed=True)

    def with_startup_behavior(self, startup_behavior: str) -> GuiPreferences:
        """Return a copy with `startup_behavior` replaced.

        Args:
            startup_behavior: `"restore"` to reuse the last valid form at
                startup, or `"restart"` to start from the starter form.
        """
        return replace(self, startup_behavior=startup_behavior)

    def with_default_run_settings(self, values: Mapping[str, str]) -> GuiPreferences:
        """Return a copy with `default_run_settings` replaced.

        The `Api.set_default_run_settings` bridge method's own update —
        `values` is already validated and projected down to `config_form.
        DEFAULT_RUN_SETTING_FIELD_NAMES` by that method before it ever
        reaches here (the same division of labor `with_form_values` and
        `start_run`'s own validation already establish).
        """
        return replace(self, default_run_settings=dict(values))

    def with_results_location_override(self, path: str | None) -> GuiPreferences:
        """Return a copy with `results_location_override` replaced.

        The `Api.set_results_location` bridge method's own update —
        `path` is already validated as a writable directory by that
        method before it ever reaches here. `None` clears a previously
        saved override, not merely "leaves it unset" — `Api.set_
        results_location` never passes `None` itself today (there is no
        "clear this field" affordance in Settings yet), but this
        matches `with_form_values`'s own "replace wholesale" shape
        rather than silently only ever growing.
        """
        return replace(self, results_location_override=path)

    def with_run_card_layout(
        self,
        *,
        run_graphs: tuple[str, ...] | None = None,
        run_graph_columns: int | None = None,
        scatter_style: str | None = None,
        trajectory_display: str | None = None,
        trajectory_band_width: int | None = None,
        show_identity_recovery_trajectory: bool | None = None,
    ) -> GuiPreferences:
        """Return a copy with any of the Run card's display choices replaced.

        The `Api.set_run_*`/`set_scatter_style`/`set_trajectory_display`/
        `set_show_identity_recovery_trajectory` bridge methods' own
        update: each argument left `None` keeps the current value.
        """
        return replace(
            self,
            run_graphs=self.run_graphs if run_graphs is None else run_graphs,
            run_graph_columns=(
                self.run_graph_columns
                if run_graph_columns is None
                else run_graph_columns
            ),
            scatter_style=(
                self.scatter_style if scatter_style is None else scatter_style
            ),
            trajectory_display=(
                self.trajectory_display
                if trajectory_display is None
                else trajectory_display
            ),
            trajectory_band_width=(
                self.trajectory_band_width
                if trajectory_band_width is None
                else trajectory_band_width
            ),
            show_identity_recovery_trajectory=(
                self.show_identity_recovery_trajectory
                if show_identity_recovery_trajectory is None
                else show_identity_recovery_trajectory
            ),
        )

    def with_shown_statistics(self, keys: tuple[str, ...] | None) -> GuiPreferences:
        """Return a copy with the shown statistics replaced (`None`: defaults)."""
        return replace(self, shown_statistics=keys)

    def with_pairwise_max_demes(self, max_demes: int) -> GuiPreferences:
        """Return a copy with the `pairwise.json` deme-count limit replaced."""
        return replace(self, pairwise_max_demes=max_demes)

    def with_reserved_cores(self, reserved_cores: int) -> GuiPreferences:
        """Return a copy with the background worker reserve replaced."""
        if (
            isinstance(reserved_cores, bool)
            or not isinstance(reserved_cores, int)
            or reserved_cores < 0
        ):
            raise ValueError("reserved_cores must be a non-negative integer")
        return replace(self, reserved_cores=reserved_cores, reserved_cores_percent=None)

    def with_background_work_settings(
        self,
        *,
        run_priority: str,
        reserve_mode: str,
        reserve_value: int,
        memory_reserve_mode: str = "auto",
        memory_reserve_value: int = 0,
    ) -> GuiPreferences:
        """Return a copy with validated background-work settings replaced."""
        if run_priority not in ("normal", "lower", "lowest"):
            raise ValueError("run_priority must be normal, lower, or lowest")
        if reserve_mode not in ("cores", "percent"):
            raise ValueError("reserve_mode must be cores or percent")
        if isinstance(reserve_value, bool) or not isinstance(reserve_value, int):
            raise ValueError("reserve_value must be an integer")
        if reserve_value < 0 or (
            reserve_mode == "percent" and reserve_value > MAX_RESERVED_PERCENT
        ):
            raise ValueError(
                "reserve_value must be non-negative and a percentage cannot "
                f"exceed {MAX_RESERVED_PERCENT}"
            )
        if memory_reserve_mode not in ("auto", "gib", "percent"):
            raise ValueError("memory_reserve_mode must be auto, gib, or percent")
        if (
            isinstance(memory_reserve_value, bool)
            or not isinstance(memory_reserve_value, int)
            or memory_reserve_value < 0
        ):
            raise ValueError("memory_reserve_value must be a non-negative integer")
        if memory_reserve_mode == "auto" and memory_reserve_value != 0:
            raise ValueError("memory_reserve_value must be zero in auto mode")
        if (
            memory_reserve_mode == "percent"
            and memory_reserve_value > MAX_RESERVED_PERCENT
        ):
            raise ValueError(
                f"memory_reserve_value cannot exceed {MAX_RESERVED_PERCENT} percent"
            )
        return replace(
            self,
            run_priority=cast("JobPriority", run_priority),
            reserved_cores=reserve_value if reserve_mode == "cores" else 0,
            reserved_cores_percent=(
                reserve_value if reserve_mode == "percent" else None
            ),
            memory_reserve_mode=cast("MemoryReserveMode", memory_reserve_mode),
            memory_reserve_value=memory_reserve_value,
        )

    def with_default_ploidy(self, default_ploidy: str) -> GuiPreferences:
        """Return a copy with `default_ploidy` replaced.

        The `Api.set_default_ploidy` bridge method's own update.

        Args:
            default_ploidy: `""` or `"1"`-`"4"` -- see this dataclass's
                own docstring.
        """
        return replace(self, default_ploidy=default_ploidy)


def _reset(values: Mapping[str, Any]) -> dict[str, Any]:
    """Return `values` with each saved derived field replaced by `auto`."""
    return {
        key: "auto" if key in _DERIVED_FIELDS else value
        for key, value in values.items()
    }


def _with_derived_fields_reset(data: Mapping[str, Any]) -> dict[str, Any]:
    """Return a version 1 document with the now-derived fields set to auto.

    Args:
        data: The parsed version 1 preferences document.

    Returns:
        A copy with `max_generations` set to
        `auto` wherever they were saved: the `form`, `default_run_settings`
        and every named `presets` entry.
        Sections of the wrong shape are left for `from_dict`'s own
        validation to reject.
    """
    cleaned = dict(data)
    for section in ("form", "default_run_settings"):
        values = cleaned.get(section)
        if isinstance(values, Mapping):
            cleaned[section] = _reset(values)
    presets = cleaned.get("presets")
    if isinstance(presets, Mapping):
        cleaned["presets"] = {
            name: _reset(values) if isinstance(values, Mapping) else values
            for name, values in presets.items()
        }
    return cleaned


def load_preferences(path: Path) -> tuple[GuiPreferences, str | None]:
    """Load `path`, quarantining and defaulting on any unreadable content.

    Args:
        path: Usually `preferences_file_path()`'s own return value.

    Returns:
        A `(preferences, warning)` pair. `warning` is `None` on a clean
        load (including a `path` that simply does not exist yet — a
        normal first launch, not a warning-worthy event); otherwise a
        human-readable message naming the quarantined file, meant to
        reach the user via `Api.get_startup_warnings`, not just a log
        line (`fim.gui.app`'s own comment on why `Api.__init__` has no
        inline-error surface to return one through instead).
    """
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return GuiPreferences(), None
    try:
        return GuiPreferences.from_dict(json.loads(text)), None
    except (json.JSONDecodeError, ValueError) as error:
        quarantined = _quarantine(path)
        warning = (
            f"could not read saved preferences ({error}); starting from "
            f"defaults. The unreadable file was kept at: {quarantined}"
        )
        logger.warning("preferences: %s", warning)
        return GuiPreferences(), warning


_preferences_file_override: Path | None = None


def set_preferences_file_override(path: Path | None) -> None:
    """Override `preferences_file_path()`'s own resolution, or clear a previous one.

    `20260918-claude-sonnet-5-configurable-storage-root-design.md`
    (`selby/restricted`) — the same "one thing, decided once" shape
    `fim.paths.set_results_directory_override` already establishes one
    module over, kept here rather than in `fim.paths` itself since
    `preferences_file_path`'s own resolution has never derived from
    `fim.paths.project_root` (this module's own top docstring) and this
    document's own design deliberately keeps it that way — a plain
    `fim.cli` invocation calls this only via a deferred import, exactly
    the way `fim.launcher` already defers importing `fim.gui.app` for
    the identical "never pay for it unless actually used" reason.

    Args:
        path: The exact file to use in place of `preferences_file_
            path()`'s own computation, or `None` to remove the override.
    """
    global _preferences_file_override  # noqa: PLW0603
    _preferences_file_override = path


def preferences_file_override() -> Path | None:
    """The current `preferences_file_path()` override, if any."""
    return _preferences_file_override


def preferences_file_path(
    *,
    platform: str = sys.platform,
    environ: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> Path:
    """Return the platform-appropriate `preferences.json` path.

    Checks `set_preferences_file_override`'s own current value first,
    then the `FIM_PREFERENCES_FILE` entry of `environ`, before any of
    the platform-specific cases below — `20260918-claude-sonnet-5-
    configurable-storage-root-design.md` (`selby/restricted`).

    Args:
        platform: Defaults to `sys.platform`; overridable so a test can
            exercise all three branches on any one host, exactly like
            `fim.paths.default_output_directory`'s injectable `clock`.
        environ: Defaults to `os.environ`; overridable for the same
            reason (`XDG_CONFIG_HOME`, below).
        home: Defaults to `Path.home()`; overridable so a test never
            touches a real home directory.

    Returns:
        The current override/`FIM_PREFERENCES_FILE`, if either is set;
        otherwise `~/Library/Application Support/fim/preferences.json`
        on macOS, `%APPDATA%\\fim\\preferences.json` on Windows (falling
        back to `home / "AppData" / "Roaming"` if `APPDATA` is unset —
        the same defensive fallback `os.environ.get` already needs,
        since a packaged Windows build's own launch environment is not
        guaranteed to set every variable a normal interactive shell
        would), and `$XDG_CONFIG_HOME/fim/preferences.json` (or
        `~/.config/fim/preferences.json` if that variable is unset) on
        Linux and everywhere else. Mirrors `fim.paths.project_root`'s
        own three-case OS split rather than introducing a second,
        differently structured convention for "where does per-platform
        state live" (this module's own top docstring).
    """
    resolved_environ = os.environ if environ is None else environ
    resolved_home = Path.home() if home is None else home
    if _preferences_file_override is not None:
        return _preferences_file_override
    env_value = resolved_environ.get("FIM_PREFERENCES_FILE")
    if env_value:
        return Path(env_value)
    if platform == "darwin":
        base = resolved_home / "Library" / "Application Support"
    elif platform == "win32":
        appdata = resolved_environ.get("APPDATA")
        base = Path(appdata) if appdata else resolved_home / "AppData" / "Roaming"
    else:
        xdg_config_home = resolved_environ.get("XDG_CONFIG_HOME")
        base = Path(xdg_config_home) if xdg_config_home else resolved_home / ".config"
    return base / "fim" / "preferences.json"


def save_preferences(path: Path, preferences: GuiPreferences) -> None:
    """Atomically write `preferences` to `path`, creating parent directories as needed.

    Same mkstemp-then-`os.replace` idiom as `fim.gui.store.
    write_progress_sidecar` — a concurrent reader always sees either the
    previous complete file or the new one, never a torn write.
    """
    payload = json.dumps(preferences.to_dict(), indent=2, sort_keys=True)
    write_text_atomically(path, payload, prefix=".preferences-")
    logger.debug("wrote preferences: %s", path)


def _quarantine(path: Path, *, clock: Clock = lambda: datetime.now(UTC)) -> Path:
    """Rename an unreadable preferences file aside, timestamped; return the new path.

    Never overwrites an existing quarantined file: a two-part name
    (`.invalid-<timestamp>`) plus microsecond precision makes a
    same-second collision as unlikely in practice as `fim.paths.
    default_output_directory`'s own microsecond-stamped run
    directories, and this path is reached only once per corrupt file
    per process anyway.
    """
    stamp = clock().strftime("%Y%m%dT%H%M%S.%f")
    quarantined = path.with_name(f"{path.stem}.invalid-{stamp}{path.suffix}")
    path.replace(quarantined)
    return quarantined
