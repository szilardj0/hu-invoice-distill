"""Smoke test: the package imports and exposes its version."""

import hu_invoice


def test_version_is_set() -> None:
    assert hu_invoice.__version__ == "0.1.0"
