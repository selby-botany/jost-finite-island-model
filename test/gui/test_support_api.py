"""Bridge tests for the Help menu's problem-report tools.

`Api.get_diagnostics`, `plan_support_bundle`, `create_support_bundle`,
`reveal_support_bundle`, `open_log_folder`, `get_version_info`, and the
About dialog's `locations`, exercised as plain Python calls. The checks,
the bundle plan, and every location are replaced or redirected, so each
test is a pure function of its commit; `test_support_menu.py` drives the
same methods through a real window.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from webview.menu import MenuAction

from fim import crash_reports, diagnostics, paths, support_bundle
from fim.diagnostics import Check, Status
from fim.gui import app as app_module
from fim.gui.app import Api
from fim.support_bundle import BundleEntry, BundlePlan

_PLAN = BundlePlan(
    (BundleEntry("diagnostics.txt", 6, text="report"),),
    ("/big.log (3000000 bytes, over the 2097152-byte limit)",),
)


def _menu_dispatches() -> dict[str, list[str]]:
    """Return each Help menu item's dispatched script, by title."""

    class _Window:
        def __init__(self) -> None:
            self.scripts: list[str] = []

        def evaluate_js(self, script: str) -> None:
            self.scripts.append(script)

        def destroy(self) -> None:
            return None

    window = _Window()
    help_menu = app_module._build_menu(window)[2]  # type: ignore[arg-type]
    dispatched: dict[str, list[str]] = {}
    for item in help_menu.items:
        if not isinstance(item, MenuAction):
            continue
        window.scripts.clear()
        item.function()
        dispatched[item.title] = list(window.scripts)
    return dispatched


@pytest.mark.parametrize(
    ("title", "call"),
    [
        ("Diagnostics…", "fim.menu.diagnostics()"),
        ("Create support bundle…", "fim.menu.supportBundle()"),
        ("Open log folder", "fim.menu.openLogFolder()"),
        ("Copy version info", "fim.menu.copyVersionInfo()"),
    ],
)
def test_each_problem_report_item_dispatches_to_its_page_method(
    title: str, call: str
) -> None:
    """Every new Help item calls exactly one `fim.menu.*` method."""
    [script] = _menu_dispatches()[title]

    assert call in script


def test_about_names_the_results_log_and_preferences_locations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A botanist can find every file a problem report needs from About."""
    monkeypatch.setattr(paths, "results_directory", lambda: tmp_path / "results")
    monkeypatch.setattr(crash_reports, "report_directory", lambda: tmp_path / "logs")
    preferences = tmp_path / "preferences.json"

    info = Api(preferences_path=preferences).get_about_info()

    assert info["locations"] == {
        "results": str(tmp_path / "results"),
        "logs": str(tmp_path / "logs"),
        "preferences": str(preferences),
    }


@pytest.mark.parametrize(
    ("status", "problem"), [("ok", False), ("warning", False), ("problem", True)]
)
def test_diagnostics_returns_and_saves_the_doctor_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, status: Status, problem: bool
) -> None:
    """The dialog gets the same report `fim doctor` prints, and its path."""
    monkeypatch.setattr(
        diagnostics, "collect", lambda **_options: [Check("storage", status, "m")]
    )
    target = tmp_path / "logs" / "doctor-1.txt"
    monkeypatch.setattr(diagnostics, "default_report_path", lambda: target)

    result = Api().get_diagnostics()

    assert result["report"].startswith("fim diagnostic report\n")
    assert result["saved"] == str(target)
    assert result["problem"] is problem
    assert target.read_text(encoding="utf-8") == result["report"]


def test_diagnostics_still_shows_a_report_it_cannot_save(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A read-only log folder costs the saved copy, not the report."""
    monkeypatch.setattr(
        diagnostics, "collect", lambda **_options: [Check("storage", "ok", "m")]
    )
    monkeypatch.setattr(diagnostics, "default_report_path", lambda: tmp_path / "x")

    def refuse(_text: str, _path: Path) -> Path:
        raise PermissionError("read-only")

    monkeypatch.setattr(diagnostics, "write_report", refuse)

    result = Api().get_diagnostics()

    assert result["saved"] is None
    assert result["report"].startswith("fim diagnostic report\n")


def test_save_writes_the_plan_the_dialog_listed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Planning runs once; Save writes exactly what was shown."""
    plans: list[int] = []

    def fake_plan(**_options: object) -> BundlePlan:
        plans.append(1)
        return _PLAN

    monkeypatch.setattr(support_bundle, "plan", fake_plan)
    monkeypatch.setattr(support_bundle, "default_destination", lambda: tmp_path)
    api = Api()

    listed = api.plan_support_bundle()
    saved = api.create_support_bundle()

    assert listed == {
        "files": [{"name": "diagnostics.txt", "size": 6}],
        "skipped": list(_PLAN.skipped),
        "destination": str(tmp_path),
    }
    assert saved["ok"] is True
    assert Path(saved["path"]).parent == tmp_path
    assert Path(saved["path"]).is_file()
    assert plans == [1]


def test_save_without_a_listed_plan_plans_afresh(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A second Save after the first does not reuse a stale plan."""
    plans: list[int] = []

    def fake_plan(**_options: object) -> BundlePlan:
        plans.append(1)
        return _PLAN

    monkeypatch.setattr(support_bundle, "plan", fake_plan)
    monkeypatch.setattr(support_bundle, "default_destination", lambda: tmp_path)
    api = Api()

    api.plan_support_bundle()
    api.create_support_bundle()
    api.create_support_bundle()

    assert plans == [1, 1]


def test_save_reports_a_folder_it_cannot_write(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A full or read-only Desktop is a message, not an exception."""
    monkeypatch.setattr(support_bundle, "plan", lambda **_options: _PLAN)

    def refuse(_bundle: BundlePlan, _destination: Path | None = None) -> Path:
        raise PermissionError("Desktop is read-only")

    monkeypatch.setattr(support_bundle, "create", refuse)

    result = Api().create_support_bundle()

    assert result == {"ok": False, "message": "Desktop is read-only"}


def test_show_in_folder_reveals_the_bundle_folder(tmp_path: Path) -> None:
    """The file browser opens where the zip was saved."""
    opened: list[Path] = []

    Api(open_folder=opened.append).reveal_support_bundle(
        str(tmp_path / "fim-support-1-2.zip")
    )

    assert opened == [tmp_path]


def test_open_log_folder_creates_and_reveals_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The folder opens even before anything was logged to a file."""
    logs = tmp_path / "fim" / "logs"
    monkeypatch.setattr(crash_reports, "report_directory", lambda: logs)
    opened: list[Path] = []

    Api(open_folder=opened.append).open_log_folder()

    assert opened == [logs]
    assert logs.is_dir()


@pytest.mark.parametrize(
    ("commit", "expected"),
    [(None, "fim 9.9.9 (source)"), ("g1234abc", "fim 9.9.9 (source), commit g1234abc")],
)
def test_version_info_is_one_line_with_the_commit_when_known(
    monkeypatch: pytest.MonkeyPatch, commit: str | None, expected: str
) -> None:
    """The line names the build, and the commit for a source checkout."""
    monkeypatch.setattr(crash_reports, "identity_line", lambda: "fim 9.9.9 (source)")
    monkeypatch.setattr(app_module, "fim_dev_commit", lambda: commit)

    assert Api().get_version_info() == expected
