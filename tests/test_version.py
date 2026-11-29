import re
from pathlib import Path

import coil_prep

ROOT = Path(__file__).resolve().parent.parent


def test_package_version_matches_pyproject():
    """O workflow Docker lê a versão do pyproject.toml; o pacote não pode divergir dela."""
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    version = re.search(r'^version = "([^"]+)"', text, re.MULTILINE)[1]
    assert coil_prep.__version__ == version
