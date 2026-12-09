"""Make every unexpected failure leave a report a botanist can send.

A double-clicked GUI launch on Windows has no console (`fim.launcher`
calls `FreeConsole()` first), and a Finder, Dock, or Start-menu launch
discards stderr on every platform. A traceback printed only to stderr
is therefore lost for exactly the user least able to reproduce it under
a terminal. This module routes it to files instead:

- every uncaught exception, in the main thread or any other, becomes a
  self-contained `crash-YYYYMMDD-HHMMSS-<pid>.txt` beside `fim.log`,
  headed by the build and platform identity, and is copied into
  `fim.log` itself;
- native faults (a segfault in a compiled extension) are dumped by
  `faulthandler` into `native-faults.log` in the same directory, on
  macOS and Linux;
- `report_fatal_error` adds a native dialog naming the report, for the
  one failure a windowed app must explain: the GUI itself stopping.

Support analysis: `20261209-claude-opus-5-5-fim-support-analysis.md`
(`selby/restricted`), P0 items 1 and 3.
"""

from __future__ import annotations

import datetime as dt
import faulthandler
import logging
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import threading
import traceback
from collections.abc import Callable
from pathlib import Path
from types import TracebackType
from typing import Any, TextIO

import fim
from fim import paths

logger = logging.getLogger(__name__)

CRASH_REPORT_PREFIX = "crash-"
NATIVE_FAULT_LOG_NAME = "native-faults.log"
# Set to `0` to suppress the failure dialog: a headless or automated
# launch has no one to dismiss a modal dialog, which would otherwise
# keep a failed process alive.
FAILURE_DIALOG_ENVIRONMENT_VARIABLE = "FIM_FAILURE_DIALOG"
FAILURE_DIALOG_TITLE = "fim stopped unexpectedly"

_original_excepthook: Callable[..., Any] | None = None
_original_threading_excepthook: Callable[..., Any] | None = None
_fault_stream: TextIO | None = None

type _Runner = Callable[..., subprocess.CompletedProcess[str]]


def build_identity() -> list[tuple[str, str]]:
    """Describe this build and platform, one labeled fact per entry.

    Every fact is gathered independently and degrades to an
    `unavailable (...)` value rather than raising: this runs while
    something has already gone wrong.

    Args:
        None

    Returns:
        `(label, value)` pairs in report order.
    """
    facts: list[tuple[str, Callable[[], object]]] = [
        ("fim version", lambda: fim.__version__),
        ("build", lambda: "packaged" if getattr(sys, "frozen", False) else "source"),
        ("platform", platform.platform),
        ("machine", platform.machine),
        ("python", lambda: sys.version.split()[0]),
        ("executable", lambda: sys.executable),
        ("arguments", lambda: sys.argv[1:]),
        ("working directory", os.getcwd),
        ("process id", os.getpid),
        ("log directory", report_directory),
        ("results directory", paths.results_directory),
    ]
    identity: list[tuple[str, str]] = []
    for label, read in facts:
        try:
            value = str(read())
        except Exception as error:
            # Deliberately broad: one unreadable fact must not cost the
            # rest of the report.
            value = f"unavailable ({error})"
        identity.append((label, value))
    identity.extend(
        (name, os.environ[name])
        for name in sorted(os.environ)
        if name.startswith("FIM_")
    )
    return identity


def failure_message(report: Path | None) -> str:
    """Return the failure dialog's text, written for the botanist.

    Args:
        report: The crash report, or `None` if none could be written.

    Returns:
        Plain text, with no markup.
    """
    if report is None:
        return (
            "fim ran into a problem and had to close.\n\n"
            "No report could be saved. Your saved results are not affected."
        )
    return (
        "fim ran into a problem and had to close.\n\n"
        "A report describing the problem was saved here:\n\n"
        f"{report}\n\n"
        "Please send this file with a short description of what you were "
        "doing. Your saved results are not affected."
    )


def format_report(
    exc_type: type[BaseException],
    exc_value: BaseException,
    exc_traceback: TracebackType | None,
    *,
    where: str,
) -> str:
    """Render one crash report: a timestamped identity header, then the traceback.

    Args:
        exc_type: The exception's class.
        exc_value: The exception.
        exc_traceback: Its traceback, if any.
        where: Where it happened, in words ("the main thread",
            "thread fim-seed-examples", "the desktop app").

    Returns:
        The report text, newline-terminated.
    """
    stamp = dt.datetime.now(dt.UTC).astimezone().isoformat(timespec="seconds")
    lines = [
        "fim crash report",
        "",
        f"time: {stamp}",
        f"where: {where}",
    ]
    lines.extend(f"{label}: {value}" for label, value in build_identity())
    lines.append("")
    lines.extend(
        traceback.format_exception(exc_type, exc_value, exc_traceback, chain=True)
    )
    return "\n".join(line.rstrip("\n") for line in lines) + "\n"


def identity_line() -> str:
    """Summarize the build and platform in one log-friendly line.

    Args:
        None

    Returns:
        For example `fim 1.2.0 (packaged) on Windows-10-10.0.19045-SP0
        AMD64, Python 3.12.7`.
    """
    build = "packaged" if getattr(sys, "frozen", False) else "source"
    return (
        f"fim {fim.__version__} ({build}) on {platform.platform()} "
        f"{platform.machine()}, Python {sys.version.split()[0]}"
    )


def install() -> None:
    """Route uncaught exceptions and native faults to report files.

    Idempotent: a second call never wraps this module's own hooks
    around themselves. Each original hook still runs after the report
    is written, so a terminal user sees the usual traceback too.

    Args:
        None

    Returns:
        None
    """
    global _original_excepthook, _original_threading_excepthook  # noqa: PLW0603
    if sys.excepthook is not _handle_uncaught_exception:
        _original_excepthook = sys.excepthook
        sys.excepthook = _handle_uncaught_exception
    if threading.excepthook is not _handle_thread_exception:
        _original_threading_excepthook = threading.excepthook
        threading.excepthook = _handle_thread_exception
    _enable_native_fault_log()


def report_directory() -> Path:
    """Return the directory crash reports are written to: `fim.log`'s own.

    Args:
        None

    Returns:
        The default log file's parent directory (`fim.paths.
        default_log_file`), so `FIM_HOME`, `FIM_LOG_DIRECTORY`, and
        the packaged-build home fallback all apply.
    """
    return paths.default_log_file().parent


def report_fatal_error(
    error: BaseException, *, where: str, runner: _Runner = subprocess.run
) -> Path | None:
    """Record an error the application cannot continue past, and tell the user.

    Writes the crash report, prints the traceback and the report's
    location to stderr (useful when launched from a terminal, or with
    stderr redirected to a file), then shows the failure dialog.

    Args:
        error: The exception that stopped the application.
        where: Where it happened, in words (see `format_report`).
        runner: Runs the dialog's helper program on macOS and Linux;
            injectable so a test never opens a real dialog.

    Returns:
        The crash report's path, or `None` if none could be written.
    """
    report = write_crash_report(type(error), error, error.__traceback__, where=where)
    _write_to_stderr(
        "".join(traceback.format_exception(type(error), error, error.__traceback__))
    )
    _announce_report(report)
    show_failure_dialog(report, runner=runner)
    return report


def show_failure_dialog(
    report: Path | None, *, runner: _Runner = subprocess.run
) -> None:
    """Show a native dialog saying fim stopped and where its report is.

    Best effort, and never raises. Suppressed when
    `FIM_FAILURE_DIALOG=0`. On Windows a Yes/No message box offers to
    open the report's folder; on macOS an AppleScript dialog offers to
    reveal it in Finder; on Linux `zenity` shows it when a display and
    `zenity` are both available, and nothing is shown otherwise.

    Args:
        report: The crash report, or `None` if none could be written.
        runner: Runs `osascript`/`zenity`/`open`; injectable for tests.

    Returns:
        None
    """
    if os.environ.get(FAILURE_DIALOG_ENVIRONMENT_VARIABLE) == "0":
        return
    text = failure_message(report)
    try:
        if sys.platform == "win32":
            _show_windows_dialog(text, report)
        elif sys.platform == "darwin":
            _show_macos_dialog(text, report, runner)
        else:
            _show_linux_dialog(text, runner)
    except Exception:
        # Deliberately broad: the report is already on disk, and a
        # dialog that failed must not turn into a second crash.
        logger.debug("could not show the failure dialog", exc_info=True)


def write_crash_report(
    exc_type: type[BaseException],
    exc_value: BaseException,
    exc_traceback: TracebackType | None,
    *,
    where: str,
    directory: Path | None = None,
) -> Path | None:
    """Write one crash report file and copy the traceback into `fim.log`.

    Tries the log directory first, then `<temp>/fim`, so a log
    directory that cannot be written still leaves a report somewhere.
    Never raises.

    Args:
        exc_type: The exception's class.
        exc_value: The exception.
        exc_traceback: Its traceback, if any.
        where: Where it happened, in words (see `format_report`).
        directory: Overrides the first directory tried.

    Returns:
        The report's path, or `None` if no directory accepted it.
    """
    try:
        text = format_report(exc_type, exc_value, exc_traceback, where=where)
    except Exception as error:
        text = f"fim crash report\n\nthe report itself failed: {error!r}\n"
    candidates: list[Path] = []
    try:
        candidates.append(directory if directory is not None else report_directory())
    except Exception:
        logger.debug("could not resolve the log directory", exc_info=True)
    candidates.append(Path(tempfile.gettempdir()) / "fim")
    report: Path | None = None
    for candidate in candidates:
        report = _write_new_report_file(candidate, text)
        if report is not None:
            break
    _log_to_files(
        "unexpected error in %s; crash report: %s",
        (where, report),
        (exc_type, exc_value, exc_traceback),
    )
    return report


def _announce_report(report: Path | None) -> None:
    """Print the report's location to stderr, if one was written."""
    if report is not None:
        _write_to_stderr(f"fim: a crash report was saved to {report}\n")


def _enable_native_fault_log() -> None:
    """Point `faulthandler` at `native-faults.log`, except on Windows.

    Windows is excluded on purpose. pywebview reaches WebView2 through
    the .NET runtime (`pythonnet`), which raises and handles SEH
    exceptions (code `0xE0434352`) during normal operation.
    `faulthandler` reports every such exception as a "Windows fatal
    exception" with a full stack dump, so the file would fill with
    false alarms that look exactly like real crashes. Windows records
    real native crashes in Event Viewer (Windows Logs > Application)
    instead.

    The stream is opened once in append mode and kept open for the
    life of the process, as `faulthandler` requires. A directory that
    cannot be written only costs this one destination.
    """
    global _fault_stream  # noqa: PLW0603
    if sys.platform == "win32" or _fault_stream is not None:
        return
    try:
        directory = report_directory()
        directory.mkdir(parents=True, exist_ok=True)
        stream = (directory / NATIVE_FAULT_LOG_NAME).open("a", encoding="utf-8")
    except OSError:
        logger.debug("native fault log unavailable", exc_info=True)
        return
    faulthandler.enable(file=stream, all_threads=True)
    _fault_stream = stream


def _handle_thread_exception(args: threading.ExceptHookArgs) -> None:
    """`threading.excepthook`: report, then defer to the original hook."""
    if args.exc_type is not SystemExit and args.exc_value is not None:
        name = args.thread.name if args.thread is not None else "unknown"
        report = write_crash_report(
            args.exc_type,
            args.exc_value,
            args.exc_traceback,
            where=f"thread {name}",
        )
        _announce_report(report)
    original = _original_threading_excepthook or threading.__excepthook__
    original(args)


def _handle_uncaught_exception(
    exc_type: type[BaseException],
    exc_value: BaseException,
    exc_traceback: TracebackType | None,
) -> None:
    """`sys.excepthook`: report, then defer to the original hook.

    A `KeyboardInterrupt` is the user's own request to stop, not a
    defect, so it gets no report.
    """
    if not issubclass(exc_type, KeyboardInterrupt):
        report = write_crash_report(
            exc_type, exc_value, exc_traceback, where="the main thread"
        )
        _announce_report(report)
    original = _original_excepthook or sys.__excepthook__
    original(exc_type, exc_value, exc_traceback)


def _log_to_files(
    message: str,
    arguments: tuple[object, ...],
    exc_info: tuple[type[BaseException], BaseException, TracebackType | None],
) -> None:
    """Send one CRITICAL record with its traceback to `fim`'s file handlers only.

    The stream handler is skipped on purpose: every caller also prints
    the traceback to stderr itself (the original excepthook, or
    `report_fatal_error`), so a terminal user would otherwise see it
    twice.
    """
    try:
        fim_logger = logging.getLogger("fim")
        record = fim_logger.makeRecord(
            logger.name, logging.CRITICAL, __file__, 0, message, arguments, exc_info
        )
        for handler in fim_logger.handlers:
            if isinstance(handler, logging.FileHandler) and (
                record.levelno >= handler.level
            ):
                handler.handle(record)
    except Exception:
        # Deliberately broad: the standalone report is the primary
        # record; failing to copy it into `fim.log` must not raise.
        return


def _show_linux_dialog(text: str, runner: _Runner) -> None:
    """Show `text` with `zenity` when a display and `zenity` both exist."""
    has_display = os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
    if not has_display or shutil.which("zenity") is None:
        return
    runner(
        [
            "zenity",
            "--error",
            "--no-markup",
            "--title",
            FAILURE_DIALOG_TITLE,
            "--text",
            text,
        ],
        check=False,
        capture_output=True,
        text=True,
    )


def _show_macos_dialog(text: str, report: Path | None, runner: _Runner) -> None:
    """Show `text` with AppleScript; offer to reveal the report in Finder.

    The text and title travel as `osascript` arguments (`item N of
    argv`), never spliced into the script, so no quoting is needed.
    """
    buttons = '{"Show report", "OK"}' if report is not None else '{"OK"}'
    script = [
        "on run argv",
        "set answer to display dialog (item 1 of argv) with title (item 2 of argv) "
        f'buttons {buttons} default button "OK" with icon stop',
        'if button returned of answer is "Show report" then return "show"',
        'return ""',
        "end run",
    ]
    command = ["osascript"]
    for line in script:
        command.extend(["-e", line])
    command.extend([text, FAILURE_DIALOG_TITLE])
    result = runner(command, check=False, capture_output=True, text=True)
    if report is not None and result.stdout.strip() == "show":
        runner(["open", "-R", str(report)], check=False, capture_output=True, text=True)


def _show_windows_dialog(text: str, report: Path | None) -> None:
    """Show `text` in a message box; offer to open the report's folder."""
    import ctypes  # noqa: PLC0415 -- Windows-only

    message_box_yes_no = 0x4
    message_box_icon_error = 0x10
    message_box_set_foreground = 0x10000
    message_box_topmost = 0x40000
    answer_yes = 6
    flags = message_box_icon_error | message_box_set_foreground | message_box_topmost
    if report is not None:
        text = f"{text}\n\nOpen the folder that contains the report?"
        flags |= message_box_yes_no
    answer = ctypes.windll.user32.MessageBoxW(  # type: ignore[attr-defined]
        None, text, FAILURE_DIALOG_TITLE, flags
    )
    if report is not None and answer == answer_yes:
        os.startfile(report.parent)  # type: ignore[attr-defined]


def _write_new_report_file(directory: Path, text: str) -> Path | None:
    """Create a uniquely named report file in `directory`, or return `None`."""
    stamp = dt.datetime.now(dt.UTC).astimezone().strftime("%Y%m%d-%H%M%S")
    stem = f"{CRASH_REPORT_PREFIX}{stamp}-{os.getpid()}"
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError:
        return None
    # Exclusive creation with a counter suffix: two threads can fail in
    # the same second, and neither report may overwrite the other.
    for attempt in range(100):
        suffix = "" if attempt == 0 else f"-{attempt}"
        path = directory / f"{stem}{suffix}.txt"
        try:
            with path.open("x", encoding="utf-8") as handle:
                handle.write(text)
        except FileExistsError:
            continue
        except OSError:
            return None
        return path
    return None


def _write_to_stderr(text: str) -> None:
    """Write to stderr, ignoring a stderr that is missing or detached.

    After `FreeConsole()`, or in a build with no console at all,
    `sys.stderr` may be `None` or raise on write.
    """
    try:
        if sys.stderr is not None:
            sys.stderr.write(text)
            sys.stderr.flush()
    except (OSError, ValueError):
        return
