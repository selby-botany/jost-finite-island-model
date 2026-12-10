"""Tests for the desktop app's safe mode (`fim.gui.app`).

Safe mode starts with default settings kept in a temporary preferences
file, so a saved setting that stops the app from starting can be
stepped around. The Shift key and the temporary folder are replaced,
and `main` is stopped right after it builds the `Api`, so no window
opens and each test is a pure function of its commit.
"""

from __future__ import annotations

import argparse
import atexit
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from fim import paths
from fim.gui import app as app_module
from fim.gui import preferences as preferences_module
from fim.gui.app import SAFE_MODE_WARNING, Api
from fim.gui.preferences import (
    GuiPreferences,
    load_preferences,
    preferences_file_override,
    save_preferences,
)


class _WindowNotWantedError(Exception):
    """Raised in place of opening a window, to stop `main` early."""


def _arguments(*, safe_mode: bool = False) -> argparse.Namespace:
    """Return parsed `fim-gui` arguments."""
    return app_module._gui_argument_parser().parse_args(
        ["--safe-mode"] if safe_mode else []
    )


@pytest.fixture
def temporary_folders(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> list[Callable[..., Any]]:
    """Make safe mode's temporary folder `tmp_path / "safe"`.

    Returns:
        The cleanups `main` registered with `atexit`, not run.
    """

    def fake_mkdtemp(**_options: object) -> str:
        folder = tmp_path / "safe"
        folder.mkdir()
        return str(folder)

    registered: list[Callable[..., Any]] = []
    monkeypatch.setattr(tempfile, "mkdtemp", fake_mkdtemp)
    monkeypatch.setattr(
        atexit,
        "register",
        lambda function, *_a, **_k: registered.append(function),
    )
    return registered


@pytest.mark.parametrize(
    ("flag", "variable", "shift", "expected"),
    [
        (True, None, False, "--safe-mode"),
        (False, "1", False, "FIM_SAFE_MODE=1"),
        (False, None, True, "Shift held at start"),
        (False, "0", False, None),
        (False, None, False, None),
    ],
)
def test_safe_mode_is_asked_for_by_flag_variable_or_shift_key(
    monkeypatch: pytest.MonkeyPatch,
    flag: bool,
    variable: str | None,
    shift: bool,
    expected: str | None,
) -> None:
    """Each way in names itself, for the log; nothing else turns it on."""
    if variable is not None:
        monkeypatch.setenv(app_module.SAFE_MODE_ENVIRONMENT_VARIABLE, variable)
    monkeypatch.setattr(app_module, "_shift_key_held", lambda: shift)

    assert app_module._safe_mode_reason(_arguments(safe_mode=flag)) == expected


def test_entering_safe_mode_uses_a_fresh_preferences_file(
    tmp_path: Path, temporary_folders: list[Callable[..., Any]]
) -> None:
    """Defaults, Welcome dismissed, and the folder removed at exit."""
    path = app_module._enter_safe_mode()

    preferences, warning = load_preferences(path)
    assert path == tmp_path / "safe" / "preferences.json"
    assert preferences_file_override() == path
    assert warning is None
    assert preferences == GuiPreferences(welcome_dismissed=True)
    assert len(temporary_folders) == 1


def test_a_safe_mode_api_shows_the_banner_first() -> None:
    """The page's first startup warning says safe mode is on and how to leave."""
    assert Api(safe_mode=True).get_startup_warnings()[0] == SAFE_MODE_WARNING
    assert SAFE_MODE_WARNING not in Api().get_startup_warnings()


@pytest.mark.parametrize("safe_mode", [False, True])
def test_main_in_safe_mode_ignores_saved_settings_and_leaves_them_alone(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    temporary_folders: list[Callable[..., Any]],
    safe_mode: bool,
) -> None:
    """A saved results location is not applied, and the saved file is untouched."""
    for name in ("FIM_RESULTS_DIRECTORY", "FIM_HOME"):
        monkeypatch.delenv(name, raising=False)
    saved = tmp_path / "preferences.json"
    elsewhere = tmp_path / "elsewhere"
    save_preferences(saved, GuiPreferences(results_location_override=str(elsewhere)))
    before = saved.read_bytes()
    built: list[bool] = []

    def recording_api(*, safe_mode: bool = False, **_options: object) -> Api:
        built.append(safe_mode)
        return Api(preferences_path=tmp_path / "unused.json", safe_mode=safe_mode)

    def no_window(**_options: object) -> None:
        raise _WindowNotWantedError

    # The real lookup, which honors `--preferences-file` and safe mode's
    # override; the GUI conftest replaces it with a fixed path.
    monkeypatch.setattr(
        app_module, "preferences_file_path", preferences_module.preferences_file_path
    )
    monkeypatch.setattr(app_module, "Api", recording_api)
    monkeypatch.setattr(app_module, "create_window", no_window)
    monkeypatch.setattr(app_module, "_seed_bundled_examples", lambda: None)
    arguments = ["--preferences-file", str(saved)]

    with pytest.raises(_WindowNotWantedError):
        app_module.main([*arguments, "--safe-mode"] if safe_mode else arguments)

    assert built == [safe_mode]
    assert saved.read_bytes() == before
    if safe_mode:
        assert paths.results_directory_override() is None
        assert preferences_file_override() == tmp_path / "safe" / "preferences.json"
    else:
        assert paths.results_directory_override() == elsewhere
        assert preferences_file_override() == saved


def test_the_launcher_names_the_same_environment_variable() -> None:
    """`fim --safe-mode` passes on the variable `fim-gui` reads."""
    from fim import launcher  # noqa: PLC0415

    assert launcher.SAFE_MODE_ENVIRONMENT_VARIABLE == (
        app_module.SAFE_MODE_ENVIRONMENT_VARIABLE
    )
