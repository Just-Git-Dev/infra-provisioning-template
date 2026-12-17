"""pytest-only: tests that point $PROVISION_CONFIG_ROOT at a temp config root must not leak it
into the next test (each `make ci` script run is its own process, so this only matters under
`python3 -m pytest tests/`)."""
import os

import pytest


@pytest.fixture(autouse=True)
def _restore_config_root():
    prev = os.environ.get("PROVISION_CONFIG_ROOT")
    yield
    if prev is None:
        os.environ.pop("PROVISION_CONFIG_ROOT", None)
    else:
        os.environ["PROVISION_CONFIG_ROOT"] = prev


import _no_cloud_cli  # noqa: F401  (the guard against a real cloud CLI; every test file imports it too)


@pytest.fixture(autouse=True)
def _clear_created_sas():
    """The gcp provider's created-this-run SA set is module state (the bind retry keys on it);
    clear it around every test so order cannot change a result."""
    import sys
    engine = os.path.join(os.path.dirname(__file__), "..", "engine")
    if engine not in sys.path:
        sys.path.insert(0, engine)
    from providers import gcp
    gcp._CREATED.clear()
    yield
    gcp._CREATED.clear()
