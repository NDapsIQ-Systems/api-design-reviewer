import json
from pathlib import Path

from api_reviewer.cli import main

DATA = Path(__file__).parents[1] / "data"


def test_markdown_and_pass(capsys):
    assert main([str(DATA / "good-api.json")]) == 0
    assert "Score 100/100" in capsys.readouterr().out


def test_fail_under_makes_it_a_ci_gate():
    assert main([str(DATA / "orders-api.json"), "--fail-under", "80"]) == 1
    assert main([str(DATA / "good-api.json"), "--fail-under", "80"]) == 0


def test_json_output(capsys):
    main([str(DATA / "orders-api.json"), "--format", "json"])
    data = json.loads(capsys.readouterr().out)
    assert data["score"] < 50
    assert {"check", "severity", "where", "message"} <= set(data["findings"][0])


def test_github_annotations(capsys):
    main([str(DATA / "orders-api.json"), "--format", "github"])
    out = capsys.readouterr().out
    assert "::error file=" in out
    assert "::notice file=" in out
    assert "API review score:" in out


def test_yaml_is_read(capsys):
    assert main([str(DATA / "refs-api.yaml")]) == 0
    assert "# API review" in capsys.readouterr().out


def test_unreadable_files_exit_2(tmp_path, capsys):
    assert main([str(tmp_path / "missing.json")]) == 2
    bad = tmp_path / "bad.yaml"
    bad.write_text("a: [unclosed", encoding="utf-8")
    assert main([str(bad)]) == 2
    broken = tmp_path / "bad.json"
    broken.write_text("{nope", encoding="utf-8")
    assert main([str(broken)]) == 2
    assert "error:" in capsys.readouterr().err
