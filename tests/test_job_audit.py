"""`--only job_audit`: a read-only audit of the access list of every Cloud Run job, run only when named.
Run: python3 tests/test_job_audit.py"""
import _no_cloud_cli  # noqa: F401  (no test starts a real cloud CLI; tests/_no_cloud_cli.py)
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _retire_fakes import (P, PROJECT, call, config_root, core, email, install,  # noqa: E402
                           model_gout, runner)

import provision  # noqa: E402
from _retire_fakes import install_via_gcloud, install_with_stderr  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(HERE, "fixtures", "jobs_list.json")) as fh:
    JOBS = fh.read()
STARTER = "nightly-sweep-invoker"
EXEC, OVERRIDES = "roles/run.jobsExecutor", "roles/run.jobsExecutorWithOverrides"
APIS = "iam.googleapis.com\nrun.googleapis.com"
SILENT = ("WARNING: The following Cloud Run regions did not respond: europe-west1. "
          "List results may be incomplete.")
MUTATING = ("add-iam-policy-binding", "remove-iam-policy-binding", "set-iam-policy", "create",
            "update", "delete", "enable")


def _sa(name):
    return f"serviceAccount:{email(name)}"


def _line(role, member, cond=False):
    b = {"role": role, "members": [member]}
    if cond:
        b["condition"] = {"title": "t", "expression": "x"}
    return b


def _model(seen, jobs=JOBS, policies=None, apis=APIS, accounts=()):
    """accounts: [(name, description)]; policies: {job: [binding] | raw string}."""
    def model(args, project=None):
        seen.append(list(args))
        if args[:2] == ["projects", "describe"]:
            return "123"
        if args[:3] == ["services", "list", "--enabled"]:
            return apis
        if args[:3] == ["run", "jobs", "list"]:
            return jobs
        if args[:3] == ["run", "jobs", "get-iam-policy"]:
            got = (policies or {}).get(args[3], [])
            if isinstance(got, str):
                return got
            return json.dumps({"bindings": got, "etag": "ACAB"} if got else {"etag": "ACAB"})
        if args[:3] == ["iam", "service-accounts", "list"]:
            if not any(a.startswith("--format=json") for a in args):
                return "\n".join(email(n) for n, _ in accounts)
            return json.dumps([{"email": email(n), "description": d} for n, d in accounts])
        return ""
    return model


def _run(cfg=None, mode=False, fail_on=None, warn=None, apply=False, prune=False, only="job_audit",
         **model):
    project = {"gcp_id": PROJECT, "github_org": "o"}
    if mode:
        project["accounts"] = "project-owned"
    config_root(cfg={"project": project, **(cfg or {})})
    seen = []
    if warn:
        install_with_stderr(_model(seen, **model), lambda a: a[:3] == ["run", "jobs", "list"], warn)
    else:
        install_via_gcloud(_model(seen, **model), fail_on or (lambda a: False))
    P._PROJECT_NUMBERS.clear()
    out, exc, _ = call(provision.run, "k", apply=apply, prune=prune, only=only)
    assert not [a for a in seen if set(a[:4]) & set(MUTATING)], seen
    return out, exc, seen


def test_job_audit_is_named_only():
    assert "job_audit" in P.NAMED_ONLY and "job_audit" not in P.HANDLERS and "job_audit" not in P.PRUNERS


def test_absent_from_a_run_of_everything():
    for prune in (False, True):
        out, _exc, seen = _run(prune=prune, only=None)
        assert "audit job_audit:" not in out, out
        assert not [a for a in seen if a[:2] == ["run", "jobs"]], seen


def test_only_job_audit_runs_in_add_and_prune_mode():
    for prune in (False, True):
        for apply in (False, True):
            out, exc, _ = _run(prune=prune, apply=apply)
            assert exc is None and out.count("audit job_audit:") == 1 and core.MUTATIONS == 0, out


def _cli(*argv):
    got, orig, old = [], provision.run, sys.argv
    provision.run = lambda *a, **k: got.append(k)
    sys.argv = ["provision.py", "k", *argv]
    try:
        out, exc, _ = call(provision.main)
    finally:
        provision.run, sys.argv = orig, old
    return out, exc, got


def test_cli_accepts_only_job_audit_and_refuses_it_with_retire():
    for argv in (["--only", "job_audit"], ["--only", "job_audit", "--prune", "--apply"]):
        out, exc, got = _cli(*argv)
        assert exc is None and got and got[0]["only"] == "job_audit", (out, exc)
    out, exc, got = _cli("--only", "job_audit", "--retire")
    assert exc is not None and exc.code == 2 and got == [], (out, exc)


def _declared():
    return {"service_accounts": [{"name": "sweep-starter", "resource_roles": {"run_jobs": {
        "europe-west1/nightly-sweep": ["run.jobsExecutorWithOverrides"]}}}]}


def test_declared_line_is_quiet():
    out, exc, seen = _run(_declared(), policies={"nightly-sweep": [_line(OVERRIDES, _sa("sweep-starter"))]})
    assert exc is None, (exc, out)
    assert "job_audit: examined 2 Job(s) in p, 0 finding(s)" in out, out
    assert "Cloud Run job europe-west1/nightly-sweep: 1 line(s), all declared" in out, out
    assert [a[3] for a in seen if a[:3] == ["run", "jobs", "get-iam-policy"]] == ["db-migrate", "nightly-sweep"]


def test_any_other_line_is_red():
    out, exc, _ = _run(_declared(), policies={"nightly-sweep": [
        _line(OVERRIDES, _sa("sweep-starter")), _line("roles/run.invoker", "user:a@example.com")]})
    want = "UNDECLARED on Cloud Run job europe-west1/nightly-sweep: user:a@example.com holds roles/run.invoker"
    assert exc is not None and exc.code == f"job audit FAILED, undeclared lines: {want}", (exc, out)
    assert f"::warning::job_audit {want}" in out and "examined 2 Job(s) in p, 1 finding(s)" in out, out


def test_a_conditional_declared_line_is_red():
    out, exc, _ = _run(_declared(), policies={"nightly-sweep": [
        _line(OVERRIDES, _sa("sweep-starter"), cond=True)]})
    assert exc is not None and "under an IAM condition" in str(exc.code), (exc, out)


def test_mode_allows_the_marked_starter_on_its_own_job_only():
    marked = [(STARTER, "[project-owned] Starter")]
    for role in (EXEC, OVERRIDES):
        out, exc, seen = _run(mode=True, accounts=marked,
                              policies={"nightly-sweep": [_line(role, _sa(STARTER))]})
        assert exc is None and "0 finding(s)" in out, (exc, out)
    for job, role, accounts, cond in (("db-migrate", EXEC, marked, False),
                                      ("nightly-sweep", EXEC, [(STARTER, "Starter")], False),
                                      ("nightly-sweep", EXEC, [], False),
                                      ("nightly-sweep", "roles/run.developer", marked, False),
                                      ("nightly-sweep", EXEC, marked, True)):
        out, exc, _ = _run(mode=True, accounts=accounts, policies={job: [_line(role, _sa(STARTER), cond)]})
        assert exc is not None and f"europe-west1/{job}" in str(exc.code), (job, role, accounts, exc, out)


def test_outside_the_mode_a_starter_line_is_red():
    out, exc, _ = _run(accounts=[(STARTER, "[project-owned] Starter")],
                       policies={"nightly-sweep": [_line(EXEC, _sa(STARTER))]})
    assert exc is not None and "undeclared" in str(exc.code), (exc, out)


def test_zero_jobs_prints_the_count_and_passes():
    out, exc, _ = _run(jobs="[]")
    assert exc is None and "job_audit: examined 0 Job(s) in p, 0 finding(s)" in out, (exc, out)


def test_run_api_off_examines_zero_and_passes_without_listing():
    out, exc, seen = _run(apis="iam.googleapis.com")
    assert exc is None, (exc, out)
    assert ("the Cloud Run Admin API (run.googleapis.com) is off in p: a project without it can hold "
            "no Job") in out, out
    assert "job_audit: examined 0 Job(s) in p: the Cloud Run Admin API is off" in out, out
    assert not [a for a in seen if a[:3] == ["run", "jobs", "list"]], seen


def test_empty_enabled_api_list_fails():
    out, exc, _ = _run(apis="")
    assert exc is not None and "not trustworthy" in str(exc.code), (exc, out)


def _fails(out, exc, text=""):
    assert exc is not None and exc.code != 0 and text in str(exc.code), (exc, out)
    assert "examined" not in out, out


def test_list_denied_fails_even_though_the_api_is_on():
    out, exc, _ = _run(fail_on=lambda a: a[:3] == ["run", "jobs", "list"])
    _fails(out, exc, "PERMISSION_DENIED")


def test_list_with_a_silent_region_fails():
    out, exc, _ = _run(jobs="[]", warn=SILENT)
    _fails(out, exc, "read incomplete")


def test_list_answering_service_disabled_still_fails_when_the_api_reads_as_on():
    err = "ERROR: reason: SERVICE_DISABLED\n service: run.googleapis.com"
    seen = []
    config_root(cfg={})
    install_via_gcloud(_model(seen), lambda a: a[:3] == ["run", "jobs", "list"], stderr=err)
    out, exc, _ = call(provision.run, "k", only="job_audit")
    _fails(out, exc, "SERVICE_DISABLED")


def test_unreadable_list_and_unreadable_policy_fail():
    nolabel = json.dumps([{"metadata": {"name": "nightly-sweep", "labels": {}}}])
    for jobs in ("", "{}", nolabel, "not json"):
        out, exc, _ = _run(jobs=jobs)
        _fails(out, exc, "job_audit: the Job list of p is not a readable JSON list")
    for policy in ("[]", "", '{"bindings": "x"}'):
        out, exc, _ = _run(policies={"db-migrate": policy})
        _fails(out, exc, "job_audit: the access list of Cloud Run job europe-west1/db-migrate is not readable")


def test_policy_read_failure_of_one_job_fails():
    out, exc, _ = _run(fail_on=lambda a: a[:4] == ["run", "jobs", "get-iam-policy", "nightly-sweep"])
    _fails(out, exc, "PERMISSION_DENIED")


def test_a_starter_of_another_project_is_red():
    member = f"serviceAccount:{STARTER}@other.iam.gserviceaccount.com"
    out, exc, _ = _run(mode=True, accounts=[(STARTER, "[project-owned] s")],
                       policies={"nightly-sweep": [_line(EXEC, member)]})
    assert exc is not None and member in str(exc.code), (exc, out)


def test_a_declared_line_of_another_region_is_red():
    cfg = {"service_accounts": [{"name": "sweep-starter", "resource_roles": {"run_jobs": {
        "us-central1/nightly-sweep": ["run.jobsExecutor"]}}}]}
    out, exc, _ = _run(cfg, policies={"nightly-sweep": [_line(EXEC, _sa("sweep-starter"))]})
    assert exc is not None and "europe-west1/nightly-sweep" in str(exc.code), (exc, out)


def test_a_mark_in_the_middle_of_a_description_is_no_mark():
    out, exc, _ = _run(mode=True, accounts=[(STARTER, "was [project-owned] once")],
                       policies={"nightly-sweep": [_line(EXEC, _sa(STARTER))]})
    assert exc is not None, out


def test_every_finding_fails_the_run_and_is_named():
    out, exc, _ = _run(policies={"nightly-sweep": [_line(EXEC, "user:a@example.com")],
                                 "db-migrate": [_line(EXEC, "user:b@example.com")]})
    assert exc is not None and "user:a@" in str(exc.code) and "user:b@" in str(exc.code), (exc, out)
    assert "2 finding(s)" in out, out


def test_the_access_list_is_read_in_the_jobs_own_region():
    _out, _exc, seen = _run()
    reads = [a for a in seen if a[:3] == ["run", "jobs", "get-iam-policy"]]
    assert len(reads) == 2 and all(a[a.index("--region") + 1] == "europe-west1" for a in reads), reads


def test_a_binding_without_members_is_unreadable():
    out, exc, _ = _run(policies={"db-migrate": json.dumps({"bindings": [{"role": EXEC}]})})
    _fails(out, exc, "is not readable")


if __name__ == "__main__":
    runner(globals())
