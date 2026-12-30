import datetime as dt

from importsquat.checks import check_imports, check_installs, check_online
from importsquat.scan import ImportSite, InstallSite


def site(name):
    return InstallSite(name, "x", 1, "pip")


def by_name(findings):
    return {f.name: f for f in findings}


def test_install_findings(index):
    f = by_name(check_installs([site(n) for n in ("cv2", "markdown_it", "jwt", "attr", "sklearn", "bs4",
                                                  "playhouse", "psycopg2", "requests")], index))
    assert f["cv2"].code == "IS106" and f["cv2"].severity == "error"
    assert f["markdown_it"].code == "IS101"
    assert f["attr"].code == "IS102" and f["attr"].severity == "error"
    assert f["jwt"].severity == "warning"          # 'jwt' is itself in the top 5,000
    assert f["psycopg2"].severity == "warning"     # legitimate alternative to psycopg2-binary
    assert f["sklearn"].severity == "error"        # placeholder summary overrides popularity
    assert f["bs4"].severity == "info"
    assert f["playhouse"].code == "IS103"
    assert "requests" not in f
    assert "PyYAML" in f["cv2"].suggestion or "opencv" in f["cv2"].suggestion


def test_allow_list(index):
    assert check_installs([site("psycopg2")], index, allow={"PSYCOPG2"}) == []


def test_online_lookup():
    today = dt.date(2026, 12, 30)
    assert check_online(site("ghostpkg"), lambda n: None, today).code == "IS201"
    new = {"releases": {"0.1": [{"upload_time_iso_8601": "2026-12-20T10:00:00Z"}]}}
    assert check_online(site("fresh"), lambda n: new, today).code == "IS203"
    old = {"releases": {"1.0": [{"upload_time_iso_8601": "2019-01-01T00:00:00Z"}]}}
    assert check_online(site("old"), lambda n: old, today) is None
    assert check_online(site("empty"), lambda n: {"releases": {}}, today).code == "IS202"


def test_online_is_only_used_for_unindexed_names(index):
    calls = []
    check_installs([site("yaml"), site("brand-new-thing"), site("brand_new_thing")], index,
                   online=lambda n: calls.append(n))
    assert calls == ["brand-new-thing"]


def test_undeclared_imports(index):
    imports = [ImportSite("yaml", "a.py", 1), ImportSite("helpers", "a.py", 2), ImportSite("jwt", "a.py", 3)]
    declared = [InstallSite("PyYAML", "r.txt", 1, "requirements")]
    f = check_imports(imports, declared, index, local={"helpers"})
    assert [(x.code, x.name) for x in f] == [("IS301", "jwt")]
