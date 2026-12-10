"""Dispatcher for the single packaged executable's three ways into the GUI.

This project ships one single program (one `.exe` on Windows, one `fim`
command everywhere else) that can be started in three different-looking
ways: double-clicked as a desktop app with no arguments at all, typed as
a command in a terminal with real arguments (`fim run ...`), or launched
via an explicit `--graphical` flag from a shortcut or Start Menu tile
that wants to name the desktop app directly. All three have to result in
the right thing happening even though, to the underlying operating
system, they look like nothing more than "this same program got run with
these particular arguments (or none)." This file is the very first code
that runs either way — its only job is figuring out which of the three
situations just happened and handing off to the right place: the desktop
app (`launch_gui`) or the ordinary command-line parser
(`fim.cli.main`).

The
Windows release ships one `.exe`, opened by double-clicking (GUI, no
arguments), from a terminal (CLI), or via an explicit `--graphical
[--detach]` flag pair for a shortcut, `.bat` wrapper, or Start Menu tile
that wants to name the GUI directly rather than relying on the
zero-argument heuristic. `fim.cli.main` keeps its exact existing
signature, behavior, and test suite untouched; this module only adds
branches in front of it. `fim = "fim.launcher:main"` in
`pyproject.toml`'s `[project.scripts]` is the only thing that changes
which callable actually runs `fim` — every documented invocation with a
command still reaches the unmodified CLI parser.
"""

from __future__ import annotations

import logging
import multiprocessing
import os
import sys
from collections.abc import Sequence
from pathlib import Path

import yaml

from fim import crash_reports, logging_setup

logger = logging.getLogger(__name__)

# The exit status of a GUI launch that stopped on an unexpected error.
GUI_FAILURE_EXIT_STATUS = 1
# The exit status of an uncaught exception, as Python itself reports it.
UNCAUGHT_EXCEPTION_EXIT_STATUS = 1
# The conventional exit status for a process stopped by Ctrl+C (128 + SIGINT).
KEYBOARD_INTERRUPT_EXIT_STATUS = 130
# A single argument with one of these suffixes, naming an existing file,
# opens that configuration in the GUI (`_configuration_file_argument`).
CONFIGURATION_FILE_SUFFIXES = frozenset({".yaml", ".yml"})
# Starts the desktop app in safe mode, as `fim-gui --safe-mode` does;
# passed on as this variable, `fim.gui.app.SAFE_MODE_ENVIRONMENT_VARIABLE`
# (spelled out so this module never imports the GUI to learn it).
SAFE_MODE_FLAG = "--safe-mode"
SAFE_MODE_ENVIRONMENT_VARIABLE = "FIM_SAFE_MODE"
HOLD_CONSOLE_PROMPT = (
    "\nfim stopped with an error, shown above. Press Enter to close this window."
)


def main(argv: Sequence[str] | None = None) -> int:
    """Dispatch to the GUI (implicitly, or via --graphical) or the CLI.

    `fim.exe` invoked with zero arguments today already fails
    (`fim.cli.main`'s subparsers are `required=True`, so `parse_args`
    itself raises `SystemExit(2)` before any command runs) — there is no
    existing zero-argument behavior this branch could regress. Neither
    `--graphical` nor `--detach` collides with any flag `fim.cli`'s
    parser defines today, so every other invocation (`fim run ...`,
    `fim --version`, `fim init`, and so on) is unaffected: `arguments`
    matches none of the shapes below and control passes straight
    through to the unmodified CLI parser.

    Args:
        argv: Arguments excluding the program name, or ``None`` for
            ``sys.argv``.

    Returns:
        The dispatched entry point's own process-style exit status.
    """
    # First, before anything that can fail: a GUI launch loses stderr
    # (`launch_gui`'s `FreeConsole()`, or a Finder/Start-menu launch
    # with no terminal at all), so an uncaught exception must reach a
    # file instead (`fim.crash_reports`).
    crash_reports.install()
    # Configured from the environment, not a flag of this module's own:
    # this dispatcher is reached by every invocation, GUI or CLI alike,
    # before either front end's own argument parsing (`fim.cli`'s `-l`/
    # `-L`) has had a chance to run — `doc/fim-logging-design.md` §5.
    # `fim.cli.main` below reconfigures unconditionally from its own
    # parsed flags, so this call is what governs the GUI path fully and
    # this module's own one-line dispatch trace only; it is never the
    # last word for a CLI invocation.
    try:
        logging_config = os.environ.get("FIM_LOGGING_CONFIG")
        if logging_config:
            logging_setup.apply_logging_config_file(Path(logging_config))
        else:
            logging_setup.configure(
                os.environ.get("FIM_LOG_LEVEL", "warning"),
                logging_setup.parse_log_options(os.environ.get("FIM_LOG_OPTIONS")),
            )
    except (ValueError, OSError, yaml.YAMLError) as error:
        print(f"fim: error: {error}", file=sys.stderr)
        return 2
    # INFO, which the file handler always records
    # (`logging_setup.DEFAULT_FILE_LEVEL_FLOOR`): the first line of every
    # launch's log names the build and platform, and the dispatch line
    # below says which front end it went to.
    logger.info("starting %s", crash_reports.identity_line())

    original_arguments = sys.argv[1:] if argv is None else list(argv)
    # `--safe-mode` belongs to the desktop app: removed here so the GUI
    # branches below match as usual, and passed on as `FIM_SAFE_MODE`,
    # which a detached relaunch inherits. The CLI never sees it removed.
    safe_mode = SAFE_MODE_FLAG in original_arguments
    arguments = [item for item in original_arguments if item != SAFE_MODE_FLAG]
    if safe_mode and not _dispatches_to_gui(arguments):
        arguments = original_arguments
    elif safe_mode:
        os.environ[SAFE_MODE_ENVIRONMENT_VARIABLE] = "1"
    if arguments and arguments[0] == "--gui-job":
        # Internal only: GUI-owned work runs in an isolated process. Keep
        # this dispatch ahead of the public CLI parser.
        from fim.gui.job_worker import main as job_worker_main  # noqa: PLC0415

        result = job_worker_main(arguments[1:])
    elif not arguments:
        logger.info("dispatching to the GUI (zero-argument launch)")
        result = launch_gui(detach=False)
    elif arguments == ["--graphical"]:
        logger.info("dispatching to the GUI (--graphical)")
        result = launch_gui(detach=False)
    elif arguments in (["--graphical", "--detach"], ["--detach", "--graphical"]):
        logger.info("dispatching to the GUI (--graphical --detach)")
        result = launch_gui(detach=True)
    elif (configuration := _configuration_file_argument(arguments)) is not None:
        # One existing configuration file and nothing else: what Windows
        # sends when a file is dropped onto the `.exe` or opened with it
        # (**Open with**), and what a file association would send. Read
        # as a CLI command, the path is an invalid choice and the window
        # closes with the error; opening it in the GUI is what was meant.
        logger.info("dispatching to the GUI with configuration %s", configuration)
        result = launch_gui(detach=False, configuration=configuration)
    elif "--detach" in arguments and "--graphical" not in arguments:
        # A clear, argparse-style usage error rather than a silent no-op
        # — the same pattern `run`'s existing `--workers`/`--sequential`
        # mutual-exclusivity check already uses in cli.py.
        print("fim: error: --detach requires --graphical", file=sys.stderr)
        result = 2
    else:
        logger.info("dispatching to the CLI parser")
        # Deferred, not because this branch is rare (it is the most common
        # one — every ordinary `fim run`/`fim init`/... invocation reaches
        # it) but so that the GUI branches above never pay for importing
        # `fim.cli` at all, symmetric with `launch_gui` deferring
        # `fim.gui.app` below for the opposite reason.
        from fim.cli import main as cli_main  # noqa: PLC0415

        result = cli_main(arguments)
    return result


def _dispatches_to_gui(arguments: Sequence[str]) -> bool:
    """Say whether `main` would send `arguments` to the desktop app.

    Args:
        arguments: The command-line arguments, excluding the program
            name and any `--safe-mode`.

    Returns:
        `True` for no arguments, `--graphical` with or without
        `--detach`, or a single configuration file.
    """
    return (
        not arguments
        or list(arguments) == ["--graphical"]
        or sorted(arguments) == ["--detach", "--graphical"]
        or _configuration_file_argument(arguments) is not None
    )


def _configuration_file_argument(arguments: Sequence[str]) -> Path | None:
    """Return the configuration file when it is the only argument.

    Args:
        arguments: The command-line arguments, excluding the program
            name.

    Returns:
        The path when `arguments` is exactly one existing `.yaml` or
        `.yml` file, else `None`. A path that does not exist, or any
        other shape, stays a CLI invocation, so `fim init` and
        `fim run config.yaml` are unaffected.
    """
    if len(arguments) != 1:
        return None
    candidate = Path(arguments[0])
    if candidate.suffix.lower() not in CONFIGURATION_FILE_SUFFIXES:
        return None
    return candidate if candidate.is_file() else None


def _console_closes_with_this_process() -> bool:
    """Say whether this process's console window will close when it exits.

    True only on Windows, for a console that Explorer created for this
    launch: the `.exe` was double-clicked, a file was dropped onto it,
    or it was chosen with **Open with**. Such a window closes the moment
    the process exits, error message included. A console shared with
    another program (`cmd`, PowerShell, Windows Terminal) stays open,
    and so does one with stdin redirected, so neither needs holding.

    A PyInstaller onefile build runs as two processes on one console:
    the bootloader (this process's parent, the same executable) and
    Python. The bootloader is discounted, or a double-clicked launch
    would look shared.

    Args:
        None

    Returns:
        True when no other program is attached to this console.
    """
    # A positive platform test wrapping the body, not an early return:
    # mypy then skips the Windows-only body on other platforms instead
    # of flagging everything after the return (`launch_gui`).
    if sys.platform == "win32":
        try:
            if sys.stdin is None or not sys.stdin.isatty():
                return False
            import ctypes  # noqa: PLC0415 -- Windows-only

            capacity = 16
            process_ids = (ctypes.c_uint32 * capacity)()
            count = ctypes.windll.kernel32.GetConsoleProcessList(  # type: ignore[attr-defined]
                process_ids, capacity
            )
            # Zero: no console at all (`FreeConsole` already ran). More than
            # the buffer holds: certainly shared.
            if count == 0 or count > capacity:
                return False
            others = set(process_ids[:count]) - {os.getpid()}
            bootloader = _frozen_bootloader_process_id()
            if bootloader is not None:
                others.discard(bootloader)
            return not others
        except Exception:
            # Deliberately broad: this only decides whether to wait for
            # Enter, and must never turn an exit into a crash.
            logger.debug("could not inspect the console's processes", exc_info=True)
            return False
    return False


def _exit_status(code: object) -> int:
    """Convert a `SystemExit` code to the process exit status Python would use.

    Args:
        code: `SystemExit.code`.

    Returns:
        0 for `None`; the integer itself; otherwise 1, after printing
        the code to stderr, as the interpreter does.
    """
    if code is None:
        return 0
    if isinstance(code, int):
        return code
    print(code, file=sys.stderr)
    return 1


def _frozen_bootloader_process_id() -> int | None:
    """Return the PyInstaller bootloader's process ID, if this is a onefile build.

    The bootloader is this process's parent and runs the same
    executable. Anything else (a shell, Explorer, a source run) is not
    discounted.

    Args:
        None

    Returns:
        The parent's process ID when it runs `sys.executable`, else `None`.
    """
    if not getattr(sys, "frozen", False):
        return None
    import psutil  # noqa: PLC0415 -- only a frozen Windows build needs it

    parent = psutil.Process().parent()
    if parent is None:
        return None
    if Path(parent.exe()).resolve() != Path(sys.executable).resolve():
        return None
    return int(parent.pid)


def _hold_console_open_on_failure(status: int) -> None:
    """Wait for Enter before a failed launch's own console window closes.

    Only when the exit status is not zero and Explorer created the
    console for this launch (`_console_closes_with_this_process`).
    A terminal user, a successful run, and a GUI launch (its console is
    already detached) are never held.

    Args:
        status: The process exit status about to be returned.

    Returns:
        None
    """
    if status == 0 or not _console_closes_with_this_process():
        return
    try:
        print(HOLD_CONSOLE_PROMPT, file=sys.stderr, flush=True)
        input()
    except (EOFError, OSError, KeyboardInterrupt):
        return


def launch_gui(*, detach: bool, configuration: Path | None = None) -> int:
    """Start the GUI, either in this process or as a detached one.

    "Detached" means started as its own separate, independent process
    that keeps running after this one exits — the same idea as starting
    a program from a terminal with a trailing `&` on Unix, so the
    terminal itself becomes free to accept new commands immediately
    instead of waiting for that program to finish. Used only when
    something explicitly asks for the GUI via `--graphical --detach`
    (see `main`, above) — a shortcut or launcher script that wants to
    open the desktop app and immediately return control to whatever
    launched it, rather than blocking until the app window is closed.

    Args:
        detach: When true, relaunch this same executable/script with
            `--graphical` as an independent, detached process and
            return immediately; the calling shell is never blocked
            waiting for the GUI window to close. When false, run the
            GUI in this process — the correct default, since silently
            backgrounding a command a terminal user typed would be
            more surprising than simply blocking until the window
            closes.
        configuration: A configuration file to open in Configure once
            the window is ready (foreground launches only).

    Returns:
        0 for a detached launch (the child's own exit status is not
        this process's concern); the foreground GUI's own exit status
        otherwise.
    """
    if detach:
        import subprocess  # noqa: PLC0415 -- only needed for this one branch

        if getattr(sys, "frozen", False):
            # PyInstaller (the tool this project uses to bundle `fim`
            # into a single, plain, double-clickable file with no
            # separate Python installation required) sets `sys.frozen`
            # to `True` specifically to mark this situation — the same
            # flag `fim.__init__._load_version` already checks for the
            # bundled `version.txt`. In this case, `sys.argv[0]` is the
            # real, directly re-executable binary path — the exact same
            # file that is currently running, safe to launch again as a
            # brand-new, separate process.
            relaunch_argv = [sys.argv[0], "--graphical"]
        else:
            # Running from source -- a `python -m fim.launcher`
            # invocation (`bin/fim`'s own dev wrapper) or a real
            # `pip install -e .` console-script shim. `sys.argv[0]` is
            # not reliably re-executable on its own here: for `python -m
            # fim.launcher` specifically it is the raw `launcher.py`
            # source file path, which has no execute permission and no
            # shebang-driven interpreter of its own. Confirmed live:
            # `bin/fim --graphical --detach` failed with `PermissionError:
            # ... launcher.py` under the old sys.argv[0]-always
            # assumption. Re-invoking the exact same interpreter with
            # `-m` always works instead, since it resolves through
            # whatever site-packages/PYTHONPATH made this process
            # importable in the first place -- true for both `bin/fim`
            # and a real console-script shim.
            relaunch_argv = [sys.executable, "-m", "fim.launcher", "--graphical"]
        subprocess.Popen(
            relaunch_argv,
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        print("fim: GUI launched (detached)")
        return 0
    if sys.platform == "win32":
        # PyInstaller's console=True build (kept so --help,
        # --version, and run's progress output still work from a
        # terminal) would otherwise flash a console window behind the
        # GUI on a double-click launch. Applies to every foreground GUI
        # launch path, not only the zero-argument one -- `fim
        # --graphical` from an existing terminal deserves the same
        # no-flashing-console treatment. This is the one genuinely
        # Windows-specific mechanic in this dispatcher and has no
        # cross-platform automated coverage of its visual effect — only
        # the release workflow's Windows smoke step and the manual QA
        # checklist exercise it for real.
        import ctypes  # noqa: PLC0415 -- Windows-only

        ctypes.windll.kernel32.FreeConsole()  # type: ignore[attr-defined]
    try:
        # Deferred so a plain `fim run`/`fim init`/... invocation (the
        # `main` branch above) never imports `fim.gui.app` — and
        # therefore never imports `pywebview` — at all. Inside the
        # `try`: a broken GUI dependency fails right here, on import.
        from fim.gui.app import main as gui_main  # noqa: PLC0415

        # `[]`, not the default `None` (which would make `gui_main` parse
        # the *real* `sys.argv` itself — still `["--graphical"]` or
        # `["--graphical", "--detach"]` at this point, neither of which
        # `gui_main`'s own parser recognizes at all): `fim --graphical`
        # deliberately does not carry `fim.cli`'s own `--root`/`--results-
        # directory`/etc. flags through to the GUI it launches (`20260918-
        # claude-sonnet-5-configurable-storage-root-design.md`, `selby/
        # restricted`, §4's own documented scope decision) — the matching
        # `FIM_*` environment variables already work identically for this
        # launch path with no code here at all, and `fim-gui --root <path>`
        # (a separate, direct entry point) already covers the CLI-flag case
        # for anyone who wants one.
        return gui_main([] if configuration is None else [str(configuration)])
    except Exception as error:
        # Deliberately broad: whatever stopped the GUI, a windowed launch
        # has no console to show it, so the botanist gets a report file
        # and a dialog naming it instead of a window that never appears
        # (`fim.crash_reports.report_fatal_error`).
        crash_reports.report_fatal_error(error, where="the desktop app")
        return GUI_FAILURE_EXIT_STATUS


def run(argv: Sequence[str] | None = None) -> int:
    """Run `main` as the packaged executable's process entry point.

    Unlike `main`, never raises: an uncaught exception goes through
    `sys.excepthook` (a crash report, `fim.crash_reports`) and becomes
    exit status 1, a `SystemExit` becomes its status, and Ctrl+C
    becomes 130. Then, if the status is not zero and the console will
    close with this process, waits for Enter so the error stays
    readable (`_hold_console_open_on_failure`).

    Args:
        argv: Arguments excluding the program name, or `None` for
            `sys.argv`.

    Returns:
        The process exit status.
    """
    try:
        status = main(argv)
    except SystemExit as exit_request:
        status = _exit_status(exit_request.code)
    except KeyboardInterrupt:
        status = KEYBOARD_INTERRUPT_EXIT_STATUS
    except Exception:
        sys.excepthook(*sys.exc_info())
        status = UNCAUGHT_EXCEPTION_EXIT_STATUS
    _hold_console_open_on_failure(status)
    return status


if __name__ == "__main__":
    # In plain terms: this one line is required for batch runs
    # (`n_replicates` greater than one, see `fim.engine`) to work at all
    # in a packaged, double-clickable build — without it, every such
    # batch crashes instantly. The reasoning below explains exactly why;
    # skip it if the one-sentence version above is all you need.
    #
    # Required for `multiprocessing`'s 'spawn' start method (macOS's and
    # Windows's own default) to work at all in a frozen build: every
    # worker/resource-tracker process is a re-exec of this exact `fim`
    # binary (`sys.executable` *is* the frozen executable here), passed
    # a `--multiprocessing-fork ...` sentinel argv
    # (`multiprocessing.spawn.get_command_line`'s own frozen-build
    # branch). Without this call, that argv falls straight through to
    # `main()`'s own dispatch above -- none of its branches recognize
    # it, so it lands on the unmodified `fim.cli` parser and fails
    # immediately with "invalid choice: 'tracker_fd=...'" instead of
    # ever running the worker's actual payload. `freeze_support()`
    # detects exactly this argv shape and takes over before any of
    # `main()`'s own logic runs; for every other invocation (a real
    # user launch) it is a documented no-op. Confirmed against a real
    # local `.app` build: every `n_replicates > 1` batch failed
    # instantly with `concurrent.futures.process.BrokenProcessPool`
    # ("terminated abruptly") before this fix, both from the CLI and
    # the GUI, since both share the identical `ProcessPoolExecutor`
    # machinery (`fim.engine.simulate_params`).
    multiprocessing.freeze_support()
    raise SystemExit(run())
