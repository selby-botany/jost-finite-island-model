"""Tests for `fim support-bundle`: list, write, and reject bad counts."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from fim import cli, support_bundle
from fim.support_bundle import BundleEntry, BundlePlan


@pytest.fixture
def planned(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, object]]:
    """Replace `plan()` with a fixed two-file bundle; record its arguments.

    Returns:
        One dictionary of keyword arguments per `plan()` call.
    """
    calls: list[dict[str, object]] = []

    def fake_plan(*, run_count: int, self_test: bool) -> BundlePlan:
        calls.append({"run_count": run_count, "self_test": self_test})
        return BundlePlan(
            (
                BundleEntry("diagnostics.txt", 6, text="report"),
                BundleEntry("logs/fim.log", 3, text="log"),
            ),
            ("/somewhere/huge.log (9 bytes, over the limit)",),
        )

    monkeypatch.setattr(support_bundle, "plan", fake_plan)
    return calls


def test_list_prints_the_contents_and_writes_nothing(
    planned: list[dict[str, object]],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """`--list` is a dry run a person can read before sending anything."""

    def refuse(*_args: object) -> Path:
        raise AssertionError("--list must not write a bundle")

    monkeypatch.setattr(support_bundle, "create", refuse)

    status = cli.main(["support-bundle", "--list", "--runs", "2", "--no-self-test"])

    assert status == 0
    assert planned == [{"run_count": 2, "self_test": False}]
    out = capsys.readouterr().out
    assert "diagnostics.txt  (6 bytes)" in out
    assert "logs/fim.log  (3 bytes)" in out
    assert "skipped: /somewhere/huge.log" in out


def test_output_writes_the_zip_there_and_says_where(
    planned: list[dict[str, object]],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The saved path is printed, so the botanist knows what to attach."""
    status = cli.main(["support-bundle", "--output", str(tmp_path)])

    assert status == 0
    assert planned == [
        {"run_count": support_bundle.DEFAULT_RUN_COUNT, "self_test": True}
    ]
    [saved] = tmp_path.glob("fim-support-*.zip")
    with zipfile.ZipFile(saved) as archive:
        assert archive.namelist() == ["README.txt", "diagnostics.txt", "logs/fim.log"]
    assert f"Saved the support bundle to {saved}" in capsys.readouterr().out


def test_a_negative_run_count_is_rejected(
    planned: list[dict[str, object]], capsys: pytest.CaptureFixture[str]
) -> None:
    """A count below zero is a typing mistake, not an empty bundle."""
    status = cli.main(["support-bundle", "--runs", "-1"])

    assert status == 2
    assert planned == []
    assert "--runs must be 0 or more" in capsys.readouterr().err
