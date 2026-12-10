"""Tests for Settings' "Diagnostic logging" field (`fim.gui.app`).

"Detailed" records DEBUG lines in `fim.log` for a problem report; it is
saved as `gui.log_level`, applied at once, and applied at every launch
unless `--logging-config` or a `FIM_LOG*` variable sets logging. The
logging environment is cleared and `main` stops right after building
the `Api`, so each test is a pure function of its commit.
"""

from __future__ import annotations

import atexit
import json
import logging
import logging.handlers
import tempfile
from pathlib import Path

import pytest

from fim.gui import app as app_module
from fim.gui import preferences as preferences_module
from fim.gui.app import Api, create_window
from fim.gui.preferences import GuiPreferences, save_preferences

from .conftest import RUN_VIEW_READY, drive_and_read


class _WindowNotWantedError(Exception):
    """Raised in place of opening a window, to stop `main` early."""


@pytest.fixture(autouse=True)
def _no_logging_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Clear every variable that would set logging ahead of Settings."""
    for name in app_module._LOGGING_ENVIRONMENT_VARIABLES:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def applied(monkeypatch: pytest.MonkeyPatch) -> list[str | None]:
    """Record `_apply_log_level` calls instead of reconfiguring logging.

    Returns:
        Each level applied, in order.
    """
    calls: list[str | None] = []
    monkeypatch.setattr(app_module, "_apply_log_level", calls.append)
    return calls


def test_the_level_round_trips_through_the_preferences_file() -> None:
    """Saved only when detailed; absent reads back as the usual level."""
    detailed = GuiPreferences(log_level="debug")

    assert detailed.to_dict()["gui"]["log_level"] == "debug"
    assert "log_level" not in GuiPreferences().to_dict()["gui"]
    assert GuiPreferences.from_dict(detailed.to_dict()).log_level == "debug"
    assert GuiPreferences.from_dict(GuiPreferences().to_dict()).log_level is None


def test_an_unknown_saved_level_is_rejected() -> None:
    """A hand-edited level is invalid, so the file is quarantined on load."""
    data = GuiPreferences().to_dict()
    data["gui"]["log_level"] = "verbose"

    with pytest.raises(ValueError, match=r"gui\.log_level"):
        GuiPreferences.from_dict(data)


def test_choosing_detailed_saves_and_applies_it_at_once(
    tmp_path: Path, applied: list[str | None]
) -> None:
    """The choice reaches the file and the running logger, and back."""
    path = tmp_path / "preferences.json"
    api = Api(preferences_path=path)

    assert api.get_diagnostic_logging() == {
        "level": "normal",
        "editable": True,
        "governedBy": None,
    }
    assert api.set_diagnostic_logging("detailed") == {"ok": True, "level": "detailed"}
    assert json.loads(path.read_text(encoding="utf-8"))["gui"]["log_level"] == "debug"
    assert api.get_diagnostic_logging()["level"] == "detailed"

    assert api.set_diagnostic_logging("normal")["ok"] is True
    assert "log_level" not in json.loads(path.read_text(encoding="utf-8"))["gui"]
    assert applied == ["debug", None]


def test_an_unknown_choice_changes_nothing(
    tmp_path: Path, applied: list[str | None]
) -> None:
    """A value no option offers is a page bug, reported, not saved."""
    path = tmp_path / "preferences.json"

    result = Api(preferences_path=path).set_diagnostic_logging("verbose")

    assert result["ok"] is False
    assert not path.exists()
    assert applied == []


@pytest.mark.parametrize(
    "variable", ["FIM_LOGGING_CONFIG", "FIM_LOG_LEVEL", "FIM_LOG_OPTIONS"]
)
def test_the_field_is_read_only_while_a_variable_sets_logging(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    applied: list[str | None],
    variable: str,
) -> None:
    """The variable wins; the field says so and refuses changes."""
    monkeypatch.setenv(variable, "x")
    path = tmp_path / "preferences.json"
    api = Api(preferences_path=path)

    assert api.get_diagnostic_logging() == {
        "level": "normal",
        "editable": False,
        "governedBy": variable,
    }
    assert api.set_diagnostic_logging("detailed") == {
        "ok": False,
        "message": f"logging is set by {variable}",
    }
    assert not path.exists()
    assert applied == []


def test_detailed_sends_debug_to_the_file_and_keeps_the_console_quiet() -> None:
    """The file handler records DEBUG; the console stays at warning."""
    app_module._apply_log_level("debug")
    handlers = logging.getLogger("fim").handlers
    file_levels = [
        handler.level
        for handler in handlers
        if isinstance(handler, logging.handlers.RotatingFileHandler)
    ]
    stream_levels = [
        handler.level for handler in handlers if type(handler) is logging.StreamHandler
    ]

    assert file_levels == [logging.DEBUG]
    assert stream_levels in ([], [logging.WARNING])

    app_module._apply_log_level(None)
    restored = [
        handler.level
        for handler in logging.getLogger("fim").handlers
        if isinstance(handler, logging.handlers.RotatingFileHandler)
    ]
    assert restored == [logging.INFO]


def _run_main_until_the_window(
    monkeypatch: pytest.MonkeyPatch, saved: Path, extra: list[str]
) -> list[str | None]:
    """Run `main` on `saved` preferences; return what built `Api` saw."""
    governed: list[str | None] = []

    def recording_api(**options: object) -> Api:
        value = options.get("logging_governed_by")
        governed.append(value if isinstance(value, str) else None)
        return Api(preferences_path=saved.with_name("unused.json"))

    def no_window(**_options: object) -> None:
        raise _WindowNotWantedError

    monkeypatch.setattr(
        app_module, "preferences_file_path", preferences_module.preferences_file_path
    )
    monkeypatch.setattr(app_module, "Api", recording_api)
    monkeypatch.setattr(app_module, "create_window", no_window)
    monkeypatch.setattr(app_module, "_seed_bundled_examples", lambda: None)
    with pytest.raises(_WindowNotWantedError):
        app_module.main(["--preferences-file", str(saved), *extra])
    return governed


def test_a_saved_detailed_choice_applies_at_launch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, applied: list[str | None]
) -> None:
    """With nothing else setting logging, the saved choice applies."""
    saved = tmp_path / "preferences.json"
    save_preferences(saved, GuiPreferences(log_level="debug"))

    governed = _run_main_until_the_window(monkeypatch, saved, [])

    assert applied == ["debug"]
    assert governed == [None]


def test_a_logging_variable_wins_over_the_saved_choice_at_launch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, applied: list[str | None]
) -> None:
    """`FIM_LOG_LEVEL` is a more deliberate choice; Settings steps aside."""
    monkeypatch.setenv("FIM_LOG_LEVEL", "warning")
    saved = tmp_path / "preferences.json"
    save_preferences(saved, GuiPreferences(log_level="debug"))

    governed = _run_main_until_the_window(monkeypatch, saved, [])

    assert applied == []
    assert governed == ["FIM_LOG_LEVEL"]


def test_safe_mode_launches_at_the_usual_level(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, applied: list[str | None]
) -> None:
    """Safe mode's default preferences hold no saved logging choice."""
    saved = tmp_path / "preferences.json"
    save_preferences(saved, GuiPreferences(log_level="debug"))
    safe = tmp_path / "safe"

    def fake_mkdtemp(**_options: object) -> str:
        safe.mkdir()
        return str(safe)

    monkeypatch.setattr(tempfile, "mkdtemp", fake_mkdtemp)
    monkeypatch.setattr(atexit, "register", lambda *_a, **_k: None)

    _run_main_until_the_window(monkeypatch, saved, ["--safe-mode"])

    assert applied == []


@pytest.mark.gui
@pytest.mark.parametrize(
    ("variable", "expected"),
    [
        (None, {"value": "normal", "disabled": False, "hint": ""}),
        (
            "FIM_LOG_LEVEL",
            {
                "value": "normal",
                "disabled": True,
                "hint": "Currently set by FIM_LOG_LEVEL. "
                "Change or unset that to choose here instead.",
            },
        ),
    ],
)
def test_the_settings_field_shows_the_choice_and_whether_it_applies(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    variable: str | None,
    expected: dict[str, object],
) -> None:
    """The page fills the field from the bridge, read-only when governed."""
    if variable is not None:
        monkeypatch.setenv(variable, "warning")
    window = create_window(
        api=Api(preferences_path=tmp_path / "preferences.json"), hidden=True
    )

    state = json.loads(
        drive_and_read(
            window,
            "void 0",
            "document.getElementById('settings-diagnostic-logging')"
            ".dataset.fimWired === 'true' ? JSON.stringify({"
            "value: document.getElementById('settings-diagnostic-logging').value,"
            "disabled: document.getElementById("
            "'settings-diagnostic-logging').disabled,"
            "hint: document.getElementById("
            "'settings-diagnostic-logging-governed-hint').textContent}) : null",
            ready=RUN_VIEW_READY,
        )
    )

    assert state == expected
