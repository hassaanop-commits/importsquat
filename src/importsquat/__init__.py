"""importsquat: map Python import names to the PyPI projects that provide them."""

__version__ = "0.1.0"

from .index import Index, Resolution, default_index  # noqa: E402

__all__ = ["Index", "Resolution", "default_index", "__version__"]
