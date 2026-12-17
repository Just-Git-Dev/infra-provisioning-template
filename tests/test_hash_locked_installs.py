"""Every `pip install` this repo runs is hash-locked.

`action.yml` runs under a provisioner identity with IAM-admin rights, on the caller's runner; an
unpinned `pip install pyyaml` lets a swapped PyPI artefact run beside it. So every install (the
action, the workflows, the Makefile's venv) must be `--require-hashes --only-binary :all: -r <file>`
where that file pins `name==ver` with a sha256 for every line. `requirements-ci.txt` is generated
import _no_cloud_cli  # noqa: F401  (no test starts a real cloud CLI; tests/_no_cloud_cli.py)
from `requirements-ci.in` by `make lock`; this test fails when the two disagree.

Run:
    python3 tests/test_hash_locked_installs.py     (or: python3 -m pytest tests/ -q)
"""
import glob
import os
import re
import sys

import yaml

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
INSTALL = re.compile(r"\bpip3?\s+install\b|-m\s+pip\s+install\b|\buv\s+pip\s+install\b")
PIN = re.compile(r"^([A-Za-z0-9_.\-]+)==([A-Za-z0-9_.!+\-]+)")
HASH = re.compile(r"--hash=sha256:[0-9a-f]{64}\b")


def path(*parts):
    return os.path.join(ROOT, *parts)


def _logical_lines(text):
    return re.sub(r"\\\n", " ", text).splitlines()


def install_commands():
    """(where, command) for every pip install in action.yml, the workflows and the Makefile."""
    found = []
    files = [path("action.yml")] + sorted(glob.glob(path(".github", "workflows", "*.yml")))
    for f in files:
        with open(f, encoding="utf-8") as fh:
            doc = yaml.safe_load(fh)
        jobs = list(doc["jobs"].values()) if "jobs" in doc else [doc["runs"]]
        for job in jobs:
            for step in job["steps"]:
                for line in _logical_lines(step.get("run", "")):
                    if INSTALL.search(line):
                        found.append((os.path.relpath(f, ROOT), line.strip()))
    with open(path("Makefile"), encoding="utf-8") as fh:
        for line in _logical_lines(fh.read()):
            if INSTALL.search(line):
                found.append(("Makefile", line.strip()))
    return found


def test_every_pip_install_is_hash_locked():
    found = install_commands()
    assert found, "examined 0 pip installs: the scan is looking in the wrong place"
    bad = []
    for where, cmd in found:
        if where == "Makefile" and cmd.endswith("-r requirements-lock.txt"):
            continue   # the laptop-only `make lock` tool venv: pinned, deliberately unhashed (ruled)
        ok =("--require-hashes" in cmd and re.search(r"--only-binary[ =]:all:", cmd)
              and re.search(r"\s-r\s+\S*requirements[\w.\-]*\.txt", cmd))
        if not ok:
            bad.append(f"{where}: {cmd}")
    assert not bad, (f"examined {len(found)} pip installs, {len(bad)} not hash-locked "
                     f"(need --require-hashes, --only-binary :all:, -r <hashed file>):\n  " + "\n  ".join(bad))
    print(f"hash-locked installs: examined {len(found)}, all locked")


def _entries(text):
    """Requirement entries (continuation lines joined, comments and blanks dropped)."""
    out = []
    for line in _logical_lines(text):
        s = line.strip()
        if s and not s.startswith("#"):
            out.append(s)
    return out


def test_requirements_action_is_fully_hashed():
    f = path("requirements-action.txt")
    assert os.path.exists(f), "requirements-action.txt is missing"
    with open(f, encoding="utf-8") as fh:
        entries = _entries(fh.read())
    assert entries, "requirements-action.txt has no requirement lines"
    for e in entries:
        assert PIN.match(e), f"not name==ver: {e}"
        assert HASH.search(e), f"no --hash=sha256:<64 hex>: {e}"


def test_requirements_ci_is_fully_hashed_and_matches_the_in_file():
    with open(path("requirements-ci.txt"), encoding="utf-8") as fh:
        locked = _entries(fh.read())
    assert locked, "requirements-ci.txt has no requirement lines"
    versions = {}
    for e in locked:
        m = PIN.match(e)
        assert m, f"not name==ver: {e}"
        assert HASH.search(e), f"no --hash=sha256:<64 hex>: {e[:60]}"
        versions[m.group(1).lower().replace("_", "-")] = m.group(2)
    with open(path("requirements-ci.in"), encoding="utf-8") as fh:
        direct = _entries(fh.read())
    assert direct, "requirements-ci.in has no pins"
    for e in direct:
        m = PIN.match(e)
        assert m, f"requirements-ci.in line is not name==ver: {e}"
        name = m.group(1).lower().replace("_", "-")
        assert versions.get(name) == m.group(2), (
            f"{name}=={m.group(2)} in requirements-ci.in but requirements-ci.txt has "
            f"{versions.get(name)}: run `make lock`")
    print(f"requirements-ci: {len(locked)} locked packages, {len(direct)} direct pins agree")


if __name__ == "__main__":
    test_every_pip_install_is_hash_locked()
    test_requirements_action_is_fully_hashed()
    test_requirements_ci_is_fully_hashed_and_matches_the_in_file()
    print("hash-locked installs: OK")
    sys.exit(0)
