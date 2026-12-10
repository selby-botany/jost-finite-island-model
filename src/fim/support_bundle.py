"""Gather what a problem report needs into one zip a botanist can email.

`plan()` decides what goes in and lists it, so a person (or the desktop
app's dialog) can see the contents before anything is written.
`create()` writes the zip. The bundle holds:

- `README.txt`: what the bundle is, what it leaves out, and anything
  skipped;
- `diagnostics.txt`: the `fim doctor` report;
- `logs/`: `fim.log` and its rotated copies, the newest crash reports
  and `doctor-*.txt` reports, and `native-faults.log` if not empty;
- `preferences.json`: the desktop app's saved settings;
- `runs/`: the most recent runs' settings, lifecycle state, saved
  desktop-app form, and summary results. Trajectories, images,
  checkpoints, replicate folders, and the bundled examples are left
  out.

The home folder's path is replaced by `~` in every text file, and files
over `MAX_FILE_BYTES` are skipped and named in `README.txt`. Nothing is
sent anywhere: the botanist attaches the file to an email.

Support analysis: `20261209-claude-opus-5-5-fim-support-analysis.md`
(`selby/restricted`), P1 item 2.
"""

from __future__ import annotations

import datetime as dt
import logging
import os
import zipfile
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

import fim
from fim import crash_reports, diagnostics, paths
from fim.examples.seed import EXAMPLES_DIRECTORY_NAME
from fim.persistence.run_checkpoint import CHECKPOINTS_DIRECTORY_NAME
from fim.persistence.run_lifecycle import RUN_LIFECYCLE_FILE_NAME

logger = logging.getLogger(__name__)

DEFAULT_RUN_COUNT = 5
MAX_CRASH_REPORTS = 20
MAX_DOCTOR_REPORTS = 3
MAX_FILE_BYTES = 2 * 1024 * 1024
# The per-run files worth sending: a run's settings, its lifecycle
# state (`run.json`: whether it finished, and its last error), the form
# the desktop app saved it from, and its summary results.
# `gui-form.json` is `fim.gui.object_bridge.GUI_FORM_FILE_NAME`, spelled
# out to keep the GUI package unloaded; a test holds the two equal.
RUN_FILES = (
    "manifest.json",
    "metadata.json",
    RUN_LIFECYCLE_FILE_NAME,
    "gui-form.json",
    "report.json",
    "summary.json",
    "config.yaml",
)
# Folders never searched for runs: a batch's replicates (the batch's own
# summary covers them), checkpoints, the examples every install ships
# identically, and fim's hidden folders.
_SKIPPED_RUN_FOLDERS = frozenset({CHECKPOINTS_DIRECTORY_NAME, EXAMPLES_DIRECTORY_NAME})
_SKIPPED_RUN_FOLDER_PREFIXES = ("replicate-", ".")


@dataclass(frozen=True, slots=True)
class BundleEntry:
    """One file in the bundle.

    Args:
        archive_name: Its path inside the zip, with `/` separators.
        size: Its size in bytes, before compression.
        source: The file it is read from, or `None` for generated text.
        text: The generated text, when `source` is `None`.
    """

    archive_name: str
    size: int
    source: Path | None = None
    text: str | None = None


@dataclass(frozen=True, slots=True)
class BundlePlan:
    """What a bundle would contain.

    Args:
        entries: The files, in archive order.
        skipped: Files left out, each as `path (reason)`.
    """

    entries: tuple[BundleEntry, ...]
    skipped: tuple[str, ...]


def bundle_file_name(now: dt.datetime | None = None) -> str:
    """Return the bundle's file name, naming the version and the time.

    Args:
        now: The time to stamp; defaults to now.

    Returns:
        For example `fim-support-1.2.0-20261210-113000.zip`.
    """
    moment = now if now is not None else dt.datetime.now(dt.UTC).astimezone()
    version = fim.__version__.replace("/", "-").replace("\\", "-")
    return f"fim-support-{version}-{moment.strftime('%Y%m%d-%H%M%S')}.zip"


def create(bundle: BundlePlan, destination: Path | None = None) -> Path:
    """Write a planned bundle as one zip.

    Written under a temporary name and renamed when complete, so a
    half-written bundle is never mistaken for a whole one.

    Args:
        bundle: `plan()`'s result.
        destination: The folder to write into; defaults to
            `default_destination()`.

    Returns:
        The zip's path.
    """
    folder = destination if destination is not None else default_destination()
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / bundle_file_name()
    partial = target.with_name(target.name + ".partial")
    home = _home_text()
    with zipfile.ZipFile(partial, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("README.txt", _scrub(_readme(bundle).encode("utf-8"), home))
        for entry in bundle.entries:
            data = (
                entry.source.read_bytes()
                if entry.source is not None
                else (entry.text or "").encode("utf-8")
            )
            archive.writestr(entry.archive_name, _scrub(data, home))
    partial.replace(target)
    logger.info("wrote support bundle: %s (%d files)", target, len(bundle.entries) + 1)
    return target


def default_destination() -> Path:
    """Return the first existing of Desktop, OneDrive Desktop, Downloads, home.

    A visible folder, so the botanist can find the file to attach.

    Args:
        None

    Returns:
        The folder to write the bundle into.
    """
    home = Path.home()
    # Windows can redirect Desktop into OneDrive; these variables name it.
    onedrive = [
        Path(os.environ[name]) / "Desktop"
        for name in diagnostics.ONEDRIVE_VARIABLES
        if os.environ.get(name)
    ]
    candidates = [home / "Desktop", *onedrive, home / "Downloads", home]
    return next((folder for folder in candidates if folder.is_dir()), home)


def plan(*, run_count: int = DEFAULT_RUN_COUNT, self_test: bool = True) -> BundlePlan:
    """Decide what a bundle would contain, without writing anything.

    Args:
        run_count: How many of the most recent runs to include.
        self_test: Run the doctor's tiny test simulation for
            `diagnostics.txt`.

    Returns:
        The planned entries and the files skipped.
    """
    entries: list[BundleEntry] = []
    skipped: list[str] = []
    report = diagnostics.format_report(diagnostics.collect(self_test=self_test))
    entries.append(
        BundleEntry("diagnostics.txt", len(report.encode("utf-8")), text=report)
    )
    log_directory = crash_reports.report_directory()
    _add_files(entries, skipped, "logs", _log_files(log_directory))
    preferences = _preferences_file()
    if preferences is not None and preferences.is_file():
        _add_files(entries, skipped, "", [preferences])
    results = paths.results_directory()
    for run in _recent_runs(results, run_count):
        relative = run.relative_to(results).as_posix()
        files = [run / name for name in RUN_FILES if (run / name).is_file()]
        _add_files(entries, skipped, f"runs/{relative}", files)
    return BundlePlan(tuple(entries), tuple(skipped))


def _add_files(
    entries: list[BundleEntry],
    skipped: list[str],
    folder: str,
    files: Iterable[Path],
) -> None:
    """Plan `files` under `folder` in the archive, skipping oversized ones."""
    for path in files:
        size = path.stat().st_size
        if size > MAX_FILE_BYTES:
            skipped.append(
                f"{path} ({size} bytes, over the {MAX_FILE_BYTES}-byte limit)"
            )
            continue
        name = f"{folder}/{path.name}" if folder else path.name
        entries.append(BundleEntry(name, size, source=path))


def _home_text() -> str:
    """Return the home folder's path as text, for scrubbing."""
    return str(Path.home())


def _log_files(directory: Path) -> list[Path]:
    """Return the log directory's files worth sending, oldest-first per kind."""
    if not directory.is_dir():
        return []
    files = sorted(directory.glob("fim.log*"))
    files.extend(
        _newest(
            directory.glob(f"{crash_reports.CRASH_REPORT_PREFIX}*.txt"),
            MAX_CRASH_REPORTS,
        )
    )
    files.extend(
        _newest(directory.glob(f"{diagnostics.REPORT_PREFIX}*.txt"), MAX_DOCTOR_REPORTS)
    )
    faults = directory / crash_reports.NATIVE_FAULT_LOG_NAME
    if faults.is_file() and faults.stat().st_size > 0:
        files.append(faults)
    return files


def _newest(files: Iterable[Path], count: int) -> list[Path]:
    """Return the `count` most recently modified of `files`, oldest first."""
    ordered = sorted(files, key=lambda path: (path.stat().st_mtime, path.name))
    return ordered[-count:] if count > 0 else []


def _preferences_file() -> Path | None:
    """Return the desktop app's preferences file, or `None` if unavailable."""
    try:
        return diagnostics.preferences_file()
    except ImportError:
        return None


def _readme(bundle: BundlePlan) -> str:
    """Explain the bundle to whoever opens it."""
    stamp = dt.datetime.now(dt.UTC).astimezone().isoformat(timespec="seconds")
    lines = [
        "fim support bundle",
        "",
        f"Created {stamp} by {crash_reports.identity_line()}.",
        "",
        "This archive helps diagnose a problem with fim. It contains:",
        "",
        "- diagnostics.txt: a check of this computer's setup (fim doctor)",
        "- logs/: fim's log, crash reports, and earlier diagnostic reports",
        "- preferences.json: the desktop app's saved settings",
        "- runs/: the settings and summary results of the most recent runs",
        "",
        "It does not contain trajectories, images, checkpoints, replicate",
        "folders, the bundled examples, or anything outside fim's own",
        "folders. The home folder's path is shown as ~.",
        "",
        "Files:",
        "",
    ]
    lines.extend(
        f"- {entry.archive_name} ({entry.size} bytes)" for entry in bundle.entries
    )
    if bundle.skipped:
        lines.extend(["", "Skipped:", ""])
        lines.extend(f"- {item}" for item in bundle.skipped)
    return "\n".join(lines) + "\n"


def _recent_runs(results: Path, count: int) -> list[Path]:
    """Return the `count` most recent run folders under `results`, newest first.

    A run folder is one holding `manifest.json`. Replicate, checkpoint,
    example, and hidden folders are not searched.
    """
    if count <= 0 or not results.is_dir():
        return []
    runs: list[tuple[float, Path]] = []
    for folder, subfolders, files in os.walk(results):
        subfolders[:] = [
            name
            for name in subfolders
            if name not in _SKIPPED_RUN_FOLDERS
            and not name.startswith(_SKIPPED_RUN_FOLDER_PREFIXES)
        ]
        if "manifest.json" in files:
            run = Path(folder)
            runs.append(((run / "manifest.json").stat().st_mtime, run))
    runs.sort(key=lambda item: (item[0], str(item[1])), reverse=True)
    return [run for _mtime, run in runs[:count]]


def _scrub(data: bytes, home: str) -> bytes:
    """Replace the home folder's path with `~` in text; leave binary alone.

    Covers the plain form, the forward-slash form, and the JSON-escaped
    form (`C:\\\\Users\\\\...`) a Windows path takes inside JSON.
    """
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return data
    variants: Sequence[str] = sorted(
        {home, home.replace("\\", "/"), home.replace("\\", "\\\\")},
        key=len,
        reverse=True,
    )
    for variant in variants:
        if variant:
            text = text.replace(variant, "~")
    return text.encode("utf-8")
