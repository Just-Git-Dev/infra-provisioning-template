"""No test may start a real cloud CLI (gcloud, kubectl, ...). The guard is the module `_no_cloud_cli`,
which every test file imports first, so it is installed under pytest AND under `make tests`, which
starts each file as a plain script (conftest.py is loaded by pytest only).
Run: python3 tests/test_no_real_cloud_cli.py   (or: python3 -m pytest tests/ -q)

These tests are harmless when the guard is missing: they put a stub that only writes a marker file
first on PATH, never a real CLI, and they check the marker was not written."""
import glob
import os
import subprocess
import sys
import tempfile

import _no_cloud_cli  # noqa: F401  (the guard under test; installed on import)
from _retire_fakes import ORIG_GCLOUD, runner  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
CLIS = ("gcloud", "kubectl", "gsutil", "bq", "gh", "docker", "helm", "terraform", "aws", "az")


def _marker_stubs():
    """A temp dir with a stub per CLI that only writes the marker file. Returns (dir, marker)."""
    scratch = os.path.join(HERE, "..", ".scratch")
    os.makedirs(scratch, exist_ok=True)
    d = tempfile.mkdtemp(prefix="marker-", dir=scratch)
    marker = os.path.join(d, "marker")
    for n in CLIS:
        with open(os.path.join(d, n), "w") as fh:
            fh.write(f"#!/bin/sh\necho started >> '{marker}'\n")
        os.chmod(os.path.join(d, n), 0o755)
    return d, marker


def test_an_unfaked_cloud_cli_is_stopped_before_it_starts():
    d, marker = _marker_stubs()
    old = os.environ["PATH"]
    os.environ["PATH"] = d + os.pathsep + old
    try:
        calls = [lambda n: subprocess.run([n, "version"], capture_output=True),
                 lambda n: subprocess.run([os.path.join(d, n), "version"]),
                 lambda n: subprocess.Popen([n, "version"]),
                 lambda n: subprocess.check_output([n, "version"]),
                 lambda n: subprocess.call([n, "version"]),
                 lambda n: ORIG_GCLOUD([n])]
        for n in CLIS:
            for call in calls:
                try:
                    call(n)
                except AssertionError as e:
                    assert "real cloud CLI" in str(e), e
                else:
                    raise AssertionError(f"{n}: no AssertionError")
        assert not os.path.exists(marker), "a stub ran: the guard did not stop it"
        assert subprocess.run(["true"]).returncode == 0      # anything else still runs
    finally:
        os.environ["PATH"] = old


def test_failing_stubs_come_first_on_path_so_shell_routes_are_stopped_too():
    stubs = _no_cloud_cli.STUBBIN
    # check BEFORE starting anything: if the stubs were not first, stop here
    assert os.environ["PATH"].split(os.pathsep)[0] == stubs, os.environ["PATH"]
    for n in CLIS:
        assert os.access(os.path.join(stubs, n), os.X_OK), n
    # the routes the Python-level guard cannot see: a shell, os.system, os.popen, getoutput, env, bash -c
    import shlex
    for n in CLIS:
        want = f"a test started a real cloud CLI, unfaked: {n}"
        out = subprocess.run(f"{n} version", shell=True, capture_output=True, text=True)
        assert out.returncode == 97 and want in out.stderr, (n, out)
        assert want in subprocess.getoutput(f"{n} version"), n
        assert os.system(f"{n} version >/dev/null 2>&1") != 0, n
        with os.popen(f"{n} version 2>&1") as fh:
            assert want in fh.read(), n
        for argv in (["env", n], ["bash", "-c", shlex.join([n, "version"])]):
            r = subprocess.run(argv, capture_output=True, text=True)
            assert r.returncode == 97 and want in r.stderr, (argv, r)
        r = subprocess.run([sys.executable, "-c", f"import subprocess; subprocess.run(['{n}'])"],
                           capture_output=True, text=True)       # a child Python, guard not loaded there
        assert want in r.stderr, (n, r)


def test_every_test_file_installs_the_guard():
    files = sorted(glob.glob(os.path.join(HERE, "test_*.py")))
    assert len(files) >= 19, files
    missing = [os.path.basename(f) for f in files if "import _no_cloud_cli" not in open(f).read()]
    assert not missing, f"these test files do not import the guard (add `import _no_cloud_cli`): {missing}"


if __name__ == "__main__":
    runner(globals())
