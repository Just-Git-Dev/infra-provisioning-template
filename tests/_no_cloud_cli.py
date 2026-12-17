"""The guard that stops a test from starting a real cloud CLI. Every test file imports it first
(tests/test_no_real_cloud_cli.py checks that none forgets), so it holds under pytest AND under
`make tests`, which starts each file as a plain script and never loads conftest.py.

Two layers, installed once when this module is imported:
1. `subprocess.run` and `subprocess.Popen` are wrapped: a command whose program (a bare name or any
   path) is a cloud CLI raises AssertionError before anything starts. This covers `run`, `call`,
   `check_call`, `check_output` and `Popen`, also by an absolute path, also imported by name AFTER
   this module is imported.
2. `tests/stubbin/` goes first on PATH, with a failing stub per CLI (exit 97, message on stderr). This
   catches what layer 1 cannot see: `shell=True`, `os.system`, `os.popen`, `subprocess.getoutput`,
   `os.spawnlp`, `bash -c`, `env <cli>`, and child processes that inherit the environment.
NOT stopped: a program that resets PATH itself, an absolute path started through a shell or a child
that resets PATH, a CLI outside the list, and `Popen` imported by name before this module loads."""
import os
import subprocess

STUBBIN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "stubbin")
CLIS = ("gcloud", "kubectl", "gsutil", "bq", "gh", "docker", "helm", "terraform", "aws", "az")


def _check(cmd):
    argv = [cmd] if isinstance(cmd, (str, bytes, os.PathLike)) else list(cmd)
    if argv and os.path.basename(os.fsdecode(argv[0])) in CLIS:
        raise AssertionError(f"a test started a real cloud CLI, unfaked: {argv!r}")


def install():
    if not getattr(subprocess.run, "_guarded", False):
        real_run = subprocess.run

        def run(cmd, *a, **k):
            _check(cmd)
            return real_run(cmd, *a, **k)
        run._guarded = True
        subprocess.run = run
    if not getattr(subprocess.Popen, "_guarded", False):
        class GuardedPopen(subprocess.Popen):
            _guarded = True

            def __init__(self, args, *a, **k):
                _check(args)
                super().__init__(args, *a, **k)
        subprocess.Popen = GuardedPopen
    parts = os.environ.get("PATH", "").split(os.pathsep)
    if parts[0] != STUBBIN:
        os.environ["PATH"] = os.pathsep.join([STUBBIN] + [p for p in parts if p != STUBBIN])


install()
