"""Unit tests for `fim.diagnostics`: the checks behind `fim doctor`.

Every location the checks read is redirected into `tmp_path`, and every
platform-specific source (the Windows registry, `gi`, `IsWow64Process2`,
`sysctl`) is replaced by a stand-in, so each test is a pure function of
its commit on any platform.
"""

from __future__ import annotations

import platform
import sys
import tempfile
import types
from collections.abc import Iterator
from pathlib import Path

import pytest

from fim import crash_reports, diagnostics, paths
from fim.diagnostics import Check


@pytest.fixture
def locations(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """Point every location the checks inspect into `tmp_path`.

    Yields:
        `tmp_path`, holding `results/`, `logs/`, `preferences/`, `temp/`.
    """
    for name in ("results", "logs", "preferences", "temp"):
        (tmp_path / name).mkdir()
    monkeypatch.setattr(paths, "results_directory", lambda: tmp_path / "results")
    monkeypatch.setattr(
        paths, "default_log_file", lambda _root=None: tmp_path / "logs" / "fim.log"
    )
    monkeypatch.setattr(
        diagnostics,
        "_preferences_file",
        lambda: tmp_path / "preferences" / "preferences.json",
    )
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path / "temp"))
    for name in diagnostics._ONEDRIVE_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    yield tmp_path


def _by_name(checks: list[Check]) -> dict[str, Check]:
    """Index checks by name."""
    return {check.name: check for check in checks}


def test_the_report_is_a_checklist_with_details_and_a_summary() -> None:
    """Each check is one status line, details indented, then the counts."""
    checks = [
        Check("storage", "ok", "every location is writable", ("results: /r",)),
        Check("web view", "problem", "WebKitGTK 4.1 was not found"),
        Check("OneDrive", "warning", "results are inside a OneDrive folder"),
    ]

    report = diagnostics.format_report(checks)

    lines = report.splitlines()
    assert lines[0] == "fim diagnostic report"
    assert "[ok]       storage: every location is writable" in lines
    assert "           results: /r" in lines
    assert "[problem]  web view: WebKitGTK 4.1 was not found" in lines
    assert lines[-1] == "summary: 1 ok, 1 warning(s), 1 problem(s)"
    assert diagnostics.has_problem(checks)
    assert not diagnostics.has_problem(checks[:1])


def test_a_check_that_fails_becomes_a_warning_not_a_crash(
    locations: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A diagnostic tool must survive the machine it diagnoses."""

    def broken() -> Check:
        raise RuntimeError("psutil exploded")

    monkeypatch.setattr(diagnostics, "_check_system", broken)

    checks = _by_name(diagnostics.collect(self_test=False))

    assert checks["system"] == Check(
        "system", "warning", "could not check: psutil exploded"
    )
    assert list(checks) == [
        "identity",
        "system",
        "emulation",
        "storage",
        "OneDrive",
        "web view",
        "engine",
        "earlier failures",
    ]


def test_writable_locations_pass_the_storage_check(locations: Path) -> None:
    """Every location exists and accepts a probe file."""
    check = diagnostics._check_storage()

    assert check.status == "ok"
    assert check.message == "every location is writable"
    assert any(
        detail.startswith(
            f"results directory: {locations / 'results'} (exists, writable"
        )
        for detail in check.details
    )
    assert not list((locations / "results").iterdir())


def test_a_location_that_cannot_be_written_is_a_problem(
    locations: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A file where the results directory should be cannot hold results."""
    blocker = locations / "blocked"
    blocker.write_text("not a directory", encoding="utf-8")
    monkeypatch.setattr(paths, "results_directory", lambda: blocker)

    check = diagnostics._check_storage()

    assert check.status == "problem"
    assert check.message == "results directory is not writable"


def test_a_missing_location_is_judged_by_its_parent(
    locations: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """fim creates a missing directory on first use, so its parent decides."""
    monkeypatch.setattr(
        paths, "results_directory", lambda: locations / "new" / "results"
    )

    check = diagnostics._check_storage()

    assert check.status == "ok"
    assert any("not created yet;" in detail for detail in check.details)


def test_low_free_space_is_a_warning(
    locations: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Under 1 GiB free is worth mentioning before a batch fills the disk."""
    monkeypatch.setattr(diagnostics, "_free_bytes", lambda _location: 10 * 1024**2)

    check = diagnostics._check_storage()

    assert check.status == "warning"
    assert "results directory has less than 1 GiB free" in check.message


def test_results_inside_onedrive_are_a_warning(
    locations: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Syncing can lock files while fim writes them."""
    monkeypatch.setenv("OneDrive", str(locations))

    check = diagnostics._check_onedrive()

    assert check.status == "warning"
    assert check.message.startswith("results are inside a OneDrive folder")


def test_results_outside_onedrive_or_no_onedrive_pass(
    locations: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """OneDrive elsewhere, or none at all, is fine."""
    assert diagnostics._check_onedrive().status == "ok"

    monkeypatch.setenv("OneDriveCommercial", str(locations / "temp"))

    check = diagnostics._check_onedrive()
    assert check.status == "ok"
    assert check.message == "results are outside OneDrive"


@pytest.mark.parametrize(
    ("registry", "status", "fragment"),
    [
        (
            {"pv": "131.0.2903.70", "Release": "533320"},
            "ok",
            "WebView2 and .NET Framework are installed",
        ),
        ({"Release": "533320"}, "problem", "WebView2 Runtime is not installed"),
        ({"pv": "0.0.0.0", "Release": "533320"}, "problem", "WebView2 Runtime"),
        ({"pv": "131.0.2903.70", "Release": "394802"}, "problem", ".NET Framework"),
    ],
)
def test_the_windows_web_view_check_reads_the_registry(
    monkeypatch: pytest.MonkeyPatch,
    registry: dict[str, str],
    status: str,
    fragment: str,
) -> None:
    """WebView2 and .NET Framework 4.7.2+ are what pywebview needs on Windows."""
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(
        diagnostics,
        "_read_registry_value",
        lambda _root, _key, value: registry.get(value),
    )

    check = diagnostics._check_web_view()

    assert check.status == status
    assert fragment in check.message


def test_the_linux_web_view_check_needs_webkitgtk(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A missing WebKit2 4.1 typelib means the desktop app cannot open."""
    fake_gi = types.ModuleType("gi")

    def missing(_namespace: str, _version: str) -> None:
        raise ValueError("Namespace WebKit2 not available")

    fake_gi.require_version = missing  # type: ignore[attr-defined]
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setitem(sys.modules, "gi", fake_gi)

    check = diagnostics._check_web_view()
    assert check.status == "problem"
    assert check.message.startswith("WebKitGTK 4.1 was not found")

    fake_gi.require_version = lambda _namespace, _version: None  # type: ignore[attr-defined]
    assert diagnostics._check_web_view().status == "ok"


def test_an_emulated_build_is_a_warning(monkeypatch: pytest.MonkeyPatch) -> None:
    """An x64 build on an ARM64 computer works, but the ARM64 build is faster."""
    monkeypatch.setattr(platform, "machine", lambda: "AMD64")
    monkeypatch.setattr(diagnostics, "_native_machine", lambda: "ARM64")

    check = diagnostics._check_emulation()
    assert check.status == "warning"
    assert "running under emulation on an ARM64 computer" in check.message

    monkeypatch.setattr(platform, "machine", lambda: "arm64")
    assert diagnostics._check_emulation().status == "ok"


def test_the_engine_self_test_runs_a_real_tiny_simulation() -> None:
    """The packaging smoke configuration completes in process."""
    check = diagnostics._check_engine(self_test=True)

    assert check.status == "ok"
    assert check.message.startswith("a tiny test simulation completed in ")


def test_a_failing_self_test_is_a_problem(monkeypatch: pytest.MonkeyPatch) -> None:
    """An engine that cannot run a tiny simulation cannot run a real one."""

    def broken() -> float:
        raise RuntimeError("numba could not compile")

    monkeypatch.setattr(diagnostics, "_run_tiny_simulation", broken)

    check = diagnostics._check_engine(self_test=True)

    assert check.status == "problem"
    assert check.message == "a tiny test simulation failed: numba could not compile"
    assert diagnostics._check_engine(self_test=False).message == "self-test skipped"


def test_earlier_crash_reports_are_a_warning(locations: Path) -> None:
    """A report already on disk is evidence worth sending."""
    assert diagnostics._check_earlier_failures().status == "ok"
    (locations / "logs" / "crash-20261209-153012-42.txt").write_text(
        "report", encoding="utf-8"
    )

    check = diagnostics._check_earlier_failures()

    assert check.status == "warning"
    assert check.details == ("crash reports: 1, newest crash-20261209-153012-42.txt",)


def test_the_default_report_goes_beside_fim_log(locations: Path) -> None:
    """`fim doctor` saves into the log directory a botanist will be asked for."""
    path = diagnostics.default_report_path()

    assert path.parent == crash_reports.report_directory() == locations / "logs"
    assert path.name.startswith("doctor-")
    assert path.suffix == ".txt"
