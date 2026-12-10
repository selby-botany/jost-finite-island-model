"""Headless functional tests for the Help menu's problem-report dialogs.

Real DOM-driven proof that `webui/screens/support.js` fills the
Diagnostics and Create support bundle dialogs from the bridge, and that
About shows the file locations. `test_support_api.py` proves the bridge
methods as plain Python calls; this proves the page calls them. The
checks and the bundle plan are replaced, so no test simulation runs and
nothing outside `tmp_path` is written.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from fim import diagnostics, support_bundle
from fim.diagnostics import Check
from fim.gui.app import Api, create_window
from fim.support_bundle import BundleEntry, BundlePlan

from .conftest import RUN_VIEW_READY, drive_and_read

pytestmark = pytest.mark.gui


def test_diagnostics_shows_the_report_and_where_it_was_saved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Help > Diagnostics… opens the dialog and fills it from the bridge."""
    monkeypatch.setattr(
        diagnostics,
        "collect",
        lambda **_options: [Check("web view", "problem", "WebView2 is missing")],
    )
    target = tmp_path / "doctor-1.txt"
    monkeypatch.setattr(diagnostics, "default_report_path", lambda: target)
    window = create_window(
        api=Api(preferences_path=tmp_path / "preferences.json"), hidden=True
    )

    state = json.loads(
        drive_and_read(
            window,
            "setTimeout(() => { window.fim.menu.diagnostics(); }, 0);",
            "window.__fimDiagnosticsReady === true ? JSON.stringify({"
            "open: document.getElementById('modal-diagnostics').open,"
            "text: document.getElementById('diagnostics-text').value,"
            "status: document.getElementById('diagnostics-status').textContent,"
            "copyDisabled: document.getElementById("
            "'diagnostics-copy-button').disabled}) : null",
            ready=RUN_VIEW_READY,
        )
    )

    assert state["open"] is True
    assert "[problem]  web view: WebView2 is missing" in state["text"]
    assert "found a problem" in state["status"]
    assert str(target) in state["status"]
    assert state["copyDisabled"] is False


def test_support_bundle_lists_then_saves_then_offers_the_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The botanist sees the files, presses Save, and is told where it went."""
    bundle = BundlePlan(
        (BundleEntry("logs/fim.log", 2048, text="log"),),
        ("/big.log (3000000 bytes, over the limit)",),
    )
    monkeypatch.setattr(support_bundle, "plan", lambda **_options: bundle)
    monkeypatch.setattr(support_bundle, "default_destination", lambda: tmp_path)
    window = create_window(
        api=Api(preferences_path=tmp_path / "preferences.json"), hidden=True
    )

    state = json.loads(
        drive_and_read(
            window,
            "setTimeout(async () => {"
            " await window.fim.menu.supportBundle();"
            " document.getElementById('support-bundle-save-button').click();"
            "}, 0);",
            "window.__fimSupportBundleSaved === true ? JSON.stringify({"
            "files: document.getElementById('support-bundle-files').value,"
            "status: document.getElementById('support-bundle-status').textContent,"
            "saveHidden: document.getElementById("
            "'support-bundle-save-button').hidden,"
            "revealHidden: document.getElementById("
            "'support-bundle-reveal-button').hidden}) : null",
            ready=RUN_VIEW_READY,
        )
    )

    [saved] = tmp_path.glob("fim-support-*.zip")
    assert "logs/fim.log  (2.0 KB)" in state["files"]
    assert "Left out:" in state["files"]
    assert f"Saved to {saved}." in state["status"]
    assert state["saveHidden"] is True
    assert state["revealHidden"] is False


def test_about_shows_where_results_logs_and_preferences_live(tmp_path: Path) -> None:
    """The About dialog lists the three locations a problem report needs."""
    preferences = tmp_path / "preferences.json"
    window = create_window(api=Api(preferences_path=preferences), hidden=True)

    state = json.loads(
        drive_and_read(
            window,
            "setTimeout(() => { window.fim.menu.about(); }, 0);",
            "document.getElementById('modal-about').open ? JSON.stringify({"
            "results: document.getElementById('about-location-results').textContent,"
            "logs: document.getElementById('about-location-logs').textContent,"
            "preferences: document.getElementById("
            "'about-location-preferences').textContent}) : null",
            ready=RUN_VIEW_READY,
        )
    )

    assert state["preferences"] == str(preferences)
    assert state["results"]
    assert state["logs"]
