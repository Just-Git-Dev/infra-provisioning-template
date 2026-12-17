"""`ci.yml` and `make ci` must be the same set of checks, by construction.

Four PR runs went red on 2026-10-19 for checks the local run had skipped, because local checks
were retyped by hand and drifted from `ci.yml`. The fix is one definition per check: a make
target. So every `run:` step in ci.yml must be `make <target>` (CI-only plumbing, the pinned
linter installers, is the one named exception), every such target must be listed in the
Makefile's `CHECKS` (PREPUSH_CHECKS + CI_ONLY_CHECKS), and every CHECK must be called by ci.yml. The pinned tool versions in the installer steps must equal the Makefile's, because
`make ci` refuses a local linter of a different version.

Run:
    python3 tests/test_ci_make_targets.py     (or: python3 -m pytest tests/ -q)
"""
import _no_cloud_cli  # noqa: F401  (no test starts a real cloud CLI; tests/_no_cloud_cli.py)
import json
import os
import re
import subprocess
import sys

import yaml

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
CI_YML = os.path.join(ROOT, ".github", "workflows", "ci.yml")
MAKEFILE = os.path.join(ROOT, "Makefile")
PINS = os.path.join(ROOT, "scripts", "secret_scan_pins.json")
PLUMBING_PREFIX = "install pinned "

# Checkers whose own recipe may run their self-test; no other recipe the hook reaches may run a suite.
ALLOWED_SELFTESTS = {"scripts/test_check_names.py": {"names"}}
SUITE_REF = re.compile(r"(?<![\w./-])(tests/[\w./-]+|scripts/test_[\w./-]+)")
# CI-only members the hook reaches only as a prerequisite, and that run no suite (builds .venv).
PLUMBING_REACHED = {"venv"}


def run_steps():
    with open(CI_YML, encoding="utf-8") as fh:
        wf = yaml.safe_load(fh)
    steps = [s for job in wf["jobs"].values() for s in job["steps"] if "run" in s]
    assert steps, "ci.yml has no run: steps; the parser is looking in the wrong place"
    return steps


def makefile_text():
    assert os.path.exists(MAKEFILE), "no Makefile: `make ci` does not exist yet"
    with open(MAKEFILE, encoding="utf-8") as fh:
        return fh.read()


def make_var(text, name):
    m = re.search(rf"^{name}\s*[:?]?=\s*(\S+)", text, re.M)
    assert m, f"Makefile does not define {name}"
    return m.group(1)


def make_list(name, root=ROOT):
    """The words of a Makefile variable, as make itself expands them (no regex on the text)."""
    cmd = ["make", "-s", "-C", root, "--eval", "print-%: ; @echo $($*)", f"print-{name}"]
    r = subprocess.run(cmd, capture_output=True, text=True)
    ver = subprocess.run(["make", "--version"], capture_output=True, text=True).stdout.splitlines()
    ver = ver[0] if ver else "`make --version` printed nothing"
    assert r.returncode == 0, (f"`make --eval ... print-{name}` failed (rc {r.returncode}); this "
                               f"helper needs a make with --eval ({ver}): {r.stderr.strip()[:200]}")
    words = r.stdout.split()
    assert words, f"Makefile variable {name} is undefined or empty (make said {r.stderr.strip()[:200]!r})"
    return words


def checks():
    return make_list("CHECKS")


def ci_only():
    return make_list("CI_ONLY_CHECKS")


def prepush_checks():
    return make_list("PREPUSH_CHECKS")


def local_checks():
    return make_list("LOCAL_CHECKS")


def has_target(text, t):
    return re.search(rf"^{re.escape(t)}\s*:(?!=)", text, re.M) is not None


def recipe(text, target):
    m = re.search(rf"^{re.escape(target)}\s*:(?!=)([^\n]*)\n((?:\t[^\n]*\n|[ \t]*\n)*)", text, re.M)
    assert m, f"no Makefile target {target!r}"
    return m.group(1), m.group(2)


# Targets that call shellcheck/actionlint from PATH: in CI the pinned installers must already have run.
NEEDS_PINNED_TOOLS = {"tools", "actionlint", "canary", "shellcheck", "composite"}


def installer_after_tool_step(jobs):
    """(job, installer, target) for a pinned-tool install step that follows a make step needing it.

    The first CI run of this gate went red exactly so: `make shellcheck` ran before the pinned
    actionlint install, and `make tools` could not find the tool (exit 127)."""
    bad = []
    for job_name, job in jobs.items():
        seen = None
        for step in job["steps"]:
            if "run" not in step:
                continue
            m = re.fullmatch(r"make ([\w-]+)", step["run"].strip())
            if m and m.group(1) in NEEDS_PINNED_TOOLS and seen is None:
                seen = m.group(1)
            elif seen and step.get("name", "").startswith(PLUMBING_PREFIX):
                bad.append((job_name, step["name"], seen))
    return bad


def test_pinned_check_fails_on_a_path_that_does_not_exist():
    """A mistyped root used to be skipped silently while the other roots still passed."""
    import subprocess
    import tempfile
    script = os.path.join(ROOT, "scripts", "check_pinned_actions.py")
    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(d, "a.yml"), "w", encoding="utf-8") as fh:
            fh.write("jobs:\n  a:\n    steps:\n      - uses: actions/checkout@" + "a" * 40 + "\n")
        ok = subprocess.run([sys.executable, script, d], capture_output=True, text=True)
        assert ok.returncode == 0, ok.stdout
        r = subprocess.run([sys.executable, script, d, os.path.join(d, "no-such.yml")],
                           capture_output=True, text=True)
        assert r.returncode == 1 and "no-such.yml" in r.stdout, r.stdout


def test_pinned_installers_run_before_the_make_steps_that_need_them():
    with open(CI_YML, encoding="utf-8") as fh:
        jobs = yaml.safe_load(fh)["jobs"]
    bad = installer_after_tool_step(jobs)
    assert not bad, f"pinned-tool installer after a make step that needs it: {bad}"
    late = {"j": {"steps": [{"run": "make shellcheck"},
                            {"name": "install pinned actionlint", "run": "true"}]}}
    assert installer_after_tool_step(late) == [("j", "install pinned actionlint", "shellcheck")]


def targets_called():
    called, plumbing = [], 0
    for step in run_steps():
        name = step.get("name", "")
        body = step["run"].strip()
        m = re.fullmatch(r"make ([\w-]+)", body)
        if m:
            called.append(m.group(1))
        elif name.startswith(PLUMBING_PREFIX):
            plumbing += 1
        else:
            raise AssertionError(
                f"ci.yml step {name or body.splitlines()[0]!r} is not `make <target>`; "
                "move the check into the Makefile (or name it 'install pinned ...' if it is "
                "only a pinned-tool installer)")
    return called, plumbing


def test_every_check_step_is_a_make_target_listed_in_checks():
    text = makefile_text()
    listed = checks()
    called, _ = targets_called()
    assert called, "no make steps found in ci.yml"
    missing = [t for t in called if t not in listed]
    assert not missing, f"ci.yml calls {missing}, which is in no CHECKS list (CHECKS={listed})"
    for t in called:
        assert has_target(text, t), f"no Makefile target {t!r}"


def test_checks_runs_nothing_ci_does_not():
    called, _ = targets_called()
    extra = [t for t in checks() if t not in called]
    assert not extra, f"CHECKS lists {extra}, which ci.yml never calls"


def test_the_three_lists_are_disjoint_and_checks_is_their_union():
    pre, ci, loc, chk = prepush_checks(), ci_only(), local_checks(), checks()
    print(f"  lists: PREPUSH_CHECKS={len(pre)} CI_ONLY_CHECKS={len(ci)} LOCAL_CHECKS={len(loc)} "
          f"CHECKS={len(chk)}")
    for a, b, an, bn in ((pre, ci, "PREPUSH_CHECKS", "CI_ONLY_CHECKS"),
                         (pre, loc, "PREPUSH_CHECKS", "LOCAL_CHECKS"),
                         (ci, loc, "CI_ONLY_CHECKS", "LOCAL_CHECKS")):
        assert not set(a) & set(b), f"{an} and {bn} share {sorted(set(a) & set(b))}"
    for name, lst in (("PREPUSH_CHECKS", pre), ("CI_ONLY_CHECKS", ci), ("LOCAL_CHECKS", loc)):
        assert len(lst) == len(set(lst)), f"{name} repeats a target"
    assert len(chk) == len(pre) + len(ci), (len(chk), len(pre), len(ci))
    assert set(chk) == set(pre) | set(ci), "CHECKS is not PREPUSH_CHECKS + CI_ONLY_CHECKS"
    assert not set(loc) & set(chk), "LOCAL_CHECKS is laptop-only and must stay out of CHECKS"


def test_make_list_fails_loudly_on_an_undefined_variable():
    """Item 0: the helper never returns an empty list for a name make does not define."""
    try:
        make_list("NO_SUCH_LIST_ANYWHERE")
    except AssertionError as e:
        assert "NO_SUCH_LIST_ANYWHERE" in str(e)
    else:
        raise AssertionError("make_list returned for an undefined variable")


def make_db_prereqs():
    """Prerequisite graph from make's own database (`make -pqRr`): target -> set of prerequisites."""
    r = subprocess.run(["make", "-s", "-C", ROOT, "-pqRr"], capture_output=True, text=True)
    graph = {}
    for line in r.stdout.splitlines():
        m = re.match(r"^([\w][\w.-]*)\s*:(?!=)\s*(.*)$", line)
        if m:
            graph.setdefault(m.group(1), set()).update(m.group(2).split("|")[0].split())
    assert graph, f"`make -pqRr` listed no rules (rc {r.returncode}): {r.stderr[:200]}"
    return graph


def test_nothing_the_hook_can_reach_runs_a_suite():
    """Roots: PREPUSH_CHECKS and LOCAL_CHECKS (the template has no preflight verifier). Reachability
    comes from make's rule database plus `$(MAKE) x` calls in recipes; the recipe text of a root comes
    from `make -n -B <root>`, so nothing executes."""
    text = makefile_text()
    roots = prepush_checks() + local_checks()
    graph = make_db_prereqs()
    for root in roots:
        assert root in graph or has_target(text, root), f"no Makefile target {root!r}"
    seen, stack = set(), list(roots)
    while stack:
        t = stack.pop()
        if t in seen:
            continue
        seen.add(t)
        stack.extend(graph.get(t, ()))
        if has_target(text, t):
            stack.extend(re.findall(r"\$\(MAKE\)(?:\s+-\S+)*\s+([a-z][\w-]*)", recipe(text, t)[1]))
    for root in roots:
        r = subprocess.run(["make", "-n", "-B", "-C", ROOT, root], capture_output=True, text=True)
        assert r.returncode == 0, f"`make -n -B {root}` failed: {r.stderr.strip()[:200]}"
        for ref in sorted(set(SUITE_REF.findall(r.stdout))):
            assert ref in ALLOWED_SELFTESTS, \
                f"the hook reaches {ref} through `make {root}`: a suite must not run in the pre-push hook"
            assert root in ALLOWED_SELFTESTS[ref], \
                f"{ref} may only run from its own checker's recipe {sorted(ALLOWED_SELFTESTS[ref])}, not `make {root}`"
    extra = (seen & set(ci_only())) - PLUMBING_REACHED
    assert not extra, f"the hook reaches CI-only targets {sorted(extra)}; only {sorted(PLUMBING_REACHED)} may be"
    print(f"  walked {len(seen)} targets reachable from {len(roots)} roots")


def test_prepush_runs_both_lists_and_make_ci_is_a_stub_naming_it():
    text = makefile_text()
    _, body = recipe(text, "prepush")
    assert "$(PREPUSH_CHECKS) $(LOCAL_CHECKS)" in body, \
        "the prepush recipe must iterate `$(PREPUSH_CHECKS) $(LOCAL_CHECKS)`"
    dry = subprocess.run(["make", "-n", "-C", ROOT, "ci"], capture_output=True, text=True)
    assert "make prepush" in dry.stdout and "$(MAKE)" not in dry.stdout and \
        "ALL_CHECKS" not in dry.stdout, f"`make ci` is not the retired stub yet: {dry.stdout[:200]!r}"
    r = subprocess.run(["make", "-C", ROOT, "ci"], capture_output=True, text=True)
    assert r.returncode != 0, "`make ci` must exit non-zero (retired)"
    assert "make prepush" in r.stdout + r.stderr, "the `make ci` message must name `make prepush`"


def test_secrets_is_laptop_only_and_runs_the_vendored_scanner_not_a_suite():
    assert "secrets" in local_checks(), "secrets is not in LOCAL_CHECKS"
    assert "secrets" not in prepush_checks() + ci_only(), "secrets is also in another list"
    text = makefile_text()
    deps, body = recipe(text, "secrets")
    assert "tools-gitleaks" in deps.split(), "`secrets` needs the prerequisite tools-gitleaks"
    assert "scripts/check_secrets.py" in body, "the secrets recipe does not run scripts/check_secrets.py"
    assert not SUITE_REF.findall(body.replace("scripts/check_secrets.py", "")), \
        "the secrets recipe runs a test file"
    assert has_target(text, "tools-gitleaks"), "no Makefile target 'tools-gitleaks'"


def test_gitleaks_pin_in_ci_equals_the_vendored_pins_file():
    assert os.path.exists(PINS), "scripts/secret_scan_pins.json does not exist"
    with open(PINS, encoding="utf-8") as fh:
        pins = json.load(fh)
    with open(CI_YML, encoding="utf-8") as fh:
        jobs = yaml.safe_load(fh)["jobs"]
    steps = [s for j in jobs.values() for s in j["steps"] if s.get("name") == "install pinned gitleaks"]
    assert len(steps) == 1, f"ci.yml needs exactly one step named `install pinned gitleaks`, has {len(steps)}"
    env = steps[0].get("env") or {}
    assert env.get("GITLEAKS_VERSION") == pins["version"], \
        f"ci.yml GITLEAKS_VERSION {env.get('GITLEAKS_VERSION')!r} != pins {pins['version']!r}"
    assert env.get("GITLEAKS_SHA256") == pins["sha256"]["linux_x64"], \
        "ci.yml GITLEAKS_SHA256 differs from the pins file linux_x64"
    test_job = [j for j in jobs.values() if any(s.get("run", "").strip() == "make tests" for s in j["steps"])]
    assert test_job and steps[0] in test_job[0]["steps"], "the gitleaks installer is not in the job that runs `make tests`"


def test_vendored_scanner_tests_run_in_the_tests_target_not_on_the_hook():
    _, body = recipe(makefile_text(), "tests")
    assert "scripts/test_check_secrets.py" in body, \
        "the `tests` recipe does not run scripts/test_check_secrets.py"
    assert "tests" in ci_only(), "`tests` is not in CI_ONLY_CHECKS"
    assert "tests" not in prepush_checks() + local_checks(), "`tests` is on the hook's lists"


def test_pinned_tool_versions_match_the_makefile():
    text = makefile_text()
    with open(CI_YML, encoding="utf-8") as fh:
        raw = fh.read()
    sc, al = make_var(text, "SHELLCHECK_VERSION"), make_var(text, "ACTIONLINT_VERSION")
    assert re.search(rf"SC_VERSION:\s*v{re.escape(sc)}\b", raw), \
        f"ci.yml SC_VERSION differs from Makefile SHELLCHECK_VERSION={sc}"
    assert re.search(rf"AL_VERSION:\s*{re.escape(al)}\b", raw), \
        f"ci.yml AL_VERSION differs from Makefile ACTIONLINT_VERSION={al}"


def test_checker_catches_a_retyped_step():
    """Self-test: a raw command step is detected."""
    assert re.fullmatch(r"make ([\w-]+)", "python3 -m pytest tests/ -q") is None


def test_pinned_check_flags_a_mutable_ref_and_a_sha_passes():
    """The check ran as `grep -P`, which BSD grep lacks: it errored and the step still passed."""
    import subprocess
    import tempfile
    script = os.path.join(ROOT, "scripts", "check_pinned_actions.py")
    with tempfile.TemporaryDirectory() as d:
        wf = os.path.join(d, "a.yml")

        def run(line):
            with open(wf, "w", encoding="utf-8") as fh:
                fh.write(f"jobs:\n  a:\n    steps:\n      {line}\n")
            return subprocess.run([sys.executable, script, d], capture_output=True, text=True)

        assert run("- uses: actions/checkout@v4").returncode == 1
        assert run("- uses: actions/checkout@" + "a" * 40 + " # v5").returncode == 0
        assert run("- uses: ./local-action").returncode == 1   # examined nothing third-party
        # a single file argument (action.yml) is scanned too, not only directories
        r = subprocess.run([sys.executable, script, wf], capture_output=True, text=True)
        assert r.returncode == 1   # wf still holds the ./local-action line: nothing examined
        with open(wf, "w", encoding="utf-8") as fh:
            fh.write("runs:\n  steps:\n    - uses: actions/checkout@v4\n")
        assert subprocess.run([sys.executable, script, wf], capture_output=True, text=True).returncode == 1


if __name__ == "__main__":
    test_pinned_check_flags_a_mutable_ref_and_a_sha_passes()
    test_every_check_step_is_a_make_target_listed_in_checks()
    test_checks_runs_nothing_ci_does_not()
    test_the_three_lists_are_disjoint_and_checks_is_their_union()
    test_make_list_fails_loudly_on_an_undefined_variable()
    test_nothing_the_hook_can_reach_runs_a_suite()
    test_prepush_runs_both_lists_and_make_ci_is_a_stub_naming_it()
    test_secrets_is_laptop_only_and_runs_the_vendored_scanner_not_a_suite()
    test_gitleaks_pin_in_ci_equals_the_vendored_pins_file()
    test_vendored_scanner_tests_run_in_the_tests_target_not_on_the_hook()
    test_pinned_tool_versions_match_the_makefile()
    test_checker_catches_a_retyped_step()
    test_pinned_check_fails_on_a_path_that_does_not_exist()
    test_pinned_installers_run_before_the_make_steps_that_need_them()
    print("ci make targets: OK")
    sys.exit(0)
