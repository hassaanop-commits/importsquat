"""Look up which PyPI project provides an import name."""
from __future__ import annotations

import gzip
import json
import sys
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from importlib import resources
from pathlib import Path

from .wheel import normalize

STDLIB = frozenset(getattr(sys, "stdlib_module_names", ())) | {"__future__"}

#: Severity of each ``pip install <import name>`` outcome.
SEVERITY = {
    "unregistered": "error",
    "reserved": "error",
    "unrelated": "error",
    "collision": "error",
    "no-wheel": "warning",
    "pulls-in-provider": "info",
}


@dataclass
class Resolution:
    """How an import name maps to a distribution to install."""

    import_name: str
    status: str                      # mismatch | verified | namespace | unindexed | stdlib
    install: str | None              # project to install
    provider_rank: int | None = None
    alternatives: list[str] = field(default_factory=list)
    pip_install_name: str | None = None   # outcome of `pip install <import_name>`
    namesake: str | None = None
    namesake_summary: str | None = None
    namesake_rank: int | None = None
    matched: str | None = None       # index key that matched (may be a dotted prefix)
    regular_package_in: list[str] = field(default_factory=list)  # namespaces only

    @property
    def severity(self) -> str | None:
        return SEVERITY.get(self.pip_install_name or "")

    def to_dict(self) -> dict:
        d = asdict(self)
        d["severity"] = self.severity
        return d


class Index:
    """In-memory view of the bundled (or a custom) index file."""

    def __init__(self, data: dict):
        self.meta = data["meta"]
        self.names: dict[str, dict] = data["names"]
        self.namespaces = set(data["namespaces"])
        self.dotted_ok = set(data.get("dotted_ok", ()))
        self.same_name = set(data.get("same_name", ()))
        self._by_norm: dict[str, str] = {}
        for key in self.names:
            if "." not in key:
                self._by_norm.setdefault(normalize(key), key)

    @classmethod
    def load(cls, path: str | Path | None = None) -> "Index":
        if path is None:
            raw = resources.files("importsquat").joinpath("data/index.json.gz").read_bytes()
        else:
            raw = Path(path).read_bytes()
        if raw[:2] == b"\x1f\x8b":
            raw = gzip.decompress(raw)
        return cls(json.loads(raw))

    def entry_for_name(self, name: str) -> tuple[str, dict] | None:
        """Index entry whose top-level import name equals ``name`` (PEP 503-insensitive)."""
        key = name if name in self.names else self._by_norm.get(normalize(name))
        if key is None or "." in key:
            return None
        return key, self.names[key]

    def resolve(self, dotted: str) -> Resolution:
        """Resolve an import such as ``cv2`` or ``google.cloud.storage``."""
        parts = dotted.split(".")
        top = parts[0]
        if top in STDLIB:
            return Resolution(dotted, "stdlib", None)
        if top in self.namespaces:
            for n in range(len(parts), 1, -1):
                key = ".".join(parts[:n])
                if key in self.names:
                    return self._from_entry(dotted, key, self.names[key])
                if key in self.dotted_ok:
                    return Resolution(dotted, "verified", key.replace(".", "-"), matched=key)
            res = Resolution(dotted, "namespace", None, matched=top)
            e = self.names.get(top)
            if e:
                res.alternatives = [p[0] for p in e["providers"]]
                res.pip_install_name = e.get("pip_install_name")
                res.namesake = e.get("namesake")
                res.namesake_summary = e.get("namesake_summary")
                res.namesake_rank = e.get("namesake_rank")
                res.regular_package_in = [p[0] for p in e.get("regular_package_in", [])]
            return res
        if top in self.names:
            return self._from_entry(dotted, top, self.names[top])
        if top in self.same_name:
            return Resolution(dotted, "verified", top, matched=top)
        return Resolution(dotted, "unindexed", top)

    @staticmethod
    def _from_entry(dotted: str, key: str, e: dict) -> Resolution:
        provs = e["providers"]
        return Resolution(
            import_name=dotted, status="mismatch", install=provs[0][0], provider_rank=provs[0][1],
            alternatives=[p[0] for p in provs[1:]], pip_install_name=e.get("pip_install_name"),
            namesake=e.get("namesake"), namesake_summary=e.get("namesake_summary"),
            namesake_rank=e.get("namesake_rank"), matched=key,
        )


@lru_cache(maxsize=1)
def default_index() -> Index:
    return Index.load()
