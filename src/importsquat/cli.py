"""Command line interface."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .checks import check_imports, check_installs
from .index import Index
from .scan import InstallSite, install_names_in_command, local_modules, scan_imports, scan_installs

_ORDER = {"error": 0, "warning": 1, "info": 2}


def _index(args) -> Index:
    return Index.load(args.index)


def cmd_resolve(args) -> int:
    idx = _index(args)
    rows = [idx.resolve(n).to_dict() for n in args.names]
    if args.format == "json":
        print(json.dumps(rows, indent=2))
        return 0
    for r in rows:
        name = r["import_name"]
        if r["status"] == "stdlib":
            print(f"{name}: standard library")
        elif r["status"] == "unindexed":
            print(f"{name}: not in the index; its distribution is probably named {r['install']!r} (unverified)")
        elif r["status"] == "verified":
            how = "namespace sub-package; project name verified" if "." in (r["matched"] or "") else \
                "import name matches the project name"
            print(f"{name}: pip install {r['install']}  [{how}]")
        elif r["status"] == "namespace":
            users = ", ".join(r["alternatives"][:3])
            print(f"{name}: namespace package (PEP 420) shared by several distributions, e.g. {users}; "
                  "import a sub-package to resolve it")
            if r["regular_package_in"]:
                print(f"  a regular `{r['matched']}` package (with __init__.py) is shipped by: "
                      + ", ".join(r["regular_package_in"]))
            if r["pip_install_name"]:
                ns = f" -> {r['namesake']!r}" if r["namesake"] else ""
                print(f"  `pip install {r['matched']}`: {r['pip_install_name']}{ns}"
                      + (f"  ({r['namesake_summary']})" if r["namesake_summary"] else ""))
        else:
            alt = f" (also: {', '.join(r['alternatives'])})" if r["alternatives"] else ""
            print(f"{name}: pip install {r['install']}{alt}  [#{r['provider_rank']} by downloads]")
            if r["pip_install_name"] and r["matched"] == name.split(".")[0]:
                ns = f" -> {r['namesake']!r}" if r["namesake"] else ""
                print(f"  `pip install {name}`: {r['pip_install_name']}{ns}"
                      + (f"  ({r['namesake_summary']})" if r["namesake_summary"] else ""))
    return 0


def _print_findings(findings, fmt: str) -> None:
    findings = sorted(findings, key=lambda f: (_ORDER[f.severity], f.path, f.line))
    if fmt == "json":
        print(json.dumps([f.to_dict() for f in findings], indent=2))
        return
    for f in findings:
        print(f"{f.path}:{f.line}: {f.severity} {f.code} {f.name!r}: {f.message}")
        if f.suggestion:
            print(f"    fix: {f.suggestion}")
    n = {s: sum(1 for f in findings if f.severity == s) for s in _ORDER}
    print(f"{n['error']} error(s), {n['warning']} warning(s), {n['info']} info")


def cmd_check(args) -> int:
    idx = _index(args)
    sites: list[InstallSite] = []
    for target in args.paths:
        if target == "-":
            text = sys.stdin.read()
            from .scan import installs_in_text
            sites += installs_in_text(text, "<stdin>")
        else:
            sites += scan_installs(Path(target))
    for i, cmd in enumerate(args.command or [], 1):
        sites += [InstallSite(n, "<command>", i, "pip") for n in install_names_in_command(cmd)]
    online = None
    if args.online:
        from .pypi import project
        online = project
    findings = check_installs(sites, idx, set(args.allow or []), online)
    if args.imports:
        for target in args.paths:
            if target != "-" and Path(target).exists():
                root = Path(target)
                findings += check_imports(scan_imports(root), sites, idx, local_modules(root))
    _print_findings(findings, args.format)
    worst = {"error": 2, "warning": 1}.get(args.fail_on, 2)
    level = max([{"error": 2, "warning": 1, "info": 0}[f.severity] for f in findings] or [0])
    return 1 if level >= worst else 0


def cmd_scan(args) -> int:
    idx = _index(args)
    root = Path(args.path)
    local = local_modules(root)
    found: dict[str, tuple] = {}
    for imp in scan_imports(root):
        top = imp.module.split(".")[0]
        if top in local:
            continue
        res = idx.resolve(imp.module)
        if res.status in ("stdlib", "namespace"):
            continue  # namespaces resolve through their sub-package imports
        if res.status == "unindexed" and "." in imp.module:
            res = idx.resolve(top)
        key = res.install or top
        found.setdefault(key, (res, imp))
    rows = sorted(found.items(), key=lambda kv: kv[0].lower())
    if args.format == "requirements":
        for key, (res, _) in rows:
            note = "  # unverified: not in index" if res.status == "unindexed" else ""
            print(f"{key}{note}")
        return 0
    if args.format == "json":
        print(json.dumps([dict(res.to_dict(), first_seen=f"{imp.path}:{imp.line}") for _, (res, imp) in rows],
                         indent=2))
        return 0
    for key, (res, imp) in rows:
        name = res.matched or imp.module.split(".")[0]
        if res.status == "unindexed":
            print(f"{name:<22} -> {key}  (unverified: not in index)")
            continue
        trap = ""
        if res.pip_install_name and "." not in name:
            trap = f"  (`pip install {name}`: {res.pip_install_name})"
        print(f"{name:<22} -> {key}{trap}")
    return 0


def cmd_stats(args) -> int:
    idx = _index(args)
    print(json.dumps(idx.meta, indent=2))
    return 0


def cmd_build(args) -> int:
    import gzip

    from .build import crawl

    data = crawl(args.top, args.workers)
    raw = json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode()
    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    Path(args.output).write_bytes(gzip.compress(raw, 9, mtime=0) if args.output.endswith(".gz") else raw)
    print(json.dumps(data["meta"], indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="importsquat",
                                description="Map Python import names to the PyPI projects that provide them, "
                                            "and catch `pip install <import name>` traps.")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    p.add_argument("--index", help="index file to use instead of the bundled one")
    sub = p.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("resolve", help="which project provides these import names")
    r.add_argument("names", nargs="+")
    r.add_argument("--format", choices=("text", "json"), default="text")
    r.set_defaults(func=cmd_resolve)

    c = sub.add_parser("check", help="check install commands, requirements and pyproject dependencies")
    c.add_argument("paths", nargs="*", default=[], help="files or directories ('-' reads stdin)")
    c.add_argument("-c", "--command", action="append", help="an install command line to check")
    c.add_argument("--allow", action="append", help="project name to accept as intended (repeatable)")
    c.add_argument("--online", action="store_true", help="look up names the index does not know on PyPI")
    c.add_argument("--imports", action="store_true", help="also report imports whose distribution is undeclared")
    c.add_argument("--fail-on", choices=("error", "warning"), default="error")
    c.add_argument("--format", choices=("text", "json"), default="text")
    c.set_defaults(func=cmd_check)

    s = sub.add_parser("scan", help="list third-party imports in code and what to install for each")
    s.add_argument("path")
    s.add_argument("--format", choices=("text", "json", "requirements"), default="text")
    s.set_defaults(func=cmd_scan)

    t = sub.add_parser("stats", help="show what the index was built from")
    t.set_defaults(func=cmd_stats)

    b = sub.add_parser("build-index", help="rebuild the index from PyPI (network)")
    b.add_argument("--top", type=int, default=5000)
    b.add_argument("--workers", type=int, default=32)
    b.add_argument("-o", "--output", default="index.json.gz")
    b.set_defaults(func=cmd_build)

    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
