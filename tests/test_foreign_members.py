"""`foreign_members`: a PROJECT role for a service account that lives in ANOTHER project.

Every member the engine built before this was `serviceAccount:<name>@<this project>`, so one
project could not grant a role to another project's identity. The first need: a staging
project's Cloud Run service agent must pull images from the prod project's registry (staging
runs prod's exact image digests). That is one project-level `artifactregistry.reader` on the
prod project for a member the prod config does not own.

Narrow by construction, and each rule is checked at PLAN time:
  - `serviceAccount:` members only (a human gets SA-scoped grants via `principals:`);
  - never this project's own SAs (declare those under `service_accounts:`);
  - every role in the config root's grantable-roles.txt (the same list IAM enforces), no
    capabilities;
  - a non-empty `reason` (a cross-project grant is invisible from the member's own project).
Ensure writes unconditional bindings, one role per call. Prune removes only an unconditional
role a DECLARED foreign member holds and the config no longer lists.
Run: python3 tests/test_foreign_members.py   (or: python3 -m pytest tests/ -q)
"""
import _no_cloud_cli  # noqa: F401  (no test starts a real cloud CLI; tests/_no_cloud_cli.py)
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "engine"))
import core  # noqa: E402,F401
from providers import gcp as P  # noqa: E402
from test_repo_links import _run_mode  # noqa: E402

_REAL_GOUT_STRICT = P.gout_strict   # Recorder.install() replaces it; captured at import
AGENT = "serviceAccount:service-111@serverless-robot-prod.iam.gserviceaccount.com"
OTHER = "serviceAccount:someone@elsewhere.iam.gserviceaccount.com"
READER = "roles/artifactregistry.reader"
WRITER = "roles/artifactregistry.writer"
ALLOW = "roles/artifactregistry.reader\nroles/run.developer\nroles/monitoring.viewer\n"


def _cfg(member=AGENT, roles=("artifactregistry.reader",), reason="staging pulls prod images",
         extra=None):
    entry = {"member": member, "roles": list(roles)}
    if reason is not None:
        entry["reason"] = reason
    entry.update(extra or {})
    return {"service_accounts": [{"name": "keeper", "roles": ["run.developer"]}],
            "foreign_members": [entry]}


NUM = "999"                          # this project's number, as `projects describe` reports it
NARROW = {READER, "roles/monitoring.viewer"}   # the engine's foreign list, widened for tests


def _reads(bindings):
    """bindings: [(role, [members], condition-or-None), ...] -> the project's JSON policy."""
    P._PROJECT_NUMBERS.clear()
    pol = {"bindings": [dict({"role": r, "members": m}, **({"condition": c} if c else {}))
                        for r, m, c in bindings]}

    def reads(args):
        if args[:2] == ["projects", "get-iam-policy"] and "--format=json" in args:
            return json.dumps(pol)
        if args[:2] == ["projects", "describe"]:
            return NUM
        if "describe" in args:
            return "exists"
        return ""
    return reads


def _with_allow(fn, body=ALLOW, narrow=NARROW):
    prev = os.environ.get("PROVISION_CONFIG_ROOT")
    real_narrow = P.foreign_grantable_roles
    with tempfile.TemporaryDirectory() as tmp:
        os.makedirs(os.path.join(tmp, "bootstrap"))
        with open(os.path.join(tmp, "bootstrap", "grantable-roles.txt"), "w") as fh:
            fh.write(body)
        os.environ["PROVISION_CONFIG_ROOT"] = tmp
        P.foreign_grantable_roles = lambda: set(narrow)
        core.STRAY = []
        try:
            return fn()
        finally:
            P.foreign_grantable_roles = real_narrow
            if prev is None:
                os.environ.pop("PROVISION_CONFIG_ROOT", None)
            else:
                os.environ["PROVISION_CONFIG_ROOT"] = prev


def _ensure(cfg, bindings, dry=False):
    return _with_allow(lambda: _run_mode(P.HANDLERS["foreign_members"], cfg, _reads(bindings), dry))


def _prune(cfg, bindings, dry=False):
    return _with_allow(lambda: _run_mode(P.PRUNERS["foreign_members"], cfg, _reads(bindings), dry))


def _muts(rec, verb):
    return [c for c in rec.calls if verb in c]


# ── registry ──────────────────────────────────────────────────────────────────

def test_registered_as_handler_and_pruner_before_the_audits():
    keys = list(P.HANDLERS)
    assert "foreign_members" in keys and "foreign_members" in P.PRUNERS
    assert keys.index("foreign_members") < keys.index("sa_audit")


# ── ensure ────────────────────────────────────────────────────────────────────

def test_binds_a_missing_role_unconditionally_one_role_per_call():
    cfg = _cfg(roles=("artifactregistry.reader", "monitoring.viewer"))
    rec, out, msg = _ensure(cfg, [])
    assert msg is None, (msg, out)
    adds = _muts(rec, "add-iam-policy-binding")
    assert len(adds) == 2, rec.calls
    for call in adds:
        assert call[:3] == ["projects", "add-iam-policy-binding", "p"], call
        assert f"--member={AGENT}" in call and "--condition=None" in call, call
        assert sum(a.startswith("--role=") for a in call) == 1, call
    assert {a for c in adds for a in c if a.startswith("--role=")} == {
        f"--role={READER}", "--role=roles/monitoring.viewer"}


def test_idempotent_when_held_unconditionally():
    rec, out, msg = _ensure(_cfg(), [(READER, [AGENT], None)])
    assert msg is None, (msg, out)
    assert rec.calls == [], rec.calls
    assert READER in out and AGENT in out


def test_a_conditional_binding_does_not_count_as_held():
    cond = {"title": "narrow", "expression": "resource.name.startsWith('x')"}
    rec, _out, msg = _ensure(_cfg(), [(READER, [AGENT], cond)])
    assert msg is None
    assert len(_muts(rec, "add-iam-policy-binding")) == 1, rec.calls


def test_dry_run_plans_and_mutates_nothing():
    rec, out, msg = _ensure(_cfg(), [], dry=True)
    assert msg is None
    assert rec.calls == []
    assert "would" in out and READER in out and AGENT in out


def test_no_block_is_a_skip():
    rec, out, msg = _with_allow(lambda: _run_mode(
        P.HANDLERS["foreign_members"], {"service_accounts": []}, _reads([]), False))
    assert msg is None and rec.calls == [] and "no foreign members declared" in out


# ── plan-time refusals ────────────────────────────────────────────────────────

def _refused(cfg, *needles):
    rec, out, msg = _ensure(cfg, [])
    assert msg is not None, f"expected a loud exit:\n{out}"
    for n in needles:
        assert n in msg, (n, msg)
    assert rec.calls == [], rec.calls


def test_refuses_a_human_member():
    _refused(_cfg(member="user:someone@example.com"), "serviceAccount:", "principals")


def test_refuses_a_bare_member():
    _refused(_cfg(member="someone@elsewhere.iam.gserviceaccount.com"), "serviceAccount:")


def test_refuses_this_projects_own_service_account():
    _refused(_cfg(member="serviceAccount:keeper@p.iam.gserviceaccount.com"), "service_accounts")


def test_refuses_every_other_identity_of_this_project():
    """Default compute (its auto-granted editor would become a permanent stray), App Engine,
    this project's own Google agents, and the provisioner (prune_provisioner would fight it)."""
    for email, needle in (
            (f"{NUM}-compute@developer.gserviceaccount.com", "default compute"),
            ("p@appspot.gserviceaccount.com", "App Engine"),
            (f"service-{NUM}@serverless-robot-prod.iam.gserviceaccount.com", "service agents"),
            (f"{NUM}@cloudbuild.gserviceaccount.com", "service agents"),
            ("infra-provisioner@p.iam.gserviceaccount.com", "own service accounts")):
        _refused(_cfg(member=f"serviceAccount:{email}"), needle)
    fleet = _cfg(member="serviceAccount:fleet@host.iam.gserviceaccount.com")
    fleet["provisioner"] = {"service_account": "fleet@host.iam.gserviceaccount.com"}
    _refused(fleet, "provisioner")


def test_refuses_a_malformed_member():
    for m in ("serviceAccount:", "serviceAccount:no-domain", "serviceAccount:a b@x.com"):
        _refused(_cfg(member=m), "well-formed")


def test_refuses_a_role_outside_the_foreign_list_even_if_project_grantable():
    _refused(_cfg(roles=("run.developer",)), "roles/run.developer", "foreign-grantable-roles.txt")


def test_engine_foreign_list_is_seeded_with_exactly_image_read():
    """Widening this file is the risk surface: it starts at the one known need."""
    assert P.foreign_grantable_roles() == {READER}
    # the repository-only set adds the one writer line, and nothing else
    assert P.foreign_repository_roles() == {READER, WRITER}


def test_refuses_a_missing_or_empty_reason():
    _refused(_cfg(reason=None), "reason")
    _refused(_cfg(reason="  "), "reason")


def test_refuses_a_role_outside_the_grantable_list():
    _refused(_cfg(roles=("owner",)), "roles/owner", "grantable-roles.txt")


def test_refuses_a_capability():
    _refused(_cfg(roles=("capability:observability-read",)), "capability")


def test_refuses_an_empty_role_list():
    _refused(_cfg(roles=()), "roles")


def test_refuses_an_unknown_key():
    _refused(_cfg(extra={"condition": {"title": "x"}}), "condition")


def test_refuses_a_member_declared_twice():
    cfg = _cfg()
    cfg["foreign_members"].append(dict(cfg["foreign_members"][0]))
    _refused(cfg, "twice")


# ── prune ─────────────────────────────────────────────────────────────────────

def test_prune_removes_an_undeclared_role_of_a_declared_member_only():
    live = [(READER, [AGENT, OTHER], None),
            ("roles/run.developer", [AGENT, OTHER], None)]
    rec, out, msg = _prune(_cfg(), live)
    assert msg is None, (msg, out)
    rms = _muts(rec, "remove-iam-policy-binding")
    assert len(rms) == 1, rec.calls
    assert f"--member={AGENT}" in rms[0] and "--role=roles/run.developer" in rms[0]
    assert "--condition=None" in rms[0]


def test_prune_keeps_conditional_bindings_and_strays_it_cannot_remove():
    cond = {"title": "narrow", "expression": "true"}
    live = [(READER, [AGENT], None),
            ("roles/monitoring.viewer", [AGENT], cond),
            ("roles/owner", [AGENT], None)]
    def run():
        got = _run_mode(P.PRUNERS["foreign_members"], _cfg(), _reads(live), False)
        return got + (list(core.STRAY),)
    rec, out, msg, stray = _with_allow(run)
    assert _muts(rec, "remove-iam-policy-binding") == [], rec.calls
    assert stray == [f"{AGENT}: roles/owner"], stray      # this is what fails the prune run
    assert "roles/monitoring.viewer" in out, out


# ── revoke: true (the tombstone that withdraws a grant) ──────────────────────

def _tomb(**extra):
    return _cfg(roles=(), extra=dict({"revoke": True}, **extra))


def test_revoke_tombstone_binds_nothing_on_ensure():
    rec, out, msg = _ensure(_tomb(), [])
    assert msg is None, (msg, out)
    assert rec.calls == [] and "revoke: true" in out


def test_revoke_tombstone_prune_removes_every_unconditional_role():
    live = [(READER, [AGENT, OTHER], None), ("roles/monitoring.viewer", [AGENT], None)]
    cfg = _tomb()
    del cfg["foreign_members"][0]["roles"]
    rec, out, msg = _prune(cfg, live)
    assert msg is None, (msg, out)
    rms = _muts(rec, "remove-iam-policy-binding")
    assert sorted(a for c in rms for a in c if a.startswith("--role=")) == [
        f"--role={READER}", "--role=roles/monitoring.viewer"], rec.calls
    assert all(f"--member={AGENT}" in c for c in rms), rms


def test_revoke_tombstone_refuses_roles_and_a_non_boolean():
    _refused(_cfg(extra={"revoke": True}), "tombstone")
    _refused(_cfg(extra={"revoke": "yes"}), "true or false")
    _refused(_cfg(roles=()), "revoke: true")


def test_prune_with_everything_declared_is_clean():
    rec, out, msg = _prune(_cfg(), [(READER, [AGENT], None)])
    assert msg is None and rec.calls == [], (msg, rec.calls)


def test_service_account_prune_never_touches_a_foreign_member():
    live = [("roles/run.developer", ["serviceAccount:keeper@p.iam.gserviceaccount.com"], None),
            (READER, [AGENT], None)]
    rec, out, msg = _with_allow(lambda: _run_mode(
        P.PRUNERS["service_accounts"], _cfg(), _reads(live), False))
    assert not any(f"--member={AGENT}" in c for c in rec.calls), rec.calls


# ── resource_roles on a foreign member: grants on named AR repositories ───────
# Owner rulings 2026-12-08 (Q1-Q4): an entry may carry `roles`, `resource_roles`, or both;
# only `artifact_repositories`, only foreign-grantable roles; prune scans EVERY repo.

RELEASER = "serviceAccount:github-releaser@stage-proj.iam.gserviceaccount.com"
BACKEND, FRONTEND = "asia-southeast1/backend", "asia-southeast1/frontend"


def _repo_path(name):
    loc, repo = name.split("/")
    return f"projects/p/locations/{loc}/repositories/{repo}"


def _rcfg(repos=None, member=RELEASER, roles=None, extra=None):
    entry = {"member": member, "reason": "staging resolves prod's image digest"}
    if repos is not None:
        entry["resource_roles"] = {"artifact_repositories": repos}
    if roles is not None:
        entry["roles"] = list(roles)
    entry.update(extra or {})
    return {"service_accounts": [{"name": "keeper", "roles": ["run.developer"]}],
            "foreign_members": [entry]}


def _gcloud_ar_list(paths, args):
    """What real gcloud prints for `artifacts repositories list`, by --format. Live gcloud 580
    (2026-12-09): `value(name)` prints the SHORT name (`backend`), because the
    command's display transform shortens `name`; `json(name)` prints the API's full
    `projects/<p>/locations/<l>/repositories/<r>`. A stub that printed full paths for
    `value(name)` hid an engine bug that failed the first live prune dry-run."""
    fmt = next((a for a in args if a.startswith("--format=")), None)
    if fmt == "--format=value(name)":
        return "\n".join(p.rsplit("/", 1)[-1] for p in paths)
    if fmt == "--format=json(name)":
        return json.dumps([{"name": p} for p in paths], indent=2)
    raise AssertionError(f"stub does not model artifacts repositories list {fmt!r}")


def _ar_reads(repos, project_bindings=(), list_out=None):
    """repos: {"<loc>/<repo>": [(role, member[, condition]), ...]} — the live repos and their
    policies. list_out (a list of full repository paths) overrides what
    `artifacts repositories list` lists."""
    base = _reads(list(project_bindings))
    by_path = {_repo_path(n): [tuple(p) + (None,) * (3 - len(p)) for p in pairs]
               for n, pairs in repos.items()}

    def reads(args):
        if args[:3] == ["artifacts", "repositories", "list"]:
            return _gcloud_ar_list(list(by_path) if list_out is None else list_out, args)
        if args[:3] == ["artifacts", "repositories", "describe"]:
            return "exists" if args[3] in by_path else ""
        if args[:3] == ["artifacts", "repositories", "get-iam-policy"]:
            pairs = by_path.get(args[3], [])
            if "--format=json" in args:
                return json.dumps({"bindings": [
                    dict({"role": r, "members": [m]},
                         **({"condition": {"title": "t", "expression": c}} if c else {}))
                    for r, m, c in pairs]})
            return "\n".join(f"{r},{m}" for r, m, _c in pairs) or ","
        return base(args)
    return reads


def _r_ensure(cfg, repos, dry=False, project_bindings=()):
    return _with_allow(lambda: _run_mode(P.HANDLERS["foreign_members"], cfg,
                                         _ar_reads(repos, project_bindings), dry))


def _r_prune(cfg, repos, dry=False, project_bindings=(), list_out=None):
    return _with_allow(lambda: _run_mode(P.PRUNERS["foreign_members"], cfg,
                                         _ar_reads(repos, project_bindings, list_out), dry))


def test_resource_roles_binds_on_each_listed_repo_as_the_foreign_member():
    cfg = _rcfg({BACKEND: ["artifactregistry.reader"], FRONTEND: ["artifactregistry.reader"]})
    rec, out, msg = _r_ensure(cfg, {BACKEND: [], FRONTEND: []})
    assert msg is None, (msg, out)
    adds = _muts(rec, "add-iam-policy-binding")
    assert sorted(c[3] for c in adds) == sorted([_repo_path(BACKEND), _repo_path(FRONTEND)]), adds
    for call in adds:
        assert call[:3] == ["artifacts", "repositories", "add-iam-policy-binding"], call
        assert f"--member={RELEASER}" in call and f"--role={READER}" in call, call
        assert not any("keeper@" in a for a in call), call       # never an own SA's email
    assert not any(c[:2] == ["projects", "add-iam-policy-binding"] for c in rec.calls), rec.calls


def test_resource_roles_is_idempotent_when_held_on_the_repo():
    cfg = _rcfg({BACKEND: ["artifactregistry.reader"]})
    rec, out, msg = _r_ensure(cfg, {BACKEND: [(READER, RELEASER)]})
    assert msg is None and rec.calls == [], (msg, rec.calls)
    assert BACKEND in out


def test_resource_roles_dry_run_prints_one_would_line_per_repo_and_mutates_nothing():
    cfg = _rcfg({BACKEND: ["artifactregistry.reader"], FRONTEND: ["artifactregistry.reader"]})
    rec, out, msg = _r_ensure(cfg, {BACKEND: [], FRONTEND: []}, dry=True)
    assert msg is None and rec.calls == [], (msg, rec.calls)
    would = [ln for ln in out.splitlines() if "would" in ln]
    assert len(would) == 2, out
    assert any(f"repository {BACKEND}" in ln for ln in would), would
    assert any(f"repository {FRONTEND}" in ln for ln in would), would


def test_roles_and_resource_roles_together_bind_both():
    cfg = _rcfg({BACKEND: ["artifactregistry.reader"]}, roles=["artifactregistry.reader"])
    rec, out, msg = _r_ensure(cfg, {BACKEND: []})
    assert msg is None, (msg, out)
    assert len([c for c in rec.calls if c[:2] == ["projects", "add-iam-policy-binding"]]) == 1
    assert len([c for c in rec.calls if c[:3] == ["artifacts", "repositories",
                                                  "add-iam-policy-binding"]]) == 1


def _r_refused(cfg, *needles, repos=None):
    rec, out, msg = _r_ensure(cfg, repos if repos is not None else {BACKEND: []})
    assert msg is not None, f"expected a loud exit:\n{out}"
    for n in needles:
        assert n in msg, (n, msg)
    assert rec.calls == [], rec.calls


def test_resource_roles_refuses_an_own_identity_still():
    _r_refused(_rcfg({BACKEND: ["artifactregistry.reader"]},
                     member="serviceAccount:keeper@p.iam.gserviceaccount.com"), "service_accounts")


def test_resource_roles_refuses_any_kind_but_artifact_repositories():
    cfg = _rcfg()
    cfg["foreign_members"][0]["resource_roles"] = {"secrets": {"db-pass": ["artifactregistry.reader"]}}
    _r_refused(cfg, "secrets", "artifact_repositories")


def test_resource_roles_refuses_a_role_not_foreign_grantable():
    _r_refused(_rcfg({BACKEND: ["run.developer"]}), "roles/run.developer",
               "foreign-grantable-roles.txt")


def test_resource_roles_refuses_a_capability_and_an_empty_role_list():
    _r_refused(_rcfg({BACKEND: ["capability:observability-read"]}), "capability")
    _r_refused(_rcfg({BACKEND: []}), BACKEND)


def test_resource_roles_refuses_a_repo_without_location():
    _r_refused(_rcfg({"backend": ["artifactregistry.reader"]}), "location")


def test_resource_roles_refuses_a_missing_repo():
    _r_refused(_rcfg({BACKEND: ["artifactregistry.reader"]}), "does not exist", repos={})


def test_entry_needs_roles_or_resource_roles():
    _r_refused(_rcfg(), "neither")
    empty = _rcfg()
    empty["foreign_members"][0]["resource_roles"] = {}
    _r_refused(empty, "neither")
    _r_refused(_rcfg({}), "artifact_repositories", "role list")


def test_resource_roles_must_be_a_mapping():
    cfg = _rcfg()
    cfg["foreign_members"][0]["resource_roles"] = ["artifact_repositories"]
    _r_refused(cfg, "resource_roles", "mapping")


def test_tombstone_refuses_resource_roles():
    _r_refused(_rcfg({BACKEND: ["artifactregistry.reader"]}, extra={"revoke": True}), "tombstone")


def test_prune_removes_a_dropped_repos_binding_and_keeps_other_members():
    cfg = _rcfg({BACKEND: ["artifactregistry.reader"]})
    live = {BACKEND: [(READER, RELEASER), (READER, OTHER)],
            FRONTEND: [(READER, RELEASER), (READER, OTHER)],     # dropped from config
            "us/other": [("roles/artifactregistry.writer", OTHER)]}
    rec, out, msg = _r_prune(cfg, live)
    assert msg is None, (msg, out)
    rms = _muts(rec, "remove-iam-policy-binding")
    assert len(rms) == 1, rec.calls
    assert rms[0][:4] == ["artifacts", "repositories", "remove-iam-policy-binding",
                          _repo_path(FRONTEND)], rms
    assert f"--member={RELEASER}" in rms[0] and f"--role={READER}" in rms[0], rms
    assert "3 repositories" in out, out                          # the count is the evidence


def test_prune_removes_an_undeclared_role_on_a_still_declared_repo():
    cfg = _rcfg({BACKEND: ["artifactregistry.reader"]})
    live = {BACKEND: [(READER, RELEASER), ("roles/artifactregistry.writer", RELEASER)]}
    rec, out, msg = _r_prune(cfg, live)
    assert msg is None, (msg, out)
    rms = _muts(rec, "remove-iam-policy-binding")
    assert len(rms) == 1 and "--role=roles/artifactregistry.writer" in rms[0], rec.calls


def test_prune_tombstone_removes_every_repo_binding_and_project_role():
    cfg = _rcfg(extra={"revoke": True})
    live = {BACKEND: [(READER, RELEASER)], FRONTEND: [(READER, RELEASER), (READER, OTHER)]}
    rec, out, msg = _r_prune(cfg, live, project_bindings=[(READER, [RELEASER], None)])
    assert msg is None, (msg, out)
    repo_rms = [c for c in rec.calls if c[:3] == ["artifacts", "repositories",
                                                  "remove-iam-policy-binding"]]
    assert sorted(c[3] for c in repo_rms) == sorted([_repo_path(BACKEND), _repo_path(FRONTEND)])
    assert all(f"--member={RELEASER}" in c for c in repo_rms), repo_rms
    assert len([c for c in rec.calls if c[:2] == ["projects", "remove-iam-policy-binding"]]) == 1


def test_prune_migration_step_removes_the_project_role_keeps_the_repo_grant():
    """Q4 step 2: `roles` dropped, `resource_roles` kept → only the project role goes."""
    cfg = _rcfg({BACKEND: ["artifactregistry.reader"]})
    rec, out, msg = _r_prune(cfg, {BACKEND: [(READER, RELEASER)]},
                             project_bindings=[(READER, [RELEASER], None)])
    assert msg is None, (msg, out)
    assert len(rec.calls) == 1 and rec.calls[0][:2] == ["projects", "remove-iam-policy-binding"]


def test_prune_fails_closed_when_a_configured_repo_is_not_listed():
    """An empty or partial list (wrong location property, missing permission read as absent) must
    never read as 'nothing to remove'."""
    cfg = _rcfg({BACKEND: ["artifactregistry.reader"]})
    rec, out, msg = _r_prune(cfg, {BACKEND: [(READER, RELEASER)],
                                   FRONTEND: [(READER, RELEASER)]}, list_out=[])
    assert msg is not None and BACKEND in msg, (msg, out)
    assert rec.calls == [], rec.calls


def test_prune_lists_repos_in_all_locations():
    seen = []
    cfg = _rcfg({BACKEND: ["artifactregistry.reader"]})
    reads = _ar_reads({BACKEND: [(READER, RELEASER)]})

    def spy(args):
        seen.append(args)
        return reads(args)
    _with_allow(lambda: _run_mode(P.PRUNERS["foreign_members"], cfg, spy, False))
    lists = [a for a in seen if a[:3] == ["artifacts", "repositories", "list"]]
    assert len(lists) == 1, seen
    # `all`, not omitted: an `artifacts/location` property would silently narrow an omitted one.
    assert "--location=all" in lists[0] and "p" in lists[0], lists


def test_list_read_fails_on_gcloud_partial_list_warning():
    """gcloud turns a location's 5xx into a stderr WARNING + empty list, exit 0."""
    import subprocess
    real = P.gcloud
    try:
        P.gcloud = lambda args, project=None, check=True: subprocess.CompletedProcess(
            args, 0, "projects/p/locations/us/repositories/a\n",
            "WARNING: Failed to list repositories for project projects/p/locations/eu\n")
        try:
            _REAL_GOUT_STRICT(["artifacts", "repositories", "list"])
            raise AssertionError("a partial list must fail the read")
        except SystemExit as e:
            assert "Failed to list" in str(e), e
        P.gcloud = lambda args, project=None, check=True: subprocess.CompletedProcess(
            args, 0, "projects/p/locations/us/repositories/a\n", "Listing items under project p\n")
        assert _REAL_GOUT_STRICT(["x"]) == "projects/p/locations/us/repositories/a"
    finally:
        P.gcloud = real


def test_prune_keeps_a_conditional_repo_binding_and_removes_with_condition_none():
    cond = "request.time < timestamp('2030-01-01T00:00:00Z')"
    cfg = _rcfg({BACKEND: ["artifactregistry.reader"]})
    live = {BACKEND: [(READER, RELEASER)],
            FRONTEND: [(READER, RELEASER, cond), (READER, RELEASER)]}
    rec, out, msg = _r_prune(cfg, live)
    assert msg is None, (msg, out)
    rms = _muts(rec, "remove-iam-policy-binding")
    assert len(rms) == 1 and "--condition=None" in rms[0], rec.calls
    assert "conditional binding" in out, out


def test_ensure_a_conditional_repo_grant_is_not_held():
    cond = "request.time < timestamp('2030-01-01T00:00:00Z')"
    rec, out, msg = _r_ensure(_rcfg({BACKEND: ["artifactregistry.reader"]}),
                              {BACKEND: [(READER, RELEASER, cond)]})
    assert msg is None, (msg, out)
    adds = _muts(rec, "add-iam-policy-binding")
    assert len(adds) == 1 and "--condition=None" in adds[0], rec.calls


def test_prune_roles_only_config_does_not_scan_repositories():
    """A roles-only config needs neither the AR API nor jgdGarIamAdmin."""
    seen = []
    reads = _ar_reads({}, project_bindings=[(READER, [AGENT], None)])

    def spy(args):
        seen.append(args)
        return reads(args)
    rec, out, msg = _with_allow(lambda: _run_mode(P.PRUNERS["foreign_members"], _cfg(), spy, False))
    assert msg is None, (msg, out)
    assert not any(a[:2] == ["artifacts", "repositories"] for a in seen), seen
    assert "scan skipped" in out, out


def test_ensure_checks_every_repo_exists_before_the_first_write():
    cfg = _rcfg({"asia-southeast1/typo": ["artifactregistry.reader"]},
                roles=["artifactregistry.reader"])
    first = dict(_cfg()["foreign_members"][0])
    cfg["foreign_members"].insert(0, first)
    rec, out, msg = _r_ensure(cfg, {BACKEND: []})
    assert msg is not None and "typo" in msg, (msg, out)
    assert rec.calls == [], rec.calls


def test_errors_name_the_foreign_member():
    _r_refused(_rcfg({"backend": ["artifactregistry.reader"]}), f"foreign_members: {RELEASER}",
               "location")


def test_prune_without_foreign_members_lists_nothing():
    seen = []
    def spy(args):
        seen.append(args)
        return ""
    _with_allow(lambda: _run_mode(P.PRUNERS["foreign_members"], {"service_accounts": []}, spy, False))
    assert not any(a[:2] == ["artifacts", "repositories"] for a in seen), seen


def test_resource_roles_prune_of_own_sas_never_touches_a_foreign_member():
    """prune_resource_roles keeps foreign members (it only removes declared own SAs)."""
    cfg = _rcfg({BACKEND: ["artifactregistry.reader"]})
    cfg["service_accounts"][0]["resource_roles"] = {"artifact_repositories": {BACKEND: ["artifactregistry.writer"]}}
    keeper = "serviceAccount:keeper@p.iam.gserviceaccount.com"
    live = {BACKEND: [(READER, RELEASER), (READER, keeper)]}     # keeper's reader: undeclared
    rec, out, msg = _with_allow(lambda: _run_mode(
        P.PRUNERS["resource_roles"], cfg, _ar_reads(live), False))
    assert not any(f"--member={RELEASER}" in c for c in rec.calls), rec.calls
    # positive control: the pruner did read this repo and removed the own SA's stray grant
    assert any(f"--member={keeper}" in c for c in rec.calls), rec.calls


# ── a writer on ONE named repository (DECISIONS 2026-12-16, v1.19.0, item 4) ────────────────────
# The engine's file lists the writer with the word `repository-only`: allowed under
# `resource_roles: artifact_repositories`, never as a project role.
WRITER_ALLOW = ALLOW + WRITER + "\n"


def _w_ensure(cfg, repos, dry=False, allow=WRITER_ALLOW):
    return _with_allow(lambda: _run_mode(P.HANDLERS["foreign_members"], cfg,
                                         _ar_reads(repos), dry), body=allow)


def test_foreign_writer_allowed_only_on_a_repository():
    cfg = _rcfg({BACKEND: ["artifactregistry.writer"]})
    where = "repository asia-southeast1/backend"
    # not held: a planned bind in a dry-run, a bind in an apply, never a project-level call
    rec, out, msg = _w_ensure(cfg, {BACKEND: []}, dry=True)
    assert msg is None and rec.calls == [], (msg, out)
    assert f"  ~ would   bind {WRITER} on {where} → {RELEASER}" in out.splitlines(), out
    rec, out, msg = _w_ensure(cfg, {BACKEND: []})
    assert msg is None, (msg, out)
    assert f"  +   bind {WRITER} on {where} → {RELEASER}" in out.splitlines(), out
    adds = _muts(rec, "add-iam-policy-binding")
    assert len(adds) == 1 and adds[0][:3] == ["artifacts", "repositories", "add-iam-policy-binding"], adds
    assert f"--role={WRITER}" in adds[0] and f"--member={RELEASER}" in adds[0], adds
    # already held
    rec, out, msg = _w_ensure(cfg, {BACKEND: [(WRITER, RELEASER)]})
    assert msg is None and rec.calls == [], (msg, rec.calls)
    assert f"  ✓   {where}: {WRITER} → {RELEASER}" in out.splitlines(), out
    # under `roles:` (the whole project): refused at plan time, nothing written, dry-run or not
    for dry in (True, False):
        rec, out, msg = _w_ensure(_rcfg(roles=["artifactregistry.writer"]), {BACKEND: []}, dry=dry)
        assert msg == (f"foreign_members: {RELEASER} would be granted {WRITER} on the whole "
                       f"project; bootstrap/foreign-grantable-roles.txt allows it only on a named "
                       f"repository (resource_roles: artifact_repositories)"), (msg, out)
        assert rec.calls == [], rec.calls
    # a repository that does not exist still exits, as today
    rec, out, msg = _w_ensure(cfg, {})
    assert msg and "does not exist" in msg and rec.calls == [], (msg, rec.calls)
    # the role must ALSO be on the config root's list: the engine asks for both
    rec, out, msg = _w_ensure(cfg, {BACKEND: []}, allow=ALLOW)
    assert msg and WRITER in msg and "grantable-roles.txt" in msg, (msg, out)
    assert rec.calls == [], rec.calls


def test_foreign_writer_is_refused_in_prune_too():
    """`_declared_foreign_members` runs before any write of prune, so the check holds there."""
    cfg = _rcfg(roles=["artifactregistry.writer"])
    rec, out, msg = _with_allow(lambda: _run_mode(P.PRUNERS["foreign_members"], cfg,
                                                  _ar_reads({BACKEND: []}), False),
                                body=WRITER_ALLOW)
    assert msg and "on the whole project" in msg and rec.calls == [], (msg, out)


def _role_file(text):
    """Point the engine at a temp copy of bootstrap/ holding foreign-grantable-roles.txt = text."""
    tmp = tempfile.mkdtemp(prefix="engine-", dir=os.path.join(os.path.dirname(__file__), "..",
                                                              ".scratch"))
    os.makedirs(os.path.join(tmp, "bootstrap"))
    with open(os.path.join(tmp, "bootstrap", "foreign-grantable-roles.txt"), "w") as fh:
        fh.write(text)
    return tmp


def test_foreign_role_file_refuses_an_unknown_word():
    os.makedirs(os.path.join(os.path.dirname(__file__), "..", ".scratch"), exist_ok=True)
    real = P.core.ROOT
    try:
        for line in ("roles/artifactregistry.writer everywhere",
                     "roles/artifactregistry.writer repository-only extra",
                     "roles/artifactregistry.reader  Repository-Only   # why"):
            P.core.ROOT = _role_file("roles/artifactregistry.reader\n" + line + "\n")
            for fn in (P.foreign_grantable_roles, P.foreign_repository_roles):
                try:
                    fn()
                except SystemExit as e:
                    want = line.split("#")[0].strip()
                    assert str(e) == (f"bootstrap/foreign-grantable-roles.txt: cannot read line "
                                      f"{want!r}; write '<role>' or '<role> repository-only'"), str(e)
                else:
                    raise AssertionError(f"{fn.__name__} accepted {line!r}")
        # the good shapes: the first function leaves repository-only lines out, the second adds them
        P.core.ROOT = _role_file("# c\nroles/artifactregistry.reader\n"
                                 "roles/artifactregistry.writer repository-only  # push\n")
        assert P.foreign_grantable_roles() == {READER}
        assert P.foreign_repository_roles() == {READER, WRITER}
    finally:
        P.core.ROOT = real


def test_derived_foreign_members_still_get_the_project_wide_set_only():
    """image_consumers derives readers only. Run the derivation (a consumer config on disk) with the
    writer on the config root's list too: every derived grant is the reader, made on a repository."""
    from test_image_consumers import _bound, _muts as muts, _prod_cfg, _run  # lazy: it imports us
    rec, out, msg = _run("ensure", _prod_cfg(), {BACKEND: []}, allow_extra=WRITER + "\n")
    assert msg is None, (msg, out)
    adds = muts(rec, "add-iam-policy-binding")
    assert adds and _bound(rec), rec.calls
    assert {a for c in adds for a in c if a.startswith("--role=")} == {f"--role={READER}"}, adds
    assert all(c[:3] == ["artifacts", "repositories", "add-iam-policy-binding"] for c in adds), adds
    assert WRITER not in P.foreign_grantable_roles()


def test_foreign_role_file_refuses_a_duplicate_role():
    """A role listed once bare and once `repository-only` would resolve to project-wide."""
    os.makedirs(os.path.join(os.path.dirname(__file__), "..", ".scratch"), exist_ok=True)
    real = P.core.ROOT
    try:
        P.core.ROOT = _role_file("# c\nroles/artifactregistry.writer repository-only\n\n"
                                 "roles/artifactregistry.reader\nartifactregistry.writer\n")
        for fn in (P.foreign_grantable_roles, P.foreign_repository_roles):
            try:
                fn()
            except SystemExit as e:
                assert str(e) == ("bootstrap/foreign-grantable-roles.txt: roles/artifactregistry.writer "
                                  "is listed twice (lines 2 and 5)"), str(e)
            else:
                raise AssertionError(f"{fn.__name__} accepted a duplicate")
    finally:
        P.core.ROOT = real


def test_the_engines_own_role_file_holds_no_duplicate():
    assert P.foreign_repository_roles() == {READER, WRITER}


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
