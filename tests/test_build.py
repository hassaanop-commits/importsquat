from importsquat.build import build, classify
from importsquat.index import Index


def rec(name, files, requires=(), summary=""):
    return {"query": name, "exists": True, "name": name, "files": files,
            "requires_dist": list(requires), "summary": summary}


RECORDS = [
    rec("PyYAML", ["yaml/__init__.py"]),
    rec("PyJWT", ["jwt/__init__.py"]),
    rec("beautifulsoup4", ["bs4/__init__.py"]),
    rec("protobuf", ["google/protobuf/__init__.py"]),
    rec("google-cloud-storage", ["google/cloud/storage/__init__.py"]),
    rec("requests", ["requests/__init__.py"]),
    rec("peewee", ["peewee.py", "playhouse/__init__.py"]),
    rec("scikit-learn", ["sklearn/__init__.py"]),
]
NAMESAKES = {
    "yaml": {"query": "yaml", "exists": False, "registered": True},
    "jwt": rec("jwt", ["jwt/__init__.py"], summary="JSON Web Token library"),
    "bs4": rec("bs4", [], requires=["beautifulsoup4"], summary="Dummy package"),
    "playhouse": rec("playhouse", ["README.md"], summary="example of a Dependency Hallucination"),
    "sklearn": dict(rec("sklearn", None, summary="deprecated sklearn package"), files=None),
    "google": rec("google", ["googlesearch/__init__.py"], summary="search"),
}


def test_classify_categories():
    assert classify("yaml", "PyYAML", NAMESAKES["yaml"]) == "reserved"
    assert classify("rpds", "rpds-py", None) == "unregistered"
    assert classify("jwt", "PyJWT", NAMESAKES["jwt"]) == "collision"
    assert classify("bs4", "beautifulsoup4", NAMESAKES["bs4"]) == "pulls-in-provider"
    assert classify("playhouse", "peewee", NAMESAKES["playhouse"]) == "unrelated"
    assert classify("sklearn", "scikit-learn", NAMESAKES["sklearn"]) == "no-wheel"


def test_requirements_with_extras_markers_are_not_counted():
    ns = rec("thing", ["thing/__init__.py"], requires=['real-thing; extra == "all"'])
    assert classify("thing", "real-thing", ns) == "collision"


def test_build_index_and_resolve():
    data = build(RECORDS, NAMESAKES, {"last_update": "2026-12-01"})
    assert data["namespaces"] == ["google"]
    assert "google.cloud.storage" in data["dotted_ok"]
    assert "requests" in data["same_name"] and "requests" not in data["names"]
    counts = data["meta"]["pip_install_name_counts"]
    assert counts["reserved"] == 1 and counts["collision"] == 1 and counts["no-wheel"] == 1
    idx = Index(data)
    assert idx.resolve("yaml").install == "PyYAML"
    assert idx.resolve("google.cloud.storage").install == "google-cloud-storage"
    assert idx.resolve("google.protobuf.message").install == "protobuf"
    g = idx.resolve("google")
    assert g.status == "namespace" and g.pip_install_name == "unrelated"
    assert idx.resolve("requests").status == "verified"
    assert idx.resolve("os.path").status == "stdlib"
    assert idx.resolve("notapackage").status == "unindexed"
