"""In the project-owned mode, `--prune` removes the direct project roles of project-made accounts, and a
dry run's audit leaves out what the same run removes. Run: python3 tests/test_project_made_prune.py"""
import _no_cloud_cli  # noqa: F401  (no test starts a real cloud CLI; tests/_no_cloud_cli.py)
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _retire_fakes import (P, PROJECT, call, config_root, core, email, install,  # noqa: E402
                           model_gout, runner)

import provision  # noqa: E402

DEP, TESTER, DECL, ORPHAN = "payments-api-deployer", "payments-api-tester", "keeper", "stranger"
ROLE, ODD = "roles/run.developer", "roles/owner"
MARK = "[project-owned] Account"


def _cfg(mode=True):
    project = {"gcp_id": PROJECT, "github_org": "o"}
    if mode:
        project["accounts"] = "project-owned"
    return {"project": project, "service_accounts": [{"name": DECL, "roles": ["run.developer"]}]}


def _setup(held=(), dry=True, policy=None, live=(DEP, TESTER, DECL)):
    """held: [(account name, role, condition expression|None)]."""
    reads = []
    marked = {n: MARK for n in (DEP, TESTER) if n in live}
    roles = {}
    for name, role, cond in held:
        if not cond:
            roles.setdefault(name, []).append(role)
    inner = model_gout(live=list(live), roles=roles, descriptions=marked)

    def gout(args, project=None):
        reads.append(list(args))
        if args[:2] == ["projects", "get-iam-policy"] and "--format=json" in args:
            if policy is not None:
                return policy
            out = [{"role": "roles/owner", "members": ["user:owner@example.com"]}]
            for name, role, cond in held:
                out.append({"role": role, "members": [f"serviceAccount:{email(name)}"],
                            **({"condition": {"title": "t", "expression": cond}} if cond else {})})
            return json.dumps({"bindings": out})
        return inner(args, project)

    P._PLANNED_REMOVALS.clear()
    return install(gout, dry), reads


def _root(cfg=None):
    return config_root(allow=[ROLE], cfg=cfg if cfg is not None else _cfg())


def _removes(rec):
    return [a for a in rec.calls if "remove-iam-policy-binding" in a]


def _run(**kw):
    return call(provision.run, "k", prune=True, **kw)


def test_removes_a_grantable_unconditional_role_of_a_marked_undeclared_account():
    _root()
    _setup(held=[(DEP, ROLE, None)])
    out, exc, _ = call(P.prune_service_accounts, _cfg(), PROJECT)
    assert exc is None and out.count("~ would unbind") == 1 and f"{DEP} (project-made)" in out, (exc, out)
    rec, _ = _setup(held=[(DEP, ROLE, None)], dry=False)
    call(P.prune_service_accounts, _cfg(), PROJECT)
    assert _removes(rec) == [["projects", "remove-iam-policy-binding", PROJECT,
                              f"--member=serviceAccount:{email(DEP)}", f"--role={ROLE}",
                              "--condition=None"]], rec.calls


def test_keeps_roles_of_declared_and_unmarked_accounts():
    _root()
    rec, _ = _setup(held=[(DECL, ROLE, None), (ORPHAN, ROLE, None)], dry=False,
                    live=(DEP, TESTER, DECL, ORPHAN))
    out, exc, _ = call(P.prune_service_accounts, _cfg(), PROJECT)
    assert exc is None and _removes(rec) == [], (out, rec.calls)


def test_ungrantable_role_is_stray_not_planned():
    _root()
    rec, _ = _setup(held=[(DEP, ODD, None)], dry=False)
    out, exc, _ = call(P.prune_service_accounts, _cfg(), PROJECT)
    assert exc is None and _removes(rec) == [] and core.STRAY == [f"{DEP} (project-made): {ODD}"], (out, core.STRAY)
    _setup(held=[(DEP, ODD, None)])
    out, exc, _ = _run(only="service_accounts")
    assert exc is not None and "prune found 1 stray role(s)" in str(exc.code), (exc, out)


def test_conditional_role_is_kept_and_still_a_finding():
    _root()
    rec, _ = _setup(held=[(DEP, ROLE, "x")])
    out, exc, _ = _run()
    assert f"{DEP} (project-made): conditional binding {ROLE} (t) not engine-owned, kept" in out, out
    assert _removes(rec) == [] and exc is not None and DEP in str(exc.code), (exc, out)


def test_a_role_held_both_ways_stays_a_finding_in_a_dry_run():
    _root()
    _setup(held=[(DEP, ROLE, None), (DEP, ROLE, "x")])
    out, exc, _ = _run()
    assert exc is not None and DEP in str(exc.code), (exc, out)


def test_mode_off_does_nothing():
    _root(_cfg(mode=False))
    rec, reads = _setup(held=[(DEP, ROLE, None)])
    out, exc, _ = call(P.prune_service_accounts, _cfg(mode=False), PROJECT)
    assert exc is None and "project-made" not in out and rec.calls == [], out
    # the one JSON policy read is the declared account's own (no extra one for project-made accounts)
    assert len([a for a in reads if a[:2] == ["projects", "get-iam-policy"]]) == 1, reads
    assert not [a for a in reads if a[:3] == ["iam", "service-accounts", "list"]], reads


def test_clean_fixture_plans_zero_removals():
    _root()
    rec, _ = _setup()
    out, exc, _ = call(P.prune_service_accounts, _cfg(), PROJECT)
    assert exc is None and "project-made (2): no project roles" in out, (exc, out)
    assert core.MUTATIONS == 0 and rec.calls == []


def test_dry_run_audit_leaves_out_planned_removals_and_says_so():
    _root()
    _setup(held=[(DEP, ROLE, None)])
    out, exc, _ = _run()
    assert exc is None, (exc, out)
    assert f"dry run: not counted, the prune above removes them when applied: {email(DEP)} {ROLE}" in out, out
    assert "0 project-role finding(s)" in out, out


def test_dry_run_audit_still_fails_on_what_the_prune_does_not_remove():
    _root()
    _setup(held=[(DEP, ROLE, None), (TESTER, ROLE, "x")])
    out, exc, _ = _run()
    assert exc is not None and TESTER in str(exc.code) and DEP not in str(exc.code), (exc, out)


def test_apply_audit_leaves_nothing_out():
    _root()
    rec, _ = _setup(held=[(DEP, ROLE, None)], dry=False)    # the stub keeps the role after the remove
    out, exc, _ = _run(apply=True)
    assert _removes(rec) and exc is not None and DEP in str(exc.code) and "not counted" not in out, (exc, out)


def test_only_sa_audit_leaves_nothing_out():
    _root()
    _setup(held=[(DEP, ROLE, None)])
    out, exc, _ = _run(only="sa_audit")
    assert exc is not None and DEP in str(exc.code) and "not counted" not in out, (exc, out)


def test_unreadable_project_policy_fails_the_prune():
    _root()
    rec, _ = _setup(policy="{}", dry=False)
    out, exc, _ = call(P.prune_service_accounts, _cfg(), PROJECT)
    assert exc is not None and exc.code == "prune service_accounts: the project policy of p could not be read", (
        exc, out)
    assert rec.calls == []


def test_an_apply_prune_plans_nothing_for_the_audit():
    _root()
    _setup(held=[(DEP, ROLE, None)], dry=False)
    call(P.prune_service_accounts, _cfg(), PROJECT)
    assert P._PLANNED_REMOVALS == set(), P._PLANNED_REMOVALS


def test_an_apply_audit_ignores_planned_removals():
    _root()
    _setup(held=[(DEP, ROLE, None)], dry=False)
    P._PLANNED_REMOVALS.add((email(DEP), ROLE))
    out, exc, _ = call(P.audit_service_accounts, _cfg(), PROJECT)
    assert exc is not None and DEP in str(exc.code), (exc, out)
    P._PLANNED_REMOVALS.clear()


def test_each_prune_starts_with_no_planned_removals():
    _root()
    _setup()
    P._PLANNED_REMOVALS.add(("stale@p", ROLE))
    call(P.prune_service_accounts, _cfg(), PROJECT)
    assert P._PLANNED_REMOVALS == set(), P._PLANNED_REMOVALS


def test_the_provisioner_is_never_a_project_made_account():
    _root()
    cfg = {**_cfg(), "provisioner": {"service_account": email("prov")}}
    inner_rec, _ = _setup(held=[("prov", ROLE, None)], dry=False, live=(DEP, TESTER, DECL, "prov"))
    base = P.gout
    P.gout = lambda args, project=None: (
        json.dumps([{"email": email("prov"), "description": MARK}])
        if args[:3] == ["iam", "service-accounts", "list"] else base(args, project))
    out, exc, _ = call(P.prune_service_accounts, cfg, PROJECT)
    assert exc is None and _removes(inner_rec) == [], (exc, out, inner_rec.calls)


if __name__ == "__main__":
    runner(globals())
