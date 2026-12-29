"""`project.account_set_roles`: a project role for every service account of a project.
Run: python3 tests/test_account_set_roles.py"""
import _no_cloud_cli  # noqa: F401  (no test starts a real cloud CLI; tests/_no_cloud_cli.py)
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _retire_fakes import (P, PROJECT, call, config_root, core, email, install,  # noqa: E402
                           model_gout, runner)

import provision  # noqa: E402

SET = "principalSet://cloudresourcemanager.googleapis.com/projects/{}/type/ServiceAccount"
MEMBER = SET.format(123)
R1, R2, R3 = "roles/logging.logWriter", "roles/cloudtrace.agent", "roles/monitoring.metricWriter"
ODD = "roles/owner"


def _root(cfg=None, allow=(R1, R2, R3), set_allow=(R1, R2, R3, ODD)):
    root = config_root(allow=list(allow), cfg=cfg)
    if set_allow is not None:
        with open(os.path.join(root, "bootstrap", "account-set-grantable-roles.txt"), "w") as fh:
            fh.write("# account-set allow-list\n" + "".join(r + "  # why\n" for r in set_allow))
    return root


def _cfg(roles=None, mode=False, **extra):
    project = {"gcp_id": PROJECT, "github_org": "o"}
    if roles is not None:
        project["account_set_roles"] = roles
    if mode:
        project["accounts"] = "project-owned"
    return {"project": project, **extra}


def _setup(held=(), dry=True):
    """held: [(role, member, condition expression|None)] on the project policy."""
    reads = []
    inner = model_gout()

    def gout(args, project=None):
        reads.append(list(args))
        if args[:2] == ["projects", "get-iam-policy"] and "--format=json" in args:
            out = [{"role": "roles/owner", "members": ["user:owner@example.com"]}]
            for role, member, cond in held:
                out.append({"role": role, "members": [member],
                            **({"condition": {"title": "t", "expression": cond}} if cond else {})})
            return json.dumps({"bindings": out})
        return inner(args, project)

    P._PROJECT_NUMBERS.clear()
    getattr(P, "_PLANNED_REMOVALS", set()).clear()
    return install(gout, dry), reads


def test_marker_constant_exists():
    assert P.ACCOUNT_SET_ROLES == "account_set_roles"


def test_set_member_is_built_from_the_project_number():
    _rec, reads = _setup()
    assert P._account_set_member(PROJECT) == MEMBER and MEMBER.endswith("/projects/123/type/ServiceAccount")
    assert [a[:2] for a in reads] == [["projects", "describe"]], reads


def test_missing_role_is_would_bind_once_per_role():
    _root()
    rec, _ = _setup()
    out, exc, _ = call(P.ensure_service_accounts, _cfg([R1, "cloudtrace.agent"]), PROJECT)
    assert exc is None, exc
    assert out.count("~ would bind") == 2, out
    assert core.MUTATIONS == 2 and rec.calls == []


def test_apply_binds_one_role_per_call_with_condition_none():
    _root()
    rec, _ = _setup(dry=False)
    out, exc, _ = call(P.ensure_service_accounts, _cfg([R1, R2]), PROJECT)
    assert exc is None, exc
    assert rec.calls == [["projects", "add-iam-policy-binding", PROJECT, f"--member={MEMBER}",
                          f"--role={r}", "--condition=None"] for r in (R1, R2)], rec.calls


def test_held_role_is_ok_and_idempotent():
    _root()
    rec, _ = _setup(held=[(R1, MEMBER, None), (R2, MEMBER, None)])
    out, exc, _ = call(P.ensure_service_accounts, _cfg([R1, R2]), PROJECT)
    assert exc is None and "would" not in out and rec.calls == [] and core.MUTATIONS == 0, out
    assert f"account set: {R1}" in out


def test_conditional_hold_is_bound_again_unconditionally():
    _root()
    _setup(held=[(R1, MEMBER, "x")])
    out, exc, _ = call(P.ensure_service_accounts, _cfg([R1]), PROJECT)
    assert exc is None and out.count("~ would bind") == 1, out


def test_prune_removes_an_undeclared_grantable_set_role():
    _root()
    held = [(R1, MEMBER, None), (R2, MEMBER, None)]
    _setup(held=held)
    out, exc, _ = call(P.prune_service_accounts, _cfg([R1]), PROJECT)
    assert exc is None and out.count("~ would unbind") == 1 and R2 in out, out
    assert P._PLANNED_REMOVALS == {(MEMBER, R2)}
    rec, _ = _setup(held=held, dry=False)
    call(P.prune_service_accounts, _cfg([R1]), PROJECT)
    assert rec.calls == [["projects", "remove-iam-policy-binding", PROJECT, f"--member={MEMBER}",
                          f"--role={R2}", "--condition=None"]], rec.calls


def test_prune_reports_an_ungrantable_set_role_as_stray():
    _root()
    rec, _ = _setup(held=[(ODD, MEMBER, None), (R2, MEMBER, "x")], dry=False)
    out, exc, _ = call(P.prune_service_accounts, _cfg([]), PROJECT)
    assert exc is None and rec.calls == [], (out, rec.calls)
    assert core.STRAY == [f"account set: {ODD}"], core.STRAY
    assert f"account set: conditional binding {R2} not engine-owned, kept" in out, out


def test_empty_list_prunes_every_set_role():
    _root()
    _setup(held=[(R1, MEMBER, None), (R2, MEMBER, None), (R3, SET.format(999), None)])
    out, exc, _ = call(P.prune_service_accounts, _cfg([]), PROJECT)
    assert exc is None and out.count("~ would unbind") == 2 and R3 not in out, out


def test_without_the_key_the_set_is_never_read_or_touched():
    _root()
    rec, reads = _setup(held=[(R1, MEMBER, None)])
    out = ""
    for fn in (P.ensure_service_accounts, P.prune_service_accounts, P.report_service_accounts):
        text, exc, _ = call(fn, _cfg(), PROJECT)
        assert exc is None, exc
        out += text
    assert not [a for a in reads if a[:2] == ["projects", "get-iam-policy"]], reads
    assert rec.calls == [] and "account set" not in out and "principalSet" not in out, out


def test_audit_is_quiet_for_a_declared_set_role():
    _root()
    _setup(held=[(R1, MEMBER, None)])
    out, exc, _ = call(P.audit_service_accounts, _cfg([R1]), PROJECT)
    assert exc is None, (exc, out)
    assert "sa_audit: listed 0 live service account(s), 0 project-role finding(s), 0 orphan(s)" in out, out


def test_audit_flags_an_undeclared_set_role():
    _root(cfg=_cfg([R1]))
    _setup(held=[(R1, MEMBER, None), (R2, MEMBER, None)])
    want = (f"project-made SA {MEMBER} holds project role {R2}, which no config grants: remove it; a "
            f"project-made account may hold no project role")
    out, exc, _ = call(P.report_service_accounts, _cfg([R1]), PROJECT)
    assert exc is None and want in out and f"holds project role {R1}" not in out, out
    out, exc, _ = call(provision.run, "k", prune=True, only="sa_audit")
    assert exc is not None and want in str(exc.code), (exc, out)


def test_audit_flags_another_projects_set_whatever_the_role():
    _root()
    _setup(held=[(R1, SET.format(999), None)])
    out, exc, _ = call(P.audit_service_accounts, _cfg([R1]), PROJECT)
    assert exc is not None and SET.format(999) in str(exc.code), (exc, out)


def test_audit_flags_a_declared_role_held_under_a_condition():
    _root()
    _setup(held=[(R1, MEMBER, "x")])
    out, exc, _ = call(P.audit_service_accounts, _cfg([R1]), PROJECT)
    assert exc is not None and f"holds project role {R1}" in str(exc.code), (exc, out)


def test_empty_list_still_audits_the_set():
    _root(cfg=_cfg([]))
    _setup(held=[(R1, MEMBER, None)])
    out, exc, _ = call(provision.run, "k", prune=True, only="sa_audit")
    assert exc is not None and exc.code != 0 and MEMBER in str(exc.code), (exc, out)


def _refusal(roles, text, set_allow=(R1, R2, ODD), allow=(R1, R2)):
    root = _root(allow=allow, set_allow=set_allow)
    rec, reads = _setup()
    out, exc, _ = call(P.validate, _cfg(roles))
    assert exc is not None and exc.code == text.format(path=os.path.join(
        root, "bootstrap", "account-set-grantable-roles.txt")), (exc, out)
    assert reads == [] and rec.calls == []


def test_each_refusal():
    for bad in ("x", [R1, R1], [""], [1], None):
        _refusal_value(bad)
    _refusal(["capability:deploy"], "project.account_set_roles: 'capability:deploy' is a capability; name each role")
    _refusal([R1], "{path} not found: project.account_set_roles needs the config root's "
             "account-set-grantable-roles.txt (set --config-root / $PROVISION_CONFIG_ROOT)", set_allow=None)
    _refusal([R3], f"project.account_set_roles: {R3} is not in bootstrap/account-set-grantable-roles.txt")
    _refusal([ODD], f"project.account_set_roles: {ODD} is not in bootstrap/grantable-roles.txt, so the "
             f"provisioner could not bind it")


def _refusal_value(bad):
    _root()
    rec, reads = _setup()
    cfg = _cfg()
    cfg["project"]["account_set_roles"] = bad
    out, exc, _ = call(P.validate, cfg)
    assert exc is not None and exc.code == (f"project.account_set_roles must be a list of unique role "
                                            f"names, got {bad!r}"), (bad, exc, out)
    assert reads == [] and rec.calls == []


def test_the_key_beside_targets_is_refused():
    config_root(cfg={"project": {"account_set_roles": [R1]}, "targets": [{"project": {"gcp_id": "p"}}]})
    rec, reads = _setup()
    out, exc, _ = call(provision.run, "k")
    assert exc is not None and exc.code == ("project.account_set_roles is set at the top of a config with "
                                            "targets:, where it is not read. Set it under project: of each "
                                            "target."), (exc, out)
    assert reads == [] and rec.calls == []


def test_a_custom_set_role_that_does_not_exist_fails_the_plan():
    role = "organizations/123456789012/roles/gone"
    _root()
    rec, _ = _setup()
    P._ROLE_STATE[role] = False
    try:
        out, exc, _ = call(P.ensure_service_accounts, _cfg([role]), PROJECT)
    finally:
        P._ROLE_STATE.pop(role)
    assert exc is not None and "does not exist" in str(exc.code) and rec.calls == [], (exc, out)


if __name__ == "__main__":
    runner(globals())
