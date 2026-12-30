import io
import zipfile

import pytest

from importsquat.index import Index


def make_wheel(files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, content in files.items():
            zf.writestr(name, content)
    return buf.getvalue()


@pytest.fixture(scope="session")
def index() -> Index:
    return Index.load()
