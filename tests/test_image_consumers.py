"""`image_consumers`: the registry readers of a prod project are DERIVED from its consumers'
configs, never copied by hand (owner rulings 2026-12-09, Q1-Q4).

A prod config names the projects that run its images and the repositories they pull from:

    image_consumers:
      - project: stage                     # a folder under <config-root>/projects/
        repositories: [asia-southeast1/backend]

The engine reads `<config-root>/projects/stage/config.yaml` and derives, per repository, an
`artifactregistry.reader` grant for:
  - the consumer's Cloud Run service agent (`service-<number>@serverless-robot-prod`, the
    number read live; Cloud Run pulls the image);
  - every `deployed_by` deployer of a `<d>-run` SA (a deployer can roll a revision, and a roll
    re-reads the image);
  - every consumer SA whose `act_as` names a `<d>-run` SA (it deploys AS the runtime SA).
Derived members count as DECLARED foreign members: ensure binds them, and `--prune
foreign_members` keeps them. On this project's repositories prune also withdraws a consumer
identity that is no longer derived (no tombstone needed); a whole consumer is withdrawn with
`{project, revoke: true}`.
Run: python3 tests/test_image_consumers.py   (or: python3 -m pytest tests/ -q)
"""
import _no_cloud_cli  # noqa: F401  (no test starts a real cloud CLI; tests/_no_cloud_cli.py)
import json
import os
import sys

import yaml

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "engine"))
import core  # noqa: E402,F401
from providers import gcp as P  # noqa: E402
from test_foreign_members import (  # noqa: E402
    ALLOW, BACKEND, FRONTEND, READER, _ar_reads, _muts, _repo_path, _with_allow)
from test_repo_links import _run_mode  # noqa: E402

STAGE_NUM = "222"
STAGE_AGENT = f"serviceAccount:service-{STAGE_NUM}@serverless-robot-prod.iam.gserviceaccount.com"


def _sa(name):
    return f"serviceAccount:{name}@stage-proj.iam.gserviceaccount.com"


RELEASER, WEB_DEP, WORKER_DEP = _sa("github-releaser"), _sa("web-deployer"), _sa("worker-deployer")


def _stage_cfg(**over):
    """A consumer shaped like a real staging project: two runtime SAs with deployers, a releaser that
    acts as both, a runtime SA that acts as a NON-runtime SA, and SAs that deploy nothing."""
    cfg = {"project": {"gcp_id": "stage-proj"},
           "service_accounts": [
               {"name": "github-releaser", "act_as": ["web-run", "worker-run", "sweep-invoker"]},
               {"name": "github-cleaner", "roles": ["artifactregistry.repoAdmin"]},
               {"name": "web-run", "deployed_by": ["web-deployer"],
                "act_as": ["sweep-invoker"]},
               {"name": "worker-run", "deployed_by": ["worker-deployer"]},
               {"name": "sweep-invoker"},
               {"name": "old-run", "retire": True, "reason": "gone"},
           ]}
    cfg.update(over)
    return cfg


def _prod_cfg(repos=(BACKEND,), consumer="stage", extra_entry=None, foreign=None):
    entry = {"project": consumer, "repositories": list(repos)}
    entry.update(extra_entry or {})
    cfg = {"project": {"gcp_id": "p"},
           "service_accounts": [{"name": "keeper", "roles": ["run.developer"]}],
           "image_consumers": [entry]}
    if foreign is not None:
        cfg["foreign_members"] = foreign
    return cfg


TROUBLESHOOT = ["policy-intelligence", "troubleshoot-policy", "iam"]


def _reads_with_stage(base, access=None, seen=None):
    """access: {email: overallAccessState or a list of states, one per call} for the Policy
    Troubleshooter; a member not in it CAN_ACCESS. `seen` collects the troubleshooter calls."""
    access = dict(access or {})

    def reads(args):
        if args[:3] == ["projects", "describe", "stage-proj"]:
            return STAGE_NUM
        if args[:3] == TROUBLESHOOT:
            if seen is not None:
                seen.append(list(args))
            email = next(a.split("=", 1)[1] for a in args if a.startswith("--principal-email="))
            state = access.get(email, "CAN_ACCESS")
            if isinstance(state, list):
                state = state.pop(0) if len(state) > 1 else state[0]
            return "" if state is None else json.dumps({"overallAccessState": state})
        return base(args)
    return reads


def _run(kind, cfg, repos, stage=None, dry=False, project_bindings=(), access=None, seen=None,
         allow_extra=""):
    """Run the foreign_members handler/pruner with `stage` written as the consumer's config."""
    stage = _stage_cfg() if stage is None else stage
    P._READBACK_WAITS = (0, 0)

    def go():
        if stage is not False:
            d = os.path.join(os.environ["PROVISION_CONFIG_ROOT"], "projects", "stage")
            os.makedirs(d)
            with open(os.path.join(d, "config.yaml"), "w") as fh:
                yaml.safe_dump(stage, fh)
        reg = P.HANDLERS if kind == "ensure" else P.PRUNERS
        return _run_mode(reg["foreign_members"], cfg,
                         _reads_with_stage(_ar_reads(repos, project_bindings), access, seen), dry)
    return _with_allow(go, body=ALLOW + allow_extra)


def _bound(rec):
    return sorted(a.split("=", 1)[1] for c in _muts(rec, "add-iam-policy-binding")
                  for a in c if a.startswith("--member="))


# ── the derivation rule ─────────────────────────────────────────────────────────

def test_derives_agent_deployers_and_act_as_holders_of_run_sas():
    rec, out, msg = _run("ensure", _prod_cfg(), {BACKEND: []})
    assert msg is None, (msg, out)
    assert _bound(rec) == sorted([STAGE_AGENT, RELEASER, WEB_DEP, WORKER_DEP]), rec.calls
    for call in _muts(rec, "add-iam-policy-binding"):
        assert call[:4] == ["artifacts", "repositories", "add-iam-policy-binding",
                            _repo_path(BACKEND)], call
        assert f"--role={READER}" in call and "--condition=None" in call, call


def test_excludes_sas_that_deploy_no_runtime_sa():
    """github-cleaner deploys nothing; web-run acts as sweep-invoker, which is not a
    `<d>-run` SA; a retired SA is a tombstone."""
    rec, out, msg = _run("ensure", _prod_cfg(), {BACKEND: []})
    assert msg is None, (msg, out)
    bound = " ".join(_bound(rec))
    assert WEB_DEP in bound, bound          # positive control: the derivation did bind
    for name in ("github-cleaner", "web-run@", "sweep-invoker", "old-run"):
        assert name not in bound, (name, bound)


def test_every_listed_repository_gets_every_derived_reader():
    rec, out, msg = _run("ensure", _prod_cfg(repos=(BACKEND, FRONTEND)), {BACKEND: [], FRONTEND: []})
    assert msg is None, (msg, out)
    adds = _muts(rec, "add-iam-policy-binding")
    assert len(adds) == 8, adds
    assert sorted({c[3] for c in adds}) == sorted([_repo_path(BACKEND), _repo_path(FRONTEND)])


def test_idempotent_when_every_derived_reader_holds_the_repo():
    live = {BACKEND: [(READER, m) for m in (STAGE_AGENT, RELEASER, WEB_DEP, WORKER_DEP)]}
    rec, out, msg = _run("ensure", _prod_cfg(), live)
    assert msg is None and rec.calls == [], (msg, rec.calls)
    assert out.count(f"{READER} → ") == 4, out


def test_dry_run_names_every_derived_reader_and_mutates_nothing():
    rec, out, msg = _run("ensure", _prod_cfg(), {BACKEND: []}, dry=True)
    assert msg is None and rec.calls == [], (msg, rec.calls)
    would = [ln for ln in out.splitlines() if "would" in ln]
    assert len(would) == 4, out
    for m in (STAGE_AGENT, WEB_DEP, WORKER_DEP, RELEASER):
        assert any(m in ln for ln in would), (m, would)


def test_output_says_where_each_member_came_from():
    _rec, out, msg = _run("ensure", _prod_cfg(), {BACKEND: []}, dry=True)
    assert msg is None, msg
    assert "image_consumers: stage" in out and "derived 4 reader(s)" in out, out


def test_derived_and_hand_declared_members_together():
    other = "serviceAccount:someone@elsewhere.iam.gserviceaccount.com"
    cfg = _prod_cfg(foreign=[{"member": other, "roles": ["artifactregistry.reader"],
                              "reason": "unrelated"}])
    rec, out, msg = _run("ensure", cfg, {BACKEND: []})
    assert msg is None, (msg, out)
    assert other in _bound(rec) and STAGE_AGENT in _bound(rec), rec.calls


# ── loud failures ───────────────────────────────────────────────────────────────

def _refused(cfg, *needles, stage=None):
    rec, out, msg = _run("ensure", cfg, {BACKEND: []}, stage=stage)
    assert msg, f"expected a refusal, got none:\n{out}"
    for n in needles:
        assert n in msg, (n, msg)
    assert rec.calls == [], rec.calls


def test_a_missing_consumer_config_fails_loudly():
    _refused(_prod_cfg(), "image_consumers", "stage", "config.yaml", stage=False)


def test_a_hand_declared_member_that_is_also_derived_is_refused():
    """One source per grant: a hand entry for a derived member is the drift this replaces."""
    cfg = _prod_cfg(foreign=[{"member": RELEASER, "reason": "hand copy",
                              "resource_roles": {"artifact_repositories": {
                                  BACKEND: ["artifactregistry.reader"]}}}])
    _refused(cfg, RELEASER, "derived", "image_consumers")


def test_refuses_an_unknown_key_and_an_empty_repository_list():
    _refused(_prod_cfg(extra_entry={"roles": ["artifactregistry.writer"]}), "unknown key")
    _refused(_prod_cfg(repos=()), "repositories")


def test_refuses_a_repository_without_location():
    _refused(_prod_cfg(repos=("backend",)), "location")


def test_refuses_self_as_consumer():
    _refused(_prod_cfg(), "itself", stage=_stage_cfg(project={"gcp_id": "p"}))


def test_refuses_a_consumer_declared_twice():
    cfg = _prod_cfg()
    cfg["image_consumers"].append(dict(cfg["image_consumers"][0]))
    _refused(cfg, "twice")


def test_a_consumer_with_no_deployers_still_derives_its_agent():
    rec, out, msg = _run("ensure", _prod_cfg(), {BACKEND: []},
                         stage=_stage_cfg(service_accounts=[{"name": "github-cleaner"}]))
    assert msg is None, (msg, out)
    assert _bound(rec) == [STAGE_AGENT], rec.calls


# ── prune treats derived members as declared ────────────────────────────────────

def test_prune_keeps_every_derived_reader():
    live = {BACKEND: [(READER, m) for m in (STAGE_AGENT, RELEASER, WEB_DEP, WORKER_DEP)]}
    rec, out, msg = _run("prune", _prod_cfg(), live)
    assert msg is None, (msg, out)
    assert rec.calls == [], rec.calls
    assert "examined 1 repositories" in out, out          # positive control: the scan ran


def test_prune_removes_a_derived_members_grant_on_a_repo_no_longer_listed():
    live = {BACKEND: [(READER, WEB_DEP)], FRONTEND: [(READER, WEB_DEP)]}
    rec, out, msg = _run("prune", _prod_cfg(repos=(BACKEND,)), live)
    assert msg is None, (msg, out)
    removes = _muts(rec, "remove-iam-policy-binding")
    assert [c[3] for c in removes] == [_repo_path(FRONTEND)], removes
    assert f"--member={WEB_DEP}" in removes[0], removes


def test_prune_removes_a_derived_members_project_level_role():
    """The hand entries this replaces held a project-level reader once; a derived member is
    declared with no project roles, so prune removes one it still holds."""
    rec, out, msg = _run("prune", _prod_cfg(), {BACKEND: [(READER, STAGE_AGENT)]},
                         project_bindings=[(READER, [STAGE_AGENT], None)])
    assert msg is None, (msg, out)
    assert any(c[:2] == ["projects", "remove-iam-policy-binding"] and
               f"--member={STAGE_AGENT}" in c for c in rec.calls), rec.calls


def test_prune_withdraws_a_consumer_identity_that_is_no_longer_derived():
    """A deployer dropped from the consumer config is no longer derived, so it is no longer
    declared; without this rule its reader grant would be orphaned. The consumer project's
    identities on this project's repositories are owned by the derivation. Other members,
    and the consumer identities still derived, are kept."""
    gone = _sa("old-deployer")
    other = "serviceAccount:someone@elsewhere.iam.gserviceaccount.com"
    live = {BACKEND: [(READER, WEB_DEP), (READER, gone), (READER, other)],
            FRONTEND: [(READER, gone)]}
    rec, out, msg = _run("prune", _prod_cfg(), live)
    assert msg is None, (msg, out)
    removes = _muts(rec, "remove-iam-policy-binding")
    assert sorted(c[3] for c in removes) == sorted([_repo_path(BACKEND), _repo_path(FRONTEND)])
    assert all(f"--member={gone}" in c for c in removes), removes


def test_prune_leaves_a_consumers_undeclared_writer_alone():
    """Prune's reach is the PROJECT-WIDE list (the reader only): the writer a consumer identity
    holds on a repository, once it is no longer derived, is not declared and is not this prune's
    to remove. A hand-written writer line is withdrawn with `revoke: true`, as any other."""
    writer = "roles/artifactregistry.writer"
    gone = _sa("old-deployer")                  # a consumer identity, no longer derived
    other = "serviceAccount:someone@elsewhere.iam.gserviceaccount.com"
    live = {BACKEND: [(READER, WEB_DEP), (writer, gone), (writer, other)]}
    rec, out, msg = _run("prune", _prod_cfg(), live, allow_extra=writer + "\n")
    assert msg is None, (msg, out)
    assert rec.calls == [], rec.calls
    # control: the same identity's undeclared READER is withdrawn, so the writer is skipped on
    # purpose and not because nothing was looked at
    rec, out, msg = _run("prune", _prod_cfg(), {BACKEND: [(READER, gone), (writer, gone)]})
    removes = _muts(rec, "remove-iam-policy-binding")
    assert len(removes) == 1 and f"--role={READER}" in removes[0] and f"--member={gone}" in removes[0], removes


def test_prune_keeps_a_hand_declared_consumer_identity():
    smoke = _sa("github-smoke-reader")
    cfg = _prod_cfg(foreign=[{"member": smoke, "reason": "smoke reads digests",
                              "resource_roles": {"artifact_repositories": {
                                  BACKEND: ["artifactregistry.reader"]}}}])
    rec, out, msg = _run("prune", cfg, {BACKEND: [(READER, smoke)]})
    assert msg is None, (msg, out)
    assert rec.calls == [], rec.calls


def test_prune_keeps_a_conditional_grant_of_a_consumer_identity():
    gone = _sa("old-deployer")
    rec, out, msg = _run("prune", _prod_cfg(), {BACKEND: [(READER, gone, "request.time < x")]})
    assert msg is None, (msg, out)
    assert rec.calls == [], rec.calls
    assert "conditional" in out, out


def test_prune_never_touches_a_derived_members_unrelated_project_role():
    """A derived member is declared only for the image read; a project role it holds for some
    other reason (here storage.objectViewer, grantable) is not this block's to remove."""
    viewer = "roles/storage.objectViewer"
    rec, out, msg = _run("prune", _prod_cfg(), {BACKEND: [(READER, STAGE_AGENT)]},
                         project_bindings=[(viewer, [STAGE_AGENT], None)],
                         allow_extra=viewer + "\n")
    assert msg is None, (msg, out)
    assert not _muts(rec, "remove-iam-policy-binding"), rec.calls
    assert not core.STRAY, core.STRAY


def test_prune_keeps_a_derived_identitys_project_wide_writer():
    """The project-level prune uses the project-wide list (the reader only): a derived identity's
    project-wide writer is kept, as in v1.18.0. A prune on the wider repository set would remove it."""
    writer = "roles/artifactregistry.writer"
    rec, out, msg = _run("prune", _prod_cfg(), {BACKEND: [(READER, STAGE_AGENT)]},
                         project_bindings=[(writer, [STAGE_AGENT], None)],
                         allow_extra=writer + "\n")
    assert msg is None, (msg, out)
    assert not _muts(rec, "remove-iam-policy-binding"), rec.calls
    assert not core.STRAY, core.STRAY
    assert "kept" in out and writer in out, out


def test_consumer_tombstone_binds_nothing_and_prune_withdraws_every_consumer_grant():
    cfg = _prod_cfg(repos=(), extra_entry={"revoke": True})
    del cfg["image_consumers"][0]["repositories"]
    rec, out, msg = _run("ensure", cfg, {BACKEND: []})
    assert msg is None and rec.calls == [], (msg, rec.calls)
    other = "serviceAccount:someone@elsewhere.iam.gserviceaccount.com"
    live = {BACKEND: [(READER, WEB_DEP), (READER, STAGE_AGENT), (READER, other)],
            FRONTEND: [(READER, RELEASER)]}
    rec, out, msg = _run("prune", cfg, live)
    assert msg is None, (msg, out)
    gone = sorted(a.split("=", 1)[1] for c in _muts(rec, "remove-iam-policy-binding")
                  for a in c if a.startswith("--member="))
    assert gone == sorted([WEB_DEP, STAGE_AGENT, RELEASER]), rec.calls


def test_consumer_tombstone_refuses_repositories():
    _refused(_prod_cfg(extra_entry={"revoke": True}), "revoke", "repositories")


def test_a_consumer_with_targets_and_no_kind_is_a_gcp_target():
    stage = {"targets": [{"project": {"gcp_id": "stage-proj"},
                          "service_accounts": _stage_cfg()["service_accounts"]}]}
    rec, out, msg = _run("ensure", _prod_cfg(), {BACKEND: []}, stage=stage)
    assert msg is None, (msg, out)
    assert WEB_DEP in _bound(rec), rec.calls


def test_a_malformed_consumer_sa_error_names_image_consumers():
    stage = _stage_cfg(service_accounts=[{"name": "web-run", "deployed_by": ["someone-else"]}])
    _refused(_prod_cfg(), "image_consumers: stage", "deployed_by", stage=stage)


# ── read-back (owner Q3): effective access, per derived principal, after an apply ──────────────

def _email(member):
    return member.split(":", 1)[1]


def test_readback_after_apply_prints_n_of_n_and_checks_every_derived_principal():
    seen = []
    rec, out, msg = _run("ensure", _prod_cfg(), {BACKEND: []}, seen=seen)
    assert msg is None, (msg, out)
    assert "read-back asia-southeast1/backend: 4 of 4 principals can read" in out, out
    assert sorted(next(a for a in c if a.startswith("--principal-email=")) for c in seen) == \
        sorted(f"--principal-email={_email(m)}"
               for m in (STAGE_AGENT, RELEASER, WEB_DEP, WORKER_DEP)), seen
    for call in seen:
        assert call[3] == f"//artifactregistry.googleapis.com/{_repo_path(BACKEND)}", call
        assert "--permission=artifactregistry.repositories.downloadArtifacts" in call, call
        assert "--quiet" in call, call                 # never an interactive enable-API prompt


def test_readback_fails_the_run_when_one_principal_cannot_read():
    rec, out, msg = _run("ensure", _prod_cfg(), {BACKEND: []},
                         access={_email(WORKER_DEP): "CANNOT_ACCESS"})
    assert msg and "3 of 4" in msg and _email(WORKER_DEP) in msg, (msg, out)


def test_readback_unknown_or_unreadable_is_cannot_verify_never_a_pass():
    for state in ("UNKNOWN_INFO", "UNKNOWN_CONDITIONAL", None):
        _rec, out, msg = _run("ensure", _prod_cfg(), {BACKEND: []},
                              access={_email(RELEASER): state})
        assert msg and "CANNOT-VERIFY" in msg and _email(RELEASER) in msg, (state, msg, out)


def test_readback_retries_a_fresh_grant_that_has_not_propagated():
    rec, out, msg = _run("ensure", _prod_cfg(), {BACKEND: []},
                         access={_email(WEB_DEP): ["CANNOT_ACCESS", "CAN_ACCESS"]})
    assert msg is None, (msg, out)
    assert "4 of 4" in out, out


def test_readback_does_not_run_in_dry_run():
    seen = []
    _rec, out, msg = _run("ensure", _prod_cfg(), {BACKEND: []}, dry=True, seen=seen)
    assert msg is None and seen == [], (msg, seen)
    assert "read-back" in out and "skipped" in out, out


def test_readback_sends_no_quota_project_header():
    """--billing-project needs serviceusage.services.use, which the provisioner does not hold;
    the call bills the caller's home project instead, like the other host-billed reads."""
    seen = []
    _rec, out, msg = _run("ensure", _prod_cfg(), {BACKEND: []}, seen=seen)
    assert msg is None, (msg, out)
    assert seen and not any(a.startswith("--billing-project") for c in seen for a in c), seen


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for fn in fns:
        try:
            fn()
            print(f"PASS {fn.__name__}")
        except AssertionError as e:
            failed += 1
            print(f"FAIL {fn.__name__}: {e}")
        except BaseException as e:
            failed += 1
            print(f"ERROR {fn.__name__}: {type(e).__name__}: {e}")
    print(f"\n{len(fns)-failed}/{len(fns)} passed")
    sys.exit(1 if failed else 0)
