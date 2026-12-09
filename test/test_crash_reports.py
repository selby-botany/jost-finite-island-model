"""Unit tests for `fim.crash_reports`: crash capture to files.

Every test redirects the log directory into `tmp_path` and restores
`sys.excepthook`, `threading.excepthook`, and the module's own saved
hooks afterward, so no test leaves a real hook, a real report, or an
enabled `faulthandler` behind. Wall-clock time is pinned wherever a
file name depends on it, so each test is a pure function of its commit.
"""

from __future__ import annotations

import datetime as real_dt
import faulthandler
import logging
import os
import sys
import tempfile
import threading
import types
from collections.abc import Iterator
from pathlib import Path
from types import TracebackType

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
