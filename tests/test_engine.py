"""Engine plan tests — stub the gcloud seam, assert the computed plan.

No GCP access needed: we monkeypatch the gcp provider's gout (reads) and gcloud
(mutations), and core.DRY (the shared dry-run gate), then assert what the handlers
print in dry-run. Run: python3 -m pytest tests/ -q   (or: python3 tests/test_engine.py)

Scope: the gcp provider is the access/identity broker — three subsystems,
`service_accounts`, `act_as`, and `wif`. Resources (apis/secrets/pubsub/alerts) are
app-owned and have no handlers here (see DECISIONS 2026-07-01 + ADR-001). The
core/provider split is ADR-003.
"""
import _no_cloud_cli  # noqa: F401  (no test starts a real cloud CLI; tests/_no_cloud_cli.py)
import io
import json
import os
import subprocess
import sys
from contextlib import redirect_stdout

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "engine"))
import core  # noqa: E402
from providers import gcp as P  # noqa: E402  (handlers + seam live in the gcp provider)

_ORIG_GOUT = P.gout   # drive() monkeypatches P.gout; keep the real one for gout tests


def drive(handler, cfg, gout_map, project="p"):
    """Run a handler in dry-run with gout stubbed from gout_map(args)->str."""
    core.DRY = True   # the dry-run gate lives in core (shared across providers)
    # Run as a plain script (`make tests`) conftest.py's clearing never runs, and a test that left an SA in
    # _CREATED made a later one wait through the real 90 s bind-retry backoff (12 min stalled in CI).
    P._CREATED.clear()

    def gout(args, project=None):
        if args[:2] == ["projects", "get-iam-policy"] and "--format=json" in args:
            # the JSON read keeps conditions; serve the flat role list as UNconditional bindings
            members = [f"serviceAccount:{sa['name']}@{args[2]}.iam.gserviceaccount.com"
                       for sa in cfg.get("service_accounts", [])]
            flat = gout_map([a for a in args if a != "--format=json"]
                            + ["--format=value(bindings.role)"])
            return json.dumps({"bindings": [{"role": r, "members": members}
                                            for r in flat.splitlines() if r]})
        return gout_map(args)
    P.gout = gout
    P.gcloud = lambda *a, **k: (_ for _ in ()).throw(AssertionError("mutation in dry-run"))
    buf = io.StringIO()
    with redirect_stdout(buf):
        handler(cfg, project)
    return buf.getvalue()


def test_service_account_role_present_vs_missing():
    cfg = {"service_accounts": [{"name": "sa1", "roles": ["run.admin", "pubsub.admin"]}]}

    def gmap(args):
        j = " ".join(args)
        if "describe" in args:
            # displayName \x1f description, exactly as the engine asks gcloud to format it,
            # and already matching what the config wants -- so no metadata sync is planned.
            return "sa1\t" + P._described("")
        if "run.admin" in j:
            return "roles/run.admin"              # role present
        return ""                                  # pubsub.admin missing

    out = drive(P.ensure_service_accounts, cfg, gmap)
    assert "✓ sa sa1@p.iam.gserviceaccount.com" in out
    assert "✓   role roles/run.admin" in out
    assert "would   bind roles/pubsub.admin → sa1" in out


def test_service_account_created_when_missing():
    cfg = {"service_accounts": [{"name": "newsa", "roles": []}]}
    out = drive(P.ensure_service_accounts, cfg, lambda args: "")
    assert "would create sa newsa@p.iam.gserviceaccount.com" in out


def test_wif_binding_present_vs_missing():
    cfg = {
        "project": {"github_org": "ExampleOrg", "gcp_number": "42"},
        "wif": {"pool": "github-actions", "provider": "github"},
        "service_accounts": [{"name": "rot", "wif_repos": ["ExampleOrg/api", "ExampleOrg/ui"]}],
    }

    def gmap(args):
        j = " ".join(args)
        if "workload-identity-pools" in args and "describe" in args:
            return "exists"                        # pool + provider exist
        if "ExampleOrg/api" in j:
            return "roles/iam.workloadIdentityUser"  # api binding present
        return ""                                    # ui binding missing

    out = drive(P.ensure_wif, cfg, gmap)
    assert "✓ pool github-actions" in out
    assert "✓   wif ExampleOrg/api → rot" in out
    assert "would   bind wif ExampleOrg/ui → rot" in out


def test_wif_pool_and_provider_created_when_missing():
    cfg = {
        "project": {"github_org": "ExampleOrg", "gcp_number": "42"},
        "wif": {"pool": "github-actions", "provider": "github"},
        "service_accounts": [],
    }
    out = drive(P.ensure_wif, cfg, lambda args: "")
    assert "would create pool github-actions" in out
    assert "would create provider github (org-scoped: ExampleOrg)" in out


def test_wif_skipped_when_no_pool():
    cfg = {"project": {"github_org": "ExampleOrg", "gcp_number": "42"}, "wif": {}, "service_accounts": []}
    out = drive(P.ensure_wif, cfg, lambda args: "")
    assert "no wif.pool configured" in out


def test_handlers_are_access_only():
    # Guard the scope: ONLY access subsystems are registered — no resource CRUD ever.
    # `resource_roles` (2026-08-23) binds roles on a single resource; it still grants
    # access and never creates a resource, so the scope line is unmoved. Adding an
    # entry here is a scope decision — it needs a DECISIONS entry, not just a commit.
    # `principals` (2026-09-06, ADR-008) binds a HUMAN/GROUP member on one service account.
    # Still access-only and still creates nothing, so the scope line is again unmoved — but it
    # is the first block whose member is a person, so it took a decision record of its own.
    # `sa_audit` (2026-10-20) is read-only: it reports on every run and never mutates (the
    # scope line is unmoved; see DECISIONS 2026-10-20 and tests/test_repo_links.py).
    assert set(P.HANDLERS) == {"baseline", "service_accounts", "act_as", "resource_roles", "principals",
                               "foreign_members", "wif", "sa_audit", "secret_audit"}
    # `wif` (2026-11-14) prunes only this project's own-pool workloadIdentityUser members.
    assert set(P.PRUNERS) == {"baseline", "service_accounts", "act_as", "wif", "resource_roles", "principals",
                              "foreign_members", "provisioner", "sa_audit", "secret_audit"}


def test_handler_registry_includes_principals():
    """Order matters: `principals` binds ON a service account, so the SA handler must have
    run first. Dict order IS run order in provision.run()."""
    keys = list(P.HANDLERS)
    assert "principals" in keys and "principals" in P.PRUNERS
    assert keys.index("principals") > keys.index("service_accounts")


# ── act_as (SA→SA impersonation) ─────────────────────────────────────────────
def test_act_as_binding_present_vs_missing():
    cfg = {"service_accounts": [
        {"name": "releaser", "act_as": ["run-a", "run-b"]},
        {"name": "run-a"}, {"name": "run-b"},
    ]}

    def gmap(args):
        j = " ".join(args)
        # run-a already bound to releaser; run-b not yet
        return "roles/iam.serviceAccountUser" if "run-a@" in j else ""

    out = drive(P.ensure_act_as, cfg, gmap)
    assert "act_as releaser → run-a" in out
    assert "would bind act_as releaser → run-b" in out


def test_act_as_none_declared():
    cfg = {"service_accounts": [{"name": "run-a"}, {"name": "run-b"}]}
    out = drive(P.ensure_act_as, cfg, lambda args: "")
    assert "no act_as declared" in out


def test_prune_act_as_removes_own_undeclared_keeps_external():
    # releaser SHOULD act as run-a (wanted). Live on run-a: releaser (wanted, keep),
    # a stale owned SA `old` (undeclared → remove), and an external member (keep).
    cfg = {"service_accounts": [
        {"name": "releaser", "act_as": ["run-a"]},
        {"name": "run-a"}, {"name": "old"},
    ]}

    def gmap(args):
        j = " ".join(args)
        if "run-a@" in j:
            return ("serviceAccount:releaser@p.iam.gserviceaccount.com\n"
                    "serviceAccount:old@p.iam.gserviceaccount.com\n"
                    "serviceAccount:svc-123@gcp-sa-pubsub.iam.gserviceaccount.com")
        return ""

    out = drive(P.prune_act_as, cfg, gmap)
    assert "would unbind act_as old → run-a" in out          # owned + undeclared → pruned
    assert "unbind act_as releaser" not in out               # wanted → kept
    assert "svc-123" not in out                              # external/Google-managed → untouched


# ── gout fail-loud ───────────────────────────────────────────────────────────
def _raise_gcloud(stderr):
    import subprocess
    def boom(args, project=None, check=True):
        raise subprocess.CalledProcessError(1, ["gcloud"], stderr=stderr)
    return boom


def test_gout_absent_returns_empty():
    P.gout = _ORIG_GOUT
    P.gcloud = _raise_gcloud("ERROR: (gcloud...) NOT_FOUND: ... does not exist")
    assert P.gout(["iam", "service-accounts", "describe", "x"]) == ""


def test_gout_real_failure_is_loud():
    P.gout = _ORIG_GOUT
    P.gcloud = _raise_gcloud("ERROR: (gcloud...) PERMISSION_DENIED: caller lacks permission")
    try:
        P.gout(["projects", "get-iam-policy", "x"])
        raise AssertionError("expected SystemExit on non-absent failure")
    except SystemExit:
        pass


# ── prune (subtractive) ──────────────────────────────────────────────────────
def test_prune_service_accounts_removes_only_extra():
    cfg = {"service_accounts": [{"name": "sa1", "roles": ["run.admin"]}]}
    # live: the wanted role + one extra config no longer declares
    out = _with_capabilities(None, lambda: drive(
        P.prune_service_accounts, cfg, lambda args: "roles/run.admin\nroles/monitoring.editor"))
    assert "would unbind roles/monitoring.editor from sa1" in out
    assert "unbind roles/run.admin" not in out          # wanted role is kept


def test_prune_service_accounts_noop_when_matching():
    cfg = {"service_accounts": [{"name": "sa1", "roles": ["run.admin"]}]}
    out = drive(P.prune_service_accounts, cfg, lambda args: "roles/run.admin")
    assert "no extra roles" in out
    assert "unbind" not in out


def test_prune_provisioner_keeps_kept_removes_rest():
    live = "\n".join([
        "roles/iam.serviceAccountAdmin",    # no longer kept: the fleet SA holds jgdFleetSaAdmin instead
        "roles/resourcemanager.projectIamAdmin",
        "roles/iam.workloadIdentityPoolAdmin",
        "roles/monitoring.editor",          # stale over-grant
        "roles/pubsub.editor",              # stale over-grant
    ])
    out = drive(P.prune_provisioner, {}, lambda args: live)
    assert "would unbind roles/iam.serviceAccountAdmin from infra-provisioner" in out
    assert "would unbind roles/monitoring.editor from infra-provisioner" in out
    assert "would unbind roles/pubsub.editor from infra-provisioner" in out
    assert "keep roles/resourcemanager.projectIamAdmin" in out
    # never removes projectIamAdmin — it is what lets the prune finish
    assert "unbind roles/resourcemanager.projectIamAdmin" not in out


def test_provisioner_kept_roles_reads_shared_file():
    assert P.provisioner_kept_roles("p") == {
        "roles/resourcemanager.projectIamAdmin",
        "roles/iam.workloadIdentityPoolAdmin",
        "projects/p/roles/jgdSecretIamAdmin",
        "projects/p/roles/jgdResourceIamAdmin",
        "projects/p/roles/jgdQueueIamAdmin",
        "projects/p/roles/jgdGarIamAdmin",
        "projects/p/roles/jgdProjectBaseline",
    }


# ── mutation-path regressions (ported from the infra-provisioning consumer) ──
def _raise_on_call(stderr):
    """0-arg callable that fails the way a real `gcloud` mutation does."""
    import subprocess
    def boom():
        raise subprocess.CalledProcessError(1, ["gcloud"], stderr=stderr)
    return boom


def test_do_surfaces_gcloud_stderr_on_failure():
    """A failed mutation must exit with gcloud's stderr, not swallow it — `read`
    has been fail-loud since ADR-003; `do`/`undo` were not, so a rejected create
    printed a bare traceback-free '+ create sa …' and moved on."""
    core.DRY = False
    try:
        for op in (core.do, core.undo):
            try:
                op(_raise_on_call("ERROR: INVALID_ARGUMENT: display name too long"), "create sa x")
                raise AssertionError(f"expected SystemExit from core.{op.__name__}")
            except SystemExit as e:
                assert "INVALID_ARGUMENT" in str(e), str(e)
    finally:
        core.DRY = True


def test_service_account_display_name_truncated_by_bytes():
    """GCP's displayName limit is 100 BYTES, not characters. Truncating the
    description by character count let a multibyte description (e.g. an em-dash)
    overflow, and `service-accounts create` failed with INVALID_ARGUMENT."""
    desc = "\u2014" * 60                  # em-dash: 1 char, 3 bytes → 60 chars / 180 bytes
    cfg = {"service_accounts": [{"name": "sa1", "description": desc, "roles": []}]}
    seen = []
    core.DRY = False
    P.gout = lambda args, project=None: ""          # SA absent → take the create path
    P.gcloud = lambda args, project=None, check=True: seen.append(args)
    try:
        buf = io.StringIO()
        with redirect_stdout(buf):
            P.ensure_service_accounts(cfg, "p")
    finally:
        core.DRY = True
    flag = next(a for a in seen[0] if a.startswith("--display-name="))
    value = flag.split("=", 1)[1]
    n = len(value.encode("utf-8"))
    assert n <= 100, f"--display-name is {n} bytes, over GCP's 100-byte limit"
    assert value == desc[:33], "expected 33 em-dashes (99 bytes); the 34th would overflow"



# ── resource_roles: resource-scoped IAM (ADR-005) ────────────────────────────
# The gap these close: the provider bound roles at PROJECT scope only, so a grant on a
# single secret or a single SA was invisible to the plan and unprunable — "zero drift"
# asserted nothing about it. `act_as` was already a resource-scoped binding; this
# generalises that shape to arbitrary (kind, resource, role) triples.

def test_resource_roles_secret_present_vs_missing():
    cfg = {"service_accounts": [{
        "name": "rotator",
        "resource_roles": {"secrets": {"app-secrets": ["secretmanager.admin",
                                                       "secretmanager.viewer"]}},
    }]}

    def gmap(args):
        if "describe" in args:
            return "exists"                                  # the secret exists
        # one policy read per resource (not one per role); admin bound, viewer missing
        return "roles/secretmanager.admin,serviceAccount:rotator@p.iam.gserviceaccount.com"

    out = drive(P.ensure_resource_roles, cfg, gmap)
    assert "✓   secret app-secrets: roles/secretmanager.admin" in out
    assert "would   bind roles/secretmanager.viewer on secret app-secrets → rotator" in out


def test_resource_roles_service_account_scope():
    """The narrowing case: serviceAccountAdmin on ONE SA instead of project-wide."""
    cfg = {"service_accounts": [{
        "name": "rotator",
        "resource_roles": {"service_accounts": {"api-run": ["iam.serviceAccountAdmin"]}},
    }]}
    out = drive(P.ensure_resource_roles, cfg,
                lambda args: "exists" if "describe" in args else "")
    assert "would   bind roles/iam.serviceAccountAdmin on service account api-run → rotator" in out


def test_resource_roles_absent_resource_fails_loud():
    """We BIND on resources, never CREATE them — an absent target is real drift, and must
    not be silently skipped (that would make a clean plan a lie)."""
    cfg = {"service_accounts": [{
        "name": "rotator",
        "resource_roles": {"secrets": {"gone": ["secretmanager.admin"]}},
    }]}
    try:
        drive(P.ensure_resource_roles, cfg, lambda args: "")
    except SystemExit as e:
        assert "gone" in str(e) and "app-owned" in str(e)
    else:
        raise AssertionError("expected a loud exit for an absent resource")


def test_resource_roles_none_declared_skips():
    out = drive(P.ensure_resource_roles, {"service_accounts": [{"name": "sa1"}]},
                lambda args: "exists")
    assert "no resource_roles declared" in out


def test_prune_resource_roles_removes_undeclared_owned_sa():
    cfg = {"service_accounts": [
        {"name": "rotator", "resource_roles": {"secrets": {"app-secrets": ["secretmanager.admin"]}}},
        {"name": "api-run"},
    ]}
    # live policy on app-secrets: rotator/admin (declared, keep), api-run/accessor (owned but
    # NOT declared → prune), a human and a foreign SA (unmanaged → never touched)
    # exactly the shape real gcloud emits, verified against my-project's app-secrets:
    #   --flatten='bindings[].members' --format='csv[no-heading](bindings.role,bindings.members)'
    live = ("roles/secretmanager.admin,serviceAccount:rotator@p.iam.gserviceaccount.com\n"
            "roles/secretmanager.secretAccessor,serviceAccount:api-run@p.iam.gserviceaccount.com\n"
            "roles/secretmanager.viewer,user:someone@example.com\n"
            "roles/secretmanager.viewer,serviceAccount:other@elsewhere.iam.gserviceaccount.com")
    out = drive(P.prune_resource_roles, cfg, lambda args: live)
    assert "would unbind roles/secretmanager.secretAccessor on secret app-secrets from api-run" in out
    assert "secretmanager.admin" not in out.split("would unbind")[-1]   # declared → kept
    assert "someone@example.com" not in out                            # human → untouched
    assert "other@elsewhere" not in out                                # foreign SA → untouched


def test_prune_resource_roles_removes_deleted_principal():
    """A `deleted:` member references a principal that no longer exists — it can never be a
    legitimate grant, so it is pruned even though it is not an SA this config declares."""
    cfg = {"service_accounts": [{"name": "rotator",
                                 "resource_roles": {"secrets": {"app-secrets": []}}}]}
    live = ("roles/secretmanager.secretAccessor,deleted:serviceAccount:"
            "old-name@p.iam.gserviceaccount.com?uid=100000000000000000001")
    out = drive(P.prune_resource_roles, cfg, lambda args: live)
    assert "would unbind roles/secretmanager.secretAccessor on secret app-secrets from old-name" in out


def test_prune_resource_roles_nothing_to_do():
    cfg = {"service_accounts": [{"name": "rotator",
                                 "resource_roles": {"secrets": {"app-secrets": ["secretmanager.admin"]}}}]}
    live = "roles/secretmanager.admin,serviceAccount:rotator@p.iam.gserviceaccount.com"
    out = drive(P.prune_resource_roles, cfg, lambda args: live)
    assert "no extra resource_roles bindings" in out


def test_resource_roles_registered_in_both_registries():
    assert "resource_roles" in P.HANDLERS and "resource_roles" in P.PRUNERS


def test_prune_resource_roles_leaves_other_subsystems_alone():
    """An SA named under resource_roles is very often an act_as target too. Pruning its
    serviceAccountUser grants here would tear down impersonation that act_as declares and
    prune_act_as owns. Caught by a dry-run against a live project before any apply."""
    cfg = {"service_accounts": [
        {"name": "rotator", "act_as": ["api-run"],
         "resource_roles": {"service_accounts": {"api-run": ["iam.serviceAccountAdmin"]}}},
        {"name": "releaser", "act_as": ["api-run"]},
        {"name": "api-run"},
    ]}
    live = ("roles/iam.serviceAccountAdmin,serviceAccount:rotator@p.iam.gserviceaccount.com\n"
            "roles/iam.serviceAccountUser,serviceAccount:rotator@p.iam.gserviceaccount.com\n"
            "roles/iam.serviceAccountUser,serviceAccount:releaser@p.iam.gserviceaccount.com\n"
            "roles/iam.workloadIdentityUser,serviceAccount:releaser@p.iam.gserviceaccount.com")
    out = drive(P.prune_resource_roles, cfg, lambda args: live)
    assert "serviceAccountUser" not in out
    assert "workloadIdentityUser" not in out
    assert "no extra resource_roles bindings" in out


def test_prune_resource_roles_still_removes_deleted_holder_of_a_foreign_role():
    """The foreign-role exemption does NOT cover `deleted:` principals — no subsystem wants
    a dangling identity, and prune_act_as only ever touches members it owns."""
    cfg = {"service_accounts": [
        {"name": "rotator",
         "resource_roles": {"service_accounts": {"api-run": ["iam.serviceAccountAdmin"]}}},
        {"name": "api-run"},
    ]}
    live = ("roles/iam.serviceAccountUser,deleted:serviceAccount:"
            "old-releaser@p.iam.gserviceaccount.com?uid=112137767601029596304")
    out = drive(P.prune_resource_roles, cfg, lambda args: live)
    assert ("would unbind roles/iam.serviceAccountUser on service account api-run "
            "from old-releaser (deleted)") in out


def test_qualify_leaves_custom_roles_alone():
    """A custom role is already fully qualified. Prefixing it would produce
    `roles/projects/...`, which gcloud rejects only at apply time."""
    assert P._qualify("run.admin") == "roles/run.admin"
    assert P._qualify("roles/run.admin") == "roles/run.admin"
    assert P._qualify("projects/p/roles/jgdSecretIamAdmin") == "projects/p/roles/jgdSecretIamAdmin"
    assert P._qualify("organizations/1/roles/x") == "organizations/1/roles/x"



# ── capabilities: a friendly name for a SET of roles ─────────────────────────
# `capability:observability-read` in a config's `roles:` expands to the roles the
# capability names. Every property these tests pin is one that, if it broke, would break
# QUIETLY: a capability that binds nothing, a pruner that unbinds what the capability just
# granted, a batched setIamPolicy that the hasOnly() condition denies, or a typo'd
# capability name that reaches a live apply before anyone notices.


def _with_capabilities(body, fn):
    """Run `fn` with a temporary <config-root>/bootstrap/capabilities.yaml holding `body`.

    The map is read from the CONFIG root, not from the engine repo — so this sets
    $PROVISION_CONFIG_ROOT, which is the same seam `provision.py --config-root` drives.
    `body=None` writes no file at all (the "no capabilities defined" case)."""
    import tempfile
    prev = os.environ.get("PROVISION_CONFIG_ROOT")
    with tempfile.TemporaryDirectory() as tmp:
        os.makedirs(os.path.join(tmp, "bootstrap"))
        # The config root also carries the allow-list the prune's stray-role check reads
        # (roles the provisioner can remove); these two are the "extra" roles tests prune.
        with open(os.path.join(tmp, "bootstrap", "grantable-roles.txt"), "w") as fh:
            fh.write("roles/editor\nroles/monitoring.editor\n")
        if body is not None:
            with open(os.path.join(tmp, "bootstrap", "capabilities.yaml"), "w") as fh:
                fh.write(body)
        os.environ["PROVISION_CONFIG_ROOT"] = tmp
        try:
            return fn()
        finally:
            if prev is None:
                os.environ.pop("PROVISION_CONFIG_ROOT", None)
            else:
                os.environ["PROVISION_CONFIG_ROOT"] = prev


OBS = "observability-read: [logging.viewer, monitoring.viewer]\n"


def test_capability_expands_to_every_role_it_names():
    cfg = {"service_accounts": [{"name": "log-reader",
                                 "roles": ["capability:observability-read"]}]}

    def gmap(args):
        if "describe" in args:
            return "log-reader\t" + P._described("")
        return ""                                   # neither role bound yet

    out = _with_capabilities(OBS, lambda: drive(P.ensure_service_accounts, cfg, gmap))
    assert "would   bind roles/logging.viewer → log-reader" in out, out
    # The SECOND role is the one that matters: expanding to only the first would still
    # produce a plausible-looking plan.
    assert "would   bind roles/monitoring.viewer → log-reader" in out, out


def test_capability_roles_are_bound_one_per_call():
    """The hasOnly() constraint is per-CALL, so a capability must not batch its roles.

    The fleet provisioner's projectIamAdmin binding is fenced by
    `modifiedGrantsByRole ... hasOnly([...])`, capped at 10 roles and therefore chunked
    across several conditional bindings. A setIamPolicy call touching roles from two chunks
    satisfies NEITHER and is denied — with an error that looks nothing like its cause. This
    is test_one_role_per_set_iam_policy_call's twin for the capability path.
    """
    cfg = {"service_accounts": [{"name": "log-reader",
                                 "roles": ["capability:observability-read"]}]}
    calls = []
    core.DRY = False
    P.gout = lambda args, project=None: "exists" if "describe" in args else ""
    P.gcloud = lambda args, project=None, check=True: calls.append(args) or _Ok()
    buf = io.StringIO()
    try:
        with redirect_stdout(buf):
            _with_capabilities(OBS, lambda: P.ensure_service_accounts(cfg, "p"))
    finally:
        core.DRY = True
    binds = [a for a in calls if "add-iam-policy-binding" in a]
    assert len(binds) == 2, "expected one call per expanded role, got %d" % len(binds)
    for a in binds:
        roles = [x for x in a if x.startswith("--role=")]
        assert len(roles) == 1, "a single call bound %d roles: %s" % (len(roles), roles)


def test_unknown_capability_fails_at_plan_time():
    """An unknown ROLE is not caught here — it fails later, in gcloud. A friendly name that
    behaved the same way would add a new silent-failure mode to a mechanism whose whole
    purpose is legible grants, so this one is rejected while the plan is still a plan."""
    cfg = {"service_accounts": [{"name": "log-reader", "roles": ["capability:observabilty-read"]}]}
    try:
        _with_capabilities(OBS, lambda: drive(P.ensure_service_accounts, cfg, lambda args: ""))
    except SystemExit as e:
        assert "unknown capability" in str(e), e
        assert "observability-read" in str(e), "the error must list what IS known: %s" % e
    else:
        raise AssertionError("a typo'd capability name planned cleanly")


def test_capability_referenced_with_no_map_at_all_fails():
    """Absent file + a config that asks for a capability is still a hard failure. Returning
    {} quietly would bind NOTHING while the config reads as a grant."""
    cfg = {"service_accounts": [{"name": "log-reader", "roles": ["capability:observability-read"]}]}
    try:
        _with_capabilities(None, lambda: drive(P.ensure_service_accounts, cfg, lambda args: ""))
    except SystemExit as e:
        assert "unknown capability" in str(e), e
    else:
        raise AssertionError("a capability with no capabilities.yaml planned cleanly")


def test_plain_roles_are_untouched_by_the_capability_path():
    """The other subject on this axis: adding capability support must not change a config
    that uses none. Without this, 'capabilities expand' would hold for an implementation
    that mangled every ordinary role."""
    cfg = {"service_accounts": [{"name": "sa1", "roles": ["run.admin",
                                                          "projects/p/roles/jgdCustom"]}]}
    # The custom role must exist to be planned (DECISIONS 2026-10-21); the lookup itself is
    # covered in test_custom_role_exists.py, so seed the per-run cache here.
    P._ROLE_STATE.clear()
    P._ROLE_STATE["projects/p/roles/jgdCustom"] = True
    out = _with_capabilities(OBS, lambda: drive(P.ensure_service_accounts, cfg,
                                                lambda args: ""))
    P._ROLE_STATE.clear()
    assert "would   bind roles/run.admin → sa1" in out, out
    assert "would   bind projects/p/roles/jgdCustom → sa1" in out, out


def test_a_role_named_both_directly_and_by_capability_binds_once():
    cfg = {"service_accounts": [{"name": "log-reader",
                                 "roles": ["logging.viewer", "capability:observability-read"]}]}
    out = _with_capabilities(OBS, lambda: drive(P.ensure_service_accounts, cfg,
                                                lambda args: ""))
    assert out.count("bind roles/logging.viewer") == 1, out
    assert "bind roles/monitoring.viewer" in out, out


def test_prune_does_not_unbind_what_a_capability_granted():
    """The trap: the pruner asks 'which live roles does config not declare?'. Comparing
    against UNEXPANDED roles makes every capability-granted role look extra, so the next
    --prune would remove exactly what the config just asked for."""
    cfg = {"service_accounts": [{"name": "log-reader",
                                 "roles": ["capability:observability-read"]}]}
    live = "roles/logging.viewer\nroles/monitoring.viewer\nroles/editor"
    out = _with_capabilities(OBS, lambda: drive(P.prune_service_accounts, cfg,
                                                lambda args: live))
    assert "would unbind roles/editor" in out, out
    assert "logging.viewer" not in out, "pruned a role the capability grants:\n" + out
    assert "monitoring.viewer" not in out, "pruned a role the capability grants:\n" + out


def test_an_empty_capability_is_rejected():
    """An empty list binds nothing while reading as a grant — the silent-failure shape this
    whole mechanism exists to remove."""
    try:
        _with_capabilities("observability-read: []\n", P.capabilities)
    except SystemExit as e:
        assert "non-empty" in str(e), e
    else:
        raise AssertionError("an empty capability was accepted")


def test_capabilities_are_read_from_the_config_root_not_the_engine():
    """core.ROOT is the ENGINE checkout, and the engine is consumed as a SHA-pinned composite
    action. A map read from there would need an engine release plus a SHA bump for every new
    capability — which is the entire cost this mechanism exists to avoid."""
    caps = _with_capabilities(OBS, P.capabilities)
    assert caps == {"observability-read": ["roles/logging.viewer", "roles/monitoring.viewer"]}, caps
    # And the engine repo does NOT carry one, so nothing is silently falling back to it.
    assert not os.path.exists(os.path.join(core.ROOT, "bootstrap", "capabilities.yaml")), (
        "the engine repo now carries bootstrap/capabilities.yaml — the map belongs with the "
        "configs, or adding a capability needs an engine release again")

def test_provisioner_kept_roles_substitutes_the_project():
    """`{project}` marks a project-scoped custom role — the provisioner needs one to set IAM
    on a secret, since projectIamAdmin confers setIamPolicy on the PROJECT, not on a resource."""
    keep = P.provisioner_kept_roles("my-project")
    assert "projects/my-project/roles/jgdSecretIamAdmin" in keep
    assert not any("{project}" in r for r in keep)
    assert "roles/resourcemanager.projectIamAdmin" in keep


def test_prune_provisioner_keeps_the_custom_secret_role():
    """Live policy reports a custom role as `projects/<p>/roles/<id>`. If the kept-set did not
    substitute, prune would unbind the very role the anchor just granted — every run."""
    out = drive(P.prune_provisioner, {},
                lambda args: ("roles/resourcemanager.projectIamAdmin\n"
                              "projects/p/roles/jgdSecretIamAdmin\n"
                              "roles/editor"),
                project="p")
    assert "keep projects/p/roles/jgdSecretIamAdmin" in out
    assert "would unbind roles/editor" in out


# ── resource_roles: pub/sub + Artifact Registry kinds (ADR-005, extended) ────
# Secrets and SAs were the first two kinds; topics, subscriptions and GAR repositories are
# the rest of what this fleet actually grants on. Every one is a resource the APP repo owns
# and the broker only BINDS on, so they fit the existing table rather than needing new code
# paths. GAR is the odd one: a repository is not addressable by bare name — it needs a
# location — so its config name carries one (`<location>/<repo>`).

def test_resource_kinds_cover_pubsub_and_artifact_registry():
    assert set(P._RESOURCE_KINDS) == {"secrets", "service_accounts", "pubsub_topics",
                                      "pubsub_subscriptions", "artifact_repositories",
                                      "run_services", "kms_keys", "run_jobs",
                                      "cloudtasks_queues"}
    # every kind must declare a foreign-role set, or prune_resource_roles KeyErrors on it
    assert set(P._FOREIGN_ROLES) == set(P._RESOURCE_KINDS)


def test_resource_roles_pubsub_topic_scope():
    """The live case: `pubsub.publisher` on ONE topic, not project-wide `pubsub.admin`."""
    cfg = {"service_accounts": [{
        "name": "api-run",
        "resource_roles": {"pubsub_topics": {"booking.cancelled": ["pubsub.publisher"]}},
    }]}
    seen = []

    def gmap(args):
        seen.append(args)
        return "exists" if "describe" in args else ""

    out = drive(P.ensure_resource_roles, cfg, gmap)
    assert "would   bind roles/pubsub.publisher on topic booking.cancelled → api-run" in out
    assert ["pubsub", "topics", "describe", "booking.cancelled", "--project", "p"] == seen[0]


def test_resource_roles_pubsub_subscription_scope():
    cfg = {"service_accounts": [{
        "name": "eventworker",
        "resource_roles": {"pubsub_subscriptions": {"poke-sub": ["pubsub.subscriber"]}},
    }]}
    seen = []

    def gmap(args):
        seen.append(args)
        return "exists" if "describe" in args else ""

    out = drive(P.ensure_resource_roles, cfg, gmap)
    assert "would   bind roles/pubsub.subscriber on subscription poke-sub → eventworker" in out
    assert ["pubsub", "subscriptions", "describe", "poke-sub", "--project", "p"] == seen[0]


def test_resource_roles_artifact_repository_builds_a_qualified_ref():
    """A GAR repo is only addressable as projects/<p>/locations/<l>/repositories/<r>; the bare
    name fails argument parsing before it ever reaches the API. The fully-qualified form
    carries the project, so `--project` is not passed alongside it."""
    cfg = {"service_accounts": [{
        "name": "deployer",
        "resource_roles": {"artifact_repositories": {
            "asia-southeast1/backend": ["artifactregistry.writer"]}},
    }]}
    seen = []

    def gmap(args):
        seen.append(args)
        return "exists" if "describe" in args else ""

    out = drive(P.ensure_resource_roles, cfg, gmap)
    assert ("would   bind roles/artifactregistry.writer on repository "
            "asia-southeast1/backend → deployer") in out
    assert seen[0] == ["artifacts", "repositories", "describe",
                       "projects/p/locations/asia-southeast1/repositories/backend"]
    assert "--project" not in seen[0]


def test_resource_roles_artifact_repository_without_location_fails_loud():
    """`backend` alone is ambiguous. Guessing a location would bind IAM on the wrong repo (or
    on nothing), so this must fail at plan time, not at apply time."""
    cfg = {"service_accounts": [{
        "name": "deployer",
        "resource_roles": {"artifact_repositories": {"backend": ["artifactregistry.writer"]}},
    }]}
    try:
        drive(P.ensure_resource_roles, cfg, lambda args: "exists")
    except SystemExit as e:
        assert "location" in str(e) and "backend" in str(e)
    else:
        raise AssertionError("expected a loud exit for a repository with no location")


def test_prune_resource_roles_removes_a_deleted_principal_from_a_topic():
    """Live on my-project 2026-08-24: `app.outbox.poke` still carried pubsub.publisher for
    `old-api-run`, the pre-rename SA. Project-scope-only pruning could never see it."""
    cfg = {"service_accounts": [
        {"name": "api-run",
         "resource_roles": {"pubsub_topics": {"app.outbox.poke": ["pubsub.publisher"]}}},
    ]}
    live = ("roles/pubsub.publisher,deleted:serviceAccount:old-api-run@p.iam."
            "gserviceaccount.com?uid=100000000000000000001\n"
            "roles/pubsub.publisher,serviceAccount:api-run@p.iam.gserviceaccount.com")
    out = drive(P.prune_resource_roles, cfg, lambda args: live)
    assert "would unbind roles/pubsub.publisher on topic app.outbox.poke" in out
    assert "old-api-run (deleted)" in out
    assert out.count("unbind") == 1, "the live, declared api-run binding must be kept"


def test_resource_policy_ignores_an_empty_policy():
    """A resource with no bindings prints a bare `,` under this flatten+csv pair (seen on both
    GAR repos and on an unbound subscription). Split naively that becomes a ('', '') pair."""
    P.gout = lambda args, project=None: ","
    assert P.resource_policy("secrets", "s", "p") == []


# ── resource_roles: Cloud Run services + KMS keys (2026-11-16) ───────────────
# `run_services` key is `<region>/<service>`: `gcloud run services describe` refuses a full
# resource name ("You must specify a region"), so the args carry `--region`. `kms_keys` key is
# `<location>/<keyring>/<key>`, addressed by full name with no --project (like GAR).

def _rr_cfg(kind, key, role):
    return {"service_accounts": [{"name": "api-run",
                                  "resource_roles": {kind: {key: [role]}}}]}


def _drive_absent(handler, cfg, stderr):
    """Run a handler through the REAL gout, with gcloud failing as a missing resource does."""
    core.DRY = True
    P.gout = _ORIG_GOUT
    P.gcloud = _raise_gcloud(stderr)
    with redirect_stdout(io.StringIO()):
        handler(cfg, "p")


def _expect_exit(fn, *needles, forbid="unknown resource_roles kind"):
    try:
        fn()
    except SystemExit as e:
        # a kind the registry does not know also exits loud; that is not the exit under test
        assert forbid not in str(e), f"kind not registered: {str(e)!r}"
        for n in needles:
            assert n in str(e), f"{n!r} not in {str(e)!r}"
    else:
        raise AssertionError("expected a loud exit")


def test_resource_roles_run_service_uses_region_flag():
    seen = []

    def gmap(args):
        seen.append(args)
        return "exists" if "describe" in args else ""

    out = drive(P.ensure_resource_roles,
                _rr_cfg("run_services", "asia-south1/api", "run.invoker"), gmap)
    assert seen[0] == ["run", "services", "describe", "api",
                       "--region", "asia-south1", "--project", "p"]
    assert "would" in out and "roles/run.invoker" in out and "asia-south1/api" in out


def test_resource_roles_run_service_absent_fails_loud():
    """Cloud Run says `Cannot find service [x]`, not NOT_FOUND, so it needs its own marker."""
    _expect_exit(lambda: _drive_absent(
        P.ensure_resource_roles, _rr_cfg("run_services", "asia-south1/api", "run.invoker"),
        "ERROR: (gcloud.run.services.describe) Cannot find service [api]"),
        "does not exist")


def test_resource_roles_run_service_key_shape_fails_loud():
    for key in ("api", "a/b/c", "/api", "asia-south1/"):
        _expect_exit(lambda k=key: drive(P.ensure_resource_roles,
                                         _rr_cfg("run_services", k, "run.invoker"),
                                         lambda args: "exists"),
                     "run_services")


def test_resource_roles_kms_key_builds_a_qualified_ref():
    seen = []

    def gmap(args):
        seen.append(args)
        return "exists" if "describe" in args else ""

    out = drive(P.ensure_resource_roles,
                _rr_cfg("kms_keys", "global/my-ring/my-key",
                        "cloudkms.cryptoKeyEncrypterDecrypter"), gmap)
    assert seen[0] == ["kms", "keys", "describe",
                       "projects/p/locations/global/keyRings/my-ring/cryptoKeys/my-key"]
    assert "--project" not in seen[0]
    assert "would" in out and "global/my-ring/my-key" in out


def test_resource_roles_kms_key_shape_fails_loud():
    for key in ("my-key", "global/my-key", "a/b/c/d", "global//my-key", "global/my-ring/"):
        _expect_exit(lambda k=key: drive(P.ensure_resource_roles,
                                         _rr_cfg("kms_keys", k, "cloudkms.admin"),
                                         lambda args: "exists"),
                     "kms_keys")


def test_resource_roles_kms_key_absent_fails_loud():
    _expect_exit(lambda: _drive_absent(
        P.ensure_resource_roles,
        _rr_cfg("kms_keys", "global/my-ring/my-key", "cloudkms.admin"),
        "ERROR: (gcloud.kms.keys.describe) NOT_FOUND: CryptoKey not found"),
        "does not exist")


def test_prune_resource_roles_on_run_service_keeps_allusers():
    cfg = {"service_accounts": [
        {"name": "deployer", "resource_roles": {"run_services": {"asia-south1/api": ["run.admin"]}}},
        {"name": "api-run"},
    ]}
    live = ("roles/run.admin,serviceAccount:deployer@p.iam.gserviceaccount.com\n"
            "roles/run.invoker,serviceAccount:api-run@p.iam.gserviceaccount.com\n"
            "roles/run.invoker,allUsers")
    out = drive(P.prune_resource_roles, cfg, lambda args: live)
    assert "would unbind roles/run.invoker" in out and "from api-run" in out
    assert "allUsers" not in out
    assert out.count("unbind") == 1


def test_principals_refuse_run_services_and_kms_keys():
    """ADR-008: humans are bound on service accounts only. Guard test: already true today
    (any kind but service_accounts is refused), must stay true once the kinds exist."""
    for kind, res in (("run_services", "asia-south1/api"),
                      ("kms_keys", "global/my-ring/my-key")):
        cfg = _principals_cfg(kind=kind, resource=res)
        _expect_exit(lambda c=cfg: drive(P.ensure_principals, c, lambda args: "exists"),
                     kind)


# ── resource_roles: Cloud Run jobs + Cloud Tasks queues (2026-11-20) ─────────
# `run_jobs` key `<region>/<job>` (same region rule as services; absent prints
# `Cannot find job [x].`). `cloudtasks_queues` key `<location>/<queue>` (absent prints
# `NOT_FOUND: Queue does not exist`, probed live).

def test_resource_roles_run_job_uses_region_flag():
    seen = []

    def gmap(args):
        seen.append(args)
        return "exists" if "describe" in args else ""

    out = drive(P.ensure_resource_roles,
                _rr_cfg("run_jobs", "asia-south1/sweep", "run.jobsExecutorWithOverrides"), gmap)
    assert seen[0] == ["run", "jobs", "describe", "sweep",
                       "--region", "asia-south1", "--project", "p"]
    assert "would" in out and "roles/run.jobsExecutorWithOverrides" in out \
        and "asia-south1/sweep" in out


def test_resource_roles_run_job_absent_fails_loud():
    _expect_exit(lambda: _drive_absent(
        P.ensure_resource_roles,
        _rr_cfg("run_jobs", "asia-south1/sweep", "run.jobsExecutorWithOverrides"),
        "ERROR: (gcloud.run.jobs.describe) Cannot find job [sweep]."),
        "does not exist")


def test_resource_roles_run_job_key_shape_fails_loud():
    for key in ("sweep", "a/b/c", "/sweep", "asia-south1/"):
        _expect_exit(lambda k=key: drive(P.ensure_resource_roles,
                                         _rr_cfg("run_jobs", k, "run.invoker"),
                                         lambda args: "exists"),
                     "run_jobs")


def test_resource_roles_cloudtasks_queue_uses_location_flag():
    seen = []

    def gmap(args):
        seen.append(args)
        return "exists" if "describe" in args else ""

    out = drive(P.ensure_resource_roles,
                _rr_cfg("cloudtasks_queues", "asia-south1/q", "cloudtasks.enqueuer"), gmap)
    assert seen[0] == ["tasks", "queues", "describe", "q",
                       "--location", "asia-south1", "--project", "p"]
    assert "would" in out and "roles/cloudtasks.enqueuer" in out and "asia-south1/q" in out


def test_resource_roles_cloudtasks_queue_absent_fails_loud():
    _expect_exit(lambda: _drive_absent(
        P.ensure_resource_roles,
        _rr_cfg("cloudtasks_queues", "asia-south1/q", "cloudtasks.enqueuer"),
        "ERROR: (gcloud.tasks.queues.describe) NOT_FOUND: Queue does not exist."),
        # unique to the engine's absent path; the stub stderr alone contains "does not exist"
        "Cloud Tasks queue 'asia-south1/q' does not exist")


def test_resource_roles_cloudtasks_queue_key_shape_fails_loud():
    for key in ("q", "a/b/c", "/q", "asia-south1/"):
        _expect_exit(lambda k=key: drive(P.ensure_resource_roles,
                                         _rr_cfg("cloudtasks_queues", k, "cloudtasks.enqueuer"),
                                         lambda args: "exists"),
                     "cloudtasks_queues")


def test_prune_resource_roles_on_run_job_removes_undeclared_sa_keeps_others():
    cfg = {"service_accounts": [
        {"name": "sweeper",
         "resource_roles": {"run_jobs": {"asia-south1/sweep": ["run.jobsExecutorWithOverrides"]}}},
        {"name": "other"},
    ]}
    live = ("roles/run.jobsExecutorWithOverrides,serviceAccount:sweeper@p.iam.gserviceaccount.com\n"
            "roles/run.developer,serviceAccount:other@p.iam.gserviceaccount.com\n"
            "roles/run.developer,user:someone@example.com")
    out = drive(P.prune_resource_roles, cfg, lambda args: live)
    assert "would unbind roles/run.developer" in out and "from other" in out
    assert "someone@example.com" not in out
    assert out.count("unbind") == 1


def test_principals_refuse_run_jobs_and_cloudtasks_queues():
    for kind, res in (("run_jobs", "asia-south1/sweep"),
                      ("cloudtasks_queues", "asia-south1/q")):
        cfg = _principals_cfg(kind=kind, resource=res)
        _expect_exit(lambda c=cfg: drive(P.ensure_principals, c, lambda args: "exists"),
                     kind)


def test_provisioner_kept_roles_include_the_resource_iam_role():
    assert "projects/p/roles/jgdResourceIamAdmin" in P.provisioner_kept_roles("p")


def test_provisioner_kept_roles_include_the_queue_iam_role():
    assert "projects/p/roles/jgdQueueIamAdmin" in P.provisioner_kept_roles("p")


# This block MUST stay at the very END of the file: it snapshots globals() at the moment it
# runs, so any test defined below it is silently never collected. It sat mid-file until
# 2026-08-24, hiding 20 of 37 tests — every resource_roles test among them — behind a green
# "17/17 passed". See DECISIONS 2026-08-24.


# ── fleet provisioner: the scope audit ───────────────────────────────────────
# A fleet-anchored provisioner's predefined roles live at an org/folder node, NOT on the
# project. prune_provisioner reads PROJECT bindings, so without the audit it would read a
# policy that legitimately contains almost nothing and print a clean run while policing
# nothing. These guard that it looks at the scope, and that it never mutates there.
FLEET_CFG = {"provisioner": {
    "service_account": "infra-provisioner-fleet@jgd-admin.iam.gserviceaccount.com",
    "scope": "organizations/123456789012"}}


def test_provisioner_identity_defaults_to_the_per_project_anchor():
    email, scope = P.provisioner_identity({}, "p")
    assert email == "infra-provisioner@p.iam.gserviceaccount.com", email
    assert scope is None, scope


def test_provisioner_identity_reads_the_fleet_block():
    email, scope = P.provisioner_identity(FLEET_CFG, "p")
    assert email == "infra-provisioner-fleet@jgd-admin.iam.gserviceaccount.com", email
    assert scope == "organizations/123456789012", scope


def _fleet_gmap(scope_roles):
    def gmap(args):
        j = " ".join(args)
        if "organizations" in j or "folders" in j:
            return "\n".join(scope_roles)
        return ""      # no project-level roles: the normal fleet shape
    return gmap


def test_scope_audit_reports_kept_roles_and_does_not_prune_them():
    out = drive(P.prune_provisioner, FLEET_CFG, _fleet_gmap([
        "organizations/123456789012/roles/jgdFleetSaAdmin",
        "roles/resourcemanager.projectIamAdmin",
        "roles/iam.workloadIdentityPoolAdmin",
        "organizations/123456789012/roles/jgdScopeIamViewer"]))
    assert "audit provisioner grants at organizations/123456789012" in out, out
    assert "keep organizations/123456789012/roles/jgdFleetSaAdmin" in out, out
    assert "UNDECLARED" not in out, out
    assert "keep roles/resourcemanager.projectIamAdmin" in out, out
    assert "jgdScopeIamViewer" in out, out
    # an empty project policy is EXPECTED here and must not read as a skip/failure
    assert "no project-level roles (expected" in out, out


def test_scope_audit_flags_the_old_predefined_sa_admin_as_undeclared():
    """After the re-anchor the fleet SA must not still hold roles/iam.serviceAccountAdmin (it can
    delete service accounts): a leftover binding is drift the audit reports and fails on."""
    try:
        out = drive(P.prune_provisioner, FLEET_CFG, _fleet_gmap([
            "organizations/123456789012/roles/jgdFleetSaAdmin",
            "roles/iam.serviceAccountAdmin"]))
    except SystemExit as e:
        assert "undeclared role roles/iam.serviceAccountAdmin" in str(e), e
    else:
        raise AssertionError("a leftover serviceAccountAdmin passed the scope audit:\n" + out)


def test_scope_audit_flags_an_undeclared_role_and_refuses_to_remove_it():
    try:
        out = drive(P.prune_provisioner, FLEET_CFG, _fleet_gmap([
            "organizations/123456789012/roles/jgdFleetSaAdmin",
            "roles/owner"]))
    except SystemExit as e:
        assert "undeclared" in str(e), e
    else:
        raise AssertionError("undeclared scope role did not fail the run:\n" + out)


def test_scope_audit_treats_an_empty_scope_policy_as_an_error_not_as_clean():
    """The SA is supposed to hold roles here. Empty means wrong scope or a vanished grant --
    the one thing it must not do is print nothing and look fine, so it FAILS the run and
    says why (not "undeclared role", which is a different problem)."""
    try:
        out = drive(P.prune_provisioner, FLEET_CFG, _fleet_gmap([]))
    except SystemExit as e:
        assert "no roles bound" in str(e), e
    else:
        raise AssertionError("an empty scope policy passed as clean:\n" + out)


def test_per_project_provisioner_is_unchanged_by_the_fleet_support():
    live = ["roles/resourcemanager.projectIamAdmin", "roles/editor"]
    out = drive(P.prune_provisioner, {}, lambda args: "\n".join(live))
    assert "keep roles/resourcemanager.projectIamAdmin" in out, out
    assert "roles/editor" in out, out
    assert "audit provisioner grants" not in out, "no scope configured; must not audit"


def test_one_role_per_set_iam_policy_call():
    """LOAD-BEARING FOR THE IAM CONDITION, not a style preference.

    The fleet provisioner's projectIamAdmin binding is constrained by
    `modifiedGrantsByRole ... hasOnly([...])`, capped at 10 roles. More than 10 roles means
    several conditional BINDINGS, and a setIamPolicy call touching roles from two groups
    satisfies NEITHER hasOnly() and is denied. Binding one role per call is what keeps that
    from happening -- batch them and provisioning breaks with a permission error that looks
    nothing like its cause. See bootstrap/grantable-roles.txt.
    """
    cfg = {"service_accounts": [{"name": "sa1",
                                 "roles": ["run.developer", "pubsub.admin", "logging.logWriter"]}]}
    calls = []
    core.DRY = False
    P.gout = lambda args, project=None: "exists" if "describe" in args else ""
    P.gcloud = lambda args, project=None, check=True: calls.append(args) or _Ok()
    buf = io.StringIO()
    with redirect_stdout(buf):
        P.ensure_service_accounts(cfg, "p")
    core.DRY = True
    binds = [a for a in calls if "add-iam-policy-binding" in a]
    assert len(binds) == 3, "expected one binding call per role, got %d" % len(binds)
    for a in binds:
        roles = [x for x in a if x.startswith("--role=")]
        assert len(roles) == 1, "a single call bound %d roles: %s" % (len(roles), roles)
    assert not any("set-iam-policy" in " ".join(a) for a in calls), (
        "set-iam-policy replaces a whole policy document, which modifies many roles in one "
        "call and cannot satisfy a hasOnly() condition")


class _Ok:
    returncode = 0
    stdout = ""
    stderr = ""


def _capture(handler, cfg, gout_map, project="p"):
    """Run a handler for REAL (not dry-run) against stubs, returning the gcloud argv lists.
    Dry-run prints only the human label, never the args, so anything asserting on FLAGS
    (metadata, conditions) has to inspect the calls themselves."""
    calls = []
    core.DRY = False
    P.gout = lambda args, project=None: gout_map(args)
    P.gcloud = lambda args, project=None, check=True: calls.append(args) or _Ok()
    buf = io.StringIO()
    try:
        with redirect_stdout(buf):
            handler(cfg, project)
    finally:
        core.DRY = True
    return calls


def test_service_account_metadata_is_reconciled_not_only_created():
    """Metadata used to be written at create ONLY, so editing a config's `description:`
    never reached GCP: an audit found six SAs still carrying their bare id as displayName
    while the config described them properly. An existing SA whose metadata has drifted
    must be UPDATED, not reported ok."""
    cfg = {"service_accounts": [{"name": "sa1", "description": "CI releaser (owner: platform)",
                                 "roles": []}]}
    calls = _capture(P.ensure_service_accounts, cfg,
                     lambda args: "sa1\t" if "describe" in args else "")
    upd = [a for a in calls if "update" in a]
    assert upd, "drifted metadata was not updated: %s" % calls
    flat = " ".join(upd[0])
    assert "CI releaser (owner: platform)" in flat, flat
    assert P.PROVENANCE in flat, flat


def test_every_created_resource_carries_provenance():
    """A console reader must be able to tell what manages a resource. Audited 2026-08-30:
    provenance was determinable for ZERO resources in the fleet."""
    sa = _capture(P.ensure_service_accounts,
                  {"service_accounts": [{"name": "newsa", "roles": []}]}, lambda args: "")
    wif = _capture(P.ensure_wif,
                   {"project": {"github_org": "ExampleOrg", "gcp_number": "42"},
                    "wif": {"pool": "github-actions", "provider": "github"}},
                   lambda args: "")
    creates = [a for a in sa + wif if "create" in a or "create-oidc" in a]
    assert creates, "nothing was created"
    for a in creates:
        flat = " ".join(a)
        assert P.PROVENANCE in flat, "created without provenance: %s" % flat
        assert "--display-name=" in flat, "created without a displayName: %s" % flat


def test_description_is_clipped_on_bytes_not_characters():
    """256-byte limit. A raw [:n] on a multibyte string fails create with INVALID_ARGUMENT."""
    long_purpose = "\u2014" * 300          # em-dashes: 3 bytes each
    got = P._described(long_purpose)
    assert len(got.encode("utf-8")) <= P._DESCRIPTION_MAX, len(got.encode("utf-8"))
    got.encode("utf-8").decode("utf-8")   # must not be a partial trailing char


def test_metadata_reconcile_converges():
    """The first version of this compared against a custom `delimiter=` that gcloud silently
    IGNORES (it emits a TAB), so have_desc was always empty, every SA compared as drifted, and
    an apply rewrote identical metadata forever. A reconcile that never converges is a bug even
    when every write is correct -- so assert the SETTLED state plans nothing."""
    cfg = {"service_accounts": [{"name": "sa1", "description": "CI releaser (owner: platform)",
                                 "roles": []}]}
    settled = "%s\t%s" % (P._clip("CI releaser (owner: platform)", P._DISPLAY_NAME_MAX),
                          P._described("CI releaser (owner: platform)"))
    calls = _capture(P.ensure_service_accounts, cfg,
                     lambda args: settled if "describe" in args else "")
    assert not [a for a in calls if "update" in a], \
        "already-correct metadata still planned an update: %s" % calls


def test_metadata_reconcile_tolerates_a_trailing_space_from_clipping():
    """A byte-clip landing on a space leaves a trailing space that GCP trims on write; without
    stripping both sides that also never converges."""
    purpose = "x" * 99 + " tail"
    cfg = {"service_accounts": [{"name": "sa1", "description": purpose, "roles": []}]}
    settled = "%s\t%s" % (P._clip(purpose, P._DISPLAY_NAME_MAX).strip(), P._described(purpose))
    calls = _capture(P.ensure_service_accounts, cfg,
                     lambda args: settled if "describe" in args else "")
    assert not [a for a in calls if "update" in a], \
        "trailing-space clip planned a needless update: %s" % calls


def _drive_run(tmpdir, plan, prune=False, apply=False):
    """Run provision.run() end-to-end against a stub provider, and return its full stdout.

    The trailer is only observable from a whole run, so these tests drive the CLI
    orchestration rather than a single handler. `plan` is a 0-arg callable that stands in
    for a subsystem: it calls core.do/core.undo to declare what the run would change.
    """
    import provision

    os.makedirs(os.path.join(tmpdir, "projects", "p"), exist_ok=True)
    with open(os.path.join(tmpdir, "projects", "p", "config.yaml"), "w") as fh:
        fh.write("project_id: stub\n")

    class _Stub:
        HANDLERS = {"sub": lambda target, ctx: plan()}
        PRUNERS = {"sub": lambda target, ctx: plan()}
        context = staticmethod(lambda target: "ctx")
        preflight = staticmethod(lambda ctx: True)
        label = staticmethod(lambda key, target, ctx: f"project: {key}")

    orig_providers, orig_root = provision.PROVIDERS, os.environ.get("PROVISION_CONFIG_ROOT")
    provision.PROVIDERS = {"gcp": _Stub}
    os.environ["PROVISION_CONFIG_ROOT"] = tmpdir
    buf = io.StringIO()
    try:
        with redirect_stdout(buf):
            provision.run("p", apply=apply, prune=prune)
    finally:
        provision.PROVIDERS = orig_providers
        os.environ.pop("PROVISION_CONFIG_ROOT", None)
        if orig_root is not None:
            os.environ["PROVISION_CONFIG_ROOT"] = orig_root
        core.DRY = True
    return buf.getvalue()


def test_prune_dry_run_trailer_reports_the_removals_it_planned():
    """REGRESSION: the trailer said 'no removals' while the body planned one.

    Observed on infra-provisioning run 33943386538 — the plan printed
    `~ would unbind roles/artifactregistry.repoAdmin from github-cleaner` and the run still
    closed with 'prune dry-run complete — no removals.' A reader trusting the summary would
    conclude the prune was a no-op and skip it.
    """
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        out = _drive_run(td, lambda: core.undo(lambda: None, "unbind roles/x from sa"), prune=True)
    assert "would unbind roles/x" in out, out
    assert "no removals" not in out, \
        "trailer claims no removals while the body planned one:\n%s" % out
    assert "1 removal" in out, out


def test_dry_run_trailer_reports_the_changes_it_planned():
    """Same defect on the additive branch: 'dry-run complete — no changes.' was printed
    unconditionally, including on the run that planned the artifactregistry.admin bind."""
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        out = _drive_run(td, lambda: core.do(lambda: None, "bind roles/x to sa"))
    assert "would bind roles/x" in out, out
    assert "no changes" not in out, \
        "trailer claims no changes while the body planned one:\n%s" % out
    assert "1 change" in out, out


def test_trailers_still_say_none_when_nothing_is_planned():
    """The zero case must keep reading as zero — the fix must not invert the bug."""
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        assert "no removals" in _drive_run(td, lambda: None, prune=True)
        assert "no changes" in _drive_run(td, lambda: None)


def test_mutation_count_does_not_leak_between_runs():
    """The counter is module state, so a second run must not inherit the first one's total."""
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        _drive_run(td, lambda: core.do(lambda: None, "bind roles/x to sa"))
        second = _drive_run(td, lambda: None)
    assert "no changes" in second, "count leaked into the next run:\n%s" % second


# ── principals: a HUMAN/GROUP member on one service account (ADR-008) ────────
# The gap these close: every member the provider built was `serviceAccount:{email}`, so a
# human could be granted nothing — which is how `log-reader` shipped as three SAs nobody
# could impersonate (PERMISSION_DENIED on iam.serviceAccounts.getAccessToken, 2026-09-06).
# Narrow by construction: kind `service_accounts` only, role must be allow-listed, member
# must carry a `user:`/`group:` prefix. IAM does NOT enforce any of that — the file and the
# reviewer do (modifiedGrantsByRole covers project/folder/org policies, not SA policies).

_TOKEN_CREATOR = "roles/iam.serviceAccountTokenCreator"


def _principals_cfg(member="user:someone@example.com", roles=("iam.serviceAccountTokenCreator",),
                    kind="service_accounts", resource="log-reader"):
    return {
        "service_accounts": [{"name": "log-reader", "roles": ["logging.viewer"]}],
        "principals": [{"member": member,
                        "resource_roles": {kind: {resource: list(roles)}}}],
    }


def test_principals_binds_missing_role():
    out = drive(P.ensure_principals, _principals_cfg(),
                lambda args: "exists" if "describe" in args else "")
    assert (f"would   bind {_TOKEN_CREATOR} on service account log-reader "
            f"→ user:someone@example.com") in out


def test_principals_idempotent_when_present():
    def gmap(args):
        if "describe" in args:
            return "exists"
        return f"{_TOKEN_CREATOR},user:someone@example.com"

    out = drive(P.ensure_principals, _principals_cfg(), gmap)
    assert f"✓   service account log-reader: {_TOKEN_CREATOR}" in out
    assert "would" not in out


def test_principals_rejects_non_allowlisted_role():
    """The allow-list is the ONLY mechanical control here, so it must fail at plan time."""
    cfg = _principals_cfg(roles=("owner",))
    try:
        drive(P.ensure_principals, cfg, lambda args: "exists")
    except SystemExit as e:
        assert "roles/owner" in str(e) and "principal-grantable-roles.txt" in str(e)
    else:
        raise AssertionError("expected a loud exit for a role outside the allow-list")


def test_principals_rejects_service_account_member():
    cfg = _principals_cfg(member="serviceAccount:rotator@p.iam.gserviceaccount.com")
    try:
        drive(P.ensure_principals, cfg, lambda args: "exists")
    except SystemExit as e:
        assert "resource_roles" in str(e)
    else:
        raise AssertionError("expected a loud exit for a serviceAccount: member")


def test_principals_rejects_bare_member():
    """A bare string is passed to gcloud verbatim, which would bind something unintended."""
    cfg = _principals_cfg(member="someone@example.com")
    try:
        drive(P.ensure_principals, cfg, lambda args: "exists")
    except SystemExit as e:
        assert "user:" in str(e) and "group:" in str(e)
    else:
        raise AssertionError("expected a loud exit for a member with no principal prefix")


def test_principals_rejects_unknown_kind():
    cfg = _principals_cfg(kind="secrets", resource="app-secrets")
    try:
        drive(P.ensure_principals, cfg, lambda args: "exists")
    except SystemExit as e:
        assert "service_accounts" in str(e)
    else:
        raise AssertionError("expected a loud exit for a kind other than service_accounts")


def test_principals_absent_target_sa_fails_loud():
    """Mirrors ensure_resource_roles: we BIND, never create — and a silent skip would make
    a clean plan a lie about access that does not exist."""
    cfg = _principals_cfg()
    del cfg["service_accounts"]          # the account is NOT declared here: the exit stands
    try:
        drive(P.ensure_principals, cfg, lambda args: "")
    except SystemExit as e:
        assert "log-reader" in str(e)
    else:
        raise AssertionError("expected a loud exit for an absent service account")


def _apply_principals(cfg, gmap):
    """Run ensure_principals as an APPLY with gout stubbed from gmap; (out, SystemExit message or
    None, recorded gcloud argv). Restores the dry-run gate for the tests after it."""
    core.DRY = False
    calls = []
    P.gout = lambda args, project=None: gmap(args)
    P.gcloud = lambda args, project=None, check=True: calls.append(list(args)) or \
        subprocess.CompletedProcess(args, 0, "", "")
    buf, msg = io.StringIO(), None
    try:
        with redirect_stdout(buf):
            try:
                P.ensure_principals(cfg, "p")
            except SystemExit as e:
                msg = str(e)
    finally:
        core.DRY = True
    return buf.getvalue(), msg, calls


def test_principals_dry_run_would_bind_for_same_config_sa():
    """A from-empty dry-run: the account is declared in the same config, so the apply creates it
    first. Plan one `~ would` line per role (counted), read no policy, go on."""
    core.MUTATIONS = 0
    reads = []

    def gmap(args):
        reads.append(list(args))
        return ""
    out = drive(P.ensure_principals, _principals_cfg(), gmap)
    assert (f"  ~ would   bind {_TOKEN_CREATOR} on service account log-reader "
            f"→ user:someone@example.com") in out, out
    assert core.MUTATIONS == 1, core.MUTATIONS
    assert not any("get-iam-policy" in a for a in reads), reads


def test_principals_dry_run_goes_on_to_the_next_principal_after_an_absent_declared_sa():
    cfg = _principals_cfg()
    cfg["principals"].append({"member": "group:ops@example.com",
                              "resource_roles": {"service_accounts": {
                                  "log-reader": ["iam.serviceAccountTokenCreator"]}}})
    out = drive(P.ensure_principals, cfg, lambda args: "")
    assert out.count("~ would") == 2 and "group:ops@example.com" in out, out


def test_principals_still_exits_for_undeclared_sa():
    """Declared here is the only reason to plan an absent account: an undeclared one exits in a
    dry-run and in an apply, with today's message. A `retire: true` entry is not declared."""
    for retired in (False, True):
        cfg = _principals_cfg()
        cfg["service_accounts"] = [{"name": "log-reader", "retire": True}] if retired else []
        try:
            drive(P.ensure_principals, cfg, lambda args: "")
        except SystemExit as e:
            assert ("principals: service account 'log-reader' does not exist in p. Declare it "
                    "under `service_accounts:`") in str(e), str(e)
        else:
            raise AssertionError("expected a loud exit in a dry-run")
        out, msg, calls = _apply_principals(cfg, lambda args: "")
        assert msg and "does not exist in p" in msg and calls == [], (msg, calls)


def test_principals_apply_still_exits_when_a_declared_account_is_absent():
    """In an apply `service_accounts` has just created the account; one that is still absent
    after the wait is a failure, never a plan."""
    out, msg, calls = _apply_principals(_principals_cfg(), lambda args: "")
    assert msg and "principals: service account 'log-reader' does not exist in p" in msg, (msg, out)
    assert calls == [], calls


def test_principals_none_declared_skips():
    out = drive(P.ensure_principals, {"service_accounts": [{"name": "sa1"}]},
                lambda args: "exists")
    assert "no principals declared" in out


def test_prune_principals_removes_undeclared():
    """Only a member AND resource the config declares: the human is declared and the SA is
    declared, but this particular role is not, so it goes."""
    cfg = _principals_cfg()
    live = (f"{_TOKEN_CREATOR},user:someone@example.com\n"
            "roles/iam.serviceAccountUser,user:someone@example.com")
    out = drive(P.prune_principals, cfg, lambda args: live)
    assert ("would unbind roles/iam.serviceAccountUser on service account log-reader "
            "from user:someone@example.com") in out
    assert _TOKEN_CREATOR not in out.split("would unbind")[-1]   # declared → kept


def test_prune_principals_leaves_foreign_human_bindings():
    """The important negative. Two human subjects so it cannot pass vacuously: the declared
    member's undeclared role is pruned, a DIFFERENT person's binding on the same SA survives.
    Service-account members are prune_resource_roles'/prune_act_as' business, not this one's."""
    cfg = _principals_cfg()
    live = (f"{_TOKEN_CREATOR},user:someone@example.com\n"
            "roles/iam.serviceAccountUser,user:someone@example.com\n"
            f"{_TOKEN_CREATOR},user:stranger@example.com\n"
            "roles/iam.serviceAccountUser,serviceAccount:rotator@p.iam.gserviceaccount.com")
    out = drive(P.prune_principals, cfg, lambda args: live)
    assert ("would unbind roles/iam.serviceAccountUser on service account log-reader "
            "from user:someone@example.com") in out
    assert "stranger@example.com" not in out          # another human's grant → untouched
    assert "rotator@" not in out                      # an SA member → another pruner's job


def test_prune_principals_none_declared_skips():
    out = drive(P.prune_principals, {"service_accounts": [{"name": "sa1"}]},
                lambda args: "")
    assert "no principals declared" in out


def test_principal_grantable_roles_is_seeded_with_exactly_token_creator():
    """Widening this file is the whole risk surface — IAM will not stop a bad entry."""
    assert P.principal_grantable_roles() == {_TOKEN_CREATOR}


# ── `{scope}`: provisioner custom roles at the provisioner's REACH ───────────
def test_kept_roles_with_an_org_scope_name_the_org_roles():
    keep = P.provisioner_kept_roles("my-project", scope="organizations/123")
    for rid in ("jgdSecretIamAdmin", "jgdResourceIamAdmin", "jgdQueueIamAdmin", "jgdGarIamAdmin", "jgdProjectBaseline"):
        assert f"organizations/123/roles/{rid}" in keep, keep
        assert f"projects/my-project/roles/{rid}" not in keep, keep
    assert not any("{" in r for r in keep), keep


def test_kept_roles_without_a_scope_keep_the_project_form():
    keep = P.provisioner_kept_roles("my-project")
    assert "projects/my-project/roles/jgdSecretIamAdmin" in keep
    assert not any("{" in r for r in keep), keep


def _scoped_cfg(org):
    return {"provisioner": {"service_account": "fleet@host.iam.gserviceaccount.com",
                            "scope": f"organizations/{org}"}}


def _org_gmap(scope_roles, project_roles=()):
    def gmap(args):
        j = " ".join(args)
        if "organizations" in j or "folders" in j:
            return "\n".join(scope_roles)
        return "\n".join(project_roles)
    return gmap


def test_two_orgs_audit_independently():
    org_a_role = "organizations/123/roles/jgdSecretIamAdmin"
    ok = drive(P.prune_provisioner, _scoped_cfg("123"), _org_gmap([org_a_role]))
    assert f"keep {org_a_role}" in ok, ok
    try:
        out = drive(P.prune_provisioner, _scoped_cfg("456"), _org_gmap([org_a_role]))
    except SystemExit as e:
        assert f"undeclared role {org_a_role}" in str(e), e
    else:
        raise AssertionError("org A's role passed the audit at org B:\n" + out)


def test_prune_under_an_org_scope_keeps_and_warns_on_the_legacy_project_copy():
    legacy = "projects/p/roles/jgdSecretIamAdmin"
    out = drive(P.prune_provisioner, _scoped_cfg("123"),
                _org_gmap(["organizations/123/roles/jgdSecretIamAdmin"], [legacy]))
    assert f"keep {legacy}" in out, out
    assert "legacy per-project copy of jgdSecretIamAdmin; remove it once the role is bound at the scope" in out, out
    assert "would unbind" not in out, out


def test_prune_under_an_org_scope_still_removes_an_unrelated_project_role():
    out = drive(P.prune_provisioner, _scoped_cfg("123"),
                _org_gmap(["organizations/123/roles/jgdSecretIamAdmin"], ["roles/editor"]))
    assert "would unbind roles/editor" in out, out


# ── bind retry (create-then-bind race; DECISIONS 2026-12-07) ─────────────────
RACE = "ERROR: (gcloud.projects.add-iam-policy-binding) INVALID_ARGUMENT: Service account {sa} does not exist."
SA_NOT_FOUND = "ERROR: (gcloud.iam.service-accounts.add-iam-policy-binding) NOT_FOUND: Resource {sa} not found."
DENIED = "ERROR: PERMISSION_DENIED: caller lacks iam.serviceAccounts.setIamPolicy"


def _race_run(handlers, cfg, fail=None, live=(), lag=None, dry=False, seed=()):
    """Run handlers (each `(cfg, project)`) against a stateful gcloud stub. `live` SAs exist before
    the run; `fail(n, args)` returns stderr for the n-th bind call (1-based) or None; `lag` maps an
    email to how many `describe`s still read as absent after its create. Returns the state dict
    plus the printed output; SystemExit is captured as st["exit"]."""
    st = {"live": set(live), "calls": [], "binds": [], "sleeps": [], "exit": None, "lag": dict(lag or {})}

    def gcloud(args, project=None, check=True):
        st["calls"].append(args)
        if args[:3] == ["iam", "service-accounts", "create"]:
            st["live"].add(P.sa_email(args[3], "p"))
        if "add-iam-policy-binding" in args:
            st["binds"].append(args)
            err = fail(len(st["binds"]), args) if fail else None
            if err:
                raise subprocess.CalledProcessError(1, ["gcloud"], stderr=err)
        return _Ok()

    def gout(args, project=None):
        if args[:2] == ["iam", "service-accounts"] and args[2] == "describe":
            email = args[3]
            if email not in st["live"]:
                return ""
            if st["lag"].get(email, 0) > 0:
                st["lag"][email] -= 1
                return ""
            if "--format=value(displayName,description)" in args:
                return email.split("@")[0] + "\t" + P._described("")
            return email
        if "describe" in args:
            return "exists"
        return ""

    saved = (P.gout, P.gcloud, P._sleep)
    P.gout, P.gcloud, P._sleep = gout, gcloud, st["sleeps"].append
    core.DRY, core.MUTATIONS = dry, 0
    P._CREATED.clear()
    P._CREATED.update(seed)      # pre-seeded AFTER the helper's own clear: only the handler can drop it
    buf = io.StringIO()
    try:
        with redirect_stdout(buf):
            try:
                for h in handlers:
                    h(cfg, "p")
            except SystemExit as e:
                st["exit"] = str(e)
    finally:
        P.gout, P.gcloud, P._sleep = saved
        core.DRY = True
    st["out"], st["mutations"] = buf.getvalue(), core.MUTATIONS
    return st


def _first(err, sa="x@p.iam.gserviceaccount.com"):
    return lambda n, args: err.format(sa=sa) if n == 1 else None


def _sa_cfg(**extra):
    return {"service_accounts": [{"name": "x", "roles": ["run.admin"], **extra}]}


def test_bind_retried_when_it_races_a_new_sa():
    st = _race_run([P.ensure_service_accounts], _sa_cfg(), fail=_first(RACE))
    assert st["exit"] is None, st["exit"]
    assert len(st["binds"]) == 2, st["binds"]
    assert st["sleeps"] == [2], st["sleeps"]
    assert st["mutations"] == 2, st["mutations"]      # create + ONE bind, however many attempts


def test_bind_permission_denied_fails_at_once():
    st = _race_run([P.ensure_service_accounts], _sa_cfg(), fail=_first(DENIED))
    assert st["exit"] and "PERMISSION_DENIED" in st["exit"], st["exit"]
    assert len(st["binds"]) == 1 and st["sleeps"] == [], (st["binds"], st["sleeps"])


def test_bind_gives_up_after_seven_attempts_and_says_it_waited():
    sa = "x@p.iam.gserviceaccount.com"
    st = _race_run([P.ensure_service_accounts], _sa_cfg(),
                   fail=lambda n, args: RACE.format(sa=sa))
    assert len(st["binds"]) == 7, len(st["binds"])
    assert st["sleeps"] == [2, 4, 8, 16, 30, 30], st["sleeps"]
    assert st["exit"] and sa in st["exit"] and "waited 90 s for" in st["exit"], st["exit"]
    assert "does not exist" in st["exit"], st["exit"]     # gcloud's own text is kept


def test_bind_naming_a_preexisting_sa_is_not_retried():
    st = _race_run([P.ensure_service_accounts], _sa_cfg(),
                   fail=_first(RACE), live=["x@p.iam.gserviceaccount.com"])
    assert st["exit"] and "does not exist" in st["exit"], st["exit"]
    assert len(st["binds"]) == 1 and st["sleeps"] == [], (st["binds"], st["sleeps"])


def test_dry_run_never_waits_calls_or_records_a_created_sa():
    st = _race_run([P.ensure_service_accounts], _sa_cfg(), dry=True)
    assert st["calls"] == [] and st["sleeps"] == [], st
    assert not P._CREATED, P._CREATED


def test_created_set_is_reset_at_the_start_of_each_run():
    st = _race_run([P.ensure_service_accounts], _sa_cfg(), seed=["x@p.iam.gserviceaccount.com"],
                   fail=_first(RACE), live=["x@p.iam.gserviceaccount.com"])
    # x existed before this run; a stale seed left over from an earlier run must not make its bind retry
    assert len(st["binds"]) == 1 and st["sleeps"] == [], (st["binds"], st["sleeps"])
    assert not P._CREATED, P._CREATED


def test_bind_on_an_sa_with_only_the_member_new_fails_at_once():
    # `deployer` is new, the act_as target `runtme` (a typo) never existed: NOT_FOUND is about the target
    cfg = {"service_accounts": [{"name": "deployer", "act_as": ["runtme"]}]}
    st = _race_run([P.ensure_service_accounts, P.ensure_act_as], cfg,
                   fail=lambda n, args: SA_NOT_FOUND.format(sa="runtme@p.iam.gserviceaccount.com"))
    assert st["exit"] and "NOT_FOUND" in st["exit"] and "waited" not in st["exit"], st["exit"]
    assert len(st["binds"]) == 1 and st["sleeps"] == [], (st["binds"], st["sleeps"])


def test_give_up_names_the_sa_actually_waited_for():
    cfg = {"service_accounts": [{"name": "dep", "act_as": ["run1"]}, {"name": "run1"}]}
    st = _race_run([P.ensure_service_accounts, P.ensure_act_as], cfg,
                   fail=lambda n, args: SA_NOT_FOUND.format(sa="run1@p.iam.gserviceaccount.com"))
    assert st["exit"] and "waited 90 s for run1@p.iam.gserviceaccount.com to appear" in st["exit"], st["exit"]
    assert "dep@p" not in st["exit"].split("waited")[1], st["exit"]


def test_retry_matches_the_exact_sa_not_a_longer_name_ending_in_it():
    # `run` is new; `api-run` existed. A bind naming only api-run must not retry because `run@p…`
    # is a substring of `serviceAccount:api-run@p…`.
    cfg = {"service_accounts": [{"name": "run"}, {"name": "api-run", "roles": ["run.admin"]}]}
    st = _race_run([P.ensure_service_accounts], cfg, live=["api-run@p.iam.gserviceaccount.com"],
                   fail=lambda n, args: RACE.format(sa="api-run@p.iam.gserviceaccount.com"))
    assert st["exit"] and "does not exist" in st["exit"] and "waited" not in st["exit"], st["exit"]
    assert len(st["binds"]) == 1 and st["sleeps"] == [], (st["binds"], st["sleeps"])


def test_not_found_on_a_project_or_secret_bind_is_not_retried():
    st = _race_run([P.ensure_service_accounts], _sa_cfg(), fail=_first(SA_NOT_FOUND))
    assert st["exit"] and len(st["binds"]) == 1 and st["sleeps"] == [], st
    cfg = {"service_accounts": [{"name": "app", "resource_roles": {
        "secrets": {"s1": ["secretmanager.secretAccessor"]}}}]}
    st = _race_run([P.ensure_service_accounts, P.ensure_resource_roles], cfg,
                   fail=_first(SA_NOT_FOUND, "app@p.iam.gserviceaccount.com"))
    assert st["exit"] and len(st["binds"]) == 1 and st["sleeps"] == [], st


def test_each_retry_prints_a_line():
    st = _race_run([P.ensure_service_accounts], _sa_cfg(), fail=_first(RACE))
    assert "bind raced new SA x@p.iam.gserviceaccount.com; retry 1/6 in 2s" in st["out"], st["out"]


def test_describe_give_up_says_it_waited():
    sa = "tgt@p.iam.gserviceaccount.com"
    cfg = {"service_accounts": [
        {"name": "app", "resource_roles": {"service_accounts": {"tgt": ["iam.serviceAccountUser"]}}},
        {"name": "tgt"}]}
    st = _race_run([P.ensure_service_accounts, P.ensure_resource_roles], cfg, lag={sa: 99})
    assert st["sleeps"] == [2, 4, 8, 16, 30, 30], st["sleeps"]
    assert st["exit"] and f"waited at least 90 s for {sa} to appear" in st["exit"], st["exit"]
    cfg = _principals_cfg()
    st = _race_run([P.ensure_service_accounts, P.ensure_principals], cfg,
                   lag={"log-reader@p.iam.gserviceaccount.com": 99})
    assert st["exit"] and "waited at least 90 s for log-reader@p.iam.gserviceaccount.com to appear" in st["exit"], st["exit"]


def test_act_as_bind_retried_with_two_new_sas():
    cfg = {"service_accounts": [{"name": "dep", "act_as": ["run1"]}, {"name": "run1"}]}
    st = _race_run([P.ensure_service_accounts, P.ensure_act_as], cfg,
                   fail=_first(SA_NOT_FOUND, "run1@p.iam.gserviceaccount.com"))
    assert st["exit"] is None, st["exit"]
    assert len(st["binds"]) == 2 and st["sleeps"] == [2], (st["binds"], st["sleeps"])
    assert all("run1@p.iam.gserviceaccount.com" in b for b in st["binds"]), st["binds"]


def test_resource_role_bind_on_a_secret_retried_for_a_new_sa_member():
    cfg = {"service_accounts": [{"name": "app", "resource_roles": {
        "secrets": {"s1": ["secretmanager.secretAccessor"]}}}]}
    st = _race_run([P.ensure_service_accounts, P.ensure_resource_roles], cfg,
                   fail=_first(RACE, "app@p.iam.gserviceaccount.com"))
    assert st["exit"] is None, st["exit"]
    assert len(st["binds"]) == 2 and st["sleeps"] == [2], (st["binds"], st["sleeps"])


def test_resource_role_bind_on_a_new_sa_retried_on_not_found():
    cfg = {"service_accounts": [
        {"name": "app", "resource_roles": {"service_accounts": {"tgt": ["iam.serviceAccountUser"]}}},
        {"name": "tgt"}]}
    st = _race_run([P.ensure_service_accounts, P.ensure_resource_roles], cfg,
                   fail=_first(SA_NOT_FOUND, "tgt@p.iam.gserviceaccount.com"))
    assert st["exit"] is None, st["exit"]
    assert len(st["binds"]) == 2 and st["sleeps"] == [2], (st["binds"], st["sleeps"])


def test_resource_roles_describe_lag_on_a_new_sa_is_waited_out():
    cfg = {"service_accounts": [
        {"name": "app", "resource_roles": {"service_accounts": {"tgt": ["iam.serviceAccountUser"]}}},
        {"name": "tgt"}]}
    st = _race_run([P.ensure_service_accounts, P.ensure_resource_roles], cfg,
                   lag={"tgt@p.iam.gserviceaccount.com": 2})
    assert st["exit"] is None, st["exit"]
    assert st["sleeps"] == [2, 4], st["sleeps"]
    assert len(st["binds"]) == 1, st["binds"]


def test_resource_roles_describe_of_a_preexisting_missing_sa_still_fails_at_once():
    cfg = {"service_accounts": [
        {"name": "app", "resource_roles": {"service_accounts": {"tgt": ["iam.serviceAccountUser"]}}}]}
    st = _race_run([P.ensure_service_accounts, P.ensure_resource_roles], cfg)
    assert st["exit"] and "does not exist" in st["exit"], st["exit"]
    assert st["sleeps"] == [], st["sleeps"]


def test_principal_bind_on_a_new_sa_retried():
    cfg = _principals_cfg()
    cfg["service_accounts"][0]["roles"] = []      # keep the failing bind to the principal's own
    st = _race_run([P.ensure_service_accounts, P.ensure_principals], cfg,
                   fail=_first(SA_NOT_FOUND, "log-reader@p.iam.gserviceaccount.com"))
    assert st["exit"] is None, st["exit"]
    assert len(st["binds"]) == 2 and st["sleeps"] == [2], (st["binds"], st["sleeps"])


def test_principals_describe_lag_on_a_new_sa_is_waited_out():
    st = _race_run([P.ensure_service_accounts, P.ensure_principals], _principals_cfg(),
                   lag={"log-reader@p.iam.gserviceaccount.com": 1})
    assert st["exit"] is None, st["exit"]
    assert st["sleeps"] == [2], st["sleeps"]


def test_wif_bind_on_a_new_sa_retried():
    cfg = {"project": {"github_org": "org", "gcp_number": "1"},
           "wif": {"pool": "pl", "provider": "pr"},
           "service_accounts": [{"name": "x", "wif_repos": ["org/repo"]}]}
    st = _race_run([P.ensure_service_accounts, P.ensure_wif], cfg,
                   fail=_first(SA_NOT_FOUND, "x@p.iam.gserviceaccount.com"))
    assert st["exit"] is None, st["exit"]
    assert len(st["binds"]) == 2 and st["sleeps"] == [2], (st["binds"], st["sleeps"])


def test_from_empty_dry_run_runs_every_handler():
    """A project with nothing in it: every read is empty. The dry-run must plan the whole config,
    not stop at the first block that binds on an account the apply would create."""
    cfg = {"project": {"gcp_id": "p", "github_org": "org", "gcp_number": "42"},
           "wif": {"pool": "pl", "provider": "pr"},
           "service_accounts": [{"name": "log-reader", "roles": ["logging.viewer"]},
                                {"name": "api-run"},
                                {"name": "ci", "wif_repos": ["org/repo"], "act_as": ["api-run"]}],
           "principals": _principals_cfg()["principals"]}
    core.MUTATIONS = 0
    out = ""
    for name, handler in P.HANDLERS.items():
        out += drive(handler, cfg, lambda args: "42" if args[:2] == ["projects", "describe"] else "")
    for name in P.HANDLERS:
        header = {"sa_audit": "sa_audit:", "secret_audit": "secret_audit:"}.get(name, f"{name}:")
        assert header in out, (name, out)
    assert "~ would   bind roles/iam.serviceAccountTokenCreator on service account log-reader" in out, out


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
        except BaseException as e:                 # SystemExit included: a handler that bails
            failed += 1                            # must fail ONE test, not abort the suite
            print(f"ERROR {fn.__name__}: {type(e).__name__}: {e}")
    print(f"\n{len(fns)-failed}/{len(fns)} passed")
    sys.exit(1 if failed else 0)

