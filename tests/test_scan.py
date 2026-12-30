import json

from importsquat.scan import (
    install_names_in_command,
    installs_in_text,
    imports_in_source,
    local_modules,
    notebook_code,
    pyproject_file,
    requirement_name,
    requirements_file,
    scan_imports,
)


def test_imports_in_source():
    code = "import os, cv2\nfrom google.cloud import storage, bigquery\nfrom . import x\nfrom a import *\n"
    mods = [s.module for s in imports_in_source(code)]
    assert mods == ["os", "cv2", "google.cloud", "google.cloud.storage", "google.cloud.bigquery", "a"]
    assert imports_in_source("def (:") == []


def test_notebook_magics_are_blanked():
    nb = {"cells": [{"cell_type": "code", "source": ["!pip install cv2\n", "%matplotlib inline\n", "import cv2\n"]},
                    {"cell_type": "markdown", "source": "import nope"}]}
    cells = notebook_code(json.dumps(nb))
    assert len(cells) == 1 and [s.module for s in imports_in_source(cells[0][0])] == ["cv2"]


def test_requirement_name():
    assert requirement_name("PyJWT[crypto]>=2; python_version>'3.8'") == "PyJWT"
    assert requirement_name("'python-dotenv>=1.0'") == "python-dotenv"
    for not_a_name in ("./pkg", "-e .", "https://x/y.whl", "dist/a-1.0-py3-none-any.whl", ""):
        assert requirement_name(not_a_name) is None


def test_install_command_parsing():
    assert install_names_in_command("pip install -U -q cv2 'yaml>=6' -r req.txt --index-url https://x jwt") == [
        "cv2", "yaml", "jwt"]
    assert install_names_in_command("python3 -m pip install --user sklearn && python app.py") == ["sklearn"]
    assert install_names_in_command("uv pip install bs4; uv add attr") == ["bs4", "attr"]
    assert install_names_in_command("poetry add playhouse --group dev") == ["playhouse"]
    assert install_names_in_command("pip install -e . -c constraints.txt") == []
    assert install_names_in_command("echo hello") == []


def test_installs_in_jsonl_tool_calls():
    line = json.dumps({"tool_calls": [{"function": {"arguments": json.dumps({"command": "pip install -q jwt"})}}]})
    sites = installs_in_text("plain text\n" + line + "\nRUN pip install --no-cache-dir dotenv\n", "t.jsonl")
    assert [(s.name, s.line) for s in sites] == [("jwt", 2), ("dotenv", 3)]


def test_requirements_and_pyproject():
    req = requirements_file("# c\n-r base.txt\njwt==1.3  # pinned\n\nPyYAML\n", "requirements.txt")
    assert [(s.name, s.line) for s in req] == [("jwt", 3), ("PyYAML", 5)]
    toml = '[project]\nname="x"\ndependencies = ["cv2>=1", "requests"]\n[project.optional-dependencies]\nimg = ["PIL"]\n'
    assert [s.name for s in pyproject_file(toml, "pyproject.toml")] == ["cv2", "requests", "PIL"]


def test_local_modules_and_scan(tmp_path):
    (tmp_path / "helpers.py").write_text("X = 1\n")
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "app.py").write_text("import helpers, pkg.sub, yaml\n")
    (tmp_path / ".venv").mkdir()
    (tmp_path / ".venv" / "junk.py").write_text("import nothing_here\n")
    assert {"helpers", "pkg", "app"} <= local_modules(tmp_path)
    assert {s.module for s in scan_imports(tmp_path)} == {"helpers", "pkg.sub", "yaml"}
