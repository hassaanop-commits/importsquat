"""Build the import-name index from the most-downloaded PyPI projects."""
from __future__ import annotations

import concurrent.futures as cf
import datetime as dt
import json
import sys

from . import pypi
from .wheel import INCIDENTAL, import_roots, normalize, public_modules

CATEGORIES = ("pulls-in-provider", "collision", "unrelated", "no-wheel", "reserved", "unregistered")


def classify(import_name: str, provider: str, namesake: dict | None) -> str:
    """What ``pip install <import_name>`` does when the import is really ``provider``'s.

    * ``unregistered``: no PyPI project has that name: the install fails, and the
      name is free for anyone to register.
    * ``reserved``: the name is registered but has no release: the install fails.
    * ``pulls-in-provider``: the namesake depends on the provider (``bs4``).
    * ``no-wheel``: the namesake ships only an sdist; contents unverified without a build.
    * ``collision``: the namesake's wheel also provides ``import_name``: the import
      succeeds, but from a different distribution.
    * ``unrelated``: the namesake installs, but does not provide ``import_name``.
    """
    if namesake is None or not namesake.get("exists"):
        return "reserved" if namesake and namesake.get("registered") else "unregistered"
    if normalize(provider) in pypi.requirement_names(namesake.get("requires_dist") or []):
        return "pulls-in-provider"
    if namesake.get("files") is None:
        return "no-wheel"
    if import_name in import_roots(namesake["files"]).modules:
        return "collision"
    return "unrelated"


def build(records: list[dict], namesakes: dict[str, dict], top_meta: dict) -> dict:
    """Assemble the index from crawled ``records`` (ranked) and ``namesakes``."""
    modules: dict[str, list[list]] = {}
    spaces: dict[str, list[list]] = {}
    dotted: dict[str, list[list]] = {}
    for rank, rec in enumerate(records, 1):
        if not rec.get("exists") or not rec.get("files"):
            continue
        roots = import_roots(rec["files"])
        for mod in sorted(public_modules(rec["name"], roots.modules)):
            modules.setdefault(mod, []).append([rec["name"], rank])
        for ns in sorted(roots.namespaces):
            spaces.setdefault(ns, []).append([rec["name"], rank])
        for d in sorted(roots.dotted):
            dotted.setdefault(d, []).append([rec["name"], rank])
    # A name some wheels ship as a regular package and others as a PEP 420
    # namespace is treated as whichever its most-downloaded user does.
    namespaces = {n for n, users in spaces.items()
                  if not n.startswith("_") and n.lower() not in INCIDENTAL
                  and (n not in modules or users[0][1] < modules[n][0][1])}
    entries: dict[str, dict] = {}
    dotted_ok: list[str] = []
    same: list[str] = []
    counts = {c: 0 for c in CATEGORIES}
    ns_counts = {c: 0 for c in CATEGORIES}
    for name, provs in list(modules.items()) + [(n, spaces[n]) for n in namespaces]:
        is_ns = name in namespaces
        if is_ns and name in modules and provs is modules[name]:
            continue
        top = provs[0][0]
        if not is_ns and normalize(top) == normalize(name):
            same.append(name)
            continue
        ns = namesakes.get(normalize(name))
        if is_ns and ns and ns.get("exists") and normalize(ns["name"]) in {normalize(p[0]) for p in provs}:
            continue  # the namesake is itself one of the namespace's distributions
        cat = classify(name, top, ns)
        entry = {"providers": provs[:3], "pip_install_name": cat}
        if is_ns:
            entry["namespace"] = True
            entry["distributions"] = len(provs)
            if name in modules:  # distributions that ship a regular <name>/__init__.py
                entry["regular_package_in"] = modules[name][:3]
        if ns and ns.get("exists"):
            entry["namesake"] = ns["name"]
            entry["namesake_summary"] = (ns.get("summary") or "")[:80]
            if ns.get("rank"):
                entry["namesake_rank"] = ns["rank"]
        (ns_counts if is_ns else counts)[cat] += 1
        entries[name] = entry
    for name, provs in dotted.items():
        if name.split(".")[0] not in namespaces:
            continue
        if normalize(provs[0][0]) == normalize(name.replace(".", "-")):
            dotted_ok.append(name)
        else:
            entries[name] = {"providers": provs[:3]}
    return {
        "meta": {
            "built": dt.date.today().isoformat(),
            "top_list": top_meta.get("last_update"),
            "projects_scanned": len(records),
            "projects_with_wheel_files": sum(1 for r in records if r.get("files")),
            "top_level_mismatches": sum(counts.values()),
            "namespace_names": len(namespaces),
            "pip_install_name_counts": counts,
            "pip_install_namespace_counts": ns_counts,
        },
        "namespaces": sorted(namespaces),
        "dotted_ok": sorted(dotted_ok),
        "same_name": sorted(same),
        "names": dict(sorted(entries.items(), key=lambda kv: kv[1]["providers"][0][1])),
    }


def crawl(top_n: int, workers: int = 32, log=sys.stderr) -> dict:
    """Crawl PyPI and return a fresh index (network required)."""
    status, body = pypi.http_get(pypi.TOP_PACKAGES)
    if status != 200:
        raise RuntimeError("could not download the top-packages list")
    top = json.loads(body)
    rows = top["rows"][:top_n]
    with cf.ThreadPoolExecutor(workers) as ex:
        records = list(ex.map(lambda r: pypi.describe(r["project"], r["download_count"]), rows))
    print(f"crawled {len(records)} projects", file=log)
    ranks = {normalize(r["project"]): i for i, r in enumerate(top["rows"], 1)}
    for r in records:
        r["rank"] = ranks.get(normalize(r["query"]))
    known = {normalize(r["query"]): r for r in records}
    partial = build(records, {}, top)
    names = [n for n in partial["names"] if "." not in n] + partial["namespaces"]
    wanted = sorted({normalize(n) for n in names} - set(known))
    with cf.ThreadPoolExecutor(workers) as ex:
        extra = list(ex.map(pypi.describe, wanted))
    for r in extra:
        r["rank"] = ranks.get(normalize(r["query"]))
    print(f"looked up {len(extra)} namesakes", file=log)
    namesakes = dict(known)
    namesakes.update({normalize(r["query"]): r for r in extra})
    return build(records, namesakes, top)
