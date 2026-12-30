# importsquat

Map Python import names to the PyPI projects that provide them, and catch `pip install <import name>` before it installs nothing, the wrong library or a squatted placeholder.

## The problem

What you install from PyPI (the distribution name) and what you import (the import name) are separate namespaces. Nothing ties them together ([discuss.python.org](https://discuss.python.org/t/any-list-of-well-known-distribution-import-name-mismatches/44733)). `import yaml` comes from `PyYAML`, `import cv2` from `opencv-python` and `import attr` from `attrs`. When `ModuleNotFoundError: No module named 'X'` shows up, the usual fix is `pip install X`. Coding agents make the same move, and so do assistants that copy the import name into the install line ([Safeguard](https://safeguard.sh/resources/blog/ai-assistant-wrong-pip-install-name-import-vs-package)). Sometimes that works. Sometimes it fails. Sometimes it quietly installs a different project that happens to own the name. Attackers who register package names that models tend to hallucinate are a documented threat ("slopsquatting", [Trend Micro](https://www.trendmicro.com/vinfo/tr/security/news/cybercrime-and-digital-threats/slopsquatting-when-ai-agents-hallucinate-malicious-packages)).

Existing tools leave gaps:

- **Static mappings** go stale. `pipreqs` maps imports through a hand-kept file. For any import not in that file, it uses the import name itself as the project name ([`get_pkg_names`](https://github.com/bndr/pipreqs/blob/master/pipreqs/pipreqs.py)).
- **`importlib.metadata.packages_distributions()`** only knows what is already installed. It cannot help before the install.
- **Supply-chain scanners** check a project name you already chose. They do not check whether that name is the right one for your import.

`importsquat` ships an index built from the actual wheel contents of the 5,000 most-downloaded PyPI projects. For each import name whose provider has a different name, the index records what `pip install <import name>` does today.

## How it works

1. **Wheel contents without downloads.** For each project in [hugovk/top-pypi-packages](https://github.com/hugovk/top-pypi-packages) (December 2026 snapshot), the builder reads the latest wheel's ZIP central directory with one or two HTTP range requests. From that file list it derives the import roots: top-level modules and packages, extension modules, `*.data/purelib` and `*.data/platlib` contents, and [PEP 420](https://peps.python.org/pep-0420/) namespace packages with their first regular sub-packages (`google.cloud.storage`).
2. **Provider ranking.** For every import name, the providers are ranked by downloads. The most-downloaded provider is taken as the intended one. Up to two alternatives are kept.
3. **Namesake lookup.** For every import name whose top provider has a different [PEP 503](https://peps.python.org/pep-0503/) name, the builder looks up the project with that name. It uses the JSON API, then the simple index for names that are registered but have no release. Each `pip install <import name>` is classified as one of:

   | outcome | meaning |
   |---|---|
   | `unregistered` | no project has that name: the install fails, and anyone can register the name |
   | `reserved` | the name is registered but has no release: the install fails |
   | `collision` | the namesake's wheel also provides that import, so the import succeeds from a different distribution |
   | `unrelated` | the namesake installs but does not provide the import |
   | `no-wheel` | the namesake ships only an sdist (often a placeholder); its contents are unverified |
   | `pulls-in-provider` | the namesake depends on the real provider (`bs4` → `beautifulsoup4`) |

4. **Checks.** `importsquat check` finds package names in `pip`/`uv`/`poetry` install commands (shell scripts, Markdown, Dockerfiles, logs, and agent transcripts in JSON/JSONL, including JSON-encoded tool-call arguments), `requirements*.txt` and `pyproject.toml`. It reports any name that is really another project's import name. `importsquat scan` reads imports from `.py` and `.ipynb` files with `ast` and lists what to install for each.

## Results

All numbers were produced by the scripts in [`benchmarks/`](benchmarks/) against the bundled index (built 2026-12-30).

**What `pip install <import name>` does.** 5,000 projects were scanned, 4,829 with wheel file lists. 1,253 top-level import names have a most-downloaded provider with a different name. Another 107 names are namespaces. Counts by the provider's download rank:

| `pip install <import name>` | provider in top 100 | provider in top 500 | provider in top 1,000 | provider in top 5,000 |
|---|---:|---:|---:|---:|
| unregistered | 2 | 29 | 57 | 439 |
| reserved | 2 | 7 | 8 | 18 |
| collision | 4 | 7 | 14 | 528 |
| unrelated | 0 | 5 | 8 | 34 |
| no-wheel | 3 | 26 | 46 | 198 |
| pulls-in-provider | 1 | 7 | 12 | 36 |
| **total** | 12 | 81 | 145 | 1253 |

In 1,217 of the 1,253 cases (97%), `pip install <import name>` does not install the provider. The 36 exceptions are `pulls-in-provider`. Some namesakes describe themselves as placeholders, defensive holds or proofs of concept, for example:

- `playhouse` (the import comes from `peewee`): "This package is an example of a Dependency Hallucination"
- `rest_framework_simplejwt`: "PoC of pipreqs dependency confusion"
- `keyrings`: "SECURITY HOLD: Phantom Dependency Squatting Prevention"
- `elasticapm`: "Typo-squatting protection for the 'elastic-apm' package"

**Agreement with pip and PyPI.** These checks were run with `benchmarks/verify_with_pip.py 30` on Linux x86_64 with CPython 3.13:

| check | result |
|---|---|
| `unregistered` names vs `https://pypi.org/simple/<name>/` (404) | 481 / 481 |
| `reserved` names vs the simple index (registered, no files) | 21 / 21 |
| `collision`, first 30 by provider rank: wheel chosen by `pip download --no-deps --only-binary=:all:` provides the import | 24 / 24 (6 have no wheel for this platform) |
| `unrelated`, first 30 by provider rank: wheel chosen by pip does not provide the import | 28 / 28 (2 have no wheel for this platform) |

**Coverage compared with pipreqs.** These numbers come from `benchmarks/compare_pipreqs.py`, run on the pipreqs `mapping` file at commit `e96a33a`:

| | count |
|---|---:|
| mismatched import names in the index | 1,253 |
| covered by the pipreqs mapping | 160 (147 map to the same project as the top provider; 149 to one of the top 3) |
| not covered, so pipreqs falls back to the import name | 1,093 (513 collision, 378 unregistered, 135 no-wheel, 31 pulls-in-provider, 27 unrelated, 9 reserved) |
| not covered among providers in the top 500 | 47 of 81 |

**End to end.** `examples/longtail/worker.py` imports 11 third-party packages. Running `pipreqs 0.6.0 --print --mode no-pin` (against `https://pypi.org/pypi/`) on it gives:

```
attrs
faiss
kafka-python
multipart
peewee
proto
PyGithub
pyserial
rest_framework_simplejwt
upath
```

That output has 5 correct names, 5 names that belong to other projects (`faiss`, `multipart`, `proto`, `upath`, and the `rest_framework_simplejwt` proof of concept), and drops `markdown_it`. On the same directory, `importsquat scan` gives:

```
attr                   -> attrs  (`pip install attr`: collision)
rest_framework_simplejwt -> djangorestframework-simplejwt  (`pip install rest_framework_simplejwt`: unrelated)
faiss                  -> faiss-cpu  (`pip install faiss`: collision)
kafka                  -> kafka-python  (`pip install kafka`: collision)
markdown_it            -> markdown-it-py  (`pip install markdown_it`: unregistered)
playhouse              -> peewee  (`pip install playhouse`: unrelated)
proto                  -> proto-plus  (`pip install proto`: collision)
github                 -> PyGithub  (`pip install github`: collision)
serial                 -> pyserial  (`pip install serial`: collision)
multipart              -> python-multipart  (`pip install multipart`: collision)
upath                  -> universal-pathlib  (`pip install upath`: collision)
```

## Install

```bash
pip install git+https://github.com/hassaanop-commits/importsquat
```

Python 3.10+. No runtime dependencies. The index (61 KB, gzip) ships with the package. It is built from PyPI by the [`Build index`](.github/workflows/build-index.yml) workflow, which runs `importsquat build-index`; trigger it manually to refresh the index.

## Usage

Resolve import names:

```
$ importsquat resolve cv2 jwt sklearn google.cloud.storage requests
cv2: pip install opencv-python-headless (also: opencv-python, opencv-contrib-python)  [#384 by downloads]
  `pip install cv2`: reserved
jwt: pip install PyJWT (also: jwt)  [#35 by downloads]
  `pip install jwt`: collision -> 'jwt'  (JSON Web Token library for Python 3.)
sklearn: pip install scikit-learn  [#158 by downloads]
  `pip install sklearn`: no-wheel -> 'sklearn'  (deprecated sklearn package, use scikit-learn instead)
google.cloud.storage: pip install google-cloud-storage  [namespace sub-package; project name verified]
requests: pip install requests  [import name matches the project name]
```

Check an agent transcript, a script, a README or a whole repository. The exit code is 1 when there is an error, or a warning if you pass `--fail-on warning`:

```
$ importsquat check examples/agent_transcript.jsonl
examples/agent_transcript.jsonl:4: error IS106 'cv2': 'cv2' is registered on PyPI but has no release, so the install fails. `import cv2` comes from 'opencv-python-headless'.
    fix: install 'opencv-python-headless' (provides `import cv2`, #384 by downloads); also provided by 'opencv-python', 'opencv-contrib-python'
examples/agent_transcript.jsonl:4: error IS106 'yaml': 'yaml' is registered on PyPI but has no release, so the install fails. `import yaml` comes from 'PyYAML'.
    fix: install 'PyYAML' (provides `import yaml`, #10 by downloads)
examples/agent_transcript.jsonl:7: error IS104 'sklearn': 'sklearn' (#3453 by downloads; summary: 'deprecated sklearn package, use scikit-learn instead') ships only a source distribution; `import sklearn` normally comes from 'scikit-learn'.
    fix: install 'scikit-learn' (provides `import sklearn`, #158 by downloads)
examples/agent_transcript.jsonl:8: error IS102 'attr': 'attr' (#8026 by downloads; summary: 'Simple decorator to set attributes of target function or class in a DRY way.') also provides `import attr`, so the import succeeds from a different distribution than 'attrs' (#29). Check which API the code expects.
    fix: install 'attrs' (provides `import attr`, #29 by downloads)
examples/agent_transcript.jsonl:8: error IS103 'playhouse': 'playhouse' (outside the top 15,000; summary: 'This package is an example of a Dependency Hallucination. There is no code in th') installs, but does not provide `import playhouse`; that comes from 'peewee'.
    fix: install 'peewee' (provides `import playhouse`, #556 by downloads)
examples/agent_transcript.jsonl:6: warning IS102 'jwt': 'jwt' (#2492 by downloads; summary: 'JSON Web Token library for Python 3.') also provides `import jwt`, so the import succeeds from a different distribution than 'PyJWT' (#35). Check which API the code expects.
    fix: install 'PyJWT' (provides `import jwt`, #35 by downloads)
examples/agent_transcript.jsonl:7: info IS105 'bs4': 'bs4' only pulls in 'beautifulsoup4', which provides `import bs4`.
    fix: depend on 'beautifulsoup4' directly
5 error(s), 1 warning(s), 1 info
```

A `collision` or `unrelated` namesake that is itself in the top 5,000 (`jwt`, `psycopg2`) is reported as a warning, because it may be the project you meant. A namesake whose summary reads like a placeholder ("deprecated", "dummy", "security hold", "PoC") is always an error. Use `--allow NAME` for projects you chose on purpose.

Other commands:

```bash
importsquat check -c "pip install cv2 yaml"       # a single command line
importsquat check --imports .                     # also flag imports whose distribution is undeclared
importsquat check --online requirements.txt       # names the index lacks: does the project exist, is it <90 days old?
importsquat scan src/ --format requirements       # suggested requirements from the imports
importsquat resolve --format json cv2             # machine-readable output
importsquat build-index --top 5000 -o index.json.gz && importsquat --index index.json.gz stats
```

From Python:

```python
from importsquat import default_index

res = default_index().resolve("markdown_it")
res.install, res.pip_install_name   # ('markdown-it-py', 'unregistered')
```

Finding codes: `IS101` unregistered, `IS106` reserved, `IS102` collision, `IS103` unrelated, `IS104` no-wheel, `IS105` pulls-in-provider, `IS201`–`IS203` online checks (missing, no files, new project), `IS301` undeclared import.

## Limits

- **Snapshot.** The index covers the top 5,000 projects as of December 2026. Long-tail imports come back `unindexed`. `--online` then checks only that the project exists and how old it is, not whether it provides the import. Rebuild with `build-index` to refresh.
- **Most-downloaded is a heuristic.** Downloads include CI traffic, so `cv2` resolves to `opencv-python-headless` before `opencv-python`. Alternatives are always listed. A project that ships a stray top-level package can occasionally outrank the real owner.
- **One wheel per project.** The builder inspects a pure-Python wheel when there is one, otherwise a manylinux x86_64 wheel. Platform-specific wheels can contain different modules. Sdist-only projects are not built, so their contents are reported as `no-wheel`, not guessed.
- **No API judgment.** `collision` means two distributions provide the same import name. It does not say whether their APIs are compatible. `psycopg2` vs `psycopg2-binary` is benign; `jwt` vs `PyJWT` is not.
- **Static scanning.** Imports are read with `ast`, so `importlib.import_module` calls with computed names are missed. Install commands are parsed with `shlex`, not executed by a shell.
- **Generic names.** Names like `tests`, `utils` and `tools`, which many wheels ship by accident, are left out of the index.

## References

- PEP 503: Simple Repository API (name normalization), https://peps.python.org/pep-0503/
- PEP 420: Implicit Namespace Packages, https://peps.python.org/pep-0420/
- Distribution/import name mismatches, discuss.python.org, https://discuss.python.org/t/any-list-of-well-known-distribution-import-name-mismatches/44733
- pipreqs `get_pkg_names` and `mapping`, https://github.com/bndr/pipreqs
- Top PyPI packages (download counts), https://github.com/hugovk/top-pypi-packages
- Trend Micro, "Slopsquatting: When AI Agents Hallucinate Malicious Packages", https://www.trendmicro.com/vinfo/tr/security/news/cybercrime-and-digital-threats/slopsquatting-when-ai-agents-hallucinate-malicious-packages

## License

MIT, see [LICENSE](LICENSE).
