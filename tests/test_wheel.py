from conftest import make_wheel

from importsquat.wheel import central_directory_names, import_roots, normalize, public_modules


def test_central_directory_from_full_tail():
    data = make_wheel({"pkg/__init__.py": "", "pkg/a.py": "x=1", "pkg-1.0.dist-info/RECORD": ""})
    assert central_directory_names(data, 0) == ["pkg/__init__.py", "pkg/a.py", "pkg-1.0.dist-info/RECORD"]


def test_central_directory_fetches_when_tail_too_short():
    data = make_wheel({f"m{i}.py": "x" * 200 for i in range(50)})
    eocd = data.rfind(b"PK\x05\x06")
    start = eocd - 10  # tail starts after the central directory
    calls = []

    def fetch(a, b):
        calls.append((a, b))
        return data[a:b + 1]

    names = central_directory_names(data[start:], start, fetch)
    assert len(names) == 50 and calls


def test_central_directory_missing_end_record():
    assert central_directory_names(b"not a zip", 0) is None


def test_import_roots_regular_modules_and_extensions():
    r = import_roots([
        "PIL/__init__.py", "PIL/Image.py", "six.py", "_cffi_backend.cpython-312-x86_64-linux-gnu.so",
        "pillow-11.0.dist-info/METADATA", "x.data/purelib/extra_mod.py", "x.data/scripts/tool",
        "README.txt",
    ])
    assert r.modules == {"PIL", "six", "_cffi_backend", "extra_mod"}
    assert r.namespaces == set()


def test_import_roots_namespace_package():
    r = import_roots(["google/cloud/storage/__init__.py", "google/cloud/storage/blob.py",
                      "google/cloud/_private/__init__.py"])
    assert r.namespaces == {"google"}
    assert r.dotted == {"google.cloud.storage"}
    assert "google" not in r.modules


def test_public_modules_drops_private_and_incidental():
    assert public_modules("cron-descriptor", {"cron_descriptor", "tools", "_x"}) == {"cron_descriptor"}
    assert public_modules("tools", {"tools"}) == {"tools"}
    assert public_modules("attrs", {"attr", "attrs"}) == {"attr", "attrs"}


def test_normalize():
    assert normalize("Python_Dotenv") == normalize("python.dotenv") == "python-dotenv"
