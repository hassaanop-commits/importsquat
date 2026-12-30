"""Cross-check index categories against pip and the PyPI simple index.

* unregistered / reserved: GET https://pypi.org/simple/<name>/ (404 = unregistered,
  200 with no files = reserved).
* collision / unrelated: `pip download --no-deps --only-binary=:all:` the namesake
  for this interpreter and platform and check whether the wheel pip picked
  provides the import name. No package code is executed.

Usage: python benchmarks/verify_with_pip.py [N per category]
"""
import concurrent.futures as cf
import glob
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile

from importsquat.index import Index
from importsquat.wheel import import_roots, normalize

N = int(sys.argv[1]) if len(sys.argv) > 1 else 30
idx = Index.load()
names = idx.names


def simple(name):
    req = urllib.request.Request(f"https://pypi.org/simple/{normalize(name)}/", headers={"User-Agent": "importsquat"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            body = r.read().decode()
            return "reserved" if not re.search(r"<a ", body) else "has-files"
    except urllib.error.HTTPError as e:
        return "unregistered" if e.code == 404 else f"http {e.code}"


for cat in ("unregistered", "reserved"):
    sel = [k for k, e in names.items() if e.get("pip_install_name") == cat]
    with cf.ThreadPoolExecutor(16) as ex:
        got = list(ex.map(simple, sel))
    agree = sum(g == cat for g in got)
    print(f"{cat}: {agree}/{len(sel)} agree with the simple index today; differ: "
          f"{[(k, g) for k, g in zip(sel, got) if g != cat][:10]}")

for cat in ("collision", "unrelated"):
    sel = [k for k, e in names.items() if e.get("pip_install_name") == cat and not e.get("namespace")][:N]
    agree, no_wheel, differ = 0, [], []
    for k in sel:
        with tempfile.TemporaryDirectory() as d:
            subprocess.run([sys.executable, "-m", "pip", "download", "--no-deps", "--only-binary=:all:",
                            "-q", "-d", d, k], capture_output=True, text=True)
            wheels = glob.glob(d + "/*.whl")
            if not wheels:
                no_wheel.append(k)
                continue
            provides = k in import_roots(zipfile.ZipFile(wheels[0]).namelist()).modules
            if provides == (cat == "collision"):
                agree += 1
            else:
                differ.append(k)
    print(f"{cat} (first {len(sel)} by provider rank): {agree}/{len(sel) - len(no_wheel)} agree; "
          f"no wheel for this platform: {no_wheel}; differ: {differ}")
