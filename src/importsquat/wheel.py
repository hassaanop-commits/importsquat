"""Read a wheel's file list without downloading it and derive its import roots."""
from __future__ import annotations

import re
import struct
from dataclasses import dataclass, field

_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
#: Top-level names that many unrelated wheels ship by accident.
INCIDENTAL = frozenset(
    {"tests", "test", "testing", "docs", "doc", "examples", "example",
     "benchmarks", "benchmark", "scripts", "bin", "src", "build", "tools",
     "utils", "util", "common", "lib", "core", "data"}
)


def normalize(name: str) -> str:
    """PEP 503 project-name normalization."""
    return re.sub(r"[-_.]+", "-", name).lower()


def central_directory_names(tail: bytes, tail_start: int, fetch=None) -> list[str] | None:
    """Parse member names from the end of a ZIP archive.

    ``tail`` holds the archive bytes from offset ``tail_start`` to the end. If the
    central directory starts before ``tail_start``, ``fetch(start, end)`` is called
    to read it (inclusive byte range). Returns None if no end record is found.
    """
    i = tail.rfind(b"PK\x05\x06")
    if i < 0 or len(tail) - i < 22:
        return None
    _sig, _d, _ds, _n1, _n, size, offset, _cl = struct.unpack("<IHHHHIIH", tail[i:i + 22])
    if offset >= tail_start:
        cd = tail[offset - tail_start: offset - tail_start + size]
    elif fetch is not None:
        cd = fetch(offset, offset + size - 1)
    else:
        return None
    names, p = [], 0
    while p + 46 <= len(cd) and cd[p:p + 4] == b"PK\x01\x02":
        fl, el, cl = struct.unpack("<HHH", cd[p + 28:p + 34])
        names.append(cd[p + 46:p + 46 + fl].decode("utf-8", "replace"))
        p += 46 + fl + el + cl
    return names


@dataclass
class Roots:
    """Import roots of one distribution."""

    modules: set[str] = field(default_factory=set)      # importable top-level names
    namespaces: set[str] = field(default_factory=set)   # top-level dirs without __init__.py
    dotted: set[str] = field(default_factory=set)       # first regular package under a namespace


def _installed_parts(path: str) -> list[str] | None:
    parts = path.split("/")
    if parts[0].endswith(".dist-info"):
        return None
    if parts[0].endswith(".data"):
        if len(parts) > 2 and parts[1] in ("purelib", "platlib"):
            return parts[2:]
        return None
    return parts


def import_roots(files: list[str], max_depth: int = 4) -> Roots:
    """Derive the names a wheel makes importable from its member list.

    A top-level ``.py``/``.so``/``.pyd`` file or a directory containing
    ``__init__.py`` is a module. A top-level directory without ``__init__.py`` is
    a namespace (PEP 420); its first regular sub-packages are recorded dotted,
    e.g. ``google.cloud.storage``.
    """
    paths = [p for p in (_installed_parts(f) for f in files) if p]
    dirs_with_init = {tuple(p[:-1]) for p in paths if p[-1] in ("__init__.py", "__init__.pyi")}
    roots = Roots()
    for p in paths:
        if len(p) == 1:
            name = p[0]
            if name.endswith(".py"):
                name = name[:-3]
            elif name.endswith((".so", ".pyd")):
                name = name.split(".")[0]
            else:
                continue
            if _IDENT.match(name):
                roots.modules.add(name)
            continue
        top = p[0]
        if not _IDENT.match(top):
            continue
        if (top,) in dirs_with_init:
            roots.modules.add(top)
            continue
        roots.namespaces.add(top)
        for depth in range(2, min(len(p), max_depth + 1)):
            prefix = tuple(p[:depth])
            if not all(_IDENT.match(x) and not x.startswith("_") for x in prefix):
                break
            if prefix in dirs_with_init:
                roots.dotted.add(".".join(prefix))
                break
    roots.namespaces -= roots.modules
    return roots


def public_modules(project: str, modules: set[str]) -> set[str]:
    """Top-level names worth indexing for a distribution.

    Drops private names (``_pytest``) and generic names that wheels ship by
    accident (``tests``, ``utils``), unless such a name is the project's own name.
    """
    target = normalize(project)
    return {
        m for m in modules
        if not m.startswith("_") and (m.lower() not in INCIDENTAL or normalize(m) == target)
    }
