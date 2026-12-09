"""Functional test: a configuration file given at launch opens in Configure.

`fim.launcher` passes a file dropped onto the executable (or opened with
it) to `fim.gui.app.main`, which queues it on the `Api`
(`Api.queue_startup_configuration`). The page takes it once its first
screen is ready (`window.fim.openStartupConfiguration`, called from
`initializeRunView`) and opens it in a new document on Configure.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from fim import cli
from fim.gui.app import Api, create_window

from .conftest import RUN_VIEW_READY, drive_and_read

pytestmark = pytest.mark.gui


def test_a_launch_configuration_opens_in_configure(tmp_path: Path) -> None:
    """The window comes up on Configure, holding the file's values."""
    configuration = tmp_path / "lou-config.yaml"
    configuration.write_text(
        cli.STARTER_CONFIG.replace("N: 225", "N: 37"), encoding="utf-8"
    )
    api = Api(preferences_path=tmp_path / "preferences.json")
    api.queue_startup_configuration(configuration)
    window = create_window(api=api, hidden=True)

    state = json.loads(
        drive_and_read(
            window,
            "void 0",
            "JSON.stringify({"
            "configure: !document.getElementById('screen-configure').hidden,"
            "n: document.getElementById('field-N').value})",
            ready=RUN_VIEW_READY,
        )
    )

    assert state == {"configure": True, "n": "37"}
