"""Unit tests for `fim.gui.app.Api`'s window-free bridge methods.

No display, no Tk import, no `gui` marker: `get_starter_form`,
`validate_form`, and `get_default_max_workers` never touch
`webview.windows[0]` — they call straight into `fim.gui.config_form`/
`fim.gui.batch_runner`, so they are exercised here as plain Python calls,
far cheaper and more direct than driving them through a real window and
`evaluate_js`. `load_yaml`/`save_yaml` do need a real window (a real file
dialog) and are covered instead in `test/gui/test_app.py`, marked `gui`.
"""

from __future__ import annotations

import json
import logging
import math
import queue
import webbrowser
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any, Literal, cast

import numpy as np
import pytest
import webview
import yaml
from conftest import COMPLETION_BACKSTOP_SECONDS, FAST_EXPERT_SETTINGS
from webview.menu import Menu, MenuAction, MenuSeparator

from fim import __version__ as fim_version
from fim import cli, paths, update
from fim.config.defaults import DEFAULT_PAIRWISE_MAX_DEMES
from fim.config.limits import MAXIMUM_RECURSION_DEMES
from fim.engine import (
    RunResult,
    bootstrap_replicate_summary,
    deterministic_run_id,
    replicate_summary,
    report_for_state,
)
from fim.engine import backends as engine_backends
from fim.engine import simulate_params as engine_fim
from fim.gui import app as app_module
from fim.gui import jobs as jobs_module
from fim.gui import object_bridge
from fim.gui import presets as presets_module
from fim.gui import recent_runs as recent_runs_module
from fim.gui import runner as runner_module
from fim.gui.app import Api, _save_dialog_path, format_statistic
from fim.gui.batch_runner import default_max_workers
from fim.gui.config_form import (
    DEFAULT_RUN_SETTING_FIELD_NAMES,
    form_values_to_payload,
    params_to_form_values,
    payload_to_yaml_text,
    starter_form_values,
)
from fim.gui.literature_visuals import pooled_literature_visual_payload
from fim.gui.preferences import (
    GuiPreferences,
    preferences_file_override,
    save_preferences,
)
from fim.gui.publisher import Publisher
from fim.gui.recent_runs import RecentRun
from fim.gui.store import LiveProgressStore
from fim.gui.trajectory_history import sampled_statistic_history
from fim.model.allele import AlleleId
from fim.model.locus import LocusSpec
from fim.model.params import SimulationParams
from fim.model.state import ModelState
from fim.persistence import groups
from fim.persistence.binary_store import BinaryLogStore
from fim.persistence.manifest import hash_file, read_manifest
from fim.persistence.pairwise import pair_value, read_pairwise
from fim.persistence.report import write_report
from fim.persistence.saved_run import replicate_output_directory
from fim.statistics import (
    confidence_interval,
    effective_allele_count,
    equilibrium_d,
    equilibrium_g_st,
    equilibrium_heterozygosity_isolated,
    equilibrium_heterozygosity_total,
    equilibrium_shannon_differentiation,
    equilibrium_shannon_entropy_subpopulation,
    equilibrium_shannon_entropy_total,
    identity_recovery_equilibrium,
    identity_recovery_half_life,
    identity_recovery_rate,
    identity_recursion,
    mutation_negligible_equilibrium,
)
from fim.statistics.catalog import (
    CATALOG,
    default_shown_keys,
    history_keys,
    pair_keys,
    report_keys,
)
from fim.statistics.theory import equilibrium_numeric_predictions
from fim.viz.scatter import frequency_points, pooled_scatter_panels


def _submittable_starter() -> dict[str, str]:
    """The starter form with a ploidy chosen, i.e. one a run can be submitted with.

    A fresh form deliberately leaves ploidy blank so the botanist must
    choose it; diploid pairs the starter's 225 individuals with its
    historical 450 gene copies, so payload numbers keep their old values.
    """
    return {**starter_form_values(), "ploidy": "2"}


def test_get_starter_form_matches_config_form_directly() -> None:
    """With nothing saved, the bridge method matches `starter_form_values` exactly."""
    # The autouse preferences fixture seeds haploid as the default ploidy
    # (`conftest.py`), the only thing the bridge overlays here.
    assert Api().get_starter_form() == starter_form_values(overrides={"ploidy": "1"})


def test_get_starter_form_applies_saved_default_run_settings(tmp_path: Path) -> None:
    """A saved Settings default overlays the true starter values."""
    preferences_path = tmp_path / "preferences.json"
    save_preferences(
        preferences_path,
        GuiPreferences(
            default_run_settings={
                "engine_backend": "generational",
                "n_replicates": "16",
            }
        ),
    )

    result = Api(preferences_path=preferences_path).get_starter_form()

    assert result["engine_backend"] == "generational"
    assert result["n_replicates"] == "16"
    # Untouched by the overlay -- still the true starter value.
    assert result["N"] == starter_form_values()["N"]


def test_run_card_layout_defaults_and_persists(tmp_path: Path) -> None:
    """The Run card starts on scatter + trajectories, two columns; changes persist."""
    path = tmp_path / "preferences.json"
    api = Api(preferences_path=path)

    assert api.get_run_card_layout() == {
        "graphs": ["scatter", "trajectory"],
        "columns": 2,
        "scatterStyle": "top-allele",
        "trajectoryDisplay": "every_generation",
        "bandWidth": 2,
        "showIdentityRecoveryTrajectory": False,
    }
    assert api.set_run_graphs(["trajectory", "alleleComposition", "nope"]) == {
        "ok": True,
        "graphs": ["trajectory", "alleleComposition"],
    }
    assert api.set_run_graph_columns(3) == {"ok": True, "columns": 3}
    assert api.set_scatter_style("dots") == {"ok": True, "style": "dots"}
    assert api.set_trajectory_display("cumulative_mean") == {
        "ok": True,
        "display": "cumulative_mean",
    }
    assert api.set_trajectory_display("trailing_mean") == {
        "ok": True,
        "display": "trailing_mean",
    }
    assert api.set_trajectory_band_width(1) == {"ok": True, "width": 1}
    assert api.set_show_identity_recovery_trajectory(True) == {
        "ok": True,
        "shown": True,
    }

    assert Api(preferences_path=path).get_run_card_layout() == {
        "graphs": ["trajectory", "alleleComposition"],
        "columns": 3,
        "scatterStyle": "dots",
        "trajectoryDisplay": "trailing_mean",
        "bandWidth": 1,
        "showIdentityRecoveryTrajectory": True,
    }


def test_run_card_layout_rejects_bad_input_and_saves_nothing(tmp_path: Path) -> None:
    """No graphs, a column count out of range, or an unknown style is refused."""
    api = Api(preferences_path=tmp_path / "preferences.json")

    assert api.set_run_graphs(["nope"])["ok"] is False
    assert api.set_run_graphs([])["ok"] is False
    assert api.set_run_graph_columns(0)["ok"] is False
    assert api.set_run_graph_columns(5)["ok"] is False
    assert api.set_scatter_style("pie")["ok"] is False
    assert api.set_trajectory_display("smoothed")["ok"] is False
    assert api.set_trajectory_band_width(3)["ok"] is False
    assert api.set_trajectory_band_width(0)["ok"] is False
    assert api.set_trajectory_band_width(True)["ok"] is False
    assert api.set_show_identity_recovery_trajectory("true")["ok"] is False
    assert api.get_run_card_layout()["bandWidth"] == 2
    assert api.get_run_card_layout()["graphs"] == ["scatter", "trajectory"]
    assert api.get_run_card_layout()["trajectoryDisplay"] == "every_generation"
    assert api.get_run_card_layout()["showIdentityRecoveryTrajectory"] is False


def test_default_ploidy_seeds_a_fresh_form_and_makes_it_submittable(
    tmp_path: Path,
) -> None:
    """New forms start diploid; "Ask me each time" blanks the form and persists."""
    preferences_path = tmp_path / "preferences.json"
    api = Api(preferences_path=preferences_path)

    # Nothing saved: diploid, so the first run is not blocked.
    assert api.get_default_ploidy() == "2"
    assert api.get_starter_form()["ploidy"] == "2"
    assert api.validate_form(api.get_starter_form())["ok"] is True

    # The botanist's explicit "Ask me each time" blanks the form, survives a
    # relaunch (a blank is not the default, so it must be written), and a
    # blank ploidy blocks a run until one is chosen.
    assert api.set_default_ploidy("") == {"ok": True, "value": ""}
    reloaded = Api(preferences_path=preferences_path)
    assert reloaded.get_default_ploidy() == ""
    assert reloaded.get_starter_form()["ploidy"] == ""
    assert reloaded.validate_form(reloaded.get_starter_form())["ok"] is False

    # A chosen ploidy starts new forms on it.
    assert reloaded.set_default_ploidy("4") == {"ok": True, "value": "4"}
    assert Api(preferences_path=preferences_path).get_starter_form()["ploidy"] == "4"


def test_default_ploidy_does_not_overwrite_a_ploidy_chosen_for_one_run(
    tmp_path: Path,
) -> None:
    """Unlike the run-settings defaults, it is never merged into a submission."""
    api = Api(preferences_path=tmp_path / "preferences.json")
    api.set_default_ploidy("2")
    form = {**api.get_starter_form(), "ploidy": "4"}

    result = api.validate_form(form)

    assert result["ok"] is True


def test_set_default_ploidy_rejects_an_unknown_value(tmp_path: Path) -> None:
    """Only blank and 1-4 are accepted, and a rejection saves nothing."""
    api = Api(preferences_path=tmp_path / "preferences.json")

    result = api.set_default_ploidy("7")

    assert result["ok"] is False
    assert api.get_default_ploidy() == "2"


def test_explore_handoff_passes_individuals_and_ploidy_through_unconverted(
    tmp_path: Path,
) -> None:
    """Explore's N counts individuals like the form's, so nothing is converted."""
    api = Api(preferences_path=tmp_path / "preferences.json")

    result = api.get_starter_form_with_overrides({"N": "300", "ploidy": "2", "d": "4"})

    assert result["ok"] is True
    assert result["values"]["ploidy"] == "2"
    assert result["values"]["N"] == "300"
    assert result["values"]["d"] == "4"


def test_explore_handoff_without_a_ploidy_leaves_it_to_be_chosen(
    tmp_path: Path,
) -> None:
    """With "Ask me each time" and no ploidy from Explore, the ploidy stays blank."""
    api = Api(preferences_path=tmp_path / "preferences.json")
    api.set_default_ploidy("")

    result = api.get_starter_form_with_overrides({"N": "600", "d": "4"})

    assert result["ok"] is True
    assert result["values"]["ploidy"] == ""
    assert result["values"]["N"] == "600"


def test_get_starter_form_falls_back_when_saved_default_run_settings_is_invalid(
    tmp_path: Path,
) -> None:
    """An invalid saved run default falls back to the starter's value for that field.

    The saved default ploidy still applies: one invalid run default is
    no reason to discard an unrelated saved choice.
    """
    preferences_path = tmp_path / "preferences.json"
    preferences = GuiPreferences(default_run_settings={"n_replicates": "not a number"})
    save_preferences(preferences_path, preferences)

    result = Api(preferences_path=preferences_path).get_starter_form()

    assert result == starter_form_values(
        overrides={"ploidy": preferences.default_ploidy}
    )


def test_an_invalid_saved_run_default_is_reported_and_only_that_field_replaced(
    tmp_path: Path,
) -> None:
    """A saved default that no longer validates is named at launch, not dropped unseen.

    The other saved defaults stay in force: one bad field is not a reason
    to throw away the rest of the user's choices.
    """
    preferences_path = tmp_path / "preferences.json"
    save_preferences(
        preferences_path,
        GuiPreferences(
            default_run_settings={
                "n_replicates": "not a number",
                "engine_backend": "generational",
            }
        ),
    )
    api = Api(preferences_path=preferences_path)

    defaults = api.get_default_run_settings()
    warnings = api.get_startup_warnings()

    assert defaults["n_replicates"] == starter_form_values()["n_replicates"]
    assert defaults["engine_backend"] == "generational"
    assert len(warnings) == 1
    assert "n_replicates" in warnings[0]
    assert "'not a number'" in warnings[0]


def test_a_vector_run_default_survives_a_fresh_form_and_is_reported_at_validation(
    tmp_path: Path,
) -> None:
    """A default the chosen model cannot use is kept, and the conflict is reported.

    `generational-vector` has no `jit` toggle, so the same default is a
    conflict once the form asks for `jit: numba`. The default is the user's
    own valid choice, so a fresh form keeps it (and the saved ploidy)
    rather than silently reverting to the starter's run settings, and
    validating the form names the real conflict.
    """
    preferences_path = tmp_path / "preferences.json"
    save_preferences(
        preferences_path,
        GuiPreferences(
            default_run_settings={"engine_backend": "generational-vector"},
            default_ploidy="1",
        ),
    )
    api = Api(preferences_path=preferences_path)

    form = api.get_starter_form()
    form_fields = {
        key: value
        for key, value in form.items()
        if key not in DEFAULT_RUN_SETTING_FIELD_NAMES
    }
    assert api.validate_form(form_fields)["ok"] is True
    conflicting = api.validate_form({**form_fields, "jit": "numba"})

    assert form["engine_backend"] == "generational-vector"
    assert form["ploidy"] == "1"
    assert conflicting["ok"] is False
    assert "jit" in conflicting["message"]
    assert api.get_startup_warnings() == []


def test_get_starter_form_with_overrides_applies_the_given_values() -> None:
    """Explore's own four fields overlay the starter values; everything else
    unchanged."""
    result = Api().get_starter_form_with_overrides(
        {"N": "777", "d": "9", "m_rate": "0.02", "mu_value": "0.003"}
    )

    assert result["ok"] is True
    assert result["values"]["N"] == "777"
    assert result["values"]["d"] == "9"
    assert result["values"]["m_rate"] == "0.02"
    assert result["values"]["mu_value"] == "0.003"
    # Untouched by the overrides -- still the true starter value.
    assert result["values"]["seed"] == starter_form_values()["seed"]


def test_get_starter_form_with_overrides_also_applies_saved_default_run_settings(
    tmp_path: Path,
) -> None:
    """Both layers apply together: Settings defaults, then Explore's own overrides."""
    preferences_path = tmp_path / "preferences.json"
    save_preferences(
        preferences_path,
        GuiPreferences(default_run_settings={"engine_backend": "generational"}),
    )

    result = Api(preferences_path=preferences_path).get_starter_form_with_overrides(
        {"N": "777"}
    )

    assert result["ok"] is True
    assert result["values"]["engine_backend"] == "generational"
    assert result["values"]["N"] == "777"


def test_get_starter_form_with_overrides_surfaces_an_invalid_override(
    tmp_path: Path,
) -> None:
    """Unlike `get_starter_form`, an invalid override is never silently discarded.

    `overrides` here comes from a live user action (Explore's own
    current fields), not a possibly-stale saved Settings default --
    a validation failure must be reported back, never hidden behind
    values the botanist did not actually ask for.
    """
    result = Api().get_starter_form_with_overrides({"N": "not a number"})

    assert result["ok"] is False
    assert "message" in result


def test_get_default_run_settings_falls_back_to_starter_subset_when_unsaved() -> None:
    """With nothing saved, Settings seeds itself from the true starter values.

    `max_workers` is not a `SimulationParams` field, so it has no entry
    in `starter_form_values()`'s own base dict at all -- its own
    fallback is the empty string.
    """
    result = Api().get_default_run_settings()

    starter = starter_form_values()
    expected = {key: starter[key] for key in DEFAULT_RUN_SETTING_FIELD_NAMES}
    expected["max_workers"] = ""
    assert result == expected


def test_set_default_run_settings_changes_what_get_default_run_settings_returns() -> (
    None
):
    """A valid change is accepted and immediately reflected back."""
    api = Api()

    result = api.set_default_run_settings(
        {"engine_backend": "generational", "n_replicates": "16"}
    )

    assert result == {"ok": True}
    assert api.get_default_run_settings()["engine_backend"] == "generational"
    assert api.get_default_run_settings()["n_replicates"] == "16"


def test_set_default_run_settings_rejects_an_invalid_value() -> None:
    """An unparseable value is rejected, not silently coerced or saved."""
    api = Api()

    result = api.set_default_run_settings({"n_replicates": "not a number"})

    assert result["ok"] is False
    assert "n_replicates" in result["message"]


def test_set_default_run_settings_accepts_generational_vector() -> None:
    """Settings offers `generational-vector`, so saving it must work.

    Validated on its own, not against the starter model (which uses
    infinite alleles and so cannot run it).
    """
    api = Api()

    result = api.set_default_run_settings({"engine_backend": "generational-vector"})

    assert result == {"ok": True}
    assert api.get_default_run_settings()["engine_backend"] == "generational-vector"


def test_set_default_run_settings_rejects_contradicting_run_settings() -> None:
    """Two run settings that contradict each other are refused, not saved."""
    api = Api()
    before = api.get_default_run_settings()

    jit = api.set_default_run_settings({"engine_backend": "lineal", "jit": "numba"})

    assert jit["ok"] is False
    assert "jit" in jit["message"]
    assert api.get_default_run_settings() == before


def test_set_default_run_settings_persists_across_a_second_api(tmp_path: Path) -> None:
    """A valid change survives to a second `Api` sharing the same preferences file."""
    preferences_path = tmp_path / "preferences.json"
    first = Api(preferences_path=preferences_path)

    first.set_default_run_settings({"engine_backend": "auto", "n_replicates": "16"})

    second = Api(preferences_path=preferences_path)
    assert second.get_default_run_settings()["engine_backend"] == "auto"
    assert second.get_default_run_settings()["n_replicates"] == "16"


def test_interval_payload_states_the_symmetric_summary_for_a_t_interval() -> None:
    """A real `confidence_interval` reaches the page with both §7.2 numbers.

    `_interval_payload` is the one place this module decides whether an
    interval has an honest symmetric summary to state
    (`20260912-claude-sonnet-5-sample-std-dev-tooltip-design.md`,
    `selby/restricted`, approaches A1 and B1), so both branches are
    tested here directly rather than only through a real batch.
    """
    interval = confidence_interval([0.1, 0.4, 0.35, 0.9, 0.55])

    payload = app_module._interval_payload(interval, 6)

    assert payload["mean"] == format_statistic(interval["mean"])
    assert payload["low"] == format_statistic(interval["low"])
    assert payload["high"] == format_statistic(interval["high"])
    assert payload["sampleCount"] == 5
    assert payload["halfWidth"] == format_statistic(interval["half_width"])
    assert payload["sampleStd"] == format_statistic(interval["sample_std"])


def test_interval_payload_omits_the_summary_for_a_bootstrap_interval() -> None:
    """A `sample_std` of `None` drops `halfWidth` and `sampleStd` together.

    Both, not just the standard deviation: `_bootstrap_interval`'s own
    `half_width` is "a symmetrized summary kept only for display
    consistency," not the authoritative interval shape, so a page that
    showed it would show a number that constructor disclaims. Built from
    a real `bootstrap_replicate_summary` interval rather than a
    hand-written dict, so the test tracks what that constructor actually
    returns.
    """
    params = SimulationParams.from_mapping(
        {
            "N": 20,
            "ploidy": "haploid",
            "d": 2,
            "m": 0.1,
            "mu": 0.01,
            "seed": 1,
            "n_replicates": 4,
            "stop_batch_early": False,
            "replicate_minimum": 2,
            "max_generations": 60,
        }
    )
    output = engine_fim(params=params)
    assert isinstance(output, tuple)
    bootstrapped = bootstrap_replicate_summary(output, rng=np.random.default_rng(11))

    payload = app_module._interval_payload(bootstrapped["D"], 6)

    assert set(payload) == {"mean", "low", "high", "sampleCount"}


def test_interval_payload_tolerates_a_summary_written_before_sample_std() -> None:
    """Reopening an older batch renders the shorter tooltip, not a bogus number.

    `Api.list_home_runs` reads a *persisted* `summary.json`, so every
    batch written before `sample_std` existed reaches `_interval_payload`
    with no such key at all. `.get` reads that as `None`, which lands in
    the same branch a bootstrap-built interval does — no migration, and
    no invented value. The literal below is `doc/usage.md`'s own
    documented pre-change object, field for field.
    """
    legacy = {
        "mean": 0.643,
        "half_width": 0.021,
        "low": 0.622,
        "high": 0.664,
        "sample_count": 40,
        "confidence": 0.95,
    }

    payload = app_module._interval_payload(legacy, 6)

    assert set(payload) == {"mean", "low", "high", "sampleCount"}
    assert payload["sampleCount"] == 40


def test_get_initial_form_falls_back_to_starter_values_for_a_stale_saved_form(
    tmp_path: Path,
) -> None:
    """A saved form predating a field added since is discarded, not fatal.

    Confirmed live against this exact shape: a real `preferences.json`
    written before `loci_mode` existed made a real, already-packaged
    `.app` launch to a permanently blank Run-destination canvas, since
    `form_values_to_payload` used to raise a bare `KeyError` for the
    missing key -- this method's own `except ValueError` never caught
    it, and the bridge call never returned, so `webui/screens/
    run-view-initial.js`'s `initializeRunView` never got past its
    `await loadInitialForm()` and `window.__fimRunViewReady` never
    became `true`. `form_values_to_payload` now raises `ValueError` for
    exactly this case (`test_config_form.py`'s own regression test); this
    test covers the bridge method that depends on it, the same
    schema-drift shape already fixed once for `fim init`'s starter
    config (`n_replicates`, CHANGELOG "Fixed" 2026-09-08).
    """
    stale_values = dict(starter_form_values())
    del stale_values["loci_mode"]
    preferences_path = tmp_path / "preferences.json"
    save_preferences(preferences_path, GuiPreferences().with_form_values(stale_values))

    result = Api(preferences_path=preferences_path).get_initial_form()

    # The fallback is the starter form as a fresh launch sees it: diploid.
    assert result == starter_form_values(overrides={"ploidy": "2"})


def test_get_default_max_workers_matches_batch_runner_directly() -> None:
    """The Batch tab's default is `batch_runner.default_max_workers`, not invented."""
    assert Api().get_default_max_workers() == default_max_workers()


def test_get_engine_backend_availability_matches_the_engine_probe_directly() -> None:
    """The selector's numba answer is `fim.engine`'s own, never a second probe."""
    assert Api().get_engine_backend_availability() == {
        "numba": engine_backends.numba_is_available()
    }


@pytest.mark.parametrize("available", [True, False])
def test_get_engine_backend_availability_follows_a_numba_less_install(
    monkeypatch: pytest.MonkeyPatch, available: bool
) -> None:
    """Both answers are reported honestly, without uninstalling anything.

    Exercises approach A3's own real case — a source checkout installed
    without the `[jit]` extra — through the monkeypatch hook
    `fim.engine.backends.numba_is_available`'s own docstring exists to provide.
    A `from ... import` of that function in `fim.gui.app` would bind a
    copy at import time and silently defeat this; going through the
    module does not, which is exactly what this parametrization proves.
    """
    monkeypatch.setattr(
        engine_backends, "numba_is_available", lambda: available, raising=True
    )

    assert Api().get_engine_backend_availability() == {"numba": available}


def test_list_presets_matches_presets_module_directly() -> None:
    """With no user presets saved, the bridge method lists only the built-ins.

    `loadable` cross-checked against `get_preset_form_values` directly
    (not hardcoded `True` for every entry) so this test does not itself
    assume the representable/unrepresentable split
    `test_every_other_builtin_preset_loads_into_form_values` exists
    specifically to verify.
    """
    api = Api()
    result = api.list_presets()

    assert result["ok"] is True
    expected = presets_module.list_presets(app_module._webui_directory())
    assert result["presets"] == [
        {
            "id": preset.preset_id,
            "title": preset.title,
            "builtin": True,
            "loadable": api.get_preset_form_values(preset.preset_id)["ok"],
        }
        for preset in expected
    ]
    assert len(result["presets"]) > 0


def _labelled_example_catalog(webui: Path) -> None:
    """Write a one-example fixture catalog whose configuration carries labels.

    The configuration carries `name`, `description`, `class`, and
    `_read_only` (design doc `20261005-claude-opus-5-5-read-only-
    examples-and-classes-design.md` §1, `selby/restricted`); loading it
    succeeds only if every one of them is kept away from
    `SimulationParams.from_mapping` and the form.
    """
    config = (
        "name: Labelled example\n"
        "description: Carries every label.\n"
        "class: migration\n"
        "_read_only: true\n"
        "N: 40\n"
        "ploidy: haploid\n"
        "d: 3\n"
        "m: 0.05\n"
        "mu: 0.001\n"
        "seed: 7\n"
    )
    (webui / "examples").mkdir(parents=True)
    (webui / "examples" / "catalog.json").write_text(
        json.dumps(
            {
                "classes": [
                    {
                        "id": "migration",
                        "title": "Migration structure",
                        "description": "",
                        "children": [],
                    }
                ],
                "examples": [
                    {
                        "id": "labelled",
                        "name": "Labelled example",
                        "description": "Carries every label.",
                        "class": "migration",
                        "readme": "# Labelled example\n",
                        "readme_excerpt": "An excerpt.",
                        "config_yaml": config,
                        "outputs": [],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )


def test_list_examples_mirrors_the_bundled_catalog() -> None:
    """Classes and examples come from the catalog, in its order, with loadability.

    `loadable` is computed, not assumed: the per-base `mu_b` example,
    once refused for its per-locus rates, now loads, and so does the
    Dear-Nolan high example. The path for an example without a
    configuration is tested with a fixture catalog below.
    """
    catalog = presets_module.load_catalog(app_module._webui_directory())

    result = Api().list_examples()

    assert result["ok"] is True
    assert result["classes"] == [entry.to_dict() for entry in catalog.classes]
    assert [example["id"] for example in result["examples"]] == [
        example.example_id for example in catalog.examples
    ]
    by_id = {example["id"]: example for example in result["examples"]}
    stepping_stone = by_id["stepping-stone-spatial-migration"]
    assert stepping_stone["loadable"] is True
    assert stepping_stone["has_configuration"] is True
    assert stepping_stone["message"] == ""
    assert stepping_stone["excerpt"] != ""
    per_base = by_id["per-base-mutation-rate-across-unequal-locus-lengths"]
    assert per_base["loadable"] is True
    assert per_base["message"] == ""
    scripted = by_id["dear-nolan-high"]
    assert scripted["loadable"] is True
    assert scripted["has_configuration"] is True


def test_load_example_returns_form_values_and_run_labels() -> None:
    """The form values, plus the name and description for the Run boxes."""
    example = presets_module.get_example(
        app_module._webui_directory(), "stepping-stone-spatial-migration"
    )
    assert example is not None

    result = Api().load_example("stepping-stone-spatial-migration")

    assert result["ok"] is True
    assert result["values"]["N"] == "150"
    assert result["values"]["m_mode"] == "matrix"
    assert result["name"] == example.name
    assert result["description"] == example.description
    assert result["class"] == example.class_id


def test_load_example_strips_labels_and_internal_keys(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Labels and `_read_only` never reach the form; name/description are returned."""
    _labelled_example_catalog(tmp_path)
    monkeypatch.setattr(app_module, "_webui_directory", lambda: tmp_path)

    result = Api().load_example("labelled")

    assert result["ok"] is True, result.get("message")
    assert result["name"] == "Labelled example"
    assert result["description"] == "Carries every label."
    assert result["class"] == "migration"
    for key in ("name", "description", "class", "_read_only", "read_only"):
        assert key not in result["values"]
    assert result["values"]["N"] == "40"
    # The values are an ordinary, submittable configuration.
    SimulationParams.from_mapping(form_values_to_payload(result["values"]))


def test_get_preset_form_values_strips_labels_and_internal_keys(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The File menu picker's alias takes the same stripping path."""
    _labelled_example_catalog(tmp_path)
    monkeypatch.setattr(app_module, "_webui_directory", lambda: tmp_path)

    result = Api().get_preset_form_values("labelled")

    assert result["ok"] is True, result.get("message")
    assert "_read_only" not in result["values"]


def test_get_preset_yaml_drops_internal_keys_but_keeps_labels(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A copied configuration makes an ordinary run, still named by its labels."""
    _labelled_example_catalog(tmp_path)
    monkeypatch.setattr(app_module, "_webui_directory", lambda: tmp_path)

    result = Api().get_preset_yaml("labelled")

    assert result["ok"] is True
    assert "_read_only" not in result["yaml"]
    assert result["yaml"].startswith("name: Labelled example\n")


def test_load_example_rejects_an_unknown_id() -> None:
    """An unknown example id is a clear error."""
    result = Api().load_example("not-a-real-example")

    assert result == {"ok": False, "message": "no such example: not-a-real-example"}


def test_load_example_without_a_configuration_does_not_touch_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An example with no configuration cannot load, and Settings stay as they were.

    No shipped example lacks a configuration any more, so a fixture
    catalog supplies one (`config_yaml: null`, as the catalog generator
    writes for a directory without `config.yaml`).
    """
    _labelled_example_catalog(tmp_path)
    catalog_path = tmp_path / "examples" / "catalog.json"
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    catalog["examples"].append(
        {
            **catalog["examples"][0],
            "id": "scripted",
            "name": "Scripted example",
            "config_yaml": None,
        }
    )
    catalog_path.write_text(json.dumps(catalog), encoding="utf-8")
    monkeypatch.setattr(app_module, "_webui_directory", lambda: tmp_path)
    api = Api()
    before = api.get_default_run_settings()

    listed = {example["id"]: example for example in api.list_examples()["examples"]}
    result = api.load_example("scripted")

    assert listed["scripted"]["loadable"] is False
    assert listed["scripted"]["has_configuration"] is False
    assert "no configuration file" in listed["scripted"]["message"]
    assert result["ok"] is False
    assert "no configuration file" in result["message"]
    assert api.get_default_run_settings() == before


def _page_submission(loaded: dict[str, Any]) -> dict[str, str]:
    """What the page submits after a load: the form's fields plus the run's settings.

    Configure's form has no control for a run setting, so the form
    itself never yields one (`collectFormValues`); the page adds the
    loaded configuration's own (`runSettings`, `run-settings-notice.js`).
    """
    form_only = {
        key: value
        for key, value in loaded["values"].items()
        if key not in DEFAULT_RUN_SETTING_FIELD_NAMES
    }
    return {**form_only, **loaded["runSettings"]}


def _expected_differences(
    run_settings: dict[str, str], settings: dict[str, str]
) -> set[str]:
    """The run settings whose values differ, worked out without `config_form`.

    Blank and `auto` are the same derived value; numbers are compared as
    numbers, so `0.01` and `1e-2` match; anything else as text.
    """

    def value(text: str) -> object:
        """One run setting's text as a comparable value."""
        stripped = text.strip().lower()
        if stripped in ("", "auto"):
            return None
        try:
            return float(stripped)
        except ValueError:
            return stripped

    return {
        name
        for name in DEFAULT_RUN_SETTING_FIELD_NAMES
        if value(run_settings[name]) != value(settings[name])
    }


def test_load_example_leaves_settings_unchanged() -> None:
    """Loading an example never changes saved Settings (the reported defect)."""
    api = Api()
    assert api.set_default_run_settings({"engine_backend": "auto"}) == {"ok": True}
    before = api.get_default_run_settings()

    result = api.load_example("a-long-locus-batch-under-the-generational-engine")

    assert result["ok"] is True
    assert api.get_default_run_settings() == before
    assert result["runSettings"]["engine_backend"] == "generational"
    assert result["runSettings"]["n_replicates"] == "16"


def test_load_example_lists_exactly_the_differing_run_settings() -> None:
    """An auto, one-replicate example against lineal/200 Settings differs in both.

    `several-convergence-statistics` names `engine_backend: auto` and one
    replicate and leaves every other run setting at its library default,
    which the starter Settings share, except the engine, which the test
    sets to `lineal` so that the example and Settings disagree about it.
    """
    api = Api()
    assert api.set_default_run_settings(
        {**api.get_default_run_settings(), "engine_backend": "lineal"}
    ) == {"ok": True}

    result = api.load_example("several-convergence-statistics")

    assert result["ok"] is True, result.get("message")
    settings = api.get_default_run_settings()
    assert (settings["engine_backend"], settings["n_replicates"]) == ("lineal", "200")
    assert [entry["field"] for entry in result["runSettingDifferences"]] == [
        "engine_backend",
        "n_replicates",
    ]
    engine, replicates = result["runSettingDifferences"]
    assert engine == {
        "field": "engine_backend",
        "label": "Execution engine",
        "runValue": "auto",
        "settingsValue": "lineal",
        "runText": "auto",
        "settingsText": "lineal",
    }
    assert (replicates["runValue"], replicates["settingsValue"]) == ("1", "200")
    assert set(result["runSettings"]) == set(DEFAULT_RUN_SETTING_FIELD_NAMES)


@pytest.mark.parametrize(
    "example_id",
    [
        example.example_id
        for example in presets_module.load_catalog(
            app_module._webui_directory()
        ).examples
        if example.yaml_text is not None
    ],
)
def test_every_example_reports_exactly_its_differing_run_settings(
    example_id: str,
) -> None:
    """The differences payload names exactly the differing fields, for every example."""
    api = Api()
    settings = api.get_default_run_settings()

    result = api.load_example(example_id)

    assert result["ok"] is True, result.get("message")
    reported = {entry["field"] for entry in result["runSettingDifferences"]}
    assert reported == _expected_differences(result["runSettings"], settings)
    assert api.get_default_run_settings() == settings


def test_loading_the_vector_example_runs_with_its_own_run_settings() -> None:
    """The run started from a loaded example uses that example's YAML, field for field.

    The reported defect: `a-large-d-batch-under-generational-vector`
    names `generational-vector`, which the starter model could not use
    at the time (it ran finite alleles only), so the saved run settings
    were judged invalid against the starter and
    silently replaced by the starter's (200 replicates, derived window
    and cap, tolerance 0.01). Configure's form does not submit the run
    settings; the page adds the loaded configuration's own, which
    `Api._merge_default_run_settings` keeps over Settings — exactly as
    here, with Settings left at the starter's values.
    """
    example_id = "a-large-d-batch-under-generational-vector"
    example = presets_module.get_example(app_module._webui_directory(), example_id)
    assert example is not None and example.yaml_text is not None
    model, _labels = presets_module.split_configuration(
        yaml.safe_load(example.yaml_text)
    )
    expected = SimulationParams.from_mapping(model)
    api = Api()
    settings_before = api.get_default_run_settings()

    loaded = api.load_example(example_id)
    assert loaded["ok"] is True, loaded.get("message")
    submitted = _page_submission(loaded)
    assert api.validate_form(submitted)["ok"] is True
    effective = SimulationParams.from_mapping(
        form_values_to_payload(api._merge_default_run_settings(submitted))
    )

    assert expected.engine_backend == "generational-vector"
    for name in DEFAULT_RUN_SETTING_FIELD_NAMES:
        if name.startswith("expert_"):
            setting = name.removeprefix("expert_")
            assert getattr(effective.expert, setting) == getattr(
                expected.expert, setting
            ), name
            continue
        assert getattr(effective, name) == getattr(expected, name), name
    assert effective.to_dict() == expected.to_dict()
    assert api.get_default_run_settings() == settings_before


def test_start_run_after_a_load_uses_the_loaded_run_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`start_run` builds the run from the loaded run settings, not from Settings."""
    captured: list[SimulationParams] = []

    def capture(self: Api, object_id: str, **_options: Any) -> dict[str, Any]:
        """Record the saved object's parameters instead of starting the run."""
        _, params = object_bridge.prepare_start(object_id)
        captured.append(params)
        return {
            "ok": True,
            "isBatch": False,
            "objectId": object_id,
            "resourceKey": f"run-object:{object_id}",
        }

    monkeypatch.setattr(Api, "_start_claimed_run_object", capture)
    monkeypatch.setattr(app_module, "_active_window", object)
    api = Api()
    assert api.set_default_run_settings(
        {**api.get_default_run_settings(), "engine_backend": "lineal"}
    ) == {"ok": True}
    loaded = api.load_example("several-convergence-statistics")
    assert loaded["ok"] is True, loaded.get("message")

    started = api.start_run(_page_submission(loaded))

    assert started["ok"] is True, started.get("message")
    assert started["isBatch"] is False
    (params,) = captured
    assert (params.engine_backend, params.n_replicates) == ("auto", 1)
    settings = api.get_default_run_settings()
    assert (settings["engine_backend"], settings["n_replicates"]) == ("lineal", "200")
    api._release_run_claim()


def test_start_run_returns_claimed_job_id_when_worker_finishes_immediately(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A terminal worker may release the claim before `start_run` returns."""
    claimed_job_ids: list[str] = []

    def finish_immediately(self: Api, *_args: Any, **_kwargs: Any) -> dict[str, Any]:
        """Simulate a worker drain releasing its job before the bridge returns."""
        job_id = self._job_id
        assert job_id is not None
        claimed_job_ids.append(job_id)
        self._release_run_claim()
        return {"ok": True, "isBatch": False}

    monkeypatch.setattr(Api, "_start_claimed_run", finish_immediately)
    api = Api()

    started = api.start_run({})

    assert started["ok"] is True
    assert started["jobId"] == claimed_job_ids[0]


def test_making_loaded_run_settings_my_settings_updates_settings() -> None:
    """The "Make these my Settings" button's save, through the existing path.

    The page saves the loaded run settings with `set_default_run_settings`,
    as the Settings dialog does; `max_workers`, a machine setting no
    configuration names, is kept.
    """
    api = Api()
    assert api.set_default_run_settings(
        {"max_workers": "3", "engine_backend": "lineal"}
    ) == {"ok": True}
    loaded = api.load_example("several-convergence-statistics")
    assert loaded["runSettingDifferences"] != []

    saved = api.set_default_run_settings(
        {**api.get_default_run_settings(), **loaded["runSettings"]}
    )

    assert saved == {"ok": True}
    settings = api.get_default_run_settings()
    assert (settings["engine_backend"], settings["n_replicates"]) == ("auto", "1")
    assert settings["max_workers"] == "3"
    assert api.get_run_setting_differences(loaded["runSettings"]) == []


def test_get_run_setting_differences_follows_saved_settings() -> None:
    """After Settings change, the comparison is made against the new Settings."""
    api = Api()
    assert api.set_default_run_settings({"engine_backend": "lineal"}) == {"ok": True}
    loaded = api.load_example("several-convergence-statistics")
    assert [entry["field"] for entry in loaded["runSettingDifferences"]] == [
        "engine_backend",
        "n_replicates",
    ]
    assert api.set_default_run_settings({"engine_backend": "auto"}) == {"ok": True}

    differences = api.get_run_setting_differences(loaded["runSettings"])

    assert [entry["field"] for entry in differences] == ["n_replicates"]


def test_new_configuration_after_a_load_uses_saved_settings() -> None:
    """A fresh form after a load carries Settings' run settings, not the load's."""
    api = Api()
    assert api.set_default_run_settings({"engine_backend": "lineal"}) == {"ok": True}
    loaded = api.load_example("several-convergence-statistics")
    assert loaded["runSettings"]["engine_backend"] == "auto"

    fresh = api.get_starter_form()

    settings = api.get_default_run_settings()
    for name in DEFAULT_RUN_SETTING_FIELD_NAMES:
        assert fresh[name] == settings[name], name
    assert fresh["engine_backend"] == "lineal"
    effective = SimulationParams.from_mapping(
        form_values_to_payload(
            api._merge_default_run_settings(
                {
                    key: value
                    for key, value in {**fresh, "ploidy": "2"}.items()
                    if key not in DEFAULT_RUN_SETTING_FIELD_NAMES
                }
            )
        )
    )
    assert (effective.engine_backend, effective.n_replicates) == ("lineal", 200)


def test_load_yaml_leaves_settings_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A YAML file's run settings come back for the run; Settings are untouched."""
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        yaml.safe_dump(
            {
                **yaml.safe_load(cli.STARTER_CONFIG),
                "engine_backend": "lineal",
                "n_replicates": 1,
            }
        ),
        encoding="utf-8",
    )

    class _FileDialogWindow:
        """Stands in for the window: its Open dialog picks `config_path`."""

        def create_file_dialog(self, *_args: Any, **_kwargs: Any) -> list[str]:
            """Return the chosen file, as pywebview's dialog does."""
            return [str(config_path)]

    monkeypatch.setattr(app_module, "_active_window", _FileDialogWindow)
    api = Api()
    before = api.get_default_run_settings()

    result = api.load_yaml()

    assert result["ok"] is True, result.get("message")
    assert api.get_default_run_settings() == before
    assert result["runSettings"]["engine_backend"] == "lineal"
    assert [entry["field"] for entry in result["runSettingDifferences"]] == [
        "engine_backend",
        "n_replicates",
    ]


def test_list_examples_does_not_change_settings() -> None:
    """Listing probes every example's loadability without touching Settings."""
    api = Api()
    set_result = api.set_default_run_settings({"engine_backend": "generational"})
    assert set_result == {"ok": True}
    before = api.get_default_run_settings()

    api.list_examples()

    assert api.get_default_run_settings() == before


def test_save_current_as_preset_then_list_and_load_it_back() -> None:
    """A saved preset appears in `list_presets` and loads back its own values."""
    api = Api()
    save_result = api.save_current_as_preset("My scenario", _submittable_starter())
    assert save_result == {"ok": True}

    list_result = api.list_presets()
    user_entries = [
        preset for preset in list_result["presets"] if not preset["builtin"]
    ]
    assert user_entries == [
        {
            "id": "user:My scenario",
            "title": "My scenario",
            "builtin": False,
            "loadable": True,
        }
    ]

    load_result = api.get_preset_form_values("user:My scenario")
    # `save_current_as_preset` merges in Configure-absent execution-
    # default fields before saving (`Api._merge_default_run_settings`) —
    # a no-op for every `SimulationParams`-backed key here (`starter_
    # form_values()` already had them), but `max_workers` is not one of
    # those and so is newly added.
    assert load_result == {
        "ok": True,
        "values": {**_submittable_starter(), "max_workers": ""},
    }


def test_save_current_as_preset_rejects_an_empty_name() -> None:
    """A blank (or all-whitespace) name is rejected, not silently accepted."""
    result = Api().save_current_as_preset("   ", _submittable_starter())

    assert result["ok"] is False
    assert "name" in result["message"]


def test_save_current_as_preset_rejects_an_invalid_configuration() -> None:
    """An invalid form is rejected at save time, not deferred to load time."""
    values = dict(_submittable_starter())
    values["N"] = "not-a-number"

    result = Api().save_current_as_preset("Broken", values)

    assert result["ok"] is False


def test_save_current_as_preset_overwrites_an_existing_name() -> None:
    """Saving under an existing name replaces its own values."""
    api = Api()
    api.save_current_as_preset("My scenario", _submittable_starter())
    other_values = dict(_submittable_starter())
    other_values["N"] = "999"

    api.save_current_as_preset("My scenario", other_values)

    loaded = api.get_preset_form_values("user:My scenario")
    assert loaded["values"]["N"] == "999"


def test_get_preset_form_values_rejects_an_unknown_user_preset() -> None:
    """A `user:` id naming no saved preset is a clear error, not a crash."""
    result = Api().get_preset_form_values("user:not-a-real-name")

    assert result["ok"] is False
    assert "not-a-real-name" in result["message"]


def test_delete_user_preset_removes_it_from_the_list() -> None:
    """A deleted preset no longer appears in `list_presets`."""
    api = Api()
    api.save_current_as_preset("Temporary", _submittable_starter())

    delete_result = api.delete_user_preset("Temporary")

    assert delete_result == {"ok": True}
    user_entries = [
        preset for preset in api.list_presets()["presets"] if not preset["builtin"]
    ]
    assert user_entries == []


def test_delete_user_preset_is_a_no_op_for_an_unknown_name() -> None:
    """Deleting a name that was never saved still reports success."""
    assert Api().delete_user_preset("not-a-real-name") == {"ok": True}


def test_named_presets_persist_across_a_second_api(tmp_path: Path) -> None:
    """A saved user preset survives to a fresh `Api()` — the same launch it will hit.

    Mirrors `test_set_significant_digits_persists_across_a_second_api`'s
    own precedent: constructs each `Api` with the identical injected
    `preferences_path`, rather than relying on the `_isolate_gui_
    preferences` autouse fixture's own directory to stay stable across
    two separate `Api()` calls in one test.
    """
    preferences_path = tmp_path / "preferences.json"
    first = Api(preferences_path=preferences_path)
    first.save_current_as_preset("Persisted", _submittable_starter())

    second = Api(preferences_path=preferences_path)

    user_entries = [
        preset for preset in second.list_presets()["presets"] if not preset["builtin"]
    ]
    assert user_entries == [
        {
            "id": "user:Persisted",
            "title": "Persisted",
            "builtin": False,
            "loadable": True,
        }
    ]


def test_get_preset_form_values_loads_a_representable_preset() -> None:
    """A preset with no unrepresentable construct loads into resubmittable form values.

    `m`'s own stepping-stone topology shorthand has already expanded to
    a dense matrix by the time `SimulationParams.from_mapping` returns
    it (`configuration.md`'s own documented behavior) — `m_from_params`
    renders it as `m_mode="matrix"`, with the actual dense values.
    Submitting those values back through `form_values_to_payload`
    unchanged reproduces the identical matrix: a real, previously-
    reproduced regression found writing this test — before `"matrix"`
    mode existed, `m_from_params` rendered any matrix-shaped `m` as a
    read-only `"loaded"` badge, and `m_to_payload` raised on that mode
    unconditionally, so this exact preset (and "Unequal island sizes
    with a migration hub", the other matrix-shaped one) could be loaded
    but never actually run, unmodified, through the GUI at all.
    """
    result = Api().get_preset_form_values("stepping-stone-spatial-migration")

    assert result["ok"] is True
    # The example's `N: 150` with `ploidy: haploid`: 150 individuals in the form.
    assert result["values"]["ploidy"] == "1"
    assert result["values"]["N"] == "150"
    assert result["values"]["m_mode"] == "matrix"
    matrix = json.loads(result["values"]["m_matrix_json"])
    assert len(matrix) == 6

    payload = form_values_to_payload(result["values"])

    assert payload["m"] == matrix


def test_get_preset_form_values_rejects_an_unknown_id() -> None:
    """An unknown preset id is a clear error, not a silent empty form."""
    result = Api().get_preset_form_values("not-a-real-preset")

    assert result["ok"] is False
    assert "not-a-real-preset" in result["message"]


def test_the_per_base_mu_example_loads_as_mu_b_and_runs_as_its_yaml() -> None:
    """The `mu_b` example loads in `mu_b` mode and gives the YAML's own parameters.

    `SimulationParams` keeps only the per-locus rates `mu_b` expands to
    across the example's unequal loci; the form once refused that as "a
    per-locus mu". The recovered `mu_b` must reproduce the rates exactly,
    so a run from the form has the same parameters as one from the file.
    """
    example_id = "per-base-mutation-rate-across-unequal-locus-lengths"
    example = presets_module.get_example(app_module._webui_directory(), example_id)
    assert example is not None and example.yaml_text is not None
    model, _labels = presets_module.split_configuration(
        yaml.safe_load(example.yaml_text)
    )
    expected = SimulationParams.from_mapping(model)

    result = Api().get_preset_form_values(example_id)

    assert result["ok"] is True, result.get("message")
    assert result["values"]["mu_mode"] == "mu_b"
    assert float(result["values"]["mu_b_value"]) == model["mu_b"]
    restored = SimulationParams.from_mapping(form_values_to_payload(result["values"]))
    assert restored.mu == expected.mu
    assert restored.to_dict() == expected.to_dict()


def test_load_preset_applies_its_run_settings_to_the_run_only() -> None:
    """A preset's run settings come back for the run; Settings are untouched.

    Replaces the earlier behavior, where loading a preset copied its
    `engine_backend`/`n_replicates`/etc. into Settings for good, so one
    preset changed every later New configuration.
    """
    api = Api()
    values = dict(_submittable_starter())
    values["engine_backend"] = "generational"
    values["n_replicates"] = "16"
    api.save_current_as_preset("Generational scenario", values)
    before = api.get_default_run_settings()

    result = api.load_preset("user:Generational scenario")

    assert result["ok"] is True
    assert api.get_default_run_settings() == before
    assert result["runSettings"]["engine_backend"] == "generational"
    assert result["runSettings"]["n_replicates"] == "16"
    assert [entry["field"] for entry in result["runSettingDifferences"]] == [
        "engine_backend",
        "n_replicates",
    ]
    effective = SimulationParams.from_mapping(
        form_values_to_payload(
            api._merge_default_run_settings(_page_submission(result))
        )
    )
    assert (effective.engine_backend, effective.n_replicates) == ("generational", 16)


def test_load_preset_leaves_max_workers_untouched() -> None:
    """Not a `SimulationParams` field, so a loaded preset has no say over it."""
    api = Api()
    set_result = api.set_default_run_settings({"max_workers": "3"})
    assert set_result == {"ok": True}

    api.save_current_as_preset("Plain scenario", _submittable_starter())
    api.load_preset("user:Plain scenario")

    assert api.get_default_run_settings()["max_workers"] == "3"


def test_load_preset_of_an_unknown_id_does_not_touch_settings() -> None:
    """A failed load never overwrites Settings with nothing."""
    api = Api()
    before = api.get_default_run_settings()

    result = api.load_preset("not-a-real-preset")

    assert result["ok"] is False
    assert api.get_default_run_settings() == before


def test_list_presets_does_not_change_settings() -> None:
    """Merely listing presets never changes Settings' own defaults.

    `list_presets` calls `get_preset_form_values` once per preset,
    purely to compute each one's own `loadable` flag. No load changes
    Settings any more; this guards the probe all the same.
    """
    api = Api()
    set_result = api.set_default_run_settings({"engine_backend": "generational"})
    assert set_result == {"ok": True}
    before = api.get_default_run_settings()

    api.list_presets()

    assert api.get_default_run_settings() == before


# No built-in preset is exempt: the per-base `mu_b` example, once the one
# exception (a per-locus `mu` the form could not show), now loads as
# `mu_b` (`test_the_per_base_mu_example_loads_as_mu_b_and_runs_as_its_yaml`,
# above). A new preset that trips some future form limitation fails the
# parametrized test below by name.
@pytest.mark.parametrize(
    "preset",
    presets_module.list_presets(app_module._webui_directory()),
    ids=lambda preset: preset.preset_id,
)
def test_every_builtin_preset_loads_into_form_values(
    preset: presets_module.Preset,
) -> None:
    """Every built-in preset loads successfully.

    A full-coverage regression test `test_get_preset_form_values_loads_a_
    representable_preset` (above) never was: that test covers exactly one
    representable preset by name, leaving the rest with no assertion that
    `get_preset_form_values` actually succeeds for them at all — found
    investigating a real user's own "examples that don't work aren't very
    useful" report (design doc `20260913-claude-sonnet-5-gui-worked-
    example-loadability-design.md`, `selby/restricted`), which needed a
    live check of every one to even answer "how many actually work
    today," a question this suite could not otherwise answer on its own.
    Parametrized dynamically over `presets_module.list_presets()` itself,
    rather than a hand-maintained name
    list, so a future preset added to `doc/usage.md` is covered
    automatically — and fails here immediately, by name, if it happens
    to trip a different, new form limitation, rather than only being
    discovered live by a real user.
    """
    result = Api().get_preset_form_values(preset.preset_id)

    assert result["ok"] is True, result.get("message")


def test_get_preset_yaml_returns_a_builtin_preset_unmodified() -> None:
    """A built-in preset's own `yaml_text`, as its `config.yaml` holds it.

    Only internal `_` keys are removed (`test_get_preset_yaml_drops_
    internal_keys_but_keeps_labels`, above); this example has none.
    """
    preset = presets_module.get_preset(
        app_module._webui_directory(), "stepping-stone-spatial-migration"
    )
    assert preset is not None

    result = Api().get_preset_yaml("stepping-stone-spatial-migration")

    assert result == {
        "ok": True,
        "title": preset.title,
        "yaml": presets_module.strip_internal_yaml_keys(preset.yaml_text),
    }


def test_get_preset_yaml_rejects_an_unknown_id() -> None:
    """An unknown built-in preset id is a clear error, not a crash."""
    result = Api().get_preset_yaml("not-a-real-preset")

    assert result["ok"] is False
    assert "not-a-real-preset" in result["message"]


def test_get_preset_yaml_renders_a_user_saved_preset() -> None:
    """A user-saved preset renders fresh through `payload_to_yaml_text`.

    Matches what "Save current as…"/`save_yaml` would already write to
    a file for the identical values -- the same underlying function,
    not a second, independent rendering path.
    """
    api = Api()
    api.save_current_as_preset("My scenario", _submittable_starter())

    result = api.get_preset_yaml("user:My scenario")

    expected_yaml = payload_to_yaml_text(form_values_to_payload(_submittable_starter()))
    assert result == {"ok": True, "title": "My scenario", "yaml": expected_yaml}


def test_get_preset_yaml_rejects_an_unknown_user_preset() -> None:
    """A `user:` id naming no saved preset is a clear error, not a crash."""
    result = Api().get_preset_yaml("user:not-a-real-name")

    assert result["ok"] is False
    assert "not-a-real-name" in result["message"]


def test_validate_form_accepts_the_starter_values() -> None:
    """The starter form is valid on its own — no field left in a rejecting state."""
    result = Api().validate_form(_submittable_starter())

    assert result["ok"] is True
    # The starter asks for a derived burn-in and cap, so the form says how
    # long the run is expected to take.
    assert result["note"].startswith("Convergence: burn-in ")
    assert "(derived; this model needs about" in result["note"]


def test_validate_form_accepts_a_submission_missing_widgetless_fields() -> None:
    """A submission with no DOM control for a widget-less field still validates.

    Regression test for a real incident, not merely a hypothetical:
    the 2026-10-25 project review's finding G-4 added `locus_
    aggregation`/`trajectory_keep_last`/`trajectory_keep_burn_in`/
    `history_format` to `all_fields()` with no live Configure widget
    for any of them, but the fix's first commit did not also add them
    to `DEFAULT_RUN_SETTING_FIELD_NAMES`. `collectFormValues`
    (`config-modals.js`) builds a submission from `FormData`, so a
    field with no DOM element is simply absent from it;
    `form_values_to_payload`'s own `values[field.name]` then raised
    "missing field" for every run submission, not only one touching a
    non-default value for one of the four -- this is exactly the
    shape of values a real submission sent the moment that gap
    shipped, caught live in the desktop app rather than by this suite.
    """
    starter = _submittable_starter()
    widgetless = {
        "locus_aggregation",
        "trajectory_keep_last",
        "trajectory_keep_burn_in",
        "history_format",
    }
    values = {key: value for key, value in starter.items() if key not in widgetless}

    result = Api().validate_form(values)

    assert result["ok"] is True


def test_start_run_after_loading_a_non_default_locus_aggregation_uses_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A loaded configuration's own `locus_aggregation` survives to the run.

    The full "Open configuration…" scenario the 2026-10-25 project
    review's finding G-4 describes: a submission built the way the
    real page builds one after a load (the DOM's own values, missing
    every widget-less field, plus `perRunSettingValues`'s `DEFAULT_
    RUN_SETTING_FIELD_NAMES` subset carried from the load) must still
    carry the loaded, non-default choice through to the run, not
    silently fall back to the Settings-wide default.
    """
    _use_isolated_results_directory(tmp_path, monkeypatch)
    api = Api()
    base = SimulationParams.from_mapping(
        {**yaml.safe_load(cli.STARTER_CONFIG), "ploidy": "diploid"}
    )
    loaded = replace(base, locus_aggregation="mean_of_ratios")
    loaded_values = params_to_form_values(loaded)

    widgetless = {
        "locus_aggregation",
        "trajectory_keep_last",
        "trajectory_keep_burn_in",
        "history_format",
    }
    dom_values = {k: v for k, v in loaded_values.items() if k not in widgetless}
    run_settings = api._loaded_run_settings(loaded_values)["runSettings"]
    submitted = {**dom_values, **run_settings}

    result = api.validate_form(submitted)

    assert result["ok"] is True
    merged = api._merge_default_run_settings(dict(submitted))
    restored = SimulationParams.from_mapping(form_values_to_payload(merged))
    assert restored.locus_aggregation == "mean_of_ratios"


def test_validate_form_names_only_the_burn_in_when_the_cap_is_explicit() -> None:
    """An explicit cap is the user's own; only the derived burn-in is announced."""
    values = {
        **_submittable_starter(),
        "max_generations": "900",
    }

    result = Api().validate_form(values)

    assert result["ok"] is True
    assert result["note"].startswith("Convergence: burn-in ")
    assert "cap 900 (burn-in derived; this model needs about" in result["note"]


def test_validate_form_rejects_and_locates_an_invalid_population_field() -> None:
    """An invalid `N` is rejected, named, and routed to the Population tab."""
    values = dict(_submittable_starter())
    values["N"] = "not-a-number"

    result = Api().validate_form(values)

    assert result["ok"] is False
    assert result["field"] == "N"
    assert result["tab"] == "population"
    assert "N must be an integer" in result["message"]


def test_validate_form_rejects_and_locates_an_invalid_migration_rate() -> None:
    """An invalid scalar `m` rate routes to Migration via the composite selector."""
    values = dict(_submittable_starter())
    values["m_mode"] = "scalar"
    values["m_rate"] = "not-a-number"

    result = Api().validate_form(values)

    assert result["ok"] is False
    assert result["tab"] == "migration"


def test_validate_form_rejects_an_invalid_choice_field() -> None:
    """A "choice"-kind field's own error is located exactly like an "int" field's."""
    values = dict(_submittable_starter())
    values["deme_weighting"] = "not-a-real-choice"

    result = Api().validate_form(values)

    assert result["ok"] is False
    assert result["field"] == "deme_weighting"
    assert result["tab"] == "population"
    assert "deme_weighting" in result["message"]


def test_get_equilibrium_predictions_matches_the_statistics_functions_directly() -> (
    None
):
    """Every prediction is exactly what calling `fim.statistics` directly gives."""
    result = Api().get_equilibrium_predictions(n="450", m="0.001", mu="0.00003", d="20")

    assert result["ok"] is True
    assert result["predictions"]["D"] == format_statistic(
        equilibrium_d(0.001, 0.00003, 20), 3
    )
    assert result["predictions"]["G_ST"] == format_statistic(
        equilibrium_g_st(450, 0.001, 0.00003, 20), 3
    )
    assert result["predictions"]["E_ST"] == format_statistic(
        equilibrium_shannon_differentiation(450, 0.001, 0.00003, 20), 3
    )
    assert result["predictions"]["identity_recovery_half_life"] == format_statistic(
        identity_recovery_half_life(450, 0.001), 3
    )
    assert result["predictions"]["H_S"] == format_statistic(
        equilibrium_heterozygosity_isolated(450, 0.00003), 3
    )
    assert result["predictions"]["H_T"] == format_statistic(
        equilibrium_heterozygosity_total(450, 0.001, 0.00003, 20), 3
    )
    assert result["predictions"]["S_S"] == format_statistic(
        equilibrium_shannon_entropy_subpopulation(450, 0.001, 0.00003, 20), 3
    )
    assert result["predictions"]["S_T"] == format_statistic(
        equilibrium_shannon_entropy_total(450, 0.001, 0.00003, 20), 3
    )
    assert result["predictions"]["identity_recovery_rate"] == format_statistic(
        identity_recovery_rate(450, 0.001), 3
    )
    assert result["predictions"]["identity_recovery_equilibrium"] == format_statistic(
        identity_recovery_equilibrium(450, 0.001), 3
    )
    assert result["predictions"]["mutation_negligible_equilibrium"] is (
        mutation_negligible_equilibrium(0.001, 0.00003, 450)
    )
    assert result["qualifications"]["S_S"].startswith("Approximate")


def test_get_equilibrium_predictions_reports_d_as_undefined_at_mu_zero() -> None:
    """`equilibrium_d` alone requires `mu > 0`; the other three do not."""
    result = Api().get_equilibrium_predictions(n="450", m="0.001", mu="0", d="20")

    assert result["ok"] is True
    assert result["predictions"]["D"] == "undefined"
    assert result["predictions"]["G_ST"] != "undefined"
    assert result["predictions"]["H_S"] == "undefined"
    assert result["predictions"]["H_T"] == "undefined"
    assert result["predictions"]["S_S"] == "undefined"
    assert result["predictions"]["S_T"] == "undefined"
    assert result["predictions"]["A_S"] == "undefined"
    assert result["predictions"]["A_T"] == "undefined"


def test_get_equilibrium_predictions_qualifies_two_deme_entropy() -> None:
    """The published subpopulation-entropy approximation is weak at d=2."""
    result = Api().get_equilibrium_predictions(n="450", m="0.001", mu="0.00003", d="2")

    assert result["ok"] is True
    assert result["qualifications"]["S_S"] == ("Approximate; less reliable when d = 2")
    assert result["predictions"]["identity_recovery_half_life"] != "undefined"


@pytest.mark.parametrize(
    ("n", "m", "mu", "d"),
    [
        ("not-a-number", "0.001", "0.00003", "20"),
        ("450", "0.001", "0.00003", "not-a-number"),
        ("0", "0.001", "0.00003", "20"),  # N below the minimum of 1
        ("450", "0.001", "0.00003", "1"),  # d below the minimum of 2
        ("450", "1.5", "0.00003", "20"),  # m outside [0, 1]
        ("450", "0.001", "-0.1", "20"),  # mu outside [0, 1]
    ],
)
def test_get_equilibrium_predictions_rejects_invalid_input(
    n: str, m: str, mu: str, d: str
) -> None:
    """A non-numeric or out-of-range field is reported once, not silently dropped."""
    result = Api().get_equilibrium_predictions(n=n, m=m, mu=mu, d=d)

    assert result["ok"] is False
    assert isinstance(result["message"], str)
    assert result["message"] != ""


def test_get_equilibrium_predictions_honors_significant_digits() -> None:
    """Explore reads the same display precision every other screen does."""
    api = Api()
    api.set_significant_digits(6)

    result = api.get_equilibrium_predictions(n="450", m="0.001", mu="0.00003", d="20")

    assert result["predictions"]["D"] == format_statistic(
        equilibrium_d(0.001, 0.00003, 20), 6
    )


def test_equilibrium_reference_matches_the_statistics_functions_directly() -> None:
    """The trajectory panel's $D$ / $G_{ST}$ / $E_{ST}$ core matches Explore's formula.

    Botanist GUI design doc §6.2's own predicted-equilibrium overlay:
    `_equilibrium_reference` is the exact same core `Api.get_equilibrium_
    predictions` calls (factored out so the two never independently
    drift) — this proves that directly, the same way `test_get_
    equilibrium_predictions_matches_the_statistics_functions_directly`
    proves it for Explore's own three fields.
    """
    result = app_module._equilibrium_reference(450, 0.001, 0.00003, 20, digits=3)

    assert result == {
        "D": format_statistic(equilibrium_d(0.001, 0.00003, 20), 3),
        "G_ST": format_statistic(equilibrium_g_st(450, 0.001, 0.00003, 20), 3),
        "E_ST": format_statistic(
            equilibrium_shannon_differentiation(450, 0.001, 0.00003, 20), 3
        ),
    }


def test_equilibrium_reference_reports_d_and_e_st_as_undefined_at_mu_zero() -> None:
    """`equilibrium_d`/`equilibrium_shannon_differentiation` both require `mu > 0`.

    `equilibrium_g_st` alone stays defined at `mu == 0` — confirmed
    directly against each function's own docstring, not assumed.
    """
    result = app_module._equilibrium_reference(450, 0.001, 0.0, 20, digits=3)

    assert result["D"] == "undefined"
    assert result["G_ST"] != "undefined"
    assert result["E_ST"] == "undefined"


def test_equilibrium_reference_payload_matches_equilibrium_reference_for_scalar_params(
    tiny_params: SimulationParams,
) -> None:
    """A scalar `N`/`m`/`mu` config's payload is `_equilibrium_reference` verbatim.

    `tiny_params` (`test/conftest.py`) is the project's own shared
    small/fast scalar fixture — `N`, `m`, and `mu` are all plain
    scalars there, the ordinary case this overlay exists for.
    """
    assert isinstance(tiny_params.gene_copies, int)
    assert isinstance(tiny_params.m, float)
    assert isinstance(tiny_params.mu, float)

    result = app_module._equilibrium_reference_payload(tiny_params, digits=4)

    assert result == app_module._equilibrium_reference(
        tiny_params.gene_copies, tiny_params.m, tiny_params.mu, tiny_params.d, digits=4
    )


def test_equilibrium_reference_payload_is_none_for_a_per_deme_population_size(
    tiny_params: SimulationParams,
) -> None:
    """A per-deme `N` has no single scalar this family of functions accepts.

    Botanist GUI design doc §6.2's own predicted-equilibrium overlay is
    scoped to a scalar configuration, matching Explore's own scalar-only
    fields (`_equilibrium_reference_payload`'s own docstring) — this
    "nothing to show, don't draw anything" case, not a computed value
    reduced from a non-scalar shape.
    """
    params = replace(tiny_params, gene_copies=(10, 20))

    assert app_module._equilibrium_reference_payload(params, digits=4) is None


def test_equilibrium_reference_payload_is_none_for_a_migration_matrix(
    tiny_params: SimulationParams,
) -> None:
    """A migration matrix has no single scalar `m` this family of functions accepts."""
    params = replace(tiny_params, m=((0.9, 0.1), (0.1, 0.9)))

    assert app_module._equilibrium_reference_payload(params, digits=4) is None


def test_equilibrium_reference_payload_is_none_for_a_per_locus_mutation_rate(
    tiny_params: SimulationParams,
) -> None:
    """A per-locus `mu` also has no single scalar rate this family accepts.

    `SimulationParams.__post_init__` collapses a per-locus `mu` back to
    a plain scalar whenever every locus ends up sharing the same rate
    (including, trivially, a single-locus configuration) — a *second*
    locus with a genuinely different rate is needed to actually keep
    `mu` a tuple, unlike the `N`/`m` cases just above, which stay
    non-scalar with `tiny_params`'s own single deme pair already.
    """
    params = replace(
        tiny_params,
        loci=(LocusSpec(1, 200), LocusSpec(2, 200)),
        mu=(0.01, 0.02),
    )
    assert isinstance(params.mu, tuple)

    assert app_module._equilibrium_reference_payload(params, digits=4) is None


def test_identity_recovery_reference_payload_matches_the_statistics_functions_directly(
    tiny_params: SimulationParams,
) -> None:
    """`_identity_recovery_reference_payload` is Whitlock's `rate`/`equilibrium`.

    A second, different closed-form reference from `_equilibrium_
    reference_payload`'s own asymptote line (design doc §6.2) — a full
    curve, `f0(t) = equilibrium * (1 - rate**t)`, not a single value —
    so this test checks the two raw ingredients the page evaluates that
    formula from client-side, not a pre-sampled series.
    """
    assert isinstance(tiny_params.gene_copies, int)
    assert isinstance(tiny_params.m, float)

    result = app_module._identity_recovery_reference_payload(tiny_params)

    assert result == {
        "rate": identity_recovery_rate(tiny_params.gene_copies, tiny_params.m),
        "equilibrium": identity_recovery_equilibrium(
            tiny_params.gene_copies, tiny_params.m
        ),
    }


def test_identity_recovery_reference_payload_is_none_for_a_per_deme_population_size(
    tiny_params: SimulationParams,
) -> None:
    """A per-deme `N` has no single scalar these identity-recovery functions accept.

    Matches `_equilibrium_reference_payload`'s own identical scalar-only
    scope boundary, applied here to the two arguments (`N`, `m`) this
    family of functions actually needs — no `mu`/`d` at all, unlike the
    equilibrium family, since Whitlock (1992)'s own model is deme-count-
    and mutation-independent by construction.
    """
    params = replace(tiny_params, gene_copies=(10, 20))

    assert app_module._identity_recovery_reference_payload(params) is None


def test_identity_recovery_reference_payload_is_none_for_a_migration_matrix(
    tiny_params: SimulationParams,
) -> None:
    """A migration matrix has no single scalar `m` this family of functions accepts."""
    params = replace(tiny_params, m=((0.9, 0.1), (0.1, 0.9)))

    assert app_module._identity_recovery_reference_payload(params) is None


def test_closed_form_trajectory_payload_carries_the_solved_recursion(
    tiny_params: SimulationParams,
) -> None:
    """`_closed_form_trajectory_payload` sends the recursion's own ingredients.

    The page evaluates `x* + V diag(lambda^t) V^-1 (x0 - x*)` from these;
    so the payload must be exactly `identity_recursion`'s fields, as plain
    lists, and JSON-serializable for the bridge.
    """
    assert isinstance(tiny_params.gene_copies, int)
    assert isinstance(tiny_params.m, float)
    assert isinstance(tiny_params.mu, float)

    result = app_module._closed_form_trajectory_payload(tiny_params)

    recursion = identity_recursion(
        tiny_params.gene_copies, tiny_params.m, tiny_params.mu, tiny_params.d
    )
    assert result == {
        "demes": tiny_params.d,
        "fixedPoint": list(recursion.fixed_point),
        "eigenvalues": list(recursion.eigenvalues),
        "eigenvectors": [list(row) for row in recursion.eigenvectors],
        "inverse": [list(row) for row in recursion.inverse],
    }
    assert json.loads(json.dumps(result)) == result


def test_closed_form_trajectory_payload_is_sampled_for_unequal_sizes_and_a_matrix(
    tiny_params: SimulationParams,
) -> None:
    """Per-deme `N` or a migration matrix gets a sampled curve, not ingredients.

    The two-variable form needs equal sizes and one scalar `m`; anything
    else solves the whole identity matrix from the seeded starting
    population and ships the result on a grid for the page to interpolate.
    """
    for params in (
        replace(tiny_params, gene_copies=(10, 20)),
        replace(tiny_params, m=((0.9, 0.1), (0.1, 0.9))),
    ):
        result = app_module._closed_form_trajectory_payload(params)

        assert result is not None
        grid = result["generations"]
        assert grid[0] == 0
        assert grid[-1] == params.max_generations
        assert grid == sorted(set(grid))
        assert set(result["statistics"]) == {"D", "G_ST", "H_S", "H_T", "H_ST"}
        for values in result["statistics"].values():
            assert len(values) == len(grid)
            assert all(math.isfinite(value) for value in values)
        assert json.loads(json.dumps(result)) == result


def test_sampled_closed_form_starts_where_the_real_run_starts(tmp_path: Path) -> None:
    """The seeded initial population reproduces generation zero's $H_S$ / $H_T$.

    The matrix solver cannot read its start off the trajectory (two averages
    are not enough for unequal demes), so it rebuilds the initial state
    with `generate_initial_state`. That must be the engine's own state.
    """
    config = {
        "N": [20, 20, 20, 80],
        "ploidy": "haploid",
        "d": 4,
        "m": [
            [0.95, 0.02, 0.02, 0.01],
            [0.02, 0.95, 0.02, 0.01],
            [0.02, 0.02, 0.95, 0.01],
            [0.01, 0.01, 0.01, 0.97],
        ],
        "mu": 0.001,
        "seed": 20260819,
        "loci": [{"locus_id": 1, "length": 50}, {"locus_id": 2, "length": 50}],
        "precision": 1.0,
        "max_generations": 10,
        "n_replicates": 1,
        "stop_batch_early": False,
    }
    config_path = tmp_path / "hub.yaml"
    config_path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    output = tmp_path / "out"
    assert cli.main(["run", str(config_path), "-o", str(output), "--quiet"]) == 0
    history = sampled_statistic_history(output / "trajectory.tlog")

    payload = app_module._closed_form_trajectory_payload(
        SimulationParams.from_mapping(config)
    )

    assert payload is not None
    assert payload["statistics"]["H_S"][0] == pytest.approx(history.histories["H_S"][0])
    assert payload["statistics"]["H_T"][0] == pytest.approx(history.histories["H_T"][0])


def test_closed_form_trajectory_payload_is_none_where_no_solver_applies(
    tiny_params: SimulationParams,
) -> None:
    """Per-locus `mu`, an equilibrium-built start, and too many demes get no curve."""
    per_locus_mu = replace(
        tiny_params,
        loci=(LocusSpec(1, 200), LocusSpec(2, 200)),
        mu=(0.01, 0.02),
    )
    assert isinstance(per_locus_mu.mu, tuple)
    equilibrium_start = replace(
        tiny_params,
        gene_copies=(10, 20),
        equilibrium_convergence_window=4,
        equilibrium_convergence_tolerance=1.0,
        equilibrium_max_generations=10,
    )
    too_many = replace(
        tiny_params,
        d=MAXIMUM_RECURSION_DEMES + 1,
        gene_copies=tuple(range(10, 10 + MAXIMUM_RECURSION_DEMES + 1)),
    )

    assert app_module._closed_form_trajectory_payload(per_locus_mu) is None
    assert app_module._closed_form_trajectory_payload(equilibrium_start) is None
    assert app_module._closed_form_trajectory_payload(too_many) is None


def test_closed_form_trajectory_payload_is_none_without_migration_or_mutation(
    tiny_params: SimulationParams,
) -> None:
    """No migration and no mutation has no fixed point, so no curve (not an error)."""
    params = replace(tiny_params, m=0.0, mu=0.0)

    assert app_module._closed_form_trajectory_payload(params) is None


def test_get_equilibrium_sweep_holds_the_other_three_fields_fixed() -> None:
    """Sweeping `m` recomputes $D$, $G_{ST}$, $E_{ST}$ per point with N/d/mu fixed."""
    result = Api().get_equilibrium_sweep(
        axis="m", n="450", m="0.001", mu="0.00003", d="20"
    )

    assert result["ok"] is True
    assert result["axis"] == "m"
    assert result["current"] == pytest.approx(0.001)
    assert len(result["points"]) == app_module._EQUILIBRIUM_SWEEP_POINTS
    low, high = app_module._EQUILIBRIUM_SWEEP_DOMAINS["m"]
    assert result["points"][0]["x"] == pytest.approx(low)
    assert result["points"][-1]["x"] == pytest.approx(high)
    for point in result["points"]:
        expected_g_st = equilibrium_g_st(450, point["x"], 0.00003, 20)
        assert point["G_ST"] == pytest.approx(expected_g_st)
        expected_e_st = equilibrium_shannon_differentiation(
            450, point["x"], 0.00003, 20
        )
        assert point["E_ST"] == pytest.approx(expected_e_st)


def test_get_equilibrium_sweep_reports_e_st_as_none_at_mu_zero() -> None:
    """$E_{ST}$ (like $D$) is undefined at `mu == 0`; $G_{ST}$ alone stays defined.

    Mirrors `test_get_equilibrium_predictions_reports_d_as_undefined_at_mu_
    zero`'s own case, one level down: the sweep's own per-point `mu == 0`
    (reachable by sweeping `N`/`d`/`m` while the fixed `mu` field is `0`,
    not only by sweeping `mu` itself, since `_EQUILIBRIUM_SWEEP_DOMAINS`'s
    own `mu` range never reaches exactly `0`).
    """
    result = Api().get_equilibrium_sweep(axis="N", n="450", m="0.001", mu="0", d="20")

    assert result["ok"] is True
    for point in result["points"]:
        assert point["D"] is None
        assert point["E_ST"] is None
        assert point["G_ST"] is not None


def test_get_equilibrium_sweep_rounds_integer_axes() -> None:
    """A swept `N` or `d` is a whole number, never a fractional geometric step."""
    result = Api().get_equilibrium_sweep(
        axis="d", n="450", m="0.001", mu="0.00003", d="20"
    )

    assert result["ok"] is True
    for point in result["points"]:
        assert point["x"] == int(point["x"])


@pytest.mark.parametrize("axis", ["N", "d", "m", "mu"])
def test_get_equilibrium_sweep_carries_every_statistic_on_every_axis(
    axis: str,
) -> None:
    """No statistic is special: all four axes carry the whole prediction set.

    Every Explore prediction is a closed-form function of `(N, m, mu, d)`,
    so every one of them is defined along every one of the four sweep
    axes. The chart's unit-family grouping is a presentation concern; the
    bridge withholds nothing.
    """
    expected = set(equilibrium_numeric_predictions(450, 0.001, 3e-05, 20))

    result = Api().get_equilibrium_sweep(
        axis=axis, n="450", m="0.001", mu="0.00003", d="20"
    )

    assert result["ok"] is True
    assert set(result["series"]) == expected
    for point in result["points"]:
        assert set(point) == expected | {"x"}


def test_get_equilibrium_sweep_matches_the_statistics_functions_directly() -> None:
    """Each swept point equals the underlying formula at that point's own value."""
    result = Api().get_equilibrium_sweep(
        axis="m", n="450", m="0.001", mu="0.00003", d="20"
    )

    assert result["ok"] is True
    for point in result["points"]:
        swept_m = point["x"]
        assert point["D"] == pytest.approx(equilibrium_d(swept_m, 0.00003, 20))
        assert point["H_S"] == pytest.approx(
            equilibrium_heterozygosity_isolated(450, 0.00003)
        )
        assert point["H_T"] == pytest.approx(
            equilibrium_heterozygosity_total(450, swept_m, 0.00003, 20)
        )
        assert point["S_T"] == pytest.approx(
            equilibrium_shannon_entropy_total(450, swept_m, 0.00003, 20)
        )
        assert point["A_T"] == pytest.approx(math.exp(point["S_T"]))
        assert point["identity_recovery_half_life"] == pytest.approx(
            identity_recovery_half_life(450, swept_m)
        )
        assert point["identity_recovery_equilibrium"] == pytest.approx(
            identity_recovery_equilibrium(450, swept_m)
        )


def test_get_equilibrium_sweep_shows_d_flat_across_population_size() -> None:
    """$D$ swept against `N` is a horizontal line -- the project's core claim.

    `equilibrium_d` has no `N` term at all: only the migration-to-mutation
    ratio sets where it settles. Drawing that flat line beside a falling
    $G_{ST}$ is precisely why the sweep carries every statistic rather than
    hiding the ones that do not vary on a given axis.
    """
    result = Api().get_equilibrium_sweep(
        axis="N", n="450", m="0.001", mu="0.00003", d="20"
    )

    assert result["ok"] is True
    predicted_d = {point["D"] for point in result["points"]}
    assert len(predicted_d) == 1
    # G_ST, by contrast, must actually move across the same sweep.
    g_st_values = [point["G_ST"] for point in result["points"]]
    assert min(g_st_values) < max(g_st_values)


@pytest.mark.parametrize("axis", ["d", "mu"])
def test_get_equilibrium_sweep_shows_identity_recovery_flat_off_its_axes(
    axis: str,
) -> None:
    """Whitlock's recovery family depends on `N` and `m` only.

    Swept against deme count or mutation rate it is flat, which states the
    model boundary (zero-mutation, infinite-island) far more plainly than
    a tooltip does.
    """
    result = Api().get_equilibrium_sweep(
        axis=axis, n="450", m="0.001", mu="0.00003", d="20"
    )

    assert result["ok"] is True
    for name in (
        "identity_recovery_rate",
        "identity_recovery_equilibrium",
        "identity_recovery_half_life",
    ):
        assert len({point[name] for point in result["points"]}) == 1


def test_get_equilibrium_sweep_reports_the_nearest_point_to_the_current_value() -> None:
    """`current_index` seeds the scrubber at the committed configuration."""
    result = Api().get_equilibrium_sweep(
        axis="m", n="450", m="0.001", mu="0.00003", d="20"
    )

    assert result["ok"] is True
    index = result["current_index"]
    assert 0 <= index < len(result["points"])
    distances = [abs(point["x"] - result["current"]) for point in result["points"]]
    assert distances[index] == pytest.approx(min(distances))


def test_get_equilibrium_sweep_rejects_an_unknown_axis() -> None:
    """Only the four sweepable field names are accepted."""
    result = Api().get_equilibrium_sweep(
        axis="not-a-field", n="450", m="0.001", mu="0.00003", d="20"
    )

    assert result["ok"] is False
    assert "axis" in result["message"]


def test_get_equilibrium_sweep_rejects_invalid_input() -> None:
    """Bad field values are rejected the same way `get_equilibrium_predictions` does."""
    result = Api().get_equilibrium_sweep(
        axis="m", n="450", m="0.001", mu="0.00003", d="1"
    )

    assert result["ok"] is False
    assert "d" in result["message"]


def test_format_statistic_matches_the_cli_own_format_optional() -> None:
    """`format_statistic` is a direct parallel of `cli._format_optional`."""
    assert format_statistic(None) == "undefined"
    assert format_statistic(0.123456789) == "0.123457"
    assert format_statistic(1.0) == "1"


def test_format_statistic_honors_an_explicit_digits_count() -> None:
    """`digits` overrides the CLI-parity default the test above pins.

    The GUI's own configured precision (`Api._significant_digits`,
    `_DEFAULT_DISPLAY_SIGNIFICANT_DIGITS`) is always passed explicitly
    by a real caller — this is the same rounding a fresh `Api()`
    actually produces for every displayed statistic today.
    """
    assert format_statistic(0.123456789, 3) == "0.123"
    assert format_statistic(None, 3) == "undefined"


def test_effective_allele_summary_matches_the_closed_form_directly() -> None:
    """Both readouts equal `effective_allele_count` applied to $H_S$ / $H_T$."""
    report = {"H_S": 0.6, "H_T": 0.8}

    summary = app_module._effective_allele_summary(report, digits=6)

    assert summary["H_S"] == format_statistic(effective_allele_count(0.6), 6)
    assert summary["H_T"] == format_statistic(effective_allele_count(0.8), 6)


def test_effective_allele_summary_caution_flag_only_above_the_threshold() -> None:
    """`gStCaution` fires only once $H_S$ exceeds the documented cutover."""
    below = app_module._effective_allele_summary({"H_S": 0.5, "H_T": 0.9}, digits=3)
    above = app_module._effective_allele_summary({"H_S": 0.9, "H_T": 0.95}, digits=3)

    assert below["gStCaution"] is False
    assert above["gStCaution"] is True


def _interval(
    mean: float, low: float, high: float, sample_count: int = 5
) -> dict[str, Any]:
    """A minimal `ConfidenceInterval`-shaped mapping for the tests below.

    No `half_width`/`sample_std` keys — `_effective_allele_interval_
    summary`'s own docstring explains why the transform deliberately
    never carries either across; a plain `dict` without them exercises
    exactly the shape that function actually builds.
    """
    return {"mean": mean, "low": low, "high": high, "sample_count": sample_count}


def test_effective_allele_interval_summary_matches_the_closed_form_directly() -> None:
    """`mean`/`low`/`high` each equal `effective_allele_count` applied directly."""
    raw_summary = {
        "H_S": _interval(0.5, 0.4, 0.6),
        "H_T": _interval(0.7, 0.6, 0.8),
    }

    summary = app_module._effective_allele_interval_summary(raw_summary, digits=6)

    assert summary["H_S"]["mean"] == format_statistic(effective_allele_count(0.5), 6)
    assert summary["H_S"]["low"] == format_statistic(effective_allele_count(0.4), 6)
    assert summary["H_S"]["high"] == format_statistic(effective_allele_count(0.6), 6)
    assert summary["H_S"]["sampleCount"] == 5
    assert summary["H_T"]["mean"] == format_statistic(effective_allele_count(0.7), 6)
    # The transform never carries a `ConfidenceInterval`'s own
    # `halfWidth`/`sampleStd` across (an `H`-scale plus-or-minus is not
    # the equivalent `D`-scale one) -- `_interval_payload` omits both
    # wherever `sample_std` is absent from its input, exactly like this
    # transform's own output.
    assert "halfWidth" not in summary["H_S"]
    assert "sampleStd" not in summary["H_S"]


def test_effective_allele_interval_summary_is_empty_for_too_few_replicates() -> None:
    """`{}` in, `{}` out — the same "omitted" stand-in `summary` itself uses."""
    assert app_module._effective_allele_interval_summary({}, digits=3) == {}


def test_effective_allele_interval_summary_clamps_an_out_of_range_edge() -> None:
    """A wide, small-sample interval edge outside `H`'s own `[0, 1)` domain is
    clamped rather than crashing `effective_allele_count`.

    Found live: a real 2-replicate batch's own $H_S$ interval reached a
    `high` at or past `1.0` (`replicate_summary`'s own Student's-t
    interval is symmetric and domain-unaware, the identical "wild band"
    `computeBatchTrajectoryValueDomain`'s own docstring already
    documents for $D$), crashing `_drain_batch_messages`'s own
    background thread before `_clamped_effective_allele_count` existed.
    """
    raw_summary = {
        "H_S": _interval(0.5, -0.4, 1.4),
        "H_T": _interval(0.5, -0.4, 1.4),
    }

    summary = app_module._effective_allele_interval_summary(raw_summary, digits=6)

    # `low` clamped to 0.0, `high` clamped to just under 1.0 -- both
    # transform to a finite, if extreme, number rather than raising.
    assert summary["H_S"]["low"] == format_statistic(effective_allele_count(0.0), 6)
    assert float(summary["H_S"]["high"]) > 1e8


def test_effective_allele_interval_summary_caution_flag_only_above_threshold() -> None:
    """`gStCaution` fires only once $H_S$'s own interval mean exceeds the cutover."""
    below = app_module._effective_allele_interval_summary(
        {"H_S": _interval(0.5, 0.4, 0.6), "H_T": _interval(0.9, 0.8, 0.95)}, digits=3
    )
    above = app_module._effective_allele_interval_summary(
        {"H_S": _interval(0.9, 0.8, 0.95), "H_T": _interval(0.95, 0.9, 0.97)}, digits=3
    )

    assert below["gStCaution"] is False
    assert above["gStCaution"] is True


def test_api_starts_with_the_default_significant_digits() -> None:
    """A fresh `Api()` starts at the GUI's own default, not the CLI's own six."""
    api = Api()

    assert (
        api.get_significant_digits() == app_module._DEFAULT_DISPLAY_SIGNIFICANT_DIGITS
    )


def test_set_significant_digits_changes_what_get_significant_digits_returns() -> None:
    """A valid `digits` value is accepted and immediately reflected back."""
    api = Api()

    result = api.set_significant_digits(5)

    assert result == {"ok": True, "digits": 5}
    assert api.get_significant_digits() == 5


@pytest.mark.parametrize("digits", [0, -1, 18, 100])
def test_set_significant_digits_rejects_values_outside_the_valid_range(
    digits: int,
) -> None:
    """Outside the valid digit range, `set_significant_digits` leaves it unchanged.

    `_MAX_SIGNIFICANT_DIGITS` (17) is not an arbitrary round number: a
    double-precision float carries roughly that many significant
    decimal digits, so anything past it would print noise a real
    `FinalReport` statistic never actually carries.
    """
    api = Api()

    result = api.set_significant_digits(digits)

    assert result["ok"] is False
    assert "message" in result
    assert (
        api.get_significant_digits() == app_module._DEFAULT_DISPLAY_SIGNIFICANT_DIGITS
    )


def test_set_significant_digits_persists_across_a_second_api(tmp_path: Path) -> None:
    """A valid change survives to a second `Api` sharing the same preferences file.

    The real-world shape this proves: quit the app, relaunch it, and
    the View menu's own setting is exactly where it was left --
    `create_window`'s default `Api()` in production always resolves the
    same real `preferences_file_path()` across two separate launches,
    which this test's own two `Api(preferences_path=...)` calls against
    one shared `tmp_path` file stand in for.
    """
    preferences_path = tmp_path / "preferences.json"
    first = Api(preferences_path=preferences_path)

    first.set_significant_digits(8)

    second = Api(preferences_path=preferences_path)
    assert second.get_significant_digits() == 8


def test_set_significant_digits_rejecting_a_value_does_not_persist(
    tmp_path: Path,
) -> None:
    """An out-of-range `digits` value is never written to disk."""
    preferences_path = tmp_path / "preferences.json"
    api = Api(preferences_path=preferences_path)

    api.set_significant_digits(100)

    assert not preferences_path.exists()


def test_api_seeds_significant_digits_from_a_saved_preference(tmp_path: Path) -> None:
    """A fresh `Api` prefers a saved `significant_digits` over the hardcoded default."""
    preferences_path = tmp_path / "preferences.json"
    save_preferences(preferences_path, GuiPreferences(significant_digits=7))

    api = Api(preferences_path=preferences_path)

    assert api.get_significant_digits() == 7


def test_api_starts_with_no_dark_mode_override() -> None:
    """A fresh `Api()` follows the OS by default -- `None`, not a stored `"system"`."""
    assert Api().get_dark_mode_override() is None


@pytest.mark.parametrize("value", ["light", "dark"])
def test_set_dark_mode_override_changes_what_get_dark_mode_override_returns(
    value: str,
) -> None:
    """A valid override is accepted and immediately reflected back."""
    api = Api()

    result = api.set_dark_mode_override(value)

    assert result == {"ok": True, "value": value}
    assert api.get_dark_mode_override() == value


def test_set_dark_mode_override_of_none_returns_to_following_the_os() -> None:
    """Setting `None` after an override clears it back to "follow the OS"."""
    api = Api()
    api.set_dark_mode_override("dark")

    result = api.set_dark_mode_override(None)

    assert result == {"ok": True, "value": None}
    assert api.get_dark_mode_override() is None


def test_set_dark_mode_override_rejects_an_unrecognized_value() -> None:
    """Anything other than "light"/"dark"/`None` is a caller-side bug, not accepted."""
    api = Api()

    result = api.set_dark_mode_override("blue")

    assert result["ok"] is False
    assert "message" in result
    assert api.get_dark_mode_override() is None


def test_set_dark_mode_override_persists_across_a_second_api(tmp_path: Path) -> None:
    """A valid override survives to a second `Api` sharing the same preferences file."""
    preferences_path = tmp_path / "preferences.json"
    first = Api(preferences_path=preferences_path)

    first.set_dark_mode_override("dark")

    second = Api(preferences_path=preferences_path)
    assert second.get_dark_mode_override() == "dark"


def test_api_seeds_dark_mode_override_from_a_saved_preference(tmp_path: Path) -> None:
    """A fresh `Api` prefers a saved `dark_mode_override` over the default."""
    preferences_path = tmp_path / "preferences.json"
    save_preferences(preferences_path, GuiPreferences(dark_mode_override="light"))

    api = Api(preferences_path=preferences_path)

    assert api.get_dark_mode_override() == "light"


def test_api_starts_with_restore_startup_behavior() -> None:
    """A fresh `Api()` preserves the existing restore-on-launch behavior."""
    assert Api().get_startup_behavior() == "restore"


@pytest.mark.parametrize("value", ["restart", "restore"])
def test_set_startup_behavior_changes_what_get_startup_behavior_returns(
    value: str,
) -> None:
    """A valid startup behavior is accepted and immediately reflected back."""
    api = Api()

    result = api.set_startup_behavior(value)

    assert result == {"ok": True, "value": value}
    assert api.get_startup_behavior() == value


def test_set_startup_behavior_rejects_an_unrecognized_value() -> None:
    """Anything other than "restart"/"restore" is a caller-side bug."""
    api = Api()

    result = api.set_startup_behavior("resume")

    assert result["ok"] is False
    assert "message" in result
    assert api.get_startup_behavior() == "restore"


def test_set_startup_behavior_persists_across_a_second_api(tmp_path: Path) -> None:
    """A valid startup behavior survives to a second `Api` instance."""
    preferences_path = tmp_path / "preferences.json"
    first = Api(preferences_path=preferences_path)

    first.set_startup_behavior("restart")

    second = Api(preferences_path=preferences_path)
    assert second.get_startup_behavior() == "restart"


def test_restart_startup_behavior_ignores_a_saved_form(tmp_path: Path) -> None:
    """Restart mode uses starter values even when a valid saved form exists."""
    preferences_path = tmp_path / "preferences.json"
    saved_values = dict(_submittable_starter())
    saved_values["N"] = "999"
    save_preferences(
        preferences_path,
        GuiPreferences(form_values=saved_values, startup_behavior="restart"),
    )

    api = Api(preferences_path=preferences_path)

    assert api.get_initial_form()["N"] == _submittable_starter()["N"]


def test_restore_startup_behavior_uses_a_valid_saved_form(tmp_path: Path) -> None:
    """Restore mode reuses the last valid submitted form."""
    preferences_path = tmp_path / "preferences.json"
    saved_values = dict(_submittable_starter())
    saved_values["N"] = "999"
    save_preferences(
        preferences_path,
        GuiPreferences(form_values=saved_values, startup_behavior="restore"),
    )

    api = Api(preferences_path=preferences_path)

    assert api.get_initial_form()["N"] == "999"


def test_api_starts_with_the_welcome_panel_not_dismissed(tmp_path: Path) -> None:
    """A genuinely first launch (no preferences file at all) has never shown it.

    `test/gui/conftest.py`'s own `_isolate_gui_preferences` autouse fixture
    pre-seeds `welcome_dismissed=True` at the redirected default path (so
    every *other* test in this package is not interrupted by a modal
    dialog it has no reason to expect) -- this test builds its own `Api`
    against a preferences path of its own that genuinely has no file on
    disk, the same way `GuiPreferences`'s own dataclass default proves
    what a real first launch sees, in `test/gui/test_preferences.py`.
    """
    preferences_path = tmp_path / "genuinely-first-launch.json"
    assert Api(preferences_path=preferences_path).get_welcome_dismissed() is False


def test_dismiss_welcome_changes_what_get_welcome_dismissed_returns(
    tmp_path: Path,
) -> None:
    """Dismissing is reflected back immediately, in the same `Api` instance."""
    api = Api(preferences_path=tmp_path / "preferences.json")

    api.dismiss_welcome()

    assert api.get_welcome_dismissed() is True


def test_dismiss_welcome_persists_across_a_second_api(tmp_path: Path) -> None:
    """Dismissal survives to a second `Api` sharing the same preferences file."""
    preferences_path = tmp_path / "preferences.json"
    first = Api(preferences_path=preferences_path)

    first.dismiss_welcome()

    second = Api(preferences_path=preferences_path)
    assert second.get_welcome_dismissed() is True


def test_api_seeds_welcome_dismissed_from_a_saved_preference(tmp_path: Path) -> None:
    """A fresh `Api` prefers a saved `welcome_dismissed` over the default."""
    preferences_path = tmp_path / "preferences.json"
    save_preferences(preferences_path, GuiPreferences(welcome_dismissed=True))

    api = Api(preferences_path=preferences_path)

    assert api.get_welcome_dismissed() is True


def test_get_startup_warnings_is_empty_on_a_clean_or_first_launch(
    tmp_path: Path,
) -> None:
    """No saved preferences file at all is not a warning-worthy event."""
    api = Api(preferences_path=tmp_path / "does-not-exist.json")

    assert api.get_startup_warnings() == []


def test_get_startup_warnings_reports_a_quarantined_file_exactly_once(
    tmp_path: Path,
) -> None:
    """A corrupt preferences file produces one warning, drained on first read.

    `get_startup_warnings` is one-shot (`fim.gui.app.Api.get_startup_
    warnings`'s own docstring) so a page reload never re-shows a warning
    the user already dismissed.
    """
    preferences_path = tmp_path / "preferences.json"
    preferences_path.write_text("{not valid json", encoding="utf-8")

    api = Api(preferences_path=preferences_path)

    first = api.get_startup_warnings()
    assert len(first) == 1
    assert "could not read saved preferences" in first[0]
    assert api.get_startup_warnings() == []


def test_api_starts_with_no_live_deme_pair_selected() -> None:
    """A fresh `Api()` starts with the Progress screen's own selector cleared."""
    api = Api()

    assert api.get_live_deme_pair() is None


def test_set_live_deme_pair_changes_what_get_live_deme_pair_returns() -> None:
    """A selected pair is reflected back immediately."""
    api = Api()

    result = api.set_live_deme_pair(2, 4)

    assert result == {"ok": True}
    assert api.get_live_deme_pair() == (2, 4)


def test_set_live_deme_pair_none_clears_the_selection() -> None:
    """ "Show overview" (`None, None`) clears back to no selection."""
    api = Api()
    api.set_live_deme_pair(2, 4)

    result = api.set_live_deme_pair(None, None)

    assert result == {"ok": True}
    assert api.get_live_deme_pair() is None


def test_open_output_folder_calls_the_injected_opener(tmp_path: Path) -> None:
    """`open_output_folder` reaches the injected opener, never a real one.

    Mirrors the Tk-era `ResultsScreen`'s own `open_folder` injection
    point (`test_results_screen_open_folder_invokes_the_injected_
    opener`), carried into `Api.__init__` unchanged in spirit.
    """
    opened: list[Path] = []
    api = Api(open_folder=opened.append)

    api.open_output_folder(str(tmp_path))

    assert opened == [tmp_path]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("4", 4),
        ("1", 1),
        ("", None),
        ("not-a-number", None),
        ("0", None),
        ("-1", None),
        ("3.5", None),
    ],
)
def test_parse_max_workers(raw: str, expected: int | None) -> None:
    """Only a positive integer parses; everything else falls back to the default.

    The Batch tab's own `max_workers` field has no validation UI of its
    own (it is not a `SimulationParams` field), so a blank or corrupted
    value must fail *silently* to the default, not block the run —
    `None` is that "use `batch_runner.default_max_workers()`" signal.
    """
    assert app_module._parse_max_workers(raw) == expected


@pytest.fixture
def batch_params(tiny_params: SimulationParams) -> SimulationParams:
    """A small, fast three-replicate batch configuration.

    Mirrors `test/gui/test_batch_runner.py`'s own identically-named
    fixture — a direct parallel, not a shared import, per this
    project's established per-test-file fixture convention.
    """
    return replace(tiny_params, n_replicates=3)


@pytest.fixture
def batch_results(batch_params: SimulationParams) -> tuple[RunResult, ...]:
    """Three real, completed replicates — the shape `_batch_done_payload` consumes.

    A real `fim.engine.simulate_params(...)` batch call, not hand-built `RunResult`
    fakes — the same "construct the real thing" precedent `test/gui/
    test_batch_runner.py`'s own fixtures already established for this
    exact scale of batch.

    Passes `run_id=deterministic_run_id(batch_params)` explicitly,
    matching `batch_runner._batch_worker`'s own real call exactly
    (`batch_runner.py`'s own `run_id = deterministic_run_id(params)`
    then `fim(..., run_id=run_id)`): only then does each replicate's
    own `run_id` actually come out as `f"{batch_run_id}-r{index:03}"`
    — `simulate_params()`'s own `run_id is None` branch gives each replicate an
    independent `deterministic_run_id`, unrelated to any batch run_id.
    """
    run_id = deterministic_run_id(batch_params)
    results = engine_fim(
        params=batch_params,
        run_id=run_id,
    )
    assert isinstance(results, tuple)
    return results


def test_batch_done_payload_carries_one_replicate_row_per_result(
    tmp_path: Path,
    batch_params: SimulationParams,
    batch_results: tuple[RunResult, ...],
) -> None:
    """`replicates` rows per result; formatted stats; no `index`/`runId` fields.

    `replicateId` (`result.run_id` verbatim) is the one deliberate
    exception to that "no per-replicate identifier" policy, added after
    this test was first written: multiple replicates legitimately
    converging at the same generation are indistinguishable in the
    table without it (a real, reported gap, not the same "confusing
    run-numbering" concern `index`/`runId` were originally removed
    for -- `webui/screens/run-view-completed.js`'s own `replicateLabel`
    only ever surfaces a compact `#NNN` badge derived from it, never
    the raw id string, and it answers "which of this batch's own
    replicates is this row" rather than any global run-ordering claim).
    """
    # The real batch's own deterministic run_id, not an arbitrary
    # literal: `_batch_done_payload` uses this same value both as the
    # payload's own `"runId"` label and, via `replicate_output_
    # directory`, to recover each replicate's own ordinal from its
    # `run_id` prefix — only the real value both purposes agree with
    # what `batch_results` was actually run under.
    run_id = deterministic_run_id(batch_params)

    payload = app_module._batch_done_payload(
        batch_params, run_id, tmp_path, batch_results
    )

    assert payload["runId"] == run_id
    assert payload["outputDirectory"] == str(tmp_path)
    replicates = payload["replicates"]
    assert isinstance(replicates, list)
    assert len(replicates) == len(batch_results)
    # `index` and `runId` are no longer sent to the client (internal state
    # that added nothing user-facing and raised confusing questions about
    # run numbering).
    for row in replicates:
        assert "index" not in row
        assert "runId" not in row
    for row, result in zip(replicates, batch_results, strict=True):
        assert row["generation"] == result.report["generation"]
        assert row["statistics"]["D"] == format_statistic(result.report["D"])
        expected_directory = replicate_output_directory(tmp_path, run_id, result.run_id)
        assert row["trajectoryPath"] == str(expected_directory / "trajectory.tlog")
        assert row["replicateId"] == result.run_id


def test_batch_done_payload_carries_p0_statistics(
    tmp_path: Path,
    batch_params: SimulationParams,
    batch_results: tuple[RunResult, ...],
) -> None:
    """`p0Statistics` carries the six seeded generation-0 statistics, formatted."""
    run_id = deterministic_run_id(batch_params)

    payload = app_module._batch_done_payload(
        batch_params, run_id, tmp_path, batch_results
    )

    p0 = payload["p0Statistics"]
    assert isinstance(p0, dict)
    assert set(p0) == set(app_module._RESULT_STATISTIC_NAMES)
    # Each value is a pre-formatted string (format_statistic), not a float.
    for name in app_module._RESULT_STATISTIC_NAMES:
        assert isinstance(p0[name], str)


def test_batch_done_payload_carries_the_pooled_scatter_own_allele_count(
    tmp_path: Path,
    batch_params: SimulationParams,
    batch_results: tuple[RunResult, ...],
) -> None:
    """`currentAlleleCount` matches the pooled scatter's own panel exactly.

    Reported botanist follow-up (`alleles` showing a single replicate's
    own founding count while the pooled scatter plainly had many more
    dots): a completed batch's own parameter strip needs the identical
    override a live batch's own progress push and a scalar run already
    get -- overrides `configSummary`'s own founding count with the
    pooled panel's own dots (`_panel_allele_count`), not read from any
    one replicate's own state in isolation.
    """
    run_id = deterministic_run_id(batch_params)

    payload = app_module._batch_done_payload(
        batch_params, run_id, tmp_path, batch_results
    )

    panels = payload["panels"]
    assert isinstance(panels, list)
    assert len(panels) == 1
    assert payload["currentAlleleCount"] == app_module._panel_allele_count(panels[0])


def test_batch_done_payload_summary_matches_replicate_summary(
    tmp_path: Path,
    batch_params: SimulationParams,
    batch_results: tuple[RunResult, ...],
) -> None:
    """`summary`'s own numbers are `replicate_summary`'s, formatted server-side.

    The same "the client never reimplements Python's own display
    formatting" rule every other statistic this bridge sends the page
    already follows.
    """
    run_id = deterministic_run_id(batch_params)

    payload = app_module._batch_done_payload(
        batch_params, run_id, tmp_path, batch_results
    )

    expected = replicate_summary(batch_results)
    summary = payload["summary"]
    assert isinstance(summary, dict)
    assert set(summary) == set(expected)
    for name, interval in expected.items():
        assert summary[name]["mean"] == format_statistic(interval["mean"])
        assert summary[name]["sampleCount"] == interval["sample_count"]
        # The two numbers botanist GUI design doc §7.2 asks the meter's
        # own tooltip for, both present because `replicate_summary`
        # builds symmetric Student's-t intervals
        # (`20260912-claude-sonnet-5-sample-std-dev-tooltip-design.md`,
        # `selby/restricted`).
        assert summary[name]["halfWidth"] == format_statistic(interval["half_width"])
        assert summary[name]["sampleStd"] == format_statistic(interval["sample_std"])


def test_batch_done_payload_effective_alleles_matches_the_interval_transform(
    tmp_path: Path,
    batch_params: SimulationParams,
    batch_results: tuple[RunResult, ...],
) -> None:
    """`effectiveAlleles` is `_effective_allele_interval_summary`'s own
    result, applied to this same batch's own `replicate_summary` — not a
    second, independently computed value.

    The Results card's own batch summary table gained these two rows
    (botanist GUI design doc §7.7) after a real user found them missing
    for `n_replicates` greater than one — until then, the transform
    only ever ran for a scalar run's own single point.
    """
    run_id = deterministic_run_id(batch_params)

    payload = app_module._batch_done_payload(
        batch_params, run_id, tmp_path, batch_results
    )

    default_digits = app_module._FORMAT_STATISTIC_DEFAULT_DIGITS
    expected = app_module._effective_allele_interval_summary(
        replicate_summary(batch_results), digits=default_digits
    )
    assert payload["effectiveAlleles"] == expected
    assert set(expected) == {"H_S", "H_T", "gStCaution"}


def test_batch_done_payload_pools_every_replicate_final_state(
    tmp_path: Path,
    batch_params: SimulationParams,
    batch_results: tuple[RunResult, ...],
) -> None:
    """`panels` is the pooled scatter over every replicate's own final state."""
    run_id = deterministic_run_id(batch_params)

    payload = app_module._batch_done_payload(
        batch_params, run_id, tmp_path, batch_results
    )

    expected = pooled_scatter_panels(
        [result.final_state for result in batch_results], batch_params.d
    )
    assert payload["panels"] == expected


def test_batch_done_payload_pools_literature_visuals(
    tmp_path: Path,
    batch_params: SimulationParams,
    batch_results: tuple[RunResult, ...],
) -> None:
    """`literatureVisuals` is pooled over every replicate's own final state.

    A real, reported gap: a completed batch's own run view used to
    carry no `literatureVisuals` key at all, so the Allele composition/
    Allele-frequency spectrum supplemental panels stayed hidden for any
    batch, scalar and batch runs otherwise being the same underlying
    abstraction regardless of how many replicates make up the set —
    `webui/screens/run-view-initial.js`'s own `renderSupplementalPanels`
    was already purely data-driven (`!visuals`/`!visuals.
    alleleComposition`), never `isBatch`-gated; the gap was entirely
    that this payload never sent the data in the first place, the exact
    same pooling `panels`, just above, already applies to the scatter
    panel.
    """
    run_id = deterministic_run_id(batch_params)

    payload = app_module._batch_done_payload(
        batch_params, run_id, tmp_path, batch_results
    )

    expected = pooled_literature_visual_payload(
        [result.final_state for result in batch_results], batch_params
    )
    assert payload["literatureVisuals"] == expected
    assert payload["literatureVisuals"]["alleleComposition"] is not None
    assert payload["literatureVisuals"]["frequencySpectrum"] is not None


def test_batch_done_payload_honors_an_explicit_digits_count(
    tmp_path: Path,
    batch_params: SimulationParams,
    batch_results: tuple[RunResult, ...],
) -> None:
    """`digits`, `_start_batch_run`'s own snapshot of `Api._significant_digits`,
    reaches every formatted statistic in both `replicates` and `summary` —
    not only the bare-call default the tests above exercise.
    """
    run_id = deterministic_run_id(batch_params)

    payload = app_module._batch_done_payload(
        batch_params, run_id, tmp_path, batch_results, 2
    )

    replicates = payload["replicates"]
    assert isinstance(replicates, list)
    for row, result in zip(replicates, batch_results, strict=True):
        assert row["statistics"]["D"] == format_statistic(result.report["D"], 2)
    expected_summary = replicate_summary(batch_results)
    summary = payload["summary"]
    assert isinstance(summary, dict)
    for name, interval in expected_summary.items():
        assert summary[name]["mean"] == format_statistic(interval["mean"], 2)


def test_open_batch_matches_a_live_batchs_own_done_payload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reopening a real, persisted batch reproduces `_batch_done_payload`'s
    own shape.

    `20260919-claude-sonnet-5-unified-batch-and-study-results-reopen-
    design.md` (`selby/restricted`), §1: every field is rebuilt from
    disk (`reanalyze_trajectory` per replicate), not from any live
    `RunResult` -- confirmed here by comparing against the *real*
    on-disk artifacts a real `fim run` batch actually wrote, not
    against a second, independently constructed expectation that could
    drift from what the CLI truly persists.
    """
    results = _use_isolated_results_directory(tmp_path, monkeypatch)
    output_directory = _write_run_under(results, "batch-a", n_replicates=3)

    result = Api().open_batch(str(output_directory))

    assert result["ok"] is True
    assert result["outputDirectory"] == str(output_directory)
    replicates = result["replicates"]
    assert isinstance(replicates, list)
    assert len(replicates) == 3
    for row in replicates:
        assert isinstance(row["replicateId"], str)
        assert set(row["statistics"]) >= {"D", "G_ST", "E_ST"}
    summary = result["summary"]
    assert isinstance(summary, dict)
    assert "D" in summary
    assert summary["D"]["sampleCount"] == 3
    # How the batch was set to stop, for the results messages: the replicates
    # published, the configured cap, and the statistics the rule watches.
    batch = result["batch"]
    assert batch["replicates"] == 3
    assert batch["cap"] == 3
    assert batch["method"] == "interval"
    assert batch["statistics"] == ["D", "G_ST"]
    p0 = result["p0Statistics"]
    assert isinstance(p0, dict)
    assert set(p0) == set(app_module._RESULT_STATISTIC_NAMES)
    assert isinstance(result["panels"], list)
    assert len(result["panels"]) > 0
    # Pooled histories are never persisted -- they are recomputed from
    # each replicate's own stored states (`replicate_convergence_
    # history`), because without them a reopened batch had no
    # trajectory curve at all and the Run card dropped the graph from
    # its selector outright.
    histories = result["pooledConvergenceHistories"]
    assert isinstance(histories, dict)
    assert set(histories) >= {"D", "G_ST", "H_S", "H_T"}
    for points in histories.values():
        assert points
        for point in points:
            assert set(point) == {
                "generation",
                "mean",
                "low",
                "high",
                "sampleCount",
            }


def test_open_batch_reports_a_missing_manifest(tmp_path: Path) -> None:
    """A directory naming no batch manifest is a clean failure, not a crash."""
    empty_directory = tmp_path / "not-a-batch"
    empty_directory.mkdir()

    result = Api().open_batch(str(empty_directory))

    assert result["ok"] is False
    assert "message" in result


def test_open_batch_reports_a_tampered_replicate_trajectory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A single replicate's own edited trajectory fails the whole reopen,
    matching `open_run`'s own integrity-check precedent for a scalar run."""
    results = _use_isolated_results_directory(tmp_path, monkeypatch)
    output_directory = _write_run_under(results, "batch-a", n_replicates=2)
    first_replicate = sorted(output_directory.glob("replicate-*"))[0]
    trajectory_path = first_replicate / "trajectory.tlog"
    tampered = bytearray(trajectory_path.read_bytes())
    tampered[len(tampered) // 2] ^= 0x01
    trajectory_path.write_bytes(bytes(tampered))

    result = Api().open_batch(str(output_directory))

    assert result["ok"] is False
    assert "message" in result


def test_open_study_pools_a_homogeneous_studys_own_scalar_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two same-configuration runs in a Study pool with no mismatch note.

    `20260919-claude-sonnet-5-unified-batch-and-study-results-reopen-
    design.md` (`selby/restricted`), §2.
    """
    results = _use_isolated_results_directory(tmp_path, monkeypatch)
    api = Api()
    study_id = api.create_study("Ring sweep")["studyId"]
    _write_run_under(results, "run-a", seed=1, study_id=study_id)
    _write_run_under(results, "run-b", seed=2, study_id=study_id)

    result = api.open_study(study_id)

    assert result["ok"] is True
    assert "parameterMismatches" not in result
    summary = result["summary"]
    assert isinstance(summary, dict)
    assert summary["D"]["sampleCount"] == 2
    assert len(result["replicates"]) == 2


def test_open_study_flattens_a_batch_members_own_replicates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A batch member contributes each of its own replicates individually,
    not one already-pooled point."""
    results = _use_isolated_results_directory(tmp_path, monkeypatch)
    api = Api()
    study_id = api.create_study("Ring sweep")["studyId"]
    _write_run_under(results, "run-a", seed=1, study_id=study_id)
    _write_run_under(results, "batch-a", n_replicates=3, study_id=study_id)

    result = api.open_study(study_id)

    assert result["ok"] is True
    assert len(result["replicates"]) == 4
    assert result["summary"]["D"]["sampleCount"] == 4


def test_open_study_pools_regardless_of_a_mismatched_parameter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A mismatched `d` across members is warned about, never refused.

    Project owner's own resolution: there are legitimate reasons to
    intentionally pool runs in the same parameter neighborhood, so this
    is a check/suggestion, not a gate.
    """
    results = _use_isolated_results_directory(tmp_path, monkeypatch)
    api = Api()
    study_id = api.create_study("Ring sweep")["studyId"]
    _write_run_under(results, "run-a", seed=1, d=2, study_id=study_id)
    _write_run_under(results, "run-b", seed=2, d=4, study_id=study_id)

    result = api.open_study(study_id)

    assert result["ok"] is True
    assert result["summary"]["D"]["sampleCount"] == 2
    mismatches = result["parameterMismatches"]
    assert set(mismatches["d"]) == {"2", "4"}
    # A field every member actually agrees on is never listed.
    assert "mu" not in mismatches


def test_open_study_reports_an_unknown_study(tmp_path: Path) -> None:
    """Reopening a nonexistent Study is a clean failure, not a crash."""
    result = Api().open_study("study-ffffffff")

    assert result["ok"] is False
    assert "message" in result


def test_open_study_reports_no_readable_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An existing, empty Study cannot be pooled -- named explicitly, not a
    silent empty success."""
    _use_isolated_results_directory(tmp_path, monkeypatch)
    api = Api()
    study_id = api.create_study("Empty study")["studyId"]

    result = api.open_study(study_id)

    assert result["ok"] is False
    assert "message" in result


class _FakeWindow:
    """A `webview.Window` stand-in exposing only `evaluate_js`.

    `_push_batch_progress`'s only "window" dependency is calling
    `.evaluate_js(script)` — this lets its own real file-reading logic
    (sidecar discovery, `read_live_state`, `pooled_scatter_panels`) be
    exercised directly, against real files under `tmp_path`, with no
    real `pywebview` window and no `gui` marker needed at all.
    """

    def __init__(self) -> None:
        self.scripts: list[str] = []

    def evaluate_js(self, script: str) -> None:
        self.scripts.append(script)


def _one_call_payload(window: _FakeWindow, function_name: str) -> dict[str, object]:
    """Extract and parse the one `function_name` call's own JSON argument.

    Every `_drain_run_messages`/`_push_batch_progress` push now rides
    alongside its own addressed `fim.onJobEvent` companion (`_push_job_
    event`, commit A5) -- `window.scripts` therefore no longer holds
    exactly one entry overall, so this picks out the one call matching
    `function_name` specifically, tolerating whatever else landed
    beside it.
    """
    prefix = f"fim.{function_name}("
    matches = [script for script in window.scripts if script.startswith(prefix)]
    assert len(matches) == 1
    script = matches[0]
    assert script.endswith(")")
    result: dict[str, object] = json.loads(script[len(prefix) : -1])
    return result


# A fixed job id and a fresh `JobAdmission` for every direct `_drain_run_
# messages`/`_push_batch_progress` call below -- these functions now
# require both (commit A5), but no test here exercises the addressed
# channel's own sequencing; `job_admission.next_sequence` is never
# otherwise read, so one id, claimed by nothing, is enough.
_TEST_JOB_ID = "test-job"


def test_push_batch_progress_pushes_a_pooled_scatter_from_real_sidecars(
    tmp_path: Path,
    tiny_params: SimulationParams,
) -> None:
    """Reads whichever replicates have reported so far; skips the rest silently.

    Writes one replicate's own real `.progress` sidecar and
    `trajectory.tlog`, in exactly the file layout `LiveProgressStore`
    itself produces (`fim.gui.batch_runner._replicate_store_factory`'s
    own construction, mirrored here directly) — the second replicate's
    directory is never created at all, the "has not started yet" case
    `_push_batch_progress`'s own docstring names as normal, not an
    error.
    """
    params = replace(tiny_params, n_replicates=2)
    run_id = "batch-run-1"
    replicate_run_id = f"{run_id}-r001"
    directory = replicate_output_directory(tmp_path, run_id, replicate_run_id)
    directory.mkdir(parents=True)
    store = LiveProgressStore(
        BinaryLogStore(
            directory / "trajectory.tlog", background=False, block_generations=1
        ),
        progress_path=directory / ".progress",
        cancel_path=tmp_path / "cancel",
    )
    state = ModelState(
        loci=(LocusSpec(1, 200),),
        frequencies=(
            ({AlleleId(0): 0.5, AlleleId(1): 0.5},),
            ({AlleleId(0): 0.25, AlleleId(1): 0.75},),
        ),
    )
    store.write_generation(replicate_run_id, 0, state.to_rows(replicate_run_id))
    window = _FakeWindow()

    publisher = Publisher()
    app_module._push_batch_progress(
        window,
        params,
        run_id,
        tmp_path,
        publisher=publisher,
        job_admission=jobs_module.JobAdmission(),
        job_id=_TEST_JOB_ID,
    )
    assert publisher.stop(COMPLETION_BACKSTOP_SECONDS) is True

    payload = _one_call_payload(window, "onBatchProgress")
    assert payload["replicateCount"] == 2
    assert payload["reportedReplicateCount"] == 1
    assert payload["maxGenerations"] == params.max_generations
    panels = payload["panels"]
    assert isinstance(panels, list)
    assert len(panels) == 1
    points = panels[0]["points"]
    assert isinstance(points, list)
    assert len(points) == 2
    # The parameter strip's own `alleles` slot: the pooled panel's own
    # two dots, neither at the origin -- `_panel_allele_count`'s own
    # docstring, exercised here through the real batch-progress push
    # rather than directly against a hand-built panel.
    assert payload["currentAlleleCount"] == 2
    # `reports_summary` needs at least two reporting replicates to
    # define any interval — one reporting replicate summarizes to
    # nothing yet, not an error (see `reports_summary`'s own docstring).
    assert payload["statistics"] == {}
    literature_visuals = payload["literatureVisuals"]
    assert isinstance(literature_visuals, dict)
    assert literature_visuals["alleleComposition"] is not None
    assert literature_visuals["frequencySpectrum"] is not None


def test_summary_batch_progress_uses_sidecars_without_reading_trajectories(
    tmp_path: Path,
    tiny_params: SimulationParams,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Summary polling reports sidecar progress without opening a trajectory."""
    params = replace(tiny_params, n_replicates=2)
    run_id = "batch-summary"
    replicate_run_id = f"{run_id}-r001"
    directory = replicate_output_directory(tmp_path, run_id, replicate_run_id)
    directory.mkdir(parents=True)
    store = LiveProgressStore(
        BinaryLogStore(
            directory / "trajectory.tlog", background=False, block_generations=1
        ),
        progress_path=directory / ".progress",
        cancel_path=tmp_path / "cancel",
    )
    state = ModelState(
        loci=(LocusSpec(1, 200),),
        frequencies=(
            ({AlleleId(0): 0.5, AlleleId(1): 0.5},),
            ({AlleleId(0): 0.25, AlleleId(1): 0.75},),
        ),
        generation=7,
    )
    store.write_generation(replicate_run_id, 7, state.to_rows(replicate_run_id))
    store.close()

    def fail_on_trajectory_read(*args: object, **kwargs: object) -> None:
        raise AssertionError("summary polling must not read trajectory logs")

    monkeypatch.setattr(app_module, "read_live_state", fail_on_trajectory_read)
    window = _FakeWindow()
    publisher = Publisher()
    app_module._push_batch_progress(
        window,
        params,
        run_id,
        tmp_path,
        publisher=publisher,
        job_admission=jobs_module.JobAdmission(),
        job_id=_TEST_JOB_ID,
        view_level=lambda: "summary",
    )
    assert publisher.stop(COMPLETION_BACKSTOP_SECONDS) is True

    payload = _one_call_payload(window, "onBatchProgress")
    assert payload == {
        "state": "running",
        "replicateCount": 2,
        "reportedReplicateCount": 1,
        "maxGenerations": params.max_generations,
        "statistics": {},
        "meanReportedGeneration": 7,
    }


def test_push_batch_progress_includes_a_generation_zero_baseline(
    tmp_path: Path,
    tiny_params: SimulationParams,
) -> None:
    """`initialStatistics` reflects generation 0, even once replicates move on.

    Batch trajectory panel design `20260912-claude-sonnet-5-batch-
    trajectory-panel-design.md` (`selby/restricted`), follow-up:
    without this, the live trajectory panel's own x-axis could only
    ever start wherever the *first* two-or-more-replicates tick
    happened to land -- plausibly well past generation 0 for a batch
    that already outran a poll interval or two before this function
    first got to look. Two replicates each write generation 0, then
    advance to generation 2 -- `trajectory.tlog` is append-only, so
    generation 0's own rows stay readable even after later ones are
    written (`read_live_state`'s own docstring), and this call reads
    them via a fresh, real file read, the same as it reads the current
    generation.
    """
    params = replace(tiny_params, n_replicates=2)
    run_id = "batch-run-1"
    gen0_state = ModelState(
        loci=(LocusSpec(1, 200),),
        frequencies=(
            ({AlleleId(0): 0.5, AlleleId(1): 0.5},),
            ({AlleleId(0): 0.5, AlleleId(1): 0.5},),
        ),
    )
    # Distinct from `gen0_state` so `initialStatistics` (generation 0)
    # and `statistics` (generation 2, this tick's own current state)
    # are provably not the same computation reused twice.
    gen2_state = ModelState(
        loci=(LocusSpec(1, 200),),
        frequencies=(
            ({AlleleId(0): 0.9, AlleleId(1): 0.1},),
            ({AlleleId(0): 0.1, AlleleId(1): 0.9},),
        ),
        generation=2,
    )
    for index in (1, 2):
        replicate_run_id = f"{run_id}-r{index:03}"
        directory = replicate_output_directory(tmp_path, run_id, replicate_run_id)
        directory.mkdir(parents=True)
        store = LiveProgressStore(
            BinaryLogStore(
                directory / "trajectory.tlog", background=False, block_generations=1
            ),
            progress_path=directory / ".progress",
            cancel_path=tmp_path / "cancel",
        )
        store.write_generation(
            replicate_run_id, 0, gen0_state.to_rows(replicate_run_id)
        )
        store.write_generation(
            replicate_run_id, 2, gen2_state.to_rows(replicate_run_id)
        )
    window = _FakeWindow()

    publisher = Publisher()
    app_module._push_batch_progress(
        window,
        params,
        run_id,
        tmp_path,
        publisher=publisher,
        job_admission=jobs_module.JobAdmission(),
        job_id=_TEST_JOB_ID,
    )
    assert publisher.stop(COMPLETION_BACKSTOP_SECONDS) is True

    payload = _one_call_payload(window, "onBatchProgress")
    assert payload["meanReportedGeneration"] == 2
    initial_statistics = payload["initialStatistics"]
    assert isinstance(initial_statistics, dict)
    # Both replicates share the identical generation-0 state (an exact
    # 0.5/0.5 split at both loci), so `D`'s own generation-0 mean is
    # exactly 0 -- distinct from generation 2's own real spread, proof
    # this is genuinely computed from generation 0, not the current
    # tick's own `statistics` handed back under a second name.
    assert initial_statistics["D"]["mean"] == "0"
    statistics = payload["statistics"]
    assert isinstance(statistics, dict)
    assert statistics["D"]["mean"] != initial_statistics["D"]["mean"]


def test_push_batch_progress_reports_nothing_before_any_replicate_starts(
    tmp_path: Path,
    tiny_params: SimulationParams,
) -> None:
    """No sidecar anywhere yet still pushes a well-formed, empty progress payload."""
    params = replace(tiny_params, n_replicates=2)
    window = _FakeWindow()

    publisher = Publisher()
    app_module._push_batch_progress(
        window,
        params,
        "batch-run-1",
        tmp_path,
        publisher=publisher,
        job_admission=jobs_module.JobAdmission(),
        job_id=_TEST_JOB_ID,
    )
    assert publisher.stop(COMPLETION_BACKSTOP_SECONDS) is True

    payload = _one_call_payload(window, "onBatchProgress")
    assert payload["replicateCount"] == 2
    assert payload["reportedReplicateCount"] == 0
    assert payload["maxGenerations"] == params.max_generations
    assert payload["panels"] == []
    assert "literatureVisuals" not in payload


def test_push_batch_progress_includes_a_live_deme_pair_panel_when_selected(
    tmp_path: Path,
    tiny_params: SimulationParams,
) -> None:
    """The Progress screen's own live selector reaches a real batch's own push.

    Same real sidecar/trajectory setup as `test_push_batch_progress_
    pushes_a_pooled_scatter_from_real_sidecars` above, plus a
    `live_deme_pair` that always returns one pair — the same bound-
    method shape `Api.get_live_deme_pair` gives a real background
    thread, here a plain `lambda` standing in for it.
    """
    params = replace(tiny_params, n_replicates=2)
    run_id = "batch-run-1"
    replicate_run_id = f"{run_id}-r001"
    directory = replicate_output_directory(tmp_path, run_id, replicate_run_id)
    directory.mkdir(parents=True)
    store = LiveProgressStore(
        BinaryLogStore(
            directory / "trajectory.tlog", background=False, block_generations=1
        ),
        progress_path=directory / ".progress",
        cancel_path=tmp_path / "cancel",
    )
    state = ModelState(
        loci=(LocusSpec(1, 200),),
        frequencies=(
            ({AlleleId(0): 0.5, AlleleId(1): 0.5},),
            ({AlleleId(0): 0.25, AlleleId(1): 0.75},),
        ),
    )
    store.write_generation(replicate_run_id, 0, state.to_rows(replicate_run_id))
    window = _FakeWindow()

    publisher = Publisher()
    app_module._push_batch_progress(
        window,
        params,
        run_id,
        tmp_path,
        lambda: (1, 2),
        publisher=publisher,
        job_admission=jobs_module.JobAdmission(),
        job_id=_TEST_JOB_ID,
    )
    assert publisher.stop(COMPLETION_BACKSTOP_SECONDS) is True

    payload = _one_call_payload(window, "onBatchProgress")
    pair_panel = payload["pairPanel"]
    assert isinstance(pair_panel, dict)
    assert pair_panel["x_label"] == "Deme 1"
    assert pair_panel["y_label"] == "Deme 2"


def test_drain_run_messages_includes_a_live_deme_pair_panel_when_selected() -> None:
    """A `"progress"` push includes `pairPanel` once a live pair is selected.

    No test calls `_drain_run_messages` directly elsewhere in this file
    (its own docstring already notes why: production reaches it from a
    run worker's own thread) — this is the first, added
    specifically to prove the new `live_deme_pair` parameter without
    needing a real background thread or a `gui` marker.
    """
    state = ModelState(
        loci=(LocusSpec(1, 200),),
        frequencies=(
            ({AlleleId(0): 0.5, AlleleId(1): 0.5},),
            ({AlleleId(0): 0.25, AlleleId(1): 0.75},),
            ({AlleleId(0): 0.1, AlleleId(1): 0.9},),
        ),
    )
    points = frequency_points(state)
    params = SimulationParams(
        gene_copies=20,
        m=0.1,
        mu=0.01,
        d=3,
        seed=20260814,
        loci=(LocusSpec(1, 200),),
        precision=1.0,
        max_generations=10,
        n_replicates=1,
        stop_batch_early=False,
    )
    report = report_for_state(
        state, params, run_id="run-1", converged=False, reason="in progress"
    )
    visuals: dict[str, Any] = {
        "alleleComposition": {"demes": []},
        "frequencySpectrum": {"bins": []},
    }
    message_queue: queue.Queue[runner_module.RunMessage] = queue.Queue()
    message_queue.put(("progress", 3, [], points, report, visuals, state))
    # A terminal message right behind it: `_drain_run_messages`'s own
    # `while True` loop only returns once it sees one, and this test
    # cares only about the "progress" push's own first `evaluate_js`
    # call, not about how the (here, arbitrary) run actually ends.
    message_queue.put(("cancelled", 3))
    window = _FakeWindow()

    publisher = Publisher()
    app_module._drain_run_messages(
        window,
        message_queue,
        max_generations=10,
        deme_count=3,
        output_directory=Path("/unused"),
        live_deme_pair=lambda: (1, 3),
        publisher=publisher,
        job_admission=jobs_module.JobAdmission(),
        job_id=_TEST_JOB_ID,
    )
    assert publisher.stop(COMPLETION_BACKSTOP_SECONDS) is True

    progress_payload = json.loads(window.scripts[0][len("fim.onRunProgress(") : -1])
    pair_panel = progress_payload["pairPanel"]
    assert pair_panel["x_label"] == "Deme 1"
    assert pair_panel["y_label"] == "Deme 3"
    assert progress_payload["literatureVisuals"] == visuals


def test_drain_run_messages_keeps_summary_progress_payload_compact() -> None:
    """A summary `"progress"` push omits visualization and pair data."""
    state = ModelState(
        loci=(LocusSpec(1, 200),),
        frequencies=(
            ({AlleleId(0): 0.5, AlleleId(1): 0.5},),
            ({AlleleId(0): 0.25, AlleleId(1): 0.75},),
        ),
    )
    params = SimulationParams(
        gene_copies=20,
        m=0.1,
        mu=0.01,
        d=2,
        seed=20260814,
        loci=(LocusSpec(1, 200),),
        precision=1.0,
        max_generations=10,
        n_replicates=1,
        stop_batch_early=False,
    )
    message_queue: queue.Queue[runner_module.RunMessage] = queue.Queue()
    message_queue.put(
        runner_module.progress_message(
            state,
            3,
            params,
            run_id="run-1",
            view_level="summary",
        )
    )
    message_queue.put(("cancelled", 3))
    window = _FakeWindow()
    publisher = Publisher()

    app_module._drain_run_messages(
        window,
        message_queue,
        max_generations=10,
        deme_count=2,
        output_directory=Path("/unused"),
        live_deme_pair=lambda: (1, 2),
        publisher=publisher,
        job_admission=jobs_module.JobAdmission(),
        job_id=_TEST_JOB_ID,
    )
    assert publisher.stop(COMPLETION_BACKSTOP_SECONDS) is True

    progress_payload = json.loads(window.scripts[0][len("fim.onRunProgress(") : -1])
    assert progress_payload["state"] == "running"
    assert progress_payload["generation"] == 3
    assert progress_payload["statistics"]
    assert not {
        "panels",
        "literatureVisuals",
        "pairPanel",
        "pairStatistics",
    }.intersection(progress_payload)


@pytest.mark.parametrize("view_level", ["full", "summary"])
def test_drain_run_messages_reports_the_current_allele_count_when_panels_ride(
    view_level: str,
) -> None:
    """A `"full"` `"progress"` push carries the live panel's own dot count.

    Reported botanist follow-up: the parameter strip's own `alleles`
    slot used to show only the run's founding count, unchanged for its
    whole life — wrong once any generation has actually run, since
    alleles are minted and retired along the way. `currentAlleleCount`
    rides a `"progress"` push alongside its own first panel, computed
    from that panel's own dots (`_panel_allele_count`) the identical way
    the scatter plot itself reads them — present only at `"full"` view
    level, since a `"summary"` tick carries no panel to read at all;
    `writeParameterStripSlots`' own "a missing key leaves that slot's
    text in place" contract means the strip simply keeps its last-known
    count on a summary tick, rather than this needing a panel-less
    computation of its own.
    """
    state = ModelState(
        loci=(LocusSpec(1, 200),),
        frequencies=(
            ({AlleleId(0): 0.5, AlleleId(1): 0.5},),
            ({AlleleId(1): 0.25, AlleleId(2): 0.75},),
        ),
    )
    params = SimulationParams(
        gene_copies=20,
        m=0.1,
        mu=0.01,
        d=2,
        seed=20260814,
        loci=(LocusSpec(1, 200),),
        precision=1.0,
        max_generations=10,
        n_replicates=1,
        stop_batch_early=False,
    )
    message_queue: queue.Queue[runner_module.RunMessage] = queue.Queue()
    message_queue.put(
        runner_module.progress_message(
            state,
            3,
            params,
            run_id="run-1",
            view_level=cast("Literal['full', 'summary']", view_level),
        )
    )
    message_queue.put(("cancelled", 3))
    window = _FakeWindow()
    publisher = Publisher()

    app_module._drain_run_messages(
        window,
        message_queue,
        max_generations=10,
        deme_count=2,
        output_directory=Path("/unused"),
        live_deme_pair=lambda: (1, 2),
        publisher=publisher,
        job_admission=jobs_module.JobAdmission(),
        job_id=_TEST_JOB_ID,
    )
    assert publisher.stop(COMPLETION_BACKSTOP_SECONDS) is True

    progress_payload = _one_call_payload(window, "onRunProgress")
    if view_level == "summary":
        assert "currentAlleleCount" not in progress_payload
        return
    # Points at (0.5, 0.0), (0.5, 0.25), (0.0, 0.75) -- three dots, none
    # at the origin: `test_panel_allele_count_excludes_the_origin_pile`'s
    # own identical rule.
    assert progress_payload["currentAlleleCount"] == 3


def test_statistics_catalog_starts_on_the_catalog_defaults(tmp_path: Path) -> None:
    """A fresh install shows the catalog's defaults and sends every entry."""
    result = Api(
        preferences_path=tmp_path / "preferences.json"
    ).get_statistics_catalog()
    assert result["shown"] == list(default_shown_keys())
    assert result["defaultShown"] == list(default_shown_keys())
    assert [row["key"] for row in result["statistics"]] == [e.key for e in CATALOG]


def test_set_shown_statistics_persists_filters_and_resets(tmp_path: Path) -> None:
    """Unknown keys are dropped, order follows the catalog, `None` resets."""
    path = tmp_path / "preferences.json"
    api = Api(preferences_path=path)
    assert api.set_shown_statistics(["NEI_D_PAIR_ARITH", "NOPE", "D"]) == {
        "ok": True,
        "shown": ["D", "NEI_D_PAIR_ARITH"],
    }
    assert Api(preferences_path=path).get_statistics_catalog()["shown"] == [
        "D",
        "NEI_D_PAIR_ARITH",
    ]
    assert api.set_shown_statistics(None)["shown"] == list(default_shown_keys())


def _submitted_track_expensive_statistics(api: Api, carried: str) -> bool:
    """Return the `track_expensive_statistics` a submission would run with.

    `carried` is the value a restored form, preset or loaded file brought
    in; the merge must replace it with what Settings implies.
    """
    values = {**api.get_starter_form(), "track_expensive_statistics": carried}
    params = SimulationParams.from_mapping(
        form_values_to_payload(api._merge_default_run_settings(values))
    )
    return params.track_expensive_statistics


def test_a_fresh_install_shows_no_expensive_statistic_and_tracks_none(
    tmp_path: Path,
) -> None:
    """Default Settings: the five expensive statistics are hidden and off.

    A carried-in `true` (an old restored form, a loaded YAML file) does
    not survive: Settings decides.
    """
    api = Api(preferences_path=tmp_path / "preferences.json")
    shown = api.get_statistics_catalog()["shown"]

    assert not set(shown) & set(history_keys("opt_in"))
    assert _submitted_track_expensive_statistics(api, "true") is False
    assert _submitted_track_expensive_statistics(api, "false") is False


@pytest.mark.parametrize("key", history_keys("opt_in"))
def test_showing_any_expensive_statistic_tracks_them_for_every_submission(
    tmp_path: Path, key: str
) -> None:
    """Showing one expensive statistic turns tracking on; hiding all turns it off."""
    api = Api(preferences_path=tmp_path / "preferences.json")

    api.set_shown_statistics(["D", key])
    assert _submitted_track_expensive_statistics(api, "false") is True

    api.set_shown_statistics(["D", "G_ST", "NEI_D_ALL_ARITH"])
    assert _submitted_track_expensive_statistics(api, "true") is False


def test_saved_yaml_records_the_settings_derived_tracking(tmp_path: Path) -> None:
    """A YAML file saved from the app reproduces the run the app would make.

    `save_yaml` goes through the same merge, so `fim run` on the file
    tracks exactly what the desktop run did.
    """
    api = Api(preferences_path=tmp_path / "preferences.json")
    api.set_shown_statistics(["D", "E_ST"])
    merged = api._merge_default_run_settings(api.get_starter_form())

    assert merged["track_expensive_statistics"] == "true"


def test_set_pairwise_max_demes_validates_and_persists(tmp_path: Path) -> None:
    """A positive integer is saved; anything else is refused."""
    path = tmp_path / "preferences.json"
    api = Api(preferences_path=path)
    assert api.get_pairwise_max_demes() == DEFAULT_PAIRWISE_MAX_DEMES
    assert api.set_pairwise_max_demes(64) == {"ok": True, "value": 64}
    assert Api(preferences_path=path).get_pairwise_max_demes() == 64
    for bad in (0, -3, True, 2.5):
        assert api.set_pairwise_max_demes(bad)["ok"] is False  # type: ignore[arg-type]


def test_background_work_settings_persist_and_apply_to_new_jobs_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Admitted jobs retain priority while saved settings affect later jobs."""
    path = tmp_path / "preferences.json"
    monkeypatch.setattr(jobs_module, "usable_core_count", lambda: 5)
    api = Api(preferences_path=path)

    assert api.get_background_work_settings() == {
        "runPriority": "lower",
        "reserveMode": "cores",
        "reserveValue": 0,
        "usableCores": 5,
        "reservedCores": 0,
        "workerBudget": 5,
        "memoryReserveMode": "auto",
        "memoryReserveValue": 0,
    }
    first, refusal = api._admit_run()
    assert refusal is None
    assert first is not None

    updated = api.set_background_work_settings("lowest", "percent", 34, "gib", 3)

    assert updated == {
        "ok": True,
        "runPriority": "lowest",
        "reserveMode": "percent",
        "reserveValue": 34,
        "usableCores": 5,
        "reservedCores": 2,
        "workerBudget": 3,
        "memoryReserveMode": "gib",
        "memoryReserveValue": 3,
    }
    assert first.priority == "lower"
    api._release_run_claim(first.job_id)

    second, refusal = api._admit_run()
    assert refusal is None
    assert second is not None
    assert second.priority == "lowest"
    assert second.cores <= updated["workerBudget"]
    assert Api(preferences_path=path).get_background_work_settings() == {
        key: value for key, value in updated.items() if key != "ok"
    }

    for bad in (
        ("urgent", "cores", 0),
        ("lower", "cores", -1),
        ("lower", "percent", 101),
        ("lower", "invalid", 0),
        ("lower", "cores", 0, "percent", 101),
    ):
        result = api.set_background_work_settings(*bad)
        assert result["ok"] is False


@pytest.mark.parametrize(
    ("available_bytes", "warning"),
    [
        (2 * jobs_module.GIB_BYTES + 1, False),
        (2 * jobs_module.GIB_BYTES, False),
        (2 * jobs_module.GIB_BYTES - 1, True),
    ],
)
def test_memory_status_warns_only_below_the_reserve(
    available_bytes: int,
    warning: bool,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The warning boundary is strict and names every active job."""
    api = Api(preferences_path=tmp_path / "preferences.json")
    first, _ = api._jobs.admit("run", 1, 2)
    second, _ = api._jobs.admit("sweep", 1, 2)
    assert first is not None
    assert second is not None
    first.display_name = "Long run"
    second.display_name = "Migration sweep"
    monkeypatch.setattr(
        jobs_module,
        "read_memory",
        lambda: jobs_module.MemoryReading(16 * jobs_module.GIB_BYTES, available_bytes),
    )

    status = api.get_memory_status()

    assert status["ok"] is True
    assert status["warning"] is warning
    assert status["jobs"] == (
        [
            {"jobId": first.job_id, "name": "Long run", "kind": "run"},
            {"jobId": second.job_id, "name": "Migration sweep", "kind": "sweep"},
        ]
        if warning
        else []
    )


def test_memory_status_reports_read_failures_for_active_jobs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An unavailable memory reading is explicit rather than success-shaped."""
    api = Api(preferences_path=tmp_path / "preferences.json")
    record, _ = api._jobs.admit("run", 1, 1)
    assert record is not None

    def fail_reading() -> jobs_module.MemoryReading:
        raise jobs_module.MemoryReadError("memory probe failed")

    monkeypatch.setattr(jobs_module, "read_memory", fail_reading)

    assert api.get_memory_status() == {
        "ok": False,
        "message": "memory probe failed",
        "jobs": [],
    }


def test_memory_admission_requires_confirmation_below_the_reserved_budget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The estimate is confirmed at the threshold and refused one byte below."""
    api = Api(preferences_path=tmp_path / "preferences.json")
    params = SimulationParams.from_mapping(
        form_values_to_payload(_submittable_starter())
    )
    monkeypatch.setattr(api, "_initial_vector_block_memory_bytes", lambda _params: 0)
    estimate = jobs_module.DEFAULT_CHILD_MEMORY_ESTIMATE_BYTES
    available_bytes = 2 * jobs_module.GIB_BYTES + estimate
    monkeypatch.setattr(
        jobs_module,
        "read_memory",
        lambda: jobs_module.MemoryReading(16 * jobs_module.GIB_BYTES, available_bytes),
    )

    assert api._memory_admission_response(params, 1, confirmed=False) is None

    monkeypatch.setattr(
        jobs_module,
        "read_memory",
        lambda: jobs_module.MemoryReading(
            16 * jobs_module.GIB_BYTES, available_bytes - 1
        ),
    )
    response = api._memory_admission_response(params, 1, confirmed=False)
    assert response is not None
    assert response["needsMemoryConfirmation"] is True
    assert response["estimatedJobMemoryBytes"] == estimate
    assert response["reservedMemoryBytes"] == 2 * jobs_module.GIB_BYTES


def test_confirmed_memory_admission_does_not_probe_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Confirmation skips a repeated threshold prompt, not other launch guards."""
    api = Api(preferences_path=tmp_path / "preferences.json")
    params = SimulationParams.from_mapping(
        form_values_to_payload(_submittable_starter())
    )

    def fail_reading() -> jobs_module.MemoryReading:
        raise AssertionError("confirmed launch must not re-probe memory")

    monkeypatch.setattr(jobs_module, "read_memory", fail_reading)

    assert api._memory_admission_response(params, 1, confirmed=True) is None


def test_the_shown_set_never_reaches_computation_or_saved_results() -> None:
    """Showing or hiding a statistic is display only.

    Static guard for the catalog design's first invariant: nothing outside
    the preferences store and the bridge methods that read and write it
    names `shown_statistics`, so the engine, the runners and every writer
    of saved results cannot depend on it.
    """
    source_root = Path(app_module.__file__).resolve().parents[1]
    readers = sorted(
        path.relative_to(source_root).as_posix()
        for path in source_root.rglob("*.py")
        if "shown_statistics" in path.read_text(encoding="utf-8")
    )
    assert readers == ["gui/app.py", "gui/preferences.py"]


def test_drain_run_messages_forwards_a_status_note_and_keeps_draining() -> None:
    """A "status" message reaches `fim.onRunStatus` and is not terminal."""
    message_queue: queue.Queue[runner_module.RunMessage] = queue.Queue()
    message_queue.put(("status", runner_module.pairwise_status_text(300, 1)))
    message_queue.put(("cancelled", 3))
    window = _FakeWindow()

    publisher = Publisher()
    app_module._drain_run_messages(
        window,
        message_queue,
        max_generations=10,
        deme_count=300,
        output_directory=Path("/unused"),
        publisher=publisher,
        job_admission=jobs_module.JobAdmission(),
        job_id=_TEST_JOB_ID,
    )
    assert publisher.stop(COMPLETION_BACKSTOP_SECONDS) is True

    # `_push_job_event`'s own addressed companion (commit A5) now rides
    # alongside each of these, so positional indices into `window.scripts`
    # no longer hold -- matched by prefix instead, as `_one_call_payload`
    # already does for a single push.
    status_scripts = [s for s in window.scripts if s.startswith("fim.onRunStatus(")]
    cancelled_scripts = [
        s for s in window.scripts if s.startswith("fim.onRunCancelled(")
    ]
    assert len(status_scripts) == 1
    assert "44,850 pairs of 300 demes" in status_scripts[0]
    assert len(cancelled_scripts) == 1


def test_pairwise_status_text_names_pairs_and_replicates() -> None:
    """The status line counts pairs and, for a batch, replicates."""
    assert "1,225 pairs of 50 demes" in runner_module.pairwise_status_text(50, 1)
    assert "files for 8 replicates" in runner_module.pairwise_status_text(50, 8)


def _write_run(
    tmp_path: Path, *, study_id: str | None = None, **overrides: object
) -> Path:
    """Write a small config with several generations and return its output directory.

    Mirrors `test/gui/test_animation.py`'s own identically-named
    helper — a direct parallel, not a shared import, per this
    project's established per-test-file fixture convention.

    `study_id`, when given, attaches the run to that Study directly at
    creation time via `fim run --study` rather than a separate, later
    `add_run_to_study` call — the CLI's own bare `fim run` now attaches
    to the always-present default Study instead of leaving the run
    unattached (`20260918-claude-sonnet-5-home-tree-reorg-design.md`,
    `selby/restricted`, §2), so a test whose own point is "this run
    belongs to exactly one, specific Study" must say so up front; a
    separate `add_run_to_study` call afterward would leave the run in
    *two* Studies (the implicit default plus the named one) rather than
    replacing the first, since nothing here ever detaches a run from a
    prior Study.
    """
    config: dict[str, object] = {
        "N": 20,
        "ploidy": "haploid",
        "d": 2,
        "m": 0.1,
        "mu": 0.01,
        "seed": 1,
        "loci": [{"locus_id": 1, "length": 200}],
        "precision": 1e-6,
        "convergence_burn_in": 1,
        "expert": dict(FAST_EXPERT_SETTINGS),
        "max_generations": 12,
        "n_replicates": 1,
        "stop_batch_early": False,
    }
    config.update(overrides)
    config_path = tmp_path / "run.yaml"
    config_path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    output_directory = tmp_path / "output"
    arguments = ["run", str(config_path), "-o", str(output_directory), "--quiet"]
    if study_id is not None:
        arguments += ["--study", study_id]
    assert cli.main(arguments) == 0
    return output_directory


@pytest.mark.parametrize(
    ("mode", "text", "expected"),
    [
        ("final", "", None),
        ("final", "5", None),
        ("choose", "7", 7),
        ("choose", " 3 ", 3),
    ],
)
def test_parse_generation_accepts_valid_input(
    mode: str, text: str, expected: int | None
) -> None:
    """ "final" always means `None`; "choose" parses its own entry."""
    assert app_module._parse_generation(mode, text) == expected


@pytest.mark.parametrize("text", ["", "not-a-number", "3.5"])
def test_parse_generation_rejects_invalid_choose_input(text: str) -> None:
    """ "choose" with an empty or non-integer entry is a real validation error."""
    with pytest.raises(ValueError, match="generation must be an integer"):
        app_module._parse_generation("choose", text)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("", ()),
        ("   ", ()),
        ("1", (1.0,)),
        ("1 2 3", (1.0, 2.0, 3.0)),
        ("1, 2,3", (1.0, 2.0, 3.0)),
    ],
)
def test_parse_differentiation_orders_accepts_valid_input(
    text: str, expected: tuple[float, ...]
) -> None:
    assert app_module._parse_differentiation_orders(text) == expected


def test_parse_differentiation_orders_rejects_a_non_numeric_token() -> None:
    with pytest.raises(ValueError, match="space/comma-separated numbers"):
        app_module._parse_differentiation_orders("1 not-a-number 3")


def test_list_recent_runs_reshapes_every_recent_run_into_a_json_dict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The bridge method adds little logic beyond calling `recent_runs.
    list_recent_runs` and joining each non-batch row's own trajectory
    path (in Python, not the page — a client-side string join would
    silently mix path separators on Windows).

    Injected via monkeypatch, not a real `results/` scan — `fim.gui.
    recent_runs`'s own test suite already covers the real scan directly.
    """
    canned = [
        RecentRun(
            run_id="run-1",
            directory=tmp_path / "run-1",
            ended_at="2026-08-22T00:00:00Z",
            label="statistic converged",
            is_batch=False,
        ),
        RecentRun(
            run_id="run-2",
            directory=tmp_path / "run-2",
            ended_at="2026-08-21T00:00:00Z",
            label="batch (14/20)",
            is_batch=True,
        ),
    ]
    monkeypatch.setattr(recent_runs_module, "list_recent_runs", lambda: canned)

    result = Api().list_recent_runs()

    assert result == [
        {
            "runId": "run-1",
            "directoryName": "run-1",
            "directory": str(tmp_path / "run-1"),
            "resourceKey": f"run:{(tmp_path / 'run-1').resolve()}",
            "trajectoryPath": str(tmp_path / "run-1" / "trajectory.tlog"),
            "endedAt": "2026-08-22T00:00:00Z",
            "label": "statistic converged",
            "isBatch": False,
        },
        {
            "runId": "run-2",
            "directoryName": "run-2",
            "directory": str(tmp_path / "run-2"),
            "resourceKey": f"run:{(tmp_path / 'run-2').resolve()}",
            "trajectoryPath": None,
            "endedAt": "2026-08-21T00:00:00Z",
            "label": "batch (14/20)",
            "isBatch": True,
        },
    ]


def test_list_home_runs_attaches_config_summary_and_statistics_for_a_scalar_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A scalar row's own config summary and point-value statistics.

    Home enrichment design doc `20260909-claude-sonnet-5-home-
    enrichment-design.md` (`selby/restricted`), approach A1: reads the
    real `report.json` `_write_run`'s own real `cli.main(["run", ...])`
    call wrote, formatted the identical way `format_statistic` already
    formats every other statistic this project shows.
    """
    output = _write_run(tmp_path)
    live_report = json.loads((output / "report.json").read_text(encoding="utf-8"))
    real_list_recent_runs = recent_runs_module.list_recent_runs
    monkeypatch.setattr(
        recent_runs_module,
        "list_recent_runs",
        lambda: real_list_recent_runs(tmp_path),
    )
    api = Api()

    result = api.list_home_runs()

    assert len(result) == 1
    row = result[0]
    assert row["configSummary"] == {
        "N": "20 haploid",
        "d": "2",
        "seed": "1",
        "m": "0.1",
        "mu": "0.01",
        "alleles": "2",
        "loci": "200",
        "mutation_model": "infinite_alleles",
    }
    # Dict equality above doesn't check key order, but the client does
    # care: `formatRowConfigSummary`'s own `Object.entries` walk (and
    # JSON, which preserves object key order over the bridge) render
    # this in insertion order. `seed` sorts last -- the field a reader
    # cares about least when scanning for "what's different about this run".
    assert list(row["configSummary"].keys()) == [
        "N",
        "d",
        "m",
        "mu",
        "alleles",
        "loci",
        "mutation_model",
        "seed",
    ]
    assert row["statistics"] is not None
    for name in ("D", "G_ST", "E_ST", "K_ST", "H_S", "H_T"):
        assert row["statistics"][name] == format_statistic(
            live_report[name], api._significant_digits
        )


def test_panel_allele_count_excludes_the_origin_pile() -> None:
    """Counts a scatter panel's own dots, not the origin pile among them.

    Reported botanist follow-up: alleles are minted and retired as a run
    proceeds, so `configSummary["alleles"]` (the founding count,
    `_initial_allele_count_text`) goes stale the moment any generation
    actually runs — `_panel_allele_count` is the live replacement, and
    reads exactly what the scatter plot next to the strip draws: one dot
    is one allele (`fim.viz.scatter.grouped_points` already merges every
    coincident row, including a pooled batch's own several replicates
    landing on one point, into that one dot — `count` plays no further
    part here), and the origin pile means "absent from both demes this
    panel shows," excluded the same way the plot's own origin badge sets
    it apart from an ordinary dot.

    Four points: three ordinary dots (one with `count: 5`, proving the
    count itself is irrelevant -- a merged dot is still one dot) and one
    at `(0, 0)`. Three, not four.
    """
    panel = {
        "points": [
            {"x": 0.5, "y": 0.0, "count": 1, "common": True},
            {"x": 0.5, "y": 0.25, "count": 5, "common": False},
            {"x": 0.0, "y": 0.75, "count": 1, "common": False},
            {"x": 0.0, "y": 0.0, "count": 12, "common": False},
        ]
    }
    assert app_module._panel_allele_count(panel) == 3


def test_list_home_runs_attaches_a_confidence_interval_per_statistic_for_a_batch_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A batch row's own statistics arrive `buildCiMeter`-shaped, not a point value."""
    _write_run(tmp_path, n_replicates=3)
    real_list_recent_runs = recent_runs_module.list_recent_runs
    monkeypatch.setattr(
        recent_runs_module,
        "list_recent_runs",
        lambda: real_list_recent_runs(tmp_path),
    )

    result = Api().list_home_runs()

    assert len(result) == 1
    row = result[0]
    assert row["isBatch"] is True
    assert row["statistics"] is not None
    for name in ("D", "G_ST", "E_ST", "K_ST", "H_S", "H_T"):
        interval = row["statistics"][name]
        assert set(interval) == {
            "mean",
            "low",
            "high",
            "sampleCount",
            "halfWidth",
            "sampleStd",
        }
        assert interval["sampleCount"] == 3


def test_list_home_runs_omits_statistics_when_report_json_is_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A row whose own `report.json` cannot be read still appears, statistics blank.

    `fim.gui.recent_runs._recent_run_from_file`'s own "skip rather than
    fail the whole scan" precedent, one file deeper — the row itself
    (and its config summary, which only needs `manifest.json`) is
    unaffected.
    """
    output = _write_run(tmp_path)
    (output / "report.json").unlink()
    real_list_recent_runs = recent_runs_module.list_recent_runs
    monkeypatch.setattr(
        recent_runs_module,
        "list_recent_runs",
        lambda: real_list_recent_runs(tmp_path),
    )

    result = Api().list_home_runs()

    assert len(result) == 1
    assert result[0]["statistics"] is None
    assert result[0]["configSummary"] is not None


def test_list_home_runs_omits_config_summary_when_manifest_is_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A hand-built `RecentRun` with no `manifest` gets a `None` config summary.

    Mirrors `test_list_recent_runs_reshapes_every_recent_run_into_a_
    json_dict`'s own canned-row style — `RecentRun.manifest` defaults to
    `None` for exactly this case.
    """
    canned = [
        RecentRun(
            run_id="run-1",
            directory=tmp_path / "run-1",
            ended_at="2026-08-22T00:00:00Z",
            label="statistic converged",
            is_batch=False,
        )
    ]
    monkeypatch.setattr(recent_runs_module, "list_recent_runs", lambda: canned)

    result = Api().list_home_runs()

    assert len(result) == 1
    assert result[0]["configSummary"] is None
    assert result[0]["statistics"] is None


def test_list_home_runs_reports_a_runs_own_metadata_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A run with a `metadata.json` name reports it; one without reports `None`."""
    (tmp_path / "named").mkdir()
    (tmp_path / "unnamed").mkdir()
    named = _write_run(tmp_path / "named")
    (named / "metadata.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "name": "Baseline",
                "description": None,
                "created_at": "2026-09-17T00:00:00Z",
                "updated_at": "2026-09-17T00:00:00Z",
            }
        ),
        encoding="utf-8",
    )
    unnamed = _write_run(tmp_path / "unnamed", seed=2)
    real_list_recent_runs = recent_runs_module.list_recent_runs
    monkeypatch.setattr(
        recent_runs_module,
        "list_recent_runs",
        lambda: sorted(
            [
                *real_list_recent_runs(named.parent),
                *real_list_recent_runs(unnamed.parent),
            ],
            key=lambda run: run.directory.name,
        ),
    )

    result = Api().list_home_runs()

    names = {row["directory"]: row["name"] for row in result}
    assert names[str(named)] == "Baseline"
    assert names[str(unnamed)] is None


def _use_isolated_results_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Path:
    """Point `paths.results_directory()` at an isolated `tmp_path` for this test.

    `fim.persistence.groups` resolves its own default `results` this
    same way (`from fim import paths` then `paths.results_directory()`)
    -- patching the one shared `fim.paths` module attribute here covers
    every `Api` bridge method under test, with no need to pass an
    explicit `results=` override through the bridge layer itself (which
    has none -- a real GUI always means "the real results directory").
    """
    results = tmp_path / "results"
    monkeypatch.setattr(paths, "results_directory", lambda: results)
    return results


def _write_run_under(
    results: Path, name: str, *, study_id: str | None = None, **overrides: object
) -> Path:
    """`_write_run`, into a not-yet-existing subdirectory of `results`.

    `_write_run` writes `run.yaml` directly into the directory it is
    given, which must already exist (matching every existing caller,
    always a real `tmp_path`) -- a Study/Experiment test's own `results`
    override does not exist yet at all until this creates it.
    """
    (results / name).mkdir(parents=True)
    return _write_run(results / name, study_id=study_id, **overrides)


def test_create_and_list_studies_round_trips(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`create_study` then `list_studies` shows the new, empty Study."""
    _use_isolated_results_directory(tmp_path, monkeypatch)
    api = Api()

    created = api.create_study("Ring sweep", "A description.")

    assert created == {"ok": True, "studyId": created["studyId"]}
    listed = api.list_studies()
    assert len(listed) == 1
    assert listed[0]["name"] == "Ring sweep"
    assert listed[0]["description"] == "A description."
    assert listed[0]["runCount"] == 0
    assert listed[0]["runDirectories"] == []


def test_create_study_rejects_a_blank_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A blank name is a validation failure, not a silently-created Study."""
    _use_isolated_results_directory(tmp_path, monkeypatch)

    result = Api().create_study("   ")

    assert result["ok"] is False
    assert Api().list_studies() == []


def test_add_run_to_study_and_get_study_run_summary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A Study's own lazily-fetched runs match `list_home_runs`'s own row shape."""
    results = _use_isolated_results_directory(tmp_path, monkeypatch)
    output = _write_run_under(results, "run-a")
    api = Api()
    study_id = api.create_study("Ring sweep")["studyId"]

    added = api.add_run_to_study(study_id, str(output))

    assert added == {"ok": True}
    study_rows = api.list_studies()
    assert study_rows[0]["runCount"] == 1
    assert study_rows[0]["runDirectories"] == [str(output)]
    summary = api.get_study_run_summary(study_id)
    assert summary["ok"] is True
    assert len(summary["runs"]) == 1
    assert summary["runs"][0]["directory"] == str(output)
    assert summary["runs"][0]["statistics"] is not None


def test_add_run_to_study_reports_an_unknown_study(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Adding a run to a nonexistent Study is a clean `{"ok": False}`, not a crash."""
    results = _use_isolated_results_directory(tmp_path, monkeypatch)
    output = _write_run_under(results, "run-a")

    result = Api().add_run_to_study("study-ffffffff", str(output))

    assert result["ok"] is False
    assert "no such study" in result["message"]


def test_add_run_to_study_refuses_a_path_with_no_manifest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A path with no `manifest.json` is refused, never recorded as a Run.

    Regression test for the 2026-10-25 project review's finding G-2:
    the bridge's `add_run_to_study(<any path>)` used to record any
    path at all, which `delete_study` would then trust outright (P-1).
    """
    results = _use_isolated_results_directory(tmp_path, monkeypatch)
    not_a_run = results / "not-a-run"
    not_a_run.mkdir(parents=True)
    api = Api()
    study_id = api.create_study("Ring sweep")["studyId"]

    result = api.add_run_to_study(study_id, str(not_a_run))

    assert result["ok"] is False
    assert api.list_studies()[0]["runCount"] == 0


def test_get_study_run_summary_reports_an_unknown_study(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Expanding a Study row for an id that no longer exists fails cleanly."""
    _use_isolated_results_directory(tmp_path, monkeypatch)

    result = Api().get_study_run_summary("study-ffffffff")

    assert result["ok"] is False


def test_create_experiment_and_add_study_round_trips(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`create_experiment` + `add_study_to_experiment` shows in `list_experiments`."""
    _use_isolated_results_directory(tmp_path, monkeypatch)
    api = Api()
    study_id = api.create_study("Ring sweep")["studyId"]
    experiment_id = api.create_experiment("Topology")["experimentId"]

    added = api.add_study_to_experiment(experiment_id, study_id)

    assert added == {"ok": True}
    experiments = api.list_experiments()
    assert experiments[0]["studyIds"] == [study_id]
    assert experiments[0]["studyCount"] == 1


def test_add_study_to_experiment_reports_an_unknown_study(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An Experiment cannot reference a Study that does not exist."""
    _use_isolated_results_directory(tmp_path, monkeypatch)
    experiment_id = Api().create_experiment("Topology")["experimentId"]

    result = Api().add_study_to_experiment(experiment_id, "study-ffffffff")

    assert result["ok"] is False


def test_delete_study_removes_it_and_its_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Deleting a Study from the GUI cascades to its member Runs (confirmed)."""
    results = _use_isolated_results_directory(tmp_path, monkeypatch)
    api = Api()
    study_id = api.create_study("Ring sweep")["studyId"]
    output = _write_run_under(results, "run-a", study_id=study_id)

    deleted = api.delete_study(study_id)

    assert deleted == {
        "ok": True,
        "deletedRunCount": 1,
        "keptRunCount": 0,
        "readOnlyRunCount": 0,
    }
    assert not output.exists()
    assert api.list_studies() == []


def test_delete_experiment_cascades_to_studies_and_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Deleting an Experiment cascades through its Studies to their Runs."""
    results = _use_isolated_results_directory(tmp_path, monkeypatch)
    api = Api()
    study_id = api.create_study("Ring sweep")["studyId"]
    output = _write_run_under(results, "run-a", study_id=study_id)
    experiment_id = api.create_experiment("Topology")["experimentId"]
    api.add_study_to_experiment(experiment_id, study_id)

    deleted = api.delete_experiment(experiment_id)

    assert deleted == {"ok": True, "deletedStudyCount": 1}
    assert not output.exists()
    assert api.list_studies() == []
    assert api.list_experiments() == []


def test_copy_study_creates_an_independent_study(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`copy_study`: the confirmed, lower-complexity alternative to multi-membership."""
    results = _use_isolated_results_directory(tmp_path, monkeypatch)
    api = Api()
    study_id = api.create_study("Ring sweep")["studyId"]
    _write_run_under(results, "run-a", study_id=study_id)

    copied = api.copy_study(study_id, "Ring sweep copy")

    assert copied["ok"] is True
    names = {study["name"] for study in api.list_studies()}
    assert names == {"Ring sweep", "Ring sweep copy"}


def test_copy_experiment_creates_an_independent_experiment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`copy_experiment` mirrors `copy_study` one level up."""
    _use_isolated_results_directory(tmp_path, monkeypatch)
    experiment_id = Api().create_experiment("Topology")["experimentId"]

    copied = Api().copy_experiment(experiment_id, "Topology copy")

    assert copied["ok"] is True
    names = {experiment["name"] for experiment in Api().list_experiments()}
    assert names == {"Topology", "Topology copy"}


def test_delete_runs_removes_every_directory_and_tolerates_a_missing_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The bulk "Select/Delete/Delete all" idiom: one round trip, many directories."""
    results = _use_isolated_results_directory(tmp_path, monkeypatch)
    first = _write_run_under(results, "run-a")
    second = _write_run_under(results, "run-b", seed=2)
    already_gone = results / "run-c"

    result = Api().delete_runs([str(first), str(second), str(already_gone)])

    assert result == {"ok": True, "deletedCount": 2}
    assert not first.exists()
    assert not second.exists()


def test_delete_runs_refuses_an_empty_string_entry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An empty-string entry is refused, not resolved to the working directory.

    Regression test for the 2026-10-25 project review's finding G-1:
    `Path("").is_dir()` is `True` (the current directory), so
    `Api.delete_runs([""])` used to delete it outright.
    """
    results = _use_isolated_results_directory(tmp_path, monkeypatch)
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    monkeypatch.chdir(cwd)
    run = _write_run_under(results, "run-a")

    result = Api().delete_runs(["", str(run)])

    assert result["ok"] is False
    assert cwd.is_dir()
    assert run.is_dir()


def test_delete_runs_refuses_a_directory_with_no_manifest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A directory with no `manifest.json`/`run.json` is never deleted.

    Regression test for the 2026-10-25 project review's finding G-1. A
    real Run outside the results root is deliberately still deletable
    this way (`fim run -o SOME/OTHER/PATH` published it on purpose);
    this is the actual defect: nothing confirmed `not_a_run` was a Run
    at all.
    """
    _use_isolated_results_directory(tmp_path, monkeypatch)
    not_a_run = tmp_path / "outside" / "not-a-run"
    not_a_run.mkdir(parents=True)

    result = Api().delete_runs([str(not_a_run)])

    assert result["ok"] is False
    assert not_a_run.is_dir()


def test_delete_selected_deletes_a_mixed_selection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One round trip deletes Experiments, Studies, and bare Runs together.

    `20260918-claude-sonnet-5-home-tree-reorg-design.md` (`selby/
    restricted`), §5: the universal Select/Select all/Delete idiom,
    generalized from `delete_runs`'s own existing one.
    """
    results = _use_isolated_results_directory(tmp_path, monkeypatch)
    api = Api()
    study_id = api.create_study("Ring sweep")["studyId"]
    study_run = _write_run_under(results, "run-in-study", seed=2, study_id=study_id)
    experiment_study_id = api.create_study("Topology sweep")["studyId"]
    experiment_run = _write_run_under(
        results, "run-in-experiment", seed=3, study_id=experiment_study_id
    )
    experiment_id = api.create_experiment("Topology")["experimentId"]
    api.add_study_to_experiment(experiment_id, experiment_study_id)
    # Written bare, with no explicit `--study` — the CLI's own bare `fim
    # run` attaches this to the always-present default Study instead of
    # leaving it unattached (`20260918-claude-sonnet-5-home-tree-reorg-
    # design.md`, `selby/restricted`, §2), so this exercises the "run"
    # kind of a mixed `delete_selected` call against a run that also
    # happens to belong to a Study never itself selected here.
    bare_run = _write_run_under(results, "run-bare")

    result = api.delete_selected(
        [
            {"kind": "experiment", "experimentId": experiment_id},
            {"kind": "study", "studyId": study_id},
            {"kind": "run", "directory": str(bare_run)},
        ]
    )

    assert result == {
        "ok": True,
        "deletedRunCount": 1,
        "deletedStudyCount": 1,
        "deletedExperimentCount": 1,
        "deletedObjectCount": 0,
    }
    assert not bare_run.exists()
    assert not study_run.exists()
    assert not experiment_run.exists()
    # The default Study/Experiment survive: neither was itself selected
    # for deletion, only the bare run the default Study happens to
    # reference was (`delete_runs`'s own existing "delete the directory
    # outright" behavior never scrubs other Studies' own membership
    # lists — a pre-existing limitation of the "append-only" data model,
    # not something this change introduces).
    remaining_studies = {study["studyId"] for study in api.list_studies()}
    assert remaining_studies == {groups.DEFAULT_STUDY_ID}
    remaining_experiments = {
        experiment["experimentId"] for experiment in api.list_experiments()
    }
    assert remaining_experiments == {groups.DEFAULT_EXPERIMENT_ID}


def test_delete_selected_tolerates_an_already_deleted_parent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A Study also selected alongside its own just-deleted Experiment is a no-op.

    Experiments are processed first (`Api.delete_selected`'s own
    docstring) -- by the time this Study's own turn comes, it is
    already gone via the Experiment's cascade, and `delete_study`'s own
    existing "already gone is not an error" tolerance covers it.
    """
    _use_isolated_results_directory(tmp_path, monkeypatch)
    api = Api()
    study_id = api.create_study("Ring sweep")["studyId"]
    experiment_id = api.create_experiment("Topology")["experimentId"]
    api.add_study_to_experiment(experiment_id, study_id)

    result = api.delete_selected(
        [
            {"kind": "experiment", "experimentId": experiment_id},
            {"kind": "study", "studyId": study_id},
        ]
    )

    assert result == {
        "ok": True,
        "deletedRunCount": 0,
        "deletedStudyCount": 0,
        "deletedExperimentCount": 1,
        "deletedObjectCount": 0,
    }
    assert api.list_studies() == []
    assert api.list_experiments() == []


def test_delete_selected_with_nothing_selected_deletes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An empty selection is a clean no-op, not an error."""
    _use_isolated_results_directory(tmp_path, monkeypatch)

    result = Api().delete_selected([])

    assert result == {
        "ok": True,
        "deletedRunCount": 0,
        "deletedStudyCount": 0,
        "deletedExperimentCount": 0,
        "deletedObjectCount": 0,
    }


def test_start_run_rejects_an_unknown_study_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`start_run`'s own `study_id` is validated before anything else starts.

    Run/Study/Experiment workflow-ergonomics design (`20260917-claude-
    sonnet-5-run-study-experiment-workflow-ergonomics.md`, `selby/
    restricted`, item 3) -- a stale id (a Study deleted moments ago in
    another window) fails the launch outright, before `_active_window`
    is ever consulted, so this needs no real window to exercise: an
    unknown `study_id` is exactly as invalid whether or not one exists.
    """
    _use_isolated_results_directory(tmp_path, monkeypatch)

    result = Api().start_run({}, study_id="study-ffffffff")

    assert result == {"ok": False, "message": "no such study: study-ffffffff"}


def test_attach_finished_run_to_study_with_none_uses_the_default_study(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`study_id=None` attaches to the always-present default Study, not nothing.

    `20260918-claude-sonnet-5-home-tree-reorg-design.md` (`selby/
    restricted`), §2: exercised directly against `_attach_finished_run_
    to_study` itself (the shared body every `"done"`-branch call site
    reaches), rather than through a real, full `Api.start_run` — no
    engine invocation needed to prove this one function's own
    resolution rule.
    """
    results = _use_isolated_results_directory(tmp_path, monkeypatch)
    output = _write_run_under(results, "run-a")

    app_module._attach_finished_run_to_study(None, output)

    default = groups.get_study(groups.DEFAULT_STUDY_ID, results=results)
    assert default.run_directories == ("run-a/output",)


def test_attach_finished_run_to_study_with_an_explicit_id_is_unaffected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An explicitly chosen Study id routes the run there, not to the default.

    `_write_run_under`'s own bare `fim run` already attaches `output` to
    the default Study as a side effect of writing it at all (the CLI's
    own new behavior this same module's `test_attach_finished_run_to_
    study_with_none_uses_the_default_study` exercises directly) — this
    test's own point is narrower: that a *further*, explicit `_attach_
    finished_run_to_study(study_id, output)` call, the shape every real
    "done" transition with a chosen Study takes, lands the run in
    `study_id`'s own list too, exactly as an explicit choice always has,
    unrelated to whatever the CLI already did at write time.
    """
    results = _use_isolated_results_directory(tmp_path, monkeypatch)
    output = _write_run_under(results, "run-a")
    study_id = Api().create_study("Ring sweep")["studyId"]

    app_module._attach_finished_run_to_study(study_id, output)

    chosen = groups.get_study(study_id, results=results)
    assert chosen.run_directories == ("run-a/output",)


def test_open_run_reanalyzes_the_final_generation_by_default(tmp_path: Path) -> None:
    """A bare "final" open reproduces the run's own terminal report."""
    output = _write_run(tmp_path)
    manifest = read_manifest(output / "manifest.json")

    result = Api().open_run({"trajectoryPath": str(output / "trajectory.tlog")})

    assert result["ok"] is True
    assert result["runId"] == manifest.run_id
    assert result["report"]["generation"] == manifest.generation
    assert result["report"]["reason"] == manifest.stop_reason
    assert result["outputDirectory"] == str(output)
    assert result["generationCount"] == manifest.generation_count
    assert set(result["statistics"]) == set(report_keys())
    assert {"A_CGD", "Delta", "MI"} <= set(result["report"])
    literature_visuals = result["literatureVisuals"]
    assert isinstance(literature_visuals, dict)
    assert set(literature_visuals) == {
        "alleleComposition",
        "frequencySpectrum",
        "isolationByDistance",
    }
    assert isinstance(result["panels"], list)


def test_open_run_carries_the_real_equilibrium_prediction(tmp_path: Path) -> None:
    """A reopened run's own `equilibrium` matches `_equilibrium_reference_payload`.

    Botanist GUI design doc §6.2's own predicted-equilibrium overlay,
    computed fresh from the reopened run's own manifest params
    (`_equilibrium_reference_payload`'s own docstring) — `_write_run`'s
    own defaults (`N=20, d=2, m=0.1, mu=0.01`) are all plain scalars, so
    a real prediction is expected here, not `None`.
    """
    output = _write_run(tmp_path)
    api = Api()

    result = api.open_run({"trajectoryPath": str(output / "trajectory.tlog")})

    assert result["ok"] is True
    # Full precision: the page computes with these (the dashed line and
    # ΔDₚ), so they are not rounded to the display's digits.
    digits = app_module.FULL_PRECISION_DIGITS
    assert result["equilibrium"] == {
        "D": format_statistic(equilibrium_d(0.1, 0.01, 2), digits),
        "G_ST": format_statistic(equilibrium_g_st(20, 0.1, 0.01, 2), digits),
        "E_ST": format_statistic(
            equilibrium_shannon_differentiation(20, 0.1, 0.01, 2), digits
        ),
    }
    assert float(result["equilibrium"]["D"]) == equilibrium_d(0.1, 0.01, 2)


def test_open_run_echoes_the_trajectory_path_it_was_given(tmp_path: Path) -> None:
    """`open_run`'s own return payload carries `trajectoryPath` (item 6).

    `window.fim.setCompletedTrajectoryPath` (`run-view-completed.js`'s
    `enterCompletedState`) needs this to track whichever run is
    currently showing without the caller having to remember the path
    separately -- `_drain_run_messages`'s own `"done"` payload carries
    the identical key for a live-just-finished run
    (`test_running_screen.py`'s own coverage for that half).
    """
    output = _write_run(tmp_path)
    trajectory_path = str(output / "trajectory.tlog")

    result = Api().open_run({"trajectoryPath": trajectory_path})

    assert result["ok"] is True
    assert result["trajectoryPath"] == trajectory_path


def test_open_run_carries_the_derived_convergence_note(tmp_path: Path) -> None:
    """`open_run`'s own payload carries `convergenceNote` (the Run card's
    own consolidated message area, `webui/screens/run-view-completed.js`'s
    `renderRunMessages`), the empty half of its own two real cases.

    `_write_run`'s own config gives `convergence_burn_in`/`max_generations`
    explicitly, so `app_module._derived_convergence_note_from_manifest`
    -- the function computing this key for a reopened run, reading
    `manifest.auto_derived`/`relaxation_time` rather than `reanalyzed.
    params`'s own (always empty for a reconstructed `SimulationParams`,
    that function's own docstring) -- returns `""` here;
    `test_validate_form_names_only_the_burn_in_when_the_cap_is_explicit`
    covers the form's side of that, and
    `test/convergence/test_defaults.py` already covers `describe_
    derived_convergence`'s own non-empty sentence. What only this test
    proves: `open_run`'s payload actually carries the key this function
    computes, not a stale or hardcoded value. The non-empty case is
    `test_open_run_carries_a_real_convergence_note_and_trajectory_curve`,
    below.
    """
    output = _write_run(tmp_path)
    trajectory_path = str(output / "trajectory.tlog")

    result = Api().open_run({"trajectoryPath": trajectory_path})

    assert result["ok"] is True
    assert result["convergenceNote"] == ""


@pytest.mark.slow
def test_open_run_carries_a_real_convergence_note_and_trajectory_curve(
    tmp_path: Path,
) -> None:
    """A reopened, auto-derived run gets both its own note and its own curve back.

    Reported live: reopening a run left `convergenceNote` empty and the
    trajectory panel showing only a sigma band (or nothing at all),
    regardless of whether the original live run had a real derived-
    settings note and a real trajectory curve of its own -- both were
    simply never persisted anywhere. `auto_derived`/`relaxation_time`
    (`RunManifest`) and `convergence.jsonl` (`fim.reanalyze.read_
    persisted_convergence_history`) close both gaps at once; this is
    the one test that drives a genuinely auto-derived run (no explicit
    `convergence_burn_in`/`max_generations`/`precision` at
    all, unlike every other `_write_run`-based test in this file) all
    the way through `cli.main(["run", ...])` and back through `Api.
    open_run` to prove it.

    Strong migration (`m=0.9`) and a small `N` keep the derived burn-in/
    cap themselves small, so this still runs in well under a second --
    `island_relaxation_time` shrinks with migration strength, not
    population size alone.
    """
    config = {
        "N": 10,
        "ploidy": "haploid",
        "d": 2,
        "m": 0.9,
        "mu": 0.01,
        "seed": 20260814,
        "loci": [{"locus_id": 1, "length": 50}],
        "n_replicates": 1,
        "stop_batch_early": False,
    }
    config_path = tmp_path / "run.yaml"
    config_path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    output = tmp_path / "output"
    assert cli.main(["run", str(config_path), "-o", str(output), "--quiet"]) == 0
    trajectory_path = str(output / "trajectory.tlog")

    result = Api().open_run({"trajectoryPath": trajectory_path})

    assert result["ok"] is True
    assert result["convergenceNote"].startswith("Convergence: burn-in ")
    assert "(derived; this model needs about" in result["convergenceNote"]
    assert result["convergenceGenerations"] is not None
    assert len(result["convergenceGenerations"]) > 1
    assert "D" in result["convergenceHistories"]


def test_open_run_carries_the_real_identity_recovery_reference(tmp_path: Path) -> None:
    """A reopened run's own `identityRecovery` matches Whitlock's formulas directly.

    A second, different overlay from `equilibrium` immediately above
    (design doc §6.2) — computed fresh from the same reopened run's own
    manifest params.
    """
    output = _write_run(tmp_path)

    result = Api().open_run({"trajectoryPath": str(output / "trajectory.tlog")})

    assert result["ok"] is True
    assert result["identityRecovery"] == {
        "rate": identity_recovery_rate(20, 0.1),
        "equilibrium": identity_recovery_equilibrium(20, 0.1),
    }


def test_open_run_carries_the_real_closed_form_trajectory(tmp_path: Path) -> None:
    """A reopened run's own `closedForm` is the solved recursion for its params."""
    output = _write_run(tmp_path)

    result = Api().open_run({"trajectoryPath": str(output / "trajectory.tlog")})

    assert result["ok"] is True
    recursion = identity_recursion(20, 0.1, 0.01, 2)
    assert result["closedForm"]["fixedPoint"] == list(recursion.fixed_point)
    assert result["closedForm"]["eigenvalues"] == list(recursion.eigenvalues)
    assert result["closedForm"]["demes"] == 2


def test_open_run_carries_the_convergence_window_and_tolerance(tmp_path: Path) -> None:
    """The trailing mean averages over the evidence window, judged by the tolerance."""
    output = _write_run(tmp_path, precision=0.02)

    result = Api().open_run({"trajectoryPath": str(output / "trajectory.tlog")})

    assert result["ok"] is True
    # The page averages over the span the monitor judged: from the burn-in
    # (one generation under the fast test settings) to the last generation.
    burn_in = 1
    assert result["convergence"] == {
        "window": result["generationCount"] - burn_in,
        "burnIn": burn_in,
        "tolerance": 0.02,
        "statistics": ["D", "G_ST"],
    }


def test_open_run_choose_reanalyzes_an_earlier_generation_as_re_analysis(
    tmp_path: Path,
) -> None:
    """A non-final generation reports "re-analysis", not the run's own reason."""
    output = _write_run(tmp_path)
    manifest = read_manifest(output / "manifest.json")
    earlier = max(manifest.generation - 1, 0)

    result = Api().open_run(
        {
            "trajectoryPath": str(output / "trajectory.tlog"),
            "generationMode": "choose",
            "generation": str(earlier),
        }
    )

    assert result["ok"] is True
    assert result["report"]["generation"] == earlier
    assert result["report"]["reason"] == "re-analysis"
    assert result["report"]["converged"] is False


def test_open_run_runs_a_differentiation_q_sweep_when_requested(
    tmp_path: Path,
) -> None:
    output = _write_run(tmp_path)

    result = Api().open_run(
        {
            "trajectoryPath": str(output / "trajectory.tlog"),
            "differentiationOrders": "0.5, 2",
        }
    )

    assert result["ok"] is True
    assert set(result["report"]["Differentiation_q"]) == {"0.5", "2.0"}


def test_open_run_rejects_no_trajectory_selected() -> None:
    assert Api().open_run({}) == {"ok": False, "message": "no trajectory selected"}


def test_open_run_rejects_an_invalid_generation_entry(tmp_path: Path) -> None:
    output = _write_run(tmp_path)

    result = Api().open_run(
        {
            "trajectoryPath": str(output / "trajectory.tlog"),
            "generationMode": "choose",
            "generation": "not-a-number",
        }
    )

    assert result == {"ok": False, "message": "generation must be an integer"}


def test_open_run_reports_a_missing_trajectory_without_raising(tmp_path: Path) -> None:
    """A real regression: `reanalyze_trajectory`'s own manifest read raises
    `FileNotFoundError` (an `OSError`), not the `ValueError` this bridge
    method's exception handling originally caught alone."""
    result = Api().open_run(
        {"trajectoryPath": str(tmp_path / "never-written" / "trajectory.tlog")}
    )

    assert result["ok"] is False
    assert "message" in result


def test_compare_runs_summarizes_a_genuinely_per_locus_mu(tmp_path: Path) -> None:
    """A run whose loci have unrelated rates compares; its `mu` lists them.

    The Configure form cannot show such a `mu` (`mu_from_params` refuses
    it), but a run summary only needs to name it.
    """
    (tmp_path / "first").mkdir()
    (tmp_path / "second").mkdir()
    loci = [{"locus_id": 1, "length": 200}, {"locus_id": 2, "length": 200}]
    first = _write_run(tmp_path / "first", loci=loci, mu=[0.001, 0.05])
    second = _write_run(tmp_path / "second", seed=2, loci=loci, mu=[0.001, 0.05])

    result = Api().compare_runs(
        [str(first / "trajectory.tlog"), str(second / "trajectory.tlog")]
    )

    assert result["ok"] is True, result.get("message")
    assert result["differingFields"] == ["seed"]
    assert result["runs"][0]["configSummary"]["mu"] == "0.001,0.05"


def test_compare_runs_rejects_fewer_than_two_paths() -> None:
    """A single run has nothing to overlay against."""
    assert Api().compare_runs(["only-one.jsonl"]) == {
        "ok": False,
        "message": "select at least two runs to compare",
    }


def test_compare_runs_overlays_two_runs_and_names_the_differing_field(
    tmp_path: Path,
) -> None:
    """Two runs differing only in `seed` are overlaid, with `seed` the sole diff."""
    (tmp_path / "first").mkdir()
    (tmp_path / "second").mkdir()
    first = _write_run(tmp_path / "first", seed=1)
    second = _write_run(tmp_path / "second", seed=2)

    result = Api().compare_runs(
        [
            str(first / "trajectory.tlog"),
            str(second / "trajectory.tlog"),
        ]
    )

    assert result["ok"] is True
    assert len(result["runs"]) == 2
    assert result["differingFields"] == ["seed"]
    for run in result["runs"]:
        assert isinstance(run["panel"], dict)
        assert set(run["statistics"]) == set(report_keys())
        assert run["configSummary"]["N"] == "20 haploid"
        assert run["configSummary"]["m"] == "0.1"
        assert set(run["histories"]) == set(report_keys())
        assert len(run["generations"]) > 0
        for name, values in run["histories"].items():
            assert len(values) == len(run["generations"])
            # The trajectory overlay's own final sample must agree with
            # the small-multiples scatter's own final-generation
            # statistic -- both describe the identical last generation,
            # so a real drift between the two would be a genuine defect,
            # not two independently acceptable numbers.
            assert values[-1] == run["statistics"][name]
    assert {run["configSummary"]["seed"] for run in result["runs"]} == {"1", "2"}


def test_compare_runs_names_no_differing_field_for_identical_configs(
    tmp_path: Path,
) -> None:
    """Two runs with the same configuration (different output dirs) report no diff."""
    (tmp_path / "first").mkdir()
    (tmp_path / "second").mkdir()
    first = _write_run(tmp_path / "first")
    second = _write_run(tmp_path / "second")

    result = Api().compare_runs(
        [
            str(first / "trajectory.tlog"),
            str(second / "trajectory.tlog"),
        ]
    )

    assert result["ok"] is True
    assert result["differingFields"] == []


def test_compare_runs_reports_a_missing_trajectory_without_raising(
    tmp_path: Path,
) -> None:
    """One unreadable path fails the whole comparison, matching `open_run`'s shape."""
    (tmp_path / "first").mkdir()
    first = _write_run(tmp_path / "first")

    result = Api().compare_runs(
        [
            str(first / "trajectory.tlog"),
            str(tmp_path / "never-written" / "trajectory.tlog"),
        ]
    )

    assert result["ok"] is False
    assert "message" in result


def test_get_animation_frames_ships_client_ready_panels(tmp_path: Path) -> None:
    """Every sampled frame's points already arrive as `scatter_panels`-shaped panels."""
    output = _write_run(tmp_path)

    result = Api().get_animation_frames(str(output))

    assert result["ok"] is True
    assert result["demeCount"] == 2
    frames = result["frames"]
    assert isinstance(frames, list)
    assert len(frames) >= 2
    assert frames[0]["generation"] == 0
    for frame in frames:
        panels = frame["panels"]
        assert isinstance(panels, list)
        assert len(panels) == 1
        assert panels[0]["x_label"] == "Deme 1"
        assert frame["literatureVisuals"] is not None
        assert "alleleComposition" in frame["literatureVisuals"]
        assert "frequencySpectrum" in frame["literatureVisuals"]


def test_get_animation_frames_reports_a_missing_run_without_raising(
    tmp_path: Path,
) -> None:
    result = Api().get_animation_frames(str(tmp_path / "never-written"))

    assert result["ok"] is False
    assert "message" in result


def test_get_animation_deme_pair_frames_names_the_pair_in_every_frame(
    tmp_path: Path,
) -> None:
    """The Animation screen's own pair view names its axes the same way, per frame.

    `d=4` past `scatter.PAIRWISE_MAX_DEMES`'s own small-`d` case would
    not matter here — this bridge method exists specifically for a
    caller-chosen pair regardless of `d` — but matches `test_get_deme_
    pair_panel_names_the_requested_pair`'s own choice for a direct,
    easy comparison between the two.
    """
    output = _write_run(tmp_path, d=4)

    default = Api().get_animation_frames(str(output))
    result = Api().get_animation_deme_pair_frames(
        str(output), first_deme=2, second_deme=4
    )

    assert result["ok"] is True
    frames = result["frames"]
    assert isinstance(frames, list)
    # `pre_render_frames` samples identically both times (same
    # trajectory, same `max_frames` default) — the two calls' own
    # generation lists agree exactly, the invariant `animation.js`'s
    # own frame-set swap relies on to keep `currentIndex` meaningful
    # across a "Show pair"/"Show overview" switch.
    assert [frame["generation"] for frame in frames] == [
        frame["generation"] for frame in default["frames"]
    ]
    for frame in frames:
        panel = frame["panel"]
        assert panel["x_label"] == "Deme 2"
        assert panel["y_label"] == "Deme 4"
        assert isinstance(panel["points"], list)


def test_get_animation_deme_pair_frames_rejects_an_out_of_range_deme(
    tmp_path: Path,
) -> None:
    output = _write_run(tmp_path, d=4)

    result = Api().get_animation_deme_pair_frames(
        str(output), first_deme=1, second_deme=5
    )

    assert result["ok"] is False
    assert "message" in result


def test_get_animation_deme_pair_frames_reports_a_missing_run_without_raising(
    tmp_path: Path,
) -> None:
    result = Api().get_animation_deme_pair_frames(
        str(tmp_path / "never-written"), first_deme=1, second_deme=2
    )

    assert result["ok"] is False
    assert "message" in result


def test_get_deme_pair_panel_names_the_requested_pair(tmp_path: Path) -> None:
    """The Screen 3 on-demand pair view names its axes by 1-based deme number."""
    output = _write_run(tmp_path, d=4)

    result = Api().get_deme_pair_panel(str(output), first_deme=2, second_deme=4)

    assert result["ok"] is True
    panel = result["panel"]
    assert panel["x_label"] == "Deme 2"
    assert panel["y_label"] == "Deme 4"
    assert isinstance(panel["points"], list)


def test_get_deme_pair_panel_carries_that_pairs_nei_statistics(tmp_path: Path) -> None:
    """The pair rows follow the requested pair: values match the saved matrix."""
    output = _write_run(tmp_path, d=4)

    result = Api().get_deme_pair_panel(str(output), first_deme=2, second_deme=4)

    pair_statistics = result["pairStatistics"]
    assert pair_statistics["pair"] == [2, 4]
    assert set(pair_statistics["values"]) == set(pair_keys())
    saved = read_pairwise(output / "pairwise.json")
    expected = pair_value(saved, "NEI_I_PAIR_ARITH", 1, 3)
    assert expected is not None
    # Shown values are rounded to the display's significant digits.
    api_digits = Api()._significant_digits
    assert pair_statistics["values"]["NEI_I_PAIR_ARITH"] == app_module.format_statistic(
        expected, api_digits
    )


def test_a_self_comparison_has_identity_one_and_distance_zero(tmp_path: Path) -> None:
    """A deme compared with itself: every identity 1, every distance 0."""
    output = _write_run(tmp_path, d=4)

    values = Api().get_deme_pair_panel(str(output), 3, 3)["pairStatistics"]["values"]

    for key in pair_keys():
        assert float(values[key]) == (1.0 if key.startswith("NEI_I_") else 0.0)


def test_animation_frames_carry_history_free_and_default_pair_statistics(
    tmp_path: Path,
) -> None:
    """Each frame has Gs/Gd/all-demes Nei and demes 1 and 2's pair values."""
    output = _write_run(tmp_path, d=3)

    frames = Api().get_animation_frames(str(output))["frames"]

    final = frames[-1]
    # Exactly the global statistics with no per-generation history.
    assert set(final["statistics"]) == {
        entry.key
        for entry in CATALOG
        if entry.scope == "global" and entry.history == "none"
    }
    assert final["pairStatistics"]["pair"] == [1, 2]
    report = json.loads((output / "report.json").read_text(encoding="utf-8"))
    digits = Api()._significant_digits
    for key in ("Gd", "NEI_I_ALL_GEO"):
        assert final["statistics"][key] == app_module.format_statistic(
            report[key], digits
        )


def test_animation_pair_frames_carry_the_chosen_pairs_statistics(
    tmp_path: Path,
) -> None:
    """Choosing a pair gives its statistics for every scrubber frame."""
    output = _write_run(tmp_path, d=3)

    result = Api().get_animation_deme_pair_frames(str(output), 3, 1)

    assert all(frame["pairStatistics"]["pair"] == [3, 1] for frame in result["frames"])


def test_reopening_a_run_saved_before_a_statistic_existed_fills_it_in(
    tmp_path: Path,
) -> None:
    """An old report.json without the Nei fields still opens, values computed.

    Simulates a run saved before the all-demes Nei family existed: the
    fields are removed and the manifest's report digest updated to match,
    as it would have been at the time. The saved file is not rewritten.
    """
    output = _write_run(tmp_path, d=3)
    report_path = output / "report.json"
    report = json.loads(report_path.read_text(encoding="utf-8"))
    expected = report["NEI_D_ALL_ARITH"]
    old = {key: value for key, value in report.items() if not key.startswith("NEI_")}
    write_report(report_path, old)
    manifest_path = output / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["artifacts"]["report"] = dict(hash_file(report_path))
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    before = report_path.read_bytes()

    result = Api().open_run({"trajectoryPath": str(output / "trajectory.tlog")})

    assert result["ok"] is True
    assert result["statistics"]["NEI_D_ALL_ARITH"] == app_module.format_statistic(
        expected, Api()._significant_digits
    )
    assert report_path.read_bytes() == before


def test_format_report_statistic_tells_infinite_from_missing() -> None:
    """A present `None` Nei distance is infinite; an absent key is undefined."""
    values = {"NEI_D_PAIR_GEO": None, "G_ST": None, "D": 0.5}
    assert app_module.format_report_statistic(values, "NEI_D_PAIR_GEO", 4) == "∞"
    assert app_module.format_report_statistic(values, "G_ST", 4) == "undefined"
    assert app_module.format_report_statistic(values, "NEI_D_ALL_GEO", 4) == "undefined"
    assert app_module.format_report_statistic(values, "D", 4) == "0.5"


def test_get_deme_pair_panel_permits_a_self_comparison(tmp_path: Path) -> None:
    """`first_deme == second_deme` succeeds as a deliberate diagonal baseline.

    P1 item 6 of the 2026-09-06 open-issues doc.
    """
    output = _write_run(tmp_path, d=4)

    result = Api().get_deme_pair_panel(str(output), first_deme=2, second_deme=2)

    assert result["ok"] is True
    panel = result["panel"]
    assert panel["x_label"] == panel["y_label"] == "Deme 2"


def test_get_deme_pair_panel_rejects_an_out_of_range_deme(tmp_path: Path) -> None:
    output = _write_run(tmp_path, d=4)

    result = Api().get_deme_pair_panel(str(output), first_deme=1, second_deme=5)

    assert result["ok"] is False
    assert "message" in result


def test_get_deme_pair_panel_reports_a_missing_run_without_raising(
    tmp_path: Path,
) -> None:
    result = Api().get_deme_pair_panel(
        str(tmp_path / "never-written"), first_deme=1, second_deme=2
    )

    assert result["ok"] is False
    assert "message" in result


def test_get_batch_deme_pair_panel_pools_every_replicate(tmp_path: Path) -> None:
    """The large-`d` Screen 4 on-demand pair view pools every published replicate.

    `d=4` keeps `_write_run`'s own real `cli.main(["run", ...])` batch
    dispatch fast; `deme_pair_panel` itself does not care whether `d`
    is above or below `scatter.PAIRWISE_MAX_DEMES` -- this bridge
    method exists specifically for the case where it is, so the point
    is proving the pooling and directory-rediscovery, not `d`'s own
    size.
    """
    output = _write_run(tmp_path, d=4, n_replicates=3)

    result = Api().get_batch_deme_pair_panel(str(output), first_deme=1, second_deme=3)

    assert result["ok"] is True
    panel = result["panel"]
    assert panel["x_label"] == "Deme 1"
    assert panel["y_label"] == "Deme 3"
    assert isinstance(panel["points"], list)


def test_get_batch_deme_pair_panel_permits_a_self_comparison(tmp_path: Path) -> None:
    """`first_deme == second_deme` succeeds for a pooled batch panel too."""
    output = _write_run(tmp_path, d=4, n_replicates=3)

    result = Api().get_batch_deme_pair_panel(str(output), first_deme=3, second_deme=3)

    assert result["ok"] is True
    panel = result["panel"]
    assert panel["x_label"] == panel["y_label"] == "Deme 3"


def test_get_batch_deme_pair_panel_rejects_an_out_of_range_deme(
    tmp_path: Path,
) -> None:
    output = _write_run(tmp_path, d=4, n_replicates=3)

    result = Api().get_batch_deme_pair_panel(str(output), first_deme=1, second_deme=5)

    assert result["ok"] is False
    assert "message" in result


def test_get_batch_pair_statistics_summarizes_across_replicates(
    tmp_path: Path,
) -> None:
    """Mean and interval of a pair's statistics over the replicates."""
    output = _write_run(tmp_path, n_replicates=3, d=3)

    result = Api().get_batch_pair_statistics(str(output), 1, 3)

    assert result["ok"] is True
    assert result["pair"] == [1, 3]
    interval = result["summary"]["NEI_I_PAIR_GEO"]
    assert interval["sampleCount"] == 3
    assert float(interval["low"]) <= float(interval["mean"]) <= float(interval["high"])


def test_get_batch_pair_statistics_reports_an_unreadable_batch() -> None:
    """A directory with no batch manifest is an error message, not a raise."""
    result = Api().get_batch_pair_statistics("/no/such/batch", 1, 2)
    assert result["ok"] is False


def test_get_batch_replicate_summary_lists_every_replicate(tmp_path: Path) -> None:
    """Every published replicate appears, own trajectory path, own statistics.

    Home enrichment design doc `20260909-claude-sonnet-5-home-
    enrichment-design.md` (`selby/restricted`), approach B1.
    """
    output = _write_run(tmp_path, n_replicates=3)

    result = Api().get_batch_replicate_summary(str(output))

    assert result["ok"] is True
    assert len(result["replicates"]) == 3
    for replicate in result["replicates"]:
        assert replicate["replicateId"].endswith(("-r001", "-r002", "-r003"))
        assert Path(replicate["trajectoryPath"]).name == "trajectory.tlog"
        assert Path(replicate["trajectoryPath"]).exists()
        assert replicate["statistics"] is not None
        assert set(replicate["statistics"]) == set(report_keys())


def test_get_batch_replicate_summary_omits_statistics_for_a_missing_report(
    tmp_path: Path,
) -> None:
    """A replicate whose own `report.json` was removed still appears, blank."""
    output = _write_run(tmp_path, n_replicates=3)
    (output / "replicate-002" / "report.json").unlink()

    result = Api().get_batch_replicate_summary(str(output))

    assert result["ok"] is True
    assert len(result["replicates"]) == 3
    by_id = {replicate["replicateId"]: replicate for replicate in result["replicates"]}
    blank = [
        replicate
        for replicate in by_id.values()
        if replicate["replicateId"].endswith("-r002")
    ]
    assert len(blank) == 1
    assert blank[0]["statistics"] is None
    others = [
        replicate
        for replicate in result["replicates"]
        if not replicate["replicateId"].endswith("-r002")
    ]
    assert all(replicate["statistics"] is not None for replicate in others)


def test_get_batch_replicate_summary_rejects_an_unreadable_directory(
    tmp_path: Path,
) -> None:
    """A directory with no readable `manifest.json` is a clear error, not a crash."""
    result = Api().get_batch_replicate_summary(str(tmp_path / "does-not-exist"))

    assert result["ok"] is False
    assert "message" in result


def test_get_initial_state_deme_pair_panel_names_the_requested_pair() -> None:
    """The Initial-state preview's on-demand pair view names its own axes."""
    result = Api().get_initial_state_deme_pair_panel(
        _submittable_starter(), first_deme=2, second_deme=4
    )

    assert result["ok"] is True
    panel = result["panel"]
    assert panel["x_label"] == "Deme 2"
    assert panel["y_label"] == "Deme 4"


def test_get_initial_state_deme_pair_panel_permits_a_self_comparison() -> None:
    """`first_deme == second_deme` succeeds for the initial-state preview too."""
    result = Api().get_initial_state_deme_pair_panel(
        _submittable_starter(), first_deme=5, second_deme=5
    )

    assert result["ok"] is True
    panel = result["panel"]
    assert panel["x_label"] == panel["y_label"] == "Deme 5"


def test_get_initial_state_deme_pair_panel_rejects_an_out_of_range_deme() -> None:
    result = Api().get_initial_state_deme_pair_panel(
        _submittable_starter(), first_deme=1, second_deme=999
    )

    assert result["ok"] is False
    assert "message" in result


def test_get_batch_deme_pair_panel_reports_no_replicates_without_raising(
    tmp_path: Path,
) -> None:
    empty_directory = tmp_path / "no-replicates-here"
    empty_directory.mkdir()

    result = Api().get_batch_deme_pair_panel(
        str(empty_directory), first_deme=1, second_deme=2
    )

    assert result["ok"] is False
    assert "message" in result


def test_get_batch_animation_frames_ships_client_ready_pooled_panels(
    tmp_path: Path,
) -> None:
    """The completed batch scrubber's own bridge call returns real, pooled panels.

    Batch trajectory panel design `20260912-claude-sonnet-5-batch-
    trajectory-panel-design.md` (`selby/restricted`) -- `demeCount`/
    `frames[*].panels`' own shape is identical to `get_animation_
    frames`'s scalar return (confirmed directly against that test's
    own assertions, immediately above this one in this file), so the
    page's existing scrubber machinery needs no batch-specific reading
    logic.
    """
    output = _write_run(tmp_path, d=2, n_replicates=3)

    result = Api().get_batch_animation_frames(str(output))

    assert result["ok"] is True
    assert result["demeCount"] == 2
    frames = result["frames"]
    assert isinstance(frames, list)
    assert len(frames) >= 2
    assert frames[0]["generation"] == 0
    for frame in frames:
        panels = frame["panels"]
        assert isinstance(panels, list)
        assert len(panels) == 1
        assert panels[0]["x_label"] == "Deme 1"


def test_get_batch_animation_frames_reports_a_missing_batch_without_raising(
    tmp_path: Path,
) -> None:
    result = Api().get_batch_animation_frames(str(tmp_path / "never-written"))

    assert result["ok"] is False
    assert "message" in result


class _FakeMenuWindow:
    """Minimal `webview.Window` stand-in for `_build_menu`'s own structural test.

    `_build_menu` only ever captures `window.evaluate_js` inside a
    closure (never calling it during construction itself) and reads
    `window.destroy` as a bare, uncalled attribute — a real `webview.
    Window` is not needed to prove the menu's own shape, matching this
    file's own established "exercised as plain Python calls" precedent
    for bridge logic that does not actually touch a live window.
    """

    def __init__(self) -> None:
        self.scripts: list[str] = []

    def evaluate_js(self, script: str) -> None:
        self.scripts.append(script)

    def destroy(self) -> None:
        return None


def test_build_menu_has_exactly_file_run_and_help() -> None:
    """The menu bar has exactly the three menus botanist redesign §3.3 specifies.

    Configure and View are gone entirely (not merely renamed) — every
    field either used to reach, including the three former quick-toggle
    leaves ("Deme weighting"/"Mutation model"/"Convergence statistic")
    and the "Significant digits" submenu, now lives directly on the
    always-visible Configure screen the rail reaches instead
    (`webui/index.html`'s own `screen-configure`). This test's own name
    and assertions were updated alongside that redesign rather than left
    describing a menu bar that no longer matches `_build_menu`'s real
    shape — the same discipline its own prior version (five menus,
    Configure/View included) was written under.
    """
    menus = app_module._build_menu(_FakeMenuWindow())  # type: ignore[arg-type]

    assert [menu.title for menu in menus] == ["File", "Run", "Help"]
    file_items = [item.title for item in menus[0].items if hasattr(item, "title")]
    assert file_items == [
        "New configuration",
        "Close tab",
        "Next tab",
        "Previous tab",
        "Close other tabs",
        "Close all results",
        "Open configuration…",
        "Save configuration…",
        "Load example…",
        "Open run…",
        "Reveal output folder",
        "Quit fim",
    ]
    run_items = [item.title for item in menus[1].items if hasattr(item, "title")]
    # No "Animate" item (`doc/fim-gui-design.md` §5.1): the
    # time slider is simply part of `completed`'s own view now, not a
    # second trigger reachable from a menu -- see `_build_menu`'s own
    # comment on the Run menu.
    assert run_items == ["Run simulation", "Cancel run"]
    help_items = [item.title for item in menus[2].items if hasattr(item, "title")]
    assert help_items == [
        "Desktop help",
        "Configuration reference",
        "Statistics reference",
        "Command-line reference",
        "Documentation on GitHub",
        "Diagnostics…",
        "Create support bundle…",
        "Open log folder",
        "Copy version info",
        "Check for updates",
        "About fim",
    ]


def test_build_menu_dispatches_document_actions_to_workspace() -> None:
    """Native document menu items dispatch through the workspace API."""
    window = _FakeMenuWindow()
    menus = app_module._build_menu(window)  # type: ignore[arg-type]
    actions = {
        item.title: item
        for item in menus[0].items
        if isinstance(item, MenuAction)
        and item.title
        in {
            "New configuration",
            "Close tab",
            "Next tab",
            "Previous tab",
            "Close other tabs",
            "Close all results",
        }
    }
    for action in actions.values():
        action.function()

    assert window.scripts == [
        "setTimeout(() => { fim.menu.newConfiguration() }, 0);",
        "setTimeout(() => { fim.workspace.requestCloseSelected() }, 0);",
        "setTimeout(() => { fim.workspace.selectRelative(1) }, 0);",
        "setTimeout(() => { fim.workspace.selectRelative(-1) }, 0);",
        "setTimeout(() => { fim.closeOtherDocuments() }, 0);",
        "setTimeout(() => { fim.closeAllResultDocuments() }, 0);",
    ]


def _all_menu_titles(nodes: Sequence[Menu | MenuAction | MenuSeparator]) -> list[str]:
    """Recursively collect every `Menu`/`MenuAction` title in a menu tree.

    `MenuSeparator` carries no title at all -- skipped, not defaulted
    to an empty string, the same `hasattr` check every other structural
    test in this file already uses to tell the three node types apart.
    A `Menu` contributes both its own title and every title nested
    inside it, recursively -- the View menu's own "Significant digits"
    submenu is exactly this shape.
    """
    titles: list[str] = []
    for node in nodes:
        if not hasattr(node, "title"):
            continue
        titles.append(node.title)
        if isinstance(node, Menu):
            titles.extend(_all_menu_titles(node.items))
    return titles


def test_no_menu_title_contains_a_paren() -> None:
    """No `Menu`/`MenuAction` title anywhere contains `(` or `)`.

    A real, confirmed crash, not a hypothetical one: the GTK/Linux
    pywebview backend derives a native "detailed action name" straight
    from a menu item's own label text and hands it to `g_menu_item_
    set_detailed_action`, which parses anything after an opening paren
    as GVariant target syntax -- `"3 (default)"` (the View menu's own
    Significant-digits submenu, before this test existed) produced a
    fatal `GLib-GIO-ERROR` that aborted the whole process outright
    (`Trace/breakpoint trap (core dumped)`), invisible on macOS/Windows
    and caught only by CI's own `linux-beta-x64` smoke test. This
    guards the whole class, not just that one label, against every
    title anywhere in the tree -- top-level menus, nested submenus, and
    items alike -- so a future addition fails here, in milliseconds,
    rather than crashing a real Linux build the same way.
    """
    menus = app_module._build_menu(_FakeMenuWindow())  # type: ignore[arg-type]

    titles = _all_menu_titles(menus)

    offenders = [title for title in titles if "(" in title or ")" in title]
    assert offenders == []


def test_open_external_link_opens_the_os_default_browser(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`open_external_link` is a thin `webbrowser.open` call, nothing more.

    The same `_reveal_in_file_browser` precedent this module already
    follows for OS-dispatched actions — no real browser opens in a test.
    """
    opened: list[str] = []
    monkeypatch.setattr(webbrowser, "open", opened.append)

    Api().open_external_link("https://example.invalid/path")

    assert opened == ["https://example.invalid/path"]


def test_check_for_updates_reports_a_newer_release(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        update,
        "latest_release",
        lambda: ("v99.0.0", "https://example.invalid/releases/v99.0.0"),
    )

    result = Api().check_for_updates()

    assert result["ok"] is True
    assert result["available"] is True
    assert result["latest"] == "99.0.0"
    assert result["url"] == "https://example.invalid/releases/v99.0.0"


def test_check_for_updates_reports_current_when_not_newer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        update,
        "latest_release",
        lambda: (f"v{fim_version}", "https://example.invalid/current"),
    )

    result = Api().check_for_updates()

    assert result["ok"] is True
    assert result["available"] is False
    assert result["current"] == fim_version


def test_check_for_updates_reports_a_failed_check_without_raising(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _raise() -> tuple[str, str]:
        raise RuntimeError("update check failed: no network")

    monkeypatch.setattr(update, "latest_release", _raise)

    result = Api().check_for_updates()

    assert result["ok"] is False
    assert "no network" in result["message"]


def test_get_about_info_names_the_installed_version() -> None:
    info = Api().get_about_info()

    assert info["version"] == fim_version
    assert "selby-botany/jost-finite-island-model" in info["repository"]
    assert "AGPL" in info["license"]
    assert info["organization"] == "Marie Selby Botanical Gardens"
    assert info["organization_url"] == "https://selby.org/botany/"
    assert info["copyright_year"] == "2026"
    # `LICENSE.md`'s own branding-exclusion section, disclosed here
    # rather than left for a reader to assume the whole distribution --
    # orchid mark included -- is as freely licensed as `license` alone
    # would suggest.
    assert "Marie Selby Botanical Gardens" in info["branding_note"]
    assert "not covered by this license" in info["branding_note"]


def test_get_about_info_reports_the_dev_checkout_commit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`commit` mirrors `fim.dev_commit()`'s own return value.

    `None` for a release install or frozen build; a short `git` label
    (`g<sha>`, `-dirty`-suffixed for uncommitted local changes) for a
    source-tree `dev` checkout — `fim.__init__._dev_commit_suffix`'s own
    docstring. Monkeypatched here rather than relying on this test
    process's own live value, so the assertion is exact either way.
    """
    monkeypatch.setattr(app_module, "fim_dev_commit", lambda: "abc1234-dirty")

    info = Api().get_about_info()

    assert info["commit"] == "abc1234-dirty"


# --- _save_dialog_path ---


def test_save_dialog_path_returns_none_for_none() -> None:
    assert _save_dialog_path(None) is None


def test_save_dialog_path_returns_none_for_empty_string() -> None:
    assert _save_dialog_path("") is None


def test_save_dialog_path_returns_none_for_empty_tuple() -> None:
    assert _save_dialog_path(()) is None


def test_save_dialog_path_treats_bare_string_as_full_path(tmp_path: Path) -> None:
    # macOS cocoa backend returns a bare str, not a tuple, for SAVE dialogs.
    # Indexing a string with [0] gives the first character ('/'), so the old
    # code silently resolved every save path to Path('/') and the is_dir()
    # guard swallowed it as a cancel.
    target = tmp_path / "config.yaml"
    result = _save_dialog_path(str(target))
    assert result == target


def test_save_dialog_path_treats_tuple_as_sequence(tmp_path: Path) -> None:
    # Non-macOS backends and OPEN dialogs return a tuple.
    target = tmp_path / "config.yaml"
    result = _save_dialog_path((str(target),))
    assert result == target


def test_save_dialog_path_returns_none_for_root_directory() -> None:
    # Older pywebview macOS versions returned ('/',) on cancel.
    assert _save_dialog_path(("/",)) is None


def test_save_dialog_path_returns_none_for_root_string() -> None:
    assert _save_dialog_path("/") is None


def test_main_returns_2_on_a_malformed_fim_log_level(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A bad `FIM_LOG_LEVEL` fails before any window is ever built.

    `main`'s own logging-configuration call is deliberately made before
    `create_window()` (`doc/fim-logging-design.md` §5) — this test relies
    on that ordering to call the real `main()` safely, with no window/
    `webview.start()` reached at all: a malformed value raises before
    `create_window()` is ever called. `argv=[]`, not the default `None`
    (which would make `_gui_argument_parser().parse_args` -- `main`'s own
    first line -- parse the *real* `sys.argv`, i.e. this test suite's own
    invocation arguments, not `fim-gui`'s own flags at all): confirmed
    live to fail under a bare `pytest test/gui/test_app_api.py -n 0`
    invocation, whose own leftover argv this parser does not recognize,
    while passing coincidentally under `-n auto` (each xdist worker gets
    its own, argv-free `sys.argv[0]`) -- exactly the kind of test-runner-
    dependent, not code-dependent, non-determinism this project's own
    testing standard forbids.
    """
    monkeypatch.setenv("FIM_LOG_LEVEL", "verbose")

    status = app_module.main([])

    assert status == 2
    assert "unknown log level 'verbose'" in capsys.readouterr().err


def _stub_main_past_logging_config(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stub everything `main` does after logging configuration succeeds.

    A test whose own `main([...])` call is expected to *succeed*
    (`status == 0`) would otherwise fall straight through into a real
    `create_window()` + blocking `webview.start()` -- confirmed live: an
    early version of the two tests below hung the whole test run
    waiting for a real window only a human could close. Also stubs
    `_start_shutdown_deadman`: left real, its own daemon thread would
    still be sleeping toward a real `os._exit(3)` (`_SHUTDOWN_DEADMAN_
    SECONDS`, 20s) long after this test itself returns, an even worse
    hazard than the hang -- it would kill this entire worker process
    out from under whatever unrelated test happens to be running 20
    seconds later. `_install_shutdown_signal_handlers` is stubbed for the
    identical reason, one level earlier: left real, it would install real
    `signal.signal()` handlers -- process-global, not per-test -- into
    this worker for the rest of the suite.
    """
    monkeypatch.setattr(app_module, "create_window", lambda **_kwargs: object())
    monkeypatch.setattr(webview, "start", lambda **_kwargs: None)
    monkeypatch.setattr(
        app_module, "_build_menu", lambda _window, _quit_action=None: []
    )
    monkeypatch.setattr(app_module, "_start_shutdown_deadman", lambda _timeout: None)
    monkeypatch.setattr(
        app_module, "_install_shutdown_signal_handlers", lambda _api, _timeout: None
    )


def test_main_logging_config_flag_wins_over_fim_logging_config_env_var(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """`--logging-config` takes precedence over `FIM_LOGGING_CONFIG`, same call.

    Confirmed via a deliberately *invalid* env-var file: if the flag did
    not win, `main` would fail trying to read the missing env-var path
    instead of successfully applying the flag's own valid one.
    """
    _stub_main_past_logging_config(monkeypatch)
    log_file = tmp_path / "flag.log"
    flag_config = tmp_path / "flag-logging.yaml"
    flag_config.write_text(
        f"""
version: 1
disable_existing_loggers: false
handlers:
  file:
    class: logging.FileHandler
    filename: {log_file}
loggers:
  fim:
    level: INFO
    handlers: [file]
    propagate: false
""",
        encoding="utf-8",
    )
    monkeypatch.setenv("FIM_LOGGING_CONFIG", str(tmp_path / "does-not-exist.yaml"))

    status = app_module.main(["--logging-config", str(flag_config)])

    assert status == 0
    assert log_file.is_file()


def test_main_honors_fim_logging_config_env_var_with_no_flag(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """`FIM_LOGGING_CONFIG` alone (no `--logging-config`) is honored.

    Regression test: `launch_gui`'s own `gui_main([])` call means
    `arguments.logging_config` is always `None` for every `fim.launcher`-
    dispatched GUI launch -- before this env-var check existed here,
    that call path silently reconfigured logging from `FIM_LOG_LEVEL`
    alone, discarding `fim.launcher.main`'s own earlier, correct
    `FIM_LOGGING_CONFIG`-based configuration -- caught live while adding
    coverage for this exact call path.
    """
    _stub_main_past_logging_config(monkeypatch)
    log_file = tmp_path / "env.log"
    config_path = tmp_path / "env-logging.yaml"
    config_path.write_text(
        f"""
version: 1
disable_existing_loggers: false
handlers:
  file:
    class: logging.FileHandler
    filename: {log_file}
loggers:
  fim:
    level: INFO
    handlers: [file]
    propagate: false
""",
        encoding="utf-8",
    )
    monkeypatch.setenv("FIM_LOGGING_CONFIG", str(config_path))

    status = app_module.main([])

    assert status == 0
    assert log_file.is_file()


def test_main_applies_root_results_directory_log_directory_and_preferences_file(
    tmp_path: Path,
) -> None:
    """`--root`/`-R`/`--log-directory`/`--preferences-file` reach the real overrides.

    `main` itself never publishes a window in this test (a malformed
    `--logging-config` still raises before `create_window()`, the same
    ordering `test_main_returns_2_on_a_malformed_fim_log_level` relies
    on) -- this exercises only the override-application lines that run
    just before that.
    """
    root = tmp_path / "root"
    results = tmp_path / "results"
    logs = tmp_path / "logs"
    preferences_path = tmp_path / "preferences.json"

    status = app_module.main(
        [
            "--root",
            str(root),
            "--results-directory",
            str(results),
            "--log-directory",
            str(logs),
            "--preferences-file",
            str(preferences_path),
            "--logging-config",
            str(tmp_path / "does-not-exist.yaml"),
        ]
    )

    assert status == 2
    assert paths.root_override() == root
    assert paths.results_directory_override() == results
    assert paths.log_directory_override() == logs
    assert preferences_file_override() == preferences_path


@pytest.mark.parametrize(
    ("screen", "expected"),
    [
        ((1440, 900), (1296, 729)),
        ((1920, 1080), (1728, 972)),
        ((2560, 1440), (1920, 1080)),
        ((1366, 768), (1228, 691)),
        ((1024, 768), (921, 518)),
    ],
)
def test_initial_window_size_is_the_largest_polite_16_by_9(
    screen: tuple[int, int], expected: tuple[int, int]
) -> None:
    """The window is 16:9, inside the display with a margin, and capped."""
    width, height = app_module.initial_window_size(*screen)

    assert (width, height) == expected
    assert abs(width / height - 16 / 9) < 0.01
    assert width <= screen[0] * 0.9 + 1
    assert height <= screen[1] * 0.9 + 1


def test_deleting_a_study_leaves_its_experiment_without_a_dangling_listing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """After a Study is deleted, its Experiment counts and lists only what exists."""
    _use_isolated_results_directory(tmp_path, monkeypatch)
    api = Api()
    study_id = api.create_study("Ring")["studyId"]
    experiment_id = api.create_experiment("Migration")["experimentId"]
    api.add_study_to_experiment(experiment_id, study_id)

    api.delete_study(study_id)

    (experiment,) = api.list_experiments()
    assert experiment["studyIds"] == []
    assert experiment["studyCount"] == 0


def test_list_studies_reports_closed_and_a_lifecycle_summary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Home receives each group's open/closed flag and its derived summary."""
    results = _use_isolated_results_directory(tmp_path, monkeypatch)
    api = Api()
    study_id = api.create_study("Ring")["studyId"]
    _write_run_under(results, "run-a", seed=1, study_id=study_id)
    experiment_id = api.create_experiment("Topology")["experimentId"]
    api.add_study_to_experiment(experiment_id, study_id)

    assert api.set_study_closed(study_id, True) == {"ok": True, "closed": True}
    assert api.set_experiment_closed(experiment_id, True) == {
        "ok": True,
        "closed": True,
    }

    (study,) = [entry for entry in api.list_studies() if entry["studyId"] == study_id]
    assert study["closed"] is True
    assert study["lifecycle"] == {
        "states": {"completed": 1},
        "runs": 1,
        "unmaterialized": 0,
        "active": 0,
    }
    (experiment,) = api.list_experiments()
    assert experiment["closed"] is True
    assert experiment["lifecycle"]["runs"] == 1

    assert api.set_study_closed(study_id, False) == {"ok": True, "closed": False}
    assert api.set_experiment_closed(experiment_id, False) == {
        "ok": True,
        "closed": False,
    }


def test_set_study_closed_reports_a_refusal_as_a_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A missing or default group is a message, never an exception."""
    _use_isolated_results_directory(tmp_path, monkeypatch)
    api = Api()
    groups.ensure_default_study()

    missing = api.set_study_closed("study-missing", True)
    default = api.set_study_closed(groups.DEFAULT_STUDY_ID, True)
    experiment = api.set_experiment_closed(groups.DEFAULT_EXPERIMENT_ID, True)

    assert missing["ok"] is False
    assert "no such study" in missing["message"]
    assert default["ok"] is False
    assert "always stays open" in default["message"]
    assert experiment["ok"] is False


def test_list_experiments_heals_studies_deleted_by_the_old_behavior(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A manifest left naming a missing Study is repaired when Home lists it."""
    _use_isolated_results_directory(tmp_path, monkeypatch)
    api = Api()
    study_id = api.create_study("Ring")["studyId"]
    experiment_id = api.create_experiment("Migration")["experimentId"]
    api.add_study_to_experiment(experiment_id, study_id)
    groups.study_manifest_path(study_id).unlink()

    (experiment,) = api.list_experiments()

    assert experiment["studyCount"] == 0


def test_delete_study_runs_empties_a_study_and_keeps_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    results = _use_isolated_results_directory(tmp_path, monkeypatch)
    api = Api()
    study_id = api.create_study("Ring")["studyId"]
    output = _write_run_under(results, "run-a", seed=1, study_id=study_id)

    result = api.delete_study_runs(study_id)

    assert result == {
        "ok": True,
        "deletedRunCount": 1,
        "keptRunCount": 0,
        "readOnlyRunCount": 0,
    }
    assert not output.exists()
    (study,) = api.list_studies()
    assert study["runCount"] == 0
    assert api.delete_study_runs("study-ffffffff")["ok"] is False


def test_deleting_the_built_in_default_study_empties_it_instead(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    results = _use_isolated_results_directory(tmp_path, monkeypatch)
    api = Api()
    default = groups.ensure_default_study()
    output = _write_run_under(results, "run-a", seed=1, study_id=default.study_id)

    api.delete_study(default.study_id)

    assert not output.exists()
    assert groups.get_study(default.study_id).run_count == 0
    (experiment,) = api.list_experiments()
    assert experiment["studyIds"] == [default.study_id]


def test_deleting_the_built_in_default_experiment_keeps_both_containers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    results = _use_isolated_results_directory(tmp_path, monkeypatch)
    api = Api()
    default = groups.ensure_default_study()
    other = api.create_study("Other")["studyId"]
    api.add_study_to_experiment(groups.DEFAULT_EXPERIMENT_ID, other)
    output = _write_run_under(results, "run-a", seed=1, study_id=default.study_id)

    result = api.delete_experiment(groups.DEFAULT_EXPERIMENT_ID)

    assert result["ok"] is True
    assert not output.exists()
    assert groups.get_study(default.study_id).run_count == 0
    assert [s["studyId"] for s in api.list_studies()] == [default.study_id]
    (experiment,) = api.list_experiments()
    assert experiment["studyIds"] == [default.study_id]


def test_deleting_a_run_unlinks_it_from_every_study(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    results = _use_isolated_results_directory(tmp_path, monkeypatch)
    api = Api()
    study_id = api.create_study("Ring")["studyId"]
    output = _write_run_under(results, "run-a", seed=1, study_id=study_id)

    api.delete_runs([str(output)])

    (study,) = api.list_studies()
    assert study["runCount"] == 0


def test_delete_study_reports_the_runs_it_kept_because_another_study_links_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    results = _use_isolated_results_directory(tmp_path, monkeypatch)
    api = Api()
    first = api.create_study("First")["studyId"]
    second = api.create_study("Second")["studyId"]
    shared = _write_run_under(results, "run-shared", seed=1, study_id=first)
    groups.add_run_to_study(second, shared)
    own = _write_run_under(results, "run-own", seed=2, study_id=first)

    result = api.delete_study(first)

    assert result == {
        "ok": True,
        "deletedRunCount": 1,
        "keptRunCount": 1,
        "readOnlyRunCount": 0,
    }
    assert shared.exists()
    assert not own.exists()


def test_explore_predictions_count_individuals_and_multiply_by_ploidy() -> None:
    """225 diploid individuals predict exactly what 450 haploid ones do."""
    api = Api()

    diploid = api.get_equilibrium_predictions("225", "0.001", "0.00003", "20", "2")
    haploid = api.get_equilibrium_predictions("450", "0.001", "0.00003", "20", "1")

    assert diploid["ok"] is True
    assert diploid["predictions"] == haploid["predictions"]
    assert diploid["qualifications"] == haploid["qualifications"]


def test_explore_ploidy_defaults_to_haploid_so_older_callers_keep_their_meaning() -> (
    None
):
    """No ploidy argument means N is the gene-copy count, as before."""
    api = Api()

    assert api.get_equilibrium_predictions(
        "450", "0.001", "0.00003", "20"
    ) == api.get_equilibrium_predictions("450", "0.001", "0.00003", "20", "1")


@pytest.mark.parametrize("bad", ["0", "5", "diploid", ""])
def test_explore_rejects_a_ploidy_outside_one_to_four(bad: str) -> None:
    """Every Explore method refuses an unusable ploidy with one message."""
    api = Api()

    calls = (
        api.get_equilibrium_predictions("450", "0.001", "0.00003", "20", bad),
        api.get_equilibrium_sweep("m", "450", "0.001", "0.00003", "20", bad),
        api.get_equilibrium_grid("m", "d", "450", "0.001", "0.00003", "20", bad),
        api.get_equilibrium_curve("m", [0.01], "450", "0.001", "0.00003", "20", bad),
    )

    for result in calls:
        assert result == {"ok": False, "message": "ploidy must be 1, 2, 3 or 4"}


def test_explore_sweeps_the_n_axis_in_individuals() -> None:
    """The axis values are individuals; each is evaluated at value * ploidy."""
    api = Api()

    curve = api.get_equilibrium_curve(
        "N", [100, 200], "225", "0.001", "0.00003", "20", "2"
    )
    reference = api.get_equilibrium_curve(
        "N", [200, 400], "450", "0.001", "0.00003", "20", "1"
    )

    assert [point["x"] for point in curve["points"]] == [100, 200]
    for mine, theirs in zip(curve["points"], reference["points"], strict=True):
        assert {k: v for k, v in mine.items() if k != "x"} == {
            k: v for k, v in theirs.items() if k != "x"
        }


def test_explore_grid_and_sweep_evaluate_at_gene_copies() -> None:
    """The held N of a sweep or a grid is individuals times ploidy too."""
    api = Api()

    sweep = api.get_equilibrium_sweep("m", "225", "0.001", "0.00003", "20", "2")
    reference = api.get_equilibrium_sweep("m", "450", "0.001", "0.00003", "20", "1")
    grid = api.get_equilibrium_grid("m", "d", "225", "0.001", "0.00003", "20", "2")
    grid_reference = api.get_equilibrium_grid(
        "m", "d", "450", "0.001", "0.00003", "20", "1"
    )

    assert sweep["points"] == reference["points"]
    assert grid["values"] == grid_reference["values"]


def test_list_studies_counts_only_the_member_runs_that_exist(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`runCount` is the length of `runDirectories`, not the manifest's own count."""
    results = tmp_path / "results"
    results.mkdir()
    monkeypatch.setattr(paths, "results_directory", lambda: results)
    real = results / "run-real"
    real.mkdir()
    study = groups.create_study("Stale", results=results)
    groups.write_study_manifest(
        groups.study_manifest_path(study.study_id, results=results),
        replace(
            study,
            run_directories=(
                str(real),
                str(tmp_path / "gone-1"),
                str(tmp_path / "gone-2"),
            ),
        ),
    )

    (row,) = Api().list_studies()

    assert row["runDirectories"] == [str(real)]
    assert row["runCount"] == 1


# -- Names, descriptions and documentation (`webui/screens/details.js`) ------


def test_create_study_and_experiment_store_documentation_and_list_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Documentation given at creation is listed; blank text is stored as unset."""
    _use_isolated_results_directory(tmp_path, monkeypatch)
    api = Api()

    api.create_experiment("Topology", "  ", "Long-running goal.")
    api.create_study("Ring sweep", "One line.", None, "Why a ring.")

    [experiment] = api.list_experiments()
    [study] = api.list_studies()
    assert (experiment["description"], experiment["documentation"]) == (
        None,
        "Long-running goal.",
    )
    assert (study["description"], study["documentation"]) == (
        "One line.",
        "Why a ring.",
    )


def test_update_study_and_experiment_details_round_trip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The details dialog's Save replaces name, description and documentation."""
    _use_isolated_results_directory(tmp_path, monkeypatch)
    api = Api()
    study_id = api.create_study("Old")["studyId"]
    experiment_id = api.create_experiment("Old")["experimentId"]

    saved_study = api.update_study_details(study_id, "New", "Line.", "Notes.")
    saved_experiment = api.update_experiment_details(experiment_id, "E", "", "Doc.")

    assert saved_study == {
        "ok": True,
        "details": {
            "kind": "study",
            "id": study_id,
            "name": "New",
            "description": "Line.",
            "documentation": "Notes.",
            "readOnly": False,
        },
    }
    assert saved_experiment["details"]["description"] is None
    assert api.get_details("study", study_id) == saved_study
    assert api.get_details("experiment", experiment_id) == saved_experiment


def test_update_details_reports_a_blank_name_or_unknown_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed save leaves a message for the dialog, and changes nothing."""
    _use_isolated_results_directory(tmp_path, monkeypatch)
    api = Api()
    study_id = api.create_study("Kept")["studyId"]

    blank = api.update_study_details(study_id, "  ", "", "")
    unknown = api.update_experiment_details("experiment-ffffffff", "E", "", "")

    assert blank == {"ok": False, "message": "study name must not be blank"}
    assert unknown == {
        "ok": False,
        "message": "no such experiment: experiment-ffffffff",
    }
    assert api.list_studies()[0]["name"] == "Kept"
    assert api.get_details("study", "study-ffffffff")["ok"] is False
    assert api.get_details("nonsense", study_id) == {
        "ok": False,
        "message": "unknown kind: nonsense",
    }


def test_update_run_details_writes_the_sidecar_and_home_lists_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A run's name and description are saved and shown in its Home row."""
    results = _use_isolated_results_directory(tmp_path, monkeypatch)
    output = _write_run_under(results, "run-a")
    api = Api()

    saved = api.update_run_details(str(output), " Baseline ", "Low m control.")

    assert saved == {
        "ok": True,
        "details": {
            "kind": "run",
            "id": str(output),
            "name": "Baseline",
            "description": "Low m control.",
            "directoryName": output.name,
            "readOnly": False,
        },
    }
    assert api.get_details("run", str(output)) == saved
    study_id = groups.DEFAULT_STUDY_ID
    [row] = api.get_study_run_summary(study_id)["runs"]
    assert (row["name"], row["description"]) == ("Baseline", "Low m control.")


def test_update_run_details_clears_with_blank_text_and_rejects_a_non_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Blank clears a field; a directory with no manifest is not a run."""
    results = _use_isolated_results_directory(tmp_path, monkeypatch)
    output = _write_run_under(results, "run-a")
    api = Api()
    api.update_run_details(str(output), "Named", "Described")

    cleared = api.update_run_details(str(output), "", "")

    assert (cleared["details"]["name"], cleared["details"]["description"]) == (
        None,
        None,
    )
    assert api.update_run_details(str(tmp_path), "X", "")["ok"] is False


def test_get_run_context_names_a_runs_study_and_experiment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A run filed in a chosen Study is shown under it, not under the default."""
    results = _use_isolated_results_directory(tmp_path, monkeypatch)
    output = _write_run_under(results, "run-a")
    api = Api()
    experiment_id = api.create_experiment("Topology", "Ring vs island.")["experimentId"]
    study_id = api.create_study("Ring sweep", "", experiment_id)["studyId"]
    api.add_run_to_study(study_id, str(output))
    api.update_run_details(str(output), "Baseline", "")

    context = api.get_run_context(str(output))

    assert context["run"]["name"] == "Baseline"
    assert context["study"]["id"] == study_id
    assert context["experiment"] == {
        "kind": "experiment",
        "id": experiment_id,
        "name": "Topology",
        "description": "Ring vs island.",
        "documentation": None,
        "readOnly": False,
    }


def test_get_run_context_before_a_run_uses_the_selected_or_default_study(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With no run yet, the title names the chosen Study's Experiment."""
    _use_isolated_results_directory(tmp_path, monkeypatch)
    api = Api()
    experiment_id = api.create_experiment("Topology")["experimentId"]
    study_id = api.create_study("Ring sweep", "", experiment_id)["studyId"]

    chosen = api.get_run_context(None, study_id)
    before_default = api.get_run_context()
    api.ensure_default_study()
    default = api.get_run_context()

    assert chosen["run"] is None
    assert chosen["experiment"]["id"] == experiment_id
    # Read only: asking for the default never creates it.
    assert (before_default["study"], before_default["experiment"]) == (None, None)
    assert default["study"]["id"] == groups.DEFAULT_STUDY_ID
    assert default["experiment"]["name"] == groups.DEFAULT_EXPERIMENT_NAME
    assert api.get_run_context(None, "study-ffffffff")["study"] is None


def test_attach_finished_run_writes_configures_run_name_and_keeps_the_rest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Configure's run name lands in the sidecar; a blank field keeps the old one."""
    results = _use_isolated_results_directory(tmp_path, monkeypatch)
    output = _write_run_under(results, "run-a")
    Api().update_run_details(str(output), "Earlier", "Kept description.")

    app_module._attach_finished_run_to_study(
        None, output, app_module.RunDetails("Typed name", None)
    )

    details = Api().get_details("run", str(output))["details"]
    assert (details["name"], details["description"]) == (
        "Typed name",
        "Kept description.",
    )


def test_only_the_first_ping_logs_the_page_connected_milestone(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """The page reaching the bridge is logged once, as an INFO milestone."""
    api = Api(preferences_path=tmp_path / "preferences.json")

    with caplog.at_level(logging.INFO, logger="fim.gui.app"):
        assert api.ping() == "pong"
        assert api.ping() == "pong"

    milestones = [
        record
        for record in caplog.records
        if record.getMessage() == "the page connected to the bridge"
    ]
    assert len(milestones) == 1
    assert milestones[0].levelno == logging.INFO


def test_a_configuration_given_at_launch_is_taken_once(tmp_path: Path) -> None:
    """The page gets the launch configuration's form values exactly once."""
    configuration = tmp_path / "lou-config.yaml"
    configuration.write_text(
        cli.STARTER_CONFIG.replace("N: 225", "N: 37"), encoding="utf-8"
    )
    api = Api(preferences_path=tmp_path / "preferences.json")

    api.queue_startup_configuration(configuration)
    first = api.take_startup_configuration()
    second = api.take_startup_configuration()

    assert first["ok"] is True
    assert first["label"] == "lou-config"
    assert first["values"]["N"] == "37"
    assert "runSettings" in first
    assert second == {"ok": False, "message": ""}
    assert api.get_startup_warnings() == []


def test_a_configuration_that_does_not_load_becomes_a_startup_warning(
    tmp_path: Path,
) -> None:
    """A bad launch file is reported in the warning banner, not a failed launch."""
    configuration = tmp_path / "broken.yaml"
    configuration.write_text("N: [unclosed\n", encoding="utf-8")
    api = Api(preferences_path=tmp_path / "preferences.json")

    api.queue_startup_configuration(configuration)

    assert api.take_startup_configuration() == {"ok": False, "message": ""}
    (warning,) = api.get_startup_warnings()
    assert warning.startswith(f"Could not open {configuration}: ")
