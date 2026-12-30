"""Fetch project metadata and wheel file lists from PyPI (stdlib only)."""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request

from .wheel import central_directory_names

PYPI_JSON = "https://pypi.org/pypi/{name}/json"
PYPI_SIMPLE = "https://pypi.org/simple/{name}/"
TOP_PACKAGES = "https://raw.githubusercontent.com/hugovk/top-pypi-packages/main/top-pypi-packages.min.json"
USER_AGENT = "importsquat (+https://github.com/hassaanop-commits/importsquat)"


def http_get(url: str, byte_range: tuple[int, int] | None = None, tries: int = 3,
             timeout: float = 30.0) -> tuple[int, bytes]:
    """GET ``url``; returns (status, body). Status 404 is returned, not raised."""
    for attempt in range(tries):
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        if byte_range:
            req.add_header("Range", f"bytes={byte_range[0]}-{byte_range[1]}")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return 404, b""
        except (urllib.error.URLError, TimeoutError, OSError):
            pass
        time.sleep(1 + attempt)
    return 0, b""


def project(name: str) -> dict | None:
    """PyPI JSON for the latest release, or None if no such project."""
    status, body = http_get(PYPI_JSON.format(name=name))
    if status == 404:
        return None
    if status != 200:
        raise RuntimeError(f"PyPI lookup failed for {name!r} (status {status})")
    return json.loads(body)


def pick_wheel(urls: list[dict]) -> dict | None:
    """Prefer a pure-Python wheel, then manylinux x86_64, then anything."""
    wheels = [u for u in urls if u.get("packagetype") == "bdist_wheel"]
    if not wheels:
        return None

    def rank(u: dict) -> tuple[int, str]:
        f = u["filename"]
        if "none-any" in f:
            return (0, f)
        if "manylinux" in f and "x86_64" in f:
            return (1, f)
        return (2, f)

    return sorted(wheels, key=rank)[0]


def wheel_files(url: str, size: int) -> list[str] | None:
    """List a remote wheel's members with two small range requests."""
    start = max(0, size - 65536)
    status, tail = http_get(url, (start, size - 1))
    if status == 200:
        start = 0
    elif status != 206:
        return None

    def fetch(a: int, b: int) -> bytes:
        st, body = http_get(url, (a, b))
        return body if st in (200, 206) else b""

    return central_directory_names(tail, start, fetch)


def describe(name: str, downloads: int | None = None) -> dict:
    """Metadata record used by the index builder."""
    data = project(name)
    if data is None:
        # The JSON API 404s for a name that is registered but has no release;
        # the simple index still lists it (e.g. ``yaml``, ``cv2``).
        status, _ = http_get(PYPI_SIMPLE.format(name=name))
        return {"query": name, "exists": False, "registered": status == 200}
    info = data["info"]
    rec = {
        "query": name, "exists": True, "name": info["name"], "version": info["version"],
        "summary": (info.get("summary") or "").strip(), "requires_dist": info.get("requires_dist") or [],
        "downloads": downloads,
    }
    wheel = pick_wheel(data.get("urls") or [])
    rec["wheel"] = wheel["filename"] if wheel else None
    rec["files"] = wheel_files(wheel["url"], wheel["size"]) if wheel else None
    rec["has_sdist"] = any(u.get("packagetype") == "sdist" for u in data.get("urls") or [])
    return rec


def requirement_names(requires_dist: list[str]) -> set[str]:
    """Normalized names of unconditional (non-extra) requirements."""
    from .wheel import normalize

    out = set()
    for req in requires_dist:
        if "extra ==" in req.replace("extra==", "extra =="):
            continue
        m = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)", req)
        if m:
            out.add(normalize(m.group(1)))
    return out
