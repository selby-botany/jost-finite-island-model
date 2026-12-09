"""Unit tests for `fim.crash_reports`: crash capture to files.

Every test redirects the log directory into `tmp_path` and restores
`sys.excepthook`, `threading.excepthook`, and the module's own saved
hooks afterward, so no test leaves a real hook, a real report, or an
enabled `faulthandler` behind. Wall-clock time is pinned wherever a
file name depends on it, so each test is a pure function of its commit.
"""

from __future__ import annotations

import ctypes
import datetime as real_dt
import faulthandler
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import types
from collections.abc import Iterator
from pathlib import Path
from types import TracebackType
from typing import NoReturn

import pytest

import fim
from fim import crash_reports, logging_setup, paths

_FIXED_NOW = real_dt.datetime(2026, 12, 9, 15, 30, 12, tzinfo=real_dt.UTC)
_FIXED_STAMP = _FIXED_NOW.astimezone().strftime("%Y%m%d-%H%M%S")


class _FixedDatetime(real_dt.datetime):
    """A `datetime` whose `now()` always returns `_FIXED_NOW`."""

    @classmethod
    def now(cls, tz: real_dt.tzinfo | None = None) -> _FixedDatetime:
        """Return the pinned instant, ignoring the real clock."""
        return cls.fromtimestamp(_FIXED_NOW.timestamp(), tz)


@pytest.fixture
def log_directory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """Point the log directory at `tmp_path`, and isolate every hook.

    Yields:
        The redirected log directory (not yet created).
    """
    directory = tmp_path / "logs"
    monkeypatch.setattr(
        paths, "default_log_file", lambda _root=None: directory / "fim.log"
    )
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    monkeypatch.setattr(threading, "excepthook", threading.excepthook)
    monkeypatch.setattr(crash_reports, "_original_excepthook", None)
    monkeypatch.setattr(crash_reports, "_original_threading_excepthook", None)
    monkeypatch.setattr(crash_reports, "_fault_stream", None)
    monkeypatch.setattr(
        crash_reports,
        "dt",
        types.SimpleNamespace(datetime=_FixedDatetime, UTC=real_dt.UTC),
    )
    yield directory
    stream = crash_reports._fault_stream
    if stream is not None:
        stream.close()


@pytest.fixture
def no_faulthandler(monkeypatch: pytest.MonkeyPatch) -> list[object]:
    """Record `faulthandler.enable` calls instead of replacing pytest's own.

    Returns:
        The `file=` argument of every recorded call.
    """
    calls: list[object] = []
    monkeypatch.setattr(
        faulthandler,
        "enable",
        lambda file=None, **_options: calls.append(file),
    )
    return calls


def _raise_and_capture() -> tuple[
    type[BaseException], BaseException, TracebackType | None
]:
    """Raise a real exception and return its `sys.exc_info()` triple."""
    try:
        raise ValueError("boom")
    except ValueError:
        exc_type, exc_value, exc_traceback = sys.exc_info()
    assert exc_type is not None and exc_value is not None
    return exc_type, exc_value, exc_traceback


def test_a_crash_report_carries_the_identity_header_and_traceback(
    log_directory: Path,
) -> None:
    """The report names where it happened, the build, and the full traceback."""
    exc_type, exc_value, exc_traceback = _raise_and_capture()

    report = crash_reports.write_crash_report(
        exc_type,
        exc_value,
        exc_traceback,
        where="the main thread",
    )

    assert report == log_directory / f"crash-{_FIXED_STAMP}-{os.getpid()}.txt"
    text = report.read_text(encoding="utf-8")
    assert text.startswith("fim crash report\n")
    assert "where: the main thread" in text
    assert f"fim version: {fim.__version__}" in text
    assert "platform: " in text
    assert "Traceback (most recent call last):" in text
    assert "ValueError: boom" in text


def test_two_reports_in_the_same_second_never_overwrite_each_other(
    log_directory: Path,
) -> None:
    """Exclusive creation gives the second report a counter suffix."""
    exc_type, exc_value, exc_traceback = _raise_and_capture()

    first = crash_reports.write_crash_report(
        exc_type,
        exc_value,
        exc_traceback,
        where="a",
    )
    second = crash_reports.write_crash_report(
        exc_type,
        exc_value,
        exc_traceback,
        where="b",
    )

    assert first is not None and second is not None
    assert first != second
    assert second.name.endswith("-1.txt")
    assert "where: a" in first.read_text(encoding="utf-8")
    assert "where: b" in second.read_text(encoding="utf-8")


def test_an_unwritable_log_directory_falls_back_to_the_temp_directory(
    log_directory: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A log directory that cannot be created still leaves a report somewhere."""
    log_directory.parent.mkdir(parents=True, exist_ok=True)
    log_directory.write_text("a file where the directory should be")
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path / "temp"))
    exc_type, exc_value, exc_traceback = _raise_and_capture()

    report = crash_reports.write_crash_report(
        exc_type,
        exc_value,
        exc_traceback,
        where="x",
    )

    assert report is not None
    assert report.parent == tmp_path / "temp" / "fim"


def test_one_unreadable_fact_does_not_cost_the_rest_of_the_identity(
    log_directory: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A fact that raises is reported as unavailable; the others survive."""

    def broken() -> Path:
        raise OSError("no such drive")

    monkeypatch.setattr(paths, "results_directory", broken)
    monkeypatch.setenv("FIM_HOME", "/somewhere")

    identity = dict(crash_reports.build_identity())

    assert identity["results directory"] == "unavailable (no such drive)"
    assert identity["fim version"] == fim.__version__
    assert identity["FIM_HOME"] == "/somewhere"


def test_install_chains_to_the_original_hook_and_is_idempotent(
    log_directory: Path, no_faulthandler: list[object]
) -> None:
    """The report is written once, then the original hook still runs, once."""
    received: list[type[BaseException]] = []
    sys.excepthook = lambda exc_type, _value, _tb: received.append(exc_type)

    crash_reports.install()
    crash_reports.install()
    sys.excepthook(*_raise_and_capture())

    assert received == [ValueError]
    assert len(list(log_directory.glob("crash-*.txt"))) == 1


def test_a_keyboard_interrupt_gets_no_crash_report(
    log_directory: Path, no_faulthandler: list[object]
) -> None:
    """Stopping with Ctrl+C is the user's request, not a defect."""
    received: list[type[BaseException]] = []
    sys.excepthook = lambda exc_type, _value, _tb: received.append(exc_type)
    crash_reports.install()

    sys.excepthook(KeyboardInterrupt, KeyboardInterrupt(), None)

    assert received == [KeyboardInterrupt]
    assert not log_directory.exists() or not list(log_directory.glob("crash-*.txt"))


def test_an_exception_in_another_thread_is_reported_with_its_name(
    log_directory: Path, no_faulthandler: list[object]
) -> None:
    """`threading.excepthook` names the thread, then defers to the original."""
    received: list[str] = []
    threading.excepthook = lambda args: received.append(
        args.thread.name if args.thread is not None else ""
    )
    crash_reports.install()

    def fail() -> None:
        raise RuntimeError("background failure")

    worker = threading.Thread(target=fail, name="fim-test-worker")
    worker.start()
    worker.join()

    assert received == ["fim-test-worker"]
    (report,) = log_directory.glob("crash-*.txt")
    text = report.read_text(encoding="utf-8")
    assert "where: thread fim-test-worker" in text
    assert "RuntimeError: background failure" in text


def test_the_traceback_reaches_fim_log_but_not_the_stream_handler(
    log_directory: Path,
    log_isolation: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """`fim.log` gets the traceback; stderr is left to the original hook."""
    log_file = log_directory / "fim.log"
    logging_setup.configure("warning", {"file": str(log_file)})
    exc_type, exc_value, exc_traceback = _raise_and_capture()

    crash_reports.write_crash_report(
        exc_type,
        exc_value,
        exc_traceback,
        where="the main thread",
    )
    for handler in logging.getLogger("fim").handlers:
        handler.flush()

    logged = log_file.read_text(encoding="utf-8")
    assert "unexpected error in the main thread; crash report:" in logged
    assert "ValueError: boom" in logged
    assert "ValueError: boom" not in capsys.readouterr().err


def test_native_faults_are_logged_beside_fim_log_except_on_windows(
    log_directory: Path, no_faulthandler: list[object], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`faulthandler` writes to `native-faults.log` on macOS and Linux only."""
    monkeypatch.setattr(sys, "platform", "win32")
    crash_reports.install()
    assert no_faulthandler == []

    monkeypatch.setattr(sys, "platform", "darwin")
    crash_reports.install()
    crash_reports.install()

    assert len(no_faulthandler) == 1
    stream = no_faulthandler[0]
    assert Path(stream.name) == log_directory / "native-faults.log"  # type: ignore[attr-defined]


def test_the_identity_line_names_version_build_and_platform() -> None:
    """One log line identifies the build for any later support report."""
    line = crash_reports.identity_line()

    assert line.startswith(f"fim {fim.__version__} (source) on ")
    assert ", Python 3." in line


class _RecordingRunner:
    """Stands in for `subprocess.run`; records commands, replies with `stdout`."""

    def __init__(self, stdout: str = "") -> None:
        self.commands: list[list[str]] = []
        self.stdout = stdout

    def __call__(
        self, command: list[str], **_options: object
    ) -> subprocess.CompletedProcess[str]:
        """Record `command` and return a completed process with `stdout`."""
        self.commands.append(command)
        return subprocess.CompletedProcess(command, 0, stdout=self.stdout, stderr="")


def test_the_failure_message_names_the_report_in_plain_words(tmp_path: Path) -> None:
    """The dialog says what happened, where the report is, and what to do."""
    report = tmp_path / "crash-x.txt"

    with_report = crash_reports.failure_message(report)
    without_report = crash_reports.failure_message(None)

    assert "fim ran into a problem and had to close." in with_report
    assert str(report) in with_report
    assert "Please send this file" in with_report
    assert "No report could be saved." in without_report


def test_a_fatal_error_is_reported_to_file_stderr_and_dialog(
    log_directory: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`report_fatal_error` writes the report, prints it, then shows the dialog."""
    shown: list[Path | None] = []
    monkeypatch.setattr(
        crash_reports,
        "show_failure_dialog",
        lambda report, **_options: shown.append(report),
    )
    _exc_type, error, _traceback = _raise_and_capture()

    report = crash_reports.report_fatal_error(error, where="the desktop app")

    assert report is not None
    assert "where: the desktop app" in report.read_text(encoding="utf-8")
    err = capsys.readouterr().err
    assert "ValueError: boom" in err
    assert f"fim: a crash report was saved to {report}" in err
    assert shown == [report]


def test_the_failure_dialog_can_be_turned_off(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """`FIM_FAILURE_DIALOG=0` shows nothing: an automated launch cannot dismiss it."""
    runner = _RecordingRunner()
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setenv("FIM_FAILURE_DIALOG", "0")

    crash_reports.show_failure_dialog(tmp_path / "crash-x.txt", runner=runner)

    assert runner.commands == []


def test_the_macos_dialog_reveals_the_report_when_asked(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The text travels as an argument, and "Show report" reveals it in Finder."""
    report = tmp_path / "crash-x.txt"
    runner = _RecordingRunner(stdout="show\n")
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.delenv("FIM_FAILURE_DIALOG", raising=False)

    crash_reports.show_failure_dialog(report, runner=runner)

    dialog, reveal = runner.commands
    assert dialog[0] == "osascript"
    assert dialog[-2:] == [
        crash_reports.failure_message(report),
        crash_reports.FAILURE_DIALOG_TITLE,
    ]
    assert reveal == ["open", "-R", str(report)]


def test_the_windows_dialog_opens_the_report_folder_on_yes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A Yes/No error box; Yes opens the folder that holds the report."""
    report = tmp_path / "crash-x.txt"
    boxes: list[tuple[str, str, int]] = []
    opened: list[Path] = []

    class _FakeUser32:
        def message_box(self, _owner: None, text: str, title: str, flags: int) -> int:
            boxes.append((text, title, flags))
            return 6  # IDYES

        MessageBoxW = message_box

    class _FakeWindll:
        user32 = _FakeUser32()

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.delenv("FIM_FAILURE_DIALOG", raising=False)
    monkeypatch.setattr(ctypes, "windll", _FakeWindll(), raising=False)
    monkeypatch.setattr(os, "startfile", opened.append, raising=False)

    crash_reports.show_failure_dialog(report)

    ((text, title, flags),) = boxes
    assert str(report) in text
    assert text.endswith("Open the folder that contains the report?")
    assert title == crash_reports.FAILURE_DIALOG_TITLE
    assert flags & 0x4  # MB_YESNO
    assert flags & 0x10  # MB_ICONERROR
    assert opened == [tmp_path]


def test_the_linux_dialog_needs_a_display_and_zenity(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """No display means no dialog; with both, `zenity` shows unformatted text."""
    report = tmp_path / "crash-x.txt"
    runner = _RecordingRunner()
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.delenv("FIM_FAILURE_DIALOG", raising=False)
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.setattr(shutil, "which", lambda _name: "/usr/bin/zenity")

    crash_reports.show_failure_dialog(report, runner=runner)
    assert runner.commands == []

    monkeypatch.setenv("DISPLAY", ":0")
    crash_reports.show_failure_dialog(report, runner=runner)

    ((command),) = runner.commands
    assert command[:3] == ["zenity", "--error", "--no-markup"]
    assert command[-1] == crash_reports.failure_message(report)


def test_a_dialog_that_fails_never_raises(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The report is already on disk; a broken dialog must not crash again."""

    def broken_runner(_command: list[str], **_options: object) -> NoReturn:
        raise OSError("osascript missing")

    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.delenv("FIM_FAILURE_DIALOG", raising=False)

    crash_reports.show_failure_dialog(tmp_path / "crash-x.txt", runner=broken_runner)
