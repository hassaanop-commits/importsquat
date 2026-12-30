"""Facts from the bundled index (built from PyPI, December 2026)."""


def test_meta(index):
    assert index.meta["projects_scanned"] == 5000
    assert sum(index.meta["pip_install_name_counts"].values()) == index.meta["top_level_mismatches"]


def test_well_known_mismatches(index):
    expect = {"yaml": "PyYAML", "PIL": "pillow", "sklearn": "scikit-learn", "bs4": "beautifulsoup4",
              "dotenv": "python-dotenv", "jwt": "PyJWT", "attr": "attrs", "dateutil": "python-dateutil"}
    for imp, dist in expect.items():
        assert index.resolve(imp).install == dist, imp
    assert "opencv-python" in [index.resolve("cv2").install, *index.resolve("cv2").alternatives]


def test_pip_install_outcomes(index):
    assert index.resolve("yaml").pip_install_name == "reserved"
    assert index.resolve("jwt").pip_install_name == "collision"
    assert index.resolve("bs4").pip_install_name == "pulls-in-provider"
    assert index.resolve("markdown_it").pip_install_name == "unregistered"
    assert index.resolve("playhouse").pip_install_name == "unrelated"


def test_namespaces(index):
    assert index.resolve("google.cloud.storage").install == "google-cloud-storage"
    assert index.resolve("azure.storage.blob").install == "azure-storage-blob"
    assert index.resolve("google").status == "namespace"


def test_entry_for_name_is_pep503_insensitive(index):
    assert index.entry_for_name("Markdown-It")[0] == "markdown_it"
    assert index.entry_for_name("requests") is None
