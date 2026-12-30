"""Find imports in source code and package names in install commands."""
from __future__ import annotations

import ast
import json
import re
import shlex
from dataclasses import dataclass
from pathlib import Path

try:  # Python 3.11+
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - 3.10
    tomllib = None

_SKIP_DIRS = {".git", ".hg", ".venv", "venv", "env", "node_modules", "__pycache__", "build", "dist",
              ".tox", ".nox", "site-packages", ".mypy_cache", ".pytest_cache"}


@dataclass(frozen=True)
class ImportSite:
    module: str   # dotted name as written, e.g. google.cloud.storage
    path: str
    line: int


@dataclass(frozen=True)
class InstallSite:
    name: str     # requirement name as written
    path: str
    line: int
    source: str   # pip | uv | poetry | requirements | pyproject


def imports_in_source(code: str, path: str = "<string>") -> list[ImportSite]:
    """Absolute imports in Python source. Unparseable code yields nothing."""
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError):
        return []
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out += [ImportSite(a.name, path, node.lineno) for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            out.append(ImportSite(node.module, path, node.lineno))
            # `from google.cloud import storage` may name a sub-package
            out += [ImportSite(f"{node.module}.{a.name}", path, node.lineno)
                    for a in node.names if a.name != "*"]
    return out


def notebook_code(text: str) -> list[tuple[str, int]]:
    """Code cells of an .ipynb with IPython magics and shell lines blanked."""
    try:
        nb = json.loads(text)
    except json.JSONDecodeError:
        return []
    cells = []
    for i, cell in enumerate(nb.get("cells", []), 1):
        if cell.get("cell_type") != "code":
            continue
        src = cell.get("source", "")
        src = "".join(src) if isinstance(src, list) else src
        lines = ["" if ln.lstrip().startswith(("%", "!")) else ln for ln in src.splitlines()]
        cells.append(("\n".join(lines), i))
    return cells


def iter_files(root: Path, suffixes: tuple[str, ...]):
    if root.is_file():
        yield root
        return
    for p in sorted(root.rglob("*")):
        if p.is_file() and p.suffix in suffixes and not (_SKIP_DIRS & set(p.parts)):
            yield p


def local_modules(root: Path) -> set[str]:
    """Top-level names that the scanned tree defines itself."""
    base = root if root.is_dir() else root.parent
    names = set()
    for p in iter_files(base, (".py",)):
        rel = p.relative_to(base).parts
        names.add(rel[0][:-3] if rel[0].endswith(".py") else rel[0])
        for i, part in enumerate(rel[:-1]):  # src/<pkg>/ and similar layouts
            names.add(part)
        names.add(p.stem)
    return names


def scan_imports(root: Path) -> list[ImportSite]:
    sites: list[ImportSite] = []
    for p in iter_files(root, (".py", ".ipynb")):
        text = p.read_text(encoding="utf-8", errors="replace")
        if p.suffix == ".ipynb":
            for code, cell in notebook_code(text):
                sites += [ImportSite(s.module, f"{p}#cell{cell}", s.line) for s in imports_in_source(code)]
        else:
            sites += imports_in_source(text, str(p))
    return sites


# --- install commands -------------------------------------------------------

_CMD = re.compile(
    r"(?:(?:python3?|py)(?:\s+-\S+)*\s+-m\s+pip|\bpip3?|\buv\s+pip|\bpipx)\s+install\b|\buv\s+add\b|\bpoetry\s+add\b"
)
_TAKES_VALUE = {"-r", "--requirement", "-c", "--constraint", "-e", "--editable", "-i", "--index-url",
                "--extra-index-url", "-f", "--find-links", "-t", "--target", "--prefix", "--root",
                "--python", "-p", "--group", "--platform", "--python-version", "--implementation",
                "--abi", "--trusted-host", "--cache-dir", "--src", "--upgrade-strategy", "--only-binary",
                "--no-binary", "--progress-bar", "--log", "--timeout", "--retries", "--proxy",
                "--config-settings", "-C", "--extra", "--optional", "--source", "--index"}
_REQ = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)(\[[^\]]*\])?\s*(?:[<>=!~;@ ].*)?$")


def _until_shell_break(text: str) -> str:
    """``text`` up to the first unquoted command separator, redirect or comment."""
    quote = None
    for i, ch in enumerate(text):
        if quote:
            if ch == quote:
                quote = None
            continue
        if ch in "'\"":
            quote = ch
        elif ch in ";|&)`<>\n" or (ch == "$" and text[i + 1:i + 2] == "(") or (
                ch == "#" and (i == 0 or text[i - 1].isspace())):
            return text[:i]
    return text


def requirement_name(spec: str) -> str | None:
    """Project name of a PEP 508 requirement string, or None for paths/URLs/options."""
    spec = spec.strip().strip("'\"")
    if not spec or spec.startswith(("-", ".", "/", "~")) or "://" in spec or spec.endswith((".whl", ".tar.gz", ".zip")):
        return None
    m = _REQ.match(spec)
    return m.group(1) if m else None


def install_names_in_command(cmdline: str) -> list[str]:
    """Package names in the first install command found on a command line."""
    names = []
    for m in _CMD.finditer(cmdline):
        rest = _until_shell_break(cmdline[m.end():])
        try:
            tokens = shlex.split(rest)
        except ValueError:
            tokens = rest.split()
        skip = False
        for tok in tokens:
            if skip:
                skip = False
                continue
            if tok.startswith("-"):
                if tok in _TAKES_VALUE:
                    skip = True
                continue
            name = requirement_name(tok)
            if name:
                names.append(name)
    return names


def _strings_in_json(obj, depth: int = 0):
    if isinstance(obj, str):
        # tool-call arguments are often JSON encoded inside a JSON string
        if depth < 3 and obj.lstrip().startswith(("{", "[")):
            try:
                yield from _strings_in_json(json.loads(obj), depth + 1)
                return
            except json.JSONDecodeError:
                pass
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _strings_in_json(v, depth)
    elif isinstance(obj, list):
        for v in obj:
            yield from _strings_in_json(v, depth)


def installs_in_text(text: str, path: str) -> list[InstallSite]:
    """Install commands in shell scripts, Markdown, Dockerfiles, logs, JSON(L) transcripts."""
    out = []
    for lineno, line in enumerate(text.splitlines(), 1):
        candidates = [line]
        stripped = line.strip()
        if stripped.startswith(("{", "[")):
            try:
                candidates = list(_strings_in_json(json.loads(stripped)))
            except json.JSONDecodeError:
                pass
        for cand in candidates:
            for sub in cand.splitlines() or [cand]:
                for m in _CMD.finditer(sub):
                    tool = "uv" if "uv" in m.group(0) else "poetry" if "poetry" in m.group(0) else "pip"
                    for name in install_names_in_command(sub[m.start():]):
                        out.append(InstallSite(name, path, lineno, tool))
                    break
    return out


def requirements_file(text: str, path: str) -> list[InstallSite]:
    out = []
    for lineno, line in enumerate(text.splitlines(), 1):
        line = line.split(" #")[0].strip()
        if not line or line.startswith("#") or line.startswith("-"):
            continue
        name = requirement_name(line)
        if name:
            out.append(InstallSite(name, path, lineno, "requirements"))
    return out


def pyproject_file(text: str, path: str) -> list[InstallSite]:
    """[project] dependencies, optional-dependencies and [dependency-groups]."""
    if tomllib is None:  # pragma: no cover - Python 3.10
        specs = _toml_dependency_strings(text)
    else:
        data = tomllib.loads(text)
        specs = list(data.get("project", {}).get("dependencies", []))
        for group in data.get("project", {}).get("optional-dependencies", {}).values():
            specs += group
        for group in data.get("dependency-groups", {}).values():
            specs += [g for g in group if isinstance(g, str)]
    lines = text.splitlines()
    out = []
    for spec in specs:
        name = requirement_name(spec)
        if not name:
            continue
        lineno = next((i for i, ln in enumerate(lines, 1) if f'"{spec}"' in ln or f"'{spec}'" in ln), 0)
        out.append(InstallSite(name, path, lineno, "pyproject"))
    return out


def _toml_dependency_strings(text: str) -> list[str]:
    """Fallback for Python 3.10: quoted strings in dependency arrays."""
    specs, table = [], ""
    for m in re.finditer(r"^\s*\[([^\]]+)\]\s*$|^\s*([A-Za-z0-9_.-]+)\s*=\s*\[(.*?)\]", text, re.M | re.S):
        if m.group(1):
            table = m.group(1).strip()
            continue
        key = m.group(2)
        wanted = (table == "project" and key == "dependencies") or table in (
            "project.optional-dependencies", "dependency-groups")
        if wanted:
            body = re.sub(r"\{[^}]*\}", "", m.group(3))
            specs += re.findall(r"[\"']([^\"']+)[\"']", body)
    return specs


def scan_installs(path: Path) -> list[InstallSite]:
    sites: list[InstallSite] = []
    files = [path] if path.is_file() else list(iter_files(path, (
        ".txt", ".in", ".toml", ".md", ".rst", ".sh", ".ps1", ".yml", ".yaml", ".jsonl", ".json", ".ipynb", ".log", ".cfg")))
    if path.is_dir():
        files += [p for p in path.rglob("Dockerfile*") if p.is_file() and not (_SKIP_DIRS & set(p.parts))]
    for p in files:
        text = p.read_text(encoding="utf-8", errors="replace")
        name = p.name.lower()
        if name == "pyproject.toml":
            sites += pyproject_file(text, str(p))
        elif name.endswith((".txt", ".in")) and "requirement" in name or name in ("constraints.txt",):
            sites += requirements_file(text, str(p))
        elif p.suffix == ".toml":
            continue
        else:
            sites += installs_in_text(text, str(p))
    return sites
