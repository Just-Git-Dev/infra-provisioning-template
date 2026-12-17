"""Bootstrap-anchor dry-run tests — stub the gcloud seam, assert what a DRY_RUN=1 run says.

No GCP access needed: a stub `gcloud` on PATH answers every read as "nothing exists yet",
so both anchors take their create/grant branches. In dry-run those branches must ANNOUNCE
(`~ would:`) and must NOT claim (`+`), and must invoke no mutation at all.

Run: python3 -m pytest tests/ -q   (or: python3 tests/test_anchor.py)
"""
import _no_cloud_cli  # noqa: F401  (no test starts a real cloud CLI; tests/_no_cloud_cli.py)
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Reads answer empty/absent so every branch is a would-create; anything else is a mutation
# and gets logged, which is how we assert dry-run touched nothing.
STUB = r"""#!/usr/bin/env bash
args="$*"
case "$args" in
  *"config get-value account"*)  echo tester@example.com; exit 0 ;;
  *"projects describe"*)         case "$args" in *projectNumber*) echo 123456789 ;; esac; exit 0 ;;
  *describe*)                    exit 1 ;;
  *"organizations get-iam-policy"*)
    # STUB_SLOW_READ=1: write the first line, pause, then the rest, like a real gcloud that writes in
    # chunks. A reader that stops at its first match (`grep -q`) closes the pipe in the pause.
    if [ -n "${STUB_SLOW_READ:-}" ] && [ -n "${STUB_ORG_ROLES:-}" ]; then
      set -- $STUB_ORG_ROLES; printf '%s\n' "$1"; shift; sleep 0.3; printf '%s\n' "$@"; exit 0
    fi
    [ -n "${STUB_ORG_ROLES:-}" ] && printf '%s\n' $STUB_ORG_ROLES; exit 0 ;;
  *"get-iam-policy"*|*"services list"*) exit 0 ;;
  *)                             echo "MUTATION: $args" >> "$STUB_LOG"; exit 0 ;;
esac
"""


def run_anchor(script, env_extra=None, dry="1"):
    """Run <script> with a stub gcloud; returns (stdout+stderr, logged mutations)."""
    with tempfile.TemporaryDirectory() as tmp:
        stub = os.path.join(tmp, "gcloud")
        with open(stub, "w") as fh:
            fh.write(STUB)
        os.chmod(stub, 0o755)
        log = os.path.join(tmp, "mutations.log")
        env = dict(os.environ, PATH=tmp + os.pathsep + os.environ["PATH"],
                   DRY_RUN=dry, STUB_LOG=log)
        env.update(env_extra or {})
        proc = subprocess.run(["bash", os.path.join(ROOT, "bootstrap", script)],
                              capture_output=True, text=True, env=env)
        mutations = open(log).read() if os.path.exists(log) else ""
    assert proc.returncode == 0, f"{script} exited {proc.returncode}\n{proc.stdout}{proc.stderr}"
    return proc.stdout + proc.stderr, mutations


ANCHORS = [("anchor.sh", {}), ("fleet-anchor.sh", {"HOST_PROJECT": "host-project"})]


def test_dry_run_never_claims_it_added_anything():
    """A `+` line is the vocabulary of a real run. In dry-run it reads as "changed" and is a lie."""
    for script, env in ANCHORS:
        out, _ = run_anchor(script, env)
        offenders = [ln for ln in out.splitlines() if "\033[33m+\033[0m" in ln]
        assert not offenders, f"{script} printed {len(offenders)} '+' line(s) in dry-run: {offenders[:3]}"


def test_dry_run_announces_every_would_change():
    """`do_or_dry ... >/dev/null` used to swallow the `~ would:` line — the redirect is the
    call site's, and it took the announcement with it. Nothing may be silently planned."""
    for script, env in ANCHORS:
        out, _ = run_anchor(script, env)
        would = [ln for ln in out.splitlines() if "would:" in ln]
        assert would, f"{script} planned nothing at all — the stub should make everything absent"
        for needle in ("roles create jgdSecretIamAdmin", "roles create jgdResourceIamAdmin",
                       "roles create jgdQueueIamAdmin",
                       "add-iam-policy-binding"):
            assert any(needle in ln for ln in would), \
                f"{script}: no `~ would:` line for '{needle}' (swallowed by a redirect?)"


def test_dry_run_mutates_nothing():
    for script, env in ANCHORS:
        _, mutations = run_anchor(script, env)
        assert not mutations, f"{script} invoked gcloud mutations in dry-run:\n{mutations}"


def test_a_real_run_still_claims_and_mutates():
    """The dry-run guard in `add` must not silence a REAL run — that would trade one
    misleading output for another."""
    for script, env in ANCHORS:
        out, mutations = run_anchor(script, env, dry="0")
        assert "\033[33m+\033[0m" in out, f"{script}: a real run printed no '+' line"
        assert "MUTATION:" in mutations, f"{script}: a real run invoked no gcloud mutation"


# ── regression: folder/org reach must still bind the project-scoped custom role ──────
#
# `grant_scope()` skips project-scoped custom roles ("granted per-project"), but the run loop
# only called `grant_project` in the `grant` branch — under folder/org reach it enabled APIs
# and nothing else, so the fleet SA was never granted `jgdSecretIamAdmin` on any target.
# `resource_roles.secrets` then fails PERMISSION_DENIED fleet-wide after cutover, and a
# dry-run cannot see it: the engine reports zero drift over a subsystem it cannot read.
REACH_MODES = [
    ("org", {"REACH": "org", "ORG_ID": "123456789012"}),
]
# folder reach needs ORG_ID too (jgdScopeIamViewer is defined at the org, granted at the folder).
# It is NOT in REACH_MODES: the shipped roles file carries `{scope}` custom roles, which a
# folder cannot hold, so fleet-anchor.sh refuses it (test_folder_reach_refuses_scope_roles).
FOLDER_REACH = {"REACH": "folder", "FOLDER_ID": "123456789", "ORG_ID": "123456789012"}

# The shipped template carries one placeholder row; keep the assertion derived from it
# rather than hard-coding, so a consumer editing PROJECTS does not break the test.
TARGET = "your-gcp-project"


def test_scope_reach_binds_scope_custom_roles_at_the_org_not_per_project():
    """Superseded the per-project binding: a `{scope}` role is created and bound ONCE at the org,
    so a new project under the org needs no per-project step."""
    for mode, env in REACH_MODES:
        out, _ = run_anchor("fleet-anchor.sh", dict(env, HOST_PROJECT="host-project"))
        for rid in ("jgdSecretIamAdmin", "jgdResourceIamAdmin", "jgdQueueIamAdmin", "jgdGarIamAdmin", "jgdProjectBaseline"):
            needle = "organizations/%s/roles/%s" % (env["ORG_ID"], rid)
            assert needle in out, "REACH=%s: no org binding of %s planned\n%s" % (mode, rid, out)
            assert "projects/%s/roles/%s" % (TARGET, rid) not in out, (
                "REACH=%s: %s is still planned per project\n%s" % (mode, rid, out))


def test_scope_reader_role_is_read_only_and_granted():
    """The pruner must be able to SEE scope-level grants, and must never be able to change
    them: a policed identity that can rewrite its own bindings polices nothing. Guards both
    halves — the role is created and granted, and it carries no setIamPolicy."""
    for mode, env in REACH_MODES:
        out, _ = run_anchor("fleet-anchor.sh", dict(env, HOST_PROJECT="host-project"))
        assert "jgdScopeIamViewer" in out, (
            "REACH=%s: no jgdScopeIamViewer planned — --prune provisioner would read no "
            "scope bindings at all and report a clean run over nothing.\n%s" % (mode, out))
        for ln in out.splitlines():
            if "jgdScopeIamViewer" in ln and "roles create" in ln:
                # inspect the --permissions VALUE only: the description legitimately
                # contains the word "setIamPolicy" while promising not to grant it.
                perms = ln.split("--permissions=", 1)[1].split(" ")[0]
                bad = [x for x in perms.split(",") if x.endswith("setIamPolicy")]
                assert not bad, ("REACH=%s: scope viewer role defined with %s — a policed "
                                 "identity must not rewrite its own bindings" % (mode, bad))
                assert any(x.endswith("getIamPolicy") for x in perms.split(",")), (
                    "REACH=%s: the scope viewer role cannot read an IAM policy, which is "
                    "its entire purpose: %s" % (mode, perms))


def test_engine_and_script_agree_on_the_scope_reader_role():
    """The role id is spelled in two places: the script CREATES it, the engine EXPECTS it in
    the allowed set. If they drift, the audit reports the provisioner's own read role as an
    undeclared grant and fails every prune."""
    script = open(os.path.join(ROOT, "bootstrap", "fleet-anchor.sh")).read()
    line = [l for l in script.splitlines() if l.startswith("SCOPE_READER_ROLE_ID=")]
    assert len(line) == 1, "expected exactly one SCOPE_READER_ROLE_ID in fleet-anchor.sh"
    from_script = line[0].split("=", 1)[1].strip().strip('"')
    sys.path.insert(0, os.path.join(ROOT, "engine"))
    from providers import gcp
    assert gcp.SCOPE_READER_ROLE_ID == from_script, (
        "engine says %r, fleet-anchor.sh says %r" % (gcp.SCOPE_READER_ROLE_ID, from_script))


def test_every_created_resource_carries_provenance():
    """Audited 2026-08-30: provenance was determinable for ZERO resources in the fleet — the
    WIF providers had no displayName or description at all, so a console reader saw only an
    attributeCondition. GCP exposes no labels on SAs, WIF pools/providers or custom roles, so
    `description` is the only slot and it must carry origin as well as purpose."""
    for script, env in ANCHORS:
        out, _ = run_anchor(script, env)
        planned = [l for l in out.splitlines() if "would:" in l]
        creates = [l for l in planned
                   if (" create " in l or "create-oidc" in l or " roles create " in l)]
        assert creates, "%s planned no creations against an empty stub" % script
        for ln in creates:
            assert "--description=" in ln, "%s: created with no description: %s" % (script, ln)
            assert "do not edit by hand" in ln or "Managed by" in ln, \
                "%s: created without provenance: %s" % (script, ln)


def test_wif_provider_gets_a_display_name():
    """The live providers had none, which is why the console showed only their id."""
    for script, env in ANCHORS:
        out, _ = run_anchor(script, env)
        for ln in out.splitlines():
            if "create-oidc" in ln:
                assert "--display-name=" in ln, "%s: provider without displayName: %s" % (script, ln)


# ── the provisioner cannot delete / undelete / disable a service account (ADR-013 amendment) ────
# roles/iam.serviceAccountAdmin as read live 2026-11-14 (19 permissions) minus the three below.
SA_DELETE_PERMS = {"iam.serviceAccounts.delete", "iam.serviceAccounts.undelete",
                   "iam.serviceAccounts.disable"}
FLEET_SA_ADMIN_PERMS = {
    "iam.serviceAccountApiKeyBindings.create", "iam.serviceAccountApiKeyBindings.delete",
    "iam.serviceAccountApiKeyBindings.undelete", "iam.serviceAccounts.create",
    "iam.serviceAccounts.createTagBinding", "iam.serviceAccounts.deleteTagBinding",
    "iam.serviceAccounts.enable", "iam.serviceAccounts.get", "iam.serviceAccounts.getIamPolicy",
    "iam.serviceAccounts.list", "iam.serviceAccounts.listEffectiveTags",
    "iam.serviceAccounts.listTagBindings", "iam.serviceAccounts.setIamPolicy",
    "iam.serviceAccounts.update", "resourcemanager.projects.get", "resourcemanager.projects.list",
}
FLEET_ORG_ENV = {"HOST_PROJECT": "host-project", "REACH": "org", "ORG_ID": "111111111111"}


def _would_lines(out):
    return [ln for ln in out.splitlines() if "would:" in ln]


def _provisioner_role_lines():
    path = os.path.join(ROOT, "bootstrap", "provisioner-roles.txt")
    return [ln.split("#", 1)[0].strip() for ln in open(path) if ln.split("#", 1)[0].strip()]


def _fleet_sa_admin_perms(out):
    lines = [ln for ln in _would_lines(out) if "roles create jgdFleetSaAdmin" in ln]
    assert len(lines) == 1, out[-2000:]
    assert "--organization=" in lines[0], lines[0]
    return set(lines[0].split("--permissions=", 1)[1].split(" ")[0].split(","))


def test_jgdFleetSaAdmin_permissions_exact():
    assert len(FLEET_SA_ADMIN_PERMS) == 16 and not FLEET_SA_ADMIN_PERMS & SA_DELETE_PERMS
    for mode, env in REACH_MODES:
        out, _ = run_anchor("fleet-anchor.sh", dict(env, HOST_PROJECT="host-project"))
        perms = _fleet_sa_admin_perms(out)
        assert perms == FLEET_SA_ADMIN_PERMS, (mode, sorted(perms ^ FLEET_SA_ADMIN_PERMS))


RESOURCE_IAM_ADMIN_PERMS = {
    "%s.%s" % (res, verb)
    for res in ("run.services", "pubsub.topics", "cloudkms.cryptoKeys",
                "run.jobs")
    for verb in ("get", "getIamPolicy", "setIamPolicy")
}
# Split out of jgdResourceIamAdmin: two of these are TESTING-level (gcloud prompts on create/update).
QUEUE_IAM_ADMIN_PERMS = {"cloudtasks.queues.%s" % v for v in ("get", "getIamPolicy", "setIamPolicy")}


def _custom_role_perms(script, role):
    """The perms= string of `role`'s case in a bootstrap script, as a set."""
    text = open(os.path.join(ROOT, "bootstrap", script)).read()
    case = text.split("    %s)\n" % role, 1)[1].split(";;", 1)[0]
    return set(case.split('perms="', 1)[1].split('"', 1)[0].split(","))


def test_jgdResourceIamAdmin_permissions_exact_in_both_anchors():
    # A typo in a permission name passes every dry-run and only fails on the live
    # `roles create`, so pin the exact twelve in both reference scripts.
    assert len(RESOURCE_IAM_ADMIN_PERMS) == 12
    for script in ("anchor.sh", "fleet-anchor.sh"):
        perms = _custom_role_perms(script, "jgdResourceIamAdmin")
        assert perms == RESOURCE_IAM_ADMIN_PERMS, (script, sorted(perms ^ RESOURCE_IAM_ADMIN_PERMS))


def test_jgdQueueIamAdmin_permissions_exact_in_both_anchors():
    assert len(QUEUE_IAM_ADMIN_PERMS) == 3
    for script in ("anchor.sh", "fleet-anchor.sh"):
        perms = _custom_role_perms(script, "jgdQueueIamAdmin")
        assert perms == QUEUE_IAM_ADMIN_PERMS, (script, sorted(perms ^ QUEUE_IAM_ADMIN_PERMS))


# resource_roles.artifact_repositories (own SAs and foreign members). The two list permissions
# are for --prune foreign_members' every-repo scan: gcloud lists the project's locations first.
GAR_IAM_ADMIN_PERMS = {"artifactregistry.repositories.%s" % v
                       for v in ("get", "getIamPolicy", "setIamPolicy", "list")} | {
                       "artifactregistry.locations.list"}


def test_jgdGarIamAdmin_permissions_exact_in_both_anchors():
    assert len(GAR_IAM_ADMIN_PERMS) == 5
    for script in ("anchor.sh", "fleet-anchor.sh"):
        perms = _custom_role_perms(script, "jgdGarIamAdmin")
        assert perms == GAR_IAM_ADMIN_PERMS, (script, sorted(perms ^ GAR_IAM_ADMIN_PERMS))



def test_provisioner_role_set_holds_no_sa_delete_undelete_or_disable():
    kept = _provisioner_role_lines()
    for bad in ("roles/iam.serviceAccountAdmin", "roles/owner", "roles/editor",
                "roles/iam.serviceAccountDeleter"):
        assert bad not in kept, "%s in provisioner-roles.txt lets the provisioner delete an SA" % bad
    out, _ = run_anchor("fleet-anchor.sh", dict(FLEET_ORG_ENV))
    assert not _fleet_sa_admin_perms(out) & SA_DELETE_PERMS


def test_fleet_sa_admin_is_bound_at_the_org_then_the_old_binding_is_removed():
    out, _ = run_anchor("fleet-anchor.sh", dict(FLEET_ORG_ENV, STUB_ORG_ROLES="roles/iam.serviceAccountAdmin"))
    would = _would_lines(out)
    new = "organizations/111111111111/roles/jgdFleetSaAdmin"
    adds = [i for i, ln in enumerate(would) if "organizations add-iam-policy-binding" in ln and new in ln]
    rems = [i for i, ln in enumerate(would) if "organizations remove-iam-policy-binding" in ln
            and "--role=roles/iam.serviceAccountAdmin" in ln]
    assert len(adds) == 1 and len(rems) == 1, would
    assert adds[0] < rems[0], "the old binding must be removed only AFTER the new one is added"


def test_a_bound_org_role_reads_as_bound_when_the_policy_arrives_in_chunks():
    """Flake RCA 2026-12-09: `gcloud ... | grep -qx` under `set -o pipefail` read a bound role as
    unbound whenever grep matched and closed the pipe before gcloud finished writing (SIGPIPE, 141).
    The slow stub forces that timing on every run; the result must match the fast stub's."""
    env = dict(FLEET_ORG_ENV, STUB_ORG_ROLES="roles/iam.serviceAccountAdmin roles/viewer", STUB_SLOW_READ="1")
    out, _ = run_anchor("fleet-anchor.sh", env)
    rems = [ln for ln in _would_lines(out) if "organizations remove-iam-policy-binding" in ln
            and "--role=roles/iam.serviceAccountAdmin" in ln]
    assert len(rems) == 1, "the legacy org binding read as absent:\n" + out[-1500:]


def test_no_gcloud_read_is_piped_into_grep_q():
    """The static half of the flake fix: the shape `2>/dev/null | grep -q...` is banned in
    bootstrap/*.sh (use `grep ... >/dev/null`, which reads to EOF)."""
    bad = []
    for name in sorted(os.listdir(os.path.join(ROOT, "bootstrap"))):
        if not name.endswith(".sh"):
            continue
        for n, line in enumerate(open(os.path.join(ROOT, "bootstrap", name)), 1):
            if re.search(r"2>/dev/null\s*\|\s*grep\s+-[a-zA-Z]*q", line):
                bad.append(f"{name}:{n}: {line.strip()}")
    assert not bad, "gcloud piped into grep -q (use `grep ... >/dev/null`):\n" + "\n".join(bad)


def test_no_removal_is_announced_when_the_old_binding_is_already_gone():
    out, _ = run_anchor("fleet-anchor.sh", dict(FLEET_ORG_ENV))
    assert not [ln for ln in _would_lines(out) if "remove-iam-policy-binding" in ln
                and "iam.serviceAccountAdmin" in ln], out[-2000:]


def test_grant_reach_without_an_org_warns_that_no_sa_admin_is_bound():
    out, _ = run_anchor("fleet-anchor.sh", {"HOST_PROJECT": "host-project"})
    assert "jgdFleetSaAdmin" in out and "ORG_ID" in out, out[-2000:]
    assert "roles create jgdFleetSaAdmin" not in out


def test_engine_and_script_agree_on_the_fleet_sa_admin_role():
    """The script CREATES the role, the engine ALLOWS it by name in the scope audit. If the ids
    drift the daily audit reports the provisioner's own service-account admin as undeclared."""
    script = open(os.path.join(ROOT, "bootstrap", "fleet-anchor.sh")).read()
    line = [l for l in script.splitlines() if l.startswith("FLEET_SA_ADMIN_ROLE_ID=")]
    assert len(line) == 1, "expected exactly one FLEET_SA_ADMIN_ROLE_ID in fleet-anchor.sh"
    sys.path.insert(0, os.path.join(ROOT, "engine"))
    from providers import gcp
    assert gcp.FLEET_SA_ADMIN_ROLE_ID == line[0].split("=", 1)[1].strip().strip('"')


def test_org_reach_creates_scope_roles_at_the_org_and_binds_them_there():
    env = dict(REACH_MODES[0][1], ORG_ID="123", HOST_PROJECT="host-project")
    out, _ = run_anchor("fleet-anchor.sh", env)
    would = _would_lines(out)
    for rid in ("jgdSecretIamAdmin", "jgdResourceIamAdmin", "jgdQueueIamAdmin", "jgdGarIamAdmin", "jgdProjectBaseline"):
        assert any("roles create %s " % rid in ln and "--organization=123" in ln for ln in would), (rid, would)
        assert any("organizations add-iam-policy-binding" in ln
                   and "--role=organizations/123/roles/%s" % rid in ln for ln in would), (rid, would)
        assert not [ln for ln in would if "projects/" in ln and "/roles/%s" % rid in ln], (rid, would)
        assert not [ln for ln in would if "roles create %s " % rid in ln and "--project=" in ln], (rid, would)


def test_grant_reach_keeps_scope_roles_per_project():
    out, _ = run_anchor("fleet-anchor.sh", {"HOST_PROJECT": "host-project", "REACH": "grant"})
    assert "projects/%s/roles/jgdSecretIamAdmin" % TARGET in out, out


def test_folder_reach_refuses_scope_roles():
    env = dict(FOLDER_REACH, HOST_PROJECT="host-project")
    with tempfile.TemporaryDirectory() as tmp:
        stub = os.path.join(tmp, "gcloud")
        with open(stub, "w") as fh:
            fh.write(STUB)
        os.chmod(stub, 0o755)
        e = dict(os.environ, PATH=tmp + os.pathsep + os.environ["PATH"], DRY_RUN="1",
                 STUB_LOG=os.path.join(tmp, "m.log"), **env)
        proc = subprocess.run(["bash", os.path.join(ROOT, "bootstrap", "fleet-anchor.sh")],
                              capture_output=True, text=True, env=e)
    assert proc.returncode != 0, proc.stdout
    assert "cannot be defined at a folder" in proc.stdout + proc.stderr


def test_per_project_anchor_substitutes_scope_with_the_project():
    out, _ = run_anchor("anchor.sh", {})
    assert "{scope}" not in out and "{project}" not in out, out
    assert "/roles/jgdSecretIamAdmin" in out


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
    print(f"\n{len(fns) - failed}/{len(fns)} passed")
    sys.exit(1 if failed else 0)

