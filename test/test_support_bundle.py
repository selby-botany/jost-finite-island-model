"""Unit tests for `fim.support_bundle`: what a problem-report zip holds.

The home folder, results, logs, and preferences are all redirected into
`tmp_path`, `diagnostics.collect` is replaced by a fixed report, and
every modification time is set explicitly, so each test is a pure
function of its commit.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest

import fim
from fim import crash_reports, diagnostics, paths, support_bundle
from fim.diagnostics import Check

# A fixed base for modification times, so "newest" never depends on
# how fast the test wrote its files.
_BASE_MTIME = 1_800_000_000


@dataclass(frozen=True)
class Locations:
    """Where a test's fake installation lives."""

    home: Path
    logs: Path
    results: Path
    preferences: Path


@pytest.fixture
def locations(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Locations]:
    """Lay out a fake frozen install under a fake home folder.

    Yields:
        The home, log, results, and preferences locations, all inside
        `tmp_path / "home"`, the way a frozen build keeps them.
    """
    home = tmp_path / "home"
    logs = home / "fim" / "logs"
    results = home / "fim" / "results"
    preferences = home / "config" / "preferences.json"
    for folder in (logs, results, preferences.parent):
        folder.mkdir(parents=True)
    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.setattr(paths, "results_directory", lambda: results)
    monkeypatch.setattr(paths, "default_log_file", lambda _root=None: logs / "fim.log")
    monkeypatch.setattr(diagnostics, "preferences_file", lambda: preferences)
    monkeypatch.setattr(
        diagnostics,
        "collect",
        lambda **_options: [Check("storage", "ok", f"results: {results}")],
    )
    for name in diagnostics.ONEDRIVE_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    yield Locations(home, logs, results, preferences)


def _write(path: Path, text: str, mtime_offset: int = 0) -> Path:
    """Write `text` to `path` with a fixed modification time."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    stamp = _BASE_MTIME + mtime_offset
    os.utime(path, (stamp, stamp))
    return path


def _make_run(results: Path, name: str, mtime_offset: int) -> Path:
    """Create a run folder with every file a run writes, small and large."""
    run = results / name
    for file_name in support_bundle.RUN_FILES:
        _write(run / file_name, f'{{"run": "{name}"}}\n', mtime_offset)
    _write(run / "trajectory.tlog", "binary-ish", mtime_offset)
    _write(run / "scatter.png", "image", mtime_offset)
    _write(run / "replicate-001" / "manifest.json", "{}", mtime_offset)
    # The manifest's time is what orders runs; set it last.
    _write(run / "manifest.json", f'{{"run": "{name}"}}\n', mtime_offset)
    return run


def _names(bundle: support_bundle.BundlePlan) -> list[str]:
    """Return the planned archive names, in order."""
    return [entry.archive_name for entry in bundle.entries]


def test_the_plan_holds_diagnostics_logs_preferences_and_recent_runs(
    locations: Locations,
) -> None:
    """Each kind of file lands in its own place in the archive."""
    _write(locations.logs / "fim.log", "started\n")
    _write(locations.logs / "fim.log.1", "older\n")
    _write(locations.logs / "doctor-20261210-100000.txt", "report\n")
    _write(locations.preferences, "{}\n")
    _make_run(locations.results, "20261210-a", 1)

    names = _names(support_bundle.plan())

    assert names[0] == "diagnostics.txt"
    assert "logs/fim.log" in names
    assert "logs/fim.log.1" in names
    assert "logs/doctor-20261210-100000.txt" in names
    assert "preferences.json" in names
    assert {f"runs/20261210-a/{name}" for name in support_bundle.RUN_FILES} <= set(
        names
    )


def test_runs_leave_out_bulk_data_checkpoints_and_bundled_examples(
    locations: Locations,
) -> None:
    """Only a run's settings and summaries go in, never its bulk data.

    The examples every install ships are identical everywhere, so even
    when they are the newest runs they are not sent.
    """
    run = _make_run(locations.results, "objects/obj-a", 1)
    _write(run / "checkpoints" / "ckpt-1" / "manifest.json", "{}", 2)
    _make_run(locations.results, "examples/dear-nolan-low", 30)

    names = _names(support_bundle.plan())

    assert not [name for name in names if name.endswith((".tlog", ".png"))]
    assert not [name for name in names if "replicate-" in name]
    assert not [name for name in names if "checkpoints" in name]
    assert not [name for name in names if "examples/" in name]
    assert "runs/objects/obj-a/run.json" in names
    assert "runs/objects/obj-a/gui-form.json" in names


def test_the_gui_form_file_name_matches_the_desktop_app_constant() -> None:
    """`RUN_FILES` spells out `GUI_FORM_FILE_NAME` without importing the GUI."""
    source = (
        Path(support_bundle.__file__).parent / "gui" / "object_bridge.py"
    ).read_text(encoding="utf-8")

    assert 'GUI_FORM_FILE_NAME: Final = "gui-form.json"' in source
    assert "gui-form.json" in support_bundle.RUN_FILES


def test_only_the_most_recent_runs_are_included(locations: Locations) -> None:
    """`run_count` picks the newest runs by manifest time, even when nested."""
    for index in range(4):
        _make_run(locations.results, f"run-{index}", index)
    _make_run(locations.results, "study/experiment/run-nested", 10)
    _make_run(locations.results, ".index/run-hidden", 20)

    names = _names(support_bundle.plan(run_count=2))
    runs = sorted(
        {name.rsplit("/", 1)[0] for name in names if name.startswith("runs/")}
    )

    assert runs == ["runs/run-3", "runs/study/experiment/run-nested"]


def test_zero_runs_or_no_results_folder_includes_no_runs(
    locations: Locations,
) -> None:
    """`--runs 0` and a fresh install both produce a bundle without runs."""
    _make_run(locations.results, "run-a", 1)
    assert not [n for n in _names(support_bundle.plan(run_count=0)) if "runs/" in n]

    locations.results.rename(locations.results.with_name("moved"))
    assert not [n for n in _names(support_bundle.plan()) if "runs/" in n]


def test_only_the_newest_crash_and_doctor_reports_are_included(
    locations: Locations,
) -> None:
    """Old reports are dropped; the newest of each kind are kept."""
    extra = 2
    for index in range(support_bundle.MAX_CRASH_REPORTS + extra):
        _write(locations.logs / f"crash-{index:03d}.txt", "trace\n", index)
    for index in range(support_bundle.MAX_DOCTOR_REPORTS + extra):
        _write(locations.logs / f"doctor-{index:03d}.txt", "report\n", index)

    names = _names(support_bundle.plan())
    crashes = [name for name in names if name.startswith("logs/crash-")]
    doctors = [name for name in names if name.startswith("logs/doctor-")]

    assert len(crashes) == support_bundle.MAX_CRASH_REPORTS
    assert "logs/crash-000.txt" not in crashes
    assert "logs/crash-021.txt" in crashes
    assert len(doctors) == support_bundle.MAX_DOCTOR_REPORTS
    assert doctors[-1] == "logs/doctor-004.txt"


def test_the_native_fault_log_is_included_only_when_it_has_content(
    locations: Locations,
) -> None:
    """An empty fault log says nothing, so it is left out."""
    faults = locations.logs / crash_reports.NATIVE_FAULT_LOG_NAME
    _write(faults, "")
    assert "logs/native-faults.log" not in _names(support_bundle.plan())

    _write(faults, "Fatal Python error\n")
    assert "logs/native-faults.log" in _names(support_bundle.plan())


def test_preferences_are_left_out_when_the_gui_cannot_be_imported(
    locations: Locations, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A build without the GUI still bundles everything else."""
    _write(locations.preferences, "{}\n")

    def unavailable() -> Path:
        raise ImportError("no GUI")

    monkeypatch.setattr(diagnostics, "preferences_file", unavailable)

    assert "preferences.json" not in _names(support_bundle.plan())


def test_an_oversized_file_is_skipped_and_named_in_the_readme(
    locations: Locations, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A huge log does not bloat the email; the README says it was left out."""
    monkeypatch.setattr(support_bundle, "MAX_FILE_BYTES", 10)
    _write(locations.logs / "fim.log", "x" * 11)

    bundle = support_bundle.plan()
    saved = support_bundle.create(bundle, tmp_path / "out")

    assert "logs/fim.log" not in _names(bundle)
    assert len(bundle.skipped) == 1
    with zipfile.ZipFile(saved) as archive:
        readme = archive.read("README.txt").decode("utf-8")
    assert "Skipped:" in readme
    assert "fim.log (11 bytes" in readme


def test_create_writes_one_complete_zip_with_the_home_path_hidden(
    locations: Locations, tmp_path: Path
) -> None:
    """Every text member shows `~` for the home folder, in every spelling."""
    home = str(locations.home)
    _write(locations.logs / "fim.log", f"results directory {home}/fim/results\n")
    escaped = json.dumps({"results": home + "\\fim"})
    _write(locations.preferences, escaped + "\n")
    destination = tmp_path / "out"

    saved = support_bundle.create(support_bundle.plan(), destination)

    assert saved.parent == destination
    assert saved.name.startswith(f"fim-support-{fim.__version__}-")
    assert saved.suffix == ".zip"
    assert not list(destination.glob("*.partial"))
    with zipfile.ZipFile(saved) as archive:
        members = archive.namelist()
        texts = {name: archive.read(name).decode("utf-8") for name in members}
    assert members[0] == "README.txt"
    assert "- logs/fim.log (" in texts["README.txt"]
    assert texts["logs/fim.log"] == "results directory ~/fim/results\n"
    assert home not in texts["diagnostics.txt"]
    assert "~/fim/results" in texts["diagnostics.txt"]
    assert home not in texts["preferences.json"]
    assert home.replace("\\", "\\\\") not in texts["preferences.json"]


def test_scrubbing_leaves_binary_data_alone() -> None:
    """Bytes that are not UTF-8 text are copied as they are."""
    data = b"\xff\xfe/home/botanist"

    assert support_bundle._scrub(data, "/home/botanist") == data


def test_scrubbing_covers_windows_paths_in_every_spelling() -> None:
    r"""Backslash, forward-slash, and JSON-escaped forms all become `~`."""
    home = "C:\\Users\\botanist"
    text = "C:\\Users\\botanist\\fim C:/Users/botanist/fim C:\\\\Users\\\\botanist"

    scrubbed = support_bundle._scrub(text.encode("utf-8"), home).decode("utf-8")

    assert scrubbed == "~\\fim ~/fim ~"


def test_the_file_name_names_the_version_and_the_time() -> None:
    """The name sorts by time and says which build made it."""
    moment = dt.datetime(2026, 12, 10, 11, 30, 5, tzinfo=dt.UTC)

    name = support_bundle.bundle_file_name(moment)

    assert name == f"fim-support-{fim.__version__}-20261210-113005.zip"


@pytest.mark.parametrize(
    ("existing", "onedrive", "expected"),
    [
        (["Desktop", "OneDrive/Desktop", "Downloads"], True, "Desktop"),
        (["OneDrive/Desktop", "Downloads"], True, "OneDrive/Desktop"),
        (["OneDrive/Desktop", "Downloads"], False, "Downloads"),
        ([], False, ""),
    ],
)
def test_the_default_destination_is_the_first_visible_folder(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    existing: list[str],
    onedrive: bool,
    expected: str,
) -> None:
    """Desktop, then a OneDrive Desktop, then Downloads, then home."""
    home = tmp_path / "home"
    home.mkdir()
    for folder in existing:
        (home / folder).mkdir(parents=True)
    monkeypatch.setattr(Path, "home", lambda: home)
    for name in diagnostics.ONEDRIVE_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    if onedrive:
        monkeypatch.setenv("OneDrive", str(home / "OneDrive"))

    assert support_bundle.default_destination() == home / expected
