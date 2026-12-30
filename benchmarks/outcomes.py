"""Outcome of `pip install <import name>` for every mismatched import name in the index.

Usage: python benchmarks/outcomes.py [--index path]
"""
import argparse
import collections

from importsquat.index import Index

ORDER = ("unregistered", "reserved", "collision", "unrelated", "no-wheel", "pulls-in-provider")

ap = argparse.ArgumentParser()
ap.add_argument("--index")
idx = Index.load(ap.parse_args().index)
rows = [(k, e) for k, e in idx.names.items() if "." not in k and not e.get("namespace")]
print(f"projects scanned: {idx.meta['projects_scanned']}, top-level import names whose most-downloaded "
      f"provider has a different name: {len(rows)}, namespace names: {len(idx.namespaces)}")
limits = (100, 500, 1000, 5000)
table = {lim: collections.Counter(e["pip_install_name"] for k, e in rows if e["providers"][0][1] <= lim)
         for lim in limits}
print("| `pip install <import name>` | " + " | ".join(f"provider in top {lim:,}" for lim in limits) + " |")
print("|---|" + "---:|" * len(limits))
for cat in ORDER:
    print(f"| {cat} | " + " | ".join(str(table[lim][cat]) for lim in limits) + " |")
print("| **total** | " + " | ".join(str(sum(table[lim].values())) for lim in limits) + " |")
