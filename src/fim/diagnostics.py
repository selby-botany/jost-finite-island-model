"""Check this computer's setup for `fim doctor` and the support bundle.

Each check returns a status (`ok`, `warning`, or `problem`), a one-line
message, and optional detail lines, so a report reads as a short
checklist first and a reference second. Every check is local: nothing
here uses the network, and the report goes nowhere unless the botanist
sends it.

A check that itself fails becomes a `warning` naming the failure, never
an exception: a diagnostic tool that crashes on the machine it is meant
to diagnose is of no use. GUI modules are imported lazily, inside the
checks that need them, so `fim doctor` works where the GUI cannot start.

Support analysis: `20261209-claude-opus-5-5-fim-support-analysis.md`
(`selby/restricted`), P1 item 1.
"""

from __future__ import annotations

import datetime as dt
import importlib.metadata
import locale
import logging
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import yaml

from fim import crash_reports, paths

logger = logging.getLogger(__name__)

type Status = Literal["ok", "warning", "problem"]

_STATUS_ORDER: dict[Status, int] = {"ok": 0, "warning": 1, "problem": 2}
_GIB = 1024**3
# Below this much free space, a location is worth a warning: a batch's
# trajectories alone can reach hundreds of megabytes.
LOW_FREE_SPACE_BYTES = _GIB
REPORT_PREFIX = "doctor-"

# The WebView2 runtime's client ID, the same on every Windows machine.
_WEBVIEW2_CLIENT = (
    r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
)
_WEBVIEW2_KEYS: tuple[tuple[str, str], ...] = (
    ("HKEY_LOCAL_MACHINE", rf"SOFTWARE\WOW6432Node\{_WEBVIEW2_CLIENT}"),
    ("HKEY_LOCAL_MACHINE", rf"SOFTWARE\{_WEBVIEW2_CLIENT}"),
    ("HKEY_CURRENT_USER", rf"Software\{_WEBVIEW2_CLIENT}"),
)
_DOTNET_KEY = r"SOFTWARE\Microsoft\NET Framework Setup\NDP\v4\Full"
# .NET Framework 4.7.2, the oldest `pythonnet` 3 supports: pywebview
# reaches WebView2 through it on Windows.
MINIMUM_DOTNET_RELEASE = 461808
# `IMAGE_FILE_MACHINE_*` values `IsWow64Process2` reports.
_WINDOWS_MACHINES = {0x014C: "x86", 0x8664: "AMD64", 0xAA64: "ARM64"}
ONEDRIVE_VARIABLES = ("OneDrive", "OneDriveConsumer", "OneDriveCommercial")


@dataclass(frozen=True, slots=True)
class Check:
    """One diagnostic check's outcome.

    Args:
        name: Short label, for example `storage`.
        status: `ok`, `warning`, or `problem`.
        message: One line saying what was found.
        details: Further lines, shown indented under the message.
    """

    name: str
    status: Status
    message: str
    details: tuple[str, ...] = ()


def collect(*, self_test: bool = True) -> list[Check]:
    """Run every check, in report order.

    Args:
        self_test: Also run a tiny simulation (about a second) to prove
            the engine works on this computer.

    Returns:
        One `Check` per area, never raising.
    """
    checks: list[tuple[str, Callable[[], Check]]] = [
        ("identity", _check_identity),
        ("system", _check_system),
        ("emulation", _check_emulation),
        ("storage", _check_storage),
        ("OneDrive", _check_onedrive),
        ("web view", _check_web_view),
        ("engine", lambda: _check_engine(self_test=self_test)),
        ("earlier failures", _check_earlier_failures),
    ]
    return [_guarded(name, check) for name, check in checks]


def default_report_path() -> Path:
    """Return where `fim doctor` saves its report by default.

    Args:
        None

    Returns:
        `doctor-YYYYMMDD-HHMMSS.txt` in the log directory, beside
        `fim.log` and any crash reports.
    """
    stamp = dt.datetime.now(dt.UTC).astimezone().strftime("%Y%m%d-%H%M%S")
    return crash_reports.report_directory() / f"{REPORT_PREFIX}{stamp}.txt"


def format_report(checks: Sequence[Check]) -> str:
    """Render checks as the plain-text report `fim doctor` prints.

    Args:
        checks: `collect`'s result.

    Returns:
        The report, newline-terminated: a header, one block per check
        (`[status] name: message`, then indented details), and a
        one-line count of each status.
    """
    stamp = dt.datetime.now(dt.UTC).astimezone().isoformat(timespec="seconds")
    lines = ["fim diagnostic report", f"generated {stamp}", ""]
    for check in checks:
        lines.append(f"{'[' + check.status + ']':<10} {check.name}: {check.message}")
        lines.extend(f"{'':<10} {detail}" for detail in check.details)
    counts = dict.fromkeys(_STATUS_ORDER, 0)
    for check in checks:
        counts[check.status] += 1
    lines.extend(
        [
            "",
            f"summary: {counts['ok']} ok, {counts['warning']} warning(s), "
            f"{counts['problem']} problem(s)",
        ]
    )
    return "\n".join(lines) + "\n"


def has_problem(checks: Sequence[Check]) -> bool:
    """Say whether any check found a problem.

    Args:
        checks: `collect`'s result.

    Returns:
        True when at least one check's status is `problem`.
    """
    return any(check.status == "problem" for check in checks)


def preferences_file() -> Path:
    """Return the desktop app's preferences file path.

    Imported lazily, so the command-line tools never load the GUI
    package unless they need this one path.

    Args:
        None

    Returns:
        The path `fim.gui.preferences.preferences_file_path` names.

    Raises:
        ImportError: When the GUI package cannot be imported.
    """
    from fim.gui.preferences import preferences_file_path  # noqa: PLC0415

    return preferences_file_path()


def write_report(text: str, path: Path) -> Path:
    """Save a report, creating its directory if needed.

    Args:
        text: `format_report`'s result.
        path: Where to write it.

    Returns:
        `path`.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _check_earlier_failures() -> Check:
    """Report crash reports and native faults already in the log directory."""
    directory = crash_reports.report_directory()
    reports = sorted(
        directory.glob(f"{crash_reports.CRASH_REPORT_PREFIX}*.txt"),
        key=lambda path: path.stat().st_mtime,
    )
    faults = directory / crash_reports.NATIVE_FAULT_LOG_NAME
    fault_bytes = faults.stat().st_size if faults.is_file() else 0
    details: list[str] = []
    if reports:
        details.append(f"crash reports: {len(reports)}, newest {reports[-1].name}")
    if fault_bytes:
        details.append(f"{faults.name}: {fault_bytes} bytes")
    if not details:
        return Check("earlier failures", "ok", "no crash reports or native faults")
    return Check(
        "earlier failures",
        "warning",
        f"earlier failures were recorded in {directory}",
        tuple(details),
    )


def _check_emulation() -> Check:
    """Report whether this build runs under processor emulation."""
    python_machine = platform.machine()
    native = _native_machine()
    if native is None or _same_machine(native, python_machine):
        return Check(
            "emulation",
            "ok",
            f"running natively ({python_machine or 'unknown processor'})",
        )
    return Check(
        "emulation",
        "warning",
        f"a {python_machine} build is running under emulation on an {native} "
        f"computer; the {native} build runs faster",
    )


def _check_engine(*, self_test: bool) -> Check:
    """Report the compiled engine's availability, and run a tiny simulation."""
    from fim.engine.backends import numba_is_available  # noqa: PLC0415

    details = [
        "numba (compiled engine): "
        + ("available" if numba_is_available() else "not available")
    ]
    if not self_test:
        return Check("engine", "ok", "self-test skipped", tuple(details))
    try:
        seconds = _run_tiny_simulation()
    except Exception as error:
        # Deliberately broad: any failure here is the finding itself.
        logger.warning("doctor self-test simulation failed", exc_info=True)
        return Check(
            "engine",
            "problem",
            f"a tiny test simulation failed: {error}",
            tuple(details),
        )
    return Check(
        "engine",
        "ok",
        f"a tiny test simulation completed in {seconds:.2f} s",
        tuple(details),
    )


def _check_identity() -> Check:
    """Report the build and platform identity, as a crash report heads it."""
    return Check(
        "identity",
        "ok",
        crash_reports.identity_line(),
        tuple(f"{label}: {value}" for label, value in crash_reports.build_identity()),
    )


def _check_onedrive() -> Check:
    """Warn when results live inside a OneDrive-synced folder (Windows)."""
    roots = [
        Path(os.environ[name]) for name in ONEDRIVE_VARIABLES if os.environ.get(name)
    ]
    if not roots:
        return Check("OneDrive", "ok", "no OneDrive folder in use")
    results = paths.results_directory()
    for root in roots:
        if _is_within(results, root):
            return Check(
                "OneDrive",
                "warning",
                "results are inside a OneDrive folder; syncing can slow runs "
                "or lock files while fim writes them",
                (f"results directory: {results}", f"OneDrive: {root}"),
            )
    return Check(
        "OneDrive",
        "ok",
        "results are outside OneDrive",
        tuple(f"OneDrive: {root}" for root in roots),
    )


def _check_storage() -> Check:
    """Check each location fim writes: present, writable, and with free space."""
    locations: list[tuple[str, Path]] = [
        ("results directory", paths.results_directory()),
        ("log directory", crash_reports.report_directory()),
        ("preferences file", preferences_file().parent),
        ("temporary directory", Path(tempfile.gettempdir())),
    ]
    status: Status = "ok"
    problems: list[str] = []
    details: list[str] = []
    for label, location in locations:
        writable, note = _probe_directory(location)
        free = _free_bytes(location)
        free_text = (
            f"{free / _GIB:.1f} GiB free" if free is not None else "free space unknown"
        )
        details.append(f"{label}: {location} ({note}, {free_text})")
        if not writable:
            status = "problem"
            problems.append(f"{label} is not writable")
        elif free is not None and free < LOW_FREE_SPACE_BYTES:
            status = _worse(status, "warning")
            problems.append(f"{label} has less than 1 GiB free")
    message = "; ".join(problems) if problems else "every location is writable"
    return Check("storage", status, message, tuple(details))


def _check_system() -> Check:
    """Describe the operating system, processor, memory, and text encodings."""
    details = [
        f"operating system: {platform.system()} {platform.release()} "
        f"({platform.version()})",
        f"processors: {os.cpu_count()}",
    ]
    try:
        import psutil  # noqa: PLC0415

        memory = psutil.virtual_memory()
        details.append(
            f"memory: {memory.total / _GIB:.1f} GiB total, "
            f"{memory.available / _GIB:.1f} GiB available"
        )
    except Exception as error:
        details.append(f"memory: unavailable ({error})")
    details.extend(
        [
            f"locale: {locale.getlocale()}",
            f"preferred encoding: {locale.getpreferredencoding(False)}",
            f"file system encoding: {sys.getfilesystemencoding()}",
            f"stdout encoding: {getattr(sys.stdout, 'encoding', None)}",
        ]
    )
    code_page = _windows_console_code_page()
    if code_page is not None:
        details.append(f"console code page: {code_page}")
    return Check(
        "system", "ok", f"{platform.system()} {platform.machine()}", tuple(details)
    )


def _check_web_view() -> Check:
    """Check the native web view the desktop app needs, per platform."""
    details = [f"pywebview: {_package_version('pywebview')}"]
    # One assignment per platform branch, not early returns: mypy skips a
    # branch for another platform, but flags code after a return as
    # unreachable (`fim.launcher.launch_gui`).
    if sys.platform == "win32":
        check = _windows_web_view_check(details)
    elif sys.platform == "darwin":
        details.append(f"macOS: {platform.mac_ver()[0]}")
        check = Check("web view", "ok", "WKWebView is part of macOS", tuple(details))
    else:
        check = _linux_web_view_check(details)
    return check


def _free_bytes(location: Path) -> int | None:
    """Return free space at `location`, or at its nearest existing ancestor."""
    existing = _nearest_existing(location)
    if existing is None:
        return None
    try:
        return shutil.disk_usage(existing).free
    except OSError:
        return None


def _guarded(name: str, check: Callable[[], Check]) -> Check:
    """Run one check, turning its own failure into a `warning`."""
    try:
        return check()
    except Exception as error:
        # Deliberately broad: one broken check must not cost the report.
        logger.debug("diagnostic check %s failed", name, exc_info=True)
        return Check(name, "warning", f"could not check: {error}")


def _is_within(path: Path, root: Path) -> bool:
    """Say whether `path` is `root` or inside it, comparing resolved paths."""
    try:
        path.resolve().relative_to(root.resolve())
    except ValueError:
        return False
    return True


def _linux_web_view_check(details: list[str]) -> Check:
    """Check for the WebKitGTK 4.1 typelib pywebview's GTK backend needs."""
    try:
        import gi  # type: ignore[import-not-found,unused-ignore]  # noqa: PLC0415

        gi.require_version("WebKit2", "4.1")
    except (ImportError, ValueError) as error:
        return Check(
            "web view",
            "problem",
            "WebKitGTK 4.1 was not found; the desktop app cannot open",
            (*details, f"detail: {error}"),
        )
    return Check("web view", "ok", "WebKitGTK 4.1 is installed", tuple(details))


def _native_machine() -> str | None:
    """Return the computer's own processor type, when it can be learned.

    Windows: `IsWow64Process2`'s native machine. macOS: `ARM64` when
    `sysctl.proc_translated` says this process runs under Rosetta.
    Elsewhere: `None` (no emulation check).
    """
    machine: str | None = None
    if sys.platform == "win32":
        import ctypes  # noqa: PLC0415 -- Windows-only

        process_machine = ctypes.c_ushort()
        native_machine = ctypes.c_ushort()
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        if kernel32.IsWow64Process2(
            kernel32.GetCurrentProcess(),
            ctypes.byref(process_machine),
            ctypes.byref(native_machine),
        ):
            machine = _WINDOWS_MACHINES.get(native_machine.value)
    elif sys.platform == "darwin":
        result = subprocess.run(
            ["sysctl", "-n", "sysctl.proc_translated"],
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
        if result.stdout.strip() == "1":
            machine = "ARM64"
    return machine


def _nearest_existing(location: Path) -> Path | None:
    """Return `location` or its nearest ancestor that exists."""
    for candidate in (location, *location.parents):
        if candidate.exists():
            return candidate
    return None


def _package_version(name: str) -> str:
    """Return an installed distribution's version, or `unknown`.

    A packaged build may not carry distribution metadata at all.
    """
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return "unknown"


def _probe_directory(location: Path) -> tuple[bool, str]:
    """Say whether fim can write in `location`, by trying it.

    An existing directory is probed by creating and deleting a file. A
    missing one is judged by its nearest existing ancestor, since fim
    creates it on first use.

    Returns:
        `(writable, note)`, where the note says what was found.
    """
    if location.is_dir():
        try:
            with tempfile.NamedTemporaryFile(dir=location, prefix=".fim-doctor-"):
                pass
        except OSError as error:
            return False, f"exists, not writable: {error.strerror or error}"
        return True, "exists, writable"
    if location.exists():
        return False, "exists but is not a directory"
    ancestor = _nearest_existing(location)
    if ancestor is not None and ancestor.is_dir() and os.access(ancestor, os.W_OK):
        return True, f"not created yet; {ancestor} is writable"
    return False, "not created yet, and cannot be"


def _read_registry_value(root: str, key: str, value: str) -> str | None:
    """Read one Windows registry value as text, or `None` if absent.

    Separate so tests can replace it on any platform.
    """
    import winreg  # noqa: PLC0415 -- Windows-only

    try:
        with winreg.OpenKey(getattr(winreg, root), key) as handle:  # type: ignore[attr-defined,unused-ignore]
            data, _kind = winreg.QueryValueEx(handle, value)  # type: ignore[attr-defined,unused-ignore]
    except OSError:
        return None
    return str(data)


def _run_tiny_simulation() -> float:
    """Run the packaging smoke test's tiny configuration once, in process.

    Returns:
        Elapsed seconds.
    """
    from fim.cli import STARTER_CONFIG  # noqa: PLC0415
    from fim.engine import simulate_params  # noqa: PLC0415
    from fim.model.params import SimulationParams  # noqa: PLC0415

    mapping = yaml.safe_load(STARTER_CONFIG)
    mapping.update(
        {
            "N": 20,
            "d": 2,
            "precision": 1.0,
            "max_generations": 10,
            "n_replicates": 1,
            "engine_backend": "lineal",
        }
    )
    params = SimulationParams.from_mapping(mapping)
    started = time.perf_counter()
    simulate_params(params)
    return time.perf_counter() - started


def _same_machine(native: str, python_machine: str) -> bool:
    """Compare processor names across `platform` and Windows spellings."""
    aliases = {
        "x86_64": "AMD64",
        "amd64": "AMD64",
        "arm64": "ARM64",
        "aarch64": "ARM64",
    }

    def normalize(name: str) -> str:
        return aliases.get(name.lower(), name.upper())

    return normalize(native) == normalize(python_machine)


def _windows_console_code_page() -> int | None:
    """Return the Windows console's output code page, or `None` elsewhere."""
    if sys.platform == "win32":
        import ctypes  # noqa: PLC0415 -- Windows-only

        page = ctypes.windll.kernel32.GetConsoleOutputCP()  # type: ignore[attr-defined]
        return int(page) or None
    return None


def _windows_web_view_check(details: list[str]) -> Check:
    """Check the WebView2 runtime and .NET Framework pywebview needs."""
    version = next(
        (
            found
            for root, key in _WEBVIEW2_KEYS
            if (found := _read_registry_value(root, key, "pv"))
            not in (None, "", "0.0.0.0")
        ),
        None,
    )
    release_text = _read_registry_value("HKEY_LOCAL_MACHINE", _DOTNET_KEY, "Release")
    release = int(release_text) if release_text and release_text.isdigit() else None
    details.append(f"WebView2 runtime: {version or 'not found'}")
    details.append(
        f".NET Framework release: {release if release is not None else 'not found'}"
    )
    problems = []
    if version is None:
        problems.append(
            "the Microsoft Edge WebView2 Runtime is not installed; "
            "install it from Microsoft's WebView2 page"
        )
    if release is None or release < MINIMUM_DOTNET_RELEASE:
        problems.append(".NET Framework 4.7.2 or newer was not found")
    if problems:
        return Check("web view", "problem", "; ".join(problems), tuple(details))
    return Check(
        "web view", "ok", "WebView2 and .NET Framework are installed", tuple(details)
    )


def _worse(first: Status, second: Status) -> Status:
    """Return the more serious of two statuses."""
    return first if _STATUS_ORDER[first] >= _STATUS_ORDER[second] else second
