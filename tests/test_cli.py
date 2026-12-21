"""CLI contract tests: ``--json`` on stdout, exit codes, human output intact."""

from __future__ import annotations

import json

import pytest

from shipwright.__main__ import main

APP = "6500000001"


def _run(monkeypatch, capsys, argv, *, allow_write: bool):
    monkeypatch.setenv("SHIPWRIGHT_DRY_RUN", "1")
    monkeypatch.setenv("SHIPWRIGHT_ALLOW_WRITE", "1" if allow_write else "0")
    code = main(argv)
    return code, capsys.readouterr()


def test_json_output_parses_straight_from_stdout(monkeypatch, capsys):
    code, captured = _run(monkeypatch, capsys, ["plan", "--json", "--app", APP], allow_write=True)

    body = json.loads(captured.out)
    assert code == 0
    assert body["ok"] is True
    assert body["plan"]["app_id"] == APP
    assert "Release plan" in body["summary"]
    # Logs belong on stderr; stdout is exactly one JSON document.
    assert "plan.created" in captured.err
    assert "plan.created" not in captured.out


def test_apply_json_parses_straight_from_stdout(monkeypatch, capsys):
    code, captured = _run(
        monkeypatch,
        capsys,
        ["apply", "--json", "--app", APP, "--notes", "Faster scoring.", "--confirm"],
        allow_write=True,
    )

    body = json.loads(captured.out)
    assert code == 0
    assert body["ok"] is True
    assert body["changed"] == ["attach_build", "update_release_notes"]


def test_blocked_plan_exits_2_with_a_complete_json_body(monkeypatch, capsys):
    code, captured = _run(monkeypatch, capsys, ["plan", "--json", "--app", APP], allow_write=False)

    body = json.loads(captured.out)
    assert code == 2
    assert body["ok"] is False
    assert body["code"] == "policy_denied"
    assert body["message"]
    assert body["hint"]
    assert body["details"] == {"action": "apply_release"}
    # The body is complete: the plan that was blocked is still there.
    assert body["plan"]["app_id"] == APP
    assert "Release plan" in body["summary"]


def test_apply_without_confirmation_exits_2(monkeypatch, capsys):
    code, captured = _run(monkeypatch, capsys, ["apply", "--json", "--app", APP], allow_write=True)

    body = json.loads(captured.out)
    assert code == 2
    assert body["ok"] is False
    assert body["code"] == "confirmation_required"


def test_other_failures_exit_1(monkeypatch, capsys):
    code, captured = _run(
        monkeypatch,
        capsys,
        ["plan", "--json", "--app", "app-does-not-exist"],
        allow_write=True,
    )

    body = json.loads(captured.out)
    assert code == 1
    assert body["ok"] is False
    assert body["code"] == "not_found"


def test_human_output_is_not_json_without_the_flag(monkeypatch, capsys):
    code, captured = _run(monkeypatch, capsys, ["plan", "--app", APP], allow_write=True)

    assert code == 0
    assert "Release plan" in captured.out
    with pytest.raises(json.JSONDecodeError):
        json.loads(captured.out)


def test_demo_output_is_unchanged(monkeypatch, capsys):
    monkeypatch.setenv("SHIPWRIGHT_DRY_RUN", "1")
    code = main(["demo"])
    captured = capsys.readouterr()

    assert code == 0
    assert "Apps found:" in captured.out
    assert "--- The user says yes ---" in captured.out
