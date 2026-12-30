"""Turn install sites and imports into findings."""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import asdict, dataclass

from .index import STDLIB, Index
from .scan import ImportSite, InstallSite
from .wheel import normalize

PLACEHOLDER = re.compile(
    r"deprecat|placeholder|dummy|do not use|don't use|security hold|squat|hallucinat|"
    r"please (?:run|install|use)|use \S+ instead|renamed|reserved|proof of concept|\bpoc\b",
    re.I,
)
POPULAR_RANK = 5000
NEW_DAYS = 90


@dataclass
class Finding:
    severity: str          # error | warning | info
    code: str              # e.g. IS101
    name: str              # name as written
    path: str
    line: int
    message: str
    suggestion: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def _who(rank: int | None) -> str:
    return f"#{rank} by downloads" if rank else "outside the top 15,000"


def check_install_name(site: InstallSite, index: Index) -> Finding | None:
    """Is ``site.name`` an import name whose real distribution has another name?"""
    hit = index.entry_for_name(site.name)
    if hit is None:
        return None
    key, e = hit
    provider, prank = e["providers"][0]
    cat = e.get("pip_install_name")
    summary = e.get("namesake_summary") or ""
    nrank = e.get("namesake_rank")
    alts = [p[0] for p in e["providers"][1:] if normalize(p[0]) != normalize(site.name)]
    fix = f"install {provider!r} (provides `import {key}`, #{prank} by downloads)"
    if alts:
        fix += f"; also provided by {', '.join(repr(a) for a in alts)}"
    where = (site.path, site.line)
    if cat == "unregistered":
        return Finding("error", "IS101", site.name, *where,
                       f"no PyPI project is named {site.name!r}: the install fails, and the name is free "
                       f"for anyone to register. `import {key}` comes from {provider!r}.", fix)
    if cat == "reserved":
        return Finding("error", "IS106", site.name, *where,
                       f"{site.name!r} is registered on PyPI but has no release, so the install fails. "
                       f"`import {key}` comes from {provider!r}.", fix)
    if cat == "pulls-in-provider":
        return Finding("info", "IS105", site.name, *where,
                       f"{e['namesake']!r} only pulls in {provider!r}, which provides `import {key}`.",
                       f"depend on {provider!r} directly")
    placeholder = bool(PLACEHOLDER.search(summary))
    desc = f"{e['namesake']!r} ({_who(nrank)}; summary: {summary!r})" if summary else f"{e['namesake']!r} ({_who(nrank)})"
    severity = "error"
    if not placeholder and nrank and nrank <= POPULAR_RANK:
        severity = "warning"  # both projects are popular: plausibly intended
    if cat == "collision":
        msg = (f"{desc} also provides `import {key}`, so the import succeeds from a different "
               f"distribution than {provider!r} (#{prank}). Check which API the code expects.")
        code = "IS102"
    elif cat == "unrelated":
        msg = f"{desc} installs, but does not provide `import {key}`; that comes from {provider!r}."
        code = "IS103"
    else:  # no-wheel
        msg = (f"{desc} ships only a source distribution; `import {key}` normally comes from "
               f"{provider!r}.")
        code = "IS104"
        severity = "error" if placeholder else "warning"
    if placeholder and severity != "error":
        severity = "error"
    return Finding(severity, code, site.name, *where, msg, fix)


def check_online(site: InstallSite, project_lookup, today: dt.date | None = None) -> Finding | None:
    """For names the index does not know: does the project exist, and how old is it?"""
    data = project_lookup(site.name)
    where = (site.path, site.line)
    if data is None:
        return Finding("error", "IS201", site.name, *where,
                       f"{site.name!r} does not exist on PyPI (possible hallucinated dependency; "
                       "the name is free for anyone to register).")
    uploads = [f.get("upload_time_iso_8601") or f.get("upload_time") for files in data.get("releases", {}).values()
               for f in files]
    uploads = [u for u in uploads if u]
    if not uploads:
        return Finding("warning", "IS202", site.name, *where, f"{site.name!r} exists on PyPI but has no files.")
    first = dt.date.fromisoformat(min(uploads)[:10])
    age = ((today or dt.date.today()) - first).days
    if age < NEW_DAYS:
        return Finding("warning", "IS203", site.name, *where,
                       f"{site.name!r} first appeared on PyPI {age} days ago ({first}); review it before installing.")
    return None


def check_installs(sites: list[InstallSite], index: Index, allow: set[str] = frozenset(),
                   online=None) -> list[Finding]:
    findings, seen = [], set()
    allowed = {normalize(a) for a in allow}
    for site in sites:
        if normalize(site.name) in allowed:
            continue
        f = check_install_name(site, index)
        if f is None and online is not None:
            key = normalize(site.name)
            if key not in seen:
                seen.add(key)
                f = check_online(site, online)
        if f:
            findings.append(f)
    return findings


def check_imports(imports: list[ImportSite], declared: list[InstallSite], index: Index,
                  local: set[str]) -> list[Finding]:
    """Imports whose distribution is not declared, or is declared under the import name."""
    declared_norm = {normalize(s.name) for s in declared}
    findings, seen = [], set()
    for imp in imports:
        top = imp.module.split(".")[0]
        if top in STDLIB or top in local:
            continue
        res = index.resolve(imp.module)
        if res.status != "mismatch":
            continue
        provs = {normalize(res.install), *map(normalize, res.alternatives)}
        if declared and not (provs & declared_norm) and normalize(res.matched or top) not in declared_norm:
            key = ("IS301", res.matched)
            if key in seen:
                continue
            seen.add(key)
            findings.append(Finding("warning", "IS301", imp.module, imp.path, imp.line,
                                    f"`import {imp.module}` comes from {res.install!r}, which is not declared.",
                                    f"add {res.install!r}"))
    return findings
