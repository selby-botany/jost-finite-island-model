"""Tests for `fim doctor`: print, save, and signal problems by exit status."""

from __future__ import annotations

from pathlib import Path

import pytest

from fim import cli, diagnostics
from fim.diagnostics import Check


@pytest.mark.parametrize(
    ("checks", "expected_status"),
    [
        ([Check("storage", "ok", "every location is writable")], 0),
        ([Check("OneDrive", "warning", "results are inside OneDrive")], 0),
        ([Check("web view", "problem", "WebKitGTK 4.1 was not found")], 1),
    ],
)
def test_doctor_prints_saves_and_exits_one_only_on_a_problem(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    checks: list[Check],
    expected_status: int,
) -> None:
    """A warning is advice; only a problem makes the command fail."""
    requested: list[bool] = []

    def fake_collect(*, self_test: bool = True) -> list[Check]:
        requested.append(self_test)
        return checks

    monkeypatch.setattr(diagnostics, "collect", fake_collect)
    report = tmp_path / "reports" / "doctor.txt"

    status = cli.main(["doctor", "--no-self-test", "--output", str(report)])

    assert status == expected_status
    assert requested == [False]
    out = capsys.readouterr().out
    assert out.startswith("fim diagnostic report\n")
    assert f"Saved this report to {report}" in out
    assert report.read_text(encoding="utf-8").startswith("fim diagnostic report\n")
