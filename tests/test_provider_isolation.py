"""A provider module is imported only when the config has a target of its kind. Each case runs
`provision.py` from a COPY of engine/ as its own process, with fake `gcloud`/`kubectl` on PATH; in the
poisoned copy `providers/kubernetes.py` raises on import.
Run: python3 tests/test_provider_isolation.py"""
import _no_cloud_cli  # noqa: F401  (no test starts a real cloud CLI; tests/_no_cloud_cli.py)
import os
import shutil
import subprocess
import sys
import tempfile

import yaml

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
SCRATCH = os.path.join(ROOT, ".scratch")    # never the system tmp dir
POISON = "poisoned kubernetes provider"
FAKE_CLI = '#!/bin/sh\ncase "$*" in *projectNumber*) echo 1234567890 ;; *json*) echo "[]" ;; esac\n'

GCP_ONLY = {"project": {"gcp_id": "p", "github_org": "o"}, "service_accounts": []}
KUBERNETES = {"targets": [{"kind": "kubernetes", "namespace": "app"}]}
UNKNOWN_KIND = {"targets": [{"kind": "gcp", **GCP_ONLY}, {"kind": "nosuchkind"}]}

CONFIGS_RUN = []


def _run(cfg, *argv, poisoned=True):
    os.makedirs(SCRATCH, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="isolation-", dir=SCRATCH)
    try:
        engine = os.path.join(tmp, "engine")
        shutil.copytree(os.path.join(ROOT, "engine"), engine, ignore=shutil.ignore_patterns("__pycache__"))
        if poisoned:
            with open(os.path.join(engine, "providers", "kubernetes.py"), "w") as fh:
                fh.write(f"raise RuntimeError({POISON!r})\n")
        bindir = os.path.join(tmp, "bin")
        os.makedirs(bindir)
        for cli in ("gcloud", "kubectl"):
            path = os.path.join(bindir, cli)
            with open(path, "w") as fh:
                fh.write(FAKE_CLI)
            os.chmod(path, 0o755)
        shutil.copytree(os.path.join(ROOT, "bootstrap"), os.path.join(tmp, "bootstrap"))
        os.makedirs(os.path.join(tmp, "projects", "k"))
        with open(os.path.join(tmp, "projects", "k", "config.yaml"), "w") as fh:
            yaml.safe_dump(cfg, fh)
        env = dict(os.environ, PATH=bindir + os.pathsep + os.environ["PATH"])
        r = subprocess.run([sys.executable, os.path.join(engine, "provision.py"), "k",
                            "--config-root", tmp, *argv], env=env, capture_output=True, text=True, timeout=60)
        CONFIGS_RUN.append(argv)
        return r.returncode, r.stdout + r.stderr
    finally:
        shutil.rmtree(tmp)


def test_a_gcp_only_config_does_not_load_the_kubernetes_provider():
    for argv in ([], ["--prune"], ["--retire"], ["--only", "wif"]):
        rc, out = _run(GCP_ONLY, *argv)
        assert rc == 0 and "dry-run complete" in out and POISON not in out, (argv, rc, out)


def test_control_a_kubernetes_target_does_load_it():
    rc, out = _run(KUBERNETES)
    assert rc != 0 and f"RuntimeError: {POISON}" in out, (rc, out)


def test_only_a_name_of_a_provider_the_config_does_not_use_is_refused():
    for argv in (["--only", "ksa"], ["--only", "ksa", "--prune"]):
        rc, out = _run(GCP_ONLY, *argv)
        assert rc != 0 and "--only 'ksa'" in out and "this config" in out and "wif" in out, (argv, rc, out)
        assert "complete" not in out and POISON not in out, (argv, out)


def test_only_ksa_is_accepted_on_a_config_with_a_kubernetes_target():
    rc, out = _run(KUBERNETES, "--only", "ksa", poisoned=False)
    assert rc == 0 and "dry-run complete" in out, (rc, out)


def test_an_unknown_target_kind_is_refused_before_any_target_runs():
    for argv in ([], ["--retire"]):
        rc, out = _run(UNKNOWN_KIND, *argv)
        assert rc != 0 and "unknown target kind 'nosuchkind'" in out and "gcp, kubernetes" in out, (rc, out)
        assert "Traceback" not in out and "mode:" not in out, out


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for fn in fns:
        try:
            fn()
            print(f"PASS {fn.__name__}")
        except Exception as e:
            failed += 1
            print(f"FAIL {fn.__name__}: {type(e).__name__}: {e}")
    print(f"\n{len(fns)-failed}/{len(fns)} passed, {len(CONFIGS_RUN)} configs ran")
    sys.exit(1 if failed else 0)
