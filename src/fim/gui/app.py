"""Desktop application entry point and Python bridge for the pywebview UI.

`main` starts the application event loop. `create_window` constructs the
window and its `Api` bridge separately for headless tests and other callers.
The web interface calls the same simulation, analysis, and persistence
modules used by the command-line interface.
"""

from __future__ import annotations

import argparse
import atexit
import base64
import binascii
import contextlib
import faulthandler
import functools
import json
import logging
import math
import multiprocessing
import os
import queue
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from collections.abc import Callable, Hashable, Iterable, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from math import isfinite
from pathlib import Path
from socketserver import ThreadingMixIn
from types import FrameType
from typing import Any, Final, NamedTuple, Protocol, TextIO, cast

import numpy as np
import webview
import yaml
from webview.menu import Menu, MenuAction, MenuSeparator

from fim import __version__ as fim_version
from fim import (
    crash_reports,
    diagnostics,
    group_lifecycle,
    logging_setup,
    paths,
    support_bundle,
    update,
)
from fim import dev_commit as fim_dev_commit
from fim.cli import load_config
from fim.config.defaults import DEFAULT_SWEEP_MAX_ATTEMPTS
from fim.config.expert import describe_expert_settings
from fim.config.limits import (
    MAXIMUM_RECURSION_DEMES,
    MINIMUM_EQUILIBRIUM_DEMES,
    MINIMUM_EQUILIBRIUM_N,
)
from fim.config.numerics import MINIMUM_REPLICATE_COUNT
from fim.convergence.defaults import (
    describe_derived_convergence,
    island_migration_matrix,
)
from fim.engine import (
    FinalReport,
    RunResult,
    deterministic_run_id,
    history_free_statistic_values,
    pair_statistic_values,
    pooled_convergence_histories_from_pairs,
    report_for_state,
    reports_summary,
)
from fim.engine import backends as engine_backends
from fim.examples import seed
from fim.examples.artifacts import materialize_outputs
from fim.gui import (
    batch_runner,
    jobs,
    object_bridge,
    presets,
    recent_runs,
    runner,
    sweep_bridge,
)
from fim.gui.animation import (
    AnimationFrame,
    pre_render_batch_frames,
    pre_render_frames,
)
from fim.gui.config_form import (
    DEFAULT_RUN_SETTING_FIELD_NAMES,
    PLOIDY_NAMES,
    field_for_error,
    form_values_to_payload,
    m_from_params,
    mu_from_params,
    params_to_form_values,
    payload_to_yaml_text,
    run_setting_differences,
    run_setting_error,
    starter_form_values,
    tab_for_error,
    validate_run_settings,
)
from fim.gui.job_results import GuiRunResult
from fim.gui.literature_visuals import (
    literature_visual_payload,
    pooled_literature_visual_payload,
)
from fim.gui.preferences import (
    DEFAULT_RUN_GRAPHS,
    MAX_RUN_GRAPH_COLUMNS,
    RUN_GRAPH_KEYS,
    SCATTER_STYLES,
    TRAJECTORY_BAND_WIDTHS,
    TRAJECTORY_DISPLAYS,
    GuiPreferences,
    load_preferences,
    preferences_file_path,
    save_preferences,
    set_preferences_file_override,
)
from fim.gui.publisher import Publisher
from fim.gui.store import read_live_state, read_progress_sidecar
from fim.gui.trajectory_history import sampled_statistic_history
from fim.model.initial import generate_initial_state
from fim.model.params import ALLOWED_PLOIDIES, SimulationParams
from fim.model.state import ModelState
from fim.model.topology import MINIMUM_DEMES
from fim.persistence import groups
from fim.persistence.binary_store import TRAJECTORY_LOG_FILENAME
from fim.persistence.history import decimated_generations
from fim.persistence.manifest import (
    BatchManifest,
    RunManifest,
    read_batch_manifest,
    read_manifest,
)
from fim.persistence.pairwise import pair_value, read_pairwise
from fim.persistence.run_lifecycle import LifecycleError
from fim.persistence.run_metadata import replace_run_metadata, run_metadata_path
from fim.persistence.run_objects import RunObject, read_run_object
from fim.persistence.saved_run import replicate_output_directory
from fim.reanalyze import (
    read_persisted_convergence_history,
    reanalyze_trajectory,
    replicate_convergence_history,
)
from fim.reproducibility import compare_runs
from fim.run_adoption import adopt_checkpoint
from fim.statistics import (
    effective_allele_count,
    equilibrium_d,
    equilibrium_g_st,
    equilibrium_shannon_differentiation,
    identity_matrix_from_frequencies,
    identity_recovery_equilibrium,
    identity_recovery_rate,
    identity_recursion,
    matrix_identity_trajectory,
)
from fim.statistics.catalog import (
    CATALOG,
    catalog_payload,
    default_shown_keys,
    expensive_statistics_requested,
    pair_keys,
    report_keys,
)
from fim.statistics.catalog import (
    spec as catalog_spec,
)
from fim.statistics.genetic_distance import nei_distance_from_identity
from fim.statistics.interval import confidence_interval
from fim.statistics.theory import equilibrium_numeric_predictions, theory_at
from fim.sweep import SWEEPABLE_KEYS, SweepPlan, SweepSpec, enumerate_points
from fim.sweep_cost import EngineProbe, ThroughputCache, describe_cost, probed_cost
from fim.sweep_run import (
    LocalPointRunner,
    SweepEvent,
    attach_sweep_to_study,
    create_sweep_study,
    pending_sweep_point_count,
    resolve_concurrency,
    run_sweep,
    sweep_point_statuses,
    sweep_spec_of,
    write_reproducibility_note,
)
from fim.sweep_status import describe_remaining, read_sweep_status
from fim.sweep_table import ALL_STATISTICS, ResultTable
from fim.viz.scatter import (
    FloatArray,
    deme_pair_panel,
    frequency_points,
    panels_from_points,
    pooled_frequency_points_and_source_lengths,
    pooled_scatter_panels,
    scatter_panels,
)

logger = logging.getLogger(__name__)

_YAML_FILE_TYPES = ("YAML files (*.yaml;*.yml)", "All files (*.*)")

_MACOS_APPLICATION_NAME = "FIM"


def _version_display() -> str:
    """Return `fim_version`, with a running dev checkout's commit appended.

    `fim.dev_commit()` is only ever non-`None` for a source-tree `git`
    checkout (`fim.__init__._dev_commit_suffix`'s own docstring) -- an
    installed release or a PyInstaller bundle always gets back
    `fim_version` unchanged here. Exists so several `fim-gui` windows
    launched from source at different commits (comparing in-progress
    `dev` branch work side by side) can be told apart -- in the window
    title, the About dialog, and `fim-gui --version` -- without this
    disambiguation text ever reaching `fim.update.compare_versions`,
    which requires a strict three-part `MAJOR.MINOR.PATCH` string and
    would raise on the appended commit label.
    """
    commit = fim_dev_commit()
    if commit is None:
        return fim_version
    return f"{fim_version} ({commit})"


# The macOS menu bar's own bold, leftmost app-name item (`_set_macos_
# application_name`) and the window's own title bar text (`create_
# window`) are two different, unrelated pieces of UI text -- deliberately
# not the same string. The menu bar name stays short (matching a real
# macOS app's own convention: "Safari," "Mail," never a parenthetical),
# while the window title spells the project out for a user who has never
# seen the abbreviation before. A dev checkout's short commit
# (`fim_dev_commit()`) is appended so several windows opened from
# source at different commits are distinguishable at a glance -- in the
# OS window list/Cmd+Tab, not just inside Help > About -- without
# changing an installed release build's title at all (`fim_dev_commit()`
# is `None` there). Computed once here, at this module's own import --
# the one process (the actual GUI) that ever needs it -- rather than
# inside `fim.__init__` at every `import fim`, which a CLI command, a
# GUI job worker, and this project's own test suite never do.
_WINDOW_TITLE = (
    f"Finite Island Model (fim) — {_dev_commit}"
    if (_dev_commit := fim_dev_commit())
    else "Finite Island Model (fim)"
)

# The existing `pyproject.toml` `[project.urls] Documentation` value,
# reused rather than invented (doc/fim-gui-design.md §11) -- the Help
# menu's own "Documentation on GitHub" item, and `get_about_info`'s own
# repository link, both point here.
_REPOSITORY_URL = "https://github.com/selby-botany/jost-finite-island-model"
_DOCUMENTATION_URL = f"{_REPOSITORY_URL}#readme"

# How long ordinary shutdown may take before the deadman forces exit
# (`_start_shutdown_deadman`). Generous on purpose: closing a GUI has no
# real work left to do, so honest shutdown is effectively instantaneous
# and anything approaching this bound is already a hang. The margin
# exists only so an unusually loaded machine -- a batch run's worker
# processes still winding down, a slow filesystem flushing a trajectory
# -- can never be mistaken for one.
_SHUTDOWN_DEADMAN_SECONDS: Final[float] = 20.0

# Distinct from every ordinary exit status this application produces (0
# success, 2 usage/configuration error) so a forced exit is
# recognizable as such in a log, a shell's `$?`, or a bug report,
# rather than being confused with a clean close.
_SHUTDOWN_DEADMAN_EXIT_CODE: Final[int] = 3

# How long closing waits, in total, for running work to stop: a saved run
# to checkpoint and pause, a plain run or batch to observe its cancel, a
# sweep to wind down. Well inside `_SHUTDOWN_DEADMAN_SECONDS`, which is
# armed first; `test_shutdown_deadman.py` pins that relationship.
_STOP_ON_CLOSE_SECONDS: Final[float] = 10.0

# Safe mode (`--safe-mode`, this variable set to `1`, or Shift held at
# start): default settings, kept in a temporary preferences file, so a
# saved setting that stops the app from starting can be stepped around.
SAFE_MODE_ENVIRONMENT_VARIABLE: Final = "FIM_SAFE_MODE"
SAFE_MODE_WARNING: Final = (
    "Safe mode: fim started with default settings and is not using your "
    "saved ones. Changes you make in Settings last only until fim closes. "
    "To leave safe mode, close fim and start it again normally."
)
# What governs logging ahead of Settings' "Diagnostic logging" field, in
# the order `main` applies them; while one is set the field is read-only.
_LOGGING_ENVIRONMENT_VARIABLES: Final = (
    "FIM_LOGGING_CONFIG",
    "FIM_LOG_LEVEL",
    "FIM_LOG_OPTIONS",
)
# The level `main` configures when nothing names one.
_DEFAULT_LOG_LEVEL: Final = "warning"
# The Shift key, as Windows `GetAsyncKeyState` and macOS
# `NSEvent.modifierFlags` name it.
_WINDOWS_SHIFT_KEY: Final = 0x10
_WINDOWS_KEY_DOWN: Final = 0x8000
_MACOS_SHIFT_MODIFIER: Final = 1 << 17


def _derived_convergence_note(params: SimulationParams) -> str:
    """Return the run-length note for a valid form, or `""` when none applies.

    Args:
        params: The validated configuration.

    Returns:
        The shared derived-settings sentence when the window or cap was
        derived; the empty string when both were explicit.
    """
    if not params.auto_derived:
        return ""
    return describe_derived_convergence(
        burn_in=params.convergence_burn_in or None,
        max_generations=params.max_generations,
        relaxation_time=params.relaxation_time,
        derived=params.auto_derived,
    )


def _derived_convergence_note_from_manifest(
    manifest: RunManifest, params: SimulationParams
) -> str:
    """The reopened-run counterpart to `_derived_convergence_note`, above.

    `params` reconstructed from a manifest (`RunManifest.params()`) never
    has a real `auto_derived`/`relaxation_time` of its own -- both are
    deliberately excluded from `SimulationParams.to_dict()` (the source
    `parameters` comes from), since reconstructing an equal
    `SimulationParams` from concrete integers is that method's own
    documented contract, and those two fields deliberately take no part
    in equality. `manifest.auto_derived`/`manifest.relaxation_time`
    (persisted at manifest-construction time precisely so this is
    recoverable at all -- `RunManifest`'s own docstring on those fields)
    stand in for them here; `params.convergence_burn_in`/`max_generations`
    are still read from `params` itself, identically either way, since
    `to_dict()` always carries the real resolved numbers regardless of
    where they came from.
    """
    if not manifest.auto_derived:
        return ""
    return describe_derived_convergence(
        burn_in=params.convergence_burn_in or None,
        max_generations=params.max_generations,
        relaxation_time=manifest.relaxation_time,
        derived=frozenset(manifest.auto_derived),
    )


# The bridge calls now executing, by thread id: method name and start time.
# Kept so a bridge call that outlasts shutdown can be named in the log
# (`await_bridge_threads`), not just counted. Names only, never arguments,
# for the reason `_log_bridge_call`'s docstring gives.
_IN_FLIGHT_CALLS: dict[int, tuple[str, float]] = {}
_IN_FLIGHT_LOCK = threading.Lock()


class _CloseGate:
    """Whether the window is committed to closing, and what the page has told us.

    One gate per window (`create_window` gives its `Api` a fresh one), read
    from the UI thread (the `events.closing` subscriber), from bridge
    threads (`_log_bridge_call`), and from helper threads, so it holds
    plain flags that are only ever flipped one way per window:

    - `closing`: the close has been decided, by the user's answer, because
      nothing needed confirming, or because code called `window.destroy()`
      directly. From then on the page's bridge calls are declined.
    - `unsaved_edits`: the Configure form differs from what was last loaded
      or saved, as the page last reported (`Api.report_unsaved_edits`).
    - `dirty_documents`: the page's current per-document labels for drafts
      that would be lost on close.
    """

    def __init__(self) -> None:
        self.closing = False
        self.unsaved_edits = False
        self.dirty_documents: list[dict[str, str]] = []


def _log_bridge_call[ApiMethod: Callable[..., Any]](method: ApiMethod) -> ApiMethod:
    """Log every `Api` bridge call at DEBUG, by method name only.

    `doc/fim-logging-design.md` §10's own `fim.gui.*` row: applied to
    every public `Api` method below, one line per call, naming only
    the method — never its arguments. A real call can carry a full
    configuration form (`start_run`) or a filesystem path a user
    typed (`open_run`), neither of which belongs in a log file by
    default; unlike `fim.cli.main`'s own "parsed arguments" DEBUG line
    (reachable only from a terminal invocation on this same machine), a
    bridge call originates from JS running inside the app's own
    embedded browser, one step further removed from a trusted
    terminal.

    The wrapper does three more things, all by method name alone. It
    declines the call (returns `None`) once the window is committed to
    closing (`_CloseGate`), so a late call from the page cannot start one
    more thread for `await_bridge_threads` to wait on. It records the call
    in `_IN_FLIGHT_CALLS` while it runs, so a wait that gives up can name
    what it was waiting for. And it logs how long the call took at DEBUG.
    """

    @functools.wraps(method)
    def wrapper(self: Api, *args: Any, **kwargs: Any) -> Any:
        # Once the window is committed to closing, a call from the page
        # (a timer, a late click) would only start one more non-daemon
        # bridge thread for `await_bridge_threads` to wait on. Declining
        # it here, at the one choke point every public method shares,
        # lets the wait drain to zero and stay there. `None`, not an
        # exception: pywebview logs every exception from a bridge call at
        # error level, so a close would otherwise fill the log.
        if self._close_gate.closing:
            logger.debug("bridge: %s declined, window is closing", method.__name__)
            return None
        logger.debug("bridge: %s", method.__name__)
        started = time.monotonic()
        thread_id = threading.get_ident()
        with _IN_FLIGHT_LOCK:
            _IN_FLIGHT_CALLS[thread_id] = (method.__name__, started)
        try:
            return method(self, *args, **kwargs)
        finally:
            with _IN_FLIGHT_LOCK:
                _IN_FLIGHT_CALLS.pop(thread_id, None)
            logger.debug(
                "bridge: %s took %.3fs", method.__name__, time.monotonic() - started
            )

    return cast(ApiMethod, wrapper)


class _EvaluatesJs(Protocol):
    """Structural stand-in for the one `webview.Window` capability this
    module's background-thread targets actually use — pushing a script
    to the page via `evaluate_js`. Every real caller still passes a
    real `webview.Window` (which satisfies this structurally, with no
    inheritance needed); this exists so `test/gui/test_app_api.py` can
    exercise `_push_batch_progress`'s own real file-reading logic
    against a lightweight fake instead, with no `gui` marker and no
    real window required for logic that never otherwise touches
    pywebview.
    """

    def evaluate_js(self, script: str) -> Any: ...


# How often `_drain_batch_messages` re-polls every in-flight replicate's
# own `.progress` sidecar between checking `message_queue` for the
# batch's terminal outcome (`doc/fim-gui-design.md` §7.2). Coarser than `fim.gui.
# runner.PROGRESS_THROTTLE_INTERVAL_SECONDS` (a scalar run's own,
# in-process push interval) on purpose: each tick here re-reads a whole
# `trajectory.tlog` per currently-reporting replicate
# (`read_live_state`'s own docstring), a real, if usually small, cost
# that grows with both replicate count and how far each has run.
_BATCH_POLL_INTERVAL_SECONDS: Final = 0.5

# The differentiation/statistics set shown by the Results view and
# Compare summary. `H_ST` joined the engine after the first GUI milestone
# and is now shown with the other bounded statistics; `A_CGD`/`Delta`/
# `MI` (the literature-derived supplemental measurements) joined here
# too once `track_expensive_statistics` started tracking them
# per-generation like `E_ST`/`K_ST` (`fim.engine._EXPENSIVE_OPT_IN_
# STATISTICS`) — they retired the separate "Supplemental statistics"
# panel/payload (`_literature_statistic_summary`, removed) that used to
# show them final-report-only, since they now flow through the exact
# same live/trajectory pipeline as every other watched-or-tracked
# statistic.
_RESULT_STATISTIC_NAMES: Final = report_keys()

# Distinguishes a user-saved preset's own id (`Api.save_current_as_
# preset`) from a built-in worked-example's bare slug (`fim.gui.
# presets.Preset.preset_id`) in `list_presets`'s combined result, so the
# two id spaces can never collide even if a user happens to choose a
# name matching a built-in slug.
_USER_PRESET_ID_PREFIX: Final = "user:"

# `format_statistic`'s own bare-call default — `cli._format_optional`'s
# `.6g`, preserved unchanged so `test_format_statistic_matches_the_cli_
# own_format_optional` keeps proving genuine CLI/GUI parity at this one
# value. Real GUI display never reaches this default: every call site
# below (`Api.reanalyze_trajectory`, `_drain_run_messages`, `_batch_
# done_payload`) always passes `digits` explicitly, threaded from `Api.
# _significant_digits` — this constant only matters to a bare, direct
# call, the way the parity test above makes one.
_FORMAT_STATISTIC_DEFAULT_DIGITS: Final = 6

# The GUI's own, separately configurable display precision (View menu's
# "Significant digits" submenu, `Api.set_significant_digits`) — purely
# cosmetic ("no record"): every persisted artifact (`fim.persistence.
# report.write_report`, `fim.persistence.manifest.write_manifest`) is
# written with full float precision regardless of this value, and
# nothing here ever touches what lands on disk. Starts lower than
# `_FORMAT_STATISTIC_DEFAULT_DIGITS` on purpose — three significant
# digits is plenty to read a scatter or a results table at a glance,
# where `.6g`'s extra digits mostly added noise.
_DEFAULT_DISPLAY_SIGNIFICANT_DIGITS: Final = 3
_MIN_SIGNIFICANT_DIGITS: Final = 1
_MAX_SIGNIFICANT_DIGITS: Final = 17


def format_statistic(
    value: float | None, digits: int = _FORMAT_STATISTIC_DEFAULT_DIGITS
) -> str:
    """Format one `FinalReport` statistic for the completed run view
    (`doc/fim-gui-design.md` §5.2).

    A direct parallel to `cli._format_optional` — not a shared import,
    per this package's established front-end-boundary convention
    (`runner.run_artifact_targets`'s own docstring) — kept here rather
    than in `webui/screens/results.js` so the six statistics reach the
    page as ready-to-show strings: one formatting rule in Python beats
    the same rule reimplemented a second time in JavaScript, with the
    two silently drifting apart later. `digits` is always passed
    explicitly by a real caller (`Api._significant_digits`, the View
    menu's own "Significant digits" submenu) — see `_FORMAT_STATISTIC_
    DEFAULT_DIGITS`'s own comment for why the default here stays at
    six regardless of that configurable value's own default.
    """
    return "undefined" if value is None else f"{value:.{digits}g}"


INFINITE_DISTANCE_TEXT: Final = "∞"
"""How an infinite Nei distance (no allele shared) reaches the page.

Saved results store it as `null`, the only option in strict JSON; on
screen it must not read like a missing value, which `format_statistic`
spells "undefined"."""


def format_report_statistic(
    values: Mapping[str, object], name: str, digits: int
) -> str:
    """Format one named statistic from a report-shaped mapping for display.

    Unlike a bare `format_statistic(values.get(name))`, this keeps two
    different absences apart: a key the mapping lacks (a statistic added
    after the result was saved) is "undefined", while a Nei distance that
    is present but `None` is infinite and shows as `INFINITE_DISTANCE_TEXT`.

    Args:
        values: A report, or any mapping keyed by catalog key.
        name: A catalog key.
        digits: Significant digits.

    Returns:
        The display string.
    """
    if name not in values:
        return format_statistic(None, digits)
    value = values[name]
    if value is None:
        entry = catalog_spec(name)
        if entry.nei is not None and entry.nei[0] == "distance":
            return INFINITE_DISTANCE_TEXT
        return format_statistic(None, digits)
    return format_statistic(cast("float", value), digits)


def _pair_statistics_payload(
    state: ModelState, first_deme: int, second_deme: int, digits: int
) -> dict[str, Any]:
    """Return the pair-scope Nei statistics for two demes, ready to show.

    Args:
        state: The population state.
        first_deme: 1-based deme number (the scatter's x axis).
        second_deme: 1-based deme number (the y axis); may equal
            `first_deme`.

    Returns:
        `{"pair": [first, second], "values": {key: text}}`.
    """
    values = pair_statistic_values(state, first_deme - 1, second_deme - 1)
    return {
        "pair": [first_deme, second_deme],
        "values": {
            name: format_report_statistic(values, name, digits) for name in values
        },
    }


def _frame_statistics(frame: AnimationFrame, digits: int) -> dict[str, str] | None:
    """Format a frame's history-free global statistics, or `None` without a state."""
    if frame.state is None:
        return None
    values = history_free_statistic_values(frame.state)
    return {name: format_report_statistic(values, name, digits) for name in values}


def _replicate_pair_values(
    replicate_directory: Path, first: int, second: int
) -> dict[str, float | None]:
    """One replicate's pair statistics for zero-based demes `first`, `second`.

    From its `pairwise.json` when that holds the matrices (each distance is
    `-ln` of its identity); otherwise recomputed from the replicate's
    final state.
    """
    pairwise_path = replicate_directory / "pairwise.json"
    payload = read_pairwise(pairwise_path) if pairwise_path.exists() else None
    if payload is not None and payload.get("mode") == "full":
        values: dict[str, float | None] = {}
        # `pairwise.json` stores the Nei identities (each distance key is
        # its identity key with `NEI_I_` read as `NEI_D_`) and F_ST_PAIR.
        for key in pair_keys():
            if not key.startswith("NEI_I_"):
                continue
            identity_value = pair_value(payload, key, first, second)
            if identity_value is None:
                break
            distance = nei_distance_from_identity(identity_value)
            values[key] = identity_value
            values[key.replace("NEI_I_", "NEI_D_", 1)] = (
                None if math.isinf(distance) else distance
            )
        else:
            values["F_ST_PAIR"] = pair_value(payload, "F_ST_PAIR", first, second)
            return values
    state = reanalyze_trajectory(replicate_directory / TRAJECTORY_LOG_FILENAME).state
    return pair_statistic_values(state, first, second)


def _default_pair_statistics(state: ModelState, digits: int) -> dict[str, Any] | None:
    """Pair statistics for demes 1 and 2, the scatter's default pair.

    `None` for a single-deme state, which has no pair.
    """
    if state.deme_count < MINIMUM_DEMES:
        return None
    return _pair_statistics_payload(state, 1, 2, digits)


def _interval_payload(interval: Mapping[str, Any], digits: int) -> dict[str, Any]:
    """Reshape one `ConfidenceInterval` into `buildCiMeter`'s own input.

    The single source of the `{mean, low, high, sampleCount}` shape every
    batch-statistics payload this module sends the page uses — the live
    batch progress push, the batch "done" payload, and the Home screen's
    own per-row summary all route through here rather than each repeating
    the same four `format_statistic` calls (which is how they were
    written before the sample-standard-deviation field existed, and what
    made adding it a four-place edit).

    `halfWidth` and `sampleStd` are present **only** for an interval that
    has an honest symmetric summary, and absent together otherwise
    (sample-standard-deviation tooltip design `20260912-claude-sonnet-5-
    sample-std-dev-tooltip-design.md`, `selby/restricted`, approaches A1
    and B1). `sample_std` is `None` exactly when the interval came from
    `fim.engine.summary._bootstrap_interval`, whose own docstring says its
    `half_width` is "a symmetrized summary kept only for display
    consistency" and not the authoritative interval shape — so stating
    *either* number for such an interval would state something its own
    constructor disclaims. One decision, made once here, rather than the
    page re-deriving "is this interval symmetric" from the numbers.

    A `summary.json` written before `sample_std` existed has no such key
    at all, which `.get` reads as `None` — so reopening an older batch
    renders the same shorter tooltip, with no migration and no invented
    number.

    Args:
        interval: A `ConfidenceInterval`, or the equivalent mapping read
            back from a persisted `summary.json`.
        digits: `Api._significant_digits`, formatting every number here
            exactly like every other statistic this bridge sends.

    Returns:
        The page-facing dict, `halfWidth`/`sampleStd` included only when
        `interval` carries a real `sample_std`.
    """
    payload: dict[str, Any] = {
        "mean": format_statistic(interval["mean"], digits),
        "low": format_statistic(interval["low"], digits),
        "high": format_statistic(interval["high"], digits),
        "sampleCount": interval["sample_count"],
    }
    sample_std = interval.get("sample_std")
    if sample_std is not None:
        payload["halfWidth"] = format_statistic(interval["half_width"], digits)
        payload["sampleStd"] = format_statistic(sample_std, digits)
    return payload


# `H_S` above this value is the regime where `G_ST`'s own ratio-of-
# heterozygosities construction can badly under-report real
# differentiation between demes that in fact share no alleles at all
# (design doc `20260907-claude-sonnet-5-botanist-gui-redesign.md` §7.7,
# `effective_allele_count`'s own docstring has the full citation) — the
# threshold at which `_effective_allele_summary`'s own `gStCaution` flag
# starts firing. A plain, disclosed choice, not a measured one: nothing
# about the underlying mathematics singles out one exact cutover point,
# so this exists to bound the note to a real, materially-affected regime
# rather than showing on every run regardless of how small the effect is.
_EFFECTIVE_ALLELE_CAUTION_THRESHOLD: Final = 0.7

# The Compare workspace's own minimum selection (design doc §8: "pick
# two or more previously completed runs") -- a single run has nothing
# to overlay against, so `compare_runs` rejects it outright rather than
# rendering a one-run "comparison" with an empty legend.
_COMPARE_MINIMUM_RUNS: Final = 2


def _effective_allele_summary(
    report: Mapping[str, Any], digits: int
) -> dict[str, str | bool]:
    """Return $H_S$ / $H_T$'s own effective-allele-count readout, plus a caution flag.

    Design doc `20260907-claude-sonnet-5-botanist-gui-redesign.md` §7.7:
    the "effective number of alleles" transform
    (`fim.statistics.effective_allele_count`) is the corrected reading
    Jost's own foundational papers argue for over a raw heterozygosity —
    shown here beside $H_S$ / $H_T$, not instead of them, so a reader
    already used to reading $H_S$ / $H_T$ directly loses nothing.

    Args:
        report: A finished run's own `FinalReport` (or an equivalent
            mapping — the p_0 preview's own `report_for_state` result
            shares the same shape); only $H_S$ / $H_T$ are read, both
            always defined floats (unlike $G_{ST}$, `FinalReport`'s own
            docstring has the one field that can be `None`).
        digits: The GUI's own configured display precision.

    Returns:
        `{"H_S": "<formatted effective count>", "H_T": "<formatted
        effective count>", "gStCaution": <bool>}` — `gStCaution` is
        `True` exactly when this run's own $H_S$ exceeds
        `_EFFECTIVE_ALLELE_CAUTION_THRESHOLD`.
    """
    within = effective_allele_count(cast("float", report["H_S"]))
    total = effective_allele_count(cast("float", report["H_T"]))
    return {
        "H_S": format_statistic(within, digits),
        "H_T": format_statistic(total, digits),
        "gStCaution": cast("float", report["H_S"])
        > _EFFECTIVE_ALLELE_CAUTION_THRESHOLD,
    }


# `replicate_summary`'s own Student's-t interval is symmetric around the
# sample mean and knows nothing about `H_S`/`H_T`'s own true domain
# (`effective_allele_count`'s own docstring: a real number in `[0, 1)`,
# never `1.0` exactly) -- a small, high-variance sample can genuinely
# produce a `low`/`high` edge outside that domain, the identical "wild
# band" `computeBatchTrajectoryValueDomain`'s own docstring already
# documents for `D` (a thin-sample tail reaching `low: -2.98, high:
# 3.54` for a statistic that never otherwise leaves roughly `[0, 1]`).
# `effective_allele_count` raises outright rather than accepting such a
# value — confirmed live, a real 2-replicate batch's own `H_S` interval
# reached a `high` at or past `1.0`, crashing `_drain_batch_messages`'s
# own background thread the first time this function was exercised
# against a genuine batch rather than a hand-built interval. `H_S`/`H_T`
# cannot actually lie outside `[0, 1)` regardless of what the interval's
# own symmetric formula computed, so clamping each endpoint to that
# domain before the transform reports the best still-honest reading
# available for an admittedly poorly-estimated interval, not a
# fabricated number the transform was never defined for.
_EFFECTIVE_ALLELE_UPPER_BOUND: Final = 1.0 - 1e-9


def _clamped_effective_allele_count(heterozygosity_value: float) -> float:
    """`effective_allele_count`, after clamping its own input to `[0, 1)`.

    See `_EFFECTIVE_ALLELE_UPPER_BOUND`'s own comment for why this
    clamp exists. Only `_effective_allele_interval_summary`'s own
    `low`/`high` interval edges ever need it in practice
    (`replicate_summary`'s own interval construction is symmetric and
    domain-unaware); a real report's own $H_S$ / $H_T$ — and therefore an
    interval's own `mean`, an average of such values — is already a
    valid heterozygosity by construction, so clamping it here too is
    purely defensive, never expected to change the result.
    """
    return effective_allele_count(
        min(max(heterozygosity_value, 0.0), _EFFECTIVE_ALLELE_UPPER_BOUND)
    )


def _effective_allele_interval_summary(
    raw_summary: Mapping[str, Mapping[str, Any]], digits: int
) -> dict[str, Any]:
    """Return $H_S$ / $H_T$'s effective-allele-count confidence interval, batch case.

    The batch counterpart to `_effective_allele_summary` immediately
    above (a single run's own point transform): `raw_summary` is
    `replicate_summary`'s own per-statistic cross-replicate confidence
    interval — or `{}`, this module's own established stand-in for "too
    few results to define one" (`_batch_done_payload`'s own docstring,
    `summary`). $H_S$ / $H_T$ are always either both present or both
    absent (`replicate_summary`'s own docstring: unlike $G_{ST}$, every
    replicate's $H_S$ / $H_T$ are always defined floats), so checking one
    for absence is a complete check for both.

    The transform (`_clamped_effective_allele_count`, `1 / (1 - H)`
    after clamping to `H`'s own domain — see that function's own
    docstring for why the clamp is necessary at all) is applied directly
    to each interval's own `mean`/`low`/`high`. Clamping aside, the
    transform is strictly increasing over `H`'s own domain, so it
    carries an interval's own ordering (and, for an edge that did not
    need clamping, its own exact confidence coverage) across the
    transform. `sample_count` is copied unchanged; `half_width`/
    `sample_std` are deliberately not carried across the transform at
    all — an `H`-scale plus-or-minus does not become the equivalent
    $D$-scale plus-or-minus by simple carry-over — so `_interval_payload`
    omits both here exactly like it already does for an interval that
    came from `fim.engine.summary._bootstrap_interval`.

    Args:
        raw_summary: `replicate_summary`'s own return value (or `{}`).
        digits: The GUI's own configured display precision.

    Returns:
        `{}` if `raw_summary` has no `"H_S"` (equivalently `"H_T"`);
        otherwise `{"H_S": <interval payload>, "H_T": <interval
        payload>, "gStCaution": <bool>}` — the same shape
        `_effective_allele_summary` returns for a scalar run, with each
        readout an interval rather than a single point.
    """
    within_interval = raw_summary.get("H_S")
    total_interval = raw_summary.get("H_T")
    if within_interval is None or total_interval is None:
        return {}
    return {
        "H_S": _interval_payload(
            {
                "mean": _clamped_effective_allele_count(
                    cast("float", within_interval["mean"])
                ),
                "low": _clamped_effective_allele_count(
                    cast("float", within_interval["low"])
                ),
                "high": _clamped_effective_allele_count(
                    cast("float", within_interval["high"])
                ),
                "sample_count": within_interval["sample_count"],
            },
            digits,
        ),
        "H_T": _interval_payload(
            {
                "mean": _clamped_effective_allele_count(
                    cast("float", total_interval["mean"])
                ),
                "low": _clamped_effective_allele_count(
                    cast("float", total_interval["low"])
                ),
                "high": _clamped_effective_allele_count(
                    cast("float", total_interval["high"])
                ),
                "sample_count": total_interval["sample_count"],
            },
            digits,
        ),
        "gStCaution": cast("float", within_interval["mean"])
        > _EFFECTIVE_ALLELE_CAUTION_THRESHOLD,
    }


# The three report statistics with a closed-form equilibrium prediction at
# all (`K_ST`/`H_S`/`H_T` have no `fim.statistics.equilibrium_*` function) —
# shared by `_equilibrium_reference`/`_equilibrium_reference_payload` below
# and `Api.get_equilibrium_predictions`, so a future fourth prediction added
# to one is not silently missing from the other.
_EQUILIBRIUM_STATISTIC_NAMES: Final = ("D", "G_ST", "E_ST")


def _equilibrium_reference(
    n: int, m: float, mu: float, d: int, digits: int
) -> dict[str, str]:
    """Predict $D$ / $G_{ST}$ / $E_{ST}$ at equilibrium for one scalar `(N, m, mu, d)`.

    Factored out of `Api.get_equilibrium_predictions` so the trajectory
    panel's own predicted-equilibrium overlay (`_equilibrium_reference_
    payload`, below) computes these three exactly the same way Explore
    does — one formula, not two independently maintained ones.

    Args:
        n: Population size (gene copies per deme).
        m: Migration rate.
        mu: Mutation rate.
        d: Deme count.
        digits: The GUI's own configured display precision.

    Returns:
        `{"D": ..., "G_ST": ..., "E_ST": ...}`, each `format_statistic`-
        formatted — including its own `"undefined"` convention where a
        prediction has no defined value for these inputs ($D$ when `mu`
        is exactly `0`, for instance).
    """

    def predict(function: Callable[..., float], *args: float | int) -> str:
        try:
            return format_statistic(function(*args), digits)
        except ValueError:
            return format_statistic(None, digits)

    return {
        "D": predict(equilibrium_d, m, mu, d),
        "G_ST": predict(equilibrium_g_st, n, m, mu, d),
        "E_ST": predict(equilibrium_shannon_differentiation, n, m, mu, d),
    }


def _equilibrium_prediction_payload(
    n: int, m: float, mu: float, d: int, digits: int
) -> tuple[dict[str, str | bool], dict[str, str]]:
    """Build Explore's complete analytical prediction payload.

    Args:
        n: Population size in gene copies per deme.
        m: Symmetric migration rate.
        mu: Infinite-alleles mutation rate.
        d: Number of equal demes.
        digits: GUI display precision.

    Returns:
        Formatted predictions and qualification messages. Formula-specific
        ``ValueError`` results become the existing ``"undefined"`` value.
    """
    values = equilibrium_numeric_predictions(n, m, mu, d)
    predictions: dict[str, str | bool] = {
        name: value if isinstance(value, bool) else format_statistic(value, digits)
        for name, value in values.items()
    }
    qualifications = {
        "S_S": (
            "Approximate; less reliable when d = 2"
            if d == MINIMUM_EQUILIBRIUM_DEMES
            else "Approximate equilibrium subpopulation entropy"
        )
    }
    return predictions, qualifications


FULL_PRECISION_DIGITS: Final = 17
"""Significant digits that round-trip any float exactly through text.

For values the page computes with rather than shows: the trajectory
panel's predicted equilibrium is drawn as a line and subtracted from the
observed value (`ΔDₚ`), so rounding it to the display precision first
would shift that difference by up to half a display digit."""


def _equilibrium_reference_payload(
    params: SimulationParams, digits: int
) -> dict[str, str] | None:
    """Build the trajectory panel's own predicted-equilibrium overlay payload.

    Botanist GUI design doc `20260907-claude-sonnet-5-botanist-gui-
    redesign.md` §6.2's own closing paragraph: "the trajectory panel
    also draws the predicted equilibrium as a light dashed reference
    line... visible while [the run] is still happening, not only in
    retrospect on Results."

    The design text frames this as reusing a value from a prior Explore
    visit (§5) once the current configuration has been explored there.
    This instead recomputes it directly from the run's own configuration
    every time, deliberately deviating from that literal wording:
    `equilibrium_d`/`equilibrium_g_st`/`equilibrium_shannon_
    differentiation` are pure, free functions of `(N, m, mu, d)` with no
    simulation involved (`Api.get_equilibrium_predictions`'s own
    docstring) — recomputing directly from the configuration that is
    actually running is strictly more correct than reusing a possibly-
    stale value from a past, possibly-different Explore visit (or no
    visit at all — most runs never touch Explore first), and costs
    nothing extra. See this function's own commit message for the same
    reasoning recorded against the design doc.

    Args:
        params: A validated configuration — `SimulationParams.from_
            mapping`'s own result at run-start, or a reopened run's own
            `ReanalyzedGeneration.params`.
        digits: Significant digits. The trajectory panel passes
            `FULL_PRECISION_DIGITS`: it computes with these values (the
            dashed line, `ΔDₚ`) and never shows the raw text.

    Returns:
        `None` when `N`/`m`/`mu` are not all plain scalars — a per-deme
        `N`, a migration matrix, or a per-locus `mu` has no single
        `(N, m, mu)` triple this family of functions accepts, and this
        feature does not attempt to reduce one to a representative
        scalar (matching `renderTrajectory`'s own existing scalar-run
        scope boundary, and Explore's own `_parse_equilibrium_inputs`
        scalar-only fields). Otherwise `{"D": ..., "G_ST": ...,
        "E_ST": ...}`, each `format_statistic`-formatted exactly like
        `get_equilibrium_predictions`'s own identically-named fields.
    """
    if (
        not isinstance(params.gene_copies, int)
        or not isinstance(params.m, float)
        or not isinstance(params.mu, float)
    ):
        return None
    return _equilibrium_reference(
        params.gene_copies, params.m, params.mu, params.d, digits
    )


def _convergence_reference_payload(
    params: SimulationParams, generation_count: int | None = None
) -> dict[str, Any]:
    """Build the convergence settings the trajectory panel averages with.

    The panel's trailing mean, its standard errors and its "cumulative
    mean" are meant to reproduce what the report says about the run, so
    they average over the run's evidence window: from the burn-in to the
    last generation, the span the convergence monitor judged
    (`report.window_statistics[name].window`).

    Args:
        params: A validated configuration, whose window and burn-in are
            already resolved (`SimulationParams.from_mapping` derives
            automatic ones).
        generation_count: How many generations the run recorded, for a
            finished or reopened run; `None` for a run still going, whose
            evidence window is not yet known.

    Returns:
        `{"window", "burnIn", "tolerance", "statistics"}`: `window` is the evidence
        window's length in generations when the run has finished and got
        past its burn-in, otherwise the span of the monitor's first check
        (what a live run averages over until its burn-in ends); `burnIn`
        is where averaging begins; `tolerance` is the precision; `statistics`
        lists the statistics the convergence rule watches.
    """
    # The span the monitor first judged: its first check,
    # `first_check_relaxation_times` of `tau` (at least the floor).
    window = params.expert.first_check_minimum
    if params.relaxation_time is not None:
        window = max(
            window,
            math.ceil(
                params.expert.first_check_relaxation_times * params.relaxation_time
            ),
        )
    # A finished run past its burn-in has one real evidence window.
    if generation_count is not None and generation_count > params.convergence_burn_in:
        window = generation_count - params.convergence_burn_in
    watched = params.convergence_statistic
    return {
        "window": window,
        "burnIn": params.convergence_burn_in,
        "tolerance": params.precision,
        "statistics": [watched] if isinstance(watched, str) else list(watched),
    }


def _identity_recovery_reference_payload(
    params: SimulationParams,
) -> dict[str, float] | None:
    """Build the trajectory panel's own identity-recovery curve overlay payload.

    A second, genuinely different closed-form reference from `_
    equilibrium_reference_payload`'s own flat asymptote line — Whitlock
    (1992)'s `identity_recovery_trajectory` predicts probability of
    identity by descent, `f_0`, *as a function of generation*, not just
    where it eventually settles. Already surfaced once in this GUI as a
    single number, `identity_recovery_half_life` (`Api.get_equilibrium_
    predictions`) — this is the same closed form, drawn as a full curve
    instead of collapsed to one derived generation count.

    Sent as `{"rate": L, "equilibrium": f_hat_0}` — two plain floats,
    not a pre-sampled array of points — because `identity_recovery_
    trajectory`'s own formula (`f_hat_0 * (1 - L**generations)`, at the
    `f0_initial = 0.0` starting point this function always assumes, see
    below) is cheap, exact, closed-form arithmetic in `generations`
    alone; the page can evaluate it at any generation it is already
    plotting (whatever sampling the simulated curve itself uses) with no
    second, independently-sampled series to keep in sync, mirroring how
    little `_equilibrium_reference_payload`'s own flat line sends.

    `f0_initial` is fixed at `0.0` — Whitlock's own primary scenario, a
    deme founded from a single common ancestor (maximal identity by
    descent) recovering variation via migration — rather than derived
    from this particular run's own initial condition (a Dirichlet draw,
    an ancestral split, explicit frequencies, or fixed alleles, `initial_
    conditions_mode`): those starting states are not, in general,
    disturbances *from* identity-by-descent equilibrium in the sense
    Whitlock's own model assumes, and `identity_recovery_trajectory`
    itself takes no position on which one produced a real run's actual
    `f_0[0]`. Drawn unconditionally, regardless of the run's own chosen
    initial-conditions mode — matching `identity_recovery_half_life`'s
    own existing, identically unconditional presentation on Explore.
    This is a real, load-bearing scope choice, not an oversight: fitting
    this curve to a specific run's own actual starting identity is a
    separate, larger design question, tracked in its own design note
    rather than guessed at here (`20260911-claude-sonnet-5-derived-
    differentiation-trajectory-design.md`, `selby/restricted`).

    Whitlock (1992)'s own model also assumes zero mutation, unlike this
    project's typical runs (`mu > 0`) — this curve is therefore a
    genuine theoretical approximation, not a prediction consistent with
    a run's own configured mutation rate; the GUI labels it plainly as
    such rather than implying it is a mutation-aware $D$ / $G_{ST}$-style
    equilibrium the way `_equilibrium_reference_payload`'s own line is.

    Args:
        params: A validated configuration — `SimulationParams.from_
            mapping`'s own result at run-start, or a reopened run's own
            `ReanalyzedGeneration.params`.

    Returns:
        `None` when `N`/`m` are not both plain scalars (a per-deme `N`
        or a migration matrix has no single `(N, m)` pair this closed
        form accepts) — matching `_equilibrium_reference_payload`'s own
        scalar-only scope boundary. Otherwise `{"rate": L, "equilibrium":
        f_hat_0}`, both raw floats (not `format_statistic`-formatted —
        the page computes and rounds displayed values itself from these
        two, the same "send the ingredients, not a rendered result"
        shape the rest of this payload already uses for the curve data
        itself).
    """
    if not isinstance(params.gene_copies, int) or not isinstance(params.m, float):
        return None
    return {
        "rate": identity_recovery_rate(params.gene_copies, params.m),
        "equilibrium": identity_recovery_equilibrium(params.gene_copies, params.m),
    }


# Number of geometrically spaced points, beyond the whole generations of the
# first `_SAMPLED_DENSE_GENERATIONS`, on the grid the matrix solver is sampled
# at; the page interpolates linearly between them.
_MINIMUM_CLOSED_FORM_DEMES: Final = 2
_SAMPLED_GEOMETRIC_POINTS = 600
_SAMPLED_DENSE_GENERATIONS = 100


def _closed_form_trajectory_payload(
    params: SimulationParams,
) -> dict[str, Any] | None:
    """Build the trajectory panel's closed-form $D(t)$ / $G_{ST}(t)$ payload.

    The third theoretical reference on the panel, and the only one that is
    the same quantity as the simulated curve at every generation:
    `fim.statistics` solves the engine's own migrate-drift-mutate identity
    recursion, and $D$, $G_{ST}$, $H_S$, $H_T$ and $H_{ST}$ are functions of the
    identities alone. $E_{ST}$, $K_{ST}$ and the effective-allele family are
    not, so they get no curve.

    Two shapes, chosen by the model:

    - Equal deme sizes, a scalar `m` and one `mu`: the recursion collapses
      to two numbers (`identity_recursion`). Sent as the solved
      *ingredients* (fixed point, eigenvalues, eigenvectors, inverse), and
      the page evaluates them at whatever generations it plots, starting
      from the run's own first $H_S$ / $H_T$.
    - Unequal sizes and/or a migration matrix (a hub, a ring): the whole
      `d` by `d` identity matrix is needed, so the starting state comes
      from the seeded initial population
      (`generate_initial_state(params)`, the engine's own call) and the
      solved trajectory is sampled on a grid, `{"generations": [...],
      "statistics": {name: [...]}}`, that the page interpolates. At most
      `MAXIMUM_RECURSION_DEMES` demes.

    Args:
        params: A validated configuration, at run-start or a reopened run's.

    Returns:
        `None` when the configuration is outside the recursion's model
        (`_closed_form_model_applies`: finite alleles, stochastic migrants,
        mean-of-ratios loci), `mu` is per-locus, there
        are fewer than two demes, the starting
        population is built by equilibration (its identities are not known
        without running it), or the model has no closed form (no migration
        and no mutation). Otherwise the payload described above, raw floats.
    """
    if (
        not isinstance(params.mu, float)
        or params.d < _MINIMUM_CLOSED_FORM_DEMES
        or not _closed_form_model_applies(params)
    ):
        return None
    if isinstance(params.gene_copies, int) and isinstance(params.m, float):
        try:
            recursion = identity_recursion(
                params.gene_copies, params.m, params.mu, params.d
            )
        except ValueError:
            return None
        return {
            "demes": recursion.deme_count,
            "fixedPoint": list(recursion.fixed_point),
            "eigenvalues": list(recursion.eigenvalues),
            "eigenvectors": [list(row) for row in recursion.eigenvectors],
            "inverse": [list(row) for row in recursion.inverse],
        }
    return _sampled_closed_form_payload(params)


def _closed_form_model_applies(params: SimulationParams) -> bool:
    """Say whether the identity recursion is the engine's model for `params`.

    The recursion assumes every mutation makes a brand-new allele, migrants
    move as expected fractions, and $D$ / $G_{ST}$ pool loci as a ratio of
    means. Each option
    that changes one of those changes the expected trajectory, so a curve
    drawn for it would be wrong, not just approximate:

    - `mutation_model: finite_alleles` lets a mutation recreate an existing
      allele, so identity in state is no longer identity by descent.
    - `migrant_sampling: stochastic` draws whole migrant counts, adding
      sampling variance the deterministic recursion leaves out.
    - `locus_aggregation: mean_of_ratios` averages per-locus ratios.

    `deme_weighting` is deliberately not on the list: the engine weights
    only $E_{ST}$ and the literature statistics by deme size; $H_S$, $H_T$,
    $H_{ST}$, $G_{ST}$ and $D$ always count demes equally
    (`statistics_report`).

    Args:
        params: A validated configuration.

    Returns:
        `True` when none of those options departs from the recursion.
    """
    return (
        params.mutation_model == "infinite_alleles"
        and params.migrant_sampling == "continuous"
        and params.locus_aggregation == "ratio_of_means"
    )


def _sampled_closed_form_payload(params: SimulationParams) -> dict[str, Any] | None:
    """Solve the full identity matrix for `params` and sample it on a grid.

    The general-model branch of `_closed_form_trajectory_payload`; see there.

    Args:
        params: A validated configuration with scalar `mu`.

    Returns:
        `{"generations": [...], "statistics": {name: [...]}}`, or `None`
        when the model is outside what the matrix solver covers.
    """
    if (
        not isinstance(params.mu, float)
        or params.equilibrium_max_generations is not None
        or params.d > MAXIMUM_RECURSION_DEMES
    ):
        return None
    sizes = params.population_sizes
    migration = (
        island_migration_matrix(sizes, params.m)
        if isinstance(params.m, float)
        else params.m
    )
    grid = _trajectory_sample_grid(params.max_generations)
    try:
        state = generate_initial_state(params)
        start = identity_matrix_from_frequencies(
            [
                [deme_maps[locus] for locus in range(len(state.loci))]
                for deme_maps in state.frequencies
            ]
        )
        statistics = matrix_identity_trajectory(
            deme_sizes=sizes,
            migration=migration,
            mutation=params.mu,
            initial_identities=start,
            generations=grid,
        )
    except ValueError:
        return None
    return {"generations": grid, "statistics": statistics}


def _trajectory_sample_grid(max_generations: int) -> list[int]:
    """Return the generations the matrix solver is sampled at.

    Every whole generation up to `_SAMPLED_DENSE_GENERATIONS` (where the
    fast modes live), then geometric spacing to `max_generations`, so a
    linear interpolation error stays negligible whether the run relaxes in
    ten generations or in ten thousand.

    Args:
        max_generations: The run's cap.

    Returns:
        Sorted, distinct generation numbers starting at 0 and ending at
        `max_generations`.
    """
    dense = range(min(max_generations, _SAMPLED_DENSE_GENERATIONS) + 1)
    if max_generations <= _SAMPLED_DENSE_GENERATIONS:
        return list(dense)
    geometric = np.geomspace(
        _SAMPLED_DENSE_GENERATIONS, max_generations, _SAMPLED_GEOMETRIC_POINTS
    )
    return sorted({*dense, *(round(value) for value in geometric)})


def _run_config_summary(params: SimulationParams) -> dict[str, str]:
    """Summarize one run's configuration into a fixed set of commonly-swept fields.

    The Compare workspace's own "for runs that differ in exactly one
    field... the legend highlights that one field's differing value"
    (design doc `20260907-claude-sonnet-5-botanist-gui-redesign.md` §8)
    needs a *comparable* representation, not the full configuration —
    reusing `m_from_params`/`mu_from_params` rather than a second,
    bespoke summarizer keeps this in lockstep with the Configure form's
    own notion of "the same value" (a scalar `m` and a `d`-by-`d`
    matrix that happens to encode that same scalar are still different
    configurations, and are reported as such — no equivalence-checking
    beyond string equality is attempted).

    Args:
        params: A validated configuration, typically `ReanalyzedGeneration.
            params` from `reanalyze_trajectory`.

    Returns:
        `{"N", "d", "m", "mu", "alleles", "loci", "mutation_model",
        "seed"}` — every value a short, human-readable string, `seed`
        last (the field a reader cares about least when scanning for
        "what's different about this run," `Api.list_home_runs`'s own
        home enrichment design doc `20260909-claude-sonnet-5-home-
        enrichment-design.md`, `selby/restricted`). `m`/`mu` collapse
        their own composite modes to one representative string each (a
        scalar rate, a `"<topology> @ <rate>"` pair, `"matrix"`,
        `"mu_b=<rate>"`, or a comma-separated rate per locus for a `mu`
        the form cannot show) rather than every sub-field, so a `d`-by-
        `d` matrix or a `mu_b`-derived rate compares as a single field
        like every other, not several. `alleles`/`loci` are the
        parameter-strip's own two extra fields (`webui/screens/nav-
        rail.js`'s `formatParameterStripSummary`, kept in lockstep with
        this function's own derivation for a live form's values).
    """
    # Individuals with their ploidy ("225 diploid"): the same two things the
    # Configure form shows and asks for.
    individuals = params.individuals
    counts = [individuals] if isinstance(individuals, int) else list(individuals)
    n_text = f"{','.join(map(str, counts))} {PLOIDY_NAMES[params.ploidy]}"
    m_values = m_from_params(params)
    if m_values["m_mode"] == "scalar":
        m_text = m_values["m_rate"]
    elif m_values["m_mode"] == "topology":
        m_text = f"{m_values['m_topology']} @ {m_values['m_topology_rate']}"
    else:
        m_text = "matrix"
    try:
        mu_values = mu_from_params(params)
    except ValueError:
        # Per-locus rates no single `mu_b` produces: the form cannot show
        # them, but a summary can still name them, one rate per locus.
        mu_text = ",".join(str(rate) for rate in cast("tuple[float, ...]", params.mu))
    else:
        mu_text = (
            mu_values["mu_value"]
            if mu_values["mu_mode"] == "mu"
            else f"mu_b={mu_values['mu_b_value']}"
        )
    return {
        "N": n_text,
        "d": str(params.d),
        "m": m_text,
        "mu": mu_text,
        "alleles": _initial_allele_count_text(params),
        "loci": _locus_length_text(params),
        "mutation_model": params.mutation_model,
        "seed": str(params.seed),
    }


def _initial_allele_count_text(params: SimulationParams) -> str:
    """Return the configured starting allele count, as the strip shows it.

    `params.initial_allele_count` is the real founding count whenever
    generation 0 is actually drawn from it — a Dirichlet draw, or the
    ancestral population an equilibrium split forwards before splitting
    (`fim.model.initial.EquilibriumSplitInitialCondition`, which itself
    draws its own founding alleles from `initial_allele_count`/
    `initial_concentration`, the same way the plain Dirichlet condition
    does). Once `initial_frequencies` is set instead (an explicit `p_0`,
    whether typed in directly or expanded from the Configure form's own
    "fixed per deme" convenience), `initial_allele_count` stops meaning
    anything — it keeps whatever `field-initial_allele_count` last held
    while that field was visible, unrelated to the explicit frequencies
    actually in force — so the real count is the number of distinct
    allele IDs `initial_frequencies` itself actually names, across every
    deme and locus.
    """
    if params.initial_frequencies is None:
        return str(params.initial_allele_count)
    allele_ids = {
        allele_id
        for deme in params.initial_frequencies
        for locus in deme
        for allele_id in locus
    }
    return str(len(allele_ids))


def _locus_length_text(params: SimulationParams) -> str:
    """Return the configured locus length, or its average when not constant.

    One length shared by every locus is the common case (`webui/screens/
    nav-rail.js`'s own identical wording for the live form's `locus_
    lengths` field) and needs no qualifier; a per-locus length that
    varies has no single "the" length, so this names the average
    instead, rounded to one decimal place and trimmed of a trailing
    `.0` (`"avg 150"`, not `"avg 150.0"`).
    """
    lengths = [locus.length for locus in params.loci]
    if len(set(lengths)) == 1:
        return str(lengths[0])
    average = sum(lengths) / len(lengths)
    return f"avg {f'{average:.1f}'.removesuffix('.0')}"


def _panel_allele_count(panel: Mapping[str, object]) -> int:
    """Count a scatter panel's own dots, excluding the origin pile.

    Reported live, after an earlier version of this field counted every
    allele at a positive frequency, unioned across every deme and locus
    (`_initial_allele_count_text`'s own "configured starting count" is
    only ever that, a starting point -- mutation mints new allele IDs
    and drift carries old ones to extinction as a run proceeds): the
    parameter strip's own number needs to read exactly like the scatter
    plot next to it does, not a separate, invisible computation a reader
    comparing the two has no way to reconcile. One dot is one allele --
    `fim.viz.scatter.grouped_points` already merges every (locus,
    allele) row that lands on the same coordinate into that one dot,
    including two different replicates' own alleles in a pooled batch,
    so counting dots reads the pool correctly for free, the same way
    the plot's own "most frequent" markers already do (`_per_source_
    highlighted_indices`). The origin pile at `(0, 0)` means "absent
    from both demes this panel shows" -- real alleles, elsewhere, not
    part of this particular comparison -- excluded the same way the
    scatter's own origin badge already sets it apart from an ordinary
    dot (`webui/scatter.js`'s own `drawOriginBadge`), not counted as one.

    Args:
        panel: One `deme_pair_panel`/`scatter_panels`-shaped entry --
            only its own `points` list (`grouped_points`' `{x, y, count,
            common}` entries) is read.
    """
    points = cast("list[dict[str, object]]", panel["points"])
    return sum(1 for point in points if (point["x"], point["y"]) != (0.0, 0.0))


def _saved_run_config_summary(params: SimulationParams) -> dict[str, str]:
    """Summarize a saved run's configuration, with its replicate count.

    `_run_config_summary`'s fields, with `replicates` before `seed`: a saved
    run without a name is told apart on Home by these settings.
    """
    summary = _run_config_summary(params)
    seed = summary.pop("seed")
    return {**summary, "replicates": str(params.n_replicates), "seed": seed}


def _read_json_object(path: Path) -> dict[str, Any] | None:
    """Read one small JSON file already known to hold a plain object, or `None`.

    `Api.list_home_runs`'s own `report.json`/`summary.json` reads (home
    enrichment design doc `20260909-claude-sonnet-5-home-enrichment-
    design.md`, `selby/restricted`): both are already-computed,
    already-written artifacts a completed run writes once and never
    touches again (`fim.persistence.report.write_report`) — this never
    recomputes anything, only reads a file back. `None` for anything
    that stops this from working (missing, unreadable, malformed JSON,
    or JSON that does not even parse to an object) — `Api.list_home_
    runs`'s own row for that run still appears, with its statistics
    simply omitted, the identical "skip rather than fail the whole
    scan" precedent `fim.gui.recent_runs._recent_run_from_file` already
    sets for a malformed `manifest.json`, one file deeper.
    """
    try:
        parsed = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return parsed if isinstance(parsed, dict) else None


def _home_run_row(run: recent_runs.RecentRun, *, digits: int) -> dict[str, Any]:
    """Build one Home row for `run`.

    Factored out of `Api.list_home_runs` so `Api.get_study_run_summary`
    can build pixel-for-pixel identical rows for a Study's own lazily
    fetched runs, rather than a second, independently maintained
    enrichment path (`20260917-claude-sonnet-5-run-study-experiment-
    hierarchy-design.md`, `selby/restricted`).

    Returns:
        `{"runId", "directoryName", "directory", "trajectoryPath",
        "endedAt", "label", "isBatch", "configSummary", "statistics",
        "name", "description"}`.
        `configSummary` is `_run_config_summary`'s own `{"N", "d", "m",
        "mu", "mutation_model", "seed"}`, or `None` if `run.manifest`
        was unavailable or its own parameters no longer validate.
        `statistics` is `None` if the row's own `report.json`/
        `summary.json` could not be read; otherwise one entry per
        `_RESULT_STATISTIC_NAMES` name. `name` is the run's own
        `metadata.json` name (`fim.persistence.run_metadata`), or
        `None` if it was never set; `description` likewise. `readOnly`
        is whether the run is a read-only example (its manifest
        parameters carry `_read_only: true`, read from the manifest
        already in hand rather than a second file read).
    """
    config_summary: dict[str, str] | None = None
    if run.manifest is not None:
        try:
            config_summary = _run_config_summary(run.manifest.params())
        except ValueError:
            config_summary = None
    statistics: dict[str, Any] | None = None
    if run.is_batch:
        raw_summary = _read_json_object(run.directory / "summary.json")
        if raw_summary is not None:
            statistics = {
                name: _interval_payload(interval, digits)
                for name, interval in raw_summary.items()
                if name in _RESULT_STATISTIC_NAMES
            }
    else:
        raw_report = _read_json_object(run.directory / "report.json")
        if raw_report is not None:
            statistics = {
                name: format_report_statistic(raw_report, name, digits)
                for name in _RESULT_STATISTIC_NAMES
                if name in raw_report
            }
    run_name, run_description = _run_name_and_description(run.directory)
    return {
        "runId": run.run_id,
        # The botanist-facing identifier: the run's own output
        # directory name (e.g. "run-20260926-205216-570020"), not
        # `runId` above -- that is a deterministic content hash of the
        # configuration (`fim.engine.deterministic_run_id`'s own
        # docstring), unrelated to the directory name and useless for
        # finding the folder "Open output folder" would reveal.
        "directoryName": run.directory.name,
        "directory": str(run.directory),
        "resourceKey": _run_resource_key(run.directory),
        "trajectoryPath": (
            None if run.is_batch else str(run.directory / TRAJECTORY_LOG_FILENAME)
        ),
        "endedAt": run.ended_at,
        "label": run.label,
        "isBatch": run.is_batch,
        "configSummary": config_summary,
        "statistics": statistics,
        "name": run_name,
        "description": run_description,
        "readOnly": (
            run.manifest is not None
            and run.manifest.parameters.get("_read_only") is True
        ),
    }


def _run_name_and_description(directory: Path) -> tuple[str | None, str | None]:
    """Return a run's `metadata.json` name and description, each `None` if unset.

    Missing or malformed metadata reads as "nothing set", never an error
    (`fim.persistence.run_metadata`'s own module docstring).
    """
    raw_metadata = _read_json_object(run_metadata_path(directory))
    if raw_metadata is None:
        return None, None
    name = raw_metadata.get("name")
    description = raw_metadata.get("description")
    return (
        name if isinstance(name, str) and name else None,
        description if isinstance(description, str) and description else None,
    )


def _run_details_payload(directory: Path) -> dict[str, Any]:
    """Return a run's details in the shape the details dialog reads.

    `{"kind": "run", "id", "name", "description", "directoryName",
    "readOnly"}`: `id` is the run directory (what `Api.update_run_
    details` takes), `directoryName` stands in for a run with no name,
    and `readOnly` marks a read-only example run.
    """
    name, description = _run_name_and_description(directory)
    return {
        "kind": "run",
        "id": str(directory),
        "name": name,
        "description": description,
        "directoryName": directory.name,
        "readOnly": groups.is_run_read_only(directory),
    }


def _group_details_payload(
    manifest: groups.StudyManifest | groups.ExperimentManifest,
) -> dict[str, Any]:
    """Return a Study's or Experiment's id, name, description and documentation.

    The shape the details dialog and every name tooltip read
    (`webui/screens/details.js`): `{"kind", "id", "name", "description",
    "documentation", "readOnly"}`, `kind` being `"study"` or
    `"experiment"` and `readOnly` marking a read-only example.
    """
    if isinstance(manifest, groups.StudyManifest):
        kind, identifier = "study", manifest.study_id
    else:
        kind, identifier = "experiment", manifest.experiment_id
    return {
        "kind": kind,
        "id": identifier,
        "name": manifest.name,
        "description": manifest.description,
        "documentation": manifest.documentation,
        "readOnly": manifest.read_only,
    }


def _kept_run_counts(study_id: str) -> tuple[int, int]:
    """Count the Runs that deleting or emptying a Study would keep.

    A Run is kept when another Study also links it
    (`groups.shared_run_directories`) or when it is a read-only example
    (`groups.is_run_read_only`); a Run that is both counts once.

    Args:
        study_id: The Study about to be deleted or emptied.

    Returns:
        `(kept, read_only)`: every kept Run, and the read-only ones
        among them.

    Raises:
        ValueError: No Study with this id exists.
    """
    study = groups.get_study(study_id)
    shared = {path.resolve() for path in groups.shared_run_directories(study_id)}
    read_only = {
        directory.resolve()
        for directory in groups.study_run_directories(study)
        if groups.is_run_read_only(directory)
    }
    return len(shared | read_only), len(read_only)


def _read_only_study_count(experiment_id: str) -> int:
    """Count an Experiment's member Studies that are read-only (and so kept).

    A member id with no readable manifest is not counted: it is already
    gone, and `groups.delete_experiment` tolerates it.
    """
    count = 0
    for study_id in groups.get_experiment(experiment_id).study_ids:
        try:
            count += groups.get_study(study_id).read_only
        except (OSError, ValueError):
            continue
    return count


def _runs_in_selected_groups(items: Sequence[Mapping[str, str]]) -> set[Path]:
    """Return every Run a selected Study, or a selected Experiment's Study, holds.

    Home's selection cascades: checking a Study also checks each of its
    Runs, so a read-only example Run inside a user's own Study arrives
    as a Run item too. Deleting that Study keeps the example
    (`groups.delete_study`), so such a Run is implied by its Study rather
    than asked for on its own, and is skipped rather than refused.

    Args:
        items: `Api.delete_selected`'s own items.

    Returns:
        The resolved Run directories; a Study or Experiment that does not
        exist contributes nothing.
    """
    study_ids = {item["studyId"] for item in items if item.get("kind") == "study"}
    for item in items:
        if item.get("kind") != "experiment":
            continue
        try:
            study_ids.update(groups.get_experiment(item["experimentId"]).study_ids)
        except (OSError, ValueError):
            continue
    implied: set[Path] = set()
    for study_id in study_ids:
        try:
            study = groups.get_study(study_id)
        except (OSError, ValueError):
            continue
        implied.update(
            directory.resolve() for directory in groups.study_run_directories(study)
        )
    return implied


def _read_only_selection_message(items: Sequence[Mapping[str, str]]) -> str | None:
    """Name the read-only items in a Home delete selection, or return `None`.

    A read-only Run inside a selected Study is not named: it is implied
    by its Study (`_runs_in_selected_groups`) and kept when that Study
    is deleted.

    Args:
        items: `Api.delete_selected`'s own items.

    Returns:
        A message naming every read-only Experiment, Study, and Run in
        `items`, ending "nothing was deleted", or `None` when there is
        none. An Experiment or Study that does not exist is not
        read-only; deleting it is already a tolerated no-op.
    """
    # Capture the cascade before unlinking changes group memberships.
    implied = _runs_in_selected_groups(items)
    names: list[str] = []
    for item in items:
        kind = item.get("kind")
        try:
            if kind == "experiment":
                experiment = groups.get_experiment(item["experimentId"])
                if experiment.read_only:
                    names.append(f"experiment {experiment.name!r}")
            elif kind == "study":
                study = groups.get_study(item["studyId"])
                if study.read_only:
                    names.append(f"study {study.name!r}")
            elif (
                kind == "run"
                and groups.is_run_read_only(item["directory"])
                and Path(item["directory"]).resolve() not in implied
            ):
                names.append(f"run {Path(item['directory']).name}")
        except (OSError, ValueError, KeyError):
            continue
    if not names:
        return None
    return (
        f"read-only examples cannot be deleted: {', '.join(names)}; nothing was deleted"
    )


def _remove_selected_run_links(items: Sequence[Mapping[str, str]]) -> None:
    """Validate every selected example link, then unlink from editable Studies.

    Args:
        items: Home deletion items; only `run-link` items are processed.

    Raises:
        ValueError: A target Study is missing or protected, or a Run is editable.
        KeyError: A link lacks a required field.
        OSError: A Study manifest cannot be read or written.
    """
    links = [item for item in items if item.get("kind") == "run-link"]
    # Validate the full selection before changing any memberships.
    for item in links:
        study = groups.get_study(item["studyId"])
        if study.read_only:
            raise ValueError("read-only example Study links cannot be removed")
        if not groups.is_run_read_only(item["directory"]):
            raise ValueError("only read-only Run links use unlink selection")
    for item in links:
        groups.remove_run_from_study(item["studyId"], item["directory"])


def _prefer_non_default(
    candidates: Sequence[groups.StudyManifest] | Sequence[groups.ExperimentManifest],
    preferred: str | None,
) -> groups.StudyManifest | groups.ExperimentManifest | None:
    """Pick the grouping a run or Study is shown under, out of several.

    `preferred` (an id the caller already has in hand, such as the
    Study Configure has selected) wins when it is among `candidates`;
    otherwise the oldest that is not the default Study/Experiment, since
    a run filed somewhere deliberately is better described by that than
    by the catch-all; otherwise the default itself; otherwise `None`.
    """
    defaults = {groups.DEFAULT_STUDY_ID, groups.DEFAULT_EXPERIMENT_ID}

    def identifier(
        manifest: groups.StudyManifest | groups.ExperimentManifest,
    ) -> str:
        if isinstance(manifest, groups.StudyManifest):
            return manifest.study_id
        return manifest.experiment_id

    for candidate in candidates:
        if preferred is not None and identifier(candidate) == preferred:
            return candidate
    for candidate in candidates:
        if identifier(candidate) not in defaults:
            return candidate
    return candidates[0] if candidates else None


def _recent_run_at_directory(directory: Path) -> recent_runs.RecentRun | None:
    """Build one `RecentRun` for an arbitrary directory, not a `list_recent_runs` scan.

    A Study's own `run_directories` (`fim.persistence.groups.
    study_run_directories`) can reference a directory anywhere, not
    only a direct child of `results_directory()` — the one case `fim.
    gui.recent_runs.list_recent_runs`'s own `root.glob("*/manifest.
    json")` scan cannot reach by construction. A small local copy of
    that module's own `_recent_run_from_file` try-scalar-then-batch
    logic, rather than importing its private name across packages.
    """
    manifest_path = directory / "manifest.json"
    try:
        manifest = read_manifest(manifest_path)
    except (OSError, ValueError, KeyError):
        pass
    else:
        return recent_runs.RecentRun(
            run_id=manifest.run_id,
            directory=directory,
            ended_at=manifest.ended_at,
            label=manifest.stop_reason,
            is_batch=False,
            manifest=manifest,
        )
    try:
        batch_manifest = read_batch_manifest(manifest_path)
    except (OSError, ValueError, KeyError):
        return None
    n_replicates = batch_manifest.params().n_replicates
    return recent_runs.RecentRun(
        run_id=batch_manifest.run_id,
        directory=directory,
        ended_at=batch_manifest.ended_at,
        label=f"batch ({batch_manifest.replicate_count}/{n_replicates})",
        is_batch=True,
        manifest=batch_manifest,
    )


# The Explore workspace (design doc `20260907-claude-sonnet-5-botanist-
# gui-redesign.md` §5): fixed *display* domains for `get_equilibrium_
# sweep`'s own curve, one per sweepable axis -- chosen to show a
# genuinely informative curve on their own, independent of whatever the
# caller's current value happens to be, so the same axis always
# produces a comparably-shaped plot rather than one whose range quietly
# depends on where the user started. `mu`'s own lower bound is strictly
# positive (never `0.0`) since `equilibrium_d` rejects `mu == 0`
# outright (see that function's own docstring).
_EQUILIBRIUM_SWEEP_POINTS: Final = 24
# The domains come from the sweep axis registry (`fim.sweep`), the one
# place a parameter's display range is kept. The registry counts `N` in
# individuals, as every sweep does; Explore's closed forms take gene
# copies, so `N` alone is converted, by the diploid factor.
_EXPLORE_GENE_COPIES_PER_INDIVIDUAL: Final = 2.0


def _explore_domain(key: str) -> tuple[float, float]:
    """Return an Explore axis's display domain from the sweep registry."""
    domain = SWEEPABLE_KEYS[key].display_domain
    assert domain is not None, key  # the four Explore axes all have one
    factor = _EXPLORE_GENE_COPIES_PER_INDIVIDUAL if key == "N" else 1.0
    return (domain[0] * factor, domain[1] * factor)


_EQUILIBRIUM_SWEEP_DOMAINS: Final[dict[str, tuple[float, float]]] = {
    key: _explore_domain(key) for key in ("N", "d", "m", "mu")
}

# The fewest points `_geometric_sweep` can produce a real ratio from —
# below this, "spaced between two values" has no geometric meaning left.
_MINIMUM_SWEEP_POINTS: Final = 2


def _geometric_sweep(low: float, high: float, count: int) -> list[float]:
    """Return `count` values geometrically spaced from `low` to `high`, inclusive.

    Used instead of a linear sweep because every axis
    `_EQUILIBRIUM_SWEEP_DOMAINS` names spans several orders of magnitude
    (a migration or mutation rate meaningfully differs at `0.001` versus
    `0.01` versus `0.1`) — a linear sweep across the same bounds would
    spend almost every point on the least interesting, largest-value
    end of the range.

    Args:
        low: First value (must be strictly positive).
        high: Last value (must be greater than `low`).
        count: How many values to return, at least `2`.

    Returns:
        `count` values, `low` and `high` themselves included as the
        first and last.
    """
    if count < _MINIMUM_SWEEP_POINTS:
        return [low]
    ratio = (high / low) ** (1.0 / (count - 1))
    return [low * ratio**index for index in range(count)]


def _grid_axis_values(axis: str) -> list[float | int]:
    """Return the values one Explore grid axis takes.

    An integer axis (`d`, and `N` in gene copies) is sampled at integers
    only, with no repeats: every integer of `d`'s range, and `N`
    geometrically spaced then rounded and de-duplicated. A rate axis is
    geometrically spaced, like the curve chart's own axis.
    """
    low, high = _EQUILIBRIUM_SWEEP_DOMAINS[axis]
    if axis == "d":
        return list(range(int(low), int(high) + 1))
    spaced = _geometric_sweep(low, high, _EQUILIBRIUM_SWEEP_POINTS)
    if axis == "N":
        return list(dict.fromkeys(round(value) for value in spaced))
    return spaced


def _nearest_index(values: Sequence[float | int], target: float | int) -> int:
    """Return the index of the entry of `values` closest to `target`."""
    return min(range(len(values)), key=lambda index: abs(values[index] - target))


def _parse_equilibrium_inputs(
    n: str, m: str, mu: str, d: str
) -> tuple[int, float, float, int]:
    """Parse and range-check Explore's four scalar fields.

    Deliberately lighter than `form_values_to_payload`/`SimulationParams.
    from_mapping`: Explore has no seed, loci, or convergence settings to
    validate — only these four numbers. Range checks mirror `fim.
    statistics.differentiation`'s own private `_validate_equilibrium_
    inputs`/`_validate_identity_recovery_inputs` (not imported directly —
    both start with `_`, this project's own "always private" rule) so
    every genuinely invalid input (an `N` under `1`, a `d` under `2`, an
    `m`/`mu` outside `[0, 1]`) is rejected once, here, before any
    individual prediction call — rather than four of the five
    predictions each independently raising and being caught as
    "undefined." A field that parses and is in range but still leaves a
    *specific* prediction undefined (`equilibrium_d` requires `mu`
    strictly greater than `0`, unlike every other function here) is
    deliberately left to that one prediction's own try/except instead —
    that is a real "undefined at this configuration" case, not a bad
    input, and only $D$ should read as undefined for it.

    Args:
        n: Population size, as typed.
        m: Migration rate, as typed.
        mu: Mutation rate, as typed.
        d: Deme count, as typed.

    Returns:
        `(n, m, mu, d)` as `(int, float, float, int)`.

    Raises:
        ValueError: If any of the four does not parse as a number, or
            parses but is out of range.
    """
    try:
        n_value, m_value, mu_value, d_value = (int(n), float(m), float(mu), int(d))
    except (TypeError, ValueError) as error:
        raise ValueError("N, d, m, and mu must all be numbers") from error
    if n_value < MINIMUM_EQUILIBRIUM_N:
        raise ValueError("N must be a positive number of individuals")
    if d_value < MINIMUM_EQUILIBRIUM_DEMES:
        raise ValueError("d must be at least 2")
    for name, value in (("m", m_value), ("mu", mu_value)):
        if not isfinite(value) or not 0.0 <= value <= 1.0:
            raise ValueError(f"{name} must be between 0 and 1")
    return (n_value, m_value, mu_value, d_value)


def _parse_explore_ploidy(ploidy: str) -> int:
    """Parse Explore's ploidy field: 1 through 4 gene copies per individual.

    Explore's N counts individuals, like the Configure form and the
    configuration's `N`; the closed-form predictions are functions of gene
    copies, so every bridge method multiplies by this before evaluating them.

    Args:
        ploidy: The ploidy number as text (`"1"` haploid through `"4"`).

    Returns:
        The integer ploidy.

    Raises:
        ValueError: If it is not a whole number from 1 to 4.
    """
    try:
        value = int(ploidy)
    except (TypeError, ValueError) as error:
        raise ValueError("ploidy must be 1, 2, 3 or 4") from error
    if value not in ALLOWED_PLOIDIES:
        raise ValueError("ploidy must be 1, 2, 3 or 4")
    return value


def _active_window() -> webview.Window | None:
    """Return the app's own single window, or `None` if it no longer exists.

    Every bridge method below assumes exactly one window
    (`webview.windows[0]` — this app never opens a second one) and, until
    this function existed, indexed that assumption directly and
    unconditionally. That is correct for the entire lifetime of a real
    run of the app, but a bridge call already dispatched to a background
    thread by pywebview's own JS delivery mechanism (`webview/util.py`'s
    `_call`) can still reach here after the window it was headed for is
    gone — closing the app the instant a click fires, in production; a
    fresh pytest window replacing a just-destroyed one is the only
    concrete way this has been reproduced (a low-frequency, whole-
    session-only flake in `test/gui/test_results_screen.py`, not
    isolatable to any two tests run alone — see that module's own
    history). Either way nothing is listening for a bridge method's
    return value once its own window is gone, so there is nothing a
    caller can usefully do except decline gracefully instead of
    indexing an empty list and crashing pywebview's own delivery
    thread with an unhandled `IndexError` — promoted to a hard test
    failure here by `pyproject.toml`'s `filterwarnings`, and in a real
    build just an ugly, unnecessary traceback in the log.
    """
    return webview.windows[0] if webview.windows else None


def _save_dialog_path(
    selection: Sequence[str] | None,
) -> Path | None:
    """Normalise pywebview's platform-inconsistent SAVE dialog return value.

    pywebview's macOS backend (`cocoa.py`) returns a bare `str` for a
    SAVE dialog (the full chosen path) while every OPEN dialog and every
    non-macOS backend returns a tuple.  Calling `selection[0]` on a bare
    string yields the first *character* of the path, not the path itself
    — `Path("/Users/jim/.../config.yaml")[0]` is `Path("/")`, a directory,
    so our `is_dir()` cancel-guard silently swallows every real save.

    Accepts all observed shapes:
    - ``None``                → cancelled, return ``None``
    - ``""``  / ``()``        → cancelled (empty), return ``None``
    - ``str``                 → macOS SAVE, treat the whole string as the path
    - ``(str, ...)``          → sequence, take the first element
    """
    if not selection:
        return None
    path = Path(selection) if isinstance(selection, str) else Path(selection[0])
    return None if path.is_dir() else path


def _reveal_in_file_browser(directory: Path) -> None:
    """Open `directory` in the platform's file browser.

    Ported unchanged from the Tk-era `results_screen.py`'s own
    `_reveal_in_file_browser`: the same native folder-opening mechanism,
    just no longer coupled to that screen's own toolkit.
    `check=False` throughout: a file browser's own exit
    status is not this button's concern, and `explorer.exe` on Windows
    is well known to return a nonzero status for benign reasons.
    """
    if sys.platform == "win32":
        subprocess.run(["explorer", str(directory)], check=False)
    elif sys.platform == "darwin":
        subprocess.run(["open", str(directory)], check=False)
    else:
        subprocess.run(["xdg-open", str(directory)], check=False)


def _run_resource_key(directory: str | Path) -> str:
    """Return the stable identity shared by a saved run and its result path."""
    return f"run:{Path(directory).resolve()}"


def _join_shutdown_worker(
    worker: threading.Thread | jobs.ChildJob,
    label: str,
    deadline: float,
    job_id: str | None = None,
) -> None:
    """Join one shutdown worker and report a missed shared deadline."""
    worker.join(max(0.0, deadline - time.monotonic()))
    if worker.is_alive():
        if job_id is None:
            logger.warning("%s did not stop before exit", label)
        else:
            logger.warning("%s did not stop before exit: %s", label, job_id)


class Api:
    """The `window.pywebview.api` surface every `webui/*.js` screen calls into.

    Grows one method per bridge call as each screen is built
    (`doc/fim-gui-design.md` §4.2); holds almost no state of its own
    beyond what a given call
    needs — `_cancel_event` (set by `start_run`, read by `cancel_run`)
    is the one exception, since a running scalar simulation's own
    cancel button has to reach the same `threading.Event` the
    background worker thread is already checking. Every real piece of
    work still routes through `fim.gui`'s existing business-logic
    modules (`config_form`, `runner`, `batch_runner`, `recent_runs`,
    `animation`) or `fim.viz.scatter`'s public data functions, never
    reimplemented here.
    """

    def __init__(
        self,
        *,
        open_folder: Callable[[Path], None] = _reveal_in_file_browser,
        on_run_started: Callable[[], None] | None = None,
        on_message: (
            Callable[[runner.RunMessage | batch_runner.BatchMessage], None] | None
        ) = None,
        on_batch_progress: Callable[[dict[str, object]], None] | None = None,
        preferences_path: Path | None = None,
        safe_mode: bool = False,
        logging_governed_by: str | None = None,
    ) -> None:
        """Start with no run in flight.

        Args:
            open_folder: Reveals a directory in the platform file
                browser, called by `open_output_folder`. Defaults to
                the real, OS-dispatching implementation; injectable so
                tests never launch one — the same `open_folder`
                injection point the Tk-era `ResultsScreen.__init__`
                offered.
            on_run_started: Test-only hook, called synchronously from
                `start_run` the moment `_cancel_event` is assigned (real
                UI code never sets this — `create_window`'s own default
                `Api()` call passes neither hook, so production
                behavior is unchanged). Exists so a test can know
                *exactly* when `cancel_run` would stop being a no-op,
                without polling `window.evaluate_js` for a DOM signal
                to infer it — see `test/gui/test_running_screen.py`'s
                own module docstring for why a test-side
                `window.evaluate_js` poll loop is the wrong tool here.
            on_message: Test-only hook, called with every message
                `_drain_run_messages` (a `runner.RunMessage`) or
                `_drain_batch_messages` (a `batch_runner.BatchMessage`)
                dispatches, right after that message's own `window.
                evaluate_js` push — the same "push, not poll" shape
                this bridge already uses toward the page, extended to
                let a test observe it directly in Python (a `threading.
                Event`/`queue.Queue`, no `evaluate_js` call of the
                test's own involved) instead of polling the DOM for the
                same fact.
            on_batch_progress: Test-only hook, called with `_push_batch_
                progress`'s own `progress_payload` dict, right after
                that tick's own `window.evaluate_js(fim.onBatchProgress
                (...))` push — a batch's own per-generation progress is
                never a `BatchMessage` (`_drain_batch_messages`'s own
                docstring: "nothing here is possible... it is entirely
                file-mediated"), so `on_message` alone cannot observe
                it. Exists so a test can wait for a specific real
                condition (commonly: the first tick whose own
                `payload["statistics"]` is non-empty, guaranteed once
                two or more replicates have reported) via a `threading.
                Event`, the same "push, not poll" shape `on_message`
                already gives a scalar or terminal batch message,
                without a test-side `window.evaluate_js` poll loop
                racing this same background thread's own pushes — see
                `test/gui/test_running_screen.py`'s own module
                docstring for why that race is a real, previously
                diagnosed defect, not a theoretical one.
            preferences_path: Where `GuiPreferences` are loaded from and
                saved to (`fim.gui.preferences`). Defaults to
                `preferences_file_path()`'s own real, platform-specific
                location; overridable so a test never touches — or
                collides with — a real user's saved preferences.
            safe_mode: This launch is in safe mode (`main`); the page
                shows `SAFE_MODE_WARNING` as its first startup warning.
            logging_governed_by: What set this launch's logging ahead
                of Settings, such as `--logging-config`; defaults to the
                first logging environment variable set, if any. While
                set, Settings' "Diagnostic logging" field is read-only.
        """
        self._cancel_event: threading.Event | None = None
        # JobAdmission is the source of truth: it admits multiple jobs
        # atomically within the worker budget, and each record owns its
        # cancellation, child, drain, comparison, and live-view state.
        self._run_in_flight = False
        self._jobs = jobs.JobAdmission()
        self._output_reservation: Path | None = None
        # These single-job fields remain compatibility mirrors for older
        # helpers and tests; active execution uses the registry records.
        self._job_id: str | None = None
        # The saved run (`start_run_object`) now executing, if any, and its
        # child process; Pause and Cancel are routed to it.
        self._active_object_id: str | None = None
        self._object_worker: jobs.ChildJob | None = None
        self._object_supervisor: threading.Thread | None = None
        # The run of this configuration from another software version, if
        # any, that the run now starting is compared with when it finishes.
        self._previous_version_run: Path | None = None
        self._comparison_target: tuple[Path, _EvaluatesJs] | None = None
        self._sweep_cancel_event: threading.Event | None = None
        self._sweep_study_id: str | None = None
        # The worker threads of the run and sweep now executing, so closing
        # can ask them to stop and wait (`stop_active_work`). Saved runs use
        # `_object_worker` and `_object_supervisor`, above.
        self._run_worker: threading.Thread | None = None
        self._sweep_thread: threading.Thread | None = None
        # `_drain_then_release`'s own thread for whichever run or saved
        # run is executing -- distinct from `_run_worker`/`_object_
        # worker`, which only do the simulating. The sweep has no
        # equivalent: `_sweep_thread` already does its own pushing and
        # its own `finally` in one thread, so its terminal push is
        # already delivered by the time that join (below) returns.
        # Joined before the publisher is ever told to stop
        # (`stop_active_work`): otherwise a close that races a run's own
        # termination can tell the publisher to stop accepting before
        # this thread has even reached its own terminal `_publish_and_
        # wait` call, silently dropping the push that call needed to
        # send -- found live, confirmed with `test_closing_pauses_a_
        # running_saved_run_at_a_checkpoint` failing on `onRunPaused`
        # roughly 7 runs in 8 once the deadlock that same race used to
        # cause (see `Publisher.publish`'s own docstring) was fixed and
        # stopped masking it.
        self._drain_thread: threading.Thread | None = None
        # Replaced by `create_window` when this `Api` is attached to a
        # window; a bare `Api` (a test) has one that never closes.
        self._close_gate = _CloseGate()
        # Every push to the page -- a run's drain thread, a batch's
        # progress poll, a sweep's own event, the reproducibility check --
        # goes through this one publisher, never calling `window.
        # evaluate_js` itself (`fim.gui.publisher`'s own module docstring;
        # `20261019-claude-opus-5-5-fim-gui-tabs-design.md` §7.4). One per
        # `Api`, the same scope `_close_gate` already has, so two `Api`
        # instances in one test never share a delivery thread.
        self._publisher = Publisher()
        self._open_folder = open_folder
        self._on_run_started = on_run_started
        self._on_message = on_message
        self._on_batch_progress = on_batch_progress
        self._preferences_path = (
            preferences_path
            if preferences_path is not None
            else preferences_file_path()
        )
        # `load_preferences` never raises — an unreadable file is
        # quarantined and defaults returned (`fim.gui.preferences`'s own
        # docstring) — so this always succeeds, even on a corrupted or
        # first-ever launch. `_startup_warnings` is drained exactly once
        # by `get_startup_warnings`, called from `webui/app.js` right
        # after the first screen mounts: `__init__` runs before any
        # screen exists, so there is nowhere yet to show an inline
        # `{"ok": False, "message": ...}` error the way `start_run`'s own
        # error path does.
        preferences, warning = load_preferences(self._preferences_path)
        self._preferences: GuiPreferences = preferences
        self._startup_warnings: list[str] = [warning] if warning is not None else []
        if safe_mode:
            self._startup_warnings.insert(0, SAFE_MODE_WARNING)
        self._logging_governed_by = (
            logging_governed_by or _logging_source_from_environment()
        )
        # Set by the first `ping`, which the page sends once it has
        # loaded and reached the bridge: the last INFO startup milestone.
        self._page_connected = False
        # A configuration file given at launch, loaded and waiting for the
        # page (`queue_startup_configuration`/`take_startup_configuration`).
        self._startup_configuration: dict[str, Any] | None = None
        # Help > Create support bundle…: the plan the dialog showed, so
        # Save writes exactly what was listed and runs the self-test once.
        self._support_bundle_plan: support_bundle.BundlePlan | None = None
        # A saved Settings run default that no longer validates (a range
        # tightened since it was saved, or a hand-edited file) is not
        # used, but it is reported here rather than dropped unseen
        # (`_effective_default_run_settings`).
        _values, problems = self._effective_default_run_settings()
        for problem in problems:
            logger.warning("%s", problem)
        self._startup_warnings.extend(problems)
        # The View menu's own "Significant digits" submenu (`set_
        # significant_digits`) mutates this directly; every real
        # `format_statistic` call site below reads it fresh at the
        # moment a screen is populated, so a change here takes effect
        # starting with the next run's own results — an already-open
        # Screen 3/4 was formatted once, at push time, and is not
        # retroactively reformatted. Seeded from a saved preference when
        # one exists, falling back to the hardcoded default otherwise —
        # `GuiPreferences` itself carries no default of its own
        # (`fim.gui.preferences`'s own docstring: this constant stays the
        # single source of truth).
        self._significant_digits: int = (
            preferences.significant_digits
            if preferences.significant_digits is not None
            else _DEFAULT_DISPLAY_SIGNIFICANT_DIGITS
        )
        # The Progress screen's own live "Compare demes directly"
        # selector (`set_live_deme_pair`) mutates this directly; unlike
        # `_significant_digits` above, a background run's own thread
        # reads it fresh on *every* tick, not once at thread-start
        # (`get_live_deme_pair`, threaded into `_drain_run_messages`/
        # `_drain_batch_messages` as a bound-method callable rather than
        # a snapshotted value) — the whole point of a *live* selector is
        # that picking a pair mid-run affects the very next push, not
        # only a future run the way `_significant_digits` does.
        self._live_deme_pair: tuple[int, int] | None = None

    @_log_bridge_call
    def start_run(
        self,
        values: dict[str, str],
        study_id: str | None = None,
        run_name: str = "",
        run_description: str = "",
        memory_confirmed: bool = False,
    ) -> dict[str, Any]:
        """Validate the form, then start a run pushing live progress to the page.

        Dispatches to a scalar or a real parallel batch run based on
        `params.n_replicates` alone — there is no separate "batch mode"
        toggle; `n_replicates` *is* the toggle (`doc/fim-gui-design.md`
        §7), so this one bridge method serves both, and `webui/screens/
        input.js`'s own `onRunClicked` never needs to know or care
        which. Either path runs on a background `threading.Thread` so
        this call itself returns immediately; the caller drives the
        running view from the pushed `fim.onRun*`/`fim.onBatch*` calls
        a second background thread makes via `window.evaluate_js` as
        each message arrives — push, not poll, confirmed safe from an
        arbitrary background thread, not only `webview.start`'s own
        driver thread, before this method was written; see
        `test/gui/test_running_screen.py`.

        Args:
            values: The same shape `validate_form` accepts, plus (for a
                batch) the Batch tab's own `max_workers` field — not a
                `SimulationParams` field at all, parsed here directly.
            study_id: An existing Study to add this run to once it
                finishes (`run-view-controls.js`'s own `run-study-
                select`, "No study" mapping to `None`) — the GUI
                counterpart to `fim run --study <id>` (`fim.cli`); see
                `20260917-claude-sonnet-5-run-study-experiment-workflow-
                ergonomics.md` (`selby/restricted`), item 3. Validated
                here, before anything starts, so a stale id (a Study
                deleted moments ago in another window) fails the launch
                outright rather than silently producing an unattached
                run the botanist thought they had organized.
            run_name: Configure's optional run name, written to the run's
                `metadata.json` once it finishes (or at once, for a
                reused run) — the GUI counterpart to `fim run --name`.
                Blank means "no name".
            run_description: Likewise, the optional run description.

        Returns:
            A dictionary with `ok` set to `True` and the keys `isBatch`,
            `equilibrium`, `identityRecovery` and `closedForm`, once the run has
            *started* — not once it finishes; the real outcome arrives via the pushed
            calls above. `isBatch` is `params.n_replicates > 1`, the
            identical "batch or scalar" toggle `_start_batch_run`'s own
            dispatch above already used — `run-view-controls.js`'s own
            `onRunClicked` reads it back to pick which running-state
            sub-view to show, since `values` alone no longer carries
            `n_replicates` (moved to Settings; Configure's own `<form>`
            never submits it). `equilibrium` is
            `_equilibrium_reference_payload`'s own result (design doc
            §6.2's predicted-equilibrium trajectory overlay);
            `identityRecovery` is
            `_identity_recovery_reference_payload`'s own result (that same
            section's closed-form recovery *curve*, a second and different
            reference overlay — see that function's own docstring); `closedForm` is
            `_closed_form_trajectory_payload`'s own result (the same
            section's closed-form $D(t)$ / $G_{ST}(t)$ curves). All three are
            `None` for a batch (never computed there — batch has no
            trajectory panel of its own to overlay onto) or for a scalar
            run whose `N`/`m`(/`mu`, for `equilibrium` and `closedForm`)
            are not all plain scalars; the page caches them client-side
            for the live trajectory panel to draw against on every
            subsequent progress tick (`webui/screens/run-view-running.js`'s
            own `setLiveEquilibriumReference`/
            `setLiveIdentityRecoveryReference`/`setLiveClosedForm`), and
            the same values are reused, not recomputed, in the eventual
            `"done"` push
            (`_drain_run_messages`). `{"ok": False, "message": ...}` if
            the form does not validate, `study_id` does not name an
            existing Study, the output directory cannot be allocated, or
            another run (plain or saved) or a sweep is already in flight
            (`_run_refusal`): the page has one running view, and the
            cancel, comparison and close state belong to the run that
            started first.
        """
        if study_id is not None:
            try:
                groups.get_study(study_id)
            except ValueError as error:
                return {"ok": False, "message": str(error)}
        run_details = RunDetails(
            run_name.strip() or None, run_description.strip() or None
        )
        job, refusal = self._admit_run()
        if refusal is not None or job is None:
            return {"ok": False, "message": refusal}
        job_id = job.job_id
        started = False
        try:
            result = self._start_claimed_run(
                values,
                study_id,
                run_details,
                job_id,
                memory_confirmed=memory_confirmed,
            )
            started = bool(result["ok"]) and not result.get("reused", False)
            if result["ok"] and not result.get("reused", False):
                result["jobId"] = job_id
                result["priority"] = job.priority
            return result
        finally:
            # Nothing started means no drain thread will ever release the
            # claim, so release it here.
            if not started:
                self._release_run_claim(job_id)

    def _start_claimed_run(
        self,
        values: dict[str, str],
        study_id: str | None,
        run_details: RunDetails,
        job_id: str,
        *,
        memory_confirmed: bool,
    ) -> dict[str, Any]:
        """Do the work of `start_run` once it holds the run claim.

        Split out of `start_run` so that every path that starts nothing,
        including an unexpected exception, releases the claim in one place.

        Args:
            values: As for `start_run`.
            study_id: An already-validated Study, or `None`.
            run_details: The run's name and description.

        Returns:
            `start_run`'s result.
        """
        values = self._merge_default_run_settings(values)
        try:
            payload = form_values_to_payload(values)
            params = SimulationParams.from_mapping(payload)
        except ValueError as error:
            return {"ok": False, "message": str(error)}
        # Remembered as `get_initial_form`'s own default for the next
        # launch only once `values` is known to round-trip through the
        # exact validation path above — never a value that failed it,
        # and never re-validated by a second, separate rule of this
        # store's own (`fim.gui.preferences`'s own top docstring).
        self._preferences = self._preferences.with_form_values(values)
        save_preferences(self._preferences_path, self._preferences)
        # Completed Run objects are the reusable GUI result now. Resolve
        # those before legacy result directories so reopening preserves the
        # lifecycle record and its pause/resume history.
        is_batch = params.n_replicates > 1
        run_id = deterministic_run_id(params)
        existing_object = object_bridge.find_completed_run(run_id, fim_version)
        existing = (
            [existing_object.directory]
            if existing_object is not None
            else groups.find_run_directories(run_id, software_version=fim_version)
        )
        if existing:
            directory = existing[0]
            _attach_finished_run_to_study(study_id, directory, run_details)
            reused = {
                "ok": True,
                "reused": True,
                "isBatch": is_batch,
                "directory": str(directory),
                "resourceKey": _run_resource_key(directory),
            }
            if existing_object is not None:
                reused["objectId"] = existing_object.object_id
            return reused
        job = self._jobs.active_job(job_id)
        assert job is not None
        memory_response = self._memory_admission_response(
            params, job.cores, confirmed=memory_confirmed
        )
        if memory_response is None:
            job.previous_version_run = next(
                iter(groups.find_stale_run_directories(run_id, fim_version)), None
            )
            if _active_window() is None:
                memory_response = {"ok": False, "message": "no active window"}
        if memory_response is not None:
            return memory_response
        try:
            saved, problem = object_bridge.save(
                values,
                name=run_details.name or "",
                description=run_details.description or "",
                study_id=study_id,
            )
        except (LifecycleError, OSError, ValueError) as error:
            return {"ok": False, "message": str(error)}
        if problem is not None:
            return {"ok": False, "message": problem}
        result = self._start_claimed_run_object(
            saved.object_id,
            job_id=job_id,
            study_id=study_id,
            run_details=run_details,
            memory_confirmed=True,
        )
        if not result["ok"] and not result.get("needsMemoryConfirmation", False):
            try:
                object_bridge.delete(saved.object_id)
            except (LifecycleError, OSError) as error:
                logger.warning(
                    "could not remove an unstarted Run object %s: %s",
                    saved.object_id,
                    error,
                )
        return result

    @staticmethod
    def _initial_vector_block_memory_bytes(params: SimulationParams) -> int:
        """Estimate Backend V's initial dense block when its shape is known."""
        if (
            params.engine_backend != "generational-vector"
            or params.initial_frequencies is not None
        ):
            return 0
        from fim.model.locus import finite_allele_capacity  # noqa: PLC0415
        from fim.model.vector_block import (  # noqa: PLC0415
            MINIMUM_WIDTH,
            estimated_block_bytes,
        )

        finite = params.mutation_model == "finite_alleles"
        if finite:
            width = max(finite_allele_capacity(locus.length) for locus in params.loci)
        else:
            target_width = 2 * params.initial_allele_count
            width = max(
                MINIMUM_WIDTH,
                1 << (target_width - 1).bit_length(),
            )
        return estimated_block_bytes(len(params.loci), params.d, width, finite=finite)

    def _memory_admission_response(
        self,
        params: SimulationParams,
        cores: int,
        *,
        confirmed: bool,
    ) -> dict[str, Any] | None:
        """Ask before starting a job whose estimate would cross the reserve."""
        if confirmed:
            return None
        try:
            reading = jobs.read_memory()
            reserve = jobs.memory_reserve_bytes(
                reading.total_bytes,
                self._preferences.memory_reserve_mode,
                self._preferences.memory_reserve_value,
            )
        except (jobs.MemoryReadError, ValueError) as error:
            return {"ok": False, "message": str(error)}
        estimate = jobs.estimate_job_memory_bytes(
            cores,
            jobs.child_memory_estimate_bytes(self._jobs.active_jobs()),
            self._initial_vector_block_memory_bytes(params),
        )
        if reading.available_bytes - estimate >= reserve:
            return None

        def gibibytes(value: int) -> str:
            return f"{value / jobs.GIB_BYTES:.1f} GiB"

        return {
            "ok": False,
            "needsMemoryConfirmation": True,
            "availableMemoryBytes": reading.available_bytes,
            "estimatedJobMemoryBytes": estimate,
            "reservedMemoryBytes": reserve,
            "message": (
                f"Available memory is {gibibytes(reading.available_bytes)}. "
                f"This job is estimated to use {gibibytes(estimate)}, and "
                f"your reserve is {gibibytes(reserve)}. Starting may use "
                "memory you chose to keep free. Start anyway?"
            ),
        }

    def _worker_budget(self) -> int:
        """Return the user-adjusted worker budget for newly admitted jobs."""
        return jobs.worker_capacity(
            jobs.usable_core_count(),
            self._preferences.reserved_cores,
            self._preferences.reserved_cores_percent,
        )

    def _remaining_worker_cores(self) -> int:
        """Return currently unreserved worker capacity."""
        return self._jobs.available_cores(self._worker_budget())

    def _admit_run(
        self,
        *,
        cores: int = 1,
        kind: jobs.JobKind = "run",
        object_id: str | None = None,
    ) -> tuple[jobs.JobRecord | None, str | None]:
        """Atomically reserve a run's worker cost, or explain the refusal."""
        if not self._jobs.active_jobs():
            if self._sweep_cancel_event is not None:
                return None, "a sweep is running; wait for it or cancel it first"
            if self._run_in_flight:
                return (
                    None,
                    "a run is in progress; wait for it to finish or cancel it first",
                )
        capacity = self._worker_budget()
        record, remaining = self._jobs.admit(
            kind,
            cores,
            capacity,
            object_id=object_id,
            priority=self._preferences.run_priority,
        )
        if record is not None:
            self._refresh_legacy_job_state()
            return record, None
        if object_id is not None and any(
            job.request.get("object_id") == object_id
            for job in self._jobs.active_jobs()
        ):
            return None, "this saved run is already active"
        return None, self._capacity_refusal(cores, remaining)

    def _release_run_claim(
        self, job_id: str | None = None, *, retain_snapshot: bool = False
    ) -> None:
        """Release one run's capacity after its terminal events are delivered."""
        job_id = job_id or self._job_id
        if job_id is None:
            return
        record = self._jobs.release(job_id)
        if record is None:
            return
        self._refresh_legacy_job_state()
        reservation = record.output_reservation
        if reservation is not None:
            try:
                reservation.rmdir()
            except FileNotFoundError:
                pass
            except OSError as error:
                logger.warning(
                    "could not remove output directory reservation %s: %s",
                    reservation,
                    error,
                )
        if not retain_snapshot:
            self._jobs.forget(job_id)

    def _admit_sweep(self, cores: int) -> tuple[jobs.JobRecord | None, str | None]:
        """Atomically reserve a sweep's worker cost."""
        if not self._jobs.active_jobs():
            if self._sweep_cancel_event is not None:
                return None, "a sweep is already running"
            if self._run_in_flight:
                return None, "a run is in progress; wait for it to finish first"
        capacity = self._worker_budget()
        record, remaining = self._jobs.admit(
            "sweep", cores, capacity, priority=self._preferences.run_priority
        )
        if record is not None:
            record.cancel_event = threading.Event()
            self._refresh_legacy_job_state()
            return record, None
        return None, self._capacity_refusal(cores, remaining)

    def _release_sweep_claim(
        self, job_id: str | None = None, *, retain_snapshot: bool = False
    ) -> None:
        """Release one sweep's capacity after its terminal event is delivered."""
        job_id = job_id or self._job_id
        if job_id is None:
            return
        self._jobs.release(job_id)
        self._refresh_legacy_job_state()
        if not retain_snapshot:
            self._jobs.forget(job_id)

    def _claim_run(self) -> str | None:
        """Compatibility wrapper for tests of the pre-budget single claim."""
        _, refusal = self._admit_run()
        return refusal

    def _claim_sweep(self) -> str | None:
        """Compatibility wrapper for tests of the pre-budget single claim."""
        _, refusal = self._admit_sweep(1)
        return refusal

    def _refresh_legacy_job_state(self) -> None:
        """Keep legacy single-job fields aligned while bridges migrate to ids."""
        active = self._jobs.active_jobs()
        self._job_id = active[-1].job_id if active else None
        self._run_in_flight = any(job.kind != "sweep" for job in active)
        self._sweep_cancel_event = next(
            (job.cancel_event for job in reversed(active) if job.kind == "sweep"),
            None,
        )
        self._sweep_study_id = next(
            (job.study_id for job in reversed(active) if job.kind == "sweep"),
            None,
        )
        self._active_object_id = next(
            (
                job.active_object_id
                for job in reversed(active)
                if job.active_object_id is not None
            ),
            None,
        )
        self._cancel_event = next(
            (
                job.cancel_event
                for job in reversed(active)
                if job.kind != "sweep" and job.cancel_event is not None
            ),
            None,
        )
        self._object_worker = next(
            (job.child for job in reversed(active) if job.child is not None), None
        )
        self._object_supervisor = next(
            (
                job.supervisor
                for job in reversed(active)
                if job.child is not None and job.supervisor is not None
            ),
            None,
        )
        self._drain_thread = next(
            (job.drain for job in reversed(active) if job.drain is not None), None
        )
        self._sweep_thread = next(
            (job.supervisor for job in reversed(active) if job.kind == "sweep"),
            self._sweep_thread,
        )
        self._live_deme_pair = next(
            (job.live_deme_pair for job in reversed(active) if job.kind != "sweep"),
            None,
        )

    def _capacity_refusal(self, requested: int, remaining: int) -> str:
        """Explain why a request cannot fit without changing active jobs."""
        owners = [
            job.active_object_id or job.study_id or job.job_id[:8]
            for job in self._jobs.active_jobs()
        ]
        owner_text = f" Active work: {', '.join(owners)}." if owners else ""
        return (
            f"this job needs {requested} worker slot(s), but only {remaining} "
            f"remain in the current budget.{owner_text} Save for later, wait "
            "for capacity, or reduce points at once for a sweep."
        )

    def _run_refusal(self) -> str | None:
        """Return why a one-slot run cannot start now."""
        if not self._jobs.active_jobs():
            if self._sweep_cancel_event is not None:
                return "a sweep is running; wait for it or cancel it first"
            if self._run_in_flight:
                return "a run is in progress; wait for it to finish or cancel it first"
        remaining = self._remaining_worker_cores()
        return None if remaining >= 1 else self._capacity_refusal(1, remaining)

    @_log_bridge_call
    def can_start_run(self) -> dict[str, Any]:
        """Say whether a run could start now, without starting one.

        The page asks before it changes anything on screen: entering the
        running view resets the live graphs, so a start that `start_run`
        then refused would wipe the view of the run still in flight.

        Returns:
            `{"ok": True}`, or `{"ok": False, "message": ...}` with the
            reason `start_run` or `start_run_object` would give.
        """
        refusal = self._run_refusal()
        if refusal is not None:
            return {"ok": False, "message": refusal}
        return {"ok": True}

    @_log_bridge_call
    def get_job_snapshot(self, job_id: str) -> dict[str, Any]:
        """Return a retained job's view level and latest addressed event.

        Args:
            job_id: A job still retained for its open document.

        Returns:
            The current view level, sequence, and latest event snapshot;
            a refusal if `job_id` is unknown or its document has closed.
        """
        snapshot = self._jobs.snapshot(job_id)
        if snapshot is None:
            return {"ok": False, "message": "no such job"}
        return {
            "ok": True,
            "jobId": job_id,
            **snapshot,
        }

    @_log_bridge_call
    def close_job_document(self, job_id: str) -> dict[str, Any]:
        """Release a finished job's snapshot after its document closes."""
        if self._jobs.snapshot(job_id) is None:
            return {"ok": False, "message": "no such job"}
        if self._jobs.active_job(job_id) is not None:
            return {"ok": False, "message": "job is still active"}
        self._jobs.forget(job_id)
        return {"ok": True}

    @_log_bridge_call
    def set_job_view(self, job_id: str, level: str) -> dict[str, Any]:
        """Set an active job's rendering level and return its latest snapshot."""
        if level not in ("full", "summary"):
            return {"ok": False, "message": "view level must be full or summary"}
        if not self._jobs.set_view_level(job_id, cast("jobs.ViewLevel", level)):
            return {"ok": False, "message": "no such job"}
        return self.get_job_snapshot(job_id)

    def _start_scalar_run(
        self,
        params: SimulationParams,
        output_directory: Path,
        study_id: str | None = None,
        run_details: RunDetails | None = None,
    ) -> dict[str, Any]:
        """The `n_replicates == 1` half of `start_run` (`fim.gui.runner`, unchanged)."""
        # Checked before starting anything with a side effect (`_active_
        # window`'s own docstring): a run started with no window left to
        # report to would run to completion with nobody ever draining
        # its message queue — an orphaned background thread and an
        # output directory nobody's UI ever shows, worse than simply
        # declining up front.
        window = _active_window()
        if window is None:
            return {"ok": False, "message": "no active window"}
        message_queue: queue.Queue[runner.RunMessage] = queue.Queue()
        cancel_event = threading.Event()
        job_id = self._job_id
        assert job_id is not None  # `_claim_run` always mints it first
        try:
            self._run_worker = runner.start_run(
                params,
                output_directory,
                message_queue,
                cancel_event,
                pairwise_max_demes=self._preferences.pairwise_max_demes,
                view_level=lambda: self._jobs.view_level(job_id),
            )
        except FileExistsError as error:
            logger.warning("scalar run failed to start: %s", error)
            return {"ok": False, "message": str(error)}
        logger.info("scalar run starting: %s", output_directory)
        self._cancel_event = cancel_event
        # A fresh run never inherits a previous run's own live pair
        # selection — the same "never left showing stale state from
        # whichever screen used it last" reasoning `animation.js`'s own
        # `showAnimation` documents for its identical selector.
        self._live_deme_pair = None
        if self._on_run_started is not None:
            self._on_run_started()
        # The trajectory panel's own predicted-equilibrium overlay (design
        # doc §6.2, `_equilibrium_reference_payload`'s own docstring), and
        # its own separate identity-recovery curve overlay (`_identity_
        # recovery_reference_payload`'s own docstring): both computed
        # once, here, before the run's own background thread even starts,
        # and handed to both that thread (for the "done" push, below) and
        # this method's own immediate return (for the live page to cache
        # and draw on every progress tick while the run is still going) —
        # one shared computation each, not a second one for each of the
        # two places either is needed.
        equilibrium = _equilibrium_reference_payload(params, FULL_PRECISION_DIGITS)
        identity_recovery = _identity_recovery_reference_payload(params)
        # The closed-form D(t)/G_ST(t) curves (`_closed_form_trajectory_
        # payload`'s own docstring), computed once for the same two uses.
        closed_form = _closed_form_trajectory_payload(params)
        self._run_in_flight = True
        self._comparison_target = (output_directory, window)
        self._drain_thread = threading.Thread(
            target=self._drain_then_release,
            args=(
                _drain_run_messages,
                window,
                message_queue,
                params.max_generations,
                params.d,
                output_directory,
                self._significant_digits,
                self.get_live_deme_pair,
                self._on_message,
                equilibrium,
                identity_recovery,
                closed_form,
                study_id,
                run_details,
            ),
            kwargs={
                "publisher": self._publisher,
                "job_admission": self._jobs,
                "job_id": job_id,
            },
            daemon=True,
        )
        self._drain_thread.start()
        return {
            "ok": True,
            "equilibrium": equilibrium,
            "identityRecovery": identity_recovery,
            "closedForm": closed_form,
            "convergence": _convergence_reference_payload(params),
        }

    def _drain_then_release(
        self,
        drain: Callable[..., None],
        window: _EvaluatesJs,
        *arguments: Any,
        publisher: Publisher,
        job_admission: jobs.JobAdmission,
        job_id: str,
        **keyword_arguments: Any,
    ) -> None:
        """Run a run's drain function, then mark no run as in flight.

        The drain functions return once the run reports a terminal
        message, so this is what lets `start_sweep` know a run has ended.

        `publisher`, `job_admission`, and `job_id` are shared by this
        wrapper and the drain. Remaining keyword arguments belong to the
        drain, such as the batch view-level callback.
        """
        record = self._jobs.active_job(job_id)
        previous = record.previous_version_run if record is not None else None
        target = record.comparison_target if record is not None else None
        if record is not None:
            record.previous_version_run = None
        try:
            drain(
                window,
                *arguments,
                publisher=publisher,
                job_admission=job_admission,
                job_id=job_id,
                **keyword_arguments,
            )
            if (
                previous is not None
                and target is not None
                and (target[0] / "manifest.json").is_file()
            ):
                _check_reproducibility(
                    target[1],
                    target[0],
                    previous,
                    publisher,
                    job_admission,
                    job_id,
                )
        finally:
            delivered = threading.Event()

            def release_after_finished() -> None:
                """Release the run slot after the page evaluates `finished`."""
                self._release_run_claim(job_id, retain_snapshot=True)
                delivered.set()

            _push_job_event(
                window,
                publisher,
                job_admission,
                job_id,
                "finished",
                {},
                on_delivered=release_after_finished,
            )
            delivered.wait()

    def _start_batch_run(
        self,
        params: SimulationParams,
        output_directory: Path,
        values: dict[str, str],
        study_id: str | None = None,
        run_details: RunDetails | None = None,
    ) -> dict[str, Any]:
        """The `n_replicates > 1` half of `start_run`.

        See `fim.gui.batch_runner` and `doc/fim-gui-design.md` §7.2.
        """
        # See `_start_scalar_run`'s identical check for why this comes
        # first, before any side effect.
        window = _active_window()
        if window is None:
            return {"ok": False, "message": "no active window"}
        max_workers = _parse_max_workers(values.get("max_workers", ""))
        run_id = deterministic_run_id(params)
        message_queue: queue.Queue[batch_runner.BatchMessage] = queue.Queue()
        cancel_event = threading.Event()
        try:
            self._run_worker = batch_runner.start_batch_run(
                params,
                output_directory,
                message_queue,
                cancel_event,
                max_workers=max_workers,
                pairwise_max_demes=self._preferences.pairwise_max_demes,
            )
        except (FileExistsError, ValueError) as error:
            logger.warning("batch run failed to start: %s", error)
            return {"ok": False, "message": str(error)}
        logger.info(
            "batch run starting: %s (n_replicates=%d, max_workers=%s)",
            output_directory,
            params.n_replicates,
            max_workers,
        )
        self._cancel_event = cancel_event
        # See `_start_scalar_run`'s identical reset for why.
        self._live_deme_pair = None
        if self._on_run_started is not None:
            self._on_run_started()
        self._run_in_flight = True
        self._comparison_target = (output_directory, window)
        job_id = self._job_id
        assert job_id is not None  # `_claim_run` always mints it first
        self._drain_thread = threading.Thread(
            target=self._drain_then_release,
            args=(
                _drain_batch_messages,
                window,
                message_queue,
                params,
                run_id,
                output_directory,
                self._significant_digits,
                self.get_live_deme_pair,
                self._on_message,
                self._on_batch_progress,
                study_id,
                run_details,
            ),
            kwargs={
                "publisher": self._publisher,
                "job_admission": self._jobs,
                "job_id": job_id,
                "view_level": lambda: self._jobs.view_level(job_id),
            },
            daemon=True,
        )
        self._drain_thread.start()
        return {"ok": True}

    @_log_bridge_call
    def cancel_run(self, job_id: str | None = None) -> None:
        """Request cancellation of one run, identified by its owning document.

        A no-op if no run is currently in flight — mirrors `GuiProgress
        Store.write_generation`'s own tolerance of a `cancel_event` that
        was never going to matter, rather than raising for a Cancel click
        that arrives a moment after the run already finished on its own.
        """
        record = self._active_run_record(job_id)
        if record is None:
            return
        if record.cancel_event is not None:
            record.cancel_event.set()
        if record.active_object_id is not None:
            with contextlib.suppress(LifecycleError):
                object_bridge.cancel(record.active_object_id)

    @_log_bridge_call
    def pause_run(self, job_id: str | None = None) -> dict[str, Any]:
        """Ask the run now executing to checkpoint and pause.

        GUI-started runs are Run objects, so both new and saved runs can
        resume from the checkpoint. The worker acknowledges with a pushed
        `fim.onRunPaused(generation)`.

        Returns:
            `{"ok": True}`, or `{"ok": False, "message": ...}`.
        """
        record = self._active_run_record(job_id)
        object_id = record.active_object_id if record is not None else None
        if object_id is None:
            return {"ok": False, "message": "only a saved run can pause"}
        try:
            object_bridge.pause(object_id)
        except LifecycleError as error:
            return {"ok": False, "message": str(error)}
        return {"ok": True}

    @_log_bridge_call
    def pause_job(self, job_id: str) -> dict[str, Any]:
        """Pause one run or stop a sweep at its next resumable point."""
        record = self._jobs.active_job(job_id)
        if record is None:
            return {"ok": False, "message": "job is no longer active"}
        if record.kind == "sweep":
            if record.cancel_event is None:
                return {"ok": False, "message": "sweep cannot be paused"}
            record.cancel_event.set()
            return {"ok": True}
        return self.pause_run(job_id)

    def _active_run_record(self, job_id: str | None) -> jobs.JobRecord | None:
        """Resolve a run by id, or only when there is exactly one active run."""
        active = tuple(
            job for job in self._jobs.active_jobs() if job.kind in ("run", "saved-run")
        )
        if job_id is not None:
            return next((job for job in active if job.job_id == job_id), None)
        return active[0] if len(active) == 1 else None

    @_log_bridge_call
    def save_run_object(
        self,
        values: dict[str, str],
        object_id: str | None = None,
        run_name: str = "",
        run_description: str = "",
    ) -> dict[str, Any]:
        """Save the form for later, as a new saved run or over an unstarted one.

        An invalid or incomplete form is saved as a Draft, which can be
        reopened and fixed later; a valid one is saved as Planned.

        Args:
            values: The same shape `start_run` accepts, valid or not.
            object_id: The saved run being edited; `None` saves a new one.
            run_name: Optional run name.
            run_description: Optional run description.

        Returns:
            `{"ok": True, "objectId", "state", "problem", "configSummary"}`
            (`problem` says why a Draft is invalid, else `None`), or `{"ok": False,
            "message": ...}`.
        """
        values = self._merge_default_run_settings(values)
        try:
            saved, problem = object_bridge.save(
                values,
                object_id=object_id or None,
                name=run_name,
                description=run_description,
            )
        except (LifecycleError, OSError) as error:
            return {"ok": False, "message": str(error)}
        return {
            "ok": True,
            "objectId": saved.object_id,
            "resourceKey": _run_resource_key(saved.directory),
            "state": saved.record.state.value,
            "problem": problem,
            "configSummary": object_bridge.row(
                saved, summarize=_saved_run_config_summary
            )["configSummary"],
        }

    @_log_bridge_call
    def list_run_objects(self) -> dict[str, Any]:
        """Return the Saved runs panel's rows (`object_bridge.list_rows`).

        Returns:
            `{"ok": True, "runs": [...], "unreadable": [...],
            "activeObjectId": ...}`, or `{"ok": False, "message": ...}`.
        """
        try:
            rows = object_bridge.list_rows(summarize=_saved_run_config_summary)
        except (LifecycleError, OSError) as error:
            return {"ok": False, "message": str(error)}
        for run in rows["runs"]:
            run["resourceKey"] = _run_resource_key(run["directory"])
        active_objects = {
            job.active_object_id
            for job in self._jobs.active_jobs()
            if job.active_object_id is not None
        }
        return {
            "ok": True,
            **rows,
            "activeObjectId": next(iter(active_objects), None)
            if len(active_objects) == 1
            else None,
            "activeObjectIds": sorted(active_objects),
        }

    @_log_bridge_call
    def open_run_object(self, object_id: str) -> dict[str, Any]:
        """Return a saved run's form values, to edit it in Configure.

        Args:
            object_id: The saved run.

        Returns:
            `{"ok": True, "values", "name", "description", "state",
            "objectId", "editable", "configSummary", "identicalToSource",
            "runSettings",
            "runSettingDifferences"}` (the last two as `load_yaml`), or
            `{"ok": False, "message": ...}`.
        """
        try:
            run_object = read_run_object(object_id)
        except (LifecycleError, OSError) as error:
            return {"ok": False, "message": str(error)}
        values, problem = object_bridge.form_values(run_object)
        if values is None:
            return {"ok": False, "message": f"cannot open this saved run: {problem}"}
        row = object_bridge.row(run_object, summarize=_saved_run_config_summary)
        return {
            "ok": True,
            "values": values,
            "configSummary": row["configSummary"],
            "name": run_object.labels.name,
            "description": run_object.labels.description,
            "state": row["state"],
            "objectId": object_id,
            "resourceKey": _run_resource_key(run_object.directory),
            "editable": row["actions"]["edit"],
            "identicalToSource": row["identicalToSource"],
            **self._loaded_run_settings(values),
        }

    @_log_bridge_call
    def get_run_object_start_source(
        self, object_id: str, values: dict[str, str] | None = None
    ) -> dict[str, Any]:
        """Check a saved copy against its source immediately before starting.

        Args:
            object_id: The saved copy being started or edited.
            values: Unsaved form values, or None to check the saved settings.

        Returns:
            Source display information in `identicalToSource`, the stopped
            run the saved settings could continue from in `continueFrom`
            (None while checking unsaved form values), or an error.
        """
        try:
            run_object = read_run_object(object_id)
            source = object_bridge.identical_source(
                run_object,
                summarize=_saved_run_config_summary,
                values=None
                if values is None
                else self._merge_default_run_settings(values),
            )
            continue_from = (
                object_bridge.continuation_source(run_object)
                if values is None
                else None
            )
        except (LifecycleError, OSError) as error:
            return {"ok": False, "message": str(error)}
        return {
            "ok": True,
            "identicalToSource": source,
            "continueFrom": continue_from,
        }

    @_log_bridge_call
    def adopt_run_object_checkpoint(
        self, object_id: str, source_id: str
    ) -> dict[str, Any]:
        """Copy a stopped run's checkpoint into a planned run with its settings.

        The planned run becomes paused at the source's checkpoint, so
        `start_run_object` then resumes it instead of starting at generation 0.

        Args:
            object_id: The planned saved run.
            source_id: The stopped run whose checkpoint is copied.

        Returns:
            `{"ok": True, "committedGeneration": ...}`, or an error.
        """
        try:
            current = read_run_object(object_id)
            adopted = adopt_checkpoint(
                object_id,
                source_id,
                expected_revision=current.record.revision,
                results=current.directory.parent.parent,
            )
        except (LifecycleError, OSError) as error:
            return {"ok": False, "message": str(error)}
        return {
            "ok": True,
            "committedGeneration": adopted.record.committed_generation,
        }

    @_log_bridge_call
    def start_run_object(
        self, object_id: str, memory_confirmed: bool = False
    ) -> dict[str, Any]:
        """Start a planned saved run, or resume a paused or stopped one.

        Pushes the same `fim.onRun*` or `fim.onBatch*` calls `start_run` does,
        plus `fim.onRunPaused(generation)`. The run's artifacts are written to
        its own object directory.

        Args:
            object_id: The saved run.

        Returns:
            `start_run`'s shape, or `{"ok": False, "message": ...}`,
            including while another run or a sweep is in flight
            (`_run_refusal`).
        """
        job, refusal = self._admit_run(kind="saved-run", object_id=object_id)
        if refusal is not None or job is None:
            return {"ok": False, "message": refusal}
        started = False
        try:
            result = self._start_claimed_run_object(
                object_id,
                job_id=job.job_id,
                memory_confirmed=memory_confirmed,
            )
            started = bool(result["ok"])
            return result
        finally:
            # As in `start_run`: no worker, so no drain thread to release it.
            if not started:
                self._release_run_claim(job.job_id)

    def _start_claimed_run_object(
        self,
        object_id: str,
        *,
        job_id: str,
        study_id: str | None = None,
        run_details: RunDetails | None = None,
        memory_confirmed: bool = False,
    ) -> dict[str, Any]:
        """Do the work of `start_run_object` once it holds the run claim.

        Args:
            object_id: The saved run.
            study_id: Study to receive the completed run, if supplied.
            run_details: Optional details to write when it completes.

        Returns:
            `start_run_object`'s result.
        """
        window = _active_window()
        if window is None:
            return {"ok": False, "message": "no active window"}
        try:
            run_object, params = object_bridge.prepare_start(object_id)
            effective_study_id = (
                study_id
                if study_id is not None
                else object_bridge.study_id_for(object_id)
            )
        except (LifecycleError, ValueError) as error:
            return {"ok": False, "message": str(error)}
        job = self._jobs.active_job(job_id)
        assert job is not None
        memory_response = self._memory_admission_response(
            params, job.cores, confirmed=memory_confirmed
        )
        if memory_response is not None:
            return memory_response
        return self._start_prepared_run_object(
            object_id=object_id,
            job_id=job_id,
            run_object=run_object,
            params=params,
            window=window,
            effective_study_id=effective_study_id,
            run_details=run_details,
        )

    def _start_prepared_run_object(
        self,
        *,
        object_id: str,
        job_id: str,
        run_object: RunObject,
        params: SimulationParams,
        window: _EvaluatesJs,
        effective_study_id: str | None,
        run_details: RunDetails | None,
    ) -> dict[str, Any]:
        """Start a validated Run object after its memory budget is accepted."""
        job = self._jobs.active_job(job_id)
        assert job is not None
        job.display_name = (run_object.labels.name or "").strip() or (
            f"Run {object_id[:8]}"
        )
        if run_details is None:
            job.previous_version_run = None
            run_details = RunDetails(
                run_object.labels.name or None,
                run_object.labels.description or None,
            )
        job.comparison_target = (run_object.directory, window)
        is_batch = params.n_replicates > 1
        job.active_object_id = object_id
        job.live_deme_pair = None
        job.study_id = effective_study_id
        self._refresh_legacy_job_state()
        run_id = run_object.record.scientific_run_id or deterministic_run_id(params)
        results_root = run_object.directory.parent.parent

        if is_batch:
            batch_queue: queue.Queue[batch_runner.BatchMessage] = queue.Queue()
            try:
                self._start_object_child(
                    object_id,
                    params,
                    run_id,
                    job_id,
                    batch_queue,
                    results=results_root,
                )
            except (OSError, RuntimeError, ValueError) as error:
                return {"ok": False, "message": str(error)}
            logger.info("saved batch run starting: %s", object_id)
            drain_thread = threading.Thread(
                target=self._drain_then_release,
                args=(
                    _drain_batch_messages,
                    window,
                    batch_queue,
                    params,
                    run_id,
                    run_object.directory,
                    self._significant_digits,
                    lambda: self.get_live_deme_pair(job_id),
                    self._on_message,
                    self._on_batch_progress,
                ),
                kwargs={
                    "publisher": self._publisher,
                    "job_admission": self._jobs,
                    "job_id": job_id,
                    "view_level": lambda: self._jobs.view_level(job_id),
                    "study_id": effective_study_id,
                    "run_details": run_details,
                },
                daemon=True,
            )
            job.drain = drain_thread
            self._refresh_legacy_job_state()
            drain_thread.start()
            if self._on_run_started is not None:
                self._on_run_started()
            return {
                "ok": True,
                "isBatch": True,
                "jobId": job_id,
                "priority": job.priority,
                "objectId": object_id,
                "resourceKey": _run_resource_key(run_object.directory),
                "name": run_object.labels.name,
                "equilibrium": None,
                "identityRecovery": None,
                "closedForm": None,
                "convergence": None,
            }

        message_queue: queue.Queue[runner.RunMessage] = queue.Queue()
        equilibrium = _equilibrium_reference_payload(params, FULL_PRECISION_DIGITS)
        identity_recovery = _identity_recovery_reference_payload(params)
        closed_form = _closed_form_trajectory_payload(params)
        try:
            self._start_object_child(
                object_id,
                params,
                run_id,
                job_id,
                message_queue,
                results=results_root,
            )
        except (OSError, RuntimeError, ValueError) as error:
            return {"ok": False, "message": str(error)}
        logger.info("saved run starting: %s", object_id)
        drain_thread = threading.Thread(
            target=self._drain_then_release,
            args=(
                _drain_run_messages,
                window,
                message_queue,
                params.max_generations,
                params.d,
                run_object.directory,
                self._significant_digits,
                lambda: self.get_live_deme_pair(job_id),
                self._on_message,
                equilibrium,
                identity_recovery,
                closed_form,
            ),
            kwargs={
                "publisher": self._publisher,
                "job_admission": self._jobs,
                "job_id": job_id,
                "study_id": effective_study_id,
                "run_details": run_details,
            },
            daemon=True,
        )
        job.drain = drain_thread
        self._refresh_legacy_job_state()
        drain_thread.start()
        if self._on_run_started is not None:
            self._on_run_started()
        return {
            "ok": True,
            "isBatch": False,
            "jobId": job_id,
            "priority": job.priority,
            "objectId": object_id,
            "resourceKey": _run_resource_key(run_object.directory),
            "name": run_object.labels.name,
            "equilibrium": equilibrium,
            "identityRecovery": identity_recovery,
            "closedForm": closed_form,
            "convergence": _convergence_reference_payload(params),
        }

    def _start_object_child(
        self,
        object_id: str,
        params: SimulationParams,
        run_id: str,
        job_id: str,
        destination: queue.Queue[Any],
        *,
        results: Path,
    ) -> None:
        """Start and supervise one saved-run child process."""
        record = self._jobs.active_job(job_id)
        assert record is not None
        child = jobs.start_child_job(
            object_id,
            results=results,
            pairwise_max_demes=self._preferences.pairwise_max_demes,
            priority=record.priority,
        )
        record.child = child
        self._object_worker = child

        def adapt_message(message: Any) -> Any:
            """Render child progress at this job's current view level."""
            if message[0] != "progress":
                return message
            return runner.progress_message(
                message[6],
                message[1],
                params,
                run_id,
                view_level=self._jobs.view_level(job_id),
            )

        def unexpected_exit(exit_code: int | None) -> tuple[str, str]:
            """Persist a crash as failed and provide the page's terminal message."""
            message = (
                "worker process exited without a terminal result "
                f"(exit code {exit_code})"
            )
            try:
                failed = object_bridge.fail_worker(object_id, message, results=results)
                if failed.record.last_error is not None:
                    message = failed.record.last_error.message
            except (LifecycleError, OSError, ValueError) as error:
                logger.error(
                    "could not record GUI worker failure for %s: %s",
                    object_id,
                    error,
                )
                message = f"{message}; recording the failure also failed: {error}"
            return ("error", message)

        supervisor = threading.Thread(
            target=jobs.forward_child_messages,
            args=(child, destination),
            kwargs={
                "on_message": adapt_message,
                "on_exit": unexpected_exit,
            },
            name=f"fim-gui-supervisor-{object_id}",
            daemon=True,
        )
        record.supervisor = supervisor
        self._object_supervisor = supervisor
        supervisor.start()

    @_log_bridge_call
    def cancel_run_object(self, object_id: str) -> dict[str, Any]:
        """Cancel a saved run that is not executing in this window, keeping its data.

        Args:
            object_id: The saved run.

        Returns:
            `{"ok": True, "state": ...}`, or `{"ok": False, "message": ...}`.
        """
        try:
            state = object_bridge.cancel(object_id)
        except (LifecycleError, OSError) as error:
            return {"ok": False, "message": str(error)}
        return {"ok": True, "state": state}

    @_log_bridge_call
    def kill_run_object(self, object_id: str) -> dict[str, Any]:
        """Kill a saved run's worker at once, discarding uncommitted work.

        The run becomes `failed`, which Delete accepts. A worker this
        window started reports the exit to its own tab as usual.

        Args:
            object_id: The saved run.

        Returns:
            `{"ok": True, "state": ...}`, or `{"ok": False, "message": ...}`.
        """
        try:
            state = object_bridge.kill(object_id)
        except (LifecycleError, OSError) as error:
            return {"ok": False, "message": str(error)}
        return {"ok": True, "state": state}

    @_log_bridge_call
    def clone_run_object(self, object_id: str) -> dict[str, Any]:
        """Clone a saved run into a new object with the same configuration.

        Args:
            object_id: The saved run to clone.

        Returns:
            `{"ok": True, "objectId": ...}`, or `{"ok": False, "message": ...}`.
        """
        try:
            cloned = object_bridge.clone(object_id)
        except (LifecycleError, OSError, ValueError) as error:
            return {"ok": False, "message": str(error)}
        return {
            "ok": True,
            "objectId": cloned.object_id,
            "state": cloned.record.state.value,
        }

    @_log_bridge_call
    def delete_run_object(self, object_id: str) -> dict[str, Any]:
        """Delete a saved run that is not executing, and all of its data.

        Args:
            object_id: The saved run.

        Returns:
            `{"ok": True}`, or `{"ok": False, "message": ...}`.
        """
        try:
            object_bridge.delete(object_id)
        except (LifecycleError, OSError) as error:
            return {"ok": False, "message": str(error)}
        return {"ok": True}

    def stop_active_work(
        self, timeout: float, *, wait_for_saved_run: bool = True
    ) -> None:
        """Stop active work and optionally wait for a saved-run child.

        Called after the window closes, so closing never leaves a worker
        thread to hold the process open until the deadman fires: a saved
        run checkpoints and pauses (and resumes later), a run, batch, or
        sweep is cancelled. A saved-run child receives the pause request
        and lifeline EOF but is not joined; its next safe point checkpoints
        and pauses after the GUI exits. In-process workers that miss the
        bound are logged, and the deadman still ends the process.

        `_drain_thread` is joined before the publisher is ever told to
        stop accepting (`self._drain_thread`'s own comment in `__init__`
        has the full reason): only once it has actually returned has its
        own terminal push already been delivered (`_publish_and_wait`),
        so the publisher's backlog is, by then, at most whatever a
        sweep's own thread had already queued, never still growing.

        Args:
            timeout: Longest total wait for the workers, in seconds.
            wait_for_saved_run: Wait for the saved-run child and its
                publishers; false at application shutdown, where its
                pause request and lifeline EOF must not delay quitting.
        """
        self._request_stop_active_work()
        deadline = time.monotonic() + timeout
        active_jobs = self._jobs.active_jobs()
        if active_jobs:
            for job in active_jobs:
                self._wait_for_job_shutdown(job, deadline, wait_for_saved_run)
        else:
            self._wait_for_legacy_shutdown(deadline, wait_for_saved_run)
        if not self._publisher.stop(max(0.0, deadline - time.monotonic())):
            logger.warning("publisher did not finish its backlog before exit")

    def _wait_for_job_shutdown(
        self, job: jobs.JobRecord, deadline: float, wait_for_saved_run: bool
    ) -> None:
        """Wait for one registered job's workers within the shared deadline."""
        if job.child is not None and wait_for_saved_run:
            _join_shutdown_worker(job.child, "saved run", deadline, job.job_id)
        elif job.child is not None:
            logger.debug(
                "saved run child will pause after GUI exit: %s",
                job.active_object_id,
            )
        job_workers = (
            ("worker", job.worker),
            ("sweep", job.supervisor if job.kind == "sweep" else None),
            ("saved run supervisor", job.supervisor if job.child else None),
            ("drain", job.drain),
        )
        for label, worker in job_workers:
            if worker is not None:
                _join_shutdown_worker(worker, label, deadline, job.job_id)

    def _wait_for_legacy_shutdown(
        self, deadline: float, wait_for_saved_run: bool
    ) -> None:
        """Wait for pre-registry workers while legacy paths remain supported."""
        if self._object_worker is not None and wait_for_saved_run:
            _join_shutdown_worker(self._object_worker, "saved run", deadline)
        workers = (
            ("run", self._run_worker),
            ("sweep", self._sweep_thread),
            ("saved run supervisor", self._object_supervisor),
            ("drain", self._drain_thread),
        )
        for label, worker in workers:
            if worker is not None:
                _join_shutdown_worker(worker, label, deadline)
        if self._object_worker is not None and not wait_for_saved_run:
            logger.debug(
                "saved run child will pause after GUI exit: %s",
                self._active_object_id,
            )

    def on_window_closing(self, window: _EvaluatesJs) -> bool:
        """Decide a close the user started: let it go, or ask first.

        The `events.closing` subscriber (`create_window`) calls this on the
        platform's UI thread, so it only decides and returns. When edits or
        running work would be lost, the close is vetoed and the page is
        asked to show its dialog from a helper thread; the dialog's answer
        arrives through `finish_close`.

        Args:
            window: The window being closed.

        Returns:
            `True` to let the close proceed, `False` to veto it.
        """
        if self._close_gate.closing:
            return True
        if not self.close_needs_confirmation():
            self._close_gate.closing = True
            return True
        self._ask_page_to_confirm_close(window)
        return False

    def request_close(self) -> None:
        """Close the window the way its close button does (the Quit menu item)."""
        window = _active_window()
        if window is None:
            return
        if self._close_gate.closing or not self.close_needs_confirmation():
            window.destroy()
            return
        self._ask_page_to_confirm_close(window)

    def close_needs_confirmation(self) -> bool:
        """Return whether closing now would lose edits or interrupt work."""
        return any(self._close_requirements().values())

    def _close_requirements(self) -> dict[str, Any]:
        """Return the documents and active job affected by closing."""
        active_jobs = self._jobs.active_jobs()
        jobs_payload = [
            {
                "kind": (
                    "saved run"
                    if job.kind == "saved-run" or job.active_object_id is not None
                    else job.kind
                ),
                "id": job.active_object_id or job.study_id or job.job_id,
                "jobId": job.job_id,
            }
            for job in active_jobs
        ]
        if not jobs_payload and self._sweep_cancel_event is not None:
            jobs_payload.append(
                {
                    "kind": "sweep",
                    "id": self._sweep_study_id or self._job_id or "unknown",
                    "jobId": self._job_id or "unknown",
                }
            )
        elif not jobs_payload and self._active_object_id is not None:
            jobs_payload.append(
                {
                    "kind": "saved run",
                    "id": self._active_object_id,
                    "jobId": self._job_id or "unknown",
                }
            )
        elif not jobs_payload and self._run_in_flight:
            jobs_payload.append(
                {
                    "kind": "saved run" if self._active_object_id else "run",
                    "id": self._active_object_id or self._job_id or "unknown",
                    "jobId": self._job_id or "unknown",
                }
            )
        saved_run = any(
            job["kind"] in ("saved-run", "saved run") for job in jobs_payload
        )
        run = any(job["kind"] == "run" for job in jobs_payload)
        sweep = any(job["kind"] == "sweep" for job in jobs_payload)
        return {
            "unsavedEdits": (
                self._close_gate.unsaved_edits or bool(self._close_gate.dirty_documents)
            ),
            "savedRun": saved_run,
            "run": run,
            "sweep": sweep,
            "dirtyDocuments": [
                dict(document) for document in self._close_gate.dirty_documents
            ],
            "activeJob": jobs_payload[0] if len(jobs_payload) == 1 else None,
            "activeJobs": jobs_payload,
        }

    def _ask_page_to_confirm_close(self, window: _EvaluatesJs) -> None:
        """Have the page show the close dialog; close anyway if it cannot.

        Runs on a helper thread because `evaluate_js` must not be called on
        the UI thread that is waiting for the veto. The call into the page
        is deferred with `setTimeout`, like the menu's (`_build_menu`):
        invoking an `async` page function directly as the `evaluate_js`
        expression starves the promises it awaits.
        """

        def ask() -> None:
            try:
                ready = window.evaluate_js(
                    "typeof window.fim === 'object'"
                    " && typeof window.fim.confirmClose === 'function'"
                )
                if ready:
                    window.evaluate_js(
                        "setTimeout(() => window.fim.confirmClose(), 0);"
                    )
                    return
            except Exception:
                logger.warning("could not ask the page to confirm close", exc_info=True)
            # A window nobody can close is worse than losing the question.
            logger.warning("close dialog unavailable; closing without it")
            destroy = getattr(window, "destroy", None)
            if destroy is not None:
                destroy()

        threading.Thread(target=ask, name="fim-confirm-close", daemon=True).start()

    def _request_stop_active_work(self) -> None:
        """Pause saved runs and cancel every other active job."""
        active_jobs = self._jobs.active_jobs()
        if not active_jobs:
            object_id = self._active_object_id
            if object_id is not None:
                with contextlib.suppress(LifecycleError, OSError):
                    object_bridge.pause(object_id)
                if self._object_worker is not None:
                    self._object_worker.close_lifeline()
            elif self._cancel_event is not None:
                self._cancel_event.set()
            if self._sweep_cancel_event is not None:
                self._sweep_cancel_event.set()
            return
        for job in active_jobs:
            if job.active_object_id is not None:
                with contextlib.suppress(LifecycleError, OSError):
                    object_bridge.pause(job.active_object_id)
                if job.child is not None:
                    job.child.close_lifeline()
            elif job.cancel_event is not None:
                job.cancel_event.set()

    @_log_bridge_call
    def close_requirements(self) -> dict[str, Any]:
        """Return what closing the window now would affect, for its dialog.

        Returns:
            `{"ok": True, "unsavedEdits", "savedRun", "run", "sweep",
            "dirtyDocuments", "activeJob"}`. The first four values describe
            the close requirements; `dirtyDocuments` identifies every
            unsaved document and `activeJob` identifies the work affected.
        """
        return {"ok": True, **self._close_requirements()}

    @_log_bridge_call
    def finish_close(self) -> dict[str, Any]:
        """Close the window once the user has answered the close dialog.

        Asks running work to stop at once (a saved run pauses at a
        checkpoint), so that overlaps with the window closing, then closes
        the window from a helper thread so this call can return first.

        Returns:
            `{"ok": True}`, or `{"ok": False, "message": ...}`.
        """
        window = _active_window()
        if window is None:
            return {"ok": False, "message": "no active window"}
        self._request_stop_active_work()
        threading.Thread(
            target=window.destroy, name="fim-finish-close", daemon=True
        ).start()
        return {"ok": True}

    @_log_bridge_call
    def report_unsaved_edits(
        self,
        unsaved: bool,
        dirty_documents: object | None = None,
    ) -> dict[str, Any]:
        """Record the page's unsaved-document summary for the close dialog.

        The boolean remains supported for callers that report only aggregate
        state. The web page also sends the document IDs and labels so closing
        from Home can name every dirty document, including hidden ones.

        Args:
            unsaved: Whether at least one document has changes that are not
                saved.
            dirty_documents: Optional page-provided document summaries.

        Returns:
            `{"ok": True}` or a validation error.
        """
        checked: list[dict[str, str]] | None = None
        if dirty_documents is not None:
            if not isinstance(dirty_documents, list):
                return {
                    "ok": False,
                    "message": "dirty_documents must be a list",
                }
            validated_documents: list[dict[str, str]] = []
            seen_ids: set[str] = set()
            for document in dirty_documents:
                if (
                    not isinstance(document, dict)
                    or set(document) != {"tabId", "label"}
                    or not all(
                        isinstance(document[key], str) and document[key].strip()
                        for key in ("tabId", "label")
                    )
                ):
                    return {
                        "ok": False,
                        "message": "each dirty document needs a tabId and label",
                    }
                tab_id = document["tabId"]
                if tab_id in seen_ids:
                    return {
                        "ok": False,
                        "message": "dirty document IDs must be unique",
                    }
                seen_ids.add(tab_id)
                validated_documents.append(
                    {"tabId": tab_id, "label": document["label"].strip()}
                )
            if bool(unsaved) != bool(validated_documents):
                return {
                    "ok": False,
                    "message": "unsaved must match the dirty document list",
                }
            checked = validated_documents
        self._close_gate.unsaved_edits = bool(unsaved)
        if checked is not None:
            self._close_gate.dirty_documents = checked
        return {"ok": True}

    @_log_bridge_call
    def open_output_folder(self, path: str) -> None:
        """Reveal a completed run's output directory in the OS file browser.

        Args:
            path: The directory to reveal — the page's own copy of the
                `outputDirectory` `onRunDone` last pushed it, not state
                this bridge tracks itself (`doc/fim-gui-design.md` §4.2:
                nothing about an already-shown completed run needs
                `Api` to remember which run it was showing).
        """
        self._open_folder(Path(path))

    def _starter_form_values_for_this_session(self) -> dict[str, str]:
        """`starter_form_values`, overlaid with any saved Settings defaults.

        The default ploidy is validated with the starter model (falling
        back to the true starter values if it no longer validates, the
        same policy `get_initial_form` applies to a stale `form_values`
        restore, below). The run defaults are then laid over the result
        as `get_default_run_settings` returns them — each already valid
        on its own — and are *not* re-validated against the starter
        model: a default that model cannot use (`generational-vector`
        with a stochastic-migration model) is the user's real
        choice, reported when the form is validated or run, and
        discarding it here would silently drop the ploidy too.
        """
        try:
            values = starter_form_values(overrides=self._starter_overrides())
        except ValueError:
            values = starter_form_values()
        return self._with_default_run_settings(values)

    def _starter_overrides(self) -> dict[str, str]:
        """Saved Settings that seed a *fresh* form's model fields: the default ploidy.

        The ploidy is kept out of `default_run_settings` on purpose (see
        `GuiPreferences.default_ploidy`): those are merged into every
        submission, which would overwrite a ploidy chosen for one run.
        The run defaults themselves are laid over separately
        (`_with_default_run_settings`), since they are validated on
        their own rather than with the starter model.
        """
        # Always applied, blank included: a blank default is the botanist's
        # own "Ask me each time" choice and must blank the starter's ploidy.
        return {"ploidy": self._preferences.default_ploidy}

    def _with_default_run_settings(self, values: Mapping[str, str]) -> dict[str, str]:
        """Return form values with every run-default field set from Settings.

        Args:
            values: Complete form values.

        Returns:
            A copy of `values` whose `DEFAULT_RUN_SETTING_FIELD_NAMES`
            entries are the run defaults in force
            (`get_default_run_settings`).
        """
        defaults = self.get_default_run_settings()
        return {
            **values,
            **{key: defaults[key] for key in DEFAULT_RUN_SETTING_FIELD_NAMES},
        }

    def _merge_default_run_settings(self, values: dict[str, str]) -> dict[str, str]:
        """Fill in the run settings a submission does not carry, from Settings.

        Configure's own `<form>` has no control for `config_form.
        DEFAULT_RUN_SETTING_FIELD_NAMES`' fields, or `max_workers` —
        moved to Settings (`2026-09-16` revision). A plain form
        submission therefore carries none of them, and every bridge
        call that needs an `all_fields()`-complete values dict fills
        them in here, from whatever Settings holds *at the moment of
        this call* (`get_default_run_settings`).

        A key `values` already has is kept: that is a per-run value.
        After a configuration is loaded (`load_example`, `load_preset`,
        `load_yaml`, `load_run_configuration`), the page sends that
        configuration's own run settings with every submission
        (`webui/screens/run-settings-notice.js`), so the run uses the
        loaded values while saved Settings stay as they were.

        `track_expensive_statistics` is the one exception: it is always
        *set*, never only filled, from Settings' "Statistics shown"
        (`_track_expensive_statistics_text`). Configure has no control
        for it any more, so a value carried in by a restored form, a
        preset, a loaded YAML file or a reopened run's manifest must not
        outlive what the researcher now chooses to see.
        """
        merged = dict(values)
        for key, value in self.get_default_run_settings().items():
            merged.setdefault(key, value)
        merged["track_expensive_statistics"] = self._track_expensive_statistics_text()
        return merged

    def _track_expensive_statistics_text(self) -> str:
        """Return `track_expensive_statistics` as Settings implies it, as form text.

        `"true"` exactly when "Statistics shown" includes at least one
        expensive statistic (`fim.statistics.catalog.expensive_
        statistics_requested`): a shown one then has a real per-
        generation history on the trajectory and the scrubbed statistics
        panel, and hiding all of them spares every run their cost. Each
        launch path (a run, a batch, a sweep, a saved preset or YAML
        file) reads it through `_merge_default_run_settings`, so they all
        agree. A watched statistic is computed regardless; the engine
        always computes what it watches.
        """
        shown = self._preferences.shown_statistics
        requested = expensive_statistics_requested(
            default_shown_keys() if shown is None else shown
        )
        return "true" if requested else "false"

    def _loaded_run_settings(self, values: Mapping[str, str]) -> dict[str, Any]:
        """Describe a just-loaded configuration's run settings, for the page.

        Loading a configuration never changes saved Settings: its run
        settings apply to the run being configured only. This returns
        what the page needs to carry them with that run and to tell the
        user how they differ from their Settings. `max_workers` is not
        among them: it is not a `SimulationParams` field, so a
        configuration never names it, and it stays a machine setting.

        Args:
            values: Already-validated form values (`params_to_form_
                values`'s output, or an equivalently shaped saved
                preset).

        Returns:
            `{"runSettings": {...}, "runSettingDifferences": [...]}`:
            the configuration's value for each of `DEFAULT_RUN_SETTING_
            FIELD_NAMES`, and `config_form.run_setting_differences`
            against the Settings in force.
        """
        run_settings = {
            key: values[key] for key in DEFAULT_RUN_SETTING_FIELD_NAMES if key in values
        }
        return {
            "runSettings": run_settings,
            "runSettingDifferences": run_setting_differences(
                run_settings, self.get_default_run_settings()
            ),
        }

    @_log_bridge_call
    def get_run_setting_differences(
        self, values: dict[str, str]
    ) -> list[dict[str, str]]:
        """Return how a run's own run settings differ from saved Settings.

        The page asks again whenever Settings change while a loaded
        configuration's run settings are in use (Settings saved, or
        "Make these my Settings"), so the notice it shows stays true.

        Args:
            values: The run's own run settings (the `runSettings` a load
                returned); other keys are ignored.

        Returns:
            `config_form.run_setting_differences`' list: one entry per
            differing field, empty when they all match.
        """
        return run_setting_differences(values, self.get_default_run_settings())

    @_log_bridge_call
    def get_starter_form(self) -> dict[str, str]:
        """Return a fresh form's default values.

        `config_form.starter_form_values` is the single source of "GUI
        defaults" — the identical values `fim.cli.STARTER_CONFIG` itself
        expands to — overlaid with any saved Settings-dialog defaults
        (`_starter_form_values_for_this_session`) for exactly the field
        set the user has moved there (execution engine, `n_replicates`,
        the convergence-selection group — a real, reported request:
        "the defaults can be applicable pretty universally"). `fim.menu.
        newConfiguration`'s own explicit, unconditional reset — distinct
        from `get_initial_form`, just below, which a fresh app launch
        calls instead.
        """
        return self._starter_form_values_for_this_session()

    @_log_bridge_call
    def get_starter_form_with_overrides(
        self, overrides: dict[str, str]
    ) -> dict[str, Any]:
        """Return a fresh form's values, with specific fields overridden.

        Explore's own "▶ Run this for real" handoff (`20260918-claude-
        sonnet-5-explore-to-study-run-handoff-design.md`, `selby/
        restricted`, §1/§8) is the one caller: `overrides` is Explore's
        own current `N` (individuals), `ploidy`, `d`, `m_rate` and
        `mu_value`, layered on top of
        `get_starter_form`'s own values (including any saved Settings
        defaults) exactly like `config_form.starter_form_values`'s own
        `overrides` parameter already does for a single call.

        Unlike `get_starter_form`/`_starter_form_values_for_this_
        session`, a merged whole that fails to validate is **not**
        silently discarded in favor of the un-overlaid starter values.
        That fallback exists for a possibly-stale *saved* Settings
        default the user is not actively looking at; `overrides` here
        comes directly from a live user action (Explore's own current
        fields), so a validation failure must be surfaced back to the
        caller, never hidden behind values the botanist did not ask for.

        Args:
            overrides: A partial `dict[str, str]` of form field name to
                value, the same shape `config_form.starter_form_values`
                itself accepts.

        Returns:
            `{"ok": True, "values": ...}` on success; `{"ok": False,
            "message": ...}` if the merged whole does not validate.
        """
        merged_overrides = self._starter_overrides()
        merged_overrides.update(overrides)
        try:
            values = starter_form_values(overrides=merged_overrides)
        except ValueError as error:
            return {"ok": False, "message": str(error)}
        # Run defaults first, then any run field Explore named itself, so
        # an explicit override still wins over a Settings default.
        values = {**self._with_default_run_settings(values), **overrides}
        return {"ok": True, "values": values}

    @_log_bridge_call
    def get_initial_form(self) -> dict[str, str]:
        """Return the values a fresh app launch's own Input screen should show.

        Honors the user's startup behavior setting. `"restore"` prefers
        the last successfully submitted form (`GuiPreferences.form_
        values`, saved by `start_run` below) over `get_starter_form`'s
        own values. `"restart"` ignores the saved form and starts from
        the starter values (with any saved Settings defaults overlaid,
        exactly like `get_starter_form`). A restored form is re-
        validated through the exact same `form_values_to_payload`/
        `SimulationParams.from_mapping` path `start_run` itself uses: a
        saved form that no longer validates is discarded wholesale
        rather than applied partially. Deliberately does *not* apply
        the Settings-defaults overlay to a restored form — Settings
        only ever affects what a *fresh* configuration starts with,
        never an in-progress restored session, avoiding a second,
        competing precedence rule against this restore path.
        """
        if self._preferences.startup_behavior == "restart":
            return self._starter_form_values_for_this_session()
        values = self._preferences.form_values
        if values is None:
            return self._starter_form_values_for_this_session()
        try:
            SimulationParams.from_mapping(form_values_to_payload(values))
        except ValueError:
            return self._starter_form_values_for_this_session()
        return values

    @_log_bridge_call
    def get_startup_behavior(self) -> str:
        """Return how a fresh launch chooses its initial form values."""
        return self._preferences.startup_behavior

    @_log_bridge_call
    def set_startup_behavior(self, value: str) -> dict[str, Any]:
        """Set how a fresh launch chooses its initial form values.

        Args:
            value: `"restore"` to reuse the last valid form at startup,
                or `"restart"` to start from the starter form.

        Returns:
            `{"ok": True, "value": value}` on success; otherwise
            `{"ok": False, "message": ...}`.
        """
        if value not in ("restart", "restore"):
            return {
                "ok": False,
                "message": (
                    f"startup behavior must be 'restart' or 'restore': {value!r}"
                ),
            }
        self._preferences = self._preferences.with_startup_behavior(value)
        save_preferences(self._preferences_path, self._preferences)
        return {"ok": True, "value": value}

    @_log_bridge_call
    def get_run_card_layout(self) -> dict[str, Any]:
        """Return how the Run card shows its graphs.

        Returns:
            `{"graphs": [...], "columns": int, "scatterStyle": str,
            "trajectoryDisplay": str, "bandWidth": int,
            "showIdentityRecoveryTrajectory": bool}`: the graph keys the
            user wants shown together (`DEFAULT_RUN_GRAPHS` until they
            choose), how many columns they are laid out in, how the
            scatter plot draws its points, how the trajectory graph draws
            each statistic, and whether it also draws the opt-in f_0
            identity-recovery overlay (`set_show_identity_recovery_
            trajectory`).
        """
        preferences = self._preferences
        return {
            "graphs": list(preferences.run_graphs or DEFAULT_RUN_GRAPHS),
            "columns": preferences.run_graph_columns,
            "scatterStyle": preferences.scatter_style,
            "trajectoryDisplay": preferences.trajectory_display,
            "bandWidth": preferences.trajectory_band_width,
            "showIdentityRecoveryTrajectory": (
                preferences.show_identity_recovery_trajectory
            ),
        }

    @_log_bridge_call
    def set_run_graphs(self, graphs: list[str]) -> dict[str, Any]:
        """Remember which graphs the Run card shows together.

        Args:
            graphs: Graph keys (`RUN_GRAPH_KEYS`). Unknown keys are
                ignored; at least one known key is required.

        Returns:
            `{"ok": True, "graphs": [...]}` with the keys kept, in card
            order; otherwise `{"ok": False, "message": ...}`.
        """
        kept = tuple(key for key in RUN_GRAPH_KEYS if key in graphs)
        if not kept:
            return {"ok": False, "message": "choose at least one graph to show"}
        self._preferences = self._preferences.with_run_card_layout(run_graphs=kept)
        save_preferences(self._preferences_path, self._preferences)
        return {"ok": True, "graphs": list(kept)}

    @_log_bridge_call
    def set_run_graph_columns(self, columns: int) -> dict[str, Any]:
        """Set how many columns the Run card lays its graphs out in.

        Args:
            columns: 1 to `MAX_RUN_GRAPH_COLUMNS`; rows follow.

        Returns:
            `{"ok": True, "columns": columns}`, or `{"ok": False,
            "message": ...}`.
        """
        if (
            isinstance(columns, bool)
            or not isinstance(columns, int)
            or not 1 <= columns <= MAX_RUN_GRAPH_COLUMNS
        ):
            return {
                "ok": False,
                "message": f"columns must be 1 to {MAX_RUN_GRAPH_COLUMNS}",
            }
        self._preferences = self._preferences.with_run_card_layout(
            run_graph_columns=columns
        )
        save_preferences(self._preferences_path, self._preferences)
        return {"ok": True, "columns": columns}

    @_log_bridge_call
    def set_scatter_style(self, style: str) -> dict[str, Any]:
        """Choose how the scatter plot draws its points.

        Args:
            style: One of `SCATTER_STYLES`.

        Returns:
            `{"ok": True, "style": style}`, or `{"ok": False, "message":
            ...}`.
        """
        if style not in SCATTER_STYLES:
            return {"ok": False, "message": f"unknown scatter style: {style!r}"}
        self._preferences = self._preferences.with_run_card_layout(scatter_style=style)
        save_preferences(self._preferences_path, self._preferences)
        return {"ok": True, "style": style}

    @_log_bridge_call
    def set_trajectory_display(self, display: str) -> dict[str, Any]:
        """Choose how the trajectory graph draws each statistic.

        Display only: the run, its files and its statistics are the same
        either way.

        Args:
            display: One of `TRAJECTORY_DISPLAYS`: `"every_generation"`
                (the value at every recorded generation),
                `"trailing_mean"` (the mean over the convergence window)
                or `"cumulative_mean"` (the mean since averaging began),
                each mean with a standard-error band.

        Returns:
            `{"ok": True, "display": display}`, or `{"ok": False,
            "message": ...}`.
        """
        if display not in TRAJECTORY_DISPLAYS:
            return {"ok": False, "message": f"unknown trajectory display: {display!r}"}
        self._preferences = self._preferences.with_run_card_layout(
            trajectory_display=display
        )
        save_preferences(self._preferences_path, self._preferences)
        return {"ok": True, "display": display}

    @_log_bridge_call
    def set_trajectory_band_width(self, width: int) -> dict[str, Any]:
        """Choose how wide the trajectory graph's bands are.

        Display only. One choice for every band: the sigma band of the "every
        generation" display (the spread of the statistic over the evidence
        window) and the standard-error band of the averaged displays.

        Args:
            width: 1 or 2 (sigmas or standard errors either side of the mean).

        Returns:
            `{"ok": True, "width": width}`, or `{"ok": False, "message":
            ...}`.
        """
        if isinstance(width, bool) or width not in TRAJECTORY_BAND_WIDTHS:
            return {"ok": False, "message": f"unknown band width: {width!r}"}
        self._preferences = self._preferences.with_run_card_layout(
            trajectory_band_width=width
        )
        save_preferences(self._preferences_path, self._preferences)
        return {"ok": True, "width": width}

    @_log_bridge_call
    def set_show_identity_recovery_trajectory(self, shown: Any) -> dict[str, Any]:
        """Choose whether the trajectory graph draws the f_0 overlay.

        Display only, and off by default: Whitlock's (1992) theoretical
        identity-recovery curve after a founder event (`doc/statistics.md`,
        "Identity recovery") is a closed-form reference computed from this
        configuration's `N` and `m` alone, not a measurement of this run,
        so unlike `set_shown_statistics` it never changes what a run
        tracks or saves.

        Args:
            shown: Whether to draw the overlay.

        Returns:
            `{"ok": True, "shown": shown}`, or `{"ok": False, "message":
            ...}` if `shown` is not a plain boolean.
        """
        if not isinstance(shown, bool):
            return {"ok": False, "message": f"shown must be a boolean: {shown!r}"}
        self._preferences = self._preferences.with_run_card_layout(
            show_identity_recovery_trajectory=shown
        )
        save_preferences(self._preferences_path, self._preferences)
        return {"ok": True, "shown": shown}

    @_log_bridge_call
    def get_default_ploidy(self) -> str:
        """Return the default ploidy: `"2"` unless changed; `""` asks each time."""
        return self._preferences.default_ploidy

    @_log_bridge_call
    def set_default_ploidy(self, value: str) -> dict[str, Any]:
        """Set the ploidy a fresh configuration's form starts on.

        Args:
            value: `""` for no default (the botanist chooses each time),
                or `"1"` through `"4"` (haploid through tetraploid).

        Returns:
            `{"ok": True, "value": value}` on success; otherwise
            `{"ok": False, "message": ...}`.
        """
        if value not in ("", "1", "2", "3", "4"):
            return {
                "ok": False,
                "message": f"default ploidy must be blank or 1-4: {value!r}",
            }
        self._preferences = self._preferences.with_default_ploidy(value)
        save_preferences(self._preferences_path, self._preferences)
        return {"ok": True, "value": value}

    @_log_bridge_call
    def validate_form(self, values: dict[str, str]) -> dict[str, Any]:
        """Validate the form exactly as "Run simulation" would.

        Args:
            values: One string per `config_form.all_fields()` entry, plus
                every composite selector's own keys (`m_*`, `mu_*`,
                `cs_*`) — `webui/screens/input.js`'s own responsibility
                to collect from the live form.

        Returns:
            `{"ok": True, "note": ...}` if `values` parses into a valid
            `SimulationParams`, where `note` says how long the run is
            expected to take when the convergence window or cap was
            derived (`""` when both were given explicitly); otherwise
            `{"ok": False, "message": ...,
            "field": ..., "tab": ...}` — `message` is the caught
            `ValueError`'s own text verbatim (matching the CLI's own
            wording), `field`/`tab` are `None` when the
            message names no field this form exposes (an unknown-key
            error, for instance), for the caller to switch to and
            highlight when they are not.
        """
        values = self._merge_default_run_settings(values)
        try:
            payload = form_values_to_payload(values)
            params = SimulationParams.from_mapping(payload)
        except ValueError as error:
            message = str(error)
            return {
                "ok": False,
                "message": message,
                "field": field_for_error(message),
                "tab": tab_for_error(message),
            }
        return {"ok": True, "note": _derived_convergence_note(params)}

    @_log_bridge_call
    def get_initial_state_panels(self, values: dict[str, str]) -> dict[str, Any]:
        """Compute scatter panels and statistics for the configured p_0 state.

        Called by `webui/screens/run-view-initial.js` on entry to the
        `initial` state (and on form-value changes in a future phase) so
        the canvas is never blank at startup — the user sees the starting
        frequency distribution immediately, the same scatter the running
        state would show at generation 0.

        Args:
            values: The same shape `validate_form` / `start_run` accept.

        Returns:
            `{"ok": True, "panels": [...], "demeCount": d,
            "statistics": {...}, "generation": 0,
            "maxGenerations": max_generations}` on success;
            `{"ok": False}` if `values` does not parse to a valid
            `SimulationParams` (the caller silently leaves the canvas
            blank — invalid form values are already reported through the
            normal validation path).
        """
        values = self._merge_default_run_settings(values)
        try:
            payload = form_values_to_payload(values)
            params = SimulationParams.from_mapping(payload)
        except ValueError:
            return {"ok": False}
        state = generate_initial_state(params)
        report = report_for_state(
            state,
            params,
            run_id="p_0",
            converged=False,
            reason="initial conditions",
        )
        statistics = {
            name: format_report_statistic(
                cast("Mapping[str, object]", report), name, self._significant_digits
            )
            for name in _RESULT_STATISTIC_NAMES
        }
        return {
            "ok": True,
            "panels": scatter_panels(state),
            "demeCount": params.d,
            "statistics": statistics,
            "pairStatistics": _default_pair_statistics(state, self._significant_digits),
            "generation": 0,
            "maxGenerations": params.max_generations,
        }

    @_log_bridge_call
    def get_initial_state_deme_pair_panel(
        self, values: dict[str, str], first_deme: int, second_deme: int
    ) -> dict[str, Any]:
        """Return one chosen deme pair panel for the current p_0 form values.

        Supports the initial screen's axis selectors, which can choose a
        specific pair even when the default overview does not render every
        pair as separate panels (`d > 6`).

        Args:
            values: The same form payload `get_initial_state_panels` accepts.
            first_deme: 1-based X-axis deme number.
            second_deme: 1-based Y-axis deme number.

        Returns:
            `{"ok": True, "panel": ...}` on success; `{"ok": False,
            "message": ...}` if the form is invalid or the pair is invalid.
        """
        values = self._merge_default_run_settings(values)
        try:
            payload = form_values_to_payload(values)
            params = SimulationParams.from_mapping(payload)
            state = generate_initial_state(params)
            panel = deme_pair_panel(
                frequency_points(state), first_deme - 1, second_deme - 1
            )
        except ValueError as error:
            return {"ok": False, "message": str(error)}
        return {
            "ok": True,
            "panel": panel,
            "pairStatistics": _pair_statistics_payload(
                state, first_deme, second_deme, self._significant_digits
            ),
        }

    @_log_bridge_call
    def get_equilibrium_predictions(
        self, n: str, m: str, mu: str, d: str, ploidy: str = "1"
    ) -> dict[str, Any]:
        """Return no-simulation-needed theoretical equilibrium predictions.

        The Explore workspace's own data source (design doc
        `20260907-claude-sonnet-5-botanist-gui-redesign.md` §5): every
        prediction here is a pure function of `(N, m, mu, d)` alone,
        computed directly from `fim.statistics`'s own equilibrium/
        identity-recovery family — no simulation ever runs to produce
        any of it, so this call returns essentially instantly regardless
        of how large `N`/`d` are.

        Args:
            n: Individuals per deme, as typed.
            m: Migration rate, as typed.
            mu: Mutation rate, as typed.
            d: Deme count, as typed.
            ploidy: Gene copies per individual (`"1"` to `"4"`); the
                predictions are evaluated at `n * ploidy` gene copies.

        Returns:
            `{"ok": True, "predictions": {...}, "qualifications": {...}}`;
            numeric values are strings already formatted by
            `format_statistic`, while the regime diagnostic is a boolean.
            Formula-specific undefined values use `"undefined"`;
            `{"ok": False,
            "message": ...}` if `n`/`d`/`m`/`mu` do not even parse as
            numbers, or if a value parses but is out of range (that
            `ValueError`'s own message, verbatim, from whichever
            `fim.statistics` function first rejected it).
        """
        try:
            n_value, m_value, mu_value, d_value = _parse_equilibrium_inputs(n, m, mu, d)
            ploidy_value = _parse_explore_ploidy(ploidy)
        except ValueError as error:
            return {"ok": False, "message": str(error)}

        digits = self._significant_digits

        predictions, qualifications = _equilibrium_prediction_payload(
            n_value * ploidy_value, m_value, mu_value, d_value, digits
        )
        return {
            "ok": True,
            "predictions": predictions,
            "qualifications": qualifications,
        }

    @_log_bridge_call
    def get_equilibrium_grid(
        self,
        x_axis: str,
        y_axis: str,
        n: str,
        m: str,
        mu: str,
        d: str,
        ploidy: str = "1",
    ) -> dict[str, Any]:
        """Evaluate every prediction over a grid of two swept parameters.

        Explore's surface mode (`20260923-claude-sonnet-5-sweep-as-study-
        implementation-plan.md`, `selby/restricted`, §7.1): the same
        closed-form predictions `get_equilibrium_sweep` draws along one
        axis, over two at once. Every numeric statistic is returned for
        every cell, so the client re-reads the prediction table straight
        out of the payload as its probe moves, with no round trip per
        drag. The other two parameters are held at the given values.

        An integer axis (`d`; `N` in individuals) gets one column per
        integer value, not an interpolated blur (`_grid_axis_values`).

        Args:
            x_axis: The columns' parameter: `"N"`, `"d"`, `"m"` or `"mu"`.
            y_axis: The rows' parameter, a different one of the four.
            n: Individuals per deme, held unless swept.
            m: Migration rate, held unless swept.
            mu: Mutation rate, held unless swept.
            d: Deme count, held unless swept.
            ploidy: Gene copies per individual (`"1"` to `"4"`).

        Returns:
            `{"ok": True, "xAxis", "yAxis", "xValues", "yValues",
            "currentColumn", "currentRow", "series": [...], "values":
            {statistic: [[value | None, ...] per column] per row}}`, where
            `currentColumn`/`currentRow` index the cell nearest the
            entered configuration; `{"ok": False, "message": ...}` for an
            unknown or repeated axis or an unparseable field.
        """
        for axis in (x_axis, y_axis):
            if axis not in _EQUILIBRIUM_SWEEP_DOMAINS:
                names = sorted(_EQUILIBRIUM_SWEEP_DOMAINS)
                return {"ok": False, "message": f"axis must be one of {names}"}
        if x_axis == y_axis:
            return {"ok": False, "message": "choose two different axes"}
        try:
            n_value, m_value, mu_value, d_value = _parse_equilibrium_inputs(n, m, mu, d)
            ploidy_value = _parse_explore_ploidy(ploidy)
        except ValueError as error:
            return {"ok": False, "message": str(error)}
        held = {"N": n_value, "d": d_value, "m": m_value, "mu": mu_value}
        x_values = _grid_axis_values(x_axis)
        y_values = _grid_axis_values(y_axis)
        rows: list[list[dict[str, float | bool | None]]] = []
        for y_value in y_values:
            row = []
            for x_value in x_values:
                point = {**held, x_axis: x_value, y_axis: y_value}
                row.append(
                    equilibrium_numeric_predictions(
                        int(point["N"]) * ploidy_value,
                        float(point["m"]),
                        float(point["mu"]),
                        int(point["d"]),
                    )
                )
            rows.append(row)
        series = [
            name for name, value in rows[0][0].items() if not isinstance(value, bool)
        ]
        return {
            "ok": True,
            "xAxis": x_axis,
            "yAxis": y_axis,
            "xValues": x_values,
            "yValues": y_values,
            "currentColumn": _nearest_index(x_values, held[x_axis]),
            "currentRow": _nearest_index(y_values, held[y_axis]),
            "digits": self._significant_digits,
            "series": series,
            "values": {
                name: [[cell[name] for cell in row] for row in rows] for name in series
            },
        }

    @_log_bridge_call
    def get_equilibrium_curve(
        self,
        axis: str,
        values: list[float],
        n: str,
        m: str,
        mu: str,
        d: str,
        ploidy: str = "1",
    ) -> dict[str, Any]:
        """Evaluate every prediction at explicit values of one parameter.

        Unlike `get_equilibrium_sweep` (a fixed display range), the caller
        names the values. Used to place sweep points where a predicted
        statistic changes (`20260923-claude-sonnet-5-sweep-as-study-
        implementation-plan.md`, `selby/restricted`, §7.3): the client
        samples an interval densely and spaces its points by the response.

        Returns:
            `{"ok": True, "axis", "points": [{"x": value, statistic:
            value | None, ...}, ...]}` in the order given, or `{"ok":
            False, "message": ...}`.
        """
        if axis not in _EQUILIBRIUM_SWEEP_DOMAINS:
            names = sorted(_EQUILIBRIUM_SWEEP_DOMAINS)
            return {"ok": False, "message": f"axis must be one of {names}"}
        try:
            n_value, m_value, mu_value, d_value = _parse_equilibrium_inputs(n, m, mu, d)
            ploidy_value = _parse_explore_ploidy(ploidy)
        except ValueError as error:
            return {"ok": False, "message": str(error)}
        held = {"N": n_value, "d": d_value, "m": m_value, "mu": mu_value}
        points = []
        for value in values:
            point = {**held, axis: round(value) if axis in ("N", "d") else value}
            predictions = equilibrium_numeric_predictions(
                int(point["N"]) * ploidy_value,
                float(point["m"]),
                float(point["mu"]),
                int(point["d"]),
            )
            points.append({"x": point[axis], **predictions})
        return {"ok": True, "axis": axis, "points": points}

    @_log_bridge_call
    def get_equilibrium_sweep(
        self, axis: str, n: str, m: str, mu: str, d: str, ploidy: str = "1"
    ) -> dict[str, Any]:
        """Sweep one of N/d/m/mu and return every prediction across it.

        Explore's own curve (design doc
        `20260907-claude-sonnet-5-botanist-gui-redesign.md` §5.2):
        `axis` sweeps across `_EQUILIBRIUM_SWEEP_DOMAINS[axis]`, a fixed
        display range independent of the other three fields' current
        values, which are held fixed at whatever `get_equilibrium_
        predictions` was just called with.

        Every quantity `equilibrium_numeric_predictions` knows about is
        evaluated at every swept point, not the $D$ / $G_{ST}$ / $E_{ST}$ subset
        that shares a `[0, 1]` domain. No statistic is privileged: each
        one is a closed-form function of `(N, m, mu, d)`, so each one has
        a real curve along each of the four axes, and the differing units
        (proportion, nats, effective alleles, generations) are a charting
        concern the client resolves by grouping series into unit families
        -- not a reason to withhold the numbers here.

        Carrying all of them also makes Explore's axis scrubber free: the
        client re-reads the prediction table straight out of `points` as
        the marker moves, with no extra bridge round trip per tick.

        Args:
            axis: Which field to sweep — one of `"N"`, `"d"`, `"m"`,
                `"mu"`.
            n: Population size, held fixed unless `axis == "N"`.
            m: Migration rate, held fixed unless `axis == "m"`.
            mu: Mutation rate, held fixed unless `axis == "mu"`.
            d: Deme count, held fixed unless `axis == "d"`.

        Returns:
            `{"ok": True, "axis": axis, "current": <parsed current value
            of axis>, "current_index": <index into points nearest that
            value>, "series": [<statistic name>, ...], "points": [{"x":
            ..., <statistic name>: ..., ...}, ...]}`. Every statistic is
            a plain number (plotting reads these as numbers, not
            formatted strings), a bool for `mutation_negligible_
            equilibrium`, or `None` wherever that point's own
            configuration leaves it undefined -- every mutation-dependent
            entry at `mu == 0`, for instance. `{"ok": False, "message":
            ...}` if `axis` is not one of the four names above, or if
            `n`/`d`/`m`/`mu` do not parse.
        """
        if axis not in _EQUILIBRIUM_SWEEP_DOMAINS:
            return {
                "ok": False,
                "message": f"axis must be one of {sorted(_EQUILIBRIUM_SWEEP_DOMAINS)}",
            }
        try:
            n_value, m_value, mu_value, d_value = _parse_equilibrium_inputs(n, m, mu, d)
            ploidy_value = _parse_explore_ploidy(ploidy)
        except ValueError as error:
            return {"ok": False, "message": str(error)}

        low, high = _EQUILIBRIUM_SWEEP_DOMAINS[axis]
        swept = _geometric_sweep(low, high, _EQUILIBRIUM_SWEEP_POINTS)
        current: float | int = {
            "N": n_value,
            "d": d_value,
            "m": m_value,
            "mu": mu_value,
        }[axis]

        def value_at(current_axis_value: float) -> float | int:
            return (
                round(current_axis_value) if axis in ("N", "d") else current_axis_value
            )

        points = []
        swept_values: list[float | int] = []
        for raw_value in swept:
            value = value_at(raw_value)
            sweep_n = (int(value) if axis == "N" else n_value) * ploidy_value
            sweep_d = int(value) if axis == "d" else d_value
            sweep_m = float(value) if axis == "m" else m_value
            sweep_mu = float(value) if axis == "mu" else mu_value
            swept_values.append(value)
            points.append(
                {
                    "x": value,
                    **equilibrium_numeric_predictions(
                        sweep_n, sweep_m, sweep_mu, sweep_d
                    ),
                }
            )

        # Where the scrubber's marker starts: the swept point closest to
        # the configuration's own committed value on this axis. The
        # sweep spans a fixed display range that need not contain that
        # value exactly (`_geometric_sweep` lands on its own points, and
        # a committed value can even sit outside the domain), so this is
        # a nearest match rather than an exact lookup -- the same
        # "snap to the nearest sampled position" rule `run-view-
        # completed.js`'s own `nearestGeneration` uses for the
        # trajectory scrubber.
        #
        # Read from `swept_values` rather than back out of `points`: a
        # point also carries the predictions, several of which are
        # legitimately `None` or `bool`, so the merged mapping's value
        # type no longer says that `"x"` in particular is a number.
        current_index = min(
            range(len(swept_values)),
            key=lambda index: abs(swept_values[index] - current),
        )

        return {
            "ok": True,
            "axis": axis,
            "current": current,
            "current_index": current_index,
            # The client formats scrubbed values itself, straight out of
            # `points`, so it needs the same display precision the
            # committed table was formatted with -- otherwise moving the
            # scrubber onto the committed value would silently change how
            # many digits every row shows.
            "digits": self._significant_digits,
            "series": [name for name in points[0] if name != "x"],
            "points": points,
        }

    @_log_bridge_call
    def load_yaml(self) -> dict[str, Any]:
        """Browse for and load a YAML config, returning the form values it renders to.

        Routes through `fim.cli.load_config` — the identical function
        `fim run` uses (doc/fim-gui-design.md) — so a config that runs from the
        terminal loads identically here, error for error. The file's
        run settings apply to this run only; saved Settings are not
        changed (`_loaded_run_settings`).

        Returns:
            `{"ok": True, "values": {...}, "runSettings": {...},
            "runSettingDifferences": [...]}` on success
            (`_loaded_run_settings`);
            `{"ok": False, "message": ""}` if the dialog was cancelled
            (no banner to show); `{"ok": False, "message": "..."}` on a
            real load or validation failure.
        """
        window = _active_window()
        if window is None:
            return {"ok": False, "message": "no active window"}
        selection = window.create_file_dialog(
            webview.FileDialog.OPEN, file_types=_YAML_FILE_TYPES
        )
        if not selection or Path(selection[0]).is_dir():
            return {"ok": False, "message": ""}
        return self._configuration_file_result(Path(selection[0]))

    def _configuration_file_result(self, path: Path) -> dict[str, Any]:
        """Load one YAML configuration file as form values.

        Shared by `load_yaml` (File > Open configuration) and
        `queue_startup_configuration` (a file given at launch).

        Args:
            path: The configuration file.

        Returns:
            `load_yaml`'s own success shape, or `{"ok": False,
            "message": "..."}` on a load or validation failure.
        """
        try:
            params = load_config(path)
            values = params_to_form_values(params)
        except (OSError, ValueError, yaml.YAMLError) as error:
            return {"ok": False, "message": str(error)}
        return {"ok": True, "values": values, **self._loaded_run_settings(values)}

    def queue_startup_configuration(self, path: Path) -> None:
        """Load a configuration file given at launch, for the page to open.

        Called once by `main`, before the window exists. The page takes
        the result with `take_startup_configuration` once it is ready.
        A file that does not load becomes a startup warning, shown in
        the page's warning banner, rather than a failed launch.

        Args:
            path: The configuration file named on the command line.

        Returns:
            None
        """
        result = self._configuration_file_result(path)
        if result["ok"]:
            self._startup_configuration = {**result, "label": path.stem}
            logger.info("startup configuration loaded from %s", path)
            return
        message = f"Could not open {path}: {result['message']}"
        logger.warning("%s", message)
        self._startup_warnings.append(message)

    @_log_bridge_call
    def take_startup_configuration(self) -> dict[str, Any]:
        """Return the configuration given at launch, once.

        One-shot, like `get_startup_warnings`: the first call drains it.

        Returns:
            `queue_startup_configuration`'s loaded result (`load_yaml`'s
            success shape plus `label`, the file name without its
            suffix), or `{"ok": False, "message": ""}` when there is
            none.
        """
        result, self._startup_configuration = self._startup_configuration, None
        if result is None:
            return {"ok": False, "message": ""}
        return result

    @_log_bridge_call
    def list_examples(self) -> dict[str, Any]:
        """Return the Examples dialog's class tree and examples.

        Design doc `20261005-claude-opus-5-5-read-only-examples-and-
        classes-design.md` §5, `selby/restricted`: read from the bundled
        `webui/examples/catalog.json` (`fim.gui.presets.load_catalog`).
        No configuration text is sent; `load_example` fetches one
        example's form values once the user loads it.

        Returns:
            `{"ok": True, "classes": [...], "examples": [...]}`. Each
            class is `{"id", "title", "description", "children"}`, in
            display order. Each example is `{"id", "name",
            "description", "class", "excerpt", "has_configuration",
            "has_saved_result",
            "loadable", "message"}`, in display order;
            `has_saved_result` says whether the bundle carries the
            example's saved run, which "Open saved result" opens
            (`open_saved_example`); `has_configuration` is `False` for
            an example reproduced by
            a script instead of a `config.yaml`; `loadable` is `False` when
            `load_example(id)` would fail (no configuration, or one this
            form cannot represent), and `message` then says why, so the
            dialog can explain it before the user tries.
        """
        catalog = _examples_catalog()
        examples = []
        for example in catalog.examples:
            probe = _example_form_values(example)
            examples.append(
                {
                    "id": example.example_id,
                    "name": example.name,
                    "description": example.description,
                    "class": example.class_id,
                    "excerpt": example.readme_excerpt,
                    "has_configuration": example.yaml_text is not None,
                    "has_saved_result": "manifest.json" in example.outputs,
                    "loadable": probe["ok"],
                    "message": "" if probe["ok"] else probe["message"],
                }
            )
        return {
            "ok": True,
            "classes": [example_class.to_dict() for example_class in catalog.classes],
            "examples": examples,
        }

    @_log_bridge_call
    def load_example(self, example_id: str) -> dict[str, Any]:
        """Return one example's form values and labels, leaving Settings alone.

        The Examples dialog's "Load into Configure" (design §5). Labels
        (`name`, `description`, `class`) are taken out of the
        configuration and internal `_` keys are dropped
        (`presets.split_configuration`), so the form sees an ordinary,
        editable configuration. Its run settings apply to this run only;
        saved Settings are not changed (`_loaded_run_settings`).

        Args:
            example_id: An example `id` from `list_examples`.

        Returns:
            `{"ok": True, "values": {...}, "name": ..., "description":
            ..., "class": ..., "runSettings": {...},
            "runSettingDifferences": [...]}` on success, where `name`
            and `description` fill Configure's "Run name" and "Run
            description" boxes; `{"ok": False, "message": ...}` if no
            such example exists or its configuration cannot be loaded
            into the form.
        """
        example = presets.find_example(_examples_catalog(), example_id)
        if example is None:
            return {"ok": False, "message": f"no such example: {example_id}"}
        result = _example_form_values(example)
        if not result["ok"]:
            return result
        return {
            "ok": True,
            "values": result["values"],
            "name": example.name,
            "description": example.description,
            "class": example.class_id,
            **self._loaded_run_settings(result["values"]),
        }

    @_log_bridge_call
    def open_saved_example(self, example_id: str) -> dict[str, Any]:
        """Find an example's seeded, read-only run, for "Open saved result".

        The Examples dialog's second action (read-only examples design
        §5). The run is the one `fim.examples.seed` wrote under
        `results/examples/<id>/`; if it is missing (deleted out of band,
        or a results location chosen since launch), the bundle is seeded
        again first. The page then opens it like any run, which takes
        `open_run`'s report-only path (§4.3).

        Args:
            example_id: An example `id` from `list_examples`.

        Returns:
            `{"ok": True, "directory": ..., "isBatch": bool}`; `{"ok":
            False, "message": ...}` when there is no such example, it has
            no saved result yet, or its run could not be seeded.
        """
        example = presets.find_example(_examples_catalog(), example_id)
        if example is None:
            return {"ok": False, "message": f"no such example: {example_id}"}
        if "manifest.json" not in example.outputs:
            return {
                "ok": False,
                "message": (
                    "this example has no saved result yet; load it into "
                    "Configure and run it to see its results"
                ),
            }
        directory = seed.example_run_directory(example_id)
        if not (directory / "manifest.json").is_file():
            _seed_bundled_examples()
        if not (directory / "manifest.json").is_file():
            return {
                "ok": False,
                "message": "the example's saved result could not be prepared",
            }
        return {
            "ok": True,
            "directory": str(directory),
            "isBatch": "summary.json" in example.outputs,
        }

    @_log_bridge_call
    def load_run_configuration(self, directory: str) -> dict[str, Any]:
        """Return a saved run's configuration as form values, leaving Settings alone.

        Home's "Load into Configure" action and the legacy report-only
        "Run it" button load the run into
        Configure as an editable copy, exactly as the Examples dialog's
        "Load into Configure" does (`load_example`, the same
        `_configuration_form_values` path): labels go to the "Run name"
        and "Run description" boxes and internal `_` keys are dropped,
        so the new run is an ordinary, editable one with its own ID.

        The configuration is the run's own `config.yaml` (every seeded
        example has one when its source does); without one, the
        manifest's recorded parameters stand in, with `_read_only`
        cleared, and the name and description come from the run's
        `metadata.json`.

        Args:
            directory: The run's own directory.

        Returns:
            `{"ok": True, "values": {...}, "name": ..., "description":
            ..., "runSettings": {...}, "runSettingDifferences": [...]}`
            (`load_example`'s shape, less `class`); `{"ok": False, "message":
            ...}` when the directory holds neither a usable configuration
            nor a readable manifest, or its configuration cannot be
            represented in the form.
        """
        run_directory = Path(directory)
        config_path = run_directory / "config.yaml"
        if config_path.is_file():
            try:
                text = config_path.read_text(encoding="utf-8")
            except OSError as error:
                return {"ok": False, "message": str(error)}
            result = _configuration_form_values(text)
            labels = _configuration_labels(text)
        else:
            try:
                manifest_path = run_directory / "manifest.json"
                params = (
                    read_batch_manifest(manifest_path).params()
                    if (run_directory / "summary.json").is_file()
                    else read_manifest(manifest_path).params()
                )
            except (OSError, ValueError, KeyError) as error:
                return {"ok": False, "message": str(error)}
            result = {
                "ok": True,
                "values": params_to_form_values(replace(params, read_only=False)),
            }
            labels = {}
        if not result["ok"]:
            return result
        name, description = _run_name_and_description(run_directory)
        return {
            "ok": True,
            "values": result["values"],
            "name": labels.get("name") or name,
            "description": labels.get("description") or description,
            **self._loaded_run_settings(result["values"]),
        }

    @_log_bridge_call
    def list_presets(self) -> dict[str, Any]:
        """Return every preset's own id, title, and origin — built-in or user-saved.

        Botanist GUI design doc `20260907-claude-sonnet-5-botanist-gui-
        redesign.md` §4.5/§12, `selby/restricted`: built-in presets are
        the bundled examples that have a configuration
        (`fim.gui.presets.list_presets`, read from `webui/examples/
        catalog.json`). This is the thin alias design doc `20261005-
        claude-opus-5-5-read-only-examples-and-classes-design.md` §5
        keeps for the File menu's "Load example…" picker until it moves
        to the Examples dialog (`list_examples`, below). User-saved
        presets are `self._preferences.named_presets`
        (`save_current_as_preset`, below) — distinct in every way that
        matters: created and deleted by the user, at any time, never
        shipped with the app. No YAML/form text is sent for either kind
        here; `get_preset_form_values` fetches one preset's own values
        only once the user actually picks it.

        Returns:
            `{"ok": True, "presets": [{"id": ..., "title": ...,
            "builtin": <bool>, "loadable": <bool>}, ...]}` — built-in
            presets first, in the catalog's display order, then
            user-saved presets sorted by name. A built-in preset's own
            `id` is its bare slug (`get_preset_form_values` reads it
            directly); a user-saved preset's own `id` is
            `"user:<name>"` (`_USER_PRESET_ID_PREFIX`), so the two id
            spaces can never collide even if a user happens to choose
            a name matching a built-in slug. `loadable` is `False`
            exactly when `get_preset_form_values(id)["ok"]` would be
            `False` for that same id — design doc `20260913-claude-
            sonnet-5-gui-worked-example-loadability-design.md`
            (`selby/restricted`): computed here, once per `list_
            presets` call, so the page can label a preset it cannot
            actually apply *before* the user picks it, rather than
            picking it and hitting a load failure with no advance
            warning. A handful of already-in-memory YAML parses, not a
            network call — cheap enough to redo on every call rather
            than caching a result that could go stale if a preferences
            range constraint changes.
        """
        found = presets.catalog_presets(_examples_catalog())
        result = [
            {
                "id": preset.preset_id,
                "title": preset.title,
                "builtin": True,
                "loadable": self.get_preset_form_values(preset.preset_id)["ok"],
            }
            for preset in found
        ]
        named_presets = self._preferences.named_presets or {}
        result.extend(
            {
                "id": f"{_USER_PRESET_ID_PREFIX}{name}",
                "title": name,
                "builtin": False,
                "loadable": self.get_preset_form_values(
                    f"{_USER_PRESET_ID_PREFIX}{name}"
                )["ok"],
            }
            for name in sorted(named_presets)
        )
        return {"ok": True, "presets": result}

    @_log_bridge_call
    def get_preset_form_values(self, preset_id: str) -> dict[str, Any]:
        """Return one preset's own form values, ready for `applyFormValues`.

        Args:
            preset_id: A `preset_id` from a prior `list_presets` call —
                either a built-in slug or a `"user:<name>"` id.

        Returns:
            `{"ok": True, "values": {...}}` on success — the identical
            shape `load_yaml` returns, so both share one JS-side apply
            path; `{"ok": False, "message": ...}` if `preset_id` names
            no known preset, or if the preset's own configuration no
            longer validates. For a built-in preset this can only be a
            construct this form cannot represent (the "Per-base
            mutation rate across unequal locus lengths" example's own
            genuinely per-locus `mu` is the one worked example this
            affects today) — the identical message a hand-loaded YAML
            file with the same shape would already produce via
            `load_yaml`. For a user-saved preset this is re-validated
            the same way `get_initial_form` re-validates a saved
            `form_values` snapshot — a config that validated when saved
            can stop validating later only if a range this project
            itself enforces changed in the meantime, not through any
            fault of the saved file itself.
        """
        if preset_id.startswith(_USER_PRESET_ID_PREFIX):
            name = preset_id[len(_USER_PRESET_ID_PREFIX) :]
            named_presets = self._preferences.named_presets or {}
            values = named_presets.get(name)
            if values is None:
                return {"ok": False, "message": f"no such preset: {preset_id}"}
            try:
                SimulationParams.from_mapping(form_values_to_payload(values))
            except ValueError as error:
                return {"ok": False, "message": str(error)}
            return {"ok": True, "values": values}
        example = presets.find_example(_examples_catalog(), preset_id)
        if example is None or example.yaml_text is None:
            return {"ok": False, "message": f"no such preset: {preset_id}"}
        return _example_form_values(example)

    @_log_bridge_call
    def load_preset(self, preset_id: str) -> dict[str, Any]:
        """Load one preset into the form, leaving Settings alone.

        The actual "apply this preset" bridge call
        (`screens/presets.js`'s own `applyPreset`) — distinct from
        `get_preset_form_values`, above, which `list_presets` also
        calls, once per preset, purely to compute each preset's own
        `loadable` flag. The preset's run settings apply to this run
        only; saved Settings are not changed. This method adds what the
        page needs to carry them and to say how they differ from the
        user's Settings (`_loaded_run_settings`).

        Args:
            preset_id: A `preset_id` from a prior `list_presets` call.

        Returns:
            `get_preset_form_values`' shape, plus `runSettings` and
            `runSettingDifferences` on success.
        """
        result = self.get_preset_form_values(preset_id)
        if result["ok"]:
            return {**result, **self._loaded_run_settings(result["values"])}
        return result

    @_log_bridge_call
    def get_preset_yaml(self, preset_id: str) -> dict[str, Any]:
        """Return one preset's own configuration as plain-text YAML.

        Botanist GUI design doc `20260907-claude-sonnet-5-botanist-gui-
        redesign.md` §10: "every worked example ... is available in-app
        as a preset (§4.5) *and* as a plain-text YAML view with a Copy
        to clipboard action, so a user who wants the file (to hand-edit,
        to script against, to share with a co-author) never has to leave
        the app to get it." Applies uniformly to a user-saved preset
        too — the same underlying mechanism, `payload_to_yaml_text`,
        already produces a `fim run`-compatible document from any valid
        form values regardless of where they came from (`save_yaml`'s
        own identical call, just against the live form instead of a
        saved preset).

        Args:
            preset_id: A `preset_id` from a prior `list_presets` call —
                either a built-in slug or a `"user:<name>"` id.

        Returns:
            `{"ok": True, "title": ..., "yaml": "..."}` on success — a
            built-in preset's own `yaml_text` is returned as its
            `config.yaml` holds it, unparsed and unreformatted, except
            that internal `_` keys (`_read_only`) are removed so a copy
            makes an ordinary, editable run
            (`presets.strip_internal_yaml_keys`); a
            user-saved preset's own values are rendered fresh through
            `payload_to_yaml_text`, in `configuration.md`'s own key
            order, matching what "Save current as…" would write to a
            file today. `{"ok": False, "message": ...}` if `preset_id`
            names no known preset, or (user-saved only) if its
            configuration no longer validates — the identical failure
            mode `get_preset_form_values` already reports for the same
            reason.
        """
        if preset_id.startswith(_USER_PRESET_ID_PREFIX):
            name = preset_id[len(_USER_PRESET_ID_PREFIX) :]
            named_presets = self._preferences.named_presets or {}
            values = named_presets.get(name)
            if values is None:
                return {"ok": False, "message": f"no such preset: {preset_id}"}
            try:
                payload = form_values_to_payload(values)
                SimulationParams.from_mapping(payload)
            except ValueError as error:
                return {"ok": False, "message": str(error)}
            return {"ok": True, "title": name, "yaml": payload_to_yaml_text(payload)}
        preset = next(
            (
                candidate
                for candidate in presets.catalog_presets(_examples_catalog())
                if candidate.preset_id == preset_id
            ),
            None,
        )
        if preset is None:
            return {"ok": False, "message": f"no such preset: {preset_id}"}
        return {
            "ok": True,
            "title": preset.title,
            "yaml": presets.strip_internal_yaml_keys(preset.yaml_text),
        }

    @_log_bridge_call
    def save_current_as_preset(
        self, name: str, values: dict[str, str]
    ) -> dict[str, Any]:
        """Save `values` as a user preset named `name`, persisted immediately.

        Args:
            name: The preset's own display name and unique key — saving
                under a name that already exists silently overwrites it
                (`GuiPreferences.with_named_preset`'s own docstring).
                Leading/trailing whitespace is stripped; an empty name
                is rejected.
            values: The current form's own values (the identical shape
                `start_run`/`save_yaml` already accept).

        Returns:
            `{"ok": True}` on success; `{"ok": False, "message": ...}`
            if `name` is empty (after stripping) or `values` does not
            currently validate — saving an invalid configuration under a
            name would only defer the same error to whenever it is next
            loaded, with less context than reporting it now, at the
            point the user can still fix it.
        """
        stripped_name = name.strip()
        if not stripped_name:
            return {"ok": False, "message": "a preset needs a name"}
        values = self._merge_default_run_settings(values)
        try:
            SimulationParams.from_mapping(form_values_to_payload(values))
        except ValueError as error:
            return {"ok": False, "message": str(error)}
        self._preferences = self._preferences.with_named_preset(stripped_name, values)
        save_preferences(self._preferences_path, self._preferences)
        return {"ok": True}

    @_log_bridge_call
    def delete_user_preset(self, name: str) -> dict[str, Any]:
        """Delete one user-saved preset by name, persisted immediately.

        A `name` that does not exist is a silent no-op (`GuiPreferences.
        without_named_preset`'s own docstring) — the GUI's own delete
        affordance only ever offers a name it just listed.
        """
        self._preferences = self._preferences.without_named_preset(name)
        save_preferences(self._preferences_path, self._preferences)
        return {"ok": True}

    @_log_bridge_call
    def save_yaml(self, values: dict[str, str]) -> dict[str, Any]:
        """Validate the form, then save it as a `fim run`-compatible YAML file.

        Args:
            values: The same shape `validate_form` accepts.

        Returns:
            `{"ok": True, "path": "..."}` on success;
            `{"ok": False, "message": ""}` if the save dialog was
            cancelled; `{"ok": False, "message": "..."}` if the form does
            not currently validate (saving an invalid form is refused,
            the same as running one) or the write itself failed.
        """
        values = self._merge_default_run_settings(values)
        try:
            payload = form_values_to_payload(values)
            SimulationParams.from_mapping(payload)
        except ValueError as error:
            return {"ok": False, "message": str(error)}
        window = _active_window()
        if window is None:
            return {"ok": False, "message": "no active window"}
        selection = window.create_file_dialog(
            webview.FileDialog.SAVE,
            directory=str(Path.home()),
            save_filename="config.yaml",
        )
        target = _save_dialog_path(selection)
        if target is None:
            return {"ok": False, "message": ""}
        try:
            target.write_text(payload_to_yaml_text(payload), encoding="utf-8")
        except OSError as error:
            return {"ok": False, "message": str(error)}
        return {"ok": True, "path": str(target)}

    @_log_bridge_call
    def export_graph_image(self, values: dict[str, str]) -> dict[str, Any]:
        """Save a graph's own rendered canvas as a PNG file, via a native Save dialog.

        The one export path every exportable graph (the Run card's own
        canvases, the animation scrubber's current frame) shares:
        `webui/run-graph-stage.js`'s own `exportActiveGraphImage` reads
        the pixels back with `canvas.toDataURL("image/png")` (already
        the exact bitmap on screen, scrub position included, so this
        needs no second render of its own) and hands the result here —
        the same "the botanist cannot export the graphs and animations"
        gap `save_yaml`'s own config export, just above, does not cover.

        Args:
            values: `{"dataUrl": "data:image/png;base64,...",
                "suggestedFilename": "..."}` — `dataUrl` is a canvas's
                own `toDataURL("image/png")` result verbatim;
                `suggestedFilename` seeds the Save dialog's own
                filename field, never trusted as a path on its own.

        Returns:
            `{"ok": True, "path": "..."}` on success; `{"ok": False,
            "message": ""}` if the save dialog was cancelled;
            `{"ok": False, "message": "..."}` if `dataUrl` is not a PNG
            data URL, its base64 payload does not decode, or the write
            itself failed.
        """
        data_url = values.get("dataUrl", "")
        prefix = "data:image/png;base64,"
        if not data_url.startswith(prefix):
            return {"ok": False, "message": "not a PNG image"}
        try:
            image_bytes = base64.b64decode(data_url[len(prefix) :], validate=True)
        except (ValueError, binascii.Error) as error:
            return {"ok": False, "message": str(error)}
        window = _active_window()
        if window is None:
            return {"ok": False, "message": "no active window"}
        suggested = values.get("suggestedFilename") or "graph.png"
        selection = window.create_file_dialog(
            webview.FileDialog.SAVE,
            directory=str(Path.home()),
            save_filename=suggested,
        )
        target = _save_dialog_path(selection)
        if target is None:
            return {"ok": False, "message": ""}
        try:
            target.write_bytes(image_bytes)
        except OSError as error:
            return {"ok": False, "message": str(error)}
        return {"ok": True, "path": str(target)}

    @_log_bridge_call
    def get_default_max_workers(self) -> int:
        """Return the Batch tab's own default parallel-worker count.

        `max_workers` is not a `SimulationParams` field at all — it
        never reaches `form_values_to_payload` — so it has no
        `config_form` entry; this reuses `batch_runner.default_max_
        workers` directly rather than inventing a second default.
        """
        return batch_runner.default_max_workers()

    @_log_bridge_call
    def get_engine_backend_availability(self) -> dict[str, bool]:
        """Report which optional dependencies the engine selector needs.

        Configure's own `engine_backend` `<select>` offers all four legal
        values, two of which need the optional `numba` dependency to run
        at all: `"generational-vector"` imports it unconditionally
        (`fim.model.vectorized`'s own mutate step has no pure-Python
        fallback), and `"auto"` — the selector's own recommended default
        — resolves to that backend for essentially every vector-eligible
        configuration at the shipped `auto_vector_min_d`/
        `auto_vector_max_capacity` defaults. A source checkout installed
        without the `[jit]` extra can therefore select either and watch
        the run fail with `build_engine_backend`'s own "needs the
        optional numba dependency" `ValueError`.

        Reported rather than hidden: the page relabels exactly those two
        options (`screens/config-modals.js`'s own
        `applyEngineBackendAvailability`) instead of removing them, so
        every legal value still round-trips through save/load — the same
        reason all four are listed in the first place (GUI engine-backend
        selector design doc `20260911-claude-sonnet-5-gui-engine-backend-
        selector-design.md`, approach A3 alongside B3).

        Delegates to `fim.engine.backends.numba_is_available` through the module
        rather than importing the function by name, deliberately: that
        function is module-level "specifically so a test can monkeypatch
        it directly" (its own docstring), and a `from ... import` would
        bind a copy at import time and quietly defeat exactly that hook.

        Returns:
            `{"numba": True}` when the optional `numba` dependency can be
            imported in this install, `{"numba": False}` otherwise.
        """
        return {"numba": engine_backends.numba_is_available()}

    @_log_bridge_call
    def get_significant_digits(self) -> int:
        """Return the GUI's current display-rounding precision.

        Mirrors `get_default_max_workers`'s own "let the page ask
        rather than duplicate a default" shape — nothing today calls
        this outside a test, since the View menu's own items each
        carry a fixed literal digit count rather than reflecting the
        current selection (`_build_menu`'s own comment on why: native
        menu items here have no dynamic-checkmark support to reflect
        back).
        """
        return self._significant_digits

    @_log_bridge_call
    def set_significant_digits(self, digits: int) -> dict[str, Any]:
        """Change the GUI's display-rounding precision (View menu).

        Purely cosmetic and "no scientific record": every persisted run
        artifact keeps full float precision regardless of this value
        (`_DEFAULT_DISPLAY_SIGNIFICANT_DIGITS`'s own comment). Takes
        effect starting with the next `format_statistic` call a running
        or future screen makes — an already-open Screen 3/4 was
        formatted once, at push time, and is not retroactively
        reformatted. A valid change is saved to `self._preferences`
        immediately (`fim.gui.preferences`'s own "synchronous, no
        debounce" design choice), so it survives to the next launch —
        distinct from the "no record" property above, which is only
        ever about a *run's own* output, never this GUI-local setting.

        Returns:
            `{"ok": True, "digits": digits}` on success; `{"ok": False,
            "message": ...}` if `digits` falls outside `[_MIN_
            SIGNIFICANT_DIGITS, _MAX_SIGNIFICANT_DIGITS]` — double-
            precision floats carry roughly seventeen significant
            decimal digits, so anything past that bound would just
            print noise, not real information.
        """
        if not _MIN_SIGNIFICANT_DIGITS <= digits <= _MAX_SIGNIFICANT_DIGITS:
            return {
                "ok": False,
                "message": (
                    "significant digits must be between "
                    f"{_MIN_SIGNIFICANT_DIGITS} and {_MAX_SIGNIFICANT_DIGITS}"
                ),
            }
        self._significant_digits = digits
        self._preferences = self._preferences.with_significant_digits(digits)
        save_preferences(self._preferences_path, self._preferences)
        return {"ok": True, "digits": digits}

    @_log_bridge_call
    def get_diagnostic_logging(self) -> dict[str, Any]:
        """Return Settings' "Diagnostic logging" choice, and whether it applies.

        Returns:
            `{"level": "normal" | "detailed", "editable": bool,
            "governedBy": str | None}`. `editable` is `False` while
            `governedBy` (`--logging-config` or a `FIM_LOG*` variable)
            sets logging instead; the field then shows a hint.
        """
        return {
            "level": "detailed" if self._preferences.log_level else "normal",
            "editable": self._logging_governed_by is None,
            "governedBy": self._logging_governed_by,
        }

    @_log_bridge_call
    def set_diagnostic_logging(self, level: str) -> dict[str, Any]:
        """Save and apply Settings' "Diagnostic logging" choice.

        Applied at once, and at every later launch: "detailed" records
        DEBUG lines in `fim.log` for a problem report; "normal" returns
        to the usual level.

        Args:
            level: `"normal"` or `"detailed"`.

        Returns:
            `{"ok": True, "level": level}`, or `{"ok": False, "message":
            str}` for an unknown level or while something else governs
            logging.
        """
        if level not in ("normal", "detailed"):
            return {
                "ok": False,
                "message": (
                    f"diagnostic logging must be 'normal' or 'detailed': {level!r}"
                ),
            }
        if self._logging_governed_by is not None:
            return {
                "ok": False,
                "message": f"logging is set by {self._logging_governed_by}",
            }
        log_level = "debug" if level == "detailed" else None
        self._preferences = self._preferences.with_log_level(log_level)
        save_preferences(self._preferences_path, self._preferences)
        _apply_log_level(log_level)
        logger.info("diagnostic logging set to %s", level)
        return {"ok": True, "level": level}

    @_log_bridge_call
    def get_dark_mode_override(self) -> str | None:
        """Return the saved dark-mode override, or `None` to follow the OS.

        Botanist GUI design doc `20260907-claude-sonnet-5-botanist-gui-
        redesign.md` §11.2. No in-memory instance attribute the way
        `_significant_digits` has one: nothing here reads this on a hot
        per-tick path the way a background run's own thread reads
        `_significant_digits`-adjacent state, so `self._preferences.
        dark_mode_override` is already the one place this value lives.
        """
        return self._preferences.dark_mode_override

    @_log_bridge_call
    def set_dark_mode_override(self, value: str | None) -> dict[str, Any]:
        """Change the saved dark-mode override (Configure's own field).

        Args:
            value: `"light"`, `"dark"`, or `None` to return to following
                the OS-level preference.

        Returns:
            On success, an object with `ok` set to `True` and `value`
            set to the requested override. For an unrecognized value,
            an object with `ok` set to `False` and `message` describing
            the invalid value. An unrecognized `<select>` option is a
            caller-side bug, not a value a real user could type.
        """
        if value is not None and value not in ("light", "dark"):
            return {
                "ok": False,
                "message": (
                    f"dark mode override must be 'light', 'dark', or null: {value!r}"
                ),
            }
        self._preferences = self._preferences.with_dark_mode_override(value)
        save_preferences(self._preferences_path, self._preferences)
        return {"ok": True, "value": value}

    @_log_bridge_call
    def get_default_run_settings(self) -> dict[str, str]:
        """Return the Settings dialog's own execution-default field values.

        Seeds Settings' own fields on open. Falls back to `starter_
        form_values()`'s own values for exactly `config_form.DEFAULT_
        RUN_SETTING_FIELD_NAMES`' keys when nothing has been saved yet
        (`self._preferences.default_run_settings is None`), so the
        dialog never shows a blank field the first time it opens.
        `max_workers` is not a `SimulationParams` field and so has no
        entry in `starter_form_values()`'s own base dict at all — its
        fallback is the empty string (`webui`'s own "auto" placeholder),
        the identical default `_parse_max_workers("")` already treats
        as "let the batch runner choose."

        A saved `default_run_settings` is judged field by field, on its
        own (`_effective_default_run_settings`), never by overlaying it
        on the starter configuration: these are defaults for whatever
        model runs next, and a given model cannot use some valid
        ones (`generational-vector` needs `migrant_sampling:
        continuous`), so an overlay once threw away a loaded
        preset's whole run setup and ran the starter's instead. A key
        missing from an older saved dict takes the starter's value; a
        saved value that is itself invalid is replaced by the starter's
        value for that one field and reported at launch
        (`get_startup_warnings`).
        """
        values, _problems = self._effective_default_run_settings()
        return values

    def _effective_default_run_settings(self) -> tuple[dict[str, str], list[str]]:
        """Return the run defaults in force, and what was wrong with the saved ones.

        Each of `DEFAULT_RUN_SETTING_FIELD_NAMES` is the saved value when
        one is saved and valid on its own (`config_form.run_setting_
        error`), else the starter's value. Nothing is checked against a
        model: whether a default suits the configuration being run is
        decided when that configuration is validated, so the message can
        name the actual conflict.

        Returns:
            The values, plus `max_workers` (saved verbatim; blank means
            automatic), and one plain-language sentence per saved value
            that was invalid and so not used. A saved dict merely
            missing a key (one saved by an older version) is not a
            problem worth reporting.
        """
        saved = self._preferences.default_run_settings or {}
        starter = starter_form_values()
        values: dict[str, str] = {}
        problems: list[str] = []
        for key in DEFAULT_RUN_SETTING_FIELD_NAMES:
            if key not in saved:
                values[key] = starter[key]
                continue
            error = run_setting_error(key, saved[key])
            if error is None:
                values[key] = saved[key]
                continue
            values[key] = starter[key]
            problems.append(
                f"Your saved Settings default for {key} ({saved[key]!r}) is "
                f"not valid ({error}), so {starter[key]!r} is used instead. "
                "Open Settings and save to choose a value."
            )
        values["max_workers"] = saved.get("max_workers", "")
        return values, problems

    @_log_bridge_call
    def get_expert_settings_info(self) -> list[dict[str, str]]:
        """Return how Settings lists the Expert Settings.

        Returns:
            One entry per Expert Setting, grouped and in display order:
            `name` (the form key is `expert_<name>`), `group`, `label`,
            `help`, `default` and `range`, all text
            (`fim.config.expert.describe_expert_settings`). The values
            themselves travel with the other run defaults
            (`get_default_run_settings`, keys `expert_<name>`).
        """
        return describe_expert_settings()

    @_log_bridge_call
    def set_default_run_settings(self, values: dict[str, str]) -> dict[str, Any]:
        """Validate and persist Settings' own execution-default field values.

        A real, reported request: fields describing "how the
        computation runs" (execution engine, replicate/generation
        budgets, convergence-loop timing, replicate confidence, JIT,
        the `auto` backend's own threshold pair, and worker/concurrency
        limits) move out of the per-run Configure form and into one
        global-default home here — `starter_form_values`'s own
        `overrides` parameter is what every subsequent fresh-form call
        (`get_starter_form`, `get_initial_form`) reads this back
        through, and `start_run`/`validate_form`'s own submission-time
        merge (below) fills the same fields into a run Configure's own
        form no longer submits at all.

        Args:
            values: One string per `config_form.DEFAULT_RUN_SETTING_
                FIELD_NAMES` entry, plus `max_workers` — Settings' own
                fields, collected by `settings.js`.

        Returns:
            An object with `ok` set to `True` on success. If a value is
            invalid on its own, or two contradict each other (`jit`
            against the backend, the window against the cap), `ok` is
            `False` and `message` contains the validation error, worded
            as `SimulationParams` words it (`config_form.validate_run_
            settings`). Values are deliberately not checked against any
            model — the starter's or another — since they are defaults
            for whatever model runs next; a default a particular model
            cannot use is reported when that model is run. A key
            `values` omits takes the starter's value. `max_workers` is
            not validated (`_parse_max_workers` treats any text as
            "auto") and is saved verbatim alongside the validated subset.
        """
        starter = starter_form_values()
        subset = {
            key: values.get(key, starter[key])
            for key in DEFAULT_RUN_SETTING_FIELD_NAMES
        }
        try:
            validate_run_settings(subset)
        except ValueError as error:
            return {"ok": False, "message": str(error)}
        subset["max_workers"] = values.get("max_workers", "")
        self._preferences = self._preferences.with_default_run_settings(subset)
        save_preferences(self._preferences_path, self._preferences)
        return {"ok": True}

    @_log_bridge_call
    def get_results_location(self) -> dict[str, Any]:
        """Return where results/logs/Study data live now, and whether Settings can
        edit it.

        `20260918-claude-sonnet-5-configurable-storage-root-design.md`
        (`selby/restricted`) §7 — backs both the Settings dialog's own
        "Storage location" field and the first-launch Welcome panel's
        identical field (§5, Option D4).

        Returns:
            An object containing the current results-directory `path`
            and an `editable` flag. `editable` is `False` whenever
            something more specific than a previously saved Settings
            value already governs `results_directory()` for this
            process — an active `--root`/`--results-directory` flag or
            `FIM_HOME`/`FIM_RESULTS_DIRECTORY` — matching
            `_apply_saved_results_location_override`'s own check:
            editing the field would have no effect until that
            flag/variable is removed, and the page shows a read-only
            hint instead of a saveable input.
        """
        overridden_elsewhere = (
            paths.results_directory_override() is not None
            or bool(os.environ.get("FIM_RESULTS_DIRECTORY"))
            or paths.root_override() is not None
            or bool(os.environ.get("FIM_HOME"))
        )
        return {
            "path": str(paths.results_directory()),
            "editable": not overridden_elsewhere,
        }

    @_log_bridge_call
    def set_results_location(self, path: str) -> dict[str, Any]:
        """Persist a new default results/logs location, effective next launch.

        Option D1 (`20260918-...-configurable-storage-root-design.md`
        §5/§6): deliberately does *not* call `paths.set_results_
        directory_override` itself — this session's own already-showing
        Home stays exactly as it is; `fim.gui.app._apply_saved_results_
        location_override` is what applies a saved value, once, the
        *next* time the app starts.

        Args:
            path: The chosen directory — created if it does not exist
                yet (`Path.mkdir(parents=True, exist_ok=True)`, the same
                "validate by attempting it, not by guessing" discipline
                a run's own output directory already gets from `fim.
                paths.atomic_directory`).

        Returns:
            An object with `ok` set to `True` on success. If `path`
            cannot be created or is not a writable directory, `ok` is
            `False` and `message` describes the error.
        """
        target = Path(path)
        try:
            target.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            return {"ok": False, "message": str(error)}
        if not target.is_dir():
            return {"ok": False, "message": f"not a directory: {target}"}
        self._preferences = self._preferences.with_results_location_override(
            str(target)
        )
        save_preferences(self._preferences_path, self._preferences)
        return {"ok": True}

    @_log_bridge_call
    def browse_for_results_location(self) -> dict[str, Any]:
        """Browse for a results/logs directory via the OS's own native folder picker.

        Returns:
            An object with `ok` set to `True` and `path` set to the
            selected directory. If the dialog is cancelled, `ok` is
            `False` and `path` is empty. This mirrors `load_yaml`'s
            cancelled-dialog result, the convention every
            dialog-backed bridge method follows, using
            `webview.FileDialog.FOLDER` in place of `OPEN`.
        """
        window = _active_window()
        if window is None:
            return {"ok": False, "path": ""}
        selection = window.create_file_dialog(webview.FileDialog.FOLDER)
        if not selection:
            return {"ok": False, "path": ""}
        return {"ok": True, "path": selection[0]}

    @_log_bridge_call
    def get_welcome_dismissed(self) -> bool:
        """Return whether the first-launch welcome panel has already been shown.

        Botanist GUI design doc `20260907-claude-sonnet-5-botanist-gui-
        redesign.md` §10. `initializeRunView` (`run-view-initial.js`)
        calls this once, at launch, to decide whether to show the panel
        at all.
        """
        return self._preferences.welcome_dismissed

    @_log_bridge_call
    def dismiss_welcome(self) -> None:
        """Record that the first-launch welcome panel has been shown.

        One-directional (`GuiPreferences.with_welcome_dismissed`'s own
        docstring) — called once, whichever of the panel's own two
        actions the user picks, never un-called.
        """
        self._preferences = self._preferences.with_welcome_dismissed()
        save_preferences(self._preferences_path, self._preferences)

    @_log_bridge_call
    def get_statistics_catalog(self) -> dict[str, Any]:
        """Return the statistic catalog and which statistics are shown.

        The page builds every statistics row, results-table column and
        convergence checkbox from this (`webui/statistics-catalog.js`),
        so the Python catalog (`fim.statistics.catalog`) is the one place a
        statistic is defined.

        Returns:
            `{"statistics": [...], "shown": [...], "defaultShown": [...]}`:
            every catalog entry in display order (`catalog_payload`), the
            keys currently shown, and the keys a fresh install shows.
        """
        shown = self._preferences.shown_statistics
        return {
            "statistics": catalog_payload(),
            "shown": list(default_shown_keys() if shown is None else shown),
            "defaultShown": list(default_shown_keys()),
        }

    @_log_bridge_call
    def set_shown_statistics(self, keys: list[str] | None) -> dict[str, Any]:
        """Remember which statistics are shown (Settings, "Statistics shown").

        Display only, except for the five expensive statistics ($E_{ST}$,
        $K_{ST}$, `A_CGD`, `Delta`, `MI`): showing any of them makes every
        later run track all five each generation, which lengthens runs,
        and hiding them all stops that (`_track_expensive_statistics_
        text`). A saved run's results never change.

        Args:
            keys: Catalog keys to show; unknown keys are ignored and an
                empty list hides every statistic. `None` returns to the
                catalog's defaults.

        Returns:
            `{"ok": True, "shown": [...]}`, the keys kept, in catalog order.
        """
        wanted = set(keys or ())
        kept = (
            None
            if keys is None
            else tuple(entry.key for entry in CATALOG if entry.key in wanted)
        )
        self._preferences = self._preferences.with_shown_statistics(kept)
        save_preferences(self._preferences_path, self._preferences)
        return {
            "ok": True,
            "shown": list(default_shown_keys() if kept is None else kept),
        }

    @_log_bridge_call
    def get_pairwise_max_demes(self) -> int:
        """Return the largest deme count whose runs save `pairwise.json` in full."""
        return self._preferences.pairwise_max_demes

    @_log_bridge_call
    def get_background_work_settings(self) -> dict[str, Any]:
        """Return saved background-work settings and the derived CPU budget."""
        usable_cores = jobs.usable_core_count()
        reserved_cores = jobs.reserved_core_count(
            usable_cores,
            self._preferences.reserved_cores,
            self._preferences.reserved_cores_percent,
        )
        reserve_mode = (
            "percent"
            if self._preferences.reserved_cores_percent is not None
            else "cores"
        )
        reserve_value = (
            self._preferences.reserved_cores_percent
            if reserve_mode == "percent"
            else self._preferences.reserved_cores
        )
        return {
            "runPriority": self._preferences.run_priority,
            "reserveMode": reserve_mode,
            "reserveValue": reserve_value,
            "usableCores": usable_cores,
            "reservedCores": reserved_cores,
            "workerBudget": self._worker_budget(),
            "memoryReserveMode": self._preferences.memory_reserve_mode,
            "memoryReserveValue": self._preferences.memory_reserve_value,
        }

    @_log_bridge_call
    def set_background_work_settings(
        self,
        run_priority: str,
        reserve_mode: str,
        reserve_value: int,
        memory_reserve_mode: str = "auto",
        memory_reserve_value: int = 0,
    ) -> dict[str, Any]:
        """Save priority and CPU/memory reserves for jobs started afterward."""
        try:
            self._preferences = self._preferences.with_background_work_settings(
                run_priority=run_priority,
                reserve_mode=reserve_mode,
                reserve_value=reserve_value,
                memory_reserve_mode=memory_reserve_mode,
                memory_reserve_value=memory_reserve_value,
            )
        except ValueError as error:
            return {"ok": False, "message": str(error)}
        save_preferences(self._preferences_path, self._preferences)
        return {"ok": True, **self.get_background_work_settings()}

    @_log_bridge_call
    def get_memory_status(self) -> dict[str, Any]:
        """Return current memory availability and pause controls when needed."""
        active_jobs = self._jobs.active_jobs()
        if not active_jobs:
            return {"ok": True, "warning": False, "jobs": []}
        try:
            reading = jobs.read_memory()
            reserve = jobs.memory_reserve_bytes(
                reading.total_bytes,
                self._preferences.memory_reserve_mode,
                self._preferences.memory_reserve_value,
            )
        except (jobs.MemoryReadError, ValueError) as error:
            return {"ok": False, "message": str(error), "jobs": []}
        warning = reading.available_bytes < reserve
        warning_jobs = [
            {
                "jobId": job.job_id,
                "name": job.display_name or f"{job.kind.capitalize()} {job.job_id[:8]}",
                "kind": job.kind,
            }
            for job in active_jobs
        ]
        return {
            "ok": True,
            "warning": warning,
            "availableBytes": reading.available_bytes,
            "totalBytes": reading.total_bytes,
            "reservedBytes": reserve,
            "jobs": warning_jobs if warning else [],
        }

    @_log_bridge_call
    def set_pairwise_max_demes(self, max_demes: int) -> dict[str, Any]:
        """Set the largest deme count whose runs save every pair's statistics.

        Args:
            max_demes: A positive integer. Larger values save bigger files
                (about 52 MB per run at 1024 demes) and take longer to
                write; any pair can still be recomputed from the saved
                trajectory above the limit.

        Returns:
            `{"ok": True, "value": max_demes}`, or `{"ok": False,
            "message": ...}`.
        """
        if (
            isinstance(max_demes, bool)
            or not isinstance(max_demes, int)
            or max_demes < 1
        ):
            return {"ok": False, "message": "the deme limit must be a positive integer"}
        self._preferences = self._preferences.with_pairwise_max_demes(max_demes)
        save_preferences(self._preferences_path, self._preferences)
        return {"ok": True, "value": max_demes}

    @_log_bridge_call
    def get_startup_warnings(self) -> list[str]:
        """Drain and return any warnings collected while loading saved preferences.

        One-shot: returns the warnings collected so far and clears them,
        so a second call (a page reload, a second screen re-checking)
        never re-shows an already-acknowledged warning. Called by
        `webui/app.js` once, right after the first screen mounts —
        `Api.__init__` runs too early to show anything itself: there is
        no screen yet to display an inline `{"ok": False, "message":
        ...}` error against (`fim.gui.preferences.load_preferences`'s
        own docstring on why this exists instead of one).
        """
        warnings, self._startup_warnings = self._startup_warnings, []
        return warnings

    @_log_bridge_call
    def get_live_deme_pair(self, job_id: str | None = None) -> tuple[int, int] | None:
        """Return the deme pair the Progress screen's live selector wants, or `None`.

        A bound-method reference to *this*, not a snapshot of its
        return value, is what `_start_scalar_run`/`_start_batch_run`
        actually thread into `_drain_run_messages`/`_drain_batch_
        messages` — each background thread calls it fresh on every
        tick, so a selection made mid-run affects the very next push,
        unlike `_significant_digits`'s own thread-start snapshot.
        """
        record = self._active_run_record(job_id)
        if record is not None:
            return record.live_deme_pair
        return self._live_deme_pair if job_id is None else None

    @_log_bridge_call
    def set_live_deme_pair(
        self,
        first_deme: int | None,
        second_deme: int | None,
        job_id: str | None = None,
    ) -> dict[str, Any]:
        """Set (or clear) the deme pair a running simulation's progress pushes include.

        The Progress screen's own live counterpart to Screens 3/4/5's
        "Compare demes directly" selector (`get_deme_pair_panel`/`get_
        batch_deme_pair_panel`/`get_animation_deme_pair_frames`) —
        those each recompute one already-*completed* run's own pair on
        demand; this instead tells a *currently running* simulation's
        own background thread which pair to keep including in every
        subsequent push, since polling a static trajectory on demand
        makes no sense for one still being written.

        No range validation here (unlike `set_significant_digits`'s own
        bounds check) — this setter has no `d` or points on hand to
        validate against. `first_deme == second_deme` needs none at
        all: it is a deliberate self-comparison (P1 item 6 of the
        2026-09-06 open-issues doc; `deme_pair_panel`'s own docstring),
        permitted in both `app.js`'s shared `wireDemePairSelector` and
        here. An out-of-range pair reaching a push anyway (a stale
        selection from a previous run with a different `d`) is caught
        per-tick instead, where real data exists to catch it against
        (`_drain_run_messages`/`_push_batch_progress`'s own `deme_pair_
        panel` call, wrapped to skip that one tick's `pairPanel` rather
        than crash the whole push).

        Args:
            first_deme: 1-based deme number for the X axis, or `None`
                (with `second_deme` also `None`) to clear the selection
                back to the default panel — no UI trigger reaches this
                any more (the page's own "Show overview" button was
                later removed), but the clearing behavior itself
                stays, directly callable and directly tested.
            second_deme: 1-based deme number for the Y axis, or `None`.

        Returns:
            `{"ok": True}` always — nothing here can fail validation on
            its own terms; see the docstring above for why.
        """
        record = self._active_run_record(job_id)
        if record is None:
            if job_id is not None or self._jobs.active_jobs():
                return {"ok": False, "message": "no active run"}
            self._live_deme_pair = (
                None
                if first_deme is None or second_deme is None
                else (first_deme, second_deme)
            )
            return {"ok": True}
        record.live_deme_pair = (
            None
            if first_deme is None or second_deme is None
            else (first_deme, second_deme)
        )
        self._refresh_legacy_job_state()
        return {"ok": True}

    @_log_bridge_call
    def list_recent_runs(self) -> list[dict[str, Any]]:
        """List every run under `results/`, newest first (`doc/fim-gui-design.md` §9).

        `fim.gui.recent_runs.list_recent_runs` is unchanged from the
        Tk-era build (no `tkinter` import today, needs none tomorrow) —
        this bridge method adds little logic of its own beyond calling
        it and reshaping each `RecentRun` into a JSON-ready dict.
        `trajectoryPath` is joined here, in Python (`pathlib.Path`'s
        own platform-correct separator), rather than the page
        concatenating `directory` and `"trajectory.tlog"` itself —
        string-joining a path client-side would silently produce a
        mixed-separator path on Windows. `None` for a batch row: it has
        no single trajectory of its own to open.
        """
        return [
            {
                "runId": run.run_id,
                # See `_home_run_row`'s own comment: the botanist-facing
                # name is the directory, not the content-hash `runId`.
                "directoryName": run.directory.name,
                "directory": str(run.directory),
                "resourceKey": _run_resource_key(run.directory),
                "trajectoryPath": (
                    None
                    if run.is_batch
                    else str(run.directory / TRAJECTORY_LOG_FILENAME)
                ),
                "endedAt": run.ended_at,
                "label": run.label,
                "isBatch": run.is_batch,
            }
            for run in recent_runs.list_recent_runs()
        ]

    @_log_bridge_call
    def list_home_runs(self) -> list[dict[str, Any]]:
        """List every run, enriched with its own config summary and final statistics.

        Home enrichment design doc `20260909-claude-sonnet-5-home-
        enrichment-design.md` (`selby/restricted`), approach A1: the
        identical row set/order `list_recent_runs` already returns
        (`RecentRun.manifest` is what makes reusing it possible without
        a second `manifest.json` read per row), plus one more small,
        already-computed file read per row — `report.json` for a
        scalar run, `summary.json` for a batch — never a `trajectory.
        jsonl` read or any new engine computation. `list_recent_runs`
        itself stays unchanged: Compare's own recent-runs table and
        "Open a run…"'s own generation/differentiation-q controls never
        asked for this heavier per-row read, so neither pays for it.

        Returns:
            One dict per run/batch, newest first — see `_home_run_row`
            for the exact shape. Every returned run, including one
            already claimed by a Study, is included: the Run/Study/
            Experiment hierarchy design (`20260917-claude-sonnet-5-run-
            study-experiment-hierarchy-design.md`, `selby/restricted`,
            §6) has the client, not this method, decide which rows
            belong under "Unsorted" versus inside a Study — it already
            has `list_studies`'s own `runDirectories` for exactly that.
        """
        digits = self._significant_digits
        return [
            _home_run_row(run, digits=digits) for run in recent_runs.list_recent_runs()
        ]

    @_log_bridge_call
    def list_studies(self) -> list[dict[str, Any]]:
        """List every Study, oldest first (matching `groups.list_studies`'s own order).

        Returns:
            One dict per Study: `{"studyId", "name", "description",
            "documentation", "runCount", "createdAt", "runDirectories",
            "sweepPointCount", "readOnly", "closed", "lifecycle"}`.
            `readOnly` marks a read-only example Study (read-only
            examples design §3). `closed` marks a Study whose run list
            is frozen until it is reopened; `lifecycle` is its derived
            summary (`group_lifecycle.GroupSummary.to_dict`).
            `runCount` is the number of member
            runs that still exist (the length of `runDirectories`),
            not the manifest's own count. `sweepPointCount` is the number of
            planned points for a sweep Study and `None` for one
            assembled by hand. `runDirectories`
            is each member run's directory resolved to the same string
            form `list_home_runs`'s own `"directory"` field uses, so the
            client can match a Home row to its Study by plain string
            equality (design doc §6: "which runs are already claimed by
            a Study" is decided client-side from this list, not by a
            second bridge round trip per row).
        """
        results = paths.results_directory()
        rows = []
        for study in groups.list_studies(results=results):
            directories = [
                str(directory)
                for directory in groups.study_run_directories(study, results=results)
            ]
            rows.append(
                {
                    "studyId": study.study_id,
                    "name": study.name,
                    "description": study.description,
                    "documentation": study.documentation,
                    # The runs that exist, not the manifest's own count: a run
                    # deleted out of band (or a throwaway one recorded from
                    # outside `results/`) stays in the manifest, and a header
                    # claiming 339 runs above a list of five is not a count.
                    "runCount": len(directories),
                    "createdAt": study.created_at,
                    "runDirectories": directories,
                    "sweepPointCount": _sweep_point_count(study),
                    "sweepFailedCount": _sweep_failed_count(study, results),
                    "readOnly": study.read_only,
                    "closed": study.closed,
                    "lifecycle": group_lifecycle.study_summary(
                        study, results=results
                    ).to_dict(),
                }
            )
        return rows

    @_log_bridge_call
    def list_experiments(self) -> list[dict[str, Any]]:
        """List every Experiment, oldest first.

        Returns:
            One dict per Experiment: `{"experimentId", "name",
            "description", "documentation", "studyCount", "createdAt",
            "studyIds", "readOnly", "closed", "lifecycle"}`,
            `readOnly` marking a read-only example Experiment and
            `closed`/`lifecycle` meaning what they mean for a Study; an
            Experiment's summary counts a Run shared by two of its
            Studies once.
            `studyIds` lets the client find an Experiment's own member
            Studies directly from `list_studies`'s own already-fetched
            result — expanding an Experiment row needs no bridge call of
            its own (design doc §6).
        """
        results = paths.results_directory()
        # Heals an Experiment left listing Studies that were deleted before
        # `delete_study` learned to detach them.
        groups.prune_missing_studies(results=results)
        return [
            {
                "experimentId": experiment.experiment_id,
                "name": experiment.name,
                "description": experiment.description,
                "documentation": experiment.documentation,
                "studyCount": experiment.study_count,
                "createdAt": experiment.created_at,
                "studyIds": list(experiment.study_ids),
                "readOnly": experiment.read_only,
                "closed": experiment.closed,
                "lifecycle": group_lifecycle.experiment_summary(
                    experiment, results=results
                ).to_dict(),
            }
            for experiment in groups.list_experiments(results=results)
        ]

    @_log_bridge_call
    def get_study_run_summary(self, study_id: str) -> dict[str, Any]:
        """List one Study's own member Runs, enriched exactly like `list_home_runs`.

        Fetched lazily, only the first time a Study row's own expand
        control is clicked (`webui/screens/open-run.js`'s own
        `expandStudyGroup`) — the same "approach B1" reasoning
        `get_batch_replicate_summary` already established one level
        down: a Study with many member runs should not make every
        *other*, still-collapsed Study or Experiment pay for resolving
        its own runs' config summaries and statistics.

        Returns:
            `{"ok": True, "runs": [...]}`, each entry `_home_run_row`'s
            own shape; `{"ok": False, "message": ...}` if `study_id`
            does not exist. A member directory that no longer exists on
            disk is silently skipped (`fim.persistence.groups.
            study_run_directories`'s own "one missing thing does not
            hide everything else" precedent), never a partial failure.
        """
        try:
            study = groups.get_study(study_id)
        except ValueError as error:
            return {"ok": False, "message": str(error)}
        digits = self._significant_digits
        runs = [
            run
            for directory in groups.study_run_directories(study)
            if (run := _recent_run_at_directory(directory)) is not None
        ]
        return {"ok": True, "runs": [_home_run_row(run, digits=digits) for run in runs]}

    @_log_bridge_call
    def create_study(
        self,
        name: str,
        description: str = "",
        experiment_id: str | None = None,
        documentation: str = "",
    ) -> dict[str, Any]:
        """Create a new, empty Study, inside an Experiment when one is given.

        Blank `description`/`documentation` are stored as unset.

        Returns:
            `{"ok": True, "studyId": ...}` on success; `{"ok": False,
            "message": ...}` if `name` is blank after stripping or the
            Experiment does not exist (nothing is created then).
        """
        try:
            study = groups.create_study(
                name,
                description.strip() or None,
                documentation=documentation.strip() or None,
            )
            if experiment_id:
                try:
                    groups.add_study_to_experiment(experiment_id, study.study_id)
                except ValueError:
                    groups.delete_study(study.study_id)
                    raise
        except ValueError as error:
            return {"ok": False, "message": str(error)}
        return {"ok": True, "studyId": study.study_id}

    @_log_bridge_call
    def create_experiment(
        self, name: str, description: str = "", documentation: str = ""
    ) -> dict[str, Any]:
        """Create a new, empty Experiment. See `create_study`."""
        try:
            experiment = groups.create_experiment(
                name,
                description.strip() or None,
                documentation=documentation.strip() or None,
            )
        except ValueError as error:
            return {"ok": False, "message": str(error)}
        return {"ok": True, "experimentId": experiment.experiment_id}

    @_log_bridge_call
    def get_details(self, kind: str, identifier: str) -> dict[str, Any]:
        """Read one Experiment's, Study's or Run's current name and description.

        What the details dialog opens with (`webui/screens/details.js`),
        read fresh from disk each time.

        Args:
            kind: `"experiment"`, `"study"`, or `"run"`.
            identifier: The Experiment or Study id, or the run's directory.

        Returns:
            `{"ok": True, "details": ...}`, in `_group_details_payload`'s
            shape for a grouping and `_run_details_payload`'s for a run;
            `{"ok": False, "message": ...}` if nothing of that kind and id
            exists.
        """
        if kind == "run":
            run_directory = Path(identifier)
            if not (run_directory / "manifest.json").is_file():
                return {"ok": False, "message": f"not a run directory: {identifier}"}
            return {"ok": True, "details": _run_details_payload(run_directory)}
        try:
            if kind == "study":
                return {
                    "ok": True,
                    "details": _group_details_payload(groups.get_study(identifier)),
                }
            if kind == "experiment":
                return {
                    "ok": True,
                    "details": _group_details_payload(
                        groups.get_experiment(identifier)
                    ),
                }
        except (OSError, ValueError) as error:
            return {"ok": False, "message": str(error)}
        return {"ok": False, "message": f"unknown kind: {kind}"}

    @_log_bridge_call
    def update_study_details(
        self, study_id: str, name: str, description: str, documentation: str
    ) -> dict[str, Any]:
        """Rename a Study and replace its description and documentation.

        The details dialog's Save (`webui/screens/details.js`). Blank
        `description`/`documentation` clear the field.

        Returns:
            `{"ok": True, "details": ...}` (`_group_details_payload`'s
            shape) on success; `{"ok": False, "message": ...}` if the
            Study does not exist or `name` is blank.
        """
        try:
            study = groups.update_study_details(
                study_id,
                name=name,
                description=description,
                documentation=documentation,
            )
        except ValueError as error:
            return {"ok": False, "message": str(error)}
        return {"ok": True, "details": _group_details_payload(study)}

    @_log_bridge_call
    def update_experiment_details(
        self, experiment_id: str, name: str, description: str, documentation: str
    ) -> dict[str, Any]:
        """Rename an Experiment and replace its description and documentation.

        See `update_study_details`.
        """
        try:
            experiment = groups.update_experiment_details(
                experiment_id,
                name=name,
                description=description,
                documentation=documentation,
            )
        except ValueError as error:
            return {"ok": False, "message": str(error)}
        return {"ok": True, "details": _group_details_payload(experiment)}

    @_log_bridge_call
    def update_run_details(
        self, directory: str, name: str, description: str
    ) -> dict[str, Any]:
        """Replace a run's name and description (its `metadata.json` sidecar).

        Blank text clears a field; a run may have neither. The run's own
        `manifest.json` is never touched (`fim.persistence.run_metadata`).

        Returns:
            `{"ok": True, "details": ...}` (`_run_details_payload`) on
            success; `{"ok": False, "message": ...}` if `directory` is not
            a run directory or the sidecar cannot be written.
        """
        run_directory = Path(directory)
        if not (run_directory / "manifest.json").is_file():
            return {"ok": False, "message": f"not a run directory: {directory}"}
        try:
            metadata = replace_run_metadata(
                run_directory,
                name=name.strip() or None,
                description=description.strip() or None,
            )
        except (OSError, ValueError) as error:
            return {"ok": False, "message": str(error)}
        logger.debug("renamed run %s: %s", run_directory, metadata.name)
        return {"ok": True, "details": _run_details_payload(run_directory)}

    @_log_bridge_call
    def get_run_context(
        self, directory: str | None = None, study_id: str | None = None
    ) -> dict[str, Any]:
        """Name the run the Run card shows, and the Study and Experiment it is in.

        The Run card's title shows the Experiment's name in place of a
        generic "FIM simulation", and every name in it carries its own
        description (`webui/screens/details.js`).

        Args:
            directory: A finished run's directory, or `None` before a run
                exists (Configure's initial conditions, a run in flight).
            study_id: The Study Configure has selected, if any. With no
                `directory`, the context is this Study's (the default
                Study when `None`); with one, it is preferred among the
                Studies that hold the run.

        Returns:
            `{"ok": True, "run": ... | None, "study": ... | None,
            "experiment": ... | None}`, `run` in `_run_details_payload`'s
            shape and the others in `_group_details_payload`'s. A grouping
            that cannot be found is `None`, never an error: the title then
            falls back to its generic text.
        """
        run: dict[str, Any] | None = None
        study: groups.StudyManifest | None = None
        if directory:
            run_directory = Path(directory)
            run = _run_details_payload(run_directory)
            chosen = _prefer_non_default(
                groups.studies_containing_run(run_directory), study_id
            )
            study = chosen if isinstance(chosen, groups.StudyManifest) else None
        else:
            # No Study chosen means the default one, which is where such a
            # run will be filed (`_attach_finished_run_to_study`). Read
            # only, never created here: a getter must not add a Study as a
            # side effect, so before the default exists the title falls
            # back to its generic text.
            try:
                study = groups.get_study(study_id or groups.DEFAULT_STUDY_ID)
            except (OSError, ValueError):
                study = None
        experiment: groups.ExperimentManifest | None = None
        if study is not None:
            chosen_experiment = _prefer_non_default(
                groups.experiments_containing_study(study.study_id), None
            )
            if isinstance(chosen_experiment, groups.ExperimentManifest):
                experiment = chosen_experiment
        return {
            "ok": True,
            "run": run,
            "study": _group_details_payload(study) if study is not None else None,
            "experiment": (
                _group_details_payload(experiment) if experiment is not None else None
            ),
        }

    @_log_bridge_call
    def ensure_default_study(self) -> dict[str, Any]:
        """Materialize the always-present default Study/Experiment, idempotently.

        Home's own tree (`20260918-claude-sonnet-5-home-tree-reorg-
        design.md`, `selby/restricted`, §1) needs a real, clickable
        default Study row visible on a checkout that has never run
        anything, not only once a run's own `study_id=None` resolution
        (`_attach_finished_run_to_study`) happens to create it as a
        side effect — otherwise "a botanist can just 'do a run'" has no
        row to click "Create run…" on. Called by `screens/open-run.js`'s
        own `refreshRecentRuns` only when a visit's own `list_studies`/
        `list_experiments` both come back empty, never eagerly at
        launch, so a checkout that already has any Study/Experiment
        never gains this call at all.
        """
        study = groups.ensure_default_study()
        return {"ok": True, "studyId": study.study_id}

    @_log_bridge_call
    def ensure_examples(self) -> dict[str, Any]:
        """Seed the bundled examples when the Examples experiment is missing.

        Read-only examples design §4.2: Home's `refreshRecentRuns` calls
        this when a visit's `list_experiments` has no
        `experiment-examples` (deleted out of band, or a results
        location chosen after launch). When the Experiment exists this
        does nothing at all; the app-start seeding (`main`) already
        brought it up to date.

        Returns:
            `{"ok": True, "changed": bool}`, `changed` saying whether
            anything was written or removed (so Home refetches only
            then); `{"ok": False, "message": ...}` when seeding failed.
        """
        experiment_path = groups.experiment_manifest_path(seed.EXAMPLES_EXPERIMENT_ID)
        if experiment_path.is_file():
            return {"ok": True, "changed": False}
        report = _seed_bundled_examples()
        if report is None:
            return {"ok": False, "message": "the bundled examples could not be seeded"}
        return {"ok": True, "changed": report.changed}

    @_log_bridge_call
    def add_run_to_study(self, study_id: str, directory: str) -> dict[str, Any]:
        """Add one existing Run directory to a Study; idempotent.

        Returns:
            `{"ok": True}` on success; `{"ok": False, "message": ...}`
            if `study_id` does not exist.
        """
        try:
            groups.add_run_to_study(study_id, Path(directory))
        except ValueError as error:
            return {"ok": False, "message": str(error)}
        return {"ok": True}

    @_log_bridge_call
    def add_study_to_experiment(
        self, experiment_id: str, study_id: str
    ) -> dict[str, Any]:
        """Add one existing Study to an Experiment; idempotent.

        Returns:
            `{"ok": True}` on success; `{"ok": False, "message": ...}`
            if either id does not exist.
        """
        try:
            groups.add_study_to_experiment(experiment_id, study_id)
        except ValueError as error:
            return {"ok": False, "message": str(error)}
        return {"ok": True}

    @_log_bridge_call
    def set_experiment_closed(self, experiment_id: str, closed: bool) -> dict[str, Any]:
        """Close or reopen an Experiment.

        Closing is refused while a Run of one of its Studies is running
        (`group_lifecycle.close_experiment`); it never stops a Run.

        Returns:
            `{"ok": True, "closed": closed}` on success; `{"ok": False,
            "message": ...}` if the Experiment does not exist, is
            read-only, or has a Run in progress.
        """
        action = (
            group_lifecycle.close_experiment
            if closed
            else group_lifecycle.reopen_experiment
        )
        try:
            experiment = action(experiment_id)
        except ValueError as error:
            return {"ok": False, "message": str(error)}
        return {"ok": True, "closed": experiment.closed}

    @_log_bridge_call
    def set_study_closed(self, study_id: str, closed: bool) -> dict[str, Any]:
        """Close or reopen a Study.

        A closed Study's run list cannot change, and it cannot be deleted
        or emptied, until it is reopened. Closing is refused while one of
        its Runs is running (`group_lifecycle.close_study`); it never stops
        a Run.

        Returns:
            `{"ok": True, "closed": closed}` on success; `{"ok": False,
            "message": ...}` if the Study does not exist, is read-only, or
            has a Run in progress.
        """
        action = group_lifecycle.close_study if closed else group_lifecycle.reopen_study
        try:
            study = action(study_id)
        except ValueError as error:
            return {"ok": False, "message": str(error)}
        return {"ok": True, "closed": study.closed}

    @_log_bridge_call
    def delete_study(self, study_id: str) -> dict[str, Any]:
        """Delete a Study and the Runs only it references.

        A Run is a link to a computed configuration, and may be linked from
        several Studies; a Run another Study also links is kept (only this
        Study's link goes), so deleting one Study never deletes a Run out
        from under another.

        A read-only example Run the Study holds is kept too
        (`groups.delete_study`), and counted as kept.

        Returns:
            `{"ok": True, "deletedRunCount": N, "keptRunCount": K,
            "readOnlyRunCount": R}` on success, `K` counting every kept
            Run (shared or read-only) and `R` the read-only ones among
            them; `{"ok": False, "message": ...}` if `study_id` does not
            exist or the Study itself is read-only.
        """
        try:
            kept, read_only = _kept_run_counts(study_id)
            if study_id == groups.DEFAULT_STUDY_ID:
                # Built in and always present: "deleting" it empties it, so
                # the next run has somewhere to land and Home never shows
                # the default Experiment claiming a Study it cannot open.
                deleted = groups.clear_study_runs(study_id)
            else:
                deleted = groups.delete_study(study_id)
        except ValueError as error:
            return {"ok": False, "message": str(error)}
        return {
            "ok": True,
            "deletedRunCount": deleted.run_count - kept,
            "keptRunCount": kept,
            "readOnlyRunCount": read_only,
        }

    @_log_bridge_call
    def delete_study_runs(self, study_id: str) -> dict[str, Any]:
        """Delete the Runs only this Study references, and keep the Study.

        Selecting a Study row for deletion removes the Study as well, and
        selecting each Run one at a time does not scale to a Study with
        thousands; this empties a Study in one step. A Run another Study
        also links is unlinked, not deleted.

        A read-only example Run stays in the Study and counts as kept.

        Returns:
            `{"ok": True, "deletedRunCount": N, "keptRunCount": K,
            "readOnlyRunCount": R}` (see `delete_study`), or `{"ok":
            False, "message": ...}` if the Study does not exist or is
            read-only.
        """
        try:
            kept, read_only = _kept_run_counts(study_id)
            cleared = groups.clear_study_runs(study_id)
        except ValueError as error:
            return {"ok": False, "message": str(error)}
        return {
            "ok": True,
            "deletedRunCount": cleared.run_count - kept,
            "keptRunCount": kept,
            "readOnlyRunCount": read_only,
        }

    @_log_bridge_call
    def delete_experiment(self, experiment_id: str) -> dict[str, Any]:
        """Delete an Experiment, its Studies, and their Runs. See `delete_study`.

        A read-only Study the Experiment holds is kept
        (`groups.delete_experiment`) and not counted as deleted.

        Returns:
            `{"ok": True, "deletedStudyCount": N}` on success; `{"ok":
            False, "message": ...}` if `experiment_id` does not exist or
            is read-only.
        """
        try:
            if experiment_id == groups.DEFAULT_EXPERIMENT_ID:
                # Built in and always present, like the default Study: its
                # other Studies are deleted and the default Study emptied,
                # but the two containers stay.
                deleted = groups.get_experiment(experiment_id)
                deleted_count = sum(
                    1
                    for study_id in deleted.study_ids
                    if self.delete_study(study_id)["ok"]
                )
            else:
                read_only_count = _read_only_study_count(experiment_id)
                deleted = groups.delete_experiment(experiment_id)
                deleted_count = deleted.study_count - read_only_count
        except ValueError as error:
            return {"ok": False, "message": str(error)}
        return {"ok": True, "deletedStudyCount": deleted_count}

    @_log_bridge_call
    def copy_study(self, study_id: str, name: str) -> dict[str, Any]:
        """Copy a Study's own run list into a new, independent Study.

        Returns:
            `{"ok": True, "studyId": ...}` on success; `{"ok": False,
            "message": ...}` if `study_id` does not exist or `name` is
            blank.
        """
        try:
            copied = groups.copy_study(study_id, name=name)
        except ValueError as error:
            return {"ok": False, "message": str(error)}
        return {"ok": True, "studyId": copied.study_id}

    @_log_bridge_call
    def get_sweepable_keys(self) -> list[dict[str, Any]]:
        """Return every parameter a sweep may vary, with its axis metadata."""
        return sweep_bridge.sweepable_keys_payload()

    @_log_bridge_call
    def plan_sweep(
        self, values: dict[str, str], request: dict[str, Any]
    ) -> dict[str, Any]:
        """Enumerate and validate a sweep without running anything.

        Args:
            values: The Configure form's values, the base configuration.
            request: `{"axes": [...], "seedPolicy": ...}`; see
                `fim.gui.sweep_bridge.spec_from_request`.

        Returns:
            `fim.gui.sweep_bridge.plan_payload`'s dictionary, marking
            each point whose run already exists, or `{"ok": False,
            "message": ...}`.
        """
        try:
            spec = self._sweep_spec(values, request)
        except ValueError as error:
            return {"ok": False, "message": str(error)}
        plan = enumerate_points(spec)
        payload = sweep_bridge.plan_payload(spec, plan)
        if plan.points:
            payload["concurrency"] = self._concurrency_payload(
                values, request, plan.points[0].params, int(payload["newCount"])
            )
            payload["cost"]["pointsAtOnce"] = payload["concurrency"]["pointsAtOnce"]
        return payload

    def _sweep_run_options(
        self, values: dict[str, str], request: dict[str, Any]
    ) -> tuple[int | None, int | None]:
        """Return `(points_at_once, max_workers)` for a sweep: the request's
        choice (`None`, "auto") and Settings' "max workers"."""
        merged = self._merge_default_run_settings(values)
        requested = str(request.get("pointsAtOnce", "auto"))
        at_once = int(requested) if requested.isdigit() and int(requested) > 0 else None
        return at_once, _parse_max_workers(merged.get("max_workers", ""))

    def _concurrency_payload(
        self,
        values: dict[str, str],
        request: dict[str, Any],
        point_params: Mapping[str, Any],
        points: int,
    ) -> dict[str, Any]:
        """Describe how the sweep would spread its points over the machine."""
        at_once, max_workers = self._sweep_run_options(values, request)
        params = SimulationParams.from_mapping(point_params)
        budget = self._worker_budget()
        remaining = self._remaining_worker_cores()
        chosen = resolve_concurrency(
            points=points,
            params=params,
            requested=at_once,
            max_workers=max_workers,
            cores=self._sweep_core_limit(at_once, remaining, budget),
        )
        required = chosen.points_at_once * (chosen.workers_per_point or 1)
        return {
            "pointsAtOnce": chosen.points_at_once,
            "workersPerPoint": chosen.workers_per_point,
            "cores": required,
            "automatic": at_once is None,
            "remainingCores": remaining,
            "admissible": remaining > 0 and required <= remaining,
        }

    @staticmethod
    def _sweep_core_limit(requested: int | None, remaining: int, budget: int) -> int:
        """Use half the full budget for auto, all remaining capacity if explicit."""
        if requested is None:
            return max(1, min(remaining, budget // 2))
        return max(1, remaining)

    def _sweep_required_cores(
        self,
        params: SimulationParams,
        points: int,
        requested: int | None,
        max_workers: int | None,
    ) -> tuple[int, int, int, int]:
        """Return requested points, per-point workers, and total slot demand."""
        budget = self._worker_budget()
        remaining = self._remaining_worker_cores()
        execution_cores = self._sweep_core_limit(requested, remaining, budget)
        chosen = resolve_concurrency(
            points=points,
            params=params,
            requested=requested,
            max_workers=max_workers,
            cores=execution_cores,
        )
        return (
            chosen.points_at_once,
            chosen.workers_per_point or 1,
            chosen.points_at_once * (chosen.workers_per_point or 1),
            execution_cores,
        )

    @_log_bridge_call
    def start_sweep(
        self,
        values: dict[str, str],
        request: dict[str, Any],
        study_id: str | None = None,
        confirmed: bool = False,
        memory_confirmed: bool = False,
    ) -> dict[str, Any]:
        """Run the Configure form as a sweep, into a Study, on a background thread.

        What Run does when Configure's Sweep box is on. The Study is the
        one chosen on Configure: it becomes the sweep's home (its stored
        spec and plan), keeping any Runs it already has. With no Study
        chosen, a new one named for the axes is created. A Study that
        already holds a sweep is refused.

        Progress reaches the page as `fim.onSweepEvent(...)` pushes.
        Refused while a run or another sweep is in flight, and, for a plan
        at or over the size threshold, until `confirmed` is true.

        Returns:
            `{"ok": True, "studyId": ..., "total": N, "jobId": ...}`; or
            `{"ok": False, "message": ...}`, with `"needsConfirmation":
            True (and `"total"`) for an unconfirmed large plan.
        """
        started = False
        job: jobs.JobRecord | None = None
        try:
            window = _active_window()
            if window is None:
                return {"ok": False, "message": "no active window"}
            try:
                spec = self._sweep_spec(values, request)
                plan = enumerate_points(spec)
                if plan.needs_confirmation and not confirmed:
                    return {
                        "ok": False,
                        "needsConfirmation": True,
                        "total": len(plan.points),
                        "message": (
                            f"this sweep has {len(plan.points)} points; "
                            "run again to confirm"
                        ),
                    }
                at_once, max_workers = self._sweep_run_options(values, request)
                params = SimulationParams.from_mapping(spec.base)
                _chosen_points, _workers_per_point, required, execution_cores = (
                    self._sweep_required_cores(
                        params,
                        len(plan.points),
                        at_once,
                        max_workers,
                    )
                )
                remaining = self._remaining_worker_cores()
                admission_refusal: dict[str, Any] | None
                if required > remaining:
                    admission_refusal = {
                        "ok": False,
                        "message": self._capacity_refusal(required, remaining),
                    }
                else:
                    admission_refusal = self._memory_admission_response(
                        params, required, confirmed=memory_confirmed
                    )
                if admission_refusal is not None:
                    return admission_refusal
                job, refusal = self._admit_sweep(required)
                if refusal is not None or job is None:
                    return {"ok": False, "message": refusal}
                if study_id:
                    study = attach_sweep_to_study(study_id, spec, plan)
                else:
                    study = create_sweep_study(spec, plan, _default_sweep_name(spec))
                job.display_name = study.name
            except ValueError as error:
                return {"ok": False, "message": str(error)}
            assert job is not None
            self._start_sweep_thread(
                window,
                study.study_id,
                job_id=job.job_id,
                retry_failed=False,
                points_at_once=at_once,
                max_workers=max_workers,
                cores=execution_cores,
            )
            started = True
            return {
                "ok": True,
                "studyId": study.study_id,
                "total": len(plan.points),
                "jobId": job.job_id,
                "priority": job.priority,
            }
        finally:
            # Nothing started means no sweep thread will ever release the
            # claim, so release it here (`start_run`'s identical pattern).
            if not started and job is not None:
                self._release_sweep_claim(job.job_id)

    @_log_bridge_call
    def resume_sweep(
        self,
        study_id: str,
        retry_failed: bool = False,
        points_at_once: int | None = None,
        rerun: bool = False,
        memory_confirmed: bool = False,
    ) -> dict[str, Any]:
        """Run the points of an existing sweep Study that are still missing.

        Args:
            study_id: A sweep Study.
            retry_failed: Also retry the points that failed before.
            points_at_once: Points to run at the same time, or `None` for
                automatic.
            rerun: Also recompute every finished point and compare it with
                its stored result bit for bit (a match replaces the old run;
                a difference keeps both and is reported). A completed re-run
                is recorded as the sweep's verification.

        Returns:
            `{"ok": True, "studyId": ..., "jobId": ...}` when work starts,
            `{"ok": True, "studyId": ..., "jobId": None, "noWork": True}`
            when nothing needs to run, or `{"ok": False, "message": ...}`.
        """
        window = _active_window()
        if window is None:
            return {"ok": False, "message": "no active window"}
        return self._resume_sweep_with_window(
            window,
            study_id,
            retry_failed=retry_failed,
            points_at_once=points_at_once,
            rerun=rerun,
            memory_confirmed=memory_confirmed,
        )

    def _resume_sweep_with_window(
        self,
        window: _EvaluatesJs,
        study_id: str,
        *,
        retry_failed: bool,
        points_at_once: int | None,
        rerun: bool,
        memory_confirmed: bool,
    ) -> dict[str, Any]:
        """Admit and start one Study's pending sweep work."""
        started = False
        job: jobs.JobRecord | None = None
        try:
            try:
                study = groups.get_study(study_id)
                sweep_bridge.status_payload(study)
                pending_points = pending_sweep_point_count(
                    study_id,
                    retry_failed=retry_failed,
                    rerun=rerun,
                )
            except ValueError as error:
                return {"ok": False, "message": str(error)}
            if pending_points == 0:
                return {
                    "ok": True,
                    "studyId": study_id,
                    "jobId": None,
                    "noWork": True,
                }
            saved = self._merge_default_run_settings({})
            spec = sweep_spec_of(study)
            max_workers = _parse_max_workers(saved.get("max_workers", ""))
            params = SimulationParams.from_mapping(spec.base)
            _chosen_points, _workers_per_point, required, execution_cores = (
                self._sweep_required_cores(
                    params,
                    pending_points,
                    points_at_once,
                    max_workers,
                )
            )
            remaining = self._remaining_worker_cores()
            if required > remaining:
                return {
                    "ok": False,
                    "message": self._capacity_refusal(required, remaining),
                }
            memory_response = self._memory_admission_response(
                params, required, confirmed=memory_confirmed
            )
            if memory_response is not None:
                return memory_response
            job, refusal = self._admit_sweep(required)
            if refusal is not None or job is None:
                return {"ok": False, "message": refusal}
            job.display_name = study.name
            self._start_sweep_thread(
                window,
                study_id,
                job_id=job.job_id,
                retry_failed=retry_failed,
                rerun=rerun,
                points_at_once=points_at_once,
                max_workers=max_workers,
                cores=execution_cores,
            )
            started = True
            return {
                "ok": True,
                "studyId": study_id,
                "jobId": job.job_id,
                "priority": job.priority,
            }
        finally:
            if not started and job is not None:
                self._release_sweep_claim(job.job_id)

    @_log_bridge_call
    def cancel_sweep(self, job_id: str | None = None) -> None:
        """Stop one sweep: its current point is cancelled, and the rest skipped."""
        active = tuple(job for job in self._jobs.active_jobs() if job.kind == "sweep")
        record = (
            next((job for job in active if job.job_id == job_id), None)
            if job_id is not None
            else active[0]
            if len(active) == 1
            else None
        )
        cancel_event = record.cancel_event if record is not None else None
        if not active and job_id is None:
            cancel_event = self._sweep_cancel_event
        if cancel_event is not None:
            cancel_event.set()

    @_log_bridge_call
    def get_sweep_status(self, study_id: str) -> dict[str, Any]:
        """Return a sweep Study's planned points with their derived states."""
        try:
            payload = sweep_bridge.status_payload(groups.get_study(study_id))
        except ValueError as error:
            return {"ok": False, "message": str(error)}
        payload["active"] = any(
            job.kind == "sweep" and job.study_id == study_id
            for job in self._jobs.active_jobs()
        ) or (
            not self._jobs.active_jobs()
            and self._sweep_cancel_event is not None
            and self._sweep_study_id == study_id
        )
        return payload

    @_log_bridge_call
    def get_sweep_results(self, study_id: str) -> dict[str, Any]:
        """Return a sweep Study's finished points and their statistics."""
        try:
            return sweep_bridge.results_payload(groups.get_study(study_id))
        except ValueError as error:
            return {"ok": False, "message": str(error)}

    @_log_bridge_call
    def estimate_sweep_cost(
        self, values: dict[str, str], request: dict[str, Any]
    ) -> dict[str, Any]:
        """Estimate the time and disk of the sweep's new points by measuring the engine.

        Separate from `plan_sweep` because the first measurement of a size
        class takes a few seconds (the result is remembered beside the
        preferences file), and a plan is redrawn on every edit. Points whose
        run already exists cost nothing and are left out.

        Args:
            values: The Configure form's values, the base configuration.
            request: As for `plan_sweep`.

        Returns:
            `{"ok": True, "time", "disk", "probe", "cost"}`, the three
            sentences of `fim.sweep_cost.describe_cost` and the cost as
            numbers; `{"ok": True, "none": True, "time": ...}` when every
            point is already computed; or `{"ok": False, "message": ...}`.
        """
        try:
            spec = self._sweep_spec(values, request)
        except ValueError as error:
            return {"ok": False, "message": str(error)}
        plan = enumerate_points(spec)
        existing = sweep_bridge.reusable_run_ids(plan)
        new = tuple(point for point in plan.points if point.run_id not in existing)
        if not plan.points:
            return {"ok": False, "message": "the sweep has no valid points"}
        if not new:
            return {
                "ok": True,
                "none": True,
                "time": "nothing to run: every point is already computed",
            }
        at_once, max_workers = self._sweep_run_options(values, request)
        chosen = resolve_concurrency(
            points=len(new),
            params=SimulationParams.from_mapping(new[0].params),
            requested=at_once,
            max_workers=max_workers,
        )
        cache = ThroughputCache(
            self._preferences_path.with_name("sweep-throughput.json")
        )
        try:
            cost = probed_cost(
                spec,
                SweepPlan(new, (), 0, plan.grid_size),
                EngineProbe(),
                points_at_once=chosen.points_at_once,
                workers_per_point=chosen.workers_per_point or 1,
                cache=cache,
            )
        except (ValueError, OSError, RuntimeError) as error:
            return {"ok": False, "message": f"could not estimate: {error}"}
        lines = describe_cost(cost, cores=chosen.cores)
        assert lines is not None
        return {
            "ok": True,
            "time": lines.time,
            "disk": lines.disk,
            "probe": lines.probe,
            "cost": cost.to_dict(),
        }

    @_log_bridge_call
    def get_sweep_eta(self, study_id: str) -> dict[str, Any]:
        """Say how much of a sweep is left and how long it may take.

        Worked out from the points that have finished
        (`fim.sweep_status.read_sweep_status`), so it sharpens as the sweep
        goes, and read from files, so it works while the sweep runs.

        Returns:
            `{"ok": True, "text": ..., "done", "total", "remainingPoints"}`
            or `{"ok": False, "message": ...}`.
        """
        try:
            status = read_sweep_status(study_id)
        except ValueError as error:
            return {"ok": False, "message": str(error)}
        remaining = status.remaining
        return {
            "ok": True,
            "text": describe_remaining(status),
            "done": status.counts.get("done", 0),
            "total": status.total,
            "remainingPoints": remaining.points if remaining is not None else None,
        }

    @_log_bridge_call
    def get_sweep_series(
        self,
        study_id: str,
        x: str,
        statistic: str,
        by: str | None,
        held: dict[str, Any],
    ) -> dict[str, Any]:
        """Return a statistic as response curves across a sweep's axes.

        Args:
            study_id: A sweep Study.
            x: The swept key along each curve.
            statistic: A statistic's catalog key.
            by: A second swept key giving one curve per value, or `None`.
            held: A value for every axis that is neither `x` nor `by`.

        Returns:
            `{"ok": True, "series": [{"byValue", "points": [...]}, ...]}`,
            or `{"ok": False, "message": ...}` for an unknown axis or a
            missing held value. A point not yet finished is left out.
        """
        return sweep_bridge.series_payload(
            study_id, x, statistic, by=by or None, held=held
        )

    @_log_bridge_call
    def get_sweep_trajectories(
        self,
        study_id: str,
        statistic: str,
        by: str | None,
        held: dict[str, Any],
    ) -> dict[str, Any]:
        """Return how each point approached equilibrium, for the overlay chart.

        Args:
            study_id: A sweep Study.
            statistic: A statistic's catalog key.
            by: A swept key giving one curve per value, or `None`.
            held: A value for every swept key that is not `by`.

        Returns:
            `{"ok": True, "series": [{"byValue", "points": [{"generations",
            "mean", "low", "high", "std", "count", "quorum", ...}]}]}` with
            at most 512 samples per point, or `{"ok": False, "message": ...}`
            for an unknown axis. A point with no readable history is left out.
        """
        return sweep_bridge.trajectories_payload(
            study_id, statistic, by=by or None, held=held
        )

    @_log_bridge_call
    def compare_sweeps(
        self,
        study_ids: list[str],
        statistic: str,
        on: list[str] | None,
        labels: list[str] | None,
    ) -> dict[str, Any]:
        """Compare one statistic across two or more sweeps (`fim.sweep_compare`).

        Nothing is stored; the comparison is worked out on each call.

        Args:
            study_ids: Two or more sweep Studies.
            statistic: A statistic's catalog key, or an empty string for a
                default ($D$, else $G_{ST}$, else the first they have).
            on: The axes to join on, or `None` for every shared axis.
            labels: A label for each Study, or `None` for the Study names.

        Returns:
            `{"ok": True, "statistic", "available", "on", "labels", "axes",
            "pairing", "seedPolicies", "baseDifferences", "points"}`, or
            `{"ok": False, "message": ...}` with the reason a comparison
            cannot be made.
        """
        return sweep_bridge.comparison_payload(
            study_ids, statistic, on=on or None, labels=labels or None
        )

    @_log_bridge_call
    def get_sweep_theory(
        self, study_id: str, coordinates: list[dict[str, Any]]
    ) -> dict[str, Any]:
        """Return the closed-form predictions at arbitrary sweep coordinates.

        For the sweep results card's theory overlay and its theory and
        difference heat maps. Each entry of `coordinates` is a mapping of
        axis key to value; it is applied to the Study's stored base the
        way a sweep point is (`fim.sweep.apply_coordinates`), and the
        predictions are those of `equilibrium_numeric_predictions`
        (restricted to plain numbers). A point the closed form does not
        cover (a non-island topology, per-deme `N`) yields `None` for
        every statistic, never an error.

        Returns:
            `{"ok": True, "values": [{statistic: number | None}, ...]}`,
            one entry per requested coordinate, in order; or `{"ok":
            False, "message": ...}`.
        """
        try:
            spec = sweep_spec_of(groups.get_study(study_id))
        except ValueError as error:
            return {"ok": False, "message": str(error)}
        return {"ok": True, "values": [theory_at(spec.base, e) for e in coordinates]}

    @_log_bridge_call
    def export_sweep_table(
        self, study_id: str, options: dict[str, Any]
    ) -> dict[str, Any]:
        """Save a sweep's results as a tidy table, via a native Save dialog.

        Writes the CSV (or JSON Lines, for a `.jsonl` file name) and the
        `.meta.json` sidecar beside it (`fim.sweep_table.ResultTable`). The
        dialog asks before replacing a file, so an existing table is
        overwritten once the researcher has chosen it.

        Args:
            study_id: A sweep Study.
            options: `{"statistics": [names] | "all", "withTheory": bool,
                "wide": bool, "includeUnfinished": bool}`; every key is
                optional (the defaults are $D$ and $G_{ST}$, no theory, the
                long form, finished points only).

        Returns:
            `{"ok": True, "path": ..., "sidecar": ...}` on success; `{"ok":
            False, "message": ""}` if the dialog was cancelled; `{"ok":
            False, "message": ...}` if the Study is not a sweep, has nothing
            finished to write, or the write failed.
        """
        try:
            table = ResultTable.read(study_id)
        except ValueError as error:
            return {"ok": False, "message": str(error)}
        if not table.statistic_names():
            return {"ok": False, "message": "no finished points to save yet"}
        window = _active_window()
        if window is None:
            return {"ok": False, "message": "no active window"}
        slug = re.sub(r"[^A-Za-z0-9._-]+", "-", table.name).strip("-") or "sweep"
        selection = window.create_file_dialog(
            webview.FileDialog.SAVE,
            directory=str(Path.home()),
            save_filename=f"{slug}.csv",
        )
        target = _save_dialog_path(selection)
        if target is None:
            return {"ok": False, "message": ""}
        statistics = options.get("statistics")
        chosen: list[str] | str | None = (
            statistics
            if statistics == ALL_STATISTICS
            else [str(name) for name in statistics]
            if isinstance(statistics, list)
            else None
        )
        with_theory = bool(options.get("withTheory"))
        include_unfinished = bool(options.get("includeUnfinished"))
        try:
            if target.suffix == ".jsonl":
                sidecar = table.to_jsonl(
                    target,
                    statistics=chosen,
                    with_theory=with_theory,
                    include_unfinished=include_unfinished,
                    overwrite=True,
                )
            else:
                sidecar = table.to_csv(
                    target,
                    statistics=chosen,
                    wide=bool(options.get("wide")),
                    with_theory=with_theory,
                    include_unfinished=include_unfinished,
                    overwrite=True,
                )
        except (ValueError, OSError) as error:
            return {"ok": False, "message": str(error)}
        return {"ok": True, "path": str(target), "sidecar": str(sidecar)}

    def _busy_message(self) -> str | None:
        """Return why a sweep cannot start now, or `None` if it can.

        Called only from `_claim_sweep`, with `self._jobs.lock` already
        held -- the check and the claim this answer feeds into must
        happen atomically, so no caller outside `_claim_sweep` should
        call this directly.
        """
        if self._sweep_cancel_event is not None:
            return "a sweep is already running"
        if self._run_in_flight:
            return "a run is in progress; wait for it to finish first"
        return None

    def _sweep_spec(self, values: dict[str, str], request: dict[str, Any]) -> SweepSpec:
        """Build a `SweepSpec` from the Configure form and the page's axes."""
        merged = self._merge_default_run_settings(values)
        base = form_values_to_payload(merged)
        return sweep_bridge.spec_from_request(base, request)

    def _start_sweep_thread(
        self,
        window: _EvaluatesJs,
        study_id: str,
        *,
        job_id: str,
        retry_failed: bool,
        rerun: bool = False,
        points_at_once: int | None = None,
        max_workers: int | None = None,
        cores: int,
    ) -> None:
        """Run `study_id`'s sweep on a daemon thread, pushing each event.

        The registry record owns this sweep's cancellation event, id, and
        reservation; the thread never reads mutable state from another job.
        """
        record = self._jobs.active_job(job_id)
        assert record is not None and record.cancel_event is not None
        cancel_event = record.cancel_event
        record.study_id = study_id
        self._refresh_legacy_job_state()

        def push(event: SweepEvent) -> None:
            _push_sweep_event(window, event, self._publisher, self._jobs, job_id)

        pairwise_max_demes = self._preferences.pairwise_max_demes

        def work() -> None:
            try:
                run_sweep(
                    study_id,
                    LocalPointRunner(pairwise_max_demes=pairwise_max_demes),
                    push,
                    cancel_event,
                    retry_failed=retry_failed,
                    rerun=rerun,
                    points_at_once=points_at_once,
                    max_workers=max_workers,
                    cores=cores,
                    process_points=True,
                    priority=record.priority,
                    max_attempts=DEFAULT_SWEEP_MAX_ATTEMPTS,
                )
            except Exception as error:
                # A thread that dies silently leaves the page showing a sweep
                # that never finishes, so every failure becomes an error event.
                logger.exception("sweep %s failed", study_id)
                _push_sweep_error(
                    window,
                    str(error) or type(error).__name__,
                    self._publisher,
                    self._jobs,
                    job_id,
                )
            finally:
                delivered = threading.Event()

                def release_after_finished() -> None:
                    """Release the sweep slot after the page evaluates `finished`."""
                    self._release_sweep_claim(job_id, retain_snapshot=True)
                    delivered.set()

                _push_job_event(
                    window,
                    self._publisher,
                    self._jobs,
                    job_id,
                    "finished",
                    {},
                    on_delivered=release_after_finished,
                )
                delivered.wait()

        thread = threading.Thread(target=work, daemon=True)
        record.supervisor = thread
        self._refresh_legacy_job_state()
        thread.start()

    @_log_bridge_call
    def copy_experiment(self, experiment_id: str, name: str) -> dict[str, Any]:
        """Copy an Experiment's own study list into a new, independent Experiment.

        Returns:
            `{"ok": True, "experimentId": ...}` on success; `{"ok":
            False, "message": ...}` if `experiment_id` does not exist or
            `name` is blank.
        """
        try:
            copied = groups.copy_experiment(experiment_id, name=name)
        except ValueError as error:
            return {"ok": False, "message": str(error)}
        return {"ok": True, "experimentId": copied.experiment_id}

    @_log_bridge_call
    def delete_runs(self, directories: list[str]) -> dict[str, Any]:
        """Delete every one of `directories` outright, skipping any already gone.

        The "Select/Delete/Delete all" idiom Home's own bulk-selection
        toolbar needs (a real, reported gap: thousands of Unsorted runs
        could not realistically be deleted one at a time through the
        GUI) — one round trip for the whole selection, rather than one
        per directory, matters once a selection reaches into the
        thousands.

        All-or-nothing with respect to read-only example runs
        (`groups.delete_runs`): if any of `directories` is read-only,
        nothing at all is deleted and the refusal is reported.

        Returns:
            `{"ok": True, "deletedCount": N}` — `N` is how many of
            `directories` actually existed and were removed; a
            directory already gone (deleted out of band, or a stale
            selection from before a refresh) is not an error.
            `{"ok": False, "message": ...}` if any directory is a
            read-only run, or is not confined under the results
            directory and an actual Run (`groups.delete_runs`'s own
            `UnsafeRunReferenceError`, this project's own 2026-10-25
            project review, finding G-1 -- an empty string used to
            resolve to, and delete, the process's own working
            directory); the message names every offending entry.
        """
        try:
            deleted_count = groups.delete_runs(directories)
        except (groups.ReadOnlyError, groups.UnsafeRunReferenceError) as error:
            return {"ok": False, "message": str(error)}
        return {"ok": True, "deletedCount": deleted_count}

    @_log_bridge_call
    def delete_selected(self, items: list[dict[str, str]]) -> dict[str, Any]:
        """Delete selected results/groupings or unlink selected example rows.

        Home's own universal Select/Select all/Delete idiom (`20260918-
        claude-sonnet-5-home-tree-reorg-design.md`, `selby/restricted`,
        §5), generalizing `delete_runs`'s own existing bulk idiom to
        also cover Study and Experiment rows, replacing each row's own
        former standalone "Delete…" button.

        Experiments are deleted first, then Studies, then bare Run
        directories — top-down, so an Experiment's own cascade (through
        its Studies to their Runs) happens exactly once, and a Study or
        Run also separately selected alongside its own already-deleted
        parent is silently tolerated (`delete_study`/`delete_runs`'s
        own existing "an already-missing target is not an error"
        policy) rather than double-counted or treated as a failure.

        Args:
            items: One `{"kind": "run", "directory": ...}`/`{"kind":
                "study", "studyId": ...}`/`{"kind": "experiment",
                "experimentId": ...}` per selected row. A read-only Run
                linked into an editable Study uses `{"kind": "run-link",
                "studyId": ..., "directory": ...}` to remove only that link.
                A saved run (Home's Saved runs table) is `{"kind":
                "object", "objectId": ...}`.

        A `run-link` selection removes only the named editable Study's
        membership, keeping the example's files and other memberships.
        All link targets are validated before any changes.

        Read-only items are refused up front, all or nothing: if any
        selected Experiment, Study, or Run is read-only, nothing at all
        is deleted (the same rule `delete_runs` applies to runs). A
        read-only Run merely *inside* a selected editable Study (sent as
        a Run item too, since Home's selection cascades) is not a
        refusal: it is skipped, and deleting that Study keeps it
        (`groups.delete_study`).

        Saved runs are deleted first, all or none: one still executing
        refuses the whole selection before anything else is touched.

        Returns:
            `{"ok": True, "deletedRunCount": N, "deletedStudyCount": M,
            "deletedExperimentCount": K, "deletedObjectCount": J}` — each
            count is how many of that kind actually still existed and
            were removed. `{"ok": False, "message": ...}` when the
            selection holds a read-only item or an executing saved run;
            the message names them.
        """
        refusal = _read_only_selection_message(items)
        if refusal is not None:
            return {"ok": False, "message": refusal}
        try:
            deleted_object_count = object_bridge.delete_many(
                [item["objectId"] for item in items if item.get("kind") == "object"]
            )
        except (LifecycleError, OSError) as error:
            return {"ok": False, "message": str(error)}
        implied = _runs_in_selected_groups(items)
        # Validate every unlink before any deletion. A forged or stale
        # selection must not alter an example Study or delete example data.
        try:
            _remove_selected_run_links(items)
        except (OSError, ValueError, KeyError) as error:
            return {"ok": False, "message": str(error)}
        deleted_experiment_count = 0
        for item in items:
            if item.get("kind") != "experiment":
                continue
            if self.delete_experiment(item["experimentId"])["ok"]:
                deleted_experiment_count += 1
        deleted_study_count = 0
        for item in items:
            if item.get("kind") != "study":
                continue
            if self.delete_study(item["studyId"])["ok"]:
                deleted_study_count += 1
        run_directories = [
            item["directory"]
            for item in items
            if item.get("kind") == "run"
            and not (
                Path(item["directory"]).resolve() in implied
                and groups.is_run_read_only(item["directory"])
            )
        ]
        deleted_runs = self.delete_runs(run_directories)
        if not deleted_runs["ok"]:
            # Checked up front already; reached only if a run became
            # read-only in between (a re-seed from another window).
            return deleted_runs
        deleted_run_count = deleted_runs["deletedCount"]
        return {
            "ok": True,
            "deletedRunCount": deleted_run_count,
            "deletedStudyCount": deleted_study_count,
            "deletedExperimentCount": deleted_experiment_count,
            "deletedObjectCount": deleted_object_count,
        }

    @_log_bridge_call
    def get_batch_replicate_summary(self, directory: str) -> dict[str, Any]:
        """List one persisted batch's own replicates, statistics only.

        Home enrichment design doc `20260909-claude-sonnet-5-home-
        enrichment-design.md` (`selby/restricted`), approach B1: fetched
        lazily, only the first time a batch row's own expand control is
        clicked (`webui/screens/open-run.js`'s own `toggleBatchRow`),
        not folded into `list_home_runs` itself — a `results/` directory
        with many old batches would otherwise pay this cost for every
        batch shown, expanded or not. Each replicate's own directory is
        `replicate_output_directory`'s own naming
        convention (`replicate-NNN`, recovered from `replicate_run_id`),
        the same helper `start_batch_run`'s own live "Open replicate"
        already uses — no second naming scheme.

        Args:
            directory: The batch's own output directory (`RecentRun.
                directory`/`Api.list_home_runs`'s own `"directory"`),
                the parent of its `manifest.json`.

        Returns:
            `{"ok": True, "replicates": [{"replicateId", "trajectoryPath",
            "statistics"}, ...]}`, in `BatchManifest.replicate_run_ids`'s
            own stored order — `statistics` is `None` for any one
            replicate whose own `report.json` could not be read (the
            same graceful-degradation `list_home_runs` already applies,
            one row deeper: a batch's own manifest and most other
            replicates are still worth showing even if one replicate's
            file is missing). `{"ok": False, "message": ...}` if
            `directory` names no readable batch manifest at all.
        """
        try:
            manifest = read_batch_manifest(Path(directory) / "manifest.json")
        except (OSError, ValueError) as error:
            return {"ok": False, "message": str(error)}
        digits = self._significant_digits
        replicates: list[dict[str, Any]] = []
        for replicate_run_id in manifest.replicate_run_ids:
            replicate_directory = replicate_output_directory(
                Path(directory), manifest.run_id, replicate_run_id
            )
            raw_report = _read_json_object(replicate_directory / "report.json")
            statistics = (
                {
                    name: format_report_statistic(raw_report, name, digits)
                    for name in _RESULT_STATISTIC_NAMES
                    if name in raw_report
                }
                if raw_report is not None
                else None
            )
            replicates.append(
                {
                    "replicateId": replicate_run_id,
                    "trajectoryPath": str(
                        replicate_directory / TRAJECTORY_LOG_FILENAME
                    ),
                    "statistics": statistics,
                }
            )
        return {"ok": True, "replicates": replicates}

    @_log_bridge_call
    def get_batch_pair_statistics(
        self, directory: str, first_deme: int, second_deme: int
    ) -> dict[str, Any]:
        """Return the across-replicate summary of two demes' pair statistics.

        Each replicate has its own value for the pair; this reports their
        mean and confidence interval, the same way a batch summarizes every
        other statistic (`replicate_summary`). Read from each replicate's
        `pairwise.json` when it holds the matrices, otherwise recomputed
        from that replicate's final state (a run saved before the file
        existed, or above its deme-count limit).

        Args:
            directory: The batch's own directory (its `manifest.json`).
            first_deme: 1-based deme number (the scatter's x axis).
            second_deme: 1-based deme number (the y axis).

        Returns:
            `{"ok": True, "pair": [first, second], "summary": {key:
            interval}}` with an interval for every pair statistic defined
            in at least two replicates (a distance that is infinite in any
            replicate has no finite mean and is left out), or `{"ok":
            False, "message": ...}`.
        """
        try:
            manifest = read_batch_manifest(Path(directory) / "manifest.json")
            samples: dict[str, list[float]] = {key: [] for key in pair_keys()}
            for replicate_run_id in manifest.replicate_run_ids:
                replicate_directory = replicate_output_directory(
                    Path(directory), manifest.run_id, replicate_run_id
                )
                values = _replicate_pair_values(
                    replicate_directory, first_deme - 1, second_deme - 1
                )
                for key, value in values.items():
                    if value is not None:
                        samples[key].append(value)
        except (OSError, ValueError, KeyError) as error:
            return {"ok": False, "message": str(error)}
        replicate_count = len(manifest.replicate_run_ids)
        summary = {
            key: _interval_payload(
                confidence_interval(values), self._significant_digits
            )
            for key, values in samples.items()
            if len(values) == replicate_count and len(values) >= MINIMUM_DEMES
        }
        return {"ok": True, "pair": [first_deme, second_deme], "summary": summary}

    @_log_bridge_call
    def open_run(self, values: dict[str, str]) -> dict[str, Any]:
        """Re-analyze a persisted trajectory, matching `fim stats`'s own semantics.

        Reached from the recent-runs picker (a run row, a batch row's
        own "Open…", or "Open replicate" on an expanded batch) — the
        exact same operation over one replicate's own
        `trajectory.tlog`. The
        returned payload is deliberately shaped exactly like
        `_drain_run_messages`'s own `"done"` payload, so the caller can
        hand it straight to the already-built `window.fim.showResults`
        — opening a run re-renders the unified run view's own
        `completed` state unchanged (§5.2), realized here as literal
        reuse, not a second rendering path.

        Args:
            values: `{"trajectoryPath": "...", "generationMode":
                "final"|"choose", "generation": "...", "differentiation
                Orders": "..."}` — `webui/screens/open-run.js`'s own
                "Open" button always sends `{"trajectoryPath": "..."}`
                alone (final generation, no sweep); `generationMode`/
                `generation`/`differentiationOrders` remain supported
                here for any other caller that wants a specific
                generation or a q-sweep, mirroring the Tk-era
                `OpenRunScreen`'s `_parse_generation`/`_parse_
                differentiation_orders` (ported here as module-level
                functions, the same presentation-adjacent-but-toolkit-
                independent shape `_reveal_in_file_browser`/`_parse_
                max_workers` already established).

        Returns:
            `{"ok": True, "runId", "directoryName", "convergenceNote",
            "report", "panels", "statistics", "outputDirectory",
            "trajectoryPath", "generationCount", "demeCount",
            "convergenceGenerations", "convergenceHistories",
            "equilibrium", "identityRecovery"}` on success —
            `trajectoryPath` echoes this call's own resolved
            `trajectoryPath` input, matching the identical key
            `_drain_run_messages`'s own `"done"` payload carries for a
            live-just-finished run; `convergenceGenerations`/
            `convergenceHistories` are `read_persisted_convergence_
            history`'s own result (`None`/`None` for a manifest
            predating `convergence.jsonl`), restoring the identical
            trajectory-vs-generation curve a live-just-finished run's
            own payload already carries; `equilibrium`/`identityRecovery`
            are `_equilibrium_reference_payload`'s/`_identity_recovery_
            reference_payload`'s own results (botanist GUI design doc
            §6.2's two predicted-trajectory overlays), computed fresh
            from this reopened run's own manifest params, `None` when
            those params are not all plain scalars. `{"ok": False,
            "message": ...}` if no trajectory was given, the
            generation/q-sweep fields do not parse, or `fim.reanalyze.
            reanalyze_trajectory` itself raises (a trajectory-integrity
            failure, an edited file, or a generation that does not
            exist) — `message` is shown verbatim, matching `fim
            stats`'s own wording.

            When the trajectory file is absent but the run's
            `report.json` is present (a seeded example, read-only
            examples design §4.3), the result is
            `_report_only_run_payload`'s instead: the same shape with
            `reportOnly: True`, the saved statistics, and no curves.
        """
        trajectory_path_text = values.get("trajectoryPath", "")
        if not trajectory_path_text:
            return {"ok": False, "message": "no trajectory selected"}
        try:
            generation = _parse_generation(
                values.get("generationMode", "final"), values.get("generation", "")
            )
            differentiation_orders = _parse_differentiation_orders(
                values.get("differentiationOrders", "")
            )
        except ValueError as error:
            return {"ok": False, "message": str(error)}
        trajectory_path = Path(trajectory_path_text)
        try:
            materialize_outputs(trajectory_path.parent)
        except (OSError, ValueError) as error:
            return {"ok": False, "message": str(error)}
        # Legacy report-only runs still open without a trajectory.
        # Current examples restore their complete archived data above.
        if (
            not trajectory_path.exists()
            and (trajectory_path.parent / "report.json").is_file()
        ):
            return _report_only_run_payload(
                trajectory_path.parent, self._significant_digits
            )
        try:
            reanalyzed = reanalyze_trajectory(
                trajectory_path,
                generation=generation,
                differentiation_orders=differentiation_orders,
            )
            # `None` (nothing persisted, or nothing to persist yet for a
            # manifest predating this artifact) leaves the trajectory
            # panel exactly as it always has for a reopened run: no
            # curve. A genuinely mismatched digest
            # raises here, the identical "surfaced, not silently
            # ignored" tamper handling `reanalyze_trajectory` itself
            # already gives the trajectory and `report.json`.
            convergence_history = read_persisted_convergence_history(
                trajectory_path, reanalyzed.manifest
            )
        except (OSError, ValueError) as error:
            # `OSError` (its own `FileNotFoundError` case, in practice):
            # `reanalyze_trajectory`'s own `read_manifest` call raises it
            # directly for a missing/unreadable manifest — not a
            # `ValueError` `fim.reanalyze`'s own docstring documents,
            # but exactly the same "shown verbatim, matching `fim
            # stats`'s wording" case from this bridge
            # method's own caller's point of view.
            return {"ok": False, "message": str(error)}
        report = reanalyzed.report
        panels = scatter_panels(reanalyzed.state)
        return {
            "ok": True,
            "resourceKey": _run_resource_key(trajectory_path.parent),
            "runId": reanalyzed.manifest.run_id,
            "directoryName": trajectory_path.parent.name,
            "configSummary": _run_config_summary(reanalyzed.params),
            # The parameter strip's own `alleles` slot, overriding
            # `configSummary`'s own founding count with the reopened
            # generation's own scatter dots (`_panel_allele_count`'s own
            # docstring) -- the identical panel `"panels"`, below, draws.
            "currentAlleleCount": _panel_allele_count(panels[0]),
            # Sourced from the manifest, not `reanalyzed.params` directly
            # -- see `_derived_convergence_note_from_manifest`'s own
            # docstring for why a reopened run's own `params` alone
            # cannot answer this.
            "convergenceNote": _derived_convergence_note_from_manifest(
                reanalyzed.manifest, reanalyzed.params
            ),
            "report": report,
            "panels": panels,
            "statistics": {
                name: format_report_statistic(report, name, self._significant_digits)
                for name in _RESULT_STATISTIC_NAMES
            },
            "pairStatistics": _default_pair_statistics(
                reanalyzed.state, self._significant_digits
            ),
            "effectiveAlleles": _effective_allele_summary(
                report, self._significant_digits
            ),
            "literatureVisuals": literature_visual_payload(
                reanalyzed.state, reanalyzed.params
            ),
            "outputDirectory": str(trajectory_path.parent),
            "trajectoryPath": str(trajectory_path),
            "generationCount": reanalyzed.manifest.generation_count,
            "demeCount": reanalyzed.params.d,
            # `convergence_history` is `None` for a manifest predating
            # `convergence.jsonl` -- `run-view-completed.js`'s own
            # `renderTrajectory` already treats `undefined` generations/
            # histories as "nothing to draw a curve from," the identical
            # fallback a batch's own reopened payload already relies on
            # for the same two keys.
            "convergenceGenerations": (
                convergence_history[0] if convergence_history is not None else None
            ),
            "convergenceHistories": (
                convergence_history[1] if convergence_history is not None else None
            ),
            # The trajectory panel's own predicted-equilibrium overlay
            # (design doc §6.2, `_equilibrium_reference_payload`'s own
            # docstring) — computed fresh from this reopened run's own
            # manifest params (`_run_config_summary`'s own established
            # pattern of reading a manifest's params for a derived display
            # value), the same reasoning as a live run's own recompute at
            # `start_run` time: a pure function of `(N, m, mu, d)`, never
            # stale, and cheap enough to not bother caching.
            "equilibrium": _equilibrium_reference_payload(
                reanalyzed.params, FULL_PRECISION_DIGITS
            ),
            # The trajectory panel's own identity-recovery curve overlay
            # (design doc §6.2, `_identity_recovery_reference_payload`'s
            # own docstring) — same reasoning as `equilibrium` immediately
            # above: computed fresh from this reopened run's own manifest
            # params, a pure function of `(N, m)`.
            "identityRecovery": _identity_recovery_reference_payload(reanalyzed.params),
            # The closed-form D(t)/G_ST(t) curves (`_closed_form_trajectory_
            # payload`'s own docstring), fresh from the manifest's params.
            "closedForm": _closed_form_trajectory_payload(reanalyzed.params),
            # The window and tolerance the trailing mean is computed with.
            "convergence": _convergence_reference_payload(
                reanalyzed.params, reanalyzed.manifest.generation_count
            ),
        }

    @_log_bridge_call
    def open_batch(self, directory: str) -> dict[str, Any]:
        """Reopen a persisted batch, matching `open_run`'s own semantics one level up.

        `20260919-claude-sonnet-5-unified-batch-and-study-results-
        reopen-design.md` (`selby/restricted`), §1: every replicate's
        own final `state`/`report` is rediscovered fresh from its own
        `trajectory.tlog` (`reanalyze_trajectory`, the identical
        function `open_run`/`get_batch_deme_pair_panel` already use),
        never from a possibly-stale `report.json`/`summary.json` --
        this gets the identical tamper/corruption check a scalar reopen
        already has, for free, once per replicate.

        `pooledConvergenceHistories` is a byproduct of a live run's own
        `ConvergenceMonitor` and is not persisted anywhere on disk, so
        it is recomputed here rather than read: each replicate's own
        history is rebuilt from its stored states and the results
        pooled by the same function the live path uses (`_rebuilt_
        pooled_histories`). Reported as an empty `{}` only when that
        genuinely cannot be done -- fewer than two readable replicates,
        or an unreadable trajectory.

        This used to be reported as `{}` unconditionally, and because
        a pooled curve is the only trajectory a batch has, the Run
        card's own graph selector dropped the trajectory entry
        outright for every reopened batch. Reconstructing it is
        measurably multi-second on a large batch, which is what the
        Home screen's own reopen spinner (`open-run.js`'s own
        `withOpenRunBusy`) exists to cover.

        Args:
            directory: The batch's own top-level output directory
                (`RecentRun.directory`/`Api.list_home_runs`'s own
                `"directory"` field, for a row where `isBatch` is
                true).

        Returns:
            The identical shape `_batch_done_payload` returns (see its
            own docstring for every field), so `window.fim.
            enterCompletedState(result, true)` renders it exactly as it
            would a batch that just finished live. `{"ok": False,
            "message": ...}` if the batch manifest cannot be read, or
            any one replicate's own trajectory fails its integrity
            check (`reanalyze_trajectory`'s own `ValueError`/`OSError`
            cases) -- the identical failure shape `open_run` already
            uses for the same class of problem, one level up. A batch
            whose replicate trajectories are absent but whose
            `summary.json` is present (a seeded example) gets
            `_report_only_batch_payload`'s result instead.
        """
        batch_directory = Path(directory)
        try:
            materialize_outputs(batch_directory)
            manifest = read_batch_manifest(batch_directory / "manifest.json")
        except (OSError, ValueError) as error:
            return {"ok": False, "message": str(error)}
        params = manifest.params()
        # Keep the legacy report-only fallback for older saved batches.
        if (batch_directory / "summary.json").is_file() and not all(
            (
                replicate_output_directory(
                    batch_directory, manifest.run_id, replicate_run_id
                )
                / TRAJECTORY_LOG_FILENAME
            ).exists()
            for replicate_run_id in manifest.replicate_run_ids
        ):
            return _report_only_batch_payload(
                batch_directory, manifest, self._significant_digits
            )
        reports: list[FinalReport] = []
        final_states: list[ModelState] = []
        trajectory_paths: list[Path] = []
        # Every replicate shares one configuration, so the first one's
        # own manifest speaks for the whole batch -- the same source
        # `Api.open_run`'s own `_derived_convergence_note_from_manifest`
        # call already reads from, for the identical "the batch's own
        # manifest never has a real auto_derived/relaxation_time of its
        # own" reason that function's own docstring gives.
        first_replicate_manifest: RunManifest | None = None
        try:
            for replicate_run_id in manifest.replicate_run_ids:
                replicate_directory = replicate_output_directory(
                    batch_directory, manifest.run_id, replicate_run_id
                )
                trajectory_path = replicate_directory / TRAJECTORY_LOG_FILENAME
                reanalyzed = reanalyze_trajectory(trajectory_path)
                if first_replicate_manifest is None:
                    first_replicate_manifest = reanalyzed.manifest
                # `ReanalyzedGeneration.report` is typed as the broader
                # `dict[str, object]` since a caller *could* pass
                # `differentiation_orders` and get an extra key back
                # (`reanalyze_trajectory`'s own docstring) -- this call
                # never does, so the result is always genuinely
                # `FinalReport`-shaped in practice.
                reports.append(cast("FinalReport", reanalyzed.report))
                final_states.append(reanalyzed.state)
                trajectory_paths.append(trajectory_path)
        except (OSError, ValueError) as error:
            return {"ok": False, "message": str(error)}
        convergence_note = (
            _derived_convergence_note_from_manifest(first_replicate_manifest, params)
            if first_replicate_manifest is not None
            else ""
        )
        payload = _pooled_batch_payload(
            params,
            manifest.run_id,
            batch_directory,
            replicate_ids=manifest.replicate_run_ids,
            reports=reports,
            final_states=final_states,
            trajectory_paths=trajectory_paths,
            digits=self._significant_digits,
            pooled_convergence_histories_payload=_rebuilt_pooled_histories(
                manifest.replicate_run_ids,
                trajectory_paths,
                [params] * len(trajectory_paths),
                self._significant_digits,
            ),
            convergence_note=convergence_note,
        )
        return {
            "ok": True,
            "resourceKey": _run_resource_key(batch_directory),
            **payload,
        }

    @_log_bridge_call
    def open_study(self, study_id: str) -> dict[str, Any]:
        """Reopen a whole Study, pooling every member run/replicate one level up.

        `20260919-claude-sonnet-5-unified-batch-and-study-results-
        reopen-design.md` (`selby/restricted`), §2: a Study's own
        member runs are flattened to individual-replicate granularity
        before pooling -- a batch member contributes each of its own
        published replicates individually, exactly as if they had been
        separate scalar runs in the Study directly, rather than
        contributing one already-pooled mean as a single data point
        (every individual simulation is an independent draw; a batch is
        not one observation). The rest of the aggregation is `Api.
        open_batch`'s own §1 aggregation, via the same shared `_pooled_
        batch_payload`.

        Pooling never refuses on a mismatched configuration (the
        project owner's own resolution to this document's first open
        question) -- there are legitimate reasons to intentionally pool
        runs in the same parameter neighborhood. `parameterMismatches`
        instead names every field, among `N`/`d`/`m`/`mu`/`loci`/
        `mutation_model`/`migrant_sampling`, that actually varies across
        the pooled members, each with the distinct values seen -- the
        botanist, not this method, decides whether that variation is
        meaningful. Present only when something actually does vary; the
        common, homogeneous case carries no such key at all.

        Unlike `Api.open_batch`, `outputDirectory` in the returned
        payload is this checkout's own results root, not any one
        member's own directory -- a Study's own members are not all
        replicates of one shared batch directory, so there is no single
        directory "Open output folder" could point at more precisely.
        The completed view's own animated scatter scrubber
        (`get_batch_animation_frames`, keyed on exactly one batch
        manifest) does not resolve against that root and simply stays
        hidden, the identical graceful degradation it already has for
        any directory with too few frames to animate — the static
        pooled scatter (`payload.panels`, built directly from every
        member's own already-collected final state) still renders
        whenever every member shares one deme count, and degrades to an
        empty panel rather than raising when a `parameterMismatches`
        `"d"` entry means they do not (`_pooled_batch_payload`'s own
        `ValueError` fallback -- `pooled_frequency_points` cannot
        concatenate final states of differing deme shape into one
        panel, an unavoidable structural consequence of "warn, never
        refuse," not a bug).

        Args:
            study_id: The Study to reopen.

        Returns:
            The identical shape `open_batch` returns, plus
            `parameterMismatches` when present. `{"ok": False,
            "message": ...}` if no such Study exists, it has no
            readable member runs at all, or any one member's own
            trajectory fails its integrity check.
        """
        try:
            study = groups.get_study(study_id)
        except ValueError as error:
            return {"ok": False, "message": str(error)}
        if study.sweep_spec is not None:
            # Pooling every point of a sweep would blend runs that differ on
            # purpose; the sweep screen is where its points are compared.
            return {
                "ok": False,
                "message": "this study holds a sweep; open its sweep results "
                "instead of pooling its points",
            }
        reports: list[FinalReport] = []
        final_states: list[ModelState] = []
        replicate_ids: list[str] = []
        trajectory_paths: list[Path] = []
        params_list: list[SimulationParams] = []
        # The first member's own manifest speaks for the whole pooled
        # payload's own `convergenceNote`, the identical simplification
        # `params_list[0]` below already makes for `params` -- a Study's
        # own members can genuinely disagree (`parameterMismatches`,
        # below), but this field has never tried to average or choose
        # among them, only to answer "was at least the first member's
        # own convergence_burn_in/max_generations auto-derived."
        first_manifest: RunManifest | None = None
        try:
            for directory in groups.study_run_directories(study):
                recent = _recent_run_at_directory(directory)
                if recent is None:
                    continue
                if recent.is_batch:
                    batch_manifest = read_batch_manifest(directory / "manifest.json")
                    batch_params = batch_manifest.params()
                    for replicate_run_id in batch_manifest.replicate_run_ids:
                        replicate_directory = replicate_output_directory(
                            directory, batch_manifest.run_id, replicate_run_id
                        )
                        trajectory_path = replicate_directory / TRAJECTORY_LOG_FILENAME
                        reanalyzed = reanalyze_trajectory(trajectory_path)
                        if first_manifest is None:
                            first_manifest = reanalyzed.manifest
                        reports.append(cast("FinalReport", reanalyzed.report))
                        final_states.append(reanalyzed.state)
                        replicate_ids.append(replicate_run_id)
                        trajectory_paths.append(trajectory_path)
                        params_list.append(batch_params)
                else:
                    trajectory_path = directory / TRAJECTORY_LOG_FILENAME
                    reanalyzed = reanalyze_trajectory(trajectory_path)
                    if first_manifest is None:
                        first_manifest = reanalyzed.manifest
                    reports.append(cast("FinalReport", reanalyzed.report))
                    final_states.append(reanalyzed.state)
                    replicate_ids.append(reanalyzed.manifest.run_id)
                    trajectory_paths.append(trajectory_path)
                    params_list.append(reanalyzed.params)
        except (OSError, ValueError) as error:
            return {"ok": False, "message": str(error)}
        if not reports:
            return {"ok": False, "message": f"study {study_id} has no readable runs"}
        convergence_note = (
            _derived_convergence_note_from_manifest(first_manifest, params_list[0])
            if first_manifest is not None
            else ""
        )
        payload = _pooled_batch_payload(
            params_list[0],
            study.study_id,
            paths.results_directory(),
            replicate_ids=replicate_ids,
            reports=reports,
            final_states=final_states,
            trajectory_paths=trajectory_paths,
            digits=self._significant_digits,
            pooled_convergence_histories_payload=_rebuilt_pooled_histories(
                replicate_ids, trajectory_paths, params_list, self._significant_digits
            ),
            convergence_note=convergence_note,
        )
        # Names the Study, not a folder, in the Run card's title.
        result = {"ok": True, **payload, "studyId": study.study_id}
        mismatches = _study_parameter_mismatches(params_list)
        if mismatches:
            result["parameterMismatches"] = mismatches
        return result

    @_log_bridge_call
    def compare_runs(self, trajectory_paths: list[str]) -> dict[str, Any]:
        """Overlay two or more previously completed runs (design doc §8).

        Covers both halves of the Compare workspace: the small-multiples
        scatter (one final-state deme-1-vs-2 panel per run, reusing
        `reanalyze_trajectory`/`scatter_panels` exactly as `open_run`
        already does) and the trajectory-over-generations overlay
        (`fim.gui.trajectory_history.sampled_statistic_history`, one
        run's own evenly-spaced sample of every persisted generation,
        the same sampling density `get_animation_frames` already uses)
        — plus a legend naming which configuration field(s) actually
        differ across the selection. "No new engine computation"
        (design doc's own resolution-ledger entry for this workspace):
        every number here is already what a plain "open a run" or the
        animation screen's own frame sampler already computes.

        Args:
            trajectory_paths: Two or more `trajectory.tlog` paths,
                typically `webui/screens/compare.js`'s own checked
                rows from the recent-runs list.

        Returns:
            `{"ok": True, "runs": [{"runId", "directoryName",
            "trajectoryPath", "panel", "statistics", "configSummary",
            "generations", "histories"}, ...], "differingFields": [...]}`
            — `histories` is one formatted-string array per statistic
            (`format_statistic`'s
            own display shape, matching the live run view's identical
            `onRunProgress` convention exactly, so the same client-side
            `Number(...)`/`Number.isFinite` filter handles both),
            already the same length as `generations`, in the same
            order. `differingFields` names every `_run_config_summary`
            key whose value is not identical across every run, in that
            function's own fixed key order, so the page can render
            exactly those rows highlighted without recomputing the
            comparison itself. `{"ok": False, "message": ...}` if fewer
            than two paths were given, or any one trajectory/manifest
            cannot be read — the whole compare fails together rather
            than silently dropping the unreadable run, since a
            comparison missing a run the user explicitly picked would
            be misleading, not merely incomplete.
        """
        if len(trajectory_paths) < _COMPARE_MINIMUM_RUNS:
            return {"ok": False, "message": "select at least two runs to compare"}
        runs: list[dict[str, Any]] = []
        summaries: list[dict[str, str]] = []
        for path_text in trajectory_paths:
            try:
                reanalyzed = reanalyze_trajectory(Path(path_text))
                history = sampled_statistic_history(Path(path_text))
            except (OSError, ValueError) as error:
                return {"ok": False, "message": f"{path_text}: {error}"}
            summary = _run_config_summary(reanalyzed.params)
            summaries.append(summary)
            report = reanalyzed.report
            runs.append(
                {
                    "runId": reanalyzed.manifest.run_id,
                    "directoryName": Path(path_text).parent.name,
                    "trajectoryPath": path_text,
                    "panel": scatter_panels(reanalyzed.state)[0],
                    "statistics": {
                        name: format_report_statistic(
                            report, name, self._significant_digits
                        )
                        for name in _RESULT_STATISTIC_NAMES
                    },
                    "configSummary": summary,
                    "generations": history.generations,
                    "histories": {
                        name: [
                            format_statistic(value, self._significant_digits)
                            for value in history.histories[name]
                        ]
                        for name in _RESULT_STATISTIC_NAMES
                    },
                }
            )
        differing_fields = [
            key
            for key in summaries[0]
            if len({summary[key] for summary in summaries}) > 1
        ]
        return {"ok": True, "runs": runs, "differingFields": differing_fields}

    @_log_bridge_call
    def get_animation_frames(self, output_directory: str) -> dict[str, Any]:
        """Sample and ship every animation frame for one run, in a single call.

        Loads the whole sampled set up front (`doc/fim-gui-design.md`
        §8), as raw
        coordinate data — play, pause, and scrub are then pure
        client-side JavaScript (`webui/screens/animation.js`), with
        zero further Python calls and zero further rendering calls of
        any kind during playback.

        Args:
            output_directory: The run's own artifact directory (Screen
                3's `outputDirectory`, already on hand from whichever
                bridge call last raised it — `start_run`'s `"done"`
                push or `open_run`'s own return value).

        Returns:
            `{"ok": True, "demeCount": ..., "frames": [{"generation",
            "panels"}, ...]}` — one entry per sampled generation, each
            `panels` already in `scatter_panels`' own client-ready shape
            (`fim.viz.scatter.panels_from_points`, `doc/fim-gui-design.md`
            §12): the page is responsible for any further reduction a
            high deme count needs. `demeCount` rides along for the
            same reason `onRunDone`/`onBatchDone`'s own payloads carry
            it — `animation.js`'s own deme-pair selector needs it to
            populate its two axis dropdowns, exactly like Screens 3/4's
            identical selector already does. `{"ok": False, "message":
            ...}` if the trajectory or its manifest cannot be read.
        """
        directory = Path(output_directory)
        try:
            manifest = read_manifest(directory / "manifest.json")
            params = manifest.params()
            frames = pre_render_frames(
                directory / TRAJECTORY_LOG_FILENAME, params, manifest.run_id
            )
        except (OSError, ValueError, KeyError) as error:
            return {"ok": False, "message": str(error)}
        return {
            "ok": True,
            "demeCount": params.d,
            "frames": [
                {
                    "generation": frame.generation,
                    "panels": panels_from_points(frame.points, params.d),
                    # Statistics with no per-generation history (`Gs`,
                    # `Gd`, the all-demes Nei family) at this frame, and
                    # the default pair's statistics, so a scrub moves
                    # those rows too.
                    "statistics": _frame_statistics(frame, self._significant_digits),
                    "pairStatistics": (
                        _default_pair_statistics(frame.state, self._significant_digits)
                        if frame.state is not None
                        else None
                    ),
                    "literatureVisuals": {
                        "alleleComposition": frame.allele_composition,
                        "frequencySpectrum": frame.frequency_spectrum,
                    }
                    if frame.allele_composition is not None
                    else None,
                }
                for frame in frames
            ],
        }

    @_log_bridge_call
    def get_animation_deme_pair_frames(
        self, output_directory: str, first_deme: int, second_deme: int
    ) -> dict[str, Any]:
        """Recompute one explicit deme-pair panel for every sampled animation frame.

        `get_animation_frames`'s own "Compare demes directly" counterpart
        — the same choice the completed-run view already offers between
        the default view (a small-multiples pairwise grid for
        `d <= scatter.PAIRWISE_MAX_DEMES`, one Deme-1-vs-Deme-2 panel
        above it) and one explicit raw deme pair, extended to the whole
        animated trajectory rather than one static state. Still just
        one call: `webui/screens/animation.js` fires this once, when
        the user picks a pair, not once per frame or once per playback
        tick — zero further Python calls happen during playback, the
        same as for `get_animation_frames` itself, since the whole
        sampled set for that one pair comes back together, the same
        shape the default view's own frames already arrived in.

        Args:
            output_directory: The run's own artifact directory.
            first_deme: 1-based deme number for the X axis, matching
                every panel's own "Deme N" label convention.
            second_deme: 1-based deme number for the Y axis.

        Returns:
            `{"ok": True, "frames": [{"generation", "panel"}, ...]}` —
            one entry per sampled generation, in the same order `get_
            animation_frames` already returns them (`pre_render_frames`
            re-samples identically both times — same trajectory, same
            `max_frames` default — so the two calls' own generation
            lists always agree). `{"ok": False, "message": ...}` if the
            trajectory or its manifest cannot be read, or the requested
            demes are out of range or identical.
        """
        directory = Path(output_directory)
        try:
            manifest = read_manifest(directory / "manifest.json")
            params = manifest.params()
            frames = pre_render_frames(
                directory / TRAJECTORY_LOG_FILENAME, params, manifest.run_id
            )
            panel_frames = [
                {
                    "generation": frame.generation,
                    "panel": deme_pair_panel(
                        frame.points, first_deme - 1, second_deme - 1
                    ),
                    "pairStatistics": (
                        _pair_statistics_payload(
                            frame.state,
                            first_deme,
                            second_deme,
                            self._significant_digits,
                        )
                        if frame.state is not None
                        else None
                    ),
                }
                for frame in frames
            ]
        except (OSError, ValueError, KeyError) as error:
            return {"ok": False, "message": str(error)}
        return {"ok": True, "frames": panel_frames}

    @_log_bridge_call
    def get_deme_pair_panel(
        self, output_directory: str, first_deme: int, second_deme: int
    ) -> dict[str, Any]:
        """Recompute one explicit deme-pair 2-D panel for a completed run (Screen 3).

        The large-`d` counterpart to the completed-run view's own
        default panel (`showResults`'s own `panels[0]`, drawn whenever
        `d > scatter.PAIRWISE_MAX_DEMES` — Deme 1 vs. Deme 2 by
        default): this bridge method lets the user switch to any other
        specific raw deme pair instead, on demand,
        rather than the page ever computing or requesting every `C(d,
        2)` pair up front (unbounded in `d`, unlike the direct/pairwise
        layout `panels_from_points` already handles automatically for
        small `d`).

        Args:
            output_directory: The run's own artifact directory (Screen
                3's `outputDirectory`, already on hand from whichever
                bridge call last raised it — `start_run`'s `"done"`
                push or `open_run`'s own return value).
            first_deme: 1-based deme number for the X axis, matching
                every panel's own "Deme N" label convention.
            second_deme: 1-based deme number for the Y axis.

        Returns:
            `{"ok": True, "panel": ...}`, `panel` being one
            `deme_pair_panel`-shaped entry. `{"ok": False, "message":
            ...}` if the trajectory cannot be read, or the requested
            demes are out of range. `first_deme == second_deme` is a
            deliberate self-comparison, not an error
            (`deme_pair_panel`'s own docstring).
        """
        trajectory_path = Path(output_directory) / TRAJECTORY_LOG_FILENAME
        try:
            state = reanalyze_trajectory(trajectory_path).state
            panel = deme_pair_panel(
                frequency_points(state), first_deme - 1, second_deme - 1
            )
            pair_statistics = _pair_statistics_payload(
                state, first_deme, second_deme, self._significant_digits
            )
        except (OSError, ValueError) as error:
            return {"ok": False, "message": str(error)}
        return {"ok": True, "panel": panel, "pairStatistics": pair_statistics}

    @_log_bridge_call
    def get_batch_deme_pair_panel(
        self, output_directory: str, first_deme: int, second_deme: int
    ) -> dict[str, Any]:
        """Recompute one explicit deme-pair pooled 2-D panel for a completed batch.

        `get_deme_pair_panel`'s own counterpart for a batch's pooled
        scatter (`onBatchDone`'s own `panels[0]`, `_batch_done_payload`
        below): every published replicate's own final state is
        rediscovered from disk by directory name
        (`replicate_output_directory`'s own `replicate-
        NNN` naming), not passed in from the page — the same "read the
        published, atomic artifacts on disk" source of truth `list_
        recent_runs` and `open_run` already use, rather than the page
        tracking and forwarding every replicate's own trajectory path
        itself.

        Args:
            output_directory: The batch's own top-level artifact
                directory (Screen 4's `outputDirectory`).
            first_deme: 1-based deme number for the X axis.
            second_deme: 1-based deme number for the Y axis.

        Returns:
            `{"ok": True, "panel": ...}` on success; `{"ok": False,
            "message": ...}` if no replicate trajectory can be found or
            read, or the requested demes are out of range.
            `first_deme == second_deme` is a deliberate self-comparison,
            not an error (`deme_pair_panel`'s own docstring).
        """
        directory = Path(output_directory)
        trajectory_paths = sorted(directory.glob("replicate-*/trajectory.tlog"))
        if not trajectory_paths:
            return {"ok": False, "message": f"no replicates found under {directory}"}
        try:
            states = [reanalyze_trajectory(path).state for path in trajectory_paths]
            points, source_lengths = pooled_frequency_points_and_source_lengths(states)
            panel = deme_pair_panel(
                points,
                first_deme - 1,
                second_deme - 1,
                source_lengths=source_lengths,
            )
        except (OSError, ValueError) as error:
            return {"ok": False, "message": str(error)}
        return {"ok": True, "panel": panel}

    @_log_bridge_call
    def get_batch_animation_frames(self, output_directory: str) -> dict[str, Any]:
        """Sample and ship every pooled animation frame for a completed batch.

        `get_animation_frames`'s own batch counterpart (batch trajectory
        panel design `20260912-claude-sonnet-5-batch-trajectory-panel-
        design.md`, `selby/restricted`) -- the completed batch view's
        own scrubber wires to this exactly like a scalar run's own
        scrubber wires to `get_animation_frames`, both loading their
        whole sampled set up front so play/pause/scrub are pure
        client-side JavaScript afterward, zero further Python calls
        during playback.

        Reads the batch's own top-level manifest for `replicate_run_
        ids` (each replicate's own real id, needed to validate that
        replicate's own trajectory rows -- `fim.gui.animation.pre_
        render_batch_frames`'s own `replicates` argument) rather than
        re-deriving them from directory names, the same "read the
        published, atomic artifacts on disk" source of truth `list_
        recent_runs`/`open_run` already use.

        Args:
            output_directory: The batch's own top-level artifact
                directory (Screen 4's `outputDirectory`).

        Returns:
            `{"ok": True, "demeCount", "frames": [{"generation",
            "panels", "literatureVisuals"}, ...]}` -- identical shape
            to `get_animation_frames`'s own return, so the page's
            existing scrubber machinery (`webui/screens/run-view-
            controls.js`'s own `setScrubberFrames`) needs no
            batch-specific branch at all. `literatureVisuals` is pooled
            across every replicate at that generation, matching the
            pooling `panels` already uses.
            `{"ok": False, "message": ...}` if the batch manifest or
            any replicate's own trajectory cannot be read.
        """
        directory = Path(output_directory)
        try:
            manifest = read_batch_manifest(directory / "manifest.json")
            params = manifest.params()
            replicates = [
                (
                    replicate_run_id,
                    replicate_output_directory(
                        directory, manifest.run_id, replicate_run_id
                    )
                    / TRAJECTORY_LOG_FILENAME,
                )
                for replicate_run_id in manifest.replicate_run_ids
            ]
            frames = pre_render_batch_frames(replicates, params)
        except (OSError, ValueError, KeyError) as error:
            return {"ok": False, "message": str(error)}
        return {
            "ok": True,
            "demeCount": params.d,
            "frames": [
                {
                    "generation": frame.generation,
                    "panels": panels_from_points(frame.points, params.d),
                    "literatureVisuals": {
                        "alleleComposition": frame.allele_composition,
                        "frequencySpectrum": frame.frequency_spectrum,
                    }
                    if frame.allele_composition is not None
                    else None,
                }
                for frame in frames
            ],
        }

    @_log_bridge_call
    def ping(self) -> str:
        """Prove the basic JS-to-Python bridge round trip (Milestone W1).

        The walking skeleton's first proof: nothing about pywebview's
        window/bridge wiring is broken in this exact packaging/hosting
        context, before any real screen is built on top of it.

        The first call is also the last INFO startup milestone: the page
        loaded and reached Python.
        """
        if not self._page_connected:
            self._page_connected = True
            logger.info("the page connected to the bridge")
        return "pong"

    @_log_bridge_call
    def ping_from_worker(self) -> str:
        """Prove a trivial picklable callable survives a real cross-process round trip.

        Deliberately proven this early, before `LiveProgressStore`/
        `batch_runner`'s own parallel plumbing (`doc/fim-gui-design.md`
        §7.2), both already built and tested, are ever reached through
        this specific pywebview-hosted process: `ProcessPoolExecutor`
        working at all from inside a GUI application process, not just
        from a plain CLI process, is an assumption worth its own direct
        check rather than only discovering a failure three layers away
        inside a real batch run.
        """
        with ProcessPoolExecutor(
            max_workers=1,
            mp_context=multiprocessing.get_context("spawn"),
        ) as executor:
            return executor.submit(_worker_ping).result()

    @_log_bridge_call
    def open_external_link(self, url: str) -> None:
        """Open `url` in the OS default browser (doc/fim-gui-design.md §11).

        Every Tier 2 doc link and every bare `http(s)://` link inside a
        Tier 1 doc routes here, never to native `<a>` navigation — an
        unhandled link click inside a pywebview window can navigate the
        *whole application window* away from `index.html`, not open a
        new tab. `webbrowser.open`, best-effort, no return value the
        caller needs — the same `_reveal_in_file_browser` precedent this
        module already follows for another OS-dispatched action.
        """
        webbrowser.open(url)

    @_log_bridge_call
    def check_for_updates(self) -> dict[str, Any]:
        """Perform the same opt-in GitHub release check `fim update --check` does.

        Reuses `fim.update` directly (that module's own docstring: "so
        `fim.gui`'s 'Check for updates' action performs exactly the same
        GitHub Releases lookup and version comparison... rather than a
        second implementation") — this bridge method is the first real
        caller of that promise from the pywebview build; the Tk build's
        own equivalent action called the same module the same way.

        Returns:
            `{"ok": True, "available": bool, "current": str, "latest":
            str, "url": str}` on a successful check (`available` is
            whether `latest` is newer than `current` — `fim update
            --check`'s own three-way `comparison`, collapsed to the one
            boolean the page actually needs to decide whether to show a
            "download" link); `{"ok": False, "message": ...}` if the
            network call itself fails (`fim.update.latest_release`'s own
            documented `RuntimeError` — a failed opt-in check, not an
            application error).
        """
        try:
            latest_tag, release_url = update.latest_release()
        except RuntimeError as error:
            return {"ok": False, "message": str(error)}
        latest_version = latest_tag.removeprefix("v")
        comparison = update.compare_versions(fim_version, latest_version)
        return {
            "ok": True,
            "available": comparison < 0,
            "current": fim_version,
            "latest": latest_version,
            "url": release_url,
        }

    @_log_bridge_call
    def get_about_info(self) -> dict[str, Any]:
        """Return the static "About fim" facts the Help menu shows.

        No bridge state, no network call — `fim.__version__` and the
        project's own already-declared URLs, the same values `pyproject.
        toml`'s `[project.urls]` and `fim --version` already report.
        `organization`/`organization_url` credit Marie Selby Botanical
        Gardens, the institution this simulator was built for — shown
        alongside the reserved orchid mark (`branding/selby-orchid-logo.
        jpeg`, exposed to the web UI through its `assets/` link) that
        `screens/config-modals.js`'s own `modal-about`
        renders as a copyright notice, not a "built for" credit: the
        orchid mark and the Selby name are exactly the "Branding
        Materials" `LICENSE.md`'s own branding-exclusion section
        reserves, all rights, separately from the AGPLv3+ code below —
        `copyright_year` matches `LICENSE.md`'s own copyright line and
        needs updating alongside it if that year is ever renewed.
        `branding_note` states that exclusion plainly next to the code
        license, rather than leaving a reader to assume the whole
        distribution (mark included) is as freely licensed as the code
        actually is.

        `license` itself still names only the code's own license
        (AGPLv3+, still exactly accurate for every file `LICENSE.md`'s
        own branding exclusion does not carve out) — `branding_note` is
        the one place that exclusion is disclosed, not a correction to
        this field.

        `commit` is `None` for an installed release or a PyInstaller
        bundle, and a short `git` commit label (`fim.dev_commit()`)
        only when this process is itself running from a source-tree
        `dev` checkout — so several `fim-gui` windows launched from
        source at different commits can be told apart in the dialog,
        without perturbing `version` itself (kept as the plain
        `fim.__version__`, since that is also what `check_for_updates`
        compares against a GitHub release tag, and a commit suffix
        there would break `update.compare_versions`'s strict
        three-part parsing).

        `locations` names where this window keeps results, `fim.log`
        and crash reports, and its preferences file, so a botanist can
        find them for a problem report without a terminal.
        """
        return {
            "version": fim_version,
            "commit": fim_dev_commit(),
            "repository": _REPOSITORY_URL,
            "license": "GNU Affero General Public License v3 or later (AGPLv3+)",
            "branding_note": (
                "The Marie Selby Botanical Gardens name and orchid mark are "
                "proprietary and reserved — not covered by this license."
            ),
            "organization": "Marie Selby Botanical Gardens",
            "organization_url": "https://selby.org/botany/",
            "copyright_year": "2026",
            "locations": {
                "results": str(paths.results_directory()),
                "logs": str(crash_reports.report_directory()),
                "preferences": str(self._preferences_path),
            },
        }

    @_log_bridge_call
    def create_support_bundle(self) -> dict[str, Any]:
        """Write the support bundle the dialog listed (Help menu).

        Writes the plan `plan_support_bundle` last returned, so the zip
        holds exactly what the botanist saw; plans afresh if there is
        none. Saved to `support_bundle.default_destination()`, the
        Desktop when there is one.

        Returns:
            `{"ok": True, "path": str}`, or `{"ok": False, "message":
            str}` when the zip cannot be written.
        """
        bundle = self._support_bundle_plan or support_bundle.plan()
        try:
            saved = support_bundle.create(bundle)
        except OSError as error:
            logger.warning("could not write the support bundle: %s", error)
            return {"ok": False, "message": str(error)}
        self._support_bundle_plan = None
        return {"ok": True, "path": str(saved)}

    @_log_bridge_call
    def get_diagnostics(self) -> dict[str, Any]:
        """Check this computer's setup, as `fim doctor` does (Help menu).

        Runs every `fim.diagnostics` check, including the tiny test
        simulation, and saves the report beside `fim.log`.

        Returns:
            `{"report": str, "saved": str | None, "problem": bool}`.
            `saved` is `None` when the report could not be saved; the
            report is still shown.
        """
        checks = diagnostics.collect()
        report = diagnostics.format_report(checks)
        try:
            saved: str | None = str(
                diagnostics.write_report(report, diagnostics.default_report_path())
            )
        except OSError as error:
            logger.warning("could not save the diagnostic report: %s", error)
            saved = None
        return {
            "report": report,
            "saved": saved,
            "problem": diagnostics.has_problem(checks),
        }

    @_log_bridge_call
    def get_version_info(self) -> str:
        """Return one line naming the build and platform (Help menu).

        `crash_reports.identity_line()`, plus the commit for a source
        checkout: what a problem report's first line needs.

        Returns:
            For example `fim 1.2.0 (packaged) on Windows-11-10.0.22631-SP0
            AMD64, Python 3.12.7`.
        """
        line = crash_reports.identity_line()
        commit = fim_dev_commit()
        return f"{line}, commit {commit}" if commit else line

    @_log_bridge_call
    def open_log_folder(self) -> None:
        """Reveal the folder holding `fim.log` and crash reports (Help menu).

        Created first, so the folder opens even before anything was
        logged to a file.
        """
        folder = crash_reports.report_directory()
        folder.mkdir(parents=True, exist_ok=True)
        self._open_folder(folder)

    @_log_bridge_call
    def plan_support_bundle(self) -> dict[str, Any]:
        """List what a support bundle would hold, writing nothing (Help menu).

        Runs the diagnostics (with the tiny test simulation) for the
        bundle's `diagnostics.txt`, and keeps the plan for
        `create_support_bundle`.

        Returns:
            `{"files": [{"name": str, "size": int}, ...], "skipped":
            [str, ...], "destination": str}`.
        """
        bundle = support_bundle.plan()
        self._support_bundle_plan = bundle
        return {
            "files": [
                {"name": entry.archive_name, "size": entry.size}
                for entry in bundle.entries
            ],
            "skipped": list(bundle.skipped),
            "destination": str(support_bundle.default_destination()),
        }

    @_log_bridge_call
    def reveal_support_bundle(self, path: str) -> None:
        """Reveal the folder holding a saved support bundle.

        Args:
            path: The zip `create_support_bundle` returned.
        """
        self._open_folder(Path(path).parent)


def _check_reproducibility(
    window: _EvaluatesJs,
    recomputed: Path,
    previous: Path,
    publisher: Publisher,
    job_admission: jobs.JobAdmission,
    job_id: str,
) -> None:
    """Compare a recomputed run with the same configuration from another version.

    Identical: the old run is an exact duplicate, so every Study that held
    it holds the recomputed one and the old directory is removed. Different:
    both are kept, the difference is recorded beside the new run, and the
    page is told, since the simulator guarantees bit-for-bit reproducibility
    and a difference is a break of that guarantee. Either way, the page
    hears of it as an addressed `"annotation"` event after the terminal
    event. The publisher does not coalesce or reorder it.
    """
    try:
        comparison = compare_runs(previous, recomputed)
    except (OSError, ValueError) as error:
        logger.warning("could not compare %s with %s: %s", recomputed, previous, error)
        return
    payload = comparison.to_dict()
    if comparison.identical:
        try:
            groups.supersede_run(previous, recomputed)
        except groups.ReadOnlyError as error:
            # A read-only example is never deleted or relinked; the
            # matching recomputed run simply lives beside it.
            logger.info("kept read-only run %s: %s", previous, error)
        except groups.UnsafeRunReferenceError as error:
            # Should never happen -- `previous` always names a run this
            # function itself just discovered under the results
            # directory -- but every Study's own link was already
            # replaced before this could raise, so there is nothing
            # left to unwind; only the stale directory survives.
            logger.warning("could not remove superseded run %s: %s", previous, error)
    else:
        logger.warning(
            "recomputed run %s differs from %s (version %s vs %s): %s",
            recomputed,
            previous,
            comparison.old_version,
            comparison.new_version,
            [item.label for item in comparison.differences],
        )
        write_reproducibility_note(recomputed, payload)
    _push_job_event(
        window,
        publisher,
        job_admission,
        job_id,
        "annotation",
        payload,
    )


def _default_sweep_name(spec: SweepSpec) -> str:
    """Name a Study for a sweep from the parameters it varies."""
    return f"Sweep of {' and '.join(axis.key for axis in spec.axes)}"


def _sweep_failed_count(study: groups.StudyManifest, results: Path | None) -> int:
    """Return how many points of a sweep Study failed (0 for any other Study)."""
    if study.sweep_spec is None:
        return 0
    try:
        statuses = sweep_point_statuses(study, results=results)
    except ValueError:
        return 0
    return sum(1 for status in statuses if status.state == "failed")


def _sweep_point_count(study: groups.StudyManifest) -> int | None:
    """Return a sweep Study's planned point count, or `None` for any other Study."""
    if study.sweep_spec is None:
        return None
    points = study.sweep_spec.get("points")
    if isinstance(points, list):
        return len(points)
    count = study.sweep_spec.get("point_count")
    return count if isinstance(count, int) else None


# Emitted once, directly from `run_sweep`'s own tail, never from inside
# `_Context.emit`'s own lock -- the only `SweepEvent` kinds `_push_sweep_
# event` may ever block delivery for; see that function's own docstring.
_WHOLE_SWEEP_EVENT_KINDS: Final = frozenset(
    {"sweep_done", "sweep_cancelled", "sweep_budget_reached"}
)


def _push_sweep_event(
    window: _EvaluatesJs,
    event: SweepEvent,
    publisher: Publisher,
    job_admission: jobs.JobAdmission,
    job_id: str,
) -> None:
    """Push one sweep event to the page; a page that is gone is not an error.

    `_Context.emit` (`fim.sweep_run`) calls this while holding its own
    context lock, for every point thread's progress and outcome alike —
    this must never itself block on `evaluate_js`, or a page slow to
    answer stalls every other point thread waiting on that same lock
    (`20261019-claude-opus-5-5-fim-gui-tabs-design-review.md`, finding
    M4), so every `"point_*"` kind only ever queues through `publisher`,
    never waiting for delivery. `"point_progress"` is the one kind that
    fires repeatedly for a still-running point — coalesced per point
    (`event.run_id`; several points can run at once, so a progress tick
    for one must never replace another's). Every other point kind,
    including a point's own one-off outcome, is queued unconditionally,
    in order, but still without waiting.

    The three kinds in `_WHOLE_SWEEP_EVENT_KINDS` are different: `run_
    sweep` emits exactly one of them, once, outside any lock, right
    before `_start_sweep_thread`'s own `work()` clears `Api._sweep_
    cancel_event` in its `finally` — a second sweep's own "a sweep is
    running" refusal depends on that happening only once this exact
    push has landed, so these three alone wait for delivery
    (`_publish_and_wait`), the same way a run's or batch's own terminal
    push already does.

    Also pushes this same event, addressed, through `_push_job_event`
    (`job_admission`/`job_id`: the one sweep job this process now has
    claimed) -- additive, alongside the legacy push above, never
    waiting for delivery regardless of `event.kind` (unlike the legacy
    push's own three-kind exception: nothing yet depends on the
    addressed channel's own delivery, so there is no equivalent reason
    to block here for any kind).
    """
    detail = event.detail if isinstance(event.detail, str | dict) else None
    payload = {
        "kind": event.kind,
        "index": event.index,
        "runId": event.run_id,
        "position": event.position,
        "total": event.total,
        "detail": detail,
    }
    script = f"fim.onSweepEvent({json.dumps(payload)})"
    if event.kind in _WHOLE_SWEEP_EVENT_KINDS:
        _publish_and_wait(publisher, window, script, label="a sweep event")
        _push_job_event(window, publisher, job_admission, job_id, "terminal", payload)
        return
    if event.kind == "point_progress":
        coalesce_key: Hashable | None = ("sweep-point-progress", event.run_id)
        event_type = "progress"
    else:
        coalesce_key = None
        event_type = "status"
    publisher.publish(window, script, coalesce_key=coalesce_key, label="a sweep event")
    job_coalesce_key = (
        ("job-event-progress", job_id, event.run_id)
        if event_type == "progress"
        else None
    )
    _push_job_event(
        window,
        publisher,
        job_admission,
        job_id,
        event_type,
        payload,
        coalesce_key=job_coalesce_key,
    )


def _push_sweep_error(
    window: _EvaluatesJs,
    message: str,
    publisher: Publisher,
    job_admission: jobs.JobAdmission,
    job_id: str,
) -> None:
    """Tell the page a sweep could not start or continue.

    Called from `work()`'s own top-level `except`, with no lock held —
    like `_WHOLE_SWEEP_EVENT_KINDS`, right before the same `finally`
    clears `Api._sweep_cancel_event`, so this waits for delivery too.
    Also pushes the addressed companion (`_push_job_event`, type
    `"terminal"`), same as `_push_sweep_event`'s own three whole-sweep
    kinds -- never waited for, for the same reason given there.
    """
    _publish_and_wait(
        publisher,
        window,
        f"fim.onSweepError({json.dumps(message)})",
        label="a sweep error",
    )
    _push_job_event(
        window,
        publisher,
        job_admission,
        job_id,
        "terminal",
        {"kind": "error", "value": message},
    )


class RunDetails(NamedTuple):
    """The optional name and description Configure gives a run before it starts."""

    name: str | None
    description: str | None


def _attach_finished_run_to_study(
    study_id: str | None,
    output_directory: Path,
    run_details: RunDetails | None = None,
) -> None:
    """Add a just-published run/batch to `study_id`, tolerating a since-deleted Study.

    Also writes `run_details` (Configure's run name/description) to the
    run's `metadata.json` first, so the `"done"` push that follows finds
    the run already named. A field left blank keeps whatever the run
    already had: a reused run someone named earlier keeps that name
    unless a new one was typed.

    The shared body of `_drain_run_messages`/`_drain_batch_messages`'s
    own identical `"done"`-branch step (`Api.start_run`'s own `study_id`
    argument) — factored out only to keep each caller's own branch
    count under this project's own configured `PLR0912` limit, not
    because the two calls differ in any way.

    `study_id=None` ("no Study explicitly chosen") resolves to the
    always-present default Study (`groups.ensure_default_study`,
    `20260918-claude-sonnet-5-home-tree-reorg-design.md`, `selby/
    restricted`, §2) — no run is ever left without a Study from the
    moment it publishes, not merely "attach nothing" as an earlier
    revision of this function did. A botanist explicitly choosing a
    different Study, or none of this function's own business, is
    unaffected either way.

    A `ValueError` (the explicitly-chosen Study was deleted by another
    window, or from Home, while this run/batch was still in flight) is
    logged and swallowed, never raised into the caller's own `"done"`
    handling — the run itself already succeeded; this is a best-effort
    organizing step, not part of what "done" reports.

    A read-only Study (a seeded example Study, chosen by another window
    or a stale selection) cannot take the run; it goes to the default
    Study instead, so it is never left without one.
    """
    if run_details is not None and (run_details.name or run_details.description):
        _write_run_details(output_directory, run_details)
    resolved_study_id = (
        study_id if study_id is not None else groups.ensure_default_study().study_id
    )
    try:
        groups.add_run_to_study(resolved_study_id, output_directory)
    except groups.ReadOnlyError as error:
        logger.warning("filing %s in the default study: %s", output_directory, error)
        groups.add_run_to_study(
            groups.ensure_default_study().study_id, output_directory
        )
    except ValueError as error:
        logger.warning(
            "could not add %s to study %s: %s",
            output_directory,
            resolved_study_id,
            error,
        )


def _write_run_details(output_directory: Path, run_details: RunDetails) -> None:
    """Merge `run_details` into a run's metadata; best effort, never raised.

    The run itself already succeeded, so a sidecar that cannot be
    written is logged, the same way `_attach_finished_run_to_study`
    treats a Study that cannot be found.
    """
    existing_name, existing_description = _run_name_and_description(output_directory)
    try:
        replace_run_metadata(
            output_directory,
            name=run_details.name or existing_name,
            description=run_details.description or existing_description,
        )
    except (OSError, ValueError) as error:
        logger.warning("could not name run %s: %s", output_directory, error)


def _attach_live_pair(
    progress_payload: dict[str, object],
    message: runner.ProgressMessage,
    pair: tuple[int, int] | None,
    deme_count: int,
    digits: int,
) -> None:
    """Add the shown deme pair's statistics, and a chosen pair's panel, to a tick.

    The scatter shows the chosen pair, or demes 1 and 2 when none is
    chosen; its statistics ride along either way, so the pair rows move
    with the plot. A pair outside this run's `d` (a stale choice from a
    previous run) skips this one tick rather than dropping the push.

    Args:
        progress_payload: The tick's payload, extended in place.
        message: The `"progress"` message (state last).
        pair: The chosen 1-based pair, or `None`.
        deme_count: The run's deme count.
        digits: Significant digits.
    """
    shown_pair = pair if pair is not None else (1, 2)
    if deme_count >= MINIMUM_DEMES:
        with contextlib.suppress(ValueError):
            progress_payload["pairStatistics"] = _pair_statistics_payload(
                message[6], shown_pair[0], shown_pair[1], digits
            )
    if pair is not None:
        first_deme, second_deme = pair
        # `first_deme == second_deme` is a deliberate self-comparison,
        # not an error (`deme_pair_panel`'s own docstring), so it never
        # reaches this `suppress`; only the genuinely out-of-range case
        # does.
        points = message[3]
        if points is not None:
            with contextlib.suppress(ValueError):
                progress_payload["pairPanel"] = deme_pair_panel(
                    points, first_deme - 1, second_deme - 1
                )


def _notify_on_delivery[MessageT](
    on_message: Callable[[MessageT], None] | None, message: MessageT
) -> Callable[[], None] | None:
    """Return a push's own `on_delivered` callback for `message`, or `None`.

    Every drain's own "call `on_message` once this exact message's own
    push has actually been attempted" site (`_drain_run_messages`,
    `_drain_batch_messages`) shares this one, fully typed closure,
    passed as `Publisher.publish`'s own `on_delivered` — a bare `lambda
    message=message: ...` default-argument capture works identically at
    runtime, but mypy cannot infer its parameter's type from a default
    value alone, and this also means `message` is captured once, by
    value, at the moment this function is called, not by reference into
    whatever the enclosing loop's own `message` happens to be rebound to
    by the time delivery actually runs.
    """
    if on_message is None:
        return None

    def notify() -> None:
        on_message(message)

    return notify


def _publish_and_wait(
    publisher: Publisher,
    window: _EvaluatesJs,
    script: str,
    *,
    label: str | None = None,
    on_delivered: Callable[[], None] | None = None,
) -> None:
    """Publish one push through `publisher`, but block until it is delivered.

    For a terminal outcome -- a run's or batch's "done"/"cancelled"/
    "paused"/error, the reproducibility result, a sweep's own final
    event or error -- code right after this call still assumes, exactly
    as it did before `Publisher` existed, that the push has already
    reached the page: `Api._drain_then_release`'s own claim release and
    `_start_sweep_thread`'s own `finally: self._sweep_cancel_event =
    None` both let a second job start the instant they run, so neither
    may run early. Safe to block on here specifically because nothing
    that calls this holds a lock another producer needs — the one
    thing finding M4 (`20261019-claude-opus-5-5-fim-gui-tabs-design-
    review.md`) requires staying off of is a *per-point* sweep event,
    emitted from inside `fim.sweep_run._Context.emit`'s own lock, which
    is why `_push_sweep_event` never routes a `"point_*"` kind through
    this function.

    Args:
        publisher: Where to publish.
        window: Where `script` will be delivered.
        script: The JavaScript to evaluate there.
        label: As `Publisher.publish`'s own `label`.
        on_delivered: Called once delivery is attempted, same as
            `Publisher.publish`'s own `on_delivered` — this function's
            own wait is layered underneath it, not a replacement for it.
    """
    delivered = threading.Event()

    def mark_delivered() -> None:
        delivered.set()
        if on_delivered is not None:
            on_delivered()

    publisher.publish(window, script, label=label, on_delivered=mark_delivered)
    delivered.wait()


def _push_job_event(
    window: _EvaluatesJs,
    publisher: Publisher,
    job_admission: jobs.JobAdmission,
    job_id: str,
    event_type: str,
    payload: Any,
    *,
    coalesce_key: Hashable | None = None,
    on_delivered: Callable[[], None] | None = None,
) -> None:
    """Publish one addressed `fim.onJobEvent`, alongside whichever legacy push.

    Progress, status, and terminal events accompany the existing
    `fim.onRun*`/`fim.onBatch*`/`fim.onSweep*` pushes. Annotations and
    `finished` are addressed-only events. `webui/jobs.js` tracks the
    sequence and retains the latest event snapshot; document rendering
    starts at A9.

    Event types include `"progress"`, `"status"`, `"terminal"`,
    `"annotation"`, and `"finished"`. A delivery callback is used for
    `"finished"` so claim and output-reservation release cannot precede
    the final addressed event.

    Args:
        window: Where the push lands.
        publisher: Queues it, same as every other push in this module.
        job_admission: `Api._jobs`, which assigns the sequence and
            retains this event for `get_job_snapshot`.
        job_id: The job this event belongs to.
        event_type: As above.
        payload: Whatever shape `event_type` carries -- never
            re-validated here, the same "trust the caller" the legacy
            pushes beside each call site already give their own
            payload.
        coalesce_key: As `Publisher.publish`'s own parameter -- a
            `"progress"` push is always coalesced per job (and, for a
            sweep, per point too); every other type is `None`
            (queued unconditionally, in order), matching the legacy
            push it accompanies.
    """
    sequence = job_admission.record_event(job_id, event_type, payload)
    envelope = {
        "jobId": job_id,
        "sequence": sequence,
        "type": event_type,
        "payload": payload,
    }
    publisher.publish(
        window,
        f"fim.onJobEvent({json.dumps(envelope)})",
        coalesce_key=coalesce_key,
        label=f"a {event_type} job event",
        on_delivered=on_delivered,
    )


def _drain_run_messages(
    window: _EvaluatesJs,
    message_queue: queue.Queue[runner.RunMessage],
    max_generations: int,
    deme_count: int,
    output_directory: Path,
    digits: int = _FORMAT_STATISTIC_DEFAULT_DIGITS,
    live_deme_pair: Callable[[], tuple[int, int] | None] = lambda: None,
    on_message: Callable[[runner.RunMessage], None] | None = None,
    equilibrium: dict[str, str] | None = None,
    identity_recovery: dict[str, float] | None = None,
    closed_form: dict[str, Any] | None = None,
    study_id: str | None = None,
    run_details: RunDetails | None = None,
    *,
    publisher: Publisher,
    job_admission: jobs.JobAdmission,
    job_id: str,
) -> None:
    """Push every `runner.RunMessage` to the page as it arrives, until the run ends.

    A plain `threading.Thread` target, not a closure captured inside
    `Api.start_run` — nothing about it needs `self`, and keeping it
    module-level matches this file's own picklability discipline for
    background-thread targets even though, unlike a `ProcessPoolExecutor`
    worker, a `threading.Thread` target is never actually pickled; the
    same shape either way is one less thing to reason about differently.

    Blocks on `message_queue.get()` between messages — the correct
    behavior for a dedicated thread with no other job, unlike `fim.gui.
    batch_runner`'s own non-blocking poll loop, which has to interleave
    watching several replicates' sidecar files at once.

    `on_message`, if given (test-only — see `Api.__init__`'s own
    docstring), fires as each message's own push is actually attempted —
    not here, but from inside `publisher`'s own single delivery thread,
    via that push's `on_delivered` hook (`fim.gui.publisher.Publisher.
    publish`), so a test's own hook still only ever fires once the real
    `evaluate_js` call for that exact message has returned (or raised),
    never concurrently with another push to the same window. A
    coalesced-away progress tick's own `on_message` call never fires at
    all, matching what actually reached the page.

    `deme_count` rides along for both the `"done"` payload's own
    `demeCount` field (`results.js`'s large-`d` deme-pair selector) and
    every `"progress"` push's own `demeCount` (`screens/progress.js`'s
    identical *live* selector, wired once the first push a fresh run
    makes carries it); nothing here computes with it directly either
    way.

    `digits` is `_start_scalar_run`'s own snapshot of `Api._significant_
    digits` at the moment this thread was started, not a live read of
    it later — a change made mid-run via the View menu applies starting
    with the *next* run's own thread, not this one already in flight.
    `live_deme_pair`, by contrast, *is* read fresh on every `"progress"`
    tick (`Api.get_live_deme_pair`, a bound-method reference, not a
    snapshotted value) — the Progress screen's own live "Compare demes
    directly" selector needs a pair picked mid-run to affect the very
    next push, unlike `digits`. Defaults to a no-op returning `None`,
    matching every other optional parameter here (`digits`, `on_
    message`) — nothing calls this function directly today (always via
    `_start_scalar_run`'s own thread), but a future direct call needs
    no new argument to keep working.

    `equilibrium`/`identity_recovery` are `_start_scalar_run`'s own
    already-computed `_equilibrium_reference_payload`/`_identity_
    recovery_reference_payload` results (design doc §6.2's two
    predicted-trajectory overlays — see each function's own docstring
    for what they mean and why they are two separate things) — carried
    through to the eventual `"done"` push unchanged, the identical
    values the page already cached at run-start (`Api.start_run`'s own
    return), not a second, independent computation.

    `study_id` (`Api.start_run`'s own already-validated argument) is
    attached to `output_directory` only in the `"done"` branch, below,
    exactly mirroring `fim.cli._record_run_organization`'s own "only
    once the run has actually published successfully" ordering — never
    for a `"cancelled"` or error outcome, which publish nothing to
    attach in the first place.

    `job_admission`/`job_id` (`Api._jobs`/`Api._job_id` at the moment
    this thread was started) tag every push above with its own addressed
    `fim.onJobEvent` companion (`_push_job_event`) — additive, never
    replacing the push beside it.
    """
    logger.debug("run message-drain thread started: %s", output_directory)
    while True:
        # Indexed access under an `if` on `message[0]`, not a tuple-
        # unpacking assignment: `message`'s static type is the whole
        # `runner.RunMessage` union, and only the `if` form lets mypy
        # narrow it to the one member each branch actually handles —
        # `store.py`'s and `batch_runner.py`'s own tests hit the same
        # "too many/few values to unpack" error the first time this
        # pattern was needed; indexing here follows that precedent
        # directly rather than rediscovering it.
        message = message_queue.get()
        if message[0] == "progress":
            progress_payload: dict[str, object] = {
                "state": "running",
                "generation": message[1],
                # The six named statistics for this tick's own state
                # (`runner.py`'s `on_generation`, `message[4]`) — keeps
                # the running-state stats table live and populated
                # rather than blank until the run finishes.
                "statistics": {
                    name: format_report_statistic(
                        cast("Mapping[str, object]", message[4]), name, digits
                    )
                    for name in _RESULT_STATISTIC_NAMES
                },
            }
            if (
                message[2] is not None
                and message[3] is not None
                and message[5] is not None
            ):
                progress_payload["maxGenerations"] = max_generations
                progress_payload["demeCount"] = deme_count
                progress_payload["panels"] = message[2]
                # The parameter strip's own `alleles` slot while the run
                # is live (`_panel_allele_count`'s own docstring) --
                # the identical first panel `"panels"`, above, draws.
                # Only available at this `view_level` (a `"summary"`
                # tick carries no panel at all): `writeParameterStrip
                # Slots`' own "a summary missing a key leaves that
                # slot's text in place" contract means the strip simply
                # keeps showing its last-known count on a summary tick,
                # rather than this needing a separate, panel-less
                # computation of its own. `message[2]` is guarded non-
                # empty, not only non-`None`: `scatter_panels`/`panels_
                # from_points` never actually return an empty list, but
                # a synthetic message built directly (not through either)
                # legitimately can.
                if message[2]:
                    progress_payload["currentAlleleCount"] = _panel_allele_count(
                        message[2][0]
                    )
                progress_payload["literatureVisuals"] = message[5]
                _attach_live_pair(
                    progress_payload, message, live_deme_pair(), deme_count, digits
                )
            if logger.isEnabledFor(logging.DEBUG):
                logger.debug("run progress: generation=%s", message[1])
            publisher.publish(
                window,
                f"fim.onRunProgress({json.dumps(progress_payload)})",
                coalesce_key=("run-progress", output_directory),
                label="run progress",
                on_delivered=_notify_on_delivery(on_message, message),
            )
            _push_job_event(
                window,
                publisher,
                job_admission,
                job_id,
                "progress",
                progress_payload,
                coalesce_key=("job-event-progress", job_id),
            )
        elif message[0] == "done":
            result = message[1]
            panels = scatter_panels(result.final_state)
            payload = {
                "runId": result.run_id,
                "directoryName": output_directory.name,
                "configSummary": _run_config_summary(result.params),
                # The parameter strip's own `alleles` slot, overriding
                # `configSummary`'s own founding count with the final
                # state's own scatter dots (`_panel_allele_count`'s own
                # docstring) — `enterCompletedState` (`webui/screens/
                # run-view-completed.js`) applies the override.
                "currentAlleleCount": _panel_allele_count(panels[0]),
                # The Run card's own consolidated message area (`webui/
                # screens/run-view-completed.js`'s own `renderRunMessages`)
                # -- `""` when the window/cap were both given explicitly,
                # the same "nothing to say" convention `_derived_
                # convergence_note`'s own docstring already documents.
                "convergenceNote": _derived_convergence_note(result.params),
                "report": result.report,
                "panels": panels,
                "pairStatistics": _default_pair_statistics(result.final_state, digits),
                "statistics": {
                    name: format_report_statistic(
                        cast("Mapping[str, object]", result.report), name, digits
                    )
                    for name in _RESULT_STATISTIC_NAMES
                },
                "effectiveAlleles": _effective_allele_summary(result.report, digits),
                "literatureVisuals": literature_visual_payload(
                    result.final_state, result.params
                ),
                "outputDirectory": str(output_directory),
                # The Results card's own re-analysis controls (Home/results
                # design item 6: "Generation"/"Differentiation-q sweep,"
                # relocated here from the old open-run screen) need a
                # trajectory to re-analyze even for a just-finished live
                # run, not only a reopened one -- `Api.open_run`'s own
                # return payload carries the identical key for that
                # second case. Every scalar run's own trajectory is
                # always at this fixed path (`Api.list_home_runs`'s own
                # established `directory / "trajectory.tlog"` join).
                "trajectoryPath": str(output_directory / TRAJECTORY_LOG_FILENAME),
                "generationCount": result.manifest.generation_count,
                "demeCount": deme_count,
                # The trajectory panel (botanist GUI design doc
                # `20260907-claude-sonnet-5-botanist-gui-redesign.md`
                # §6.2) — `RunResult` already computes both, for free,
                # as a byproduct of the run's own `ConvergenceMonitor`;
                # never sent to this page before this. `Api.open_run`'s
                # own payload carries neither key at all (a re-analyzed
                # run has no live monitor to have recorded a history
                # from), which is exactly how `run-view-completed.js`'s
                # own `renderTrajectory` already knows to hide the panel
                # rather than needing an explicit "not available" flag.
                "convergenceGenerations": result.convergence_generations,
                "convergenceHistories": result.convergence_histories,
                # The trajectory panel's own predicted-equilibrium overlay
                # (design doc §6.2, `_equilibrium_reference_payload`'s own
                # docstring) — `_start_scalar_run`'s own already-computed
                # value, threaded through unchanged rather than recomputed
                # a second time here.
                "equilibrium": equilibrium,
                # The trajectory panel's own identity-recovery curve
                # overlay (design doc §6.2, `_identity_recovery_reference_
                # payload`'s own docstring) — same reuse, not recomputed.
                "identityRecovery": identity_recovery,
                # The closed-form D(t)/G_ST(t) curves — same reuse.
                "closedForm": closed_form,
                # The window and tolerance the trailing mean is computed with.
                "convergence": _convergence_reference_payload(
                    result.params, result.manifest.generation_count
                ),
            }
            _attach_finished_run_to_study(study_id, output_directory, run_details)
            logger.info("run done: %s", output_directory)
            _publish_and_wait(
                publisher,
                window,
                f"fim.onRunDone({json.dumps(payload)})",
                label="run done",
                on_delivered=_notify_on_delivery(on_message, message),
            )
            _push_job_event(
                window,
                publisher,
                job_admission,
                job_id,
                "terminal",
                {"kind": "done", "value": payload},
            )
            return
        elif message[0] == "status":
            # Not terminal: a note such as "saving every deme pair's
            # statistics" while a large run's artifacts are written.
            publisher.publish(
                window,
                f"fim.onRunStatus({json.dumps(message[1])})",
                coalesce_key=("run-status", output_directory),
                label="run status",
            )
            _push_job_event(
                window, publisher, job_admission, job_id, "status", message[1]
            )
        elif message[0] in ("cancelled", "paused"):
            # Only a saved Run (`fim.gui.object_runner`) pauses; its
            # checkpoint is durable, so it resumes from Saved runs.
            handler = "onRunCancelled" if message[0] == "cancelled" else "onRunPaused"
            logger.info("run %s: %s", message[0], output_directory)
            _publish_and_wait(
                publisher,
                window,
                f"fim.{handler}({json.dumps(message[1])})",
                label=f"run {message[0]}",
                on_delivered=_notify_on_delivery(on_message, message),
            )
            _push_job_event(
                window,
                publisher,
                job_admission,
                job_id,
                "terminal",
                {"kind": message[0], "value": message[1]},
            )
            return
        else:
            logger.warning("run error: %s", message[1])
            _publish_and_wait(
                publisher,
                window,
                f"fim.onRunError({json.dumps(message[1])})",
                label="run error",
                on_delivered=_notify_on_delivery(on_message, message),
            )
            _push_job_event(
                window,
                publisher,
                job_admission,
                job_id,
                "terminal",
                {"kind": "error", "value": message[1]},
            )
            return


def _parse_max_workers(value: str) -> int | None:
    """Parse the Batch tab's own `max_workers` field.

    Returns `None` (meaning "use `batch_runner.default_max_workers()`")
    for anything that does not parse to a positive integer — this field
    has no validation UI of its own (`config_form.py`'s "O(1)/O(d)
    fields get a live widget" cardinality rule never covered it, since
    it is not a `SimulationParams` field at all), so a blank or
    corrupted value falls back to the default silently rather than
    blocking the run on a field the user has no way to see flagged.
    """
    try:
        parsed = int(value)
    except ValueError:
        return None
    return parsed if parsed > 0 else None


def _gui_sweep_core_budget() -> int:
    """Return the GUI sweep budget, leaving half the cores for other work."""
    process_cpu_count = getattr(os, "process_cpu_count", None)
    cpu_count = process_cpu_count() if process_cpu_count is not None else None
    return max(1, (cpu_count or os.cpu_count() or 1) // 2)


def _parse_generation(mode: str, generation_text: str) -> int | None:
    """Parse Screen 6's "final"/"choose" generation selector.

    Ported directly from the Tk-era `OpenRunScreen._parse_generation`
    — the same parsing rule, moved from a private Tk screen method to
    a module-level function here.

    Args:
        mode: `"final"` (the default) or `"choose"`.
        generation_text: The explicit generation number, read only when
            `mode == "choose"`.

    Returns:
        `None` for `"final"` (`reanalyze_trajectory`'s own "defaults to
        the run's final persisted generation"); the parsed integer for
        `"choose"`.

    Raises:
        ValueError: If `mode == "choose"` and `generation_text` is
            empty or not an integer.
    """
    if mode != "choose":
        return None
    try:
        return int(generation_text.strip())
    except ValueError as error:
        raise ValueError("generation must be an integer") from error


def _parse_differentiation_orders(text: str) -> tuple[float, ...]:
    """Parse Screen 6's optional differentiation-q sweep field.

    Ported directly from the Tk-era `OpenRunScreen`'s own module-level
    `_parse_differentiation_orders` — unchanged.

    Args:
        text: Zero or more space/comma-separated numbers; empty means
            no sweep.

    Returns:
        `()` for an empty/whitespace-only `text`; the parsed orders
        otherwise.

    Raises:
        ValueError: If any token is not a number.
    """
    stripped = text.strip()
    if not stripped:
        return ()
    tokens = stripped.replace(",", " ").split()
    try:
        return tuple(float(token) for token in tokens)
    except ValueError as error:
        raise ValueError(
            "differentiation-q sweep must be space/comma-separated numbers"
        ) from error


def _summary_batch_progress_payload(
    params: SimulationParams,
    run_id: str,
    working_directory: Path,
) -> dict[str, object]:
    """Build compact batch progress from sidecars without reading trajectories."""
    generations: list[int] = []
    for index in range(1, params.n_replicates + 1):
        replicate_run_id = f"{run_id}-r{index:03}"
        directory = replicate_output_directory(
            working_directory, run_id, replicate_run_id
        )
        sidecar = read_progress_sidecar(directory / ".progress")
        if sidecar is not None:
            generations.append(sidecar["generation"])
    payload: dict[str, object] = {
        "state": "running",
        "replicateCount": params.n_replicates,
        "reportedReplicateCount": len(generations),
        "maxGenerations": params.max_generations,
        "statistics": {},
    }
    if generations:
        payload["meanReportedGeneration"] = round(sum(generations) / len(generations))
    return payload


def _push_batch_progress(
    window: _EvaluatesJs,
    params: SimulationParams,
    run_id: str,
    working_directory: Path,
    live_deme_pair: Callable[[], tuple[int, int] | None] = lambda: None,
    digits: int = _FORMAT_STATISTIC_DEFAULT_DIGITS,
    initial_states: dict[str, ModelState] | None = None,
    on_progress: Callable[[dict[str, object]], None] | None = None,
    *,
    publisher: Publisher,
    job_admission: jobs.JobAdmission,
    job_id: str,
    view_level: Callable[[], jobs.ViewLevel] = lambda: "full",
) -> None:
    """Read every currently-reporting replicate's live state, push a pooled scatter.

    A replicate that has not yet written its own `.progress` sidecar
    (`read_progress_sidecar` returns `None`) or whose sidecar-reported
    generation is not yet safely readable (`read_live_state` returns
    `None` — a transient race, not an error; see its own docstring) is
    silently skipped for *this* tick, not treated as a failure: the
    next tick, `_BATCH_POLL_INTERVAL_SECONDS` later, tries again.

    `live_deme_pair` (`Api.get_live_deme_pair`, a bound-method
    reference read fresh every tick — see `_drain_run_messages`'s own
    identical parameter for the full reasoning) computes one more
    panel for the Progress screen's own live "Compare demes directly"
    selector, reusing this tick's own already-pooled points rather than
    re-reading every replicate's trajectory a second time.

    `statistics` is `reports_summary`'s own across-replicate confidence
    interval, computed from each currently-reporting replicate's *live*
    report (`report_for_state` on its just-read state) and pre-formatted
    server-side (`_interval_payload`) exactly like `_batch_done_payload`'s
    own `summary` field
    — keeps the running-state stats table live and populated rather
    than blank until the batch finishes. Naturally
    empty (`{}`) for the first tick or two, before a second replicate
    has reported anything to summarize yet — `reports_summary` never
    raises for that, unlike `replicate_summary`.

    `meanReportedGeneration`, when present (omitted while no replicate
    has reported anything yet), is the live batch trajectory panel's
    own x-axis for this tick (batch trajectory panel design `20260912-
    claude-sonnet-5-batch-trajectory-panel-design.md`, `selby/
    restricted`) — `run-view-running.js`'s own `accumulateLiveBatch
    Trajectory` appends it, paired with `statistics`' own per-name
    `mean`, to the same client-side trajectory accumulator a scalar
    run's own progress push already feeds.

    `initialStatistics` is the identical pooled-interval shape as
    `statistics`, but always for generation 0 specifically, across
    every replicate ever seen reporting so far (not only this tick's
    own currently-reporting subset — a replicate's own generation-0
    state never changes, so once read it stays counted even after that
    replicate moves on or finishes). Without this, the live trajectory
    panel's own x-axis could only ever start wherever the *first*
    two-or-more-replicates tick happened to land — plausibly generation
    10+ for a fast-running batch whose replicates had already outrun
    `_BATCH_POLL_INTERVAL_SECONDS`'s own first tick before this
    function ever got to look — silently misrepresenting how much of
    the run's own early history was actually skipped, not shown.
    `initial_states` is the cross-tick cache that makes this cheap: read
    once per replicate (`read_live_state(..., generation=0, ...)`, safe
    to call at any later generation too, since `trajectory.tlog` is
    append-only and generation 0's own rows are never overwritten),
    never re-read on a later tick.

    Args:
        window: See other bridge-pushing functions in this module.
        params: This batch's own validated configuration.
        run_id: This batch's own id (not any one replicate's).
        working_directory: Where replicates are writing, mid-run.
        live_deme_pair: See this function's own body, below.
        digits: `Api._significant_digits`, formatting every statistic
            this call sends exactly like every other bridge push does.
        initial_states: A cache this function both reads and writes,
            expected to be the *same* dict object across every tick of
            one batch's own poll loop (`_drain_batch_messages` creates
            one and passes it to every one of its own `_push_batch_
            progress` calls) — `None` (the default) is only for a
            caller that does not care about paying the one-time
            generation-0 read cost again on every call, such as a test
            exercising a single tick in isolation.
        on_progress: Test-only hook, called with this tick's own
            `progress_payload` once this tick's own push has actually
            been attempted (`publisher`'s own `on_delivered`, via
            `_notify_on_delivery`) — see `Api.__init__`'s own docstring
            for what it is for. A coalesced-away tick's own call never
            fires at all.
        publisher: Queues this tick's push instead of calling `window.
            evaluate_js` directly (`fim.gui.publisher`'s own module
            docstring) — coalesced per `working_directory`, so a batch
            whose page is briefly behind never backs up more than one
            undelivered tick.
        job_admission: `Api._jobs`, for this tick's own addressed
            companion push (`_push_job_event`).
        job_id: This batch's own job id.
        view_level: Read on every poll; summary uses sidecars without
            opening any replicate trajectory logs.
    """
    if initial_states is None:
        initial_states = {}
    if view_level() == "summary":
        summary_payload = _summary_batch_progress_payload(
            params, run_id, working_directory
        )
        publisher.publish(
            window,
            f"fim.onBatchProgress({json.dumps(summary_payload)})",
            coalesce_key=("batch-progress", working_directory),
            label="batch progress",
            on_delivered=_notify_on_delivery(on_progress, summary_payload),
        )
        _push_job_event(
            window,
            publisher,
            job_admission,
            job_id,
            "progress",
            summary_payload,
            coalesce_key=("job-event-progress", job_id),
        )
        return
    states: list[ModelState] = []
    for index in range(1, params.n_replicates + 1):
        replicate_run_id = f"{run_id}-r{index:03}"
        directory = replicate_output_directory(
            working_directory, run_id, replicate_run_id
        )
        sidecar = read_progress_sidecar(directory / ".progress")
        if sidecar is None:
            continue
        trajectory_path = directory / TRAJECTORY_LOG_FILENAME
        state = read_live_state(
            trajectory_path,
            replicate_run_id,
            sidecar["generation"],
            params.loci,
        )
        if state is not None:
            states.append(state)
        if replicate_run_id not in initial_states:
            initial_state = read_live_state(
                trajectory_path, replicate_run_id, 0, params.loci
            )
            if initial_state is not None:
                initial_states[replicate_run_id] = initial_state
    pooled_points: FloatArray | None
    pooled_source_lengths: list[int] | None
    if states:
        pooled_points, pooled_source_lengths = (
            pooled_frequency_points_and_source_lengths(states)
        )
    else:
        pooled_points, pooled_source_lengths = None, None
    panels = (
        panels_from_points(
            pooled_points, params.d, source_lengths=pooled_source_lengths
        )
        if pooled_points is not None
        else []
    )
    raw_summary = reports_summary(
        [
            report_for_state(
                state, params, run_id=run_id, converged=False, reason="in progress"
            )
            for state in states
        ]
    )
    statistics = {
        name: _interval_payload(interval, digits)
        for name, interval in raw_summary.items()
    }
    raw_initial_summary = reports_summary(
        [
            report_for_state(
                state,
                params,
                run_id=run_id,
                converged=False,
                reason="initial conditions",
            )
            for state in initial_states.values()
        ]
    )
    initial_statistics = {
        name: _interval_payload(interval, digits)
        for name, interval in raw_initial_summary.items()
    }
    progress_payload: dict[str, object] = {
        "replicateCount": params.n_replicates,
        "reportedReplicateCount": len(states),
        "maxGenerations": params.max_generations,
        "panels": panels,
        "demeCount": params.d,
        "statistics": statistics,
        "initialStatistics": initial_statistics,
    }
    if states:
        # `panels` is non-empty exactly when `states` is (both come
        # from the same `pooled_points is not None` check, above), so
        # these three fields share one guard rather than three.
        #
        # The parameter strip's own `alleles` slot while the batch is
        # live (`_panel_allele_count`'s own docstring) -- the identical
        # pooled panel `"panels"`, above, draws, so this reads the pool
        # correctly the same way the scatter's own "most frequent"
        # markers already do (`_per_source_highlighted_indices`), not
        # the single-replicate founding count `configSummary.alleles`
        # still shows.
        progress_payload["currentAlleleCount"] = _panel_allele_count(panels[0])
        progress_payload["literatureVisuals"] = pooled_literature_visual_payload(
            states, params
        )
        # The live batch trajectory panel's own x-axis (batch trajectory
        # panel design `20260912-claude-sonnet-5-batch-trajectory-panel-
        # design.md`, `selby/restricted`, approach A): no single tick
        # has one shared "generation" the way a scalar run's own
        # progress push does, since replicates report at different
        # generations by construction -- the *mean* across whichever
        # replicates have reported this tick gives a meaningful, if
        # approximate, sense of "how far along," without a fastest-
        # replicate outlier dragging it forward the way a *max* would.
        # Rounded to the nearest integer for a clean axis tick; omitted
        # entirely (not `0`) when no replicate has reported yet, so the
        # client's own accumulator (`accumulateLiveBatchTrajectory`)
        # knows to skip this tick rather than plot a bogus generation 0.
        progress_payload["meanReportedGeneration"] = round(
            sum(state.generation for state in states) / len(states)
        )
    pair = live_deme_pair()
    if pair is not None and pooled_points is not None:
        first_deme, second_deme = pair
        # Same defensive fallback as `_drain_run_messages`'s own
        # identical case: only a stale, out-of-range selection ever
        # reaches this `suppress` — a self-comparison is not an error.
        with contextlib.suppress(ValueError):
            progress_payload["pairPanel"] = deme_pair_panel(
                pooled_points,
                first_deme - 1,
                second_deme - 1,
                source_lengths=pooled_source_lengths,
            )
    publisher.publish(
        window,
        f"fim.onBatchProgress({json.dumps(progress_payload)})",
        coalesce_key=("batch-progress", working_directory),
        label="batch progress",
        on_delivered=_notify_on_delivery(on_progress, progress_payload),
    )
    _push_job_event(
        window,
        publisher,
        job_admission,
        job_id,
        "progress",
        progress_payload,
        coalesce_key=("job-event-progress", job_id),
    )


def _batch_done_payload(
    params: SimulationParams,
    run_id: str,
    output_directory: Path,
    results: tuple[RunResult | GuiRunResult, ...],
    digits: int = _FORMAT_STATISTIC_DEFAULT_DIGITS,
) -> dict[str, Any]:
    """Build `fim.onBatchDone`'s own payload from a batch's final results.

    `replicates` is the row data for the completed view's own batch
    table (one row per *published* replicate — `results`' own length,
    not necessarily `params.n_replicates`: an adaptive
    early stop can end a batch short of its own cap),
    including each row's own `trajectoryPath` — joined here, in Python
    (`replicate_output_directory`), rather than the page
    concatenating `outputDirectory` and a replicate directory name
    itself (the same Windows mixed-separator risk `list_recent_runs`'
    own docstring names) — for "Open replicate" to hand
    straight to `Api.open_run` with no path logic of its own. `summary`
    is `replicate_summary`'s own per-statistic confidence interval,
    pre-formatted server-side (`_interval_payload`, which wraps
    `format_statistic`, matching every other statistic this bridge ever
    sends the page: the client never reimplements Python's own display
    formatting, for a batch's own results the same as a scalar run's,
    and decides once — there rather than on the page — whether this
    interval has an honest symmetric summary to state at all) — omitted
    entirely (an empty
    `{}`) if `replicate_summary` itself has too few results to define
    an interval from, its own documented `ValueError` case, not
    something this bridge treats as a real error partway through an
    otherwise-successful batch.

    `effectiveAlleles` is `_effective_allele_interval_summary`'s own
    result — `summary`'s own $H_S$ / $H_T$ intervals, transformed to the
    effective-number-of-alleles scale (design doc §7.7, the same
    transform a scalar run's own `effectiveAlleles` payload already
    applies to a single point) — empty (`{}`) exactly when `summary`
    itself has no `"H_S"` entry, for the identical reason.

    `digits` is `_drain_batch_messages`'s own snapshot of `Api.
    _significant_digits`, taken when the batch's own background thread
    started — matching `_drain_run_messages`'s identical "started, not
    live" scope for the same View-menu setting.

    `p0Statistics` carries the six named statistics for the seeded
    generation-0 state, pre-formatted like every other statistic this
    bridge sends — giving the table a baseline row the researcher can
    compare every replicate against.

    `pooledConvergenceHistories` is `pooled_convergence_histories`'s
    own result, pre-formatted (batch trajectory panel design `20260912-
    claude-sonnet-5-batch-trajectory-panel-design.md`, `selby/
    restricted`, commit 2) — deliberately a different key from a scalar
    "done" payload's own `convergenceHistories` (bare per-generation
    floats, one shared generation list) rather than reusing that name
    for a differently-shaped value: each point here already carries its
    own `generation` alongside `mean`/`low`/`high`/`sampleCount`, since
    different statistics can have different generation coverage once
    replicates start dropping out (that function's own docstring).
    Empty (`{}`), the same as `summary` immediately above, if
    `pooled_convergence_histories` itself has too few results to define
    even one generation's own interval from.

    `literatureVisuals` is `pooled_literature_visual_payload`'s own
    result, over every published replicate's own `final_state` — a
    real, reported gap, found live: a completed batch's own run view
    simply never sent this key at all, so `run-view-running.js`'s own
    `alleleCompositionCard`/`frequencySpectrumCard` stayed unconditionally
    hidden for any batch, scalar and batch runs otherwise being "the
    same abstraction... no matter how large the set is." The identical
    pooling `panels`, just above, already applies to the scatter panel.
    """
    try:
        raw_pooled_histories = pooled_convergence_histories_from_pairs(
            [
                (result.convergence_generations, result.convergence_histories)
                for result in results
            ]
        )
    except ValueError:
        raw_pooled_histories = {}
    pooled_convergence_histories_payload = _pooled_histories_payload(
        raw_pooled_histories, digits
    )
    return _pooled_batch_payload(
        params,
        run_id,
        output_directory,
        replicate_ids=[result.run_id for result in results],
        reports=[result.report for result in results],
        final_states=[result.final_state for result in results],
        trajectory_paths=[
            replicate_output_directory(output_directory, run_id, result.run_id)
            / TRAJECTORY_LOG_FILENAME
            for result in results
        ],
        digits=digits,
        pooled_convergence_histories_payload=pooled_convergence_histories_payload,
        convergence_note=_derived_convergence_note(params),
    )


def _pooled_histories_payload(
    raw_pooled_histories: Mapping[str, Sequence[Mapping[str, float]]],
    digits: int,
) -> dict[str, list[dict[str, Any]]]:
    """Format pooled convergence histories for the client.

    Shared by the live "done" push and by a reopened batch/Study, whose
    histories are rebuilt from disk rather than watched (`_rebuilt_
    pooled_histories`). One formatter so the two cannot drift into
    describing the same curve differently.

    Args:
        raw_pooled_histories: `pooled_convergence_histories`' own
            return, or an empty mapping.
        digits: Significant digits for every formatted value.

    Returns:
        One list of `{"generation", "mean", "low", "high",
        "sampleCount"}` entries per statistic name.
    """
    return {
        name: [
            {
                "generation": point["generation"],
                "mean": format_statistic(point["mean"], digits),
                "low": format_statistic(point["low"], digits),
                "high": format_statistic(point["high"], digits),
                "sampleCount": point["sample_count"],
            }
            for point in points
        ]
        for name, points in raw_pooled_histories.items()
    }


def _rebuilt_pooled_histories(
    replicate_ids: Sequence[str],
    trajectory_paths: Sequence[Path],
    params_list: Sequence[SimulationParams],
    digits: int,
) -> dict[str, list[dict[str, Any]]]:
    """Recompute a reopened batch's/Study's own pooled trajectory from disk.

    Pooled convergence histories are a byproduct of a live run's own
    `ConvergenceMonitor` and are never persisted, so a reopened batch
    used to carry none at all -- and, the pooled curve being the only
    trajectory a batch has, the Run card dropped the trajectory graph
    from its selector entirely. Reported directly.

    Each replicate's own history is rebuilt from its persisted states
    (`fim.reanalyze.replicate_convergence_history`) and then pooled by
    the same function the live path uses, so the reopened curve is the
    same measurement rather than a second, similar-looking one.

    Args:
        replicate_ids: Each replicate's own run id, positionally
            matching `trajectory_paths` and `params_list`.
        trajectory_paths: Each replicate's own `trajectory.tlog`.
        params_list: Each replicate's own validated parameters (a
            Study's members are separate runs, so these are read per
            replicate rather than shared).
        digits: Significant digits for every formatted value.

    Returns:
        `_pooled_histories_payload`'s own shape -- empty if fewer than
        two replicates are readable (no interval to define), or if any
        replicate's trajectory cannot be read, which is a degraded
        graph rather than a failed reopen.
    """
    pairs: list[tuple[Sequence[int], Mapping[str, Sequence[float]]]] = []
    try:
        for replicate_id, trajectory_path, replicate_params in zip(
            replicate_ids, trajectory_paths, params_list, strict=True
        ):
            generations, histories = replicate_convergence_history(
                trajectory_path, replicate_id, replicate_params
            )
            if generations:
                pairs.append((generations, histories))
    except (OSError, ValueError):
        return {}
    try:
        raw = pooled_convergence_histories_from_pairs(pairs)
    except ValueError:
        return {}
    return _pooled_histories_payload(raw, digits)


# The "scientifically meaningful" subset a Study's own members are
# checked against before pooling (`Api.open_study`) -- everything that
# changes what the simulation itself actually models, deliberately
# excluding execution/administrative fields (`engine_backend`, `jit`,
# `n_replicates`, convergence/replicate tuning, `track_expensive_
# statistics`) that two runs of "the same underlying question" can
# reasonably differ on without ceasing to be poolable candidates for
# it (`20260919-claude-sonnet-5-unified-batch-and-study-results-
# reopen-design.md`, `selby/restricted`, §2, open questions).
_STUDY_HOMOGENEITY_FIELDS: Final = (
    "N",
    "d",
    "m",
    "mu",
    "loci",
    "mutation_model",
    "migrant_sampling",
)


def _study_parameter_mismatches(
    params_list: Sequence[SimulationParams],
) -> dict[str, list[str]]:
    """Name every `_STUDY_HOMOGENEITY_FIELDS` entry that varies across `params_list`.

    A warning, never a refusal (§2's own resolution: pooling runs in
    the same parameter neighborhood is a legitimate, intentional
    choice, not always a mistake) -- `Api.open_study` pools every
    member regardless of this function's own result, surfacing it only
    so nothing is silently hidden from whoever is looking at the
    pooled numbers afterward.

    Returns:
        `{field: [distinct value, ...]}` for every field with more than
        one distinct value across `params_list`, each value `json.
        dumps`'d (a plain scalar for `N`/`d`/`m`/`mu` in the common
        case, a compact literal list/mapping for a per-deme table or a
        multi-locus list, either way something a human can read
        directly in a "varies across members" note) — empty when every
        member agrees on every field, or when given fewer than two
        members to compare at all.
    """
    _minimum_comparable_count = 2
    if len(params_list) < _minimum_comparable_count:
        return {}
    serialized = [params.to_dict() for params in params_list]
    mismatches: dict[str, list[str]] = {}
    for field in _STUDY_HOMOGENEITY_FIELDS:
        distinct_values: list[str] = []
        for entry in serialized:
            text = json.dumps(entry[field], sort_keys=True)
            if text not in distinct_values:
                distinct_values.append(text)
        if len(distinct_values) > 1:
            mismatches[field] = distinct_values
    return mismatches


def _pooled_batch_payload(
    params: SimulationParams,
    run_id: str,
    output_directory: Path,
    *,
    replicate_ids: Sequence[str],
    reports: Sequence[FinalReport],
    final_states: Sequence[ModelState],
    trajectory_paths: Sequence[Path],
    digits: int,
    pooled_convergence_histories_payload: dict[str, Any],
    convergence_note: str,
) -> dict[str, Any]:
    """Shared aggregation behind a batch's own "done" payload (`_batch_
    done_payload`, above), a reopened batch's own payload (`Api.open_
    batch`), and a reopened Study's own pooled payload (`Api.open_
    study`) -- everything a batch's own completed Results card needs.

    The convergence-history trajectory panel is the one piece each
    caller computes for itself rather than this function guessing at
    its source: a live run's own `ConvergenceMonitor` produces it as a
    byproduct, and nothing persists it to disk, so a reopened batch or
    Study instead rebuilds it from each replicate's own stored states
    (`_rebuilt_pooled_histories`). It is still passed in rather than
    computed here because only the caller knows which of those two it
    has.

    `convergence_note` is passed in for the identical reason: a live
    batch's own `params` (`_batch_done_payload`'s own caller) already
    has a real `auto_derived`/`relaxation_time`, but `params` reconstructed
    from a reopened batch's own manifest never does
    (`_derived_convergence_note_from_manifest`'s own docstring has the
    full account) -- only a reopened caller has a replicate's own
    per-run manifest on hand to source it from instead, so this function
    itself stays agnostic to which case it is in.

    `replicate_ids`/`reports`/`final_states`/`trajectory_paths` are
    four parallel sequences, one entry per published replicate, rather
    than a single sequence of `RunResult`-shaped objects: a live
    batch's own results genuinely are `RunResult` tuples (`_batch_done_
    payload`'s own caller), but a reopened batch or Study has no
    `RunResult` at all -- only each replicate's own id and whatever
    `reanalyze_trajectory` returns per replicate (`Api.open_batch`/
    `open_study`) -- and this function's own job (build the table, the
    pooled CI, the pooled scatter, `p0Statistics`) never actually reads
    anything else a full `RunResult` would have offered. `trajectory_
    paths` is taken as given rather than re-derived from `output_
    directory`/`run_id` (`replicate_output_directory`'s
    own convention, which `_batch_done_payload`'s own caller still uses
    to build it): a Study's own members are not all replicates of one
    shared batch directory the way that convention assumes, so each
    caller resolves its own paths and hands them over directly.
    """
    replicates = [
        {
            "generation": report["generation"],
            "converged": report["converged"],
            "reason": report["reason"],
            "statistics": {
                name: format_report_statistic(
                    cast("Mapping[str, object]", report), name, digits
                )
                for name in _RESULT_STATISTIC_NAMES
            },
            "trajectoryPath": str(trajectory_path),
            # `replicate_id` (`"{run_id}-r{index:03}"` for a batch's own
            # replicate, `replicate_output_directory`'s own
            # naming convention, or a bare run's own `run_id` for a
            # Study member that is not itself a batch) --
            # `webui/screens/run-view-completed.js`'s own `replicateLabel`
            # extracts the short `#NNN` suffix when present for display.
            # Multiple replicates legitimately converging at the same
            # generation is unremarkable, not a bug, so the table needs
            # this to tell those rows apart.
            "replicateId": replicate_id,
        }
        for replicate_id, report, trajectory_path in zip(
            replicate_ids, reports, trajectory_paths, strict=True
        )
    ]
    # `reports_summary` (unlike `replicate_summary`, the `RunResult`-only
    # wrapper this used to call) never raises -- it already omits any
    # statistic short of two defined values, "including every statistic,
    # given fewer than two reports overall" (its own docstring) -- so
    # fewer than two `reports` here already yields the identical `{}`
    # this function's own callers have always gotten from that case, no
    # `try`/`except` needed to reach it.
    raw_summary = reports_summary(reports)
    summary = {
        name: _interval_payload(interval, digits)
        for name, interval in raw_summary.items()
    }
    effective_alleles = _effective_allele_interval_summary(raw_summary, digits)
    p0_state = generate_initial_state(params)
    p0_report = report_for_state(
        p0_state,
        params,
        run_id=run_id,
        converged=False,
        reason="initial conditions",
    )
    p0_statistics = {
        name: format_report_statistic(
            cast("Mapping[str, object]", p0_report), name, digits
        )
        for name in _RESULT_STATISTIC_NAMES
    }
    # A live batch's own replicates, or a reopened batch's own, always
    # share one `d`/locus shape by construction -- neither ever reaches
    # the `except` branches below. A reopened Study's own members are
    # the one caller that can genuinely disagree (§2's own "warn, never
    # refuse" resolution: a mismatched `d` is reported via `Api.open_
    # study`'s own `parameterMismatches`, not blocked) -- pooling their
    # own frequency points into one panel is then a real shape mismatch,
    # not a bug, so this degrades to "nothing to plot" rather than
    # crashing the whole reopen over it.
    try:
        panels = pooled_scatter_panels(final_states, params.d)
    except ValueError:
        panels = pooled_scatter_panels((), params.d)
    try:
        # No final states at all (a batch reopened from its saved
        # summary alone, `_report_only_batch_payload`) has nothing to
        # pool; the pooling functions index the first state.
        if not final_states:
            raise ValueError("no final states to pool")
        literature_visuals = pooled_literature_visual_payload(final_states, params)
    except ValueError:
        literature_visuals = {
            "alleleComposition": {},
            "frequencySpectrum": {},
            "isolationByDistance": None,
        }
    payload: dict[str, Any] = {
        "runId": run_id,
        "directoryName": output_directory.name,
        "configSummary": _run_config_summary(params),
        "convergenceNote": convergence_note,
        "outputDirectory": str(output_directory),
        "panels": panels,
        "replicates": replicates,
        "summary": summary,
        "effectiveAlleles": effective_alleles,
        "demeCount": params.d,
        "p0Statistics": p0_statistics,
        "pooledConvergenceHistories": pooled_convergence_histories_payload,
        "literatureVisuals": literature_visuals,
        "batch": _batch_description_payload(params, len(replicate_ids)),
    }
    if panels:
        # The parameter strip's own `alleles` slot, overriding
        # `configSummary`'s own single-replicate founding count with
        # the pooled scatter's own dots (`_panel_allele_count`'s own
        # docstring) -- a live batch's own "done" push, a reopened
        # batch, and a reopened Study's own pooled payload all share
        # this one function, so all three get it from this one place.
        payload["currentAlleleCount"] = _panel_allele_count(panels[0])
    return payload


def _batch_description_payload(
    params: SimulationParams, replicate_count: int
) -> dict[str, Any]:
    """Describe how a batch was configured to stop, for the results messages.

    The results card says in sentences how many replicates ran and why the
    batch stopped; the page decides that from these facts and the
    summary's intervals, so one source of truth (the configuration) serves
    both a live batch and a reopened one.

    Args:
        params: The batch's configuration (for a pooled Study, one member's).
        replicate_count: How many replicates were published.

    Returns:
        `{"replicates", "cap", "minimum", "precision", "confidence",
        "method", "stopEarly", "statistics"}`: the replicates that ran, the
        configured cap and minimum, the plus-or-minus `precision` and the
        `confidence` level of the interval, the `precision_method`, whether
        `stop_batch_early` is on, and the statistics the rule watches.
    """
    watched = params.convergence_statistic
    return {
        "replicates": replicate_count,
        "cap": params.n_replicates,
        "minimum": params.replicate_minimum,
        "precision": params.precision,
        "confidence": params.confidence,
        "method": params.precision_method,
        "stopEarly": params.stop_batch_early,
        "statistics": [watched] if isinstance(watched, str) else list(watched),
    }


def _drain_batch_messages(
    window: _EvaluatesJs,
    message_queue: queue.Queue[batch_runner.BatchMessage],
    params: SimulationParams,
    run_id: str,
    output_directory: Path,
    digits: int = _FORMAT_STATISTIC_DEFAULT_DIGITS,
    live_deme_pair: Callable[[], tuple[int, int] | None] = lambda: None,
    on_message: Callable[[batch_runner.BatchMessage], None] | None = None,
    on_progress: Callable[[dict[str, object]], None] | None = None,
    study_id: str | None = None,
    run_details: RunDetails | None = None,
    *,
    publisher: Publisher,
    job_admission: jobs.JobAdmission,
    job_id: str,
    view_level: Callable[[], jobs.ViewLevel] = lambda: "full",
) -> None:
    """Push every `batch_runner.BatchMessage`, polling live progress between them.

    Unlike `_drain_run_messages`'s single blocking `message_queue.get()`
    loop, this thread has two jobs to interleave (`fim.gui.batch_
    runner`'s own module docstring: "a lightweight poller... discovers
    progress by reading each in-flight replicate's own `.progress`
    sidecar"): draining `message_queue` for the batch's own terminal
    outcome, and periodically pushing a pooled live-progress scatter —
    nothing about a batch's own per-generation progress is queued the
    way a scalar run's is, since it is entirely file-mediated
    (`doc/fim-gui-design.md` §7.2).

    The very first message is always `("started", working_directory)`
    — `batch_runner._batch_worker` posts it before calling `simulate_params(...)`
    at all — so this thread blocks for it specifically before its own
    poll loop starts: nothing here is possible without knowing where
    the batch's replicates are actually writing.

    `digits` rides along only to hand to `_batch_done_payload` once the
    batch's own `"done"` message arrives — this thread does no
    statistic formatting of its own before that point. `live_deme_pair`
    rides along the opposite way — read on every poll tick, handed
    straight to `_push_batch_progress` (see its own docstring), never
    to `_batch_done_payload` (Screen 4's own completed-batch selector
    is a separate, on-demand mechanism, `get_batch_deme_pair_panel`).
    `on_progress` also rides along to `_push_batch_progress`, unchanged
    every tick — see `Api.__init__`'s own docstring for what it is for.

    `study_id` (`Api.start_run`'s own already-validated argument) is
    attached to `output_directory` only once the batch's own `"done"`
    message arrives, exactly mirroring `_drain_run_messages`'s own
    identical ordering one level down.

    `job_admission`/`job_id`, as `_drain_run_messages`'s own identical
    parameters: forwarded to `_push_batch_progress` and this function's
    own pushes alike, so every one of this batch's addressed `fim.
    onJobEvent` pushes shares the one job id and sequence.
    """
    started = message_queue.get()
    if started[0] != "started":
        # Structurally unreachable: `_batch_worker` always posts
        # `("started", working_directory)` first, before anything else
        # (`batch_runner.py`'s own comment at that call site) — this
        # narrows `started[1]`'s type for mypy the same way every other
        # `BatchMessage`/`RunMessage` union member is narrowed elsewhere
        # in this file, rather than indexing it away with a cast.
        raise RuntimeError(f"expected a 'started' message first, got {started[0]!r}")
    if on_message is not None:
        on_message(started)
    working_directory = started[1]
    logger.debug("batch message-drain thread started: %s", working_directory)
    # One dict, for this batch's entire poll loop -- `_push_batch_
    # progress`'s own `initial_states` parameter, read once per
    # replicate (the first tick that sees it reporting at all) and
    # never re-read on a later tick.
    initial_states: dict[str, ModelState] = {}
    while True:
        try:
            message = message_queue.get(timeout=_BATCH_POLL_INTERVAL_SECONDS)
        except queue.Empty:
            _push_batch_progress(
                window,
                params,
                run_id,
                working_directory,
                live_deme_pair,
                digits,
                initial_states,
                on_progress,
                publisher=publisher,
                job_admission=job_admission,
                job_id=job_id,
                view_level=view_level,
            )
            continue
        if message[0] == "status":
            # Not terminal (`batch_runner.StatusMessage`): show it and
            # keep draining.
            publisher.publish(
                window,
                f"fim.onRunStatus({json.dumps(message[1])})",
                coalesce_key=("batch-status", output_directory),
                label="batch status",
            )
            _push_job_event(
                window, publisher, job_admission, job_id, "status", message[1]
            )
            continue
        if message[0] == "done":
            payload = _batch_done_payload(
                params, run_id, output_directory, message[1], digits
            )
            _attach_finished_run_to_study(study_id, output_directory, run_details)
            logger.info("batch done: %s", output_directory)
            _publish_and_wait(
                publisher,
                window,
                f"fim.onBatchDone({json.dumps(payload)})",
                label="batch done",
                on_delivered=_notify_on_delivery(on_message, message),
            )
            _push_job_event(
                window,
                publisher,
                job_admission,
                job_id,
                "terminal",
                {"kind": "done", "value": payload},
            )
            return
        elif message[0] == "paused":
            logger.info(
                "batch paused: %s at generation %s", output_directory, message[1]
            )
            _publish_and_wait(
                publisher,
                window,
                f"fim.onRunPaused({message[1]})",
                label="batch paused",
                on_delivered=_notify_on_delivery(on_message, message),
            )
            _push_job_event(
                window,
                publisher,
                job_admission,
                job_id,
                "terminal",
                {"kind": "paused", "value": message[1]},
            )
            return
        elif message[0] == "cancelled":
            cancelled_payload = {"replicateIndex": message[1], "generation": message[2]}
            logger.info("batch cancelled: %s", output_directory)
            _publish_and_wait(
                publisher,
                window,
                f"fim.onBatchCancelled({json.dumps(cancelled_payload)})",
                label="batch cancelled",
                on_delivered=_notify_on_delivery(on_message, message),
            )
            _push_job_event(
                window,
                publisher,
                job_admission,
                job_id,
                "terminal",
                {"kind": "cancelled", "value": cancelled_payload},
            )
            return
        else:
            logger.warning("batch error: %s", message[1])
            _publish_and_wait(
                publisher,
                window,
                f"fim.onBatchError({json.dumps(message[1])})",
                label="batch error",
                on_delivered=_notify_on_delivery(on_message, message),
            )
            _push_job_event(
                window,
                publisher,
                job_admission,
                job_id,
                "terminal",
                {"kind": "error", "value": message[1]},
            )
            return


def _worker_ping() -> str:
    """Module-level, picklable — the target of `Api.ping_from_worker`'s worker call.

    Must be module-level, not a closure or a bound method: the same
    picklability discipline `fim.engine.lineal.require_picklable` enforces on
    every real `store_factory` (`fim.gui.batch_runner._replicate_store_
    factory`, `src/fim/cli.py:404`), checked here for the bridge's own
    dispatcher itself.
    """
    return "pong from worker"


def _configure_macos_native_about_panel() -> None:
    """Populate the version/copyright/icon the native About FIM panel shows.

    macOS's app menu always carries its own "About FIM" item, wired by
    `pywebview`'s Cocoa backend straight to the standard Cocoa selector
    `orderFrontStandardAboutPanel:` (`webview.platforms.cocoa._add_app_
    menu`) -- a completely separate, OS-native dialog from `fim`'s own
    Help > "About fim" `MenuAction`, which instead opens the branded
    HTML `modal-about` dialog (`screens/config-modals.js`'s
    `showAboutModal`). The two are never the same code path: a user
    who opens the native one by way of the "FIM" app menu (its
    standard, expected macOS position) sees whatever this function last
    set on `NSBundle.mainBundle()`'s info dictionary and `NSApplication.
    sharedApplication().applicationIconImage`, regardless of the HTML
    dialog's own content.

    Before this ran, that native panel showed only the bare app name
    over a generic folder icon: `_set_macos_application_name` sets
    `CFBundleName` alone, and an unbundled `python3` process supplies
    none of `CFBundleShortVersionString`, `CFBundleVersion`, or
    `NSHumanReadableCopyright` for the standard panel to read, nor any
    icon for `NSApplication.applicationIconImage` to fall back to. This
    fills in the same facts `get_about_info` already gives the HTML
    dialog -- version and Marie Selby Botanical Gardens attribution --
    plus the shipped orchid mark as the app icon, so both About
    surfaces agree rather than one being blank.

    A no-op everywhere except macOS, and tolerant of `AppKit`/icon-file
    absence for the same reason `_set_macos_application_name` is: a
    cosmetic About panel is never worth failing application startup
    over.
    """
    if sys.platform == "darwin":
        try:
            from AppKit import NSApplication, NSBundle, NSImage  # noqa: PLC0415
        except ImportError:
            return
        bundle = NSBundle.mainBundle()
        info = bundle.localizedInfoDictionary() or bundle.infoDictionary()
        if info is not None:
            info["CFBundleShortVersionString"] = fim_version
            info["CFBundleVersion"] = fim_version
            info["NSHumanReadableCopyright"] = (
                "Marie Selby Botanical Gardens (https://selby.org/botany/)"
            )
        logo_path = _branding_directory() / "selby-orchid-logo.jpeg"
        if logo_path.is_file():
            image = NSImage.alloc().initWithContentsOfFile_(str(logo_path))
            if image is not None:
                NSApplication.sharedApplication().setApplicationIconImage_(image)


# How long `await_bridge_threads` waits for pywebview's own in-flight
# bridge-call threads to finish delivering before giving up, here in
# production (`_settle_before_close`/`_build_menu`'s own "Quit fim"
# wrapper, both below). Deliberately short, unlike `test/gui/conftest.
# py`'s own separately-tracked, more generous 10.0s: this runs
# synchronously on the platform's own native UI-event thread (confirmed
# live -- design doc `20260912-claude-sonnet-5-shutdown-bridge-thread-
# settle-design.md`, `selby/restricted`), so a real user closing the
# window pays this bound directly as a perceptible pause if it is ever
# actually reached, not merely a test process's own teardown budget. A
# bridge call that is genuinely still running finishes in well under a
# second under ordinary load (`js_bridge_call`'s own round trip is a
# single `Api` method invocation, never a long-running operation run
# synchronously) -- low single digits gives real headroom over that
# without ever reading as "the app froze" in the overwhelmingly common
# case (nothing in flight at all), where this constant is never on the
# critical path to begin with.
_BRIDGE_SETTLE_TIMEOUT_SECONDS: Final[float] = 3.0
_BRIDGE_SETTLE_POLL_INTERVAL_SECONDS: Final[float] = 0.1


def in_flight_bridge_threads(
    candidates: Iterable[threading.Thread] | None = None,
) -> list[threading.Thread]:
    """Return the pywebview bridge-delivery threads that would block shutdown.

    Split out from `await_bridge_threads` so it can be tested against an
    explicit thread list — asserting against live interpreter state
    instead would make a test's own result depend on whichever other
    thread happens to be running in the same process at the moment,
    order-dependence this project treats as a defect rather than as
    flakiness.

    Args:
        candidates: Threads to examine (default: `threading.enumerate()`).

    Returns:
        Every candidate that is a live, non-daemon pywebview bridge thread.
    """
    return [
        thread
        for thread in (
            threading.enumerate() if candidates is None else list(candidates)
        )
        # Identified by target qualified name rather than by thread name:
        # pywebview numbers these threads (`Thread-1162 (_call)`), so the
        # number is meaningless, while the target's qualified name is
        # stable. Matched as a suffix so nesting depth does not matter.
        if not thread.daemon
        and thread.is_alive()
        and getattr(getattr(thread, "_target", None), "__qualname__", "").endswith(
            "js_bridge_call.<locals>._call"
        )
    ]


def await_bridge_threads(timeout: float = _BRIDGE_SETTLE_TIMEOUT_SECONDS) -> bool:
    """Wait for pywebview's own in-flight bridge-call threads to finish.

    pywebview delivers each `window.pywebview.api.*` call on a
    *non-daemon* thread (`js_bridge_call.<locals>._call` in `webview.
    util`). A window destroyed — or, on most platforms, closed by the
    user — while one is still in flight leaves that thread running, and
    `threading._shutdown` then waits on it forever: `ISSUES.md`'s own
    "Intermittent hang during GUI shutdown" entry, first captured in CI
    on 2026-09-07 with this exact thread named in the diagnostic dump.

    Originally test-only (`test/gui/conftest.py`), moved here in full —
    design doc `20260912-claude-sonnet-5-shutdown-bridge-thread-settle-
    design.md` (`selby/restricted`) — so production code and the test
    suite share one implementation of the wait rather than two that can
    drift apart. Each individual instance of this leak found before this
    function existed was fixed at its own call site instead, by awaiting
    the call and polling a settle flag (`webui/screens/open-run.js`'s own
    `window.__fimOpenRunRecentRunsLoaded`, for one) — that works but is
    per-call-site and must be repeated for every new screen; this is the
    structural backstop for the ones nobody remembered to fix, or cannot
    practically fix that way at all (a user closing the window is not a
    call site this codebase controls the timing of).

    Deliberately does not fail or raise on timeout. A leaked bridge
    thread is a real defect worth surfacing on its own terms — `test/
    conftest.py`'s own `pytest_unconfigure` diagnostics name the thread
    precisely, when this runs inside the test suite — but this
    function's own job is only to give a genuinely in-flight call a real
    chance to finish before whatever comes next (a window destroy, a
    test's own teardown) proceeds regardless. It does log a warning
    naming the calls still running, so a close that had to give up
    leaves evidence at once rather than only in the deadman's dump 20
    seconds later.

    Args:
        timeout: Total seconds to wait for all such threads to finish.

    Returns:
        `True` as soon as no bridge thread is alive; `False` when
        `timeout` elapses first.
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not in_flight_bridge_threads():
            return True
        time.sleep(_BRIDGE_SETTLE_POLL_INTERVAL_SECONDS)
    stranded = in_flight_bridge_threads()
    if not stranded:
        return True
    with _IN_FLIGHT_LOCK:
        names = sorted(
            _IN_FLIGHT_CALLS.get(thread.ident or 0, ("<delivering a result>", 0.0))[0]
            for thread in stranded
        )
    logger.warning(
        "%d bridge call(s) still in flight after %gs: %s",
        len(stranded),
        timeout,
        ", ".join(names),
    )
    return False


def _settle_before_close() -> None:
    """`window.events.closing` subscriber: let an in-flight bridge call finish.

    Registered once per window (`create_window`, below) rather than
    per-close: `events.closing` fires from the native close-request
    handler itself, synchronously, on every platform this project ships
    (`Event(should_lock=True)`, confirmed live against a real window —
    design doc `20260912-claude-sonnet-5-shutdown-bridge-thread-settle-
    design.md`, `selby/restricted`) — so running `await_bridge_threads`
    here means the platform's own native window teardown does not begin
    until any in-flight bridge call has had a real, bounded chance to
    finish delivering first.

    Takes no arguments deliberately, even though `pywebview`'s own
    `Event.set()` will pass the window through to a subscriber whose own
    signature names a `window` parameter (`webview/event.py`'s own
    introspection): `await_bridge_threads` needs no window-specific
    information — it enumerates every live bridge thread process-wide —
    and an unused parameter here would be dead weight this project's own
    lint gate (`ARG001`) already flags production code for carrying.

    On macOS specifically, `window.destroy()` does not fire this event
    at all (confirmed live — traced to `NSWindow.close` bypassing the
    `windowShouldClose_` delegate method entirely) — `_wrap_destroy_to_
    settle_first` (`create_window`, below) makes every direct `.destroy()`
    call settle on its own instead, independent of whether a given
    platform's own `destroy()` happens to reach this subscriber.

    Args:
        None

    Returns:
        None
    """
    await_bridge_threads()


def _wrap_destroy_to_settle_first(
    window: webview.Window, gate: _CloseGate | None = None
) -> None:
    """Make `window.destroy()` itself settle in-flight bridge calls first.

    `events.closing` (registered on `window` just before this is called,
    `create_window`) already covers a platform-triggered close, but does
    not fire at all for a direct `window.destroy()` call on macOS
    (`_settle_before_close`'s own docstring). Design doc `20260912-
    claude-sonnet-5-shutdown-bridge-thread-settle-design.md` (`selby/
    restricted`) originally scoped that remaining gap to exactly one
    call site — `_build_menu`'s own "Quit fim" action — and wrapped that
    one closure by hand. That scoping was wrong, found only after the
    fix landed and the shutdown flake kept recurring anyway: `test/gui/`
    alone has upward of ninety direct `.destroy()` calls across some
    twenty test files, nearly all of them a raw `create_window(...)` in
    the file's own `_drive()`-style teardown, `window.destroy()` called
    directly with no settle step of its own — the identical unprotected
    shape "Quit fim" was, just multiplied ninety-fold instead of fixed
    once. Retrofitting `await_bridge_threads()` into each of those call
    sites individually would be exactly the "same fix repeated at every
    call site, drifting apart" risk this project already rejected once
    for `in_flight_bridge_threads`/`await_bridge_threads` themselves
    (that design doc's own decision 1).

    Rebinding the *instance's* own `destroy` attribute, not the class
    method, means every caller that already holds a reference to this
    exact `window` object — a test's own `finally: window.destroy()`,
    `_build_menu`'s own "Quit fim" action (now a bare `window.destroy`
    reference again, no closure of its own needed), or pywebview's own
    internal shutdown sweep over `webview.windows` — settles first with
    no change of its own, closing off the whole class of "forgot to
    settle before destroy" bugs structurally rather than requiring every
    call site, present or future, to remember it independently.

    A direct `destroy()` is also a decision to close, so it marks `gate`
    closing first: the page's late bridge calls are then declined and,
    on platforms where `destroy()` does reach `events.closing`, the close
    dialog is not asked. The dialog is for a close the user starts.

    Args:
        window: The window whose own `destroy` method to wrap in place.
        gate: The window's close gate (`create_window` passes its `Api`'s).

    Returns:
        None. `window.destroy` is reassigned as a side effect.
    """
    original_destroy = window.destroy

    def destroy_after_settling() -> None:
        if gate is not None:
            gate.closing = True
        await_bridge_threads()
        original_destroy()

    # Deliberate: pywebview's own stubs type `destroy` as a plain bound
    # method, not a mutable attribute, but `Window` itself has no
    # `__slots__` (confirmed live) and Python allows shadowing a bound
    # method with an instance attribute freely; this is exactly that,
    # not a real type error.
    window.destroy = destroy_after_settling  # type: ignore[method-assign]


def _set_macos_application_name(name: str) -> None:
    """Rename this process's own app identity for the macOS menu bar.

    Only macOS shows a per-process app name at all, as the bold,
    leftmost item of the menu bar — sourced from the running process's
    own bundle `CFBundleName`, never from anything `webview.create_
    window`'s own `title` controls (that only ever reaches the window's
    *title bar*, a separate piece of text — see `_WINDOW_TITLE`). A
    plain, unbundled `python3` process's bundle is Python's own
    framework bundle (`CFBundleName == "Python"`), which is exactly why
    an unmodified `fim`/`fim-gui` run shows "python" there instead of
    naming this application at all — nothing wrong with the window
    itself, just an unrelated, unbundled process's own borrowed
    identity leaking into a completely different piece of system UI.

    Mutating `NSBundle.mainBundle()`'s own live info dictionary before
    any window or menu is created is the documented workaround for
    exactly this case (an unbundled pyobjc app): `webview.platforms.
    cocoa` (imported the moment `webview.create_window` runs on macOS)
    already mutates two *other* keys on this same dictionary object at
    import time, for its own, unrelated reasons — confirming the same
    live-mutation technique already works reliably for it, not a
    speculative trick tried here for the first time.

    A no-op everywhere except macOS (`AppKit` is a macOS-only optional
    dependency `pywebview` pulls in only there — `pyproject.toml`'s own
    platform markers), and tolerant of it being unavailable for any
    other reason: a cosmetic menu-bar rename is never worth failing the
    whole application over. The platform check is a positive `if
    sys.platform == "darwin":` wrapping the whole body, not an early
    `if sys.platform != "darwin": return` — matching `fim.launcher`'s
    own `win32`-only branch (its own comment there for why): mypy
    treats a `sys.platform` comparison specially and does not flag
    statements *inside* a not-taken platform branch as unreachable,
    but flags everything *after* an early return that mypy can prove
    always fires under whichever platform it is itself running on
    (Linux in CI, unlike the macOS this was written and tested on) —
    the early-return form failed exactly that check in CI, on this
    file's every earlier revision.
    """
    if sys.platform == "darwin":
        try:
            from AppKit import NSBundle  # noqa: PLC0415 -- macOS-only
        except ImportError:
            return
        bundle = NSBundle.mainBundle()
        info = bundle.localizedInfoDictionary() or bundle.infoDictionary()
        if info is not None:
            info["CFBundleName"] = name


_HIDDEN_WINDOW_SIZE = (900, 700)
"""Size of the windows tests drive (`hidden=True`): fixed, so a layout
test is a function of its commit and not of the machine's display."""

_FALLBACK_WINDOW_SIZE = (1280, 720)
"""16:9, used when the display cannot be measured."""

_WINDOW_SCREEN_FRACTION = 0.9
"""How much of the display the initial window may take: a polite but tight
margin, leaving room for the menu bar, dock or taskbar and window chrome."""

_MAX_WINDOW_SIZE = (1920, 1080)
"""Beyond this the content only gets sparser, not larger."""

_MIN_WINDOW_SIZE = (960, 540)
"""Below this the two default graphs, the scrubber and the statistics table
no longer fit together; smaller displays are simply used in full."""


def initial_window_size(screen_width: int, screen_height: int) -> tuple[int, int]:
    """Choose the initial window size for a display: the largest 16:9 that fits.

    The Run card's default view is two graphs side by side plus the
    scrubber and the statistics table, which is wide rather than tall, so
    the window is 16:9 and as large as the display politely allows
    (`_WINDOW_SCREEN_FRACTION` of it, so the window never touches the
    edges), between `_MIN_WINDOW_SIZE` and `_MAX_WINDOW_SIZE`.

    Args:
        screen_width: Display width in pixels.
        screen_height: Display height in pixels.

    Returns:
        `(width, height)` in pixels, with `width / height` 16:9.
    """
    max_width = min(screen_width * _WINDOW_SCREEN_FRACTION, _MAX_WINDOW_SIZE[0])
    max_height = min(screen_height * _WINDOW_SCREEN_FRACTION, _MAX_WINDOW_SIZE[1])
    height = min(max_height, max_width * 9 / 16)
    width = height * 16 / 9
    if (
        width < _MIN_WINDOW_SIZE[0]
        and screen_width * _WINDOW_SCREEN_FRACTION >= (_MIN_WINDOW_SIZE[0])
    ):
        width, height = _MIN_WINDOW_SIZE
    return int(width), int(height)


def _window_size(hidden: bool) -> tuple[int, int]:
    """The size to create the window at: fixed when hidden, else fit to the display."""
    if hidden:
        return _HIDDEN_WINDOW_SIZE
    try:
        screens = webview.screens
        primary = screens[0]
        return initial_window_size(int(primary.width), int(primary.height))
    except Exception:
        logger.warning("could not measure the display; using the fallback window size")
        return _FALLBACK_WINDOW_SIZE


def create_window(*, api: Api | None = None, hidden: bool = False) -> webview.Window:
    """Build, but do not show, fim's one pywebview window over `webui/index.html`.

    Separate from `main` specifically so tests can drive the window
    themselves via `webview.start(callback)` without ever calling the
    real, blocking `main` — construct real widgets, drive them
    synchronously, never call the real blocking entry point without a
    controlled exit: the same testing discipline this package has
    always followed (`doc/fim-gui-test-plan.md`), now against
    pywebview's own API instead of Tk's.

    Args:
        api: The `Api` instance to serve as `js_api`. Defaults to a
            plain `Api()` (production shape, unchanged); a test passes
            its own `Api(on_run_started=..., on_message=...)` to
            observe a run event-driven rather than by polling
            `window.evaluate_js` for a DOM signal (`test/gui/
            test_running_screen.py`'s own module docstring).
        hidden: Forwarded to `webview.create_window`'s own `hidden`
            parameter. `False` (the default) is production's own real
            shape — a real user expects to see the window they just
            opened. Every `gui`-marked test passes `True`: the DOM
            renders and `evaluate_js` behaves identically either way
            (confirmed directly against a real window before this
            parameter was added), so a headless CI runner and a local
            `git push` both drive the exact same window a visible one
            would be, without a real macOS/Windows window ever
            flashing on screen — the literal complaint that motivated
            this parameter, not merely a CI convenience.

    Raises:
        RuntimeError: If pywebview itself reports the window as never
            created — `webview.create_window`'s own documented (if,
            absent any `window.events.initialized` hook of our own,
            never actually observed) `None` return, for "window
            initialization is cancelled." Surfaced loudly rather than
            silently narrowed away, since nothing downstream of this
            function is prepared to run without a real window.
    """
    # pywebview's local-file HTTP adapter creates a `ThreadingMixIn`
    # request handler per WebKit connection. Its default non-daemon
    # handlers can outlive a closed Cocoa window and block Python's
    # interpreter shutdown in `wait_for_thread_shutdown`.
    ThreadingMixIn.daemon_threads = True
    _set_macos_application_name(_MACOS_APPLICATION_NAME)
    _configure_macos_native_about_panel()
    window_width, window_height = _window_size(hidden)
    served_api = api if api is not None else Api()
    # One gate per window: an `Api` reused for a second window (a test) must
    # not carry the first window's "closing" state across.
    served_api._close_gate = _CloseGate()
    created = webview.create_window(
        _WINDOW_TITLE,
        url=str(_webui_directory() / "index.html"),
        js_api=served_api,
        width=window_width,
        height=window_height,
        hidden=hidden,
        # `pywebview`'s own default is `False` -- reported live: almost
        # no text anywhere in the app could be selected or copied (a run
        # id, say), the exact opposite of this project's own "only an
        # editable field supports cut/paste" intent. Selection this
        # broad has one narrow cost: dragging over a button or slider
        # can now also start a text selection the way it would on any
        # ordinary web page, which the handful of elements that already
        # set `user-select: none` (`.graph-menu > summary`, sortable
        # table headers) exist to prevent where it would actually be
        # annoying -- the exception `app.css`'s own `.fim-copyable-text`
        # comment already documents, just inverted: selectable is now
        # the default, and specific elements opt out, not the reverse.
        text_select=True,
    )
    if created is None:
        raise RuntimeError("pywebview did not create a window")

    # Asks before a close the user started loses edits or running work
    # (`Api.on_window_closing`). Registered first: it also marks the window
    # closing, which makes the settle below the last word on bridge calls.
    # Returning `False` vetoes the close (`webview.event.Event.set`).
    def confirm_close() -> bool:
        return served_api.on_window_closing(created)

    created.events.closing += confirm_close
    # Settles an in-flight bridge call before the platform's own native
    # close proceeds — real, synchronous, and cross-platform (`_settle_
    # before_close`'s own docstring), but not, on its own, a close from
    # every reachable path: `window.destroy()` does not fire this event
    # at all on macOS (confirmed live, same docstring), so a direct
    # `.destroy()` call anywhere still bypasses it.
    created.events.closing += _settle_before_close
    # `_wrap_destroy_to_settle_first`'s own docstring has the full
    # reasoning: this closes that remaining gap structurally, for every
    # direct `.destroy()` caller (there turned out to be many more of
    # them than the one "Quit fim" menu action design doc `20260912-
    # claude-sonnet-5-shutdown-bridge-thread-settle-design.md` originally
    # scoped this to), rather than requiring each one to remember its own
    # settle call.
    _wrap_destroy_to_settle_first(created, served_api._close_gate)
    logger.debug("window created (hidden=%s)", hidden)
    return created


def _build_menu(
    window: webview.Window, quit_action: Callable[[], None] | None = None
) -> list[Menu]:
    """Build the native File/Run/Help menu bar.

    (Botanist GUI design doc `20260907-claude-sonnet-5-botanist-gui-
    redesign.md` §3.3, "What deliberately stops being a menu item.")

    Edit and Window are deliberately left out: every text field already
    gets native Cut/Copy/Paste from the WebView engine itself, and a
    Window menu has no app-specific value for a single-window tool.
    Configure and View — a six-section menu plus a fourth-menu "System
    digits" submenu, in this project's own pre-redesign shape — are
    gone entirely, not merely renamed: every field either menu used to
    reach (including the three former quick-toggle leaves, "Deme
    weighting"/"Mutation model"/"Convergence statistic") now lives
    directly on the always-visible Configure screen the rail reaches
    (`webui/index.html`'s own two-panel `screen-configure`), reachable
    the same way regardless of how quick a toggle it happens to be —
    design principle 1's own "one model, one view," applied to the
    whole menu bar, not only the four headline parameters. Significant
    digits is the one setting that was never a `SimulationParams` field
    at all (`Api.set_significant_digits`'s own docstring); it now lives
    on that same screen as an ordinary, non-form field
    (`config-modals.js`'s own `wireSignificantDigitsField`).

    Every item except Quit is a thin closure calling a page action or
    workspace operation through `window.evaluate_js` — the identical
    "no-op stub, overridden by whichever screen owns the real behavior"
    convention `app.js` already established for
    `onRunProgress`/`onBatchDone`/etc., extended to a `fim.menu`
    namespace and the document workspace. No new Python business logic
    exists anywhere in this menu: every item reuses an `Api` method or
    JS-side screen/workspace state — a second entry point into logic
    that already exists, not new logic. Quit alone needs no JS round
    trip — `window.destroy()` is a window-level call, not app state —
    and needs no settle wrapper of its own any more either:
    `create_window`'s own `_wrap_destroy_to_settle_first` already rebinds
    this exact `window`'s own `destroy` attribute to settle first, so the
    bare method reference below already does. `quit_action` replaces it
    when the caller owns a close that asks first (`Api.request_close`).
    """

    def dispatch(script: str) -> Callable[[], None]:
        def call_into_page() -> None:
            # `setTimeout(..., 0)`, not a bare `script` expression: calling
            # an `async` `fim.menu.*` function (`newConfiguration`,
            # `checkForUpdates`, `about` — every one that itself `await`s a
            # real `window.pywebview.api.*` bridge call) directly as the
            # `evaluate_js` expression deadlocks — confirmed live, not
            # theoretical: `conftest.py`'s own `drive_and_read` docstring
            # already documents the exact same pywebview behavior for the
            # test harness's own `ready` polling ("whatever `evaluate_js`
            # does internally... appears to block the page's own JS event
            # loop for the duration of that one call," starving any
            # microtask the awaited call needs to ever resolve). Wrapping
            # every dispatch in `setTimeout` — not only the `async` ones,
            # so this dispatcher never has to know or track which
            # `fim.menu.*` methods happen to be `async` today — makes the
            # outer `evaluate_js` expression itself a plain, synchronous
            # `setTimeout` call (returns a timer id immediately), with the
            # real work deferred to the page's own next event-loop tick,
            # fully decoupled from this call's own return.
            window.evaluate_js(f"setTimeout(() => {{ {script} }}, 0);")

        return call_into_page

    file_menu = Menu(
        "File",
        [
            MenuAction("New configuration", dispatch("fim.menu.newConfiguration()")),
            MenuAction("Close tab", dispatch("fim.workspace.requestCloseSelected()")),
            MenuAction("Next tab", dispatch("fim.workspace.selectRelative(1)")),
            MenuAction("Previous tab", dispatch("fim.workspace.selectRelative(-1)")),
            MenuAction("Close other tabs", dispatch("fim.closeOtherDocuments()")),
            MenuAction("Close all results", dispatch("fim.closeAllResultDocuments()")),
            MenuSeparator(),
            MenuAction("Open configuration…", dispatch("fim.menu.openConfiguration()")),
            MenuAction("Save configuration…", dispatch("fim.menu.saveConfiguration()")),
            MenuAction("Load example…", dispatch("fim.menu.loadExample()")),
            MenuSeparator(),
            MenuAction("Open run…", dispatch("fim.menu.openRun()")),
            MenuAction(
                "Reveal output folder", dispatch("fim.menu.revealOutputFolder()")
            ),
            MenuSeparator(),
            MenuAction("Quit fim", quit_action or window.destroy),
        ],
    )
    # No "Animate" item (`doc/fim-gui-design.md` §5.1): the
    # time slider is simply part of `completed`'s own view now, not a
    # second trigger reachable from a menu.
    run_menu = Menu(
        "Run",
        [
            MenuAction("Run simulation", dispatch("fim.menu.runSimulation()")),
            MenuAction("Cancel run", dispatch("fim.menu.cancelRun()")),
        ],
    )
    help_menu = Menu(
        "Help",
        [
            MenuAction("Desktop help", dispatch("fim.menu.help()")),
            MenuAction(
                "Configuration reference", dispatch("fim.menu.help('configuration')")
            ),
            MenuAction("Statistics reference", dispatch("fim.menu.help('statistics')")),
            MenuAction("Command-line reference", dispatch("fim.menu.help('usage')")),
            MenuSeparator(),
            MenuAction(
                "Documentation on GitHub",
                dispatch(f"fim.menu.openExternal({json.dumps(_DOCUMENTATION_URL)})"),
            ),
            MenuSeparator(),
            MenuAction("Diagnostics…", dispatch("fim.menu.diagnostics()")),
            MenuAction("Create support bundle…", dispatch("fim.menu.supportBundle()")),
            MenuAction("Open log folder", dispatch("fim.menu.openLogFolder()")),
            MenuAction("Copy version info", dispatch("fim.menu.copyVersionInfo()")),
            MenuSeparator(),
            MenuAction("Check for updates", dispatch("fim.menu.checkForUpdates()")),
            MenuAction("About fim", dispatch("fim.menu.about()")),
        ],
    )
    return [file_menu, run_menu, help_menu]


def shutdown_timeout() -> float:
    """Return how long ordinary GUI shutdown is allowed to take.

    Reads `FIM_GUI_SHUTDOWN_TIMEOUT` (seconds) and falls back to
    `_SHUTDOWN_DEADMAN_SECONDS`. A malformed value falls back rather than
    raising: this is a safety net, and refusing to start -- or crashing
    on exit -- because its own timeout was mistyped would be a worse
    outcome than the hang it guards against.

    Args:
        None

    Returns:
        The timeout in seconds. Zero or negative disables the deadman.
    """
    raw = os.environ.get("FIM_GUI_SHUTDOWN_TIMEOUT")
    if raw is None:
        return _SHUTDOWN_DEADMAN_SECONDS
    try:
        return float(raw)
    except ValueError:
        logger.warning(
            "ignoring malformed FIM_GUI_SHUTDOWN_TIMEOUT=%r; using %gs",
            raw,
            _SHUTDOWN_DEADMAN_SECONDS,
        )
        return _SHUTDOWN_DEADMAN_SECONDS


def _shutdown_dump_streams() -> list[TextIO]:
    """Collect every destination the shutdown thread dump should reach.

    Always includes `sys.stderr` (useful when `fim` was launched from a
    terminal) and additionally every open `fim` log file stream, which is
    the only destination that survives a windowed launch with no console
    attached.

    Resolving the log streams is itself wrapped: this runs on a path where
    ordinary shutdown has already failed, so a failure to enumerate
    handlers must degrade to "stderr only" rather than propagate.

    Args:
        None

    Returns:
        Destinations in write order, stderr first, never empty.
    """
    streams: list[TextIO] = [sys.stderr]
    try:
        streams.extend(logging_setup.log_file_streams())
    except Exception:
        # Deliberately broad: this runs on a path where ordinary shutdown
        # has already failed, so failing to enumerate handlers must
        # degrade to "stderr only" rather than propagate.
        logger.debug("could not resolve log file streams for shutdown dump")
    return streams


def _start_shutdown_deadman(timeout_seconds: float) -> None:
    """Guarantee the process actually exits after the window closes.

    A closed window that leaves the process alive is, from the user's
    point of view, indistinguishable from a crash with none of a crash's
    honesty: the app is gone from the screen, nothing can be clicked, and
    yet `fim` is still running -- holding its port, its lock, and its
    place in the dock or task manager. Reopening it may silently do
    nothing, and the only cure is Force Quit or Task Manager, which no
    part of this application's own documentation should ever have to
    ask a user to do.

    That failure is not hypothetical here. `create_window` already
    carries one fix for this exact class (pywebview's own HTTP handler
    threads, forced to `daemon_threads` so they cannot outlive a closed
    window), and this suite's own history (`test/gui/conftest.py`) has
    several more, each an in-flight bridge call or leftover thread
    wedging `Py_FinalizeEx -> wait_for_thread_shutdown` indefinitely.
    Every one of those was found and fixed, but each was found *after*
    reaching a real build; the mechanism that produces them -- one
    non-daemon thread outliving the GUI -- is a property of the
    libraries involved, not of any one bug, so the next one is a matter
    of when.

    A GUI has nothing legitimate to do after its window closes: no
    unsaved state (a run's own output is written as it goes, by the
    worker that owns it), no network flush, no user waiting on a result.
    Shutdown is expected to be effectively instantaneous, which is
    exactly what makes a deadman timer safe here -- the timeout is orders
    of magnitude longer than any honest shutdown, so it can only ever
    fire on a genuine hang. `os._exit` is deliberate and is the whole
    point: it terminates immediately without running finalization, which
    is precisely the step that is stuck.

    The daemon timer thread cannot itself delay shutdown, so on every
    healthy exit this function is invisible: the process is gone long
    before the timer would fire, and nothing is printed.

    Args:
        timeout_seconds: How long to allow for ordinary shutdown before
            forcing exit. Values at or below zero disable the deadman
            entirely, which `FIM_GUI_SHUTDOWN_TIMEOUT=0` exposes as a
            documented escape hatch for anyone who needs to debug a hang
            rather than have it terminated out from under them.

    Returns:
        None
    """
    if timeout_seconds <= 0:
        logger.debug("shutdown deadman disabled")
        return

    def force_exit() -> None:
        # Reached only when ordinary shutdown has already failed, so
        # this reports rather than exiting mutely -- a user who runs
        # `fim` from a terminal, and any log file, gets a real
        # explanation instead of an unexplained hard exit.
        message = (
            f"fim: shutdown did not complete within {timeout_seconds:g}s; forcing exit"
        )
        logger.error("shutdown deadman fired after %gs; forcing exit", timeout_seconds)
        print(message, file=sys.stderr, flush=True)
        # Dump every thread's stack first: this is the one moment the
        # offending thread can still be identified, and without it a
        # forced exit would trade a diagnosable hang for a silent one.
        #
        # The dump goes to the log file as well as stderr, and the log
        # file is what actually matters here. A GUI launched from Finder,
        # a dock icon, or a Start-menu shortcut has no terminal attached,
        # so its stderr is discarded -- and that is exactly the user least
        # able to reproduce this under a terminal on request. Writing only
        # to stderr would reliably lose the traceback for everyone except
        # the developers who need it least.
        #
        # `faulthandler` writes to a file object rather than through
        # `logging`, so the handler's own stream is borrowed directly. A
        # marker line is logged first so the raw dump that follows it in
        # the file is attributable rather than looking like corruption.
        for stream in _shutdown_dump_streams():
            try:
                faulthandler.dump_traceback(file=stream)
                stream.flush()
            except Exception:
                # Deliberately swallowed, and deliberately broad: this
                # runs while the interpreter is already wedged, and a
                # best-effort diagnostic that raised here would leave the
                # process in the very hang the next line exists to end.
                # Losing one dump destination is always better.
                continue
        # `os._exit`, not `sys.exit`: `sys.exit` raises an exception that
        # unwinds into the very interpreter finalization that is stuck,
        # so it would join the hang rather than end it.
        os._exit(_SHUTDOWN_DEADMAN_EXIT_CODE)

    def wait_then_force_exit() -> None:
        time.sleep(timeout_seconds)
        force_exit()

    # `daemon=True` is essential: a non-daemon timer would itself become
    # a thread blocking shutdown -- the exact bug this guards against.
    timer = threading.Thread(
        target=wait_then_force_exit,
        name="fim-shutdown-deadman",
        daemon=True,
    )
    timer.start()
    logger.debug("shutdown deadman armed (%gs)", timeout_seconds)


# `SIGKILL` is deliberately absent: it cannot be caught, so there is
# nothing to install a handler for. `SIGHUP` is absent on Windows
# (`getattr` rather than a bare `signal.SIGHUP` reference keeps this
# constant buildable there); `SIGTERM`/`SIGINT` exist everywhere this
# project ships (`doc/packaging.md`'s own macOS/Linux/Windows targets).
_SHUTDOWN_SIGNALS: Final[tuple[signal.Signals, ...]] = tuple(
    sig
    for sig in (
        getattr(signal, "SIGTERM", None),
        getattr(signal, "SIGINT", None),
        getattr(signal, "SIGHUP", None),
    )
    if sig is not None
)


def _install_shutdown_signal_handlers(api: Api, timeout_seconds: float) -> None:
    """Give SIGTERM/SIGINT/SIGHUP a real chance at a clean shutdown.

    Unhandled — the state of this application before this function
    existed — each of `_SHUTDOWN_SIGNALS` terminates the process
    immediately, running no Python code at all, not even a `finally`
    block. That is a materially worse outcome here than an ordinary
    window close: any live batch run's `ProcessPoolExecutor` worker
    processes (`fim.engine.lineal.run_batch_parallel`) are simply abandoned,
    orphaned to `launchd`/`init`, with nothing left to ever collect or
    stop them — and since `fim.convergence.defaults.
    MINIMUM_MAX_GENERATIONS` now lets a single replicate legitimately
    run for hours, "a batch is still in flight when the signal arrives"
    is a realistic scenario, not an edge case
    (`20260928-claude-sonnet-5-shutdown-signal-handling-design.md`,
    `selby/restricted`).

    The installed handler asks every active job to stop through the same
    per-job controls as window close, then arms the existing shutdown deadman
    (`_start_shutdown_deadman`) so the process still exits in bounded
    time even if cooperative cancellation does not finish, and finally
    asks the active window to close so `webview.start()` returns and
    ordinary shutdown proceeds from there. Calling `_start_shutdown_
    deadman` again from `main`'s own post-`webview.start()` line after
    this handler already armed one is harmless: both are daemon timers
    racing toward the same `os._exit`, and only the one that fires
    first ever runs.

    This is best effort, not a guarantee: CPython only runs a signal
    handler once control returns to the interpreter's own bytecode
    loop, so a signal arriving while the main thread is deep inside
    pywebview's native event loop is not delivered instantly. Every
    other shutdown path this application has (an ordinary window close,
    the deadman itself) already shares that same native-loop
    dependency, so this is no worse than the existing mechanism, and
    considerably better than the total silence these three signals got
    before it.

    Args:
        api: The single production `Api` instance (`create_window`'s
            own "one window" invariant — see `_active_window`) whose
            `_cancel_event` a live run or batch actually checks.
        timeout_seconds: Forwarded to `_start_shutdown_deadman` exactly
            as `main`'s own later call already does, so a
            signal-triggered shutdown is bounded by the same,
            already-documented and already-overridable
            (`FIM_GUI_SHUTDOWN_TIMEOUT`) margin as an ordinary close.

    Returns:
        None
    """

    def handle(signum: int, _frame: FrameType | None) -> None:
        signal_name = signal.Signals(signum).name
        logger.warning("received %s; requesting shutdown", signal_name)
        print(f"fim: received {signal_name}; shutting down", file=sys.stderr)
        api._request_stop_active_work()
        _start_shutdown_deadman(timeout_seconds)
        window = _active_window()
        if window is not None:
            window.destroy()

    for sig in _SHUTDOWN_SIGNALS:
        signal.signal(sig, handle)
    logger.debug(
        "shutdown signal handlers installed: %s",
        ", ".join(sig.name for sig in _SHUTDOWN_SIGNALS),
    )


def _gui_argument_parser() -> argparse.ArgumentParser:
    """Build `fim-gui`'s own tiny flag set.

    `20260918-claude-sonnet-5-configurable-storage-root-design.md`
    (`selby/restricted`) §4 — the identical `--root`/`--results-
    directory`/`-R`/`--log-directory`/`--preferences-file`/`--logging-
    config` flags `fim.cli._parser()` declares at its own top level,
    for the one GUI entry point that never goes through `fim.cli` at
    all (`fim-gui`, a separate `[project.scripts]` console script).
    `fim --graphical` deliberately does *not* carry these through
    (`fim.launcher.launch_gui`'s own comment on that decision) — the
    matching `FIM_*` environment variables already cover that launch
    path uniformly, with no flag needed.
    """
    parser = argparse.ArgumentParser(prog="fim-gui")
    parser.add_argument("--root", metavar="PATH")
    parser.add_argument("-R", "--results-directory", metavar="PATH")
    parser.add_argument("--log-directory", metavar="PATH")
    parser.add_argument("--preferences-file", metavar="PATH")
    parser.add_argument("--logging-config", metavar="PATH")
    parser.add_argument(
        "--safe-mode",
        action="store_true",
        help="start with default settings, without saving changes to them",
    )
    # Optional: a configuration file to open in Configure at startup.
    # `fim.launcher` passes it for a file dropped onto the executable or
    # opened with it (**Open with**).
    parser.add_argument("configuration", nargs="?", metavar="CONFIG")
    return parser


def _enter_safe_mode() -> Path:
    """Point this launch at a temporary preferences file holding defaults.

    Every setting is the default, the saved results location is never
    applied (`_apply_saved_results_location_override` reads this file,
    which names none), and nothing this launch saves reaches the real
    preferences file. The Welcome panel is marked dismissed, so safe
    mode opens straight onto the usual first screen. The folder is
    removed when the process exits.

    Args:
        None

    Returns:
        The temporary preferences file.
    """
    folder = Path(tempfile.mkdtemp(prefix="fim-safe-mode-"))
    atexit.register(shutil.rmtree, folder, ignore_errors=True)
    path = folder / "preferences.json"
    save_preferences(path, GuiPreferences(welcome_dismissed=True))
    set_preferences_file_override(path)
    return path


def _safe_mode_reason(arguments: argparse.Namespace) -> str | None:
    """Say why this launch is in safe mode, or `None` when it is not.

    Args:
        arguments: `_gui_argument_parser`'s result.

    Returns:
        `--safe-mode`, `FIM_SAFE_MODE=1`, or `Shift held at start`; or
        `None`.
    """
    reason: str | None = None
    if arguments.safe_mode:
        reason = "--safe-mode"
    elif os.environ.get(SAFE_MODE_ENVIRONMENT_VARIABLE) == "1":
        reason = f"{SAFE_MODE_ENVIRONMENT_VARIABLE}=1"
    elif _shift_key_held():
        reason = "Shift held at start"
    return reason


def _logging_source_from_environment() -> str | None:
    """Name the first logging environment variable set, or `None`.

    Args:
        None

    Returns:
        For example `FIM_LOG_LEVEL`.
    """
    return next(
        (name for name in _LOGGING_ENVIRONMENT_VARIABLES if os.environ.get(name)),
        None,
    )


def _shift_key_held() -> bool:
    """Say whether Shift is held down right now (Windows and macOS only).

    Lets a botanist reach safe mode from a double-click: hold Shift
    while fim starts. Linux has no portable way to ask before a window
    exists, so it always answers `False` there. Never raises: a failed
    check only means no safe mode.

    Args:
        None

    Returns:
        `True` when Shift is down.
    """
    held = False
    try:
        if sys.platform == "win32":
            import ctypes  # noqa: PLC0415 -- Windows-only

            state = ctypes.windll.user32.GetAsyncKeyState(_WINDOWS_SHIFT_KEY)
            held = bool(state & _WINDOWS_KEY_DOWN)
        elif sys.platform == "darwin":
            from AppKit import NSEvent  # noqa: PLC0415

            held = bool(NSEvent.modifierFlags() & _MACOS_SHIFT_MODIFIER)
    except Exception as error:
        # Deliberately broad: a missing library or an unusual desktop
        # must never stop the app from starting.
        logger.debug("could not read the Shift key: %s", error)
    return held


def _apply_log_level(log_level: str | None) -> None:
    """Reconfigure logging for Settings' "Diagnostic logging" choice.

    `"debug"` sends DEBUG lines to `fim.log`, keeping the console at
    the usual level; `None` returns both to the usual level.

    Args:
        log_level: `"debug"` or `None`.
    """
    if log_level == "debug":
        logging_setup.configure("debug", {"stream_level": _DEFAULT_LOG_LEVEL})
    else:
        logging_setup.configure(_DEFAULT_LOG_LEVEL)


def _apply_saved_log_level() -> None:
    """Apply a saved "Detailed" diagnostic logging choice, at launch.

    Called by `main` only when nothing else governs logging. Reads the
    preferences file this launch uses, so safe mode's defaults leave
    logging at the usual level.
    """
    preferences, _ = load_preferences(preferences_file_path())
    if preferences.log_level is not None:
        _apply_log_level(preferences.log_level)
        logger.info("detailed diagnostic logging, from Settings")


def _apply_saved_results_location_override() -> None:
    """Apply a GUI Settings-saved results location, once, before the window opens.

    Option D1 (`20260918-claude-sonnet-5-configurable-storage-root-
    design.md`, `selby/restricted`, §5/§6): a location saved from
    Settings takes effect starting with the *next* launch — this
    function *is* that moment, called once here, never again
    mid-session (`Api.set_results_location` itself never calls `paths.
    set_results_directory_override` directly, precisely so a change
    saved while already running never silently reshapes what Home is
    already showing).

    A no-op whenever anything more specific already governs `results_
    directory()` for this process — an explicit `--root`/`--results-
    directory` flag, or `FIM_HOME`/`FIM_RESULTS_DIRECTORY` — matching
    `Api.get_results_location`'s own "read-only when overridden" logic
    (§7) exactly: the Settings value would have no effect either way,
    so this never overwrites a more deliberate, more specific choice
    with an older, more general one.
    """
    if (
        paths.results_directory_override() is not None
        or os.environ.get("FIM_RESULTS_DIRECTORY")
        or paths.root_override() is not None
        or os.environ.get("FIM_HOME")
    ):
        return
    preferences, _ = load_preferences(preferences_file_path())
    if preferences.results_location_override:
        paths.set_results_directory_override(
            Path(preferences.results_location_override)
        )


def main(argv: Sequence[str] | None = None) -> int:
    """Launch the GUI and block until the window closes.

    Configures logging from `--logging-config`/`FIM_LOGGING_CONFIG`, or
    else `FIM_LOG_LEVEL`/`FIM_LOG_OPTIONS` (`doc/fim-logging-design.md`
    §5; `20260918-claude-sonnet-5-configurable-storage-root-design.md`,
    `selby/restricted`, §9) again here, independently of `fim.launcher.
    main`'s own call — reached only via `fim.launcher`'s GUI branches in
    practice, where the environment was already validated once (and
    `launch_gui`'s own `gui_main([])` call means `arguments.logging_
    config` is always `None` at that point, so it is `FIM_LOGGING_
    CONFIG` alone, not the flag, that keeps that first, already-correct
    configuration from being silently thrown away and replaced by a
    second, `FIM_LOG_LEVEL`-only one here -- a real gap, caught directly
    against this exact call path, that existed until this env-var check
    was added), but this keeps the function independently correct for
    any future caller that reaches it another way too, including a
    direct `fim-gui` invocation, which never goes through `fim.launcher`
    at all.

    Args:
        argv: Arguments excluding the program name (`_gui_argument_
            parser`'s own tiny flag set), or `None` for `sys.argv`.
            `fim.launcher.launch_gui` always passes `[]` explicitly —
            see that call site's own comment for why `None`'s default
            behavior (reading the *real* `sys.argv`, still holding
            `--graphical` at that point) would be wrong there.

    Returns:
        0 on an ordinary close — `webview.start()` returning means the
        user closed the window, not an error condition to report
        differently — or 2 if `--logging-config`/`FIM_LOGGING_CONFIG`/
        `FIM_LOG_LEVEL`/`FIM_LOG_OPTIONS` is malformed. A hung shutdown
        never returns from here at all: the deadman terminates the
        process with `_SHUTDOWN_DEADMAN_EXIT_CODE` instead (see
        `_start_shutdown_deadman`).
    """
    # Idempotent; already done when reached through `fim.launcher`, but
    # a direct `fim-gui` launch reaches this function first.
    crash_reports.install()
    arguments = _gui_argument_parser().parse_args(argv)
    if arguments.root is not None:
        paths.set_root_override(Path(arguments.root))
    if arguments.results_directory is not None:
        paths.set_results_directory_override(Path(arguments.results_directory))
    if arguments.log_directory is not None:
        paths.set_log_directory_override(Path(arguments.log_directory))
    if arguments.preferences_file is not None:
        set_preferences_file_override(Path(arguments.preferences_file))
    try:
        logging_config = arguments.logging_config or os.environ.get(
            "FIM_LOGGING_CONFIG"
        )
        if logging_config:
            logging_setup.apply_logging_config_file(Path(logging_config))
        else:
            logging_setup.configure(
                os.environ.get("FIM_LOG_LEVEL", _DEFAULT_LOG_LEVEL),
                logging_setup.parse_log_options(os.environ.get("FIM_LOG_OPTIONS")),
            )
    except (ValueError, OSError, yaml.YAMLError) as error:
        print(f"fim: error: {error}", file=sys.stderr)
        return 2
    logging_governed_by = (
        "--logging-config"
        if arguments.logging_config
        else _logging_source_from_environment()
    )
    # Before the saved results location is read: safe mode replaces the
    # preferences file that location comes from.
    safe_mode_reason = _safe_mode_reason(arguments)
    if safe_mode_reason is not None:
        logger.info(
            "safe mode (%s): default settings in %s",
            safe_mode_reason,
            _enter_safe_mode(),
        )
    _apply_saved_results_location_override()
    if logging_governed_by is None:
        _apply_saved_log_level()
    # INFO startup milestones (the file handler always records INFO):
    # in a short log from a launch that never showed a window, the last
    # of these names the step that failed.
    logger.info("starting fim %s", _version_display())
    logger.info(
        "results directory %s; preferences %s",
        paths.results_directory(),
        preferences_file_path(),
    )
    # Backgrounded, not awaited: seeding every bundled example (one
    # bundle-vs-already-seeded byte comparison per file, dozens of
    # replicates deep for a batch example) previously ran synchronously
    # here, blocking the window from appearing at all until it finished
    # -- live-measured as the dominant share of "detached" to "a window
    # is actually on screen." Nothing before the window closes depends
    # on this having finished: Home's own `refreshRecentRuns` calls
    # `Api.ensure_examples` as its own fallback the moment it finds the
    # Examples Experiment missing, and `open_saved_example` re-seeds on
    # demand if a specific example is opened before this thread gets to
    # it (that function's own docstring). The results location is
    # already final (just above), so nothing here races a later
    # override.
    threading.Thread(
        target=_seed_bundled_examples, name="fim-seed-examples", daemon=True
    ).start()
    api = Api(
        safe_mode=safe_mode_reason is not None,
        logging_governed_by=logging_governed_by,
    )
    if arguments.configuration is not None:
        api.queue_startup_configuration(Path(arguments.configuration))
    window = create_window(api=api)
    logger.info("window created")
    # Before `webview.start()`, not after: a signal delivered while the
    # native event loop is still starting up must reach a real handler,
    # not the OS's own default (immediate, code-free termination) —
    # `_install_shutdown_signal_handlers`'s own docstring has the full
    # rationale.
    _install_shutdown_signal_handlers(api, shutdown_timeout())
    logger.info("starting the window event loop")
    webview.start(menu=_build_menu(window, api.request_close))
    logger.info("window closed")
    # Armed only now, after the window has closed: the timer's budget
    # covers shutdown alone, never the arbitrarily long time a user may
    # legitimately leave the application open.
    _start_shutdown_deadman(shutdown_timeout())
    # Whatever is still running is asked to stop: a saved run checkpoints
    # and pauses, so it resumes later instead of being found interrupted;
    # a run, batch, or sweep is cancelled. Their workers are not daemons;
    # should one miss this bound, the deadman still exits. The close
    # dialog has usually asked already, so this is the backstop for every
    # close that skipped it.
    api.stop_active_work(_STOP_ON_CLOSE_SECONDS, wait_for_saved_run=False)
    return 0


def _example_form_values(example: presets.Example) -> dict[str, Any]:
    """Return one bundled example's configuration as form values.

    The one path every built-in example takes into the form
    (`Api.load_example`, `Api.get_preset_form_values`, and the
    `loadable` probe in `Api.list_examples`/`Api.list_presets`). Labels
    and internal `_` keys are removed first (`presets.split_
    configuration`), so a configuration carrying `_read_only: true`
    loads as an ordinary, editable one. Never touches Settings: the
    probes call this once per example on every listing.

    Args:
        example: A catalog example.

    Returns:
        `{"ok": True, "values": {...}}`, or `{"ok": False, "message":
        ...}` when the example has no configuration, or its
        configuration does not validate or has no form representation
        (a per-locus `mu` list, for instance).
    """
    if example.yaml_text is None:
        return {
            "ok": False,
            "message": (
                "this example has no configuration file; its README "
                "explains how to reproduce it"
            ),
        }
    return _configuration_form_values(example.yaml_text)


def _configuration_form_values(yaml_text: str) -> dict[str, Any]:
    """Return a configuration's model keys as form values.

    Shared by a bundled example (`_example_form_values`) and a saved
    run's own `config.yaml` (`Api.load_run_configuration`): labels and
    internal `_` keys are removed first (`presets.split_configuration`).

    Args:
        yaml_text: The configuration text.

    Returns:
        `{"ok": True, "values": {...}}`, or `{"ok": False, "message":
        ...}` when it does not parse, does not validate, or has no form
        representation.
    """
    try:
        payload = yaml.safe_load(yaml_text)
        if not isinstance(payload, Mapping):
            return {"ok": False, "message": "the configuration is not a mapping"}
        model, _labels = presets.split_configuration(payload)
        values = params_to_form_values(SimulationParams.from_mapping(model))
    except (ValueError, yaml.YAMLError) as error:
        return {"ok": False, "message": str(error)}
    return {"ok": True, "values": values}


def _configuration_labels(yaml_text: str) -> dict[str, str]:
    """Return a configuration's `name` and `description` labels that are text.

    Anything unparsable or non-text yields no label; the caller falls
    back to the run's `metadata.json`.
    """
    try:
        payload = yaml.safe_load(yaml_text)
    except yaml.YAMLError:
        return {}
    if not isinstance(payload, Mapping):
        return {}
    _model, labels = presets.split_configuration(payload)
    return {
        key: value.strip()
        for key, value in labels.items()
        if key in {"name", "description"} and isinstance(value, str) and value.strip()
    }


def _report_only_run_payload(directory: Path, digits: int) -> dict[str, Any]:
    """Build `Api.open_run`'s result from a run's saved files, without a trajectory.

    Read-only examples design §4.3: a seeded example ships its
    `manifest.json` and `report.json` but not `trajectory.tlog`, so it
    cannot be re-analyzed. The statistics panel and the messages come
    from the saved report; everything that needs the trajectory (the
    scatter, the curves, the scrubber, the deme-pair rows) is absent,
    and `reportOnly` tells the page to say so and offer "Run it".

    Args:
        directory: The run's own directory.
        digits: Significant digits for every formatted value.

    Returns:
        `open_run`'s success shape with `reportOnly: True`,
        `readOnly`, no `panels`, and no `trajectoryPath`; or
        `{"ok": False, "message": ...}` when the manifest or the report
        cannot be read.
    """
    try:
        manifest = read_manifest(directory / "manifest.json")
        params = manifest.params()
    except (OSError, ValueError, KeyError) as error:
        return {"ok": False, "message": str(error)}
    report = _read_json_object(directory / "report.json")
    if report is None or "reason" not in report or "generation" not in report:
        return {
            "ok": False,
            "message": f"no trajectory and no readable report.json in {directory}",
        }
    return {
        "ok": True,
        "resourceKey": _run_resource_key(directory),
        "reportOnly": True,
        "readOnly": groups.is_run_read_only(directory),
        "runId": manifest.run_id,
        "directoryName": directory.name,
        "configSummary": _run_config_summary(params),
        "convergenceNote": _derived_convergence_note_from_manifest(manifest, params),
        "report": report,
        "panels": None,
        "statistics": {
            name: format_report_statistic(report, name, digits)
            for name in _RESULT_STATISTIC_NAMES
        },
        "pairStatistics": None,
        "effectiveAlleles": _effective_allele_summary(report, digits),
        "literatureVisuals": None,
        "outputDirectory": str(directory),
        "trajectoryPath": None,
        "generationCount": manifest.generation_count,
        "demeCount": params.d,
        "convergenceGenerations": None,
        "convergenceHistories": None,
        "equilibrium": _equilibrium_reference_payload(params, FULL_PRECISION_DIGITS),
        "identityRecovery": _identity_recovery_reference_payload(params),
        "closedForm": _closed_form_trajectory_payload(params),
        "convergence": _convergence_reference_payload(
            params, manifest.generation_count
        ),
    }


def _report_only_batch_payload(
    directory: Path, manifest: BatchManifest, digits: int
) -> dict[str, Any]:
    """Build `Api.open_batch`'s result from a batch's saved files only.

    The batch counterpart of `_report_only_run_payload`: the replicate
    table comes from each replicate's saved `report.json` (a replicate
    without one is left out), and the statistics panel from the batch's
    saved `summary.json`. Nothing needs a trajectory: the pooled curve
    is pooled from each replicate's saved convergence history
    (`_saved_pooled_histories`), whichever form retention left it in,
    and there is no scatter.

    Args:
        directory: The batch's own directory.
        manifest: Its batch manifest, already read.
        digits: Significant digits for every formatted value.

    Returns:
        `open_batch`'s success shape with `reportOnly: True` and
        `readOnly`.
    """
    params = manifest.params()
    replicate_ids: list[str] = []
    reports: list[FinalReport] = []
    trajectory_paths: list[Path] = []
    for replicate_run_id in manifest.replicate_run_ids:
        replicate_directory = replicate_output_directory(
            directory, manifest.run_id, replicate_run_id
        )
        report = _read_json_object(replicate_directory / "report.json")
        if report is None:
            continue
        replicate_ids.append(replicate_run_id)
        reports.append(cast("FinalReport", report))
        trajectory_paths.append(replicate_directory / TRAJECTORY_LOG_FILENAME)
    raw_pooled = _saved_pooled_histories([path.parent for path in trajectory_paths])
    payload = _pooled_batch_payload(
        params,
        manifest.run_id,
        directory,
        replicate_ids=replicate_ids,
        reports=reports,
        final_states=[],
        trajectory_paths=trajectory_paths,
        digits=digits,
        pooled_convergence_histories_payload=_pooled_histories_payload(
            raw_pooled, digits
        ),
        convergence_note=_derived_convergence_note(params),
    )
    # The saved summary is what the run reported; it wins over one
    # recomputed from whichever replicate reports happen to be saved.
    raw_summary = _read_json_object(directory / "summary.json") or {}
    intervals = {
        name: interval
        for name, interval in raw_summary.items()
        if isinstance(interval, Mapping) and "mean" in interval
    }
    if intervals:
        payload["summary"] = {
            name: _interval_payload(interval, digits)
            for name, interval in intervals.items()
        }
        payload["effectiveAlleles"] = _effective_allele_interval_summary(
            intervals, digits
        )
    return {
        "ok": True,
        **payload,
        "resourceKey": _run_resource_key(directory),
        "reportOnly": True,
        "readOnly": groups.is_run_read_only(directory),
    }


def _saved_pooled_histories(
    replicate_directories: Sequence[Path],
) -> dict[str, tuple[dict[str, float], ...]]:
    """Pool a batch's replicates' saved convergence histories.

    A report-only batch has no trajectories to rebuild histories from,
    but each replicate still saved one (`convergence.jsonl`, its compact
    `.fhist` form, or the decimated `history.json` that
    `trajectory_retention: statistics` keeps). Decimated histories
    sample each replicate at generations of its own, so they are pooled
    on one shared decimation grid, spanning the slowest replicate.

    Args:
        replicate_directories: Each replicate's own output directory.

    Returns:
        `pooled_convergence_histories_from_pairs`' own return, or an
        empty mapping when fewer than two replicates have a readable,
        digest-verified history.
    """
    histories: list[tuple[Sequence[int], Mapping[str, Sequence[float]]]] = []
    for replicate_directory in replicate_directories:
        try:
            manifest = read_manifest(replicate_directory / "manifest.json")
            history = read_persisted_convergence_history(
                replicate_directory / TRAJECTORY_LOG_FILENAME, manifest
            )
        except (OSError, ValueError):
            continue
        if history is not None and history[0]:
            histories.append(history)
    if len(histories) < MINIMUM_REPLICATE_COUNT:
        return {}
    contiguous = all(
        list(generations) == list(range(generations[0], generations[-1] + 1))
        for generations, _ in histories
    )
    grid = (
        None if contiguous else decimated_generations(max(g[-1] for g, _ in histories))
    )
    try:
        return pooled_convergence_histories_from_pairs(histories, grid=grid)
    except ValueError:
        return {}


def _branding_directory() -> Path:
    """Return the reserved top-level branding directory.

    Source checkouts keep branding outside `src/` so the repository's
    AGPL-covered application source and its reserved identity assets are
    unambiguous. Distribution builds materialize the web UI's asset links,
    so an installed or frozen application reads the packaged copy there.
    """
    bundle_root = getattr(sys, "_MEIPASS", None)
    if bundle_root is not None:
        return _webui_directory() / "assets"

    project_branding = Path(__file__).resolve().parents[3] / "branding"
    if project_branding.is_dir():
        return project_branding
    return _webui_directory() / "assets"


def _webui_directory() -> Path:
    """Return the directory holding `index.html` and its assets, frozen or not.

    Mirrors `fim.__init__._load_version`'s own resolution exactly (same
    `sys._MEIPASS` check, same fallback to a path resolved from
    `__file__`), rather than `importlib.resources` — PyInstaller's
    `datas` bundling already extracts every file under this package to a
    real directory on disk at `sys._MEIPASS`, the identical mechanism
    `version.txt` already relies on, so resolving `webui/` the same way
    keeps this module's only new resource-resolution logic consistent
    with the one already shipping and tested rather than introducing a
    second, different mechanism for what is structurally the same
    problem.
    """
    bundle_root = getattr(sys, "_MEIPASS", None)
    if bundle_root is not None:
        return Path(bundle_root) / "fim" / "gui" / "webui"
    return Path(__file__).resolve().parent / "webui"


def _examples_bundle_directory() -> Path:
    """Return the bundled worked examples, `webui/examples/`, frozen or not.

    The one source of both the Examples dialog's catalog
    (`_examples_catalog`) and the seeded example runs
    (`_seed_bundled_examples`), so the two always describe the same
    examples; its own function so a test can install a fixture bundle.
    """
    return _webui_directory() / "examples"


def _examples_catalog() -> presets.Catalog:
    """Return the bundled examples catalog (`_examples_bundle_directory`)."""
    return presets.load_bundle_catalog(_examples_bundle_directory())


def _seed_bundled_examples() -> seed.SeedReport | None:
    """Seed the bundled examples into the results folder; best effort.

    Read-only examples design (`20261005-claude-opus-5-5-read-only-
    examples-and-classes-design.md`, `selby/restricted`), section 4.2:
    run at app start (`main`) and from `Api.ensure_examples`. A failure
    (an unwritable results folder, a damaged bundle) is logged and the
    app carries on without its examples, never refusing to start.

    Returns:
        What was seeded, or `None` when seeding failed.
    """
    try:
        report = seed.seed_examples(bundle=_examples_bundle_directory())
    except (OSError, ValueError) as error:
        logger.warning("could not seed the bundled examples: %s", error)
        return None
    if report.changed:
        logger.info(
            "seeded %d example(s); %d file(s) written, %d removed",
            len(report.seeded),
            len(report.written),
            len(report.removed),
        )
    return report


if __name__ == "__main__":
    # `bin/fim-gui` invokes `python3 -m fim.gui.app "$@"`.  Without this
    # block the module is imported and exits silently — `main()` is never
    # called.
    #
    # Default behaviour is detached (the shell prompt returns immediately),
    # matching the natural expectation for a GUI launcher.  Pass
    # `--no-detach` to block until the window closes — useful for scripts
    # that need to wait for the user to finish.
    import argparse as _argparse

    _p = _argparse.ArgumentParser(
        prog="fim-gui",
        description="Launch the Finite Island Model graphical interface.",
        add_help=True,
    )
    _p.add_argument(
        "--version",
        action="version",
        version=f"fim-gui {_version_display()}",
    )
    _p.add_argument(
        "--no-detach",
        action="store_true",
        default=False,
        help="block until the GUI window closes instead of returning immediately",
    )
    # parse_known_args so that unrecognised flags do not abort the launch.
    _args, _ = _p.parse_known_args()
    if _args.no_detach:
        raise SystemExit(main())
    # Detached default: reuse launcher.launch_gui so the subprocess
    # mechanics (frozen-vs-source, start_new_session, DEVNULL fds) live
    # in exactly one place.
    from fim.launcher import launch_gui

    raise SystemExit(launch_gui(detach=True))
