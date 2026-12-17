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


_CLOUD_CLIS = {"gcloud", "kubectl", "gsutil", "bq", "gh", "docker", "helm", "terraform", "aws", "az"}


@pytest.fixture(autouse=True)
def _no_real_cloud_cli(monkeypatch):
    """A test that reaches a cloud CLI without faking it (a config with a kubernetes target and
    only `gcloud` faked ran the real `kubectl` against the laptop's current context) fails here
    instead. Tests fake the seam (`gcp.gcloud`, `kubernetes.kubectl`) or replace subprocess.run."""
    import subprocess
    real_run, real_popen = subprocess.run, subprocess.Popen

    def guard(real):
        def call(cmd, *a, **k):
            argv = [cmd] if isinstance(cmd, (str, bytes, os.PathLike)) else list(cmd)
            if argv and os.path.basename(os.fsdecode(argv[0])) in _CLOUD_CLIS:
                raise AssertionError(f"a test started a real cloud CLI, unfaked: {argv!r}")
            return real(cmd, *a, **k)
        return call
    monkeypatch.setattr(subprocess, "run", guard(real_run))
    monkeypatch.setattr(subprocess, "Popen", guard(real_popen))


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
