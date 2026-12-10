"""Unit tests for the packaged single-exe's GUI/CLI dispatch.

No subprocess and no real PyInstaller build (the packaging smoke
layer owns that): these exercise `fim.launcher.main`'s branching logic
directly, with `fim.cli.main`, `fim.gui.app.main`, and
`subprocess.Popen` replaced by recording stubs so a real simulation
run, a real `Tk` root, or a real detached process is never built here.
Covers every existing non-empty-argv CLI invocation still reaching
`fim.cli.main` unchanged, and all four dispatch cases: `--graphical`
alone (foreground GUI, no `subprocess.Popen` call), `--graphical
--detach`/`--detach --graphical` (asserts the exact `subprocess.Popen`
argv and `start_new_session=True`, mocked), `--detach` alone (exit
status 2, the clear usage error), and every existing subcommand/flag
combination still reaching `fim.cli.main` unchanged.

The Windows-only `FreeConsole` mechanic is exercised at the end of this
file rather than beside the flag-parsing tests above — it fires from
every foreground GUI launch path, not just one of them, so it stays
next to the plain zero-argv dispatch test it was originally written
against.
"""

from __future__ import annotations

import ctypes
import multiprocessing
import os
import runpy
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import psutil
import pytest

import fim
import fim.cli
import fim.gui.app
import fim.gui.job_worker
from fim import crash_reports, launcher, logging_setup


@pytest.fixture(autouse=True)
def _isolate_logging(log_isolation: None) -> None:
    """Opt every test in this file into `test/conftest.py`'s own `log_isolation`.

    `launcher.main` now calls `fim.logging_setup.configure()` for real,
    unconditionally, before any of the dispatch branches below run —
    see `log_isolation`'s own docstring for why that matters here, not
    only for the four things this file actually stubs
    (`fim.cli.main`/`fim.gui.app.main`/`subprocess.Popen`/
    `multiprocessing.freeze_support`).
    """


@pytest.fixture(autouse=True)
def _record_crash_hook_installs(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Replace `fim.crash_reports.install` with a recorder in every test here.

    The real one replaces `sys.excepthook`/`threading.excepthook` and
    enables `faulthandler`, which would override pytest's own for the
    rest of the session. `test/test_crash_reports.py` covers it.

    Returns:
        One `"install"` entry per call, in call order.
    """
    calls: list[str] = []
    monkeypatch.setattr(crash_reports, "install", lambda: calls.append("install"))
    return calls


def test_launcher_dispatches_empty_argv_to_the_gui(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Zero arguments launches the GUI, never the CLI parser."""
    calls: list[Sequence[str] | None] = []

    def fake_gui_main(argv: Sequence[str] | None = None) -> int:
        calls.append(argv)
        return 0

    def fail_if_called(argv: Sequence[str] | None = None) -> int:
        pytest.fail("cli.main was called")

    monkeypatch.setattr(fim.gui.app, "main", fake_gui_main)
    monkeypatch.setattr(fim.cli, "main", fail_if_called)

    status = launcher.main([])

    assert status == 0
    # `[]`, not `None` -- `launch_gui`'s own comment on why `gui_main`
    # must never be left to parse the real `sys.argv` itself here (still
    # `["--graphical", ...]` at this point, which `gui_main`'s own
    # parser does not recognize).
    assert calls == [[]]


def test_launcher_dispatches_empty_sys_argv_to_the_gui(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`argv=None` falls back to `sys.argv[1:]`, same as `fim.cli.main`."""
    calls: list[Sequence[str] | None] = []

    def fake_gui_main(argv: Sequence[str] | None = None) -> int:
        calls.append(argv)
        return 0

    monkeypatch.setattr(fim.gui.app, "main", fake_gui_main)
    monkeypatch.setattr("sys.argv", ["fim"])

    status = launcher.main(None)

    assert status == 0
    assert calls == [[]]


@pytest.mark.parametrize(
    "argv",
    [
        ["--version"],
        ["run", "config.yaml"],
        ["init", "--output", "out.yaml"],
        ["stats", "trajectory.tlog"],
    ],
)
def test_launcher_dispatches_nonempty_argv_to_cli_main_unchanged(
    monkeypatch: pytest.MonkeyPatch,
    argv: list[str],
) -> None:
    """Every non-empty invocation reaches `fim.cli.main` with `argv` intact.

    `fim.gui.app.main` is stubbed to fail the test outright if reached —
    the GUI must never be a side effect of a CLI-shaped invocation.
    """
    received: list[Sequence[str] | None] = []

    def fake_cli_main(passed_argv: Sequence[str] | None = None) -> int:
        received.append(passed_argv)
        return 42

    def fail_if_called() -> int:
        pytest.fail("gui.app.main was called")

    monkeypatch.setattr(fim.cli, "main", fake_cli_main)
    monkeypatch.setattr(fim.gui.app, "main", fail_if_called)

    status = launcher.main(argv)

    assert status == 42
    assert received == [argv]


def test_launcher_graphical_alone_launches_the_gui_in_the_foreground(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`--graphical` alone runs the GUI in this process — no subprocess spawned."""
    calls: list[Sequence[str] | None] = []

    def fake_gui_main(argv: Sequence[str] | None = None) -> int:
        calls.append(argv)
        return 0

    def fail_if_popen_called(*_args: object, **_kwargs: object) -> None:
        pytest.fail("subprocess.Popen was called")

    monkeypatch.setattr(fim.gui.app, "main", fake_gui_main)
    monkeypatch.setattr(subprocess, "Popen", fail_if_popen_called)

    status = launcher.main(["--graphical"])

    assert status == 0
    assert calls == [[]]


def test_launcher_dispatches_internal_gui_jobs_to_the_worker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The hidden worker flag never reaches the public CLI parser."""
    received: list[list[str]] = []

    def fake_worker_main(argv: Sequence[str] | None = None) -> int:
        received.append(list(argv or []))
        return 23

    def fail_if_cli_called(_argv: Sequence[str] | None = None) -> int:
        pytest.fail("cli.main was called for an internal GUI job")

    monkeypatch.setattr(fim.gui.job_worker, "main", fake_worker_main)
    monkeypatch.setattr(fim.cli, "main", fail_if_cli_called)

    status = launcher.main(
        ["--gui-job", "obj-123", "--results-directory", "/tmp/results"]
    )

    assert status == 23
    assert received == [["obj-123", "--results-directory", "/tmp/results"]]


@pytest.mark.parametrize(
    "argv",
    [["--graphical", "--detach"], ["--detach", "--graphical"]],
)
def test_launcher_graphical_detach_spawns_a_detached_subprocess_when_frozen(
    monkeypatch: pytest.MonkeyPatch,
    argv: list[str],
) -> None:
    """A packaged (frozen) build relaunches `[sys.argv[0], "--graphical"]`.

    `sys.frozen` is the same flag PyInstaller sets and
    `fim.__init__._load_version` already checks for the bundled
    `version.txt` -- only a real packaged executable's `sys.argv[0]` is a
    directly re-executable binary path. The foreground GUI itself is
    never entered by *this* process — only the relaunched (here, faked)
    child would reach it.
    """
    popen_calls: list[tuple[tuple[object, ...], dict[str, object]]] = []

    class _FakePopen:
        def __init__(self, *args: object, **kwargs: object) -> None:
            popen_calls.append((args, kwargs))

    def fail_if_gui_main_called() -> int:
        pytest.fail("gui.app.main was called in the detaching process")

    monkeypatch.setattr(subprocess, "Popen", _FakePopen)
    monkeypatch.setattr(fim.gui.app, "main", fail_if_gui_main_called)
    monkeypatch.setattr("sys.argv", ["/path/to/fim"])
    monkeypatch.setattr("sys.frozen", True, raising=False)

    status = launcher.main(argv)

    assert status == 0
    assert len(popen_calls) == 1
    args, kwargs = popen_calls[0]
    assert args == (["/path/to/fim", "--graphical"],)
    assert kwargs["start_new_session"] is True
    assert kwargs["stdin"] is subprocess.DEVNULL
    assert kwargs["stdout"] is subprocess.DEVNULL
    assert kwargs["stderr"] is subprocess.DEVNULL


def test_launcher_graphical_detach_relaunches_via_python_module_when_not_frozen(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Running from source relaunches `[sys.executable, "-m", "fim.launcher"]`.

    Regression test: `bin/fim --graphical --detach` (a `python3 -m
    fim.launcher` invocation, `sys.frozen` never set) previously relaunched
    `[sys.argv[0], "--graphical"]` unconditionally -- for this invocation
    shape, `sys.argv[0]` is the raw `launcher.py` source file path, which
    has no execute permission and no shebang-driven interpreter of its
    own, so the relaunch failed with a real `PermissionError` rather than
    starting the GUI. `monkeypatch.delattr` guards against `sys.frozen`
    leaking in from another test or the interpreter that happens to be
    running these tests.
    """
    popen_calls: list[tuple[tuple[object, ...], dict[str, object]]] = []

    class _FakePopen:
        def __init__(self, *args: object, **kwargs: object) -> None:
            popen_calls.append((args, kwargs))

    def fail_if_gui_main_called() -> int:
        pytest.fail("gui.app.main was called in the detaching process")

    monkeypatch.setattr(subprocess, "Popen", _FakePopen)
    monkeypatch.setattr(fim.gui.app, "main", fail_if_gui_main_called)
    monkeypatch.setattr("sys.argv", ["/path/to/launcher.py"])
    monkeypatch.setattr("sys.executable", "/path/to/python3")
    monkeypatch.delattr("sys.frozen", raising=False)

    status = launcher.main(["--graphical", "--detach"])

    assert status == 0
    assert len(popen_calls) == 1
    args, kwargs = popen_calls[0]
    assert args == (["/path/to/python3", "-m", "fim.launcher", "--graphical"],)
    assert kwargs["start_new_session"] is True


def test_launcher_bare_detach_is_a_usage_error(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """`--detach` without `--graphical` is a clear usage error, not a silent no-op."""

    def fail_if_gui_main_called() -> int:
        pytest.fail("gui.app.main was called")

    def fail_if_cli_main_called(argv: Sequence[str] | None = None) -> int:
        pytest.fail("cli.main was called")

    monkeypatch.setattr(fim.gui.app, "main", fail_if_gui_main_called)
    monkeypatch.setattr(fim.cli, "main", fail_if_cli_main_called)

    status = launcher.main(["--detach"])

    assert status == 2
    assert "fim: error: --detach requires --graphical" in capsys.readouterr().err


def test_launcher_rejects_a_malformed_fim_log_level(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A bad `FIM_LOG_LEVEL` fails before any dispatch decision is made.

    Neither `fim.cli.main` nor `fim.gui.app.main` is stubbed here —
    reaching either would itself fail the test, since `configure()`
    (`doc/fim-logging-design.md` §5) is the first thing `main` does,
    before either dispatch branch runs.
    """
    monkeypatch.setenv("FIM_LOG_LEVEL", "verbose")

    status = launcher.main([])

    assert status == 2
    assert "unknown log level 'verbose'" in capsys.readouterr().err


def test_launcher_honors_fim_logging_config_over_fim_log_level(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """`FIM_LOGGING_CONFIG` is used instead of `FIM_LOG_LEVEL`/`FIM_LOG_OPTIONS`.

    `fim.gui.app.main` -- unlike `test_launcher_rejects_a_malformed_fim_
    log_level`'s own equivalent test, this one *must* stub it: the real
    `gui_main` reconfigures logging all over again from `FIM_LOG_LEVEL`
    directly when called with no `--logging-config` argv of its own
    (`launch_gui`'s own `gui_main([])` call), which would both open a
    real window and (since `FIM_LOG_LEVEL="verbose"` here is otherwise
    invalid) mask this dispatcher's own first, correct configuration
    with a second, failing one -- caught the hard way, confirmed live,
    before this stub was added.
    """
    calls: list[Sequence[str] | None] = []

    def fake_gui_main(argv: Sequence[str] | None = None) -> int:
        calls.append(argv)
        return 0

    monkeypatch.setattr(fim.gui.app, "main", fake_gui_main)
    log_file = tmp_path / "custom.log"
    config_path = tmp_path / "logging.yaml"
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
    monkeypatch.setenv("FIM_LOG_LEVEL", "verbose")

    status = launcher.main([])

    assert status == 0
    assert log_file.is_file()


def test_launcher_reports_a_missing_fim_logging_config_file(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A `FIM_LOGGING_CONFIG` naming a missing file fails before any dispatch."""
    monkeypatch.setenv("FIM_LOGGING_CONFIG", str(tmp_path / "missing.yaml"))

    status = launcher.main([])

    assert status == 2
    assert "fim: error:" in capsys.readouterr().err


def test_launcher_dispatches_nonempty_sys_argv_to_cli_main_unchanged(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`argv=None` with a non-empty `sys.argv` also reaches the CLI, unchanged."""
    received: list[Sequence[str] | None] = []

    def fake_cli_main(passed_argv: Sequence[str] | None = None) -> int:
        received.append(passed_argv)
        return 0

    monkeypatch.setattr(fim.cli, "main", fake_cli_main)
    monkeypatch.setattr("sys.argv", ["fim", "run", "config.yaml"])

    status = launcher.main(None)

    assert status == 0
    assert received == [["run", "config.yaml"]]


# `runpy`'s own documented caveat: `fim.launcher` is already imported
# under its normal name above (`from fim import launcher`), so
# re-running it as `__main__` warns about the module being reloaded --
# expected here, not a sign anything is wrong with the test itself.
@pytest.mark.filterwarnings("ignore::RuntimeWarning")
def test_module_main_guard_calls_freeze_support_before_dispatching(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`python -m fim.launcher`'s real `__main__` guard calls `freeze_support()` first.

    Regression test for a real, live-reproduced failure: every
    `ProcessPoolExecutor` worker (and the `resource_tracker` helper) in
    a frozen (PyInstaller) build is a re-exec of this exact `fim`
    binary, passed a `--multiprocessing-fork ...` sentinel argv
    (`multiprocessing.spawn.get_command_line`'s own frozen-build
    branch). Without `multiprocessing.freeze_support()` running before
    `main()`'s own dispatch, that argv falls through to the unmodified
    `fim.cli` parser instead, which rejects it outright -- confirmed
    against a real local `.app` build, where every `n_replicates > 1`
    batch failed instantly with `concurrent.futures.process.
    BrokenProcessPool` ("terminated abruptly") both from the CLI and
    the GUI (`fim.gui.batch_runner` shares the identical
    `ProcessPoolExecutor` machinery, `fim.engine.simulate_params`).

    Exercises the real `if __name__ == "__main__":` guard via
    `runpy.run_module` (in-process, no subprocess and no real
    PyInstaller build -- this file's own stated boundary) rather than
    `launcher.main` directly, since `main` itself is exactly the
    function this guard must call *after* `freeze_support`, not the
    thing under test. `multiprocessing.freeze_support` is patched to
    raise a sentinel exception instead of running for real: reaching
    that exception at all proves the guard calls it unconditionally,
    before `main()`'s own dispatch ever runs (`fim.cli.main`/`fim.gui.
    app.main` are stubbed to fail the test if reached, so a call order
    bug -- `main()` first -- would be caught either way).
    """

    class _FreezeSupportCalledError(Exception):
        pass

    def fake_freeze_support() -> None:
        raise _FreezeSupportCalledError

    def fail_if_cli_main_called(argv: Sequence[str] | None = None) -> int:
        pytest.fail("cli.main was called before freeze_support")

    def fail_if_gui_main_called() -> int:
        pytest.fail("gui.app.main was called before freeze_support")

    monkeypatch.setattr(multiprocessing, "freeze_support", fake_freeze_support)
    monkeypatch.setattr(fim.cli, "main", fail_if_cli_main_called)
    monkeypatch.setattr(fim.gui.app, "main", fail_if_gui_main_called)
    monkeypatch.setattr("sys.argv", ["fim", "--multiprocessing-fork", "tracker_fd=99"])

    with pytest.raises(_FreezeSupportCalledError):
        runpy.run_module("fim.launcher", run_name="__main__")


def test_launcher_frees_the_console_only_on_win32(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The Windows-only `FreeConsole` mechanic fires only for `sys.platform == "win32"`.

    `ctypes.windll` does not exist on this (non-Windows) test platform,
    so it is faked in with `raising=False` rather than patched onto the
    real attribute.
    """
    calls: list[None] = []

    class _FakeKernel32:
        def free_console(self) -> None:
            calls.append(None)

        FreeConsole = free_console

    class _FakeWindll:
        kernel32 = _FakeKernel32()

    def fake_gui_main(argv: Sequence[str] | None = None) -> int:
        return 0

    monkeypatch.setattr(fim.gui.app, "main", fake_gui_main)
    monkeypatch.setattr("sys.platform", "win32")
    monkeypatch.setattr(ctypes, "windll", _FakeWindll(), raising=False)

    launcher.main([])

    assert calls == [None]


def test_launcher_installs_crash_hooks_before_anything_else(
    monkeypatch: pytest.MonkeyPatch, _record_crash_hook_installs: list[str]
) -> None:
    """Crash hooks go in before logging setup, which can itself fail.

    A GUI launch has no usable stderr, so an exception raised by logging
    setup or by any dispatch branch must already find the hooks in
    place.
    """
    order = _record_crash_hook_installs

    def fake_configure(*_args: object, **_kwargs: object) -> None:
        order.append("configure")

    def fake_gui_main(argv: Sequence[str] | None = None) -> int:
        order.append("gui")
        return 0

    monkeypatch.setattr(logging_setup, "configure", fake_configure)
    monkeypatch.setattr(fim.gui.app, "main", fake_gui_main)

    launcher.main([])

    assert order == ["install", "configure", "gui"]


def test_every_launch_logs_its_identity_and_dispatch_to_the_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """At the default level, `fim.log` still names the build and the front end.

    `log_isolation` redirects the default log file to `tmp_path /
    "fim.log"`; the file handler's INFO floor is what puts these lines
    there at the default `warning` level.
    """

    def fake_gui_main(argv: Sequence[str] | None = None) -> int:
        return 0

    monkeypatch.setattr(fim.gui.app, "main", fake_gui_main)
    monkeypatch.delenv("FIM_LOG_LEVEL", raising=False)
    monkeypatch.delenv("FIM_LOG_OPTIONS", raising=False)
    monkeypatch.delenv("FIM_LOGGING_CONFIG", raising=False)

    launcher.main([])

    logged = (tmp_path / "fim.log").read_text(encoding="utf-8")
    assert f"starting fim {fim.__version__} (source) on " in logged
    assert "dispatching to the GUI (zero-argument launch)" in logged


def test_a_gui_that_stops_on_an_error_is_reported_not_raised(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failed GUI launch produces a report and dialog, and exit status 1.

    A windowed launch has no console, so the error must never simply
    propagate to a detached stderr.
    """
    failure = RuntimeError("WebView2 runtime not found")
    reported: list[tuple[BaseException, str]] = []

    def failing_gui_main(argv: Sequence[str] | None = None) -> int:
        raise failure

    def record(error: BaseException, *, where: str) -> None:
        reported.append((error, where))

    monkeypatch.setattr(fim.gui.app, "main", failing_gui_main)
    monkeypatch.setattr(crash_reports, "report_fatal_error", record)

    status = launcher.main([])

    assert status == launcher.GUI_FAILURE_EXIT_STATUS == 1
    assert reported == [(failure, "the desktop app")]


class _TtyStdin:
    """A stdin that reports a real console, as an Explorer-created one does."""

    def isatty(self) -> bool:
        """Report an interactive console."""
        return True


def _fake_console(monkeypatch: pytest.MonkeyPatch, process_ids: list[int]) -> None:
    """Pretend to be on Windows with `process_ids` attached to this console."""

    class _FakeKernel32:
        def get_console_process_list(self, buffer: Any, capacity: int) -> int:
            for index, process_id in enumerate(process_ids[:capacity]):
                buffer[index] = process_id
            return len(process_ids)

        GetConsoleProcessList = get_console_process_list

    class _FakeWindll:
        kernel32 = _FakeKernel32()

    monkeypatch.setattr("sys.platform", "win32")
    monkeypatch.setattr("sys.stdin", _TtyStdin())
    monkeypatch.setattr(ctypes, "windll", _FakeWindll(), raising=False)


def test_a_console_explorer_made_for_this_process_closes_with_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Only this process attached: the window disappears when it exits."""
    _fake_console(monkeypatch, [os.getpid()])

    assert launcher._console_closes_with_this_process() is True


def test_a_console_shared_with_a_shell_stays_open(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`cmd`/PowerShell also attached: their window outlives this process."""
    _fake_console(monkeypatch, [4242, os.getpid()])

    assert launcher._console_closes_with_this_process() is False


def test_the_onefile_bootloader_does_not_count_as_another_program(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A frozen build's parent running the same executable is discounted."""
    executable = tmp_path / "fim.exe"
    executable.write_text("")

    class _FakeParent:
        pid = 4242

        def exe(self) -> str:
            return str(executable)

    class _FakeProcess:
        def parent(self) -> _FakeParent:
            return _FakeParent()

    _fake_console(monkeypatch, [4242, os.getpid()])
    monkeypatch.setattr("sys.frozen", True, raising=False)
    monkeypatch.setattr("sys.executable", str(executable))
    monkeypatch.setattr(psutil, "Process", _FakeProcess)

    assert launcher._console_closes_with_this_process() is True


def test_no_console_or_redirected_stdin_is_never_held(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A detached console (GUI launch) and redirected stdin both say no."""
    _fake_console(monkeypatch, [])
    assert launcher._console_closes_with_this_process() is False

    _fake_console(monkeypatch, [os.getpid()])
    monkeypatch.setattr("sys.stdin", None)
    assert launcher._console_closes_with_this_process() is False

    _fake_console(monkeypatch, [os.getpid()])
    monkeypatch.setattr("sys.platform", "darwin")
    assert launcher._console_closes_with_this_process() is False


@pytest.mark.parametrize(
    ("outcome", "expected_status", "held"),
    [
        (0, 0, False),
        (2, 2, True),
        (SystemExit(3), 3, True),
        (SystemExit(None), 0, False),
        (SystemExit("fim: error: bad"), 1, True),
        (KeyboardInterrupt(), 130, True),
        (ValueError("unexpected"), 1, True),
    ],
)
def test_run_converts_every_outcome_and_holds_only_a_failure(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    outcome: int | BaseException,
    expected_status: int,
    held: bool,
) -> None:
    """`run` never raises, and waits for Enter only after a failure."""
    reported: list[type[BaseException]] = []
    waited: list[str] = []

    def fake_main(argv: Sequence[str] | None = None) -> int:
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    monkeypatch.setattr(launcher, "main", fake_main)
    monkeypatch.setattr(launcher, "_console_closes_with_this_process", lambda: True)

    def fake_input() -> str:
        waited.append("enter")
        return ""

    monkeypatch.setattr("builtins.input", fake_input)
    monkeypatch.setattr(
        "sys.excepthook", lambda exc_type, _value, _tb: reported.append(exc_type)
    )

    status = launcher.run([])

    assert status == expected_status
    assert waited == (["enter"] if held else [])
    err = capsys.readouterr().err
    assert (launcher.HOLD_CONSOLE_PROMPT.strip() in err) is held
    if isinstance(outcome, ValueError):
        assert reported == [ValueError]
    if isinstance(outcome, SystemExit) and isinstance(outcome.code, str):
        assert "fim: error: bad" in err


def test_the_module_entry_point_goes_through_run() -> None:
    """The packaged executable's `__main__` guard calls `run`, not `main`.

    Only `run` holds an Explorer-created console open on failure; a
    guard that called `main` directly would lose that silently.
    """
    source = Path(launcher.__file__).read_text(encoding="utf-8")
    guard = source[source.index('if __name__ == "__main__":') :]

    assert "multiprocessing.freeze_support()" in guard
    assert "raise SystemExit(run())" in guard
    assert guard.index("freeze_support()") < guard.index("SystemExit(run())")


def test_a_single_configuration_file_opens_in_the_gui(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A file dropped onto the executable (or **Open with**) opens in the GUI.

    Windows passes the file's path as the only argument; read as a CLI
    command it would be an invalid choice and the window would close.
    """
    configuration = tmp_path / "Lou config.YAML"
    configuration.write_text(fim.cli.STARTER_CONFIG, encoding="utf-8")
    received: list[Sequence[str] | None] = []

    def fake_gui_main(argv: Sequence[str] | None = None) -> int:
        received.append(argv)
        return 0

    def fail_if_called(argv: Sequence[str] | None = None) -> int:
        pytest.fail("cli.main was called")

    monkeypatch.setattr(fim.gui.app, "main", fake_gui_main)
    monkeypatch.setattr(fim.cli, "main", fail_if_called)

    assert launcher.main([str(configuration)]) == 0
    assert received == [[str(configuration)]]


@pytest.mark.parametrize(
    "arguments",
    [
        ["missing.yaml"],
        ["notes.txt"],
        ["run", "CONFIG"],
        ["init"],
    ],
)
def test_anything_but_one_existing_configuration_file_stays_a_cli_command(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, arguments: list[str]
) -> None:
    """A missing file, another suffix, or a real command still reaches the CLI."""
    (tmp_path / "notes.txt").write_text("not a configuration", encoding="utf-8")
    (tmp_path / "CONFIG").write_text(fim.cli.STARTER_CONFIG, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    received: list[Sequence[str] | None] = []

    def fake_cli_main(argv: Sequence[str] | None = None) -> int:
        received.append(argv)
        return 0

    def fail_if_called(argv: Sequence[str] | None = None) -> int:
        pytest.fail("gui.app.main was called")

    monkeypatch.setattr(fim.cli, "main", fake_cli_main)
    monkeypatch.setattr(fim.gui.app, "main", fail_if_called)

    launcher.main(arguments)

    assert received == [arguments]


@pytest.mark.parametrize(
    ("arguments", "expected_gui_arguments"),
    [
        (["--safe-mode"], []),
        (["--graphical", "--safe-mode"], []),
        (["--safe-mode", "CONFIG"], ["CONFIG"]),
    ],
)
def test_safe_mode_reaches_the_desktop_app_as_its_variable(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    arguments: list[str],
    expected_gui_arguments: list[str],
) -> None:
    """`--safe-mode` is removed and passed on as `FIM_SAFE_MODE=1`.

    The variable, not the flag, so a detached relaunch inherits it.
    """
    monkeypatch.delenv(launcher.SAFE_MODE_ENVIRONMENT_VARIABLE, raising=False)
    configuration = tmp_path / "lou.yaml"
    configuration.write_text(fim.cli.STARTER_CONFIG, encoding="utf-8")
    received: list[tuple[Sequence[str] | None, str | None]] = []

    def fake_gui_main(argv: Sequence[str] | None = None) -> int:
        received.append((argv, os.environ.get(launcher.SAFE_MODE_ENVIRONMENT_VARIABLE)))
        return 0

    def fail_if_called(argv: Sequence[str] | None = None) -> int:
        pytest.fail("cli.main was called")

    monkeypatch.setattr(fim.gui.app, "main", fake_gui_main)
    monkeypatch.setattr(fim.cli, "main", fail_if_called)
    expand = {"CONFIG": str(configuration)}

    status = launcher.main([expand.get(item, item) for item in arguments])

    assert status == 0
    assert received == [([expand.get(i, i) for i in expected_gui_arguments], "1")]


def test_safe_mode_on_a_cli_command_is_left_for_the_cli_to_reject(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`fim run x.yaml --safe-mode` reaches the CLI as typed, with no variable."""
    monkeypatch.delenv(launcher.SAFE_MODE_ENVIRONMENT_VARIABLE, raising=False)
    received: list[Sequence[str] | None] = []

    def fake_cli_main(argv: Sequence[str] | None = None) -> int:
        received.append(argv)
        return 2

    monkeypatch.setattr(fim.cli, "main", fake_cli_main)

    assert launcher.main(["run", "x.yaml", "--safe-mode"]) == 2
    assert received == [["run", "x.yaml", "--safe-mode"]]
    assert launcher.SAFE_MODE_ENVIRONMENT_VARIABLE not in os.environ
