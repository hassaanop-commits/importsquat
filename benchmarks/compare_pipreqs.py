"""How much of the index pipreqs' static mapping covers, and what its fallback hits.

pipreqs maps an import name through its `mapping` file and otherwise uses the
import name itself as the project name (`get_pkg_names` in pipreqs.py).

Usage: python benchmarks/compare_pipreqs.py path/to/pipreqs/mapping
"""
import collections
import sys

from importsquat.index import Index
from importsquat.wheel import normalize

mapping = {}
for line in open(sys.argv[1], encoding="utf-8"):
    if ":" in line:
        k, v = line.strip().split(":", 1)
        mapping[k] = v
idx = Index.load()
rows = [(k, e) for k, e in idx.names.items() if "." not in k and not e.get("namespace")]
covered = [(k, e) for k, e in rows if k in mapping]
same_top = sum(normalize(mapping[k]) == normalize(e["providers"][0][0]) for k, e in covered)
same_any = sum(normalize(mapping[k]) in {normalize(p[0]) for p in e["providers"]} for k, e in covered)
fallback = collections.Counter(e["pip_install_name"] for k, e in rows if k not in mapping)
print(f"pipreqs mapping entries: {len(mapping)}")
print(f"mismatched import names: {len(rows)}; covered by the mapping: {len(covered)} "
      f"(same project as the most-downloaded provider: {same_top}; one of the top 3 providers: {same_any})")
print(f"not covered, so pipreqs falls back to the import name: {sum(fallback.values())}")
for cat, n in fallback.most_common():
    print(f"  {cat}: {n}")
for lim in (100, 500, 1000):
    sub = [k for k, e in rows if e["providers"][0][1] <= lim]
    print(f"provider in top {lim}: {len(sub)} names, {sum(k not in mapping for k in sub)} not in the mapping")
