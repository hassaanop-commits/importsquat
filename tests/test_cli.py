import json
from pathlib import Path

from importsquat.cli import main

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


def test_resolve_text(capsys):
    assert main(["resolve", "yaml", "os", "requests"]) == 0
    out = capsys.readouterr().out
    assert "yaml: pip install PyYAML" in out and "os: standard library" in out
    assert "`pip install yaml`: reserved" in out


def test_resolve_json(capsys):
    main(["resolve", "--format", "json", "jwt"])
    row = json.loads(capsys.readouterr().out)[0]
    assert row["install"] == "PyJWT" and row["severity"] == "error"


def test_check_transcript_exit_code(capsys):
    assert main(["check", str(EXAMPLES / "agent_transcript.jsonl")]) == 1
    out = capsys.readouterr().out
    assert "5 error(s), 1 warning(s), 1 info" in out


def test_check_command_and_fail_on(capsys):
    assert main(["check", "-c", "pip install requests numpy"]) == 0
    assert main(["check", "-c", "pip install jwt"]) == 0
    assert main(["check", "-c", "pip install jwt", "--fail-on", "warning"]) == 1
    assert main(["check", "-c", "pip install jwt", "--allow", "jwt", "--fail-on", "warning"]) == 0


def test_check_project_with_imports(capsys):
    assert main(["check", "--imports", "--format", "json", str(EXAMPLES / "project")]) == 1
    rows = json.loads(capsys.readouterr().out)
    assert {r["name"] for r in rows} == {"sklearn", "jwt"}


def test_scan_requirements(capsys):
    assert main(["scan", "--format", "requirements", str(EXAMPLES / "project")]) == 0
    lines = capsys.readouterr().out.split()
    assert "PyYAML" in lines and "scikit-learn" in lines and "google-cloud-storage" in lines
    assert "helpers" not in lines


def test_stats(capsys):
    assert main(["stats"]) == 0
    assert json.loads(capsys.readouterr().out)["projects_scanned"] == 5000
