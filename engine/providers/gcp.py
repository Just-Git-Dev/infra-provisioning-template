#!/usr/bin/env python3
"""GCP provider — the ACCESS/IDENTITY broker for a Just-Git-Dev GCP project.

Manages exactly four access subsystems (idempotent, plan-first):

  - service_accounts : the SAs we own + their PROJECT-scope IAM roles
  - act_as           : SA→SA impersonation (roles/iam.serviceAccountUser) between our SAs
  - resource_roles   : roles bound on a SINGLE resource (a secret, one SA) instead of
                       project-wide — the least-privilege alternative to a project role
  - principals       : a HUMAN/GROUP member granted a role ON one of our SAs (the mirror of
                       resource_roles: who may assume this SA, rather than what it may reach)
  - foreign_members  : a PROJECT role for ANOTHER project's service account (e.g. a staging
                       project's Cloud Run agent reading this project's registry)
  - wif             : the app-repo WIF pool/provider + per-SA impersonation bindings

Everything else a project needs (enabling APIs, creating secrets, pub/sub topics,
Cloud Monitoring alert policies) is a **resource** owned by the app repo itself,
NOT by this provider. `resource_roles` does not weaken that line: it BINDS access on a
resource, and fails loud rather than creating one that is missing. See DECISIONS 2026-07-01 (access-broker scope) and ADR-001.

This module owns the `gcloud` seam (`gcloud` mutations / `gout` reads); the
dry-run gate, fail-loud discipline, and printer live in `engine/core.py` (ADR-003).
Tests stub `gcloud`/`gout` here (no GCP access needed).
"""
import datetime
import json
import os
import re
import subprocess
import sys
import time

import yaml

import core
from core import c


# ── gcloud seam (stubbed in tests) ───────────────────────────────────────────
def gcloud(args, project=None, check=True):
    cmd = ["gcloud"] + args + ([f"--project={project}"] if project else [])
    return subprocess.run(cmd, capture_output=True, text=True, check=check)


# gcloud stderr fragments that genuinely mean "the resource is absent" (an expected
# result → '') as opposed to a real failure (auth/permission/network/transient).
_ABSENT_MARKERS = ("NOT_FOUND", "was not found", "does not exist",
                   "Listed 0 items", "could not be found", "Cannot find service [",
                   "Cannot find job [")


def gout(args, project=None):
    """Read via gcloud; '' means the resource is ABSENT (fail-loud otherwise)."""
    return core.read(lambda: gcloud(args, project=project, check=True).stdout,
                     _ABSENT_MARKERS, label=" ".join(args))


def do(args, project, describe):
    """Mutating gcloud call — withheld in dry-run."""
    core.do(lambda: gcloud(args, project=project), describe)


def undo(args, project, describe):
    """Destructive (removal) gcloud call — withheld in dry-run. Used by --prune."""
    core.undo(lambda: gcloud(args, project=project), describe)


# ── bind retry: a bind that races the creation of its service account ───────
# A just-created SA can be invisible to the IAM surface that binds it for a few seconds, so the
# first bind fails `INVALID_ARGUMENT: Service account … does not exist` (DECISIONS 2026-12-07, and
# the create-then-bind race RCA in the topology repo's DECISIONS, 2026-09-06 defect 2). Only a bind
# naming an SA THIS RUN created is retried; any other error, or an SA that already existed, fails at
# once. The retry sits inside the closure handed to core.do, so a mutation is counted once and a
# dry-run (which never creates, so never fills _CREATED) is untouched.
_CREATED = set()                        # emails of SAs created in this run; reset by ensure_service_accounts
_BACKOFF = (2, 4, 8, 16, 30, 30)        # seconds between the 7 attempts (90 s in all)
_sleep = time.sleep                     # seam: tests stub it so they take no real time


def _names(arg, email):
    """Does one gcloud arg name exactly this SA: the bare email, or a `serviceAccount:<email>` member
    (optionally behind `--member=`)? Exact, not a substring: `run@p…` must not match `api-run@p…`."""
    return arg in (email, f"serviceAccount:{email}", f"--member=serviceAccount:{email}")


def _named_created(args):
    """Created-this-run SAs that these gcloud args name (as target, member or resource)."""
    return sorted(e for e in _CREATED if any(_names(a, e) for a in args))


def _race_sas(args, stderr):
    """The created-this-run SAs this bind failure is waiting on; [] means do not retry.
    `Service account … does not exist` (any bind) -> every created SA the args name. `NOT_FOUND` on a bind
    ON an SA (`iam service-accounts add-iam-policy-binding <target>`) -> only when that TARGET was created
    this run: a new member bound on a typo'd or deleted target must fail at once."""
    if "Service account" in stderr and "does not exist" in stderr:
        return _named_created(args)
    if args[:3] == ["iam", "service-accounts", "add-iam-policy-binding"] and "NOT_FOUND" in stderr:
        return [e for e in _CREATED if _names(args[3], e)]
    return []


def _bind_retrying(args, project):
    """Run a bind, retrying while it races an SA created in this run; raises CalledProcessError
    (core.do catches only that type) with a 'waited' note once the attempts are spent."""
    for n, wait in enumerate(_BACKOFF + (None,), 1):
        try:
            return gcloud(args, project=project)
        except subprocess.CalledProcessError as e:
            sas = _race_sas(args, e.stderr or "")
            if not sas:
                raise
            if wait is None:
                e.stderr = (f"{(e.stderr or '').rstrip()}\n"
                            f"waited {sum(_BACKOFF)} s for {', '.join(sas)} to appear")
                raise
            c("skip", f"bind raced new SA {', '.join(sas)}; retry {n}/{len(_BACKOFF)} in {wait}s")
            _sleep(wait)


def bind(args, project, describe):
    """Mutating `add-iam-policy-binding`, retried for an SA created this run — see above."""
    core.do(lambda: _bind_retrying(args, project), describe)


def _describe_created(args, email):
    """`sa_gout(args)` for the describe of a resource that is an SA; while it reads absent and the SA was
    created this run, wait and look again (same schedule). Returns the last read ('' if still absent)."""
    out = sa_gout(args)
    for n, wait in enumerate(_BACKOFF, 1):
        if out or email not in _CREATED:
            break
        c("skip", f"{email} not visible yet; retry {n}/{len(_BACKOFF)} in {wait}s")
        _sleep(wait)
        out = sa_gout(args)
    return out


# ── a missing service account answers NOT_FOUND or PERMISSION_DENIED, at random ──────────────────
# Measured live 2026-12-17 (read-only, as project Owner): `describe` / `get-iam-policy` of an account
# that does not exist, never created or deleted, say NOT_FOUND about half the time and PERMISSION_DENIED
# "(or it may not exist)" the rest; a live account answered correctly in all 14 reads, and `list` was steady. So a
# denied read of ONE service account is settled by the project's account list (README, "A missing
# service account ..."). `gout` and `_ABSENT_MARKERS` are unchanged: PERMISSION_DENIED is never a
# general "absent" text, and a denied read of anything that is not a service account stays a hard stop.
_SA_DOMAIN = ".iam.gserviceaccount.com"
_SA_READS = ("describe", "get-iam-policy")
_DENIED_READS = 10                      # the same read, at most this many times in all, on an empty list


def _single_sa(args):
    """The email when `args` read ONE project-made service account (`iam service-accounts describe |
    get-iam-policy <email> ...`), else None. A default or Google-managed account is not in the project's
    list, so for it a denied read stops (or never reaches the list at all)."""
    if (args[:2] == ["iam", "service-accounts"] and len(args) > 3 and args[2] in _SA_READS
            and args[3].endswith(_SA_DOMAIN) and "@" in args[3]):
        return args[3]
    return None


def sa_gout(args, project=None):
    """`gout(args, project)`, except that a PERMISSION_DENIED read of one service account is decided by
    the account list of the project it lives in:
      in the list -> a real permission fault: exit with the original error;
      list not empty, account not in it -> missing: '' (as NOT_FOUND reads);
      list empty (exit 0, nothing) -> no evidence: ask the same read again, at most 10 reads in all,
        NOT_FOUND = missing, a good answer is used, all denied = exit with the original error;
      list unreadable -> exit showing both errors.
    An account created in THIS run is never read as missing on a DENIED answer (its propagation lag
    would drop a check or create it twice): the list is not used for it; the read is asked again on the
    bind-retry schedule (up to 90 s of waiting) and the first answer that is not denied is used, a
    NOT_FOUND included, which reads as missing exactly as it did before (the callers that wait for a
    new account, `_describe_created` and the bind retry, add their own waits, so the total can be longer).
    Still denied after the schedule: exit with the original error. Any other error is a hard stop."""
    em = _single_sa(args)
    try:
        return gout(args, project)
    except core.ReadFailed as e:
        if em is None or "PERMISSION_DENIED" not in e.stderr:
            raise
        denied = e
    if em in _CREATED:
        for n, wait in enumerate(_BACKOFF, 1):
            c("skip", f"{em}: read denied, created this run; retry {n}/{len(_BACKOFF)} in {wait}s")
            _sleep(wait)
            try:
                return gout(args, project)
            except core.ReadFailed as e:
                if "PERMISSION_DENIED" not in e.stderr:
                    raise
        raise denied
    home = em.rpartition("@")[2][:-len(_SA_DOMAIN)]     # the project the account lives in
    try:
        listed = _listed_sa_emails(home, strict=True)    # read fresh: never kept from before a create
    except SystemExit as le:
        sys.exit(f"{denied.code}\n\nand the service-account list of {home} could not be read to "
                 f"settle it:\n{le.code}")
    if em in listed:
        raise denied
    if listed:
        return ""
    for _ in range(_DENIED_READS - 1):                   # the first read was one of the ten
        try:
            return gout(args, project)
        except core.ReadFailed as e:
            if "PERMISSION_DENIED" not in e.stderr:
                raise
    raise denied


def _waited_note(email):
    """Suffix for the 'does not exist' exit after a describe that was retried, so the message is not
    mistaken for an instant failure."""
    return (f" (waited at least {sum(_BACKOFF)} s for {email} to appear: it was created this run)"
            if email in _CREATED else "")


# ── helpers ──────────────────────────────────────────────────────────────────
_ROLE_STATE = {}    # custom role -> bool exists (one lookup per role per run)


def require_role_exists(role):
    """Fail loudly unless a CUSTOM role (`organizations/<o>/roles/x`, `projects/<p>/roles/x`) exists.

    Without this a dry-run printed `~ would bind <missing role>` and the apply then failed
    INVALID_ARGUMENT (DECISIONS 2026-10-21). Predefined `roles/...` need no lookup. NOT_FOUND, a
    DISABLED stage or `deleted` count as missing; any other lookup error (e.g. PERMISSION_DENIED
    for iam.roles.get) is a hard failure via core.read — never read as "exists"."""
    scope, _, rest = role.partition("/")
    if scope not in ("organizations", "projects") or "/roles/" not in role:
        return
    if role not in _ROLE_STATE:
        owner, _, name = rest.partition("/roles/")
        flag = "--organization" if scope == "organizations" else "--project"
        args = ["iam", "roles", "describe", name, f"{flag}={owner}", "--format=value(name,stage,deleted)"]
        out = core.read(lambda: gcloud(args, check=True).stdout, ("NOT_FOUND", "was not found"),
                        label=" ".join(args))
        cols = out.split("\t")
        _ROLE_STATE[role] = bool(out) and (cols + ["", "", ""])[1] != "DISABLED" \
            and (cols + ["", "", ""])[2].lower() != "true"
    if not _ROLE_STATE[role]:
        raise SystemExit(
            f"custom role {role} does not exist (or is deleted/disabled). Binding it would fail at "
            f"apply (INVALID_ARGUMENT), so the plan refuses to print `~ would` for it. Create it "
            f"first: bootstrap/manage-roles.sh (a human with the right org role) or the "
            f"manage-custom-roles.yml workflow, then re-run.")


def sa_email(name, project):
    return f"{name}@{project}.iam.gserviceaccount.com"


def sa_has_role(project, email, role):
    out = gout(["projects", "get-iam-policy", project, "--flatten=bindings[].members",
                f"--filter=bindings.role={role} AND bindings.members=serviceAccount:{email}",
                "--format=value(bindings.role)"])
    return role in out.splitlines()


def sa_has_member(project, email, role, member):
    out = sa_gout(["iam", "service-accounts", "get-iam-policy", email, "--project", project,
                "--flatten=bindings[].members",
                f"--filter=bindings.role={role} AND bindings.members={member}",
                "--format=value(bindings.role)"])
    return role in out.splitlines()


def sa_project_roles(project, email):
    """All project-level roles currently bound to this SA member (live)."""
    out = gout(["projects", "get-iam-policy", project, "--flatten=bindings[].members",
                f"--filter=bindings.members=serviceAccount:{email}",
                "--format=value(bindings.role)"])
    return [r for r in out.splitlines() if r]


def sa_project_bindings(project, email):
    """{(role, condition title|None, condition expression|None), ...} this SA holds on the PROJECT
    (live). Unlike sa_project_roles it keeps the condition, so a conditional binding differs from
    an unconditional one of the same role."""
    raw = gout(["projects", "get-iam-policy", project, "--format=json"])
    out, me = set(), f"serviceAccount:{email}"
    for b in (json.loads(raw).get("bindings") if raw else None) or []:
        if me in (b.get("members") or []):
            cond = b.get("condition") or {}
            out.add((b.get("role"), cond.get("title") if cond else None,
                     cond.get("expression") if cond else None))
    return out


def sa_user_members(project, email):
    """All members holding roles/iam.serviceAccountUser ON this SA (i.e. who may act as it)."""
    out = sa_gout(["iam", "service-accounts", "get-iam-policy", email, "--project", project,
                "--flatten=bindings[].members",
                "--filter=bindings.role=roles/iam.serviceAccountUser",
                "--format=value(bindings.members)"])
    return [m for m in out.splitlines() if m]


def sa_wif_members(project, email):
    """All members holding roles/iam.workloadIdentityUser ON this SA (who may impersonate it via WIF)."""
    out = sa_gout(["iam", "service-accounts", "get-iam-policy", email, "--project", project,
                "--flatten=bindings[].members",
                "--filter=bindings.role=roles/iam.workloadIdentityUser",
                "--format=value(bindings.members)"])
    return [m for m in out.splitlines() if m]


# Every resource this engine creates says WHO manages it. Without this a console reader
# cannot tell a config-managed SA from a hand-made one, and edits it by hand — which the
# next apply silently reverts. Audited 2026-08-30: provenance was determinable for zero
# resources in the fleet.
PROVENANCE = "Managed by the infra-provisioning config repo — edit projects/*/config.yaml, not the console."

# GCP limits: displayName 100 BYTES, description 256 BYTES. Both truncate on the byte
# string, dropping any partial trailing multibyte char (a raw [:n] on a description
# containing an em-dash fails create with INVALID_ARGUMENT).
_DISPLAY_NAME_MAX = 100
_DESCRIPTION_MAX = 256


def _clip(s, limit):
    return s.encode("utf-8")[:limit].decode("utf-8", "ignore")


def _described(purpose):
    """A description that carries both purpose and provenance, within the byte limit."""
    return _clip(f"{purpose} | {PROVENANCE}" if purpose else PROVENANCE, _DESCRIPTION_MAX)


PROVISIONER_SA = "infra-provisioner"   # anchor-owned SA (not declared in configs)

# `project.accounts: project-owned` (DECISIONS 2026-12-16): the project's own automation makes its
# service accounts and writes who may act as them; this config declares none of those. A live
# account whose description starts with the marker is one the project made. The config repo's
# tests look for PROJECT_OWNED to prove the pinned engine knows the mode (an older engine ignores
# the key silently); the shared register workflows write the same marker.
PROJECT_OWNED = "project-owned"
PROJECT_OWNED_MARKER = "[project-owned] "


def _project_owned(cfg):
    return (cfg.get("project") or {}).get("accounts") == PROJECT_OWNED

# Mirrors SCOPE_READER_ROLE_ID in bootstrap/fleet-anchor.sh; kept in sync by
# tests/test_anchor.py::test_engine_and_script_agree_on_the_scope_reader_role.
SCOPE_READER_ROLE_ID = "jgdScopeIamViewer"

# The fleet provisioner's service-account admin: roles/iam.serviceAccountAdmin minus
# iam.serviceAccounts.delete/undelete/disable, an org custom role defined by fleet-anchor.sh and
# NOT listed in provisioner-roles.txt (that file is also read per project, where it does not
# exist). Mirrors FLEET_SA_ADMIN_ROLE_ID there, tied by tests/test_anchor.py.
FLEET_SA_ADMIN_ROLE_ID = "jgdFleetSaAdmin"


def provisioner_kept_roles(project=None, scope=None):
    """The provisioner's allowed roles — single source of truth shared with anchor.sh.

    `{scope}` in a line marks a custom role defined at the provisioner's REACH (e.g.
    `{scope}/roles/jgdSecretIamAdmin`): substituted with `scope` (an org node such as
    `organizations/123`) when given, else with `projects/<project>`. `{project}` is still
    substituted with the project id, so an older roles file keeps working. Called without a
    project the placeholders are left as-is, which is only useful for inspection — never for
    a live comparison."""
    path = os.path.join(core.ROOT, "bootstrap", "provisioner-roles.txt")
    roles = set()
    with open(path) as fh:
        for line in fh:
            line = line.split("#", 1)[0].strip()
            if line:
                if project:
                    line = line.replace("{scope}", scope or f"projects/{project}")
                    line = line.replace("{project}", project)
                roles.add(_qualify(line))
    return roles


def _legacy_scope_copies(project):
    """The project-level form of every `{scope}` line: `projects/<project>/roles/<id>`. Under an
    org/folder scope these are the per-project copies the fleet anchor retires."""
    path = os.path.join(core.ROOT, "bootstrap", "provisioner-roles.txt")
    out = set()
    with open(path) as fh:
        for line in fh:
            line = line.split("#", 1)[0].strip()
            if line.startswith("{scope}/"):
                out.add(line.replace("{scope}", f"projects/{project}"))
    return out


def grantable_roles(strict=True):
    """Roles the provisioner may grant — and therefore REMOVE — at project level: the topology's
    `bootstrap/grantable-roles.txt`. Read from the CONFIG root (`core.config_root()`), never the
    engine checkout (`core.ROOT`): the engine is a SHA-pinned action and the two copies differ.
    Missing file: fatal when `strict` (--prune, where an empty set would call every extra role
    'stray'); with `strict=False` (the report variant on every plain add-mode run, which other
    template users reach on a minor bump) it is a loud ::warning:: and returns None — the stray
    check is SKIPPED, and the warning says so, so it never reads as a clean result."""
    path = os.path.join(core.config_root(), "bootstrap", "grantable-roles.txt")
    if not os.path.exists(path):
        msg = (f"{path} not found — the stray-role check needs the config root's "
               f"grantable-roles.txt (set --config-root / $PROVISION_CONFIG_ROOT)")
        if strict:
            sys.exit(msg)
        print(f"::warning::sa_audit stray-role check SKIPPED: {msg}")
        return None
    roles = set()
    with open(path) as fh:
        for line in fh:
            line = line.split("#", 1)[0].strip()
            if line:
                roles.add(_qualify(line))
    return roles


# ── account set: a project role for EVERY service account of a project ───────
# `project.account_set_roles` (absent = the set is neither read nor written; `[]` = this config owns
# the set and wants no role on it). Its own allow-list sits in the config root beside grantable-roles.txt.
ACCOUNT_SET_ROLES = "account_set_roles"

_PLANNED_REMOVALS = set()   # (member or email, role) a dry-run prune planned to remove


def _account_set_allow_path():
    return os.path.join(core.config_root(), "bootstrap", "account-set-grantable-roles.txt")


def account_set_grantable_roles():
    """Roles that may be declared for an account set: the config root's
    `bootstrap/account-set-grantable-roles.txt`, read like grantable_roles(). Missing file: fatal."""
    path = _account_set_allow_path()
    if not os.path.exists(path):
        sys.exit(f"{path} not found: project.account_set_roles needs the config root's "
                 f"account-set-grantable-roles.txt (set --config-root / $PROVISION_CONFIG_ROOT)")
    roles = set()
    with open(path) as fh:
        for line in fh:
            line = line.split("#", 1)[0].strip()
            if line:
                roles.add(_qualify(line))
    return roles


def _account_set_member(project):
    """Every service account of one project, as an allow-policy member."""
    return (f"principalSet://cloudresourcemanager.googleapis.com/projects/"
            f"{_project_number(project)}/type/ServiceAccount")


def _account_set_roles(cfg):
    """None when the key is absent, else the qualified roles (possibly empty)."""
    project = cfg.get("project") or {}
    if ACCOUNT_SET_ROLES not in project:
        return None
    return [_qualify(r) for r in project[ACCOUNT_SET_ROLES]]


def _validate_account_set_roles(cfg):
    project = cfg.get("project") or {}
    if ACCOUNT_SET_ROLES not in project:
        return
    value = project[ACCOUNT_SET_ROLES]
    if (not isinstance(value, list) or not all(isinstance(r, str) and r for r in value)
            or len(set(value)) != len(value)):
        sys.exit(f"project.account_set_roles must be a list of unique role names, got {value!r}")
    for item in value:
        if item.startswith("capability:"):
            sys.exit(f"project.account_set_roles: {item!r} is a capability; name each role")
    allowed = account_set_grantable_roles()
    for role in map(_qualify, value):
        if role not in allowed:
            sys.exit(f"project.account_set_roles: {role} is not in bootstrap/account-set-grantable-roles.txt")
    grantable = grantable_roles() if value else set()
    for role in map(_qualify, value):
        if role not in grantable:
            sys.exit(f"project.account_set_roles: {role} is not in bootstrap/grantable-roles.txt, so the "
                     f"provisioner could not bind it")


# ── hand-over: `handover` on a service_accounts entry ────────────────────────
# The engine writes the project-owned mark once, on an account that already exists, so the project's
# own automation accepts it. The text is written exactly: no provenance suffix, never clipped.
HANDOVER = "handover"
HANDOVER_VALUES = ("project-owned", "withdrawn")
HANDOVER_DEPLOYER = "handover_deployer"
HANDOVER_LIMIT_BYTES = 240          # Google allows 256 and the mark takes 16
_HANDOVER_DISPLAY_NAME_MAX = 100


def _handover_text(description, withdrawn=False):
    text = description.rstrip("\n")
    return text if withdrawn else PROJECT_OWNED_MARKER + text


def _check_handover_display_name(who, field, block):
    if "display_name" not in block:
        return
    value = block["display_name"]
    if (not isinstance(value, str) or not value
            or len(value.encode("utf-8")) > _HANDOVER_DISPLAY_NAME_MAX):
        sys.exit(f"{who}: {field} must be a non-empty string of at most 100 bytes")


def _check_handover_description(who, field, value):
    if not isinstance(value, str) or not value.rstrip("\n"):
        sys.exit(f"{who}: handover needs a {field} (the register's text, byte for byte)")
    mark = PROJECT_OWNED_MARKER.strip()
    if value.startswith(mark):
        sys.exit(f"{who}: a handover {field} may not start with '{mark}': the engine adds the marker")
    size = len(value.encode("utf-8"))
    if size > HANDOVER_LIMIT_BYTES:
        sys.exit(f"{who}: handover {field} is {size} bytes, the limit is 240 (Google allows 256 and the "
                 f"marker takes 16); the engine never cuts a hand-over text")
    text = value.rstrip("\n")
    if text != text.strip() or not text.isprintable():
        sys.exit(f"{who}: a handover {field} may not begin or end with white space or hold a control "
                 f"character")


def _validate_handover(cfg):
    sas = cfg.get("service_accounts") or []
    declared = {sa.get("name") for sa in sas}
    for sa in sas:
        who = f"service account {sa.get('name')!r}"
        if HANDOVER not in sa:
            if "display_name" in sa:
                sys.exit(f"{who}: display_name is read only on an entry with handover")
            if HANDOVER_DEPLOYER in sa:
                sys.exit(f"{who}: handover_deployer needs handover and deployed_by on the same entry")
            continue
        value = sa[HANDOVER]
        if value not in HANDOVER_VALUES:
            sys.exit(f"{who}: handover must be 'project-owned' or 'withdrawn', got {value!r}")
        if _retired(sa):
            sys.exit(f"{who}: handover is not valid on a retire: true entry")
        if "wif_repos" in sa or "wif_subjects" in sa:
            sys.exit(f"{who}: handover is not valid on an account with a GitHub sign-in "
                     f"(wif_repos / wif_subjects)")
        if _project_owned(cfg):
            sys.exit(f"project.accounts is project-owned: {who} carries handover. Apply the hand-over "
                     f"first, then remove the entry and set the mode.")
        _check_handover_description(who, "description", sa.get("description"))
        _check_handover_display_name(who, "display_name", sa)
        deployers = sa.get("deployed_by") or []
        if HANDOVER_DEPLOYER in sa and not deployers:
            sys.exit(f"{who}: handover_deployer needs handover and deployed_by on the same entry")
        if isinstance(deployers, list) and len(deployers) > 1:
            sys.exit(f"{who}: handover needs exactly one deployed_by account, got: {', '.join(deployers)}")
        _deployed_by(sa)   # exactly [<d>-deployer] on <d>-run, checked before the mark is written
        if not deployers:
            continue
        block = sa.get(HANDOVER_DEPLOYER)
        if not isinstance(block, dict):
            sys.exit(f"{who}: handover with deployed_by needs handover_deployer: {{description, display_name}}")
        if set(block) - {"description", "display_name"}:
            sys.exit(f"{who}: handover_deployer may hold only description and display_name, got "
                     f"{sorted(block)}")
        for deployer in deployers:
            if deployer in declared:
                sys.exit(f"{who}: handover_deployer names {deployer!r}, which is also declared in "
                         f"service_accounts; give that entry its own handover")
        _check_handover_description(who, "handover_deployer.description", block.get("description"))
        _check_handover_display_name(who, "handover_deployer.display_name", block)


def _no_hand_over_account(name, project):
    return (f"handover: service account {name} does not exist in {project}: a hand-over marks an "
            f"existing account, it never creates one")


def _check_hand_over_accounts(cfg, project):
    """Every account a hand-over will write exists. Reads only, and only for entries with handover."""
    for sa in cfg.get("service_accounts") or []:
        if not sa.get(HANDOVER):
            continue
        for name in [sa["name"]] + list(sa.get("deployed_by") or []):
            if not sa_gout(["iam", "service-accounts", "describe", sa_email(name, project),
                            "--format=value(email)"], project):
                sys.exit(_no_hand_over_account(name, project))


def _hand_over(name, email, want_description, want_display_name, project, verb):
    """Write the exact hand-over text on an account that EXISTS; never creates one. A display name is
    written and compared only when one is given. Read as JSON: a blank display name shifts the columns
    of the tab form."""
    raw = sa_gout(["iam", "service-accounts", "describe", email,
                   "--format=json(displayName,description)"], project)
    if not raw:
        sys.exit(_no_hand_over_account(name, project))
    try:
        live = json.loads(raw)
    except ValueError:
        live = None
    if not isinstance(live, dict):
        sys.exit(f"handover: the live metadata of {name} is not readable")
    if (live.get("description", "") == want_description
            and (want_display_name is None or live.get("displayName", "") == want_display_name)):
        c("ok", f"sa {email} (handed over)")
        return
    extra = [f"--display-name={want_display_name}"] if want_display_name is not None else []
    do(["iam", "service-accounts", "update", email, f"--description={want_description}"] + extra,
       project, f"  {verb} {email}")


# ── retirement: `retire: true` marks an SA for deletion by the --retire mode ───
# A retired entry is a TOMBSTONE: it may carry only these keys, so no handler can bind to it.
_RETIRE_KEYS = {"name", "retire", "description", "reason"}


def _retired(sa):
    """True only for a literal `retire: true` — never a truthy string, so a typo cannot delete."""
    return sa.get("retire") is True


def _listed_sa_emails(project, strict=False):
    """Emails `iam service-accounts list` returns for the project (fail-loud read).

    A `retire: true` SA that is NOT listed is deleted: callers report or skip it and never read it.
    GCP answers `describe` / `get-iam-policy` on a missing SA with NOT_FOUND or, at random,
    PERMISSION_DENIED "(or it may not exist)", for every caller, Owner included: a just-deleted
    (soft-deleted, 30-day window) SA does it, and so does one that was NEVER created (measured
    2026-12-17). PERMISSION_DENIED is deliberately not an absent marker (DECISIONS 2026-12-08);
    `sa_gout` settles a denied read of one SA with this list. A retired SA that is not listed is
    skipped without a read (`_retired_and_unlisted`).

    `strict=True` (used by `sa_gout`): no failure of the list call reads as an empty list, whatever its
    text (a NOT_FOUND from `list` is not "no accounts"); only exit 0 with nothing printed is empty."""
    args = ["iam", "service-accounts", "list", "--format=value(email)"]
    if strict:
        out = core.read(lambda: gcloud(args, project=project, check=True).stdout, (), label=" ".join(args))
    else:
        out = gout(args, project)
    return {e for e in out.splitlines() if e}


def _retired_and_unlisted(sa, project, listed):
    """True when `sa` is `retire: true` and not in the project's SA list. `listed` is a one-item
    cache (`[None]` at the call site) so the list is read at most once, and only if a retired SA
    is met. An EMPTY list is no evidence (`Listed 0 items` exits 0 and reads as ''): it returns
    False, so the caller's own per-SA read decides as before (NOT_FOUND = absent, a denied read
    is settled by `sa_gout`). Otherwise a bad list would make a LIVE retired SA read as deleted and keep its grants."""
    if not _retired(sa):
        return False
    if listed[0] is None:
        listed[0] = _listed_sa_emails(project)
    return bool(listed[0]) and sa_email(sa["name"], project) not in listed[0]


def validate_retired(cfg):
    """Fail the run on a malformed tombstone. A retired SA may carry only name/retire/description/
    reason, may not be the anchor SA, and may not be referenced (act_as, deployed_by,
    resource_roles.service_accounts, principals targets) by anything else."""
    sas = cfg.get("service_accounts") or []
    for sa in sas:
        if "retire" in sa and not isinstance(sa["retire"], bool):
            sys.exit(f"service account {sa.get('name')!r}: retire must be true or false, "
                     f"got {sa['retire']!r}")
    retired = {sa["name"] for sa in sas if _retired(sa)}
    if not retired:
        return
    for sa in sas:
        if sa["name"] in retired:
            extra = sorted(set(sa) - _RETIRE_KEYS)
            if extra:
                sys.exit(f"service account {sa['name']!r} is retire: true and may carry only "
                         f"name/retire/description/reason, not {extra}")
            if sa["name"] == PROVISIONER_SA:
                sys.exit(f"service account {sa['name']!r} is the provisioner identity — it can "
                         f"never be retired")
    for sa in sas:
        refs = list(sa.get("act_as") or []) + [d for d in (sa.get("deployed_by") or [])
                                              if isinstance(d, str)]
        refs += list(((sa.get("resource_roles") or {}).get("service_accounts") or {}))
        for p in cfg.get("principals") or []:
            refs += list((((p or {}).get("resource_roles") or {}).get("service_accounts") or {}))
        for r in sorted(set(refs) & retired):
            sys.exit(f"service account {r!r} is retire: true but is still referenced "
                     f"(act_as / deployed_by / resource_roles / principals) — drop the reference first")


# ── subsystem handlers ───────────────────────────────────────────────────────
def ensure_service_accounts(cfg, project):
    print("service_accounts:")
    _CREATED.clear()    # provider state is not reset by provision.run (unlike core.MUTATIONS)
    validate_retired(cfg)
    for sa in cfg.get("service_accounts", []):
        if _retired(sa):
            c("skip", f"sa {sa['name']}: retire: true — never created or bound here")
    # Capabilities are expanded for EVERY SA before the first mutation is emitted, so an
    # unknown capability name fails the plan rather than surfacing after some SAs are bound.
    for sa, roles in _sa_roles(cfg):
        name, email = sa["name"], sa_email(sa["name"], project)
        purpose = sa.get("description", "")
        want_dn = _clip(purpose or name, _DISPLAY_NAME_MAX)
        want_desc = _described(purpose)
        if sa.get(HANDOVER) == "project-owned":
            _hand_over(name, email, _handover_text(purpose), sa.get("display_name"), project, "hand over")
            _ensure_project_roles(project, name, email, roles)
            _ensure_deployer_handover(sa, project)
            continue
        # TAB-separated, and deliberately NOT a custom delimiter: gcloud silently IGNORES
        # `value[delimiter=<control char>]` and falls back to a tab, so splitting on the
        # requested delimiter never matched, every SA compared as drifted, and the reconcile
        # rewrote the same metadata on every single apply. displayName cannot contain a tab;
        # partitioning on the FIRST one keeps any tab inside a description with the description.
        live = sa_gout(["iam", "service-accounts", "describe", email,
                     "--format=value(displayName,description)"], project)
        if sa.get(HANDOVER) and not live:
            sys.exit(_no_hand_over_account(name, project))
        if live and HANDOVER not in sa and not _project_owned(cfg):
            # The tab form shifts when the display name is blank: the description is then all of it.
            have_dn, tab, have_desc = live.partition("\t")
            if (have_desc if tab else have_dn).startswith(PROJECT_OWNED_MARKER):
                sys.exit(f"service account {name!r} is marked [project-owned] but its entry has no "
                         f"handover: set handover to project-owned or withdrawn")
        if live:
            # RECONCILE, don't just create. Metadata used to be written at create only, so a
            # config `description:` edit never reached GCP and displayNames silently went
            # stale (six SAs were found still carrying their bare id — audit 2026-08-30).
            have_dn, _, have_desc = live.partition("\t")
            # strip BOTH sides: a clip landing on a space leaves a trailing space that GCP
            # trims on write, which would also make this compare unequal forever.
            if have_dn.strip() != want_dn.strip() or have_desc.strip() != want_desc.strip():
                do(["iam", "service-accounts", "update", email,
                    f"--display-name={want_dn}", f"--description={want_desc}"],
                   project, f"  sync metadata on {email}")
            else:
                c("ok", f"sa {email}")
        else:
            do(["iam", "service-accounts", "create", name,
                f"--display-name={want_dn}", f"--description={want_desc}"],
               project, f"create sa {email}")
            if not core.DRY:
                _CREATED.add(email)     # binds naming it may now race its propagation (see _bind_retrying)
        _ensure_project_roles(project, name, email, roles)
        _ensure_deployer_handover(sa, project)
    _ensure_account_set_roles(cfg, project)


def _ensure_project_roles(project, name, email, roles):
    # One role per call — never a batch. A capability expanding to N roles emits N
    # calls for the hasOnly() reason spelled out above _expand_roles.
    for role in roles:
        require_role_exists(role)
        if sa_has_role(project, email, role):
            c("ok", f"  role {role}")
        else:
            bind(["projects", "add-iam-policy-binding", project, f"--member=serviceAccount:{email}",
                f"--role={role}", "--condition=None"], project, f"  bind {role} → {name}")


def _ensure_deployer_handover(sa, project):
    """The text of each account named in `deployed_by` on a handed-over (or withdrawn) entry."""
    if not sa.get(HANDOVER):
        return
    withdrawn = sa[HANDOVER] == "withdrawn"
    block = sa.get(HANDOVER_DEPLOYER) or {}
    for deployer in sa.get("deployed_by") or []:
        _hand_over(deployer, sa_email(deployer, project),
                   _handover_text(block["description"], withdrawn), block.get("display_name"), project,
                   "withdraw hand-over of" if withdrawn else "hand over")


def _ensure_account_set_roles(cfg, project):
    roles = _account_set_roles(cfg)
    if not roles:
        return
    member = _account_set_member(project)
    held = _project_member_bindings(project, member)
    for role in roles:
        require_role_exists(role)
        if None in held.get(role, ()):
            c("ok", f"account set: {role}")
        else:
            bind(["projects", "add-iam-policy-binding", project, f"--member={member}",
                  f"--role={role}", "--condition=None"], project,
                 f"bind {role} → every service account of {project} (account set)")


def ensure_wif(cfg, project):
    print("wif:")
    wif = cfg.get("wif") or {}
    pool, provider = wif.get("pool"), wif.get("provider")
    org = cfg["project"]["github_org"]
    num = str(cfg["project"].get("gcp_number") or
              gout(["projects", "describe", project, "--format=value(projectNumber)"], project))
    if not pool:
        c("skip", "no wif.pool configured")
        return
    if gout(["iam", "workload-identity-pools", "describe", pool, "--location=global"], project):
        c("ok", f"pool {pool}")
    else:
        do(["iam", "workload-identity-pools", "create", pool, "--location=global",
            f"--display-name={_clip(pool, _DISPLAY_NAME_MAX)}",
            f"--description={_described('App-repo GitHub Actions WIF pool')}"],
           project, f"create pool {pool}")
    if provider:
        if gout(["iam", "workload-identity-pools", "providers", "describe", provider,
                 "--location=global", f"--workload-identity-pool={pool}"], project):
            c("ok", f"provider {provider}")
        else:
            do(["iam", "workload-identity-pools", "providers", "create-oidc", provider,
                "--location=global", f"--workload-identity-pool={pool}",
                "--issuer-uri=https://token.actions.githubusercontent.com",
                "--attribute-mapping=google.subject=assertion.sub,attribute.repository=assertion.repository,attribute.repository_owner=assertion.repository_owner",
                f"--attribute-condition=assertion.repository_owner=='{org}'",
                f"--display-name={_clip(provider, _DISPLAY_NAME_MAX)}",
                f"--description={_described(f'OIDC provider for GitHub org {org}')}"],
               project, f"create provider {provider} (org-scoped: {org})")
    for sa in cfg.get("service_accounts", []):
        for repo in sa.get("wif_repos") or []:
            email = sa_email(sa["name"], project)
            member = (f"principalSet://iam.googleapis.com/projects/{num}/locations/global/"
                      f"workloadIdentityPools/{pool}/attribute.repository/{repo}")
            if sa_has_member(project, email, "roles/iam.workloadIdentityUser", member):
                c("ok", f"  wif {repo} → {sa['name']}")
            else:
                bind(["iam", "service-accounts", "add-iam-policy-binding", email, "--project", project,
                    "--role=roles/iam.workloadIdentityUser", f"--member={member}"],
                   project, f"  bind wif {repo} → {sa['name']}")
        # Environment-scoped link: only a workflow job running in GitHub environment `env` of
        # `repo` may impersonate. A single-identity `principal://…/subject/…` member
        # (google.subject=assertion.sub), NEVER the repo-wide attribute.repository principalSet.
        for link in sa.get("wif_subjects") or []:
            repo, env = link["repo"], link["environment"]
            email = sa_email(sa["name"], project)
            member = (f"principal://iam.googleapis.com/projects/{num}/locations/global/"
                      f"workloadIdentityPools/{pool}/subject/repo:{repo}:environment:{env}")
            if sa_has_member(project, email, "roles/iam.workloadIdentityUser", member):
                c("ok", f"  wif {repo}@{env} → {sa['name']}")
            else:
                bind(["iam", "service-accounts", "add-iam-policy-binding", email, "--project", project,
                    "--role=roles/iam.workloadIdentityUser", f"--member={member}"],
                   project, f"  bind wif {repo}@{env} → {sa['name']}")


# R13 (DECISIONS 2026-12-05): every deployer named in a `deployed_by` line also holds this read-only
# ORG custom role on the project, because sync-bundle-key lists every Cloud Run service, job and
# revision before it disables an old bundle version. Six permissions, defined in the config repo's
# bootstrap/roles/org/deployerReader.yaml and applied by manage-roles.sh, never by this engine.
DEPLOYER_READER_ROLE_ID = "deployerReader"


def _deployer_reader_role(cfg):
    """`organizations/<id>/roles/deployerReader`, the org taken from `provisioner.scope`. Same full
    form the configs use for every other org custom role (`organizations/<id>/roles/x`)."""
    scope = (cfg.get("provisioner") or {}).get("scope") or ""
    if not scope.startswith("organizations/") or scope.count("/") != 1 or scope.endswith("/"):
        sys.exit(f"deployed_by grants the org custom role {DEPLOYER_READER_ROLE_ID} (R13), so "
                 f"provisioner.scope must be organizations/<id>, got {scope or 'no scope'!r}")
    return f"{scope}/roles/{DEPLOYER_READER_ROLE_ID}"


def _ensure_deployer_reader(cfg, project, deployer):
    role = _deployer_reader_role(cfg)
    require_role_exists(role)
    email = sa_email(deployer, project)
    if sa_has_role(project, email, role):
        c("ok", f"  role {role} → {deployer}")
    else:
        do(["projects", "add-iam-policy-binding", project, f"--member=serviceAccount:{email}",
            f"--role={role}", "--condition=None"], project, f"  bind {role} → {deployer}")


def ensure_act_as(cfg, project):
    """act-as (impersonation) bindings between SAs we own: a deployer SA (member) is granted
    roles/iam.serviceAccountUser ON a runtime SA (target) so it may deploy/run-as it. This IS
    access — an impersonation grant — so the access broker owns it. Declared on the deployer as
    `act_as: [<target-sa-name>, ...]`; both SAs live in this project. Runs after
    service_accounts so freshly-created targets already exist.

    The same grant, declared from the TARGET: `deployed_by: [<deployable>-deployer]` on a runtime
    SA binds each listed deployer (an SA the PROJECT creates, so it is not a declared holder) as
    serviceAccountUser on it. That is how JGD, the one writer of a runtime SA's policy, writes the
    line the project's deploy needs."""
    print("act_as:")
    declared = False
    reader_done = set()     # a deployer named in several deployed_by lines is granted once
    for sa in cfg.get("service_accounts", []):
        _service_agents(sa, project)    # validate at plan time; phase 1 never writes the agent
        for d in _deployed_by(sa):
            declared = True
            target, member = sa_email(sa["name"], project), f"serviceAccount:{sa_email(d, project)}"
            # A bind naming a missing SA fails mid-apply (aborting every later handler) and a
            # dry-run would only print "would bind": refuse in BOTH modes (F6 makes the deployers).
            if not sa_gout(["iam", "service-accounts", "describe", sa_email(d, project),
                         "--format=value(email)"], project):
                sys.exit(f"deployed_by: deployer {d} absent in {project}: run F6 (repos-sa) first")
            if sa_has_member(project, target, "roles/iam.serviceAccountUser", member):
                c("ok", f"deployed_by {d} → {sa['name']}")
            else:
                bind(["iam", "service-accounts", "add-iam-policy-binding", target, "--project", project,
                    "--role=roles/iam.serviceAccountUser", f"--member={member}"],
                   project, f"bind deployed_by {d} → {sa['name']}")
            if d not in reader_done:
                reader_done.add(d)
                _ensure_deployer_reader(cfg, project, d)
        targets = sa.get("act_as") or []
        if not targets:
            continue
        declared = True
        member = f"serviceAccount:{sa_email(sa['name'], project)}"
        for tname in targets:
            target = sa_email(tname, project)
            if sa_has_member(project, target, "roles/iam.serviceAccountUser", member):
                c("ok", f"act_as {sa['name']} → {tname}")
            else:
                bind(["iam", "service-accounts", "add-iam-policy-binding", target, "--project", project,
                    "--role=roles/iam.serviceAccountUser", f"--member={member}"],
                   project, f"bind act_as {sa['name']} → {tname}")
    if not declared:
        c("skip", "no act_as declared")


# ── resource-scoped IAM (resource_roles) ─────────────────────────────────────
# Roles bound ON A SINGLE RESOURCE rather than project-wide. This is still ACCESS, so it
# belongs to the broker — and `act_as` was already exactly this shape (serviceAccountUser
# ON one SA), so `resource_roles` generalises an existing pattern rather than adding a new
# concept. The ownership line holds: we BIND on resources, we never CREATE them (an absent
# target fails loud — see ensure_resource_roles).
#
# Why it exists: without it the provider could only bind at project scope, so real grants
# on individual secrets and SAs were invisible to the plan AND unprunable. "Zero drift"
# therefore asserted nothing about them, which is exactly how full-project roles get handed
# out when a single-resource grant was what was needed. See ADR-005 / DECISIONS 2026-08-23.
#
# Declared on the SA that RECEIVES the access:
#   resource_roles:
#     service_accounts:      { api-run: [iam.serviceAccountAdmin] }
#     secrets:               { app-secrets: [secretmanager.admin] }
#     pubsub_topics:         { booking.cancelled: [pubsub.publisher] }
#     pubsub_subscriptions:  { poke-sub: [pubsub.subscriber] }
#     artifact_repositories: { asia-southeast1/backend: [artifactregistry.writer] }
#     run_services:          { asia-south1/api: [run.invoker] }
#     kms_keys:              { global/my-ring/my-key: [cloudkms.cryptoKeyEncrypterDecrypter] }
#     run_jobs:              { asia-south1/nightly-sweep: [run.jobsExecutorWithOverrides] }  # <region>/<job>
#     cloudtasks_queues:     { asia-south1/sweep-queue: [cloudtasks.enqueuer] }  # <location>/<queue>
_RESOURCE_KINDS = {
    "secrets": {
        "noun": "secret",
        "ref": lambda name, project: name,
        "args": lambda verb, ref, project: ["secrets", verb, ref, "--project", project],
    },
    "service_accounts": {
        "noun": "service account",
        "ref": lambda name, project: sa_email(name, project),
        "args": lambda verb, ref, project: ["iam", "service-accounts", verb, ref, "--project", project],
    },
    "pubsub_topics": {
        "noun": "topic",
        "ref": lambda name, project: name,
        "args": lambda verb, ref, project: ["pubsub", "topics", verb, ref, "--project", project],
    },
    "pubsub_subscriptions": {
        "noun": "subscription",
        "ref": lambda name, project: name,
        "args": lambda verb, ref, project: ["pubsub", "subscriptions", verb, ref, "--project", project],
    },
    # GAR is the one kind whose resource is not addressable by bare name — `describe backend`
    # fails argument parsing on a missing `location` attribute before any API call. The config
    # name therefore carries one (`<location>/<repo>`) and we build the fully-qualified path,
    # which already encodes the project, so `--project` is not passed alongside it.
    "artifact_repositories": {
        "noun": "repository",
        "ref": lambda name, project: _gar_ref(name, project),
        "args": lambda verb, ref, project: ["artifacts", "repositories", verb, ref],
    },
    # Cloud Run services and KMS keys are location-scoped too. Cloud Run's gcloud takes
    # `<service> --region R` (key `<region>/<service>`); KMS takes a fully-qualified key path
    # (key `<location>/<keyring>/<key>`), which encodes the project, so no `--project`.
    "run_services": {
        "noun": "Cloud Run service",
        "ref": lambda name, project: _run_ref(name),
        "args": lambda verb, ref, project: ["run", "services", verb, ref[1], "--region", ref[0],
                                            "--project", project],
    },
    "kms_keys": {
        "noun": "KMS key",
        "ref": lambda name, project: _kms_ref(name, project),
        "args": lambda verb, ref, project: ["kms", "keys", verb, ref],
    },
    # Cloud Run jobs take `<job> --region R` like services (key `<region>/<job>`); Cloud Tasks
    # queues take `<queue> --location L` (key `<location>/<queue>`). An absent job prints
    # `Cannot find job [x]` (its own marker); an absent queue prints NOT_FOUND.
    "run_jobs": {
        "noun": "Cloud Run job",
        "ref": lambda name, project: _pair_ref("run_jobs", name, "<region>/<job>",
                                               "asia-southeast1/my-job"),
        "args": lambda verb, ref, project: ["run", "jobs", verb, ref[1], "--region", ref[0],
                                            "--project", project],
    },
    "cloudtasks_queues": {
        "noun": "Cloud Tasks queue",
        "ref": lambda name, project: _pair_ref("cloudtasks_queues", name, "<location>/<queue>",
                                               "asia-southeast1/my-queue"),
        "args": lambda verb, ref, project: ["tasks", "queues", verb, ref[1], "--location", ref[0],
                                            "--project", project],
    },
}


def _pair_ref(kind, name, shape, example):
    parts = name.split("/")
    if len(parts) != 2 or not all(parts):
        raise SystemExit(f"resource_roles {kind}: {name!r} must be '{shape}' (e.g. '{example}').")
    return (parts[0], parts[1])


def _run_ref(name):
    parts = name.split("/")
    if len(parts) != 2 or not all(parts):
        raise SystemExit(
            f"resource_roles run_services: {name!r} must be '<region>/<service>' "
            f"(e.g. 'asia-southeast1/my-service'); Cloud Run services are per-region.")
    return (parts[0], parts[1])


def _kms_ref(name, project):
    parts = name.split("/")
    if len(parts) != 3 or not all(parts):
        raise SystemExit(
            f"resource_roles kms_keys: {name!r} must be '<location>/<keyring>/<key>' "
            f"(e.g. 'asia-southeast1/my-ring/my-key').")
    location, ring, key = parts
    return f"projects/{project}/locations/{location}/keyRings/{ring}/cryptoKeys/{key}"


def _gar_ref(name, project):
    location, _, repo = name.partition("/")
    if not repo:
        raise SystemExit(
            f"resource_roles: artifact repository {name!r} has no location. GAR repositories "
            f"are per-location and a bare name is ambiguous, so declare it as "
            f"'<location>/{name}' (e.g. 'asia-southeast1/{name}').")
    return f"projects/{project}/locations/{location}/repositories/{repo}"


# Bindings on these (kind, role) pairs belong to ANOTHER subsystem, so prune_resource_roles
# must not touch them even when resource_roles names the same resource. Without this the
# pruner tears down every act_as impersonation grant on any SA that also appears under
# resource_roles — caught by a dry-run against a live project, see DECISIONS 2026-08-23.
# `deleted:` members are exempt from the exemption: no subsystem wants a dangling principal.
_FOREIGN_ROLES = {
    "service_accounts": {"roles/iam.serviceAccountUser",        # owned by act_as
                         "roles/iam.workloadIdentityUser"},     # owned by wif
    "secrets": set(),
    # No other subsystem binds on these, so nothing here is exempt from pruning.
    "pubsub_topics": set(),
    "pubsub_subscriptions": set(),
    "artifact_repositories": set(),
    "run_services": set(),
    "kms_keys": set(),
    "run_jobs": set(),
    "cloudtasks_queues": set(),
}


def _qualify(role):
    """`run.admin` -> `roles/run.admin`. A fully-qualified role — predefined (`roles/x`) or a
    custom one (`projects/<p>/roles/x`, `organizations/<o>/roles/x`) — is left alone; prefixing
    a custom role would silently produce `roles/projects/...`, which gcloud rejects only at
    apply time."""
    return role if role.startswith("roles/") or "/roles/" in role else f"roles/{role}"


# ── capabilities: one friendly name for a SET of roles ───────────────────────
#
# `capability:observability-read` in a config's `roles:` expands to the roles that
# capability names. Three properties are load-bearing:
#
#   1. THE MAP LIVES WITH THE CONFIGS, not with this engine. `core.ROOT` is the engine
#      checkout, and the engine is consumed as a SHA-pinned composite action — a map here
#      would need an engine release plus a SHA bump every time someone adds a capability,
#      which defeats the entire point of having friendly names. The config that USES a
#      capability and the map that DEFINES it are then reviewed in the same PR.
#   2. EXPANSION HAPPENS BEFORE THE BINDING LOOP, so a capability of N roles still emits N
#      one-role `add-iam-policy-binding` calls. That is not a style preference: the fleet
#      provisioner's grant is fenced by `modifiedGrantsByRole ... hasOnly([...])`, capped at
#      10 roles and therefore chunked across several conditional bindings, and a call
#      touching roles from two chunks satisfies NEITHER and is denied. See
#      bootstrap/grantable-roles.txt and test_one_role_per_set_iam_policy_call.
#   3. AN UNKNOWN CAPABILITY FAILS AT PLAN TIME. An unknown *role* is not rejected here at
#      all — it fails later, in gcloud (see _qualify). Shipping a friendly name that failed
#      only at apply would add a NEW silent-failure mode, in a mechanism whose whole purpose
#      is to make grants legible. So this validates during the dry-run plan, the way
#      _declared_principals does.
_CAPABILITY_PREFIX = "capability:"


def capabilities():
    """capability name -> [qualified roles], from <config-root>/bootstrap/capabilities.yaml.

    An absent file is fine (no capabilities defined) — but only until a config asks for one,
    which then fails loud in _expand_roles rather than silently binding nothing."""
    path = os.path.join(core.config_root(), "bootstrap", "capabilities.yaml")
    if not os.path.exists(path):
        return {}
    try:
        import yaml
    except ImportError:  # pragma: no cover - provision.py already hard-fails on this
        sys.exit("PyYAML required: pip install pyyaml")
    with open(path) as fh:
        doc = yaml.safe_load(fh) or {}
    caps = doc.get("capabilities") if isinstance(doc, dict) and "capabilities" in doc else doc
    if not isinstance(caps, dict):
        raise SystemExit(
            f"{path}: expected a mapping of capability name -> list of roles, got "
            f"{type(caps).__name__}.")
    out = {}
    for name, roles in caps.items():
        if not isinstance(roles, list) or not roles:
            raise SystemExit(
                f"{path}: capability {name!r} must be a non-empty list of roles. An empty "
                f"capability binds nothing while reading as a grant.")
        out[name] = [_qualify(r) for r in roles]
    return out


def _expand_roles(roles, where, caps=None):
    """Expand `capability:<name>` entries; qualify everything else. Returns a FLAT list.

    Order is preserved and duplicates are collapsed, so naming a role both directly and via a
    capability binds it once rather than emitting a redundant call."""
    caps = capabilities() if caps is None else caps
    out = []
    for raw in roles or []:
        item = str(raw).strip()
        if item.startswith(_CAPABILITY_PREFIX):
            name = item[len(_CAPABILITY_PREFIX):]
            if name not in caps:
                raise SystemExit(
                    f"{where}: unknown capability {name!r}. Define it in "
                    f"<config-root>/bootstrap/capabilities.yaml, or name the roles directly. "
                    f"Known capabilities: {sorted(caps) or 'none'}.")
            expanded = caps[name]
        else:
            expanded = [_qualify(item)]
        for role in expanded:
            if role not in out:
                out.append(role)
    return out


def _sa_roles(cfg, caps=None):
    """[(sa, [qualified roles]), ...] with capabilities expanded, validated up front.

    Computed for EVERY SA before the first binding is emitted: an unknown capability on the
    fifth SA must not surface after four have already been bound under --apply."""
    caps = capabilities() if caps is None else caps
    for sa in cfg.get("service_accounts", []):
        _human_managed(sa)
    out = [(sa, _expand_roles(sa.get("roles"), f"service_accounts: {sa['name']}", caps))
           for sa in cfg.get("service_accounts", []) if not _retired(sa)]
    for sa, roles in out:
        _check_hm_overlap(sa, roles)
    return out


def _check_hm_overlap(sa, want):
    """Exit if a role is both human-managed and wanted: ensure would bind it UNconditionally
    (`--condition=None`), which is exactly what a human-managed conditional role must never get."""
    both = sorted({h[0] for h in _human_managed(sa)} & set(want))
    if both:
        sys.exit(f"service account {sa.get('name')!r}: human_managed_roles overlaps roles "
                 f"(or a capability) it also wants: {both}; the engine would bind it "
                 f"unconditionally. Remove it from one of the two")


def _human_managed(sa):
    """{(role, title, expression), ...} from `human_managed_roles: [{role, condition: {title,
    expression}}]` — a conditional project role a human owns. DECLARED only: the engine never
    grants or removes it. `role` must be fully qualified (`roles/...` or `projects/<p>/roles/...`);
    a short name would never equal what the live policy returns, so it exits instead of drifting."""
    got = sa.get("human_managed_roles")
    if got is None:
        return set()
    where = f"service account {sa.get('name')!r}: human_managed_roles"
    if not isinstance(got, list):
        sys.exit(f"{where} must be a list of {{role, condition: {{title, expression}}}}, got {got!r}")
    out = set()
    for e in got:
        role = e.get("role") if isinstance(e, dict) else None
        cond = e.get("condition") if isinstance(e, dict) else None
        if not isinstance(role, str) or not (role.startswith("roles/") or
                                             (role.startswith("projects/") and "/roles/" in role)):
            sys.exit(f"{where}: role must be a qualified string (roles/... or projects/<p>/roles/...), "
                     f"got {role!r}")
        title, expr = (cond.get("title"), cond.get("expression")) if isinstance(cond, dict) else (None, None)
        if not (isinstance(title, str) and title and isinstance(expr, str) and expr):
            sys.exit(f"{where}: {role} needs condition.title and condition.expression as "
                     f"non-empty strings, got {cond!r}")
        out.add((role, title, expr))
    return out


def _declared_resource_roles(cfg, project):
    """[(sa_name, kind, resource_name, ref, [qualified roles]), ...] in declaration order."""
    out = []
    for sa in cfg.get("service_accounts", []):
        for kind, resources in (sa.get("resource_roles") or {}).items():
            if kind not in _RESOURCE_KINDS:
                raise SystemExit(f"unknown resource_roles kind {kind!r} on {sa['name']}; "
                                 f"expected one of {sorted(_RESOURCE_KINDS)}")
            spec = _RESOURCE_KINDS[kind]
            for name, roles in (resources or {}).items():
                out.append((sa["name"], kind, name, spec["ref"](name, project),
                            [_qualify(r) for r in (roles or [])]))
    return out


def resource_policy(kind, ref, project):
    """Live (role, member) pairs on one resource. Real gcloud emits
    `roles/x,serviceAccount:y` per line under this flatten+csv pair."""
    args = _RESOURCE_KINDS[kind]["args"]("get-iam-policy", ref, project) + [
        "--flatten=bindings[].members",
        "--format=csv[no-heading](bindings.role,bindings.members)"]
    pairs = []
    for line in sa_gout(args).splitlines():
        if line.strip(" ,"):   # an unbound resource prints a bare `,` (seen on GAR repos)
            role, member = line.split(",", 1)
            pairs.append((role.strip(), member.strip()))
    return pairs


def ensure_resource_roles(cfg, project):
    print("resource_roles:")
    declared = _declared_resource_roles(cfg, project)
    used_by = _kms_used_by(cfg)
    if not declared and not used_by:
        c("skip", "no resource_roles declared")
        return
    for sa_name, kind, name, ref, roles in declared:
        spec = _RESOURCE_KINDS[kind]
        member = f"serviceAccount:{sa_email(sa_name, project)}"
        if not _describe_created(spec["args"]("describe", ref, project), ref):
            if kind == "kms_keys" and core.DRY and name in _baseline_keys(cfg):
                # ADR-016 point 3: the baseline step of THIS run creates the key, so the plan
                # says "would" instead of failing. Only in dry-run: after a real apply the key
                # exists, and a still-missing one then fails loud below.
                for role in roles:
                    require_role_exists(role)
                    bind(spec["args"]("add-iam-policy-binding", ref, project) +
                       [f"--member={member}", f"--role={role}"],
                       project, f"  bind {role} on {spec['noun']} {name} → {sa_name}")
                continue
            # Never auto-create: the resource is app-owned (ADR-001). Silently skipping
            # would make a clean plan a lie about access that does not exist.
            raise SystemExit(
                f"resource_roles: {spec['noun']} {name!r} does not exist in {project}. "
                f"It is app-owned — create it in the app repo's own bootstrap/ops workflow, "
                f"then re-run. This provider binds on resources, it never creates them." + _waited_note(ref))
        held = {r for r, m in resource_policy(kind, ref, project) if m == member}
        for role in roles:
            require_role_exists(role)
            if role in held:
                c("ok", f"  {spec['noun']} {name}: {role}")
            else:
                bind(spec["args"]("add-iam-policy-binding", ref, project) +
                   [f"--member={member}", f"--role={role}"],
                   project, f"  bind {role} on {spec['noun']} {name} → {sa_name}")
    if used_by:
        _ensure_kms_used_by(cfg, project, used_by, declared)


def _check_used_by_names(cfg, project, used_by):
    """Each name is declared (not retired) or a live marked account; the list is read only if needed."""
    ours = {sa["name"] for sa in cfg.get("service_accounts") or [] if not _retired(sa)}
    accounts = None
    for kid, names in used_by.items():
        for name in names:
            if name in ours:
                continue
            accounts = dict(_account_list(project)) if accounts is None else accounts
            if not accounts.get(sa_email(name, project), "").startswith(PROJECT_OWNED_MARKER):
                sys.exit(f"baseline: kms {kid} used_by names {name!r}, which is neither declared in "
                         f"service_accounts nor a live account marked [project-owned]")


def _ensure_kms_used_by(cfg, project, used_by, declared):
    """Bind KMS_USER_ROLE for every `used_by` name, and warn about a holder of this project that
    nothing names. Every name is checked before the first bind."""
    _check_used_by_names(cfg, project, used_by)
    spec = _RESOURCE_KINDS["kms_keys"]
    owned = {sa_email(sa["name"], project) for sa in cfg.get("service_accounts") or []}
    rr_keys = {res for _sa, kind, res, _ref, _roles in declared if kind == "kms_keys"}
    # every baseline key, so that a key whose last name was removed is still looked at
    for kid in _baseline(cfg)[1]:
        names = used_by.get(kid, [])
        ref = spec["ref"](kid, project)
        live = _describe_created(spec["args"]("describe", ref, project), ref)
        if not live:
            if not names:
                continue
            if not core.DRY:
                raise SystemExit(f"resource_roles: {spec['noun']} {kid!r} does not exist in {project}."
                                 + _waited_note(ref))
        # not live in a dry run: the baseline step of THIS run creates it, so plan the bind
        holders = {m for r, m in resource_policy("kms_keys", ref, project)
                   if r == KMS_USER_ROLE} if live else set()
        require_role_exists(KMS_USER_ROLE)
        for name in names:
            member = f"serviceAccount:{sa_email(name, project)}"
            if member in holders:
                c("ok", f"  KMS key {kid}: {KMS_USER_ROLE} → {name} (baseline used_by)")
            else:
                bind(spec["args"]("add-iam-policy-binding", ref, project)
                     + [f"--member={member}", f"--role={KMS_USER_ROLE}"], project,
                     f"  bind {KMS_USER_ROLE} on KMS key {kid} → {name} (baseline used_by)")
        named = {f"serviceAccount:{sa_email(n, project)}" for n in names}
        named |= {f"serviceAccount:{sa_email(sa_name, project)}"
                  for sa_name, kind, res, _ref, _roles in declared if (kind, res) == ("kms_keys", kid)}
        for member in sorted(holders - named):
            if member.startswith("serviceAccount:") and member.endswith(f"@{project}.iam.gserviceaccount.com"):
                how = ("`--prune resource_roles` removes it: the account is declared here and the key is "
                       "named under resource_roles.kms_keys"
                       if kid in rr_keys and member.split(":", 1)[1] in owned
                       else "the engine never removes it; a person does")
                print(f"::warning::resource_roles: KMS key {kid}: {member} holds {KMS_USER_ROLE} but no "
                      f"used_by or kms_keys line names it ({how})")


def prune_resource_roles(cfg, project):
    """Remove undeclared bindings from the resources config NAMES — and only those resources,
    so blast radius is bounded by the config rather than by everything in the project.

    Conservative, same rule as prune_act_as: a member is only ever touched if it is a service
    account THIS config declares. The one addition is `deleted:` principals, which reference an
    identity that no longer exists and so can never be a legitimate grant (they are the residue
    an SA rename leaves behind). Humans, Google-managed service agents and SAs from other
    projects are never touched.

    Bindings another subsystem owns (`_FOREIGN_ROLES`) are also left alone: an SA named under
    resource_roles is very often an act_as target too, and its serviceAccountUser grants are
    prune_act_as's business, not this pruner's."""
    print("prune resource_roles:")
    declared = _declared_resource_roles(cfg, project)
    if not declared:
        c("skip", "no resource_roles declared")
        return
    owned = {sa_email(sa["name"], project) for sa in cfg.get("service_accounts", [])}
    wanted = {(kind, name, role, f"serviceAccount:{sa_email(sa_name, project)}")
              for sa_name, kind, name, _ref, roles in declared for role in roles}
    # a `used_by` line is declared too, or a key named under resource_roles would lose it
    wanted |= {("kms_keys", kid, KMS_USER_ROLE, f"serviceAccount:{sa_email(n, project)}")
               for kid, names in _kms_used_by(cfg).items() for n in names}
    seen, extra = set(), False
    for _sa_name, kind, name, ref, _roles in declared:
        if (kind, name) in seen:          # a resource may be named by several SAs
            continue
        seen.add((kind, name))
        spec = _RESOURCE_KINDS[kind]
        for role, member in resource_policy(kind, ref, project):
            deleted = member.startswith("deleted:")
            email = member.split(":")[-1].split("?")[0]
            if not deleted:
                if role in _FOREIGN_ROLES[kind]:
                    continue                                   # another subsystem owns it
                if not member.startswith("serviceAccount:") or email not in owned:
                    continue                                   # unmanaged member → keep
                if (kind, name, role, member) in wanted:
                    continue                                   # declared → keep
            extra = True
            who = email.split("@")[0] + (" (deleted)" if deleted else "")
            undo(spec["args"]("remove-iam-policy-binding", ref, project) +
                 [f"--member={member}", f"--role={role}"],
                 project, f"unbind {role} on {spec['noun']} {name} from {who}")
    if not extra:
        c("ok", "no extra resource_roles bindings")


# ── principals: a HUMAN/GROUP member on one of our service accounts (ADR-008) ─
# resource_roles asks "what may this SA reach"; principals asks the mirror question, "who may
# assume this SA". It is a SEPARATE top-level block rather than a member type inside
# resource_roles because resource_roles is nested UNDER the SA that receives the access, and a
# human has no owning SA to nest under — and because prune_resource_roles' safety rule ("only
# ever touch a member that is an SA THIS config declares") is what makes it safe to run against
# a live project. Admitting humans there would have to weaken exactly that rule.
#
#   principals:                                    # TOP-LEVEL, not under a service account
#     - member: user:someone@example.com           # or group:log-readers@example.com
#       resource_roles:
#         service_accounts:
#           log-reader: [iam.serviceAccountTokenCreator]
#
# NOTHING IN IAM ENFORCES THE NARROWNESS BELOW. modifiedGrantsByRole — the condition behind
# grantable-roles.txt — covers project/folder/org allow policies only; a service-account
# resource policy has no equivalent attribute, so the provisioner's iam.serviceAccountAdmin is
# unconditioned here. The allow-list file, these checks and the reviewer are the only controls.
_PRINCIPAL_KIND = "service_accounts"      # deliberately the ONLY kind open to a human
_PRINCIPAL_PREFIXES = ("user:", "group:")


def principal_grantable_roles():
    """Roles a human/group principal may be granted on an SA — read from the shared file, the
    same way provisioner_kept_roles() reads its own. Resolved against core.ROOT (this engine's
    checkout), which at run time is the action path, NOT the caller's config root."""
    path = os.path.join(core.ROOT, "bootstrap", "principal-grantable-roles.txt")
    roles = set()
    with open(path) as fh:
        for line in fh:
            line = line.split("#", 1)[0].strip()
            if line:
                roles.add(_qualify(line))
    return roles


def _declared_principals(cfg, project):
    """[(member, kind, resource_name, ref, [qualified roles]), ...] in declaration order.

    Validates as it goes and exits loud on anything it cannot safely bind — at PLAN time, so a
    bad config never reaches a live setIamPolicy."""
    allowed = principal_grantable_roles()
    out = []
    for entry in cfg.get("principals") or []:
        member = (entry or {}).get("member")
        if not member:
            raise SystemExit("principals: an entry has no `member`")
        if member.startswith("serviceAccount:"):
            raise SystemExit(
                f"principals: {member!r} is a service account. Service-account grants are "
                f"declared under that SA's own `resource_roles:`, which the pruner can reason "
                f"about; `principals:` is for human and group members only.")
        if not member.startswith(_PRINCIPAL_PREFIXES):
            raise SystemExit(
                f"principals: member {member!r} has no principal prefix. Write "
                f"'user:{member}' or 'group:{member}' — a bare string is passed to gcloud "
                f"verbatim and would bind something unintended.")
        for kind, resources in (entry.get("resource_roles") or {}).items():
            if kind != _PRINCIPAL_KIND:
                raise SystemExit(
                    f"principals: {member} declares kind {kind!r}. Human principals may only "
                    f"be bound on '{_PRINCIPAL_KIND}' — opening another kind is a decision "
                    f"(ADR-008), not a config edit.")
            spec = _RESOURCE_KINDS[kind]
            for name, roles in (resources or {}).items():
                qualified = [_qualify(r) for r in (roles or [])]
                for role in qualified:
                    if role not in allowed:
                        raise SystemExit(
                            f"principals: {member} would be granted {role} on {name}, which is "
                            f"not in bootstrap/principal-grantable-roles.txt. IAM will NOT "
                            f"refuse this binding — that file is the control, so widening it "
                            f"is a reviewed change (ADR-008 §4).")
                out.append((member, kind, name, spec["ref"](name, project), qualified))
    return out


def ensure_principals(cfg, project):
    print("principals:")
    declared = _declared_principals(cfg, project)
    if not declared:
        c("skip", "no principals declared")
        return
    here = {sa["name"] for sa in cfg.get("service_accounts") or [] if not _retired(sa)}
    for member, kind, name, ref, roles in declared:
        spec = _RESOURCE_KINDS[kind]
        if not _describe_created(spec["args"]("describe", ref, project), ref):
            if core.DRY and kind == "service_accounts" and name in here:
                # Declared in this same config: the apply's `service_accounts` step creates it
                # first, so plan the binds now. Its policy is not read (it has none yet).
                for role in roles:
                    bind(spec["args"]("add-iam-policy-binding", ref, project) +
                         [f"--member={member}", f"--role={role}"],
                         project, f"  bind {role} on {spec['noun']} {name} → {member}")
                continue
            # Same fail-loud rule as ensure_resource_roles: we BIND, never create. A silent
            # skip would make a clean plan a lie about access that does not exist.
            raise SystemExit(
                f"principals: {spec['noun']} {name!r} does not exist in {project}. Declare it "
                f"under `service_accounts:` and apply that first — this block binds on an SA, "
                f"it never creates one." + _waited_note(ref))
        held = {r for r, m in resource_policy(kind, ref, project) if m == member}
        for role in roles:
            if role in held:
                c("ok", f"  {spec['noun']} {name}: {role} → {member}")
            else:
                bind(spec["args"]("add-iam-policy-binding", ref, project) +
                   [f"--member={member}", f"--role={role}"],
                   project, f"  bind {role} on {spec['noun']} {name} → {member}")


def prune_principals(cfg, project):
    """Remove human/group bindings this config no longer declares — and ONLY on the members
    and resources it names.

    Conservative in the same shape as prune_act_as and prune_resource_roles: a binding is
    touched only when the MEMBER, the RESOURCE and the role are all config-declared. Another
    person's grant on the same SA survives, and so does every `serviceAccount:` member —
    those belong to prune_act_as / prune_resource_roles, and double-owning a binding is how a
    pruner tears down a grant a different subsystem legitimately declares.

    No `_FOREIGN_ROLES` exemption is needed here: act_as and wif bind service accounts only,
    so a serviceAccountUser/workloadIdentityUser binding held by a HUMAN this config declares
    is owned by no other subsystem and is genuinely undeclared."""
    print("prune principals:")
    declared = _declared_principals(cfg, project)
    if not declared:
        c("skip", "no principals declared")
        return
    members = {m for m, _k, _n, _r, _roles in declared}
    wanted = {(kind, name, role, member)
              for member, kind, name, _ref, roles in declared for role in roles}
    seen, extra = set(), False
    for _member, kind, name, ref, _roles in declared:
        if (kind, name) in seen:          # a resource may be named by several principals
            continue
        seen.add((kind, name))
        spec = _RESOURCE_KINDS[kind]
        for role, member in resource_policy(kind, ref, project):
            if member not in members:                          # unmanaged member → keep
                continue
            if (kind, name, role, member) in wanted:           # declared → keep
                continue
            extra = True
            undo(spec["args"]("remove-iam-policy-binding", ref, project) +
                 [f"--member={member}", f"--role={role}"],
                 project, f"unbind {role} on {spec['noun']} {name} from {member}")
    if not extra:
        c("ok", "no extra principals bindings")


# ── foreign_members: a PROJECT role for ANOTHER project's service account ──────
# Every other member this provider builds is `serviceAccount:<name>@<this project>`. This block
# is the one place a config grants a project role to an identity it does not own — e.g. a
# staging project's Cloud Run service agent reading this project's registry:
#
#   foreign_members:                               # TOP-LEVEL
#     - member: serviceAccount:service-<number>@serverless-robot-prod.iam.gserviceaccount.com
#       roles: [artifactregistry.reader]
#       reason: "staging runs this project's image digests"
#
# Narrow by construction, all checked at PLAN time:
#   - a well-formed `serviceAccount:<id>@<domain>` member (humans go through `principals:`);
#   - never an identity of THIS project: its own SAs, its default compute / App Engine SAs, its
#     Google service agents (`service-<number>@`), nor the provisioner (prune_provisioner would
#     strip what ensure granted, on every run);
#   - roles from the ENGINE's bootstrap/foreign-grantable-roles.txt (deliberately narrower than
#     the project list, which carries admin roles) AND from the config root's grantable-roles.txt
#     (what the provisioner may grant at all; under the fleet anchor its IAM condition enforces
#     it, so checking here turns an apply-time 403 into a plan-time error); no capabilities;
#   - a `reason`: the grant is invisible from the member's own project.
# Writes are unconditional, one role per call (the hasOnly() rule, see _expand_roles).
#
# REVOKING: deleting an entry would orphan its grant (prune only touches declared members). So a
# grant is withdrawn with a tombstone, `{member, reason, revoke: true}` and no roles, the way an
# SA is retired: ensure binds nothing for it and `--prune foreign_members` removes every
# unconditional role it still holds. Drop the entry once the prune has run.
#
# REPOSITORY GRANTS (owner rulings 2026-12-08): an entry may carry `resource_roles` beside or
# instead of `roles` — same shape as an own SA's, only the kinds in _FOREIGN_RESOURCE_KINDS, roles
# checked like project roles. The member bound is the FOREIGN one. `--prune foreign_members`
# lists EVERY Artifact Registry repo in the project (all locations) and removes a declared
# member's binding config no longer lists; a configured repo missing from that list fails the run.
_FOREIGN_KEYS = {"member", "roles", "resource_roles", "reason", "revoke"}
_FOREIGN_RESOURCE_KINDS = {"artifact_repositories"}
_FOREIGN_MEMBER_RE = re.compile(r"^serviceAccount:[a-z0-9][a-z0-9._-]*@[a-z0-9][a-z0-9.-]*\.[a-z]+$")


def _foreign_role_file():
    """[(qualified role, repository_only), ...] from the ENGINE's bootstrap/foreign-grantable-roles.txt
    (core.ROOT), like principal_grantable_roles(): widening it is a reviewed engine change. A line is
    `<role>` or `<role> repository-only`; anything else exits (DECISIONS 2026-12-16)."""
    path = os.path.join(core.ROOT, "bootstrap", "foreign-grantable-roles.txt")
    out, seen = [], {}
    with open(path) as fh:
        for n, line in enumerate(fh, 1):
            line = line.split("#", 1)[0].strip()
            if not line:
                continue
            words = line.split()
            if len(words) > 2 or (len(words) == 2 and words[1] != "repository-only"):
                raise SystemExit(f"bootstrap/foreign-grantable-roles.txt: cannot read line "
                                 f"{line!r}; write '<role>' or '<role> repository-only'")
            role = _qualify(words[0])
            if role in seen:    # a bare line and a repository-only line would resolve to project-wide
                raise SystemExit(f"bootstrap/foreign-grantable-roles.txt: {role} is listed twice "
                                 f"(lines {seen[role]} and {n})")
            seen[role] = n
            out.append((role, len(words) == 2))
    return out


def foreign_grantable_roles():
    """Roles a foreign member may hold on the WHOLE project; a `repository-only` line is left out."""
    return {role for role, repo_only in _foreign_role_file() if not repo_only}


def foreign_repository_roles():
    """The roles a foreign member may hold on a named Artifact Registry repository: everything in
    foreign_grantable_roles() plus the `repository-only` lines. Calls foreign_grantable_roles()
    (not the file again) so a test that patches it governs both sets."""
    return foreign_grantable_roles() | {role for role, repo_only in _foreign_role_file() if repo_only}


def _own_identity(member, cfg, project):
    """Why `member` belongs to THIS project (a reason string), or None."""
    email = member.split(":", 1)[1]
    if email.endswith(f"@{project}.iam.gserviceaccount.com"):
        return "one of this project's own service accounts — declare it under `service_accounts:`"
    if email == f"{project}@appspot.gserviceaccount.com":
        return "this project's App Engine default service account"
    if email == provisioner_identity(cfg, project)[0]:
        return ("the provisioner itself — prune_provisioner would remove what this grants, on "
                "every run")
    num = _project_number(project)
    if email == f"{num}-compute@developer.gserviceaccount.com":
        return "this project's default compute service account"
    if email.startswith(f"service-{num}@") or email.startswith(f"{num}@"):
        return "one of this project's own Google service agents"
    return None


def _foreign_role_list(member, roles, where, allow, narrow):
    """Qualify and check one role list of a foreign entry (project `roles` or one repository's);
    exits loud on a capability or a role outside either allow-list."""
    qualified = []
    for role in roles:
        if str(role).startswith(_CAPABILITY_PREFIX):
            raise SystemExit(f"foreign_members: {member}{where}: capability {role!r} is not "
                             f"allowed here — name each role")
        q = _qualify(role)
        if q not in narrow and not where and q in foreign_repository_roles():
            raise SystemExit(
                f"foreign_members: {member} would be granted {q} on the whole project; "
                f"bootstrap/foreign-grantable-roles.txt allows it only on a named repository "
                f"(resource_roles: artifact_repositories)")
        if q not in narrow:
            raise SystemExit(
                f"foreign_members: {member} would be granted {q}{where}, which is not in the "
                f"engine's bootstrap/foreign-grantable-roles.txt — widening it is a reviewed change.")
        if q not in allow:
            why = (" — every foreign grant must be on both lists" if where else
                   " — the provisioner could not grant it.")
            raise SystemExit(
                f"foreign_members: {member} would be granted {q}{where}, which is not in the config "
                f"root's bootstrap/grantable-roles.txt{why}")
        qualified.append(q)
    return qualified


def _foreign_resources(member, block, project, allow, narrow):
    """A foreign entry's `resource_roles` -> [(kind, name, ref, [qualified roles]), ...].
    Owner ruling 2026-12-08 (Q2): only the kinds in _FOREIGN_RESOURCE_KINDS."""
    if not isinstance(block, dict):
        raise SystemExit(f"foreign_members: {member}: `resource_roles` must be a mapping of "
                         f"kind -> {{<location>/<repo>: [roles]}}, got {block!r}")
    out = []
    for kind, resources in block.items():
        if kind not in _FOREIGN_RESOURCE_KINDS:
            raise SystemExit(
                f"foreign_members: {member}: resource_roles kind {kind!r} is not allowed for a "
                f"foreign member; allowed: {sorted(_FOREIGN_RESOURCE_KINDS)}. Widening it is an "
                f"owner decision and an engine change.")
        if not isinstance(resources, dict) or not resources:
            raise SystemExit(f"foreign_members: {member}: resource_roles {kind} must map "
                             f"'<location>/<repo>' to a role list, got {resources!r}")
        spec = _RESOURCE_KINDS[kind]
        for name, roles in resources.items():
            if not isinstance(roles, list) or not roles:
                raise SystemExit(f"foreign_members: {member}: {spec['noun']} {name} needs a "
                                 f"non-empty role list")
            try:
                ref = spec["ref"](name, project)  # exits loud on a key without a location
            except SystemExit as e:
                raise SystemExit(f"foreign_members: {member}: {e}") from None
            out.append((kind, name, ref, _foreign_role_list(
                member, roles, f" on {spec['noun']} {name}", allow, narrow)))
    return out


def _declared_foreign_members(cfg, project, derived_out=None):
    """[(member, [qualified roles], revoke, [(kind, name, ref, [qualified roles])]), ...] in
    declaration order; exits loud on a bad entry. A `revoke: true` tombstone wants no roles and
    no resource_roles. Members derived from `image_consumers` come last; `derived_out` (a dict),
    if given, receives them as {member: (why, resources)}."""
    entries = cfg.get("foreign_members") or []
    if not entries and not cfg.get("image_consumers"):
        return []
    allow, narrow = grantable_roles(strict=True), foreign_grantable_roles()
    repo_narrow = foreign_repository_roles()    # `resource_roles` may also carry repository-only roles
    out, seen = [], set()
    derived = _derived_foreign_members(cfg, project, allow, narrow)
    if derived_out is not None:
        derived_out.update(derived)
    for entry in entries:
        entry = entry or {}
        member = entry.get("member") or ""
        unknown = sorted(set(entry) - _FOREIGN_KEYS)
        if unknown:
            raise SystemExit(f"foreign_members: {member or '<no member>'} has unknown key(s) "
                             f"{unknown}; allowed: {sorted(_FOREIGN_KEYS)}. Conditions are not "
                             f"supported — a conditional grant is human-managed.")
        if not member.startswith("serviceAccount:"):
            raise SystemExit(
                f"foreign_members: member {member!r} must be 'serviceAccount:<email>'. A human or "
                f"group is granted on one of our SAs via `principals:`, never a project role.")
        if not _FOREIGN_MEMBER_RE.match(member):
            raise SystemExit(f"foreign_members: member {member!r} is not a well-formed "
                             f"'serviceAccount:<id>@<domain>'")
        own = _own_identity(member, cfg, project)
        if own:
            raise SystemExit(f"foreign_members: {member} is {own}; this block is for ANOTHER "
                             f"project's identities only.")
        if member in seen:
            raise SystemExit(f"foreign_members: {member} is declared twice; merge the entries")
        if member in derived:
            raise SystemExit(
                f"foreign_members: {member} is also derived from image_consumers "
                f"({derived[member][0]}). One source per grant: drop the hand-written entry.")
        seen.add(member)
        if not str(entry.get("reason") or "").strip():
            raise SystemExit(f"foreign_members: {member} needs a non-empty `reason` — the grant "
                             f"is invisible from the member's own project.")
        revoke = entry.get("revoke", False)
        if revoke not in (True, False):
            raise SystemExit(f"foreign_members: {member}: `revoke` must be true or false")
        roles = entry.get("roles") or []
        block = entry.get("resource_roles")
        if revoke:
            if roles or block:
                raise SystemExit(f"foreign_members: {member} is `revoke: true` and still lists "
                                 f"roles or resource_roles — a tombstone wants nothing; drop them")
            out.append((member, [], True, []))
            continue
        resources = (_foreign_resources(member, block, project, allow, repo_narrow)
                     if block else [])
        if not roles and not resources:
            raise SystemExit(f"foreign_members: {member} declares neither `roles` nor "
                             f"`resource_roles` (to withdraw a grant, set `revoke: true` and run "
                             f"--prune foreign_members)")
        qualified = _foreign_role_list(member, roles, "", allow, narrow)
        for q in set(qualified).union(*(set(r[3]) for r in resources)):
            require_role_exists(q)          # every role checked before the first write
        out.append((member, qualified, False, resources))
    for member, (_why, resources) in derived.items():
        for q in {r for res in resources for r in res[3]}:
            require_role_exists(q)
        out.append((member, [], False, resources))
    return out


# ── image_consumers: registry readers DERIVED from the consumers' configs ────────
# Owner rulings 2026-12-09 (Q1-Q4; DECISIONS "image_consumers"). A hand-copied reader list missed
# the stage deployers, and a stage roll 403'd on downloadArtifacts. So a prod config names only
# WHO runs its images and from WHICH repositories:
#
#   image_consumers:                               # TOP-LEVEL
#     - project: shop-staging                   # a folder under <config-root>/projects/
#       repositories: [asia-southeast1/backend]
#
# and the engine reads that sibling config and derives, per repository, artifactregistry.reader for
#   - the consumer's Cloud Run service agent, service-<number>@serverless-robot-prod (number read
#     live): Cloud Run pulls the image;
#   - every `deployed_by` deployer of a live `<d>-run` SA: it can roll a revision, and a roll
#     (`run services update`) re-reads the image;
#   - every live SA whose `act_as` names a live `<d>-run` SA: it deploys AS the runtime SA.
# The result is a set of ordinary foreign members (repository grants only, no project roles), so
# ensure binds them and `--prune foreign_members` treats them as declared. A member derived here
# may not also be hand-declared: one source per grant. Q4: `deployed_by`/`act_as` in our own
# configs are the only source of deploy identities.
#
# A derived member is declared ONLY for the image read: prune never removes a project role it
# holds for another reason (only foreign-grantable roles are this block's). To drop a whole
# consumer, replace its entry with `{project: <key>, revoke: true}` (no repositories): nothing is
# bound, and prune withdraws every foreign-grantable repository binding of that project's
# identities. Drop the tombstone once the prune has run. ORDER: the prod grant set changes only
# when PROD is applied, so apply the consumer first (its SAs must exist), then prod.
_IMAGE_CONSUMER_KEYS = {"project", "repositories", "revoke"}
_IMAGE_READER = "artifactregistry.reader"


def _consumer_config(key):
    path = os.path.join(core.config_root(), "projects", key, "config.yaml")
    if not os.path.exists(path):
        raise SystemExit(f"image_consumers: {key}: no config at {path} — a consumer is a folder "
                         f"under <config-root>/projects/ (set --config-root)")
    with open(path) as fh:
        ccfg = yaml.safe_load(fh) or {}
    # A target without `kind` is gcp (provision.targets_of); exactly one gcp target is supported.
    gcps = [ccfg] if "targets" not in ccfg else [
        t for t in ccfg["targets"] or [] if (t or {}).get("kind", "gcp") == "gcp"]
    if len(gcps) > 1:
        raise SystemExit(f"image_consumers: {key}: {path} has {len(gcps)} gcp targets; "
                         f"exactly one is supported")
    gcp = gcps[0] if gcps else {}
    pid = ((gcp.get("project") or {}).get("gcp_id") or "")
    if not pid:
        raise SystemExit(f"image_consumers: {key}: {path} has no project.gcp_id")
    return pid, gcp


def _image_readers(ccfg, pid, key):
    """{member: why} — the deploy identities of a consumer config (the rule above)."""
    try:
        return _image_readers_of(ccfg, pid)
    except SystemExit as e:             # a malformed consumer SA: say where it came from
        raise SystemExit(f"image_consumers: {key}: in projects/{key}/config.yaml: {e}") from None


def _image_readers_of(ccfg, pid):
    live = [sa for sa in ccfg.get("service_accounts") or [] if not _retired(sa)]
    runs = {sa["name"] for sa in live if str(sa.get("name") or "").endswith("-run")}
    out = {f"serviceAccount:service-{_project_number(pid)}@serverless-robot-prod.iam."
           f"gserviceaccount.com": "Cloud Run service agent"}
    for sa in live:
        if sa.get("name") in runs:
            for d in _deployed_by(sa):
                out.setdefault(f"serviceAccount:{d}@{pid}.iam.gserviceaccount.com",
                               f"deployed_by of {sa['name']}")
        targets = sorted(runs & set(sa.get("act_as") or []))
        if targets:
            out.setdefault(f"serviceAccount:{sa['name']}@{pid}.iam.gserviceaccount.com",
                           f"act_as {', '.join(targets)}")
    return out


def _derived_foreign_members(cfg, project, allow, narrow):
    """{member: (why, [(kind, name, ref, [qualified roles])])} from `image_consumers`, in a
    stable order; exits loud on a bad entry or an unreadable consumer config."""
    entries = cfg.get("image_consumers") or []
    if not isinstance(entries, list):
        raise SystemExit(f"image_consumers must be a list, got {entries!r}")
    out, seen = {}, set()
    for entry in entries:
        entry = entry or {}
        key = entry.get("project") or ""
        unknown = sorted(set(entry) - _IMAGE_CONSUMER_KEYS)
        if unknown:
            raise SystemExit(f"image_consumers: {key or '<no project>'} has unknown key(s) "
                             f"{unknown}; allowed: {sorted(_IMAGE_CONSUMER_KEYS)}. The role is "
                             f"fixed ({_IMAGE_READER}) and the readers are derived.")
        if not key:
            raise SystemExit("image_consumers: an entry needs `project: <config folder>`")
        if key in seen:
            raise SystemExit(f"image_consumers: {key} is declared twice; merge the entries")
        seen.add(key)
        repos = entry.get("repositories")
        revoke = entry.get("revoke", False)
        if revoke not in (True, False):
            raise SystemExit(f"image_consumers: {key}: `revoke` must be true or false")
        if revoke:
            if repos:
                raise SystemExit(f"image_consumers: {key} is `revoke: true` and still lists "
                                 f"repositories — a tombstone wants none; drop them")
            pid, _ccfg = _consumer_config(key)
            c("skip", f"  image_consumers: {key} ({pid}) revoke: true — nothing bound; "
                      f"--prune foreign_members withdraws its identities' repository grants")
            continue
        if not isinstance(repos, list) or not repos:
            raise SystemExit(f"image_consumers: {key}: `repositories` must be a non-empty list "
                             f"of '<location>/<repo>'")
        pid, ccfg = _consumer_config(key)
        if pid == project:
            raise SystemExit(f"image_consumers: {key} is this project itself ({project})")
        readers = _image_readers(ccfg, pid, key)
        c("ok", f"  image_consumers: {key} ({pid}) — derived {len(readers)} reader(s) for "
                f"{', '.join(repos)}")
        for member, why in readers.items():
            c("ok", f"    {member}  ← {why}")
            resources = _foreign_resources(
                member, {"artifact_repositories": {r: [_IMAGE_READER] for r in repos}},
                project, allow, narrow)
            own = _own_identity(member, cfg, project)
            if own:
                raise SystemExit(f"image_consumers: {key}: derived {member} is {own}")
            if member in out:                    # two consumers share an identity: union repos
                prev = out[member][1]
                names = {r[1] for r in prev}
                prev.extend(r for r in resources if r[1] not in names)
            else:
                out[member] = (f"image_consumers: {key}, {why}", resources)
    return out


def _project_member_bindings(project, member):
    """{role: {condition expression|None, ...}} the member holds on the PROJECT (live)."""
    raw = gout(["projects", "get-iam-policy", project, "--format=json"])
    out = {}
    for b in (json.loads(raw).get("bindings") if raw else None) or []:
        if member in (b.get("members") or []):
            cond = b.get("condition") or {}
            out.setdefault(b.get("role"), set()).add(cond.get("expression") if cond else None)
    return out


def ensure_foreign_members(cfg, project):
    print("foreign_members:")
    derived = {}
    declared = _declared_foreign_members(cfg, project, derived)
    _ensure_foreign_bindings(declared, project)
    _readback_derived(cfg, project, derived)


# Owner ruling 2026-12-09 (Q3): after an apply, prove each DERIVED reader's EFFECTIVE access with
# Policy Troubleshooter — what IAM evaluates, not what config says. N must equal the derived count
# (a positive control: a short list cannot pass). Only CAN_ACCESS counts; UNKNOWN_* (the caller
# could not read some policy) or an empty read is CANNOT-VERIFY and fails the run like a denial.
# CANNOT_ACCESS is retried on _READBACK_WAITS (seconds): a grant made seconds ago may not have
# propagated. `--quiet`: gcloud would otherwise PROMPT to enable the API and hang the run.
# No `--billing-project`: that sends a quota-project header, which needs
# serviceusage.services.use, and the provisioner holds no serviceusage access. Without it the call
# bills the caller's own project (a service account's home project), like the pubsub/kms/run reads;
# policytroubleshooter.googleapis.com must be enabled there (an anchor step).
_READBACK_PERMISSION = "artifactregistry.repositories.downloadArtifacts"
_READBACK_WAITS = (15, 30, 60)


def _troubleshoot(ref, email):
    raw = gout(["policy-intelligence", "troubleshoot-policy", "iam",
                f"//artifactregistry.googleapis.com/{ref}", f"--principal-email={email}",
                f"--permission={_READBACK_PERMISSION}", "--format=json", "--quiet"])
    try:
        return (json.loads(raw) or {}).get("overallAccessState") if raw.strip() else None
    except ValueError:
        return None


def _readback_derived(cfg, project, derived):
    if not derived:
        return
    if core.DRY:
        c("skip", "read-back of derived readers skipped in dry-run (nothing was bound)")
        return
    by_repo = {}
    for member, (_why, resources) in derived.items():
        for _kind, name, ref, _roles in resources:
            by_repo.setdefault((name, ref), []).append(member)
    failures = []
    for (name, ref), members in sorted(by_repo.items()):
        ok = 0
        for member in members:
            email = member.split(":", 1)[1]
            state = _troubleshoot(ref, email)
            for wait in _READBACK_WAITS:
                if state != "CANNOT_ACCESS":
                    break
                time.sleep(wait)
                state = _troubleshoot(ref, email)
            if state == "CAN_ACCESS":
                ok += 1
            elif state == "CANNOT_ACCESS":
                failures.append(f"{email} cannot read {name}")
            else:
                failures.append(f"CANNOT-VERIFY {email} on {name} (troubleshooter: {state or 'no answer'})")
        c("ok" if ok == len(members) else "err",
          f"read-back {name}: {ok} of {len(members)} principals can read")
        if ok != len(members):
            failures.insert(0, f"{name}: {ok} of {len(members)} principals can read")
    if failures:
        raise SystemExit("foreign_members read-back failed: " + "; ".join(failures))


def _ensure_foreign_bindings(declared, project):
    if not declared:
        c("skip", "no foreign members declared")
        return
    # Every repository must exist before the FIRST write of this subsystem, so a typo in one
    # entry cannot leave an earlier entry's grants half-applied.
    checked = set()
    for member, _roles, _revoke, resources in declared:
        for kind, name, ref, _rroles in resources:
            spec = _RESOURCE_KINDS[kind]
            if (kind, name) not in checked and not sa_gout(spec["args"]("describe", ref, project)):
                raise SystemExit(
                    f"foreign_members: {member}: {spec['noun']} {name!r} does not exist in "
                    f"{project}. It is app-owned — create it first; the engine binds on "
                    f"resources, never creates them.")
            checked.add((kind, name))
    for member, roles, revoke, resources in declared:
        if revoke:
            c("skip", f"{member}: revoke: true — nothing bound; --prune foreign_members removes it")
            continue
        held = _project_member_bindings(project, member) if roles else {}
        for role in roles:
            if None in held.get(role, ()):
                c("ok", f"  {role} → {member}")
            else:
                do(["projects", "add-iam-policy-binding", project, f"--member={member}",
                    f"--role={role}", "--condition=None"], project, f"  bind {role} → {member}")
        for kind, name, ref, rroles in resources:
            spec = _RESOURCE_KINDS[kind]
            rheld = {r for r, m, cond in _resource_bindings(kind, ref, project)
                     if m == member and cond is None}      # a conditional grant is not "held"
            for role in rroles:
                if role in rheld:
                    c("ok", f"  {spec['noun']} {name}: {role} → {member}")
                else:
                    bind(spec["args"]("add-iam-policy-binding", ref, project) +
                         [f"--member={member}", f"--role={role}", "--condition=None"],
                         project, f"  bind {role} on {spec['noun']} {name} → {member}")


def _resource_bindings(kind, ref, project):
    """Live (role, member, condition expression|None) on one resource. Unlike resource_policy()
    it keeps conditions: gcloud refuses a non-interactive add/remove without `--condition` on a
    policy that holds any conditional binding, and a conditional grant is not engine-owned."""
    raw = sa_gout(_RESOURCE_KINDS[kind]["args"]("get-iam-policy", ref, project) + ["--format=json"])
    out = []
    for b in (json.loads(raw).get("bindings") if raw else None) or []:
        cond = (b.get("condition") or {}).get("expression")
        for m in b.get("members") or []:
            out.append((b.get("role"), m, cond))
    return out


# gcloud turns a location that does not answer into a stderr WARNING, a short result and exit 0.
_LIST_PARTIAL_MARKERS = ("Failed to list repositories", "Cloud Run regions did not respond")


def gout_strict(args):
    """A read with NO absent markers that also fails on gcloud's partial-list warning.
    `artifacts repositories list` turns a location's HTTP 5xx into a stderr WARNING
    ("Failed to list repositories for project …") plus an empty result, exit 0
    (googlecloudsdk command_lib/artifacts/util.py ListLocationRepos) — a short list that would
    otherwise read as "nothing to remove". `run jobs list` does the same for a region
    ("The following Cloud Run regions did not respond", api_lib/run/global_methods.py)."""
    def run():
        r = gcloud(args, check=True)
        if any(m in (r.stderr or "") for m in _LIST_PARTIAL_MARKERS):
            sys.exit(f"read incomplete (gcloud skipped a location): {' '.join(args)}\n"
                     f"{r.stderr.strip()}")
        return r.stdout
    return core.read(run, (), label=" ".join(args))


def _list_artifact_repositories(project):
    """Every AR repository in the project, ALL locations, as `<location>/<repo>` -> full ref.
    `--location=all` overrides an `artifacts/location` property (which would silently narrow the
    list to one location); gcloud then lists the project's locations first (needs
    artifactregistry.locations.list) and each location's repositories.
    `json(name)`, never `value(name)`: the command's display transform shortens `name` to the
    bare repository id in `value()` output (live gcloud 580: `backend`), while `json()` keeps
    the API's full `projects/<p>/locations/<l>/repositories/<r>`."""
    out = {}
    raw = gout_strict(["artifacts", "repositories", "list", "--project", project,
                       "--location=all", "--format=json(name)"])
    try:
        items = json.loads(raw) if raw.strip() else []
    except ValueError:
        raise SystemExit(f"prune foreign_members: repository list is not JSON: {raw[:200]!r}")
    for item in items:
        name = (item or {}).get("name", "") if isinstance(item, dict) else ""
        parts = name.split("/")
        if len(parts) == 6 and parts[2] == "locations" and parts[4] == "repositories":
            out[f"{parts[3]}/{parts[5]}"] = name
        else:
            raise SystemExit(f"prune foreign_members: unexpected repository name {name!r}")
    return out


def _checked_repository_list(declared, project):
    """The full repository list, read BEFORE any prune write; fails closed if a configured repo
    is not in it."""
    repos = _list_artifact_repositories(project)
    configured = {name for _m, _r, _v, res in declared for k, name, _ref, _rr in res
                  if k == "artifact_repositories"}
    missing = sorted(configured - set(repos))
    if missing:
        raise SystemExit(
            f"prune foreign_members: configured repositor{'y' if len(missing) == 1 else 'ies'} "
            f"{', '.join(missing)} not in the repository list ({len(repos)} listed). A short list "
            f"would make 'nothing to remove' a lie — check the list permission and the repo.")
    return repos


def _consumer_owned(cfg):
    """A predicate: is `member` an identity of an `image_consumers` project (one of its SAs, or
    its Cloud Run service agent)? On this project's repositories those identities are owned by
    the derivation, so prune withdraws one the derivation no longer produces — without this, a
    deployer dropped from the consumer config would keep its grant (it is no longer declared)."""
    owned = set()
    for entry in cfg.get("image_consumers") or []:
        pid, _ccfg = _consumer_config((entry or {}).get("project") or "")
        owned.add(f"@{pid}.iam.gserviceaccount.com")
        owned.add(f"service-{_project_number(pid)}@serverless-robot-prod.iam.gserviceaccount.com")

    def is_owned(member):
        if not member.startswith("serviceAccount:"):
            return False
        email = member.split(":", 1)[1]
        return email in owned or any(o.startswith("@") and email.endswith(o) for o in owned)
    return is_owned


def _prune_foreign_repositories(declared, repos, project, owned=lambda _m: False):
    """Q3 (owner 2026-12-08): on every repository, remove a declared member's binding config no
    longer lists — and (image_consumers) a consumer identity's foreign-grantable binding that is
    no longer derived nor declared. Returns True if anything was extra."""
    wanted = {member: {(name, role) for k, name, _ref, rr in res
                       if k == "artifact_repositories" for role in rr}
              for member, _r, _v, res in declared}
    narrow = foreign_grantable_roles()
    extra = False
    for name, ref in sorted(repos.items()):
        for role, member, cond in _resource_bindings("artifact_repositories", ref, project):
            if member not in wanted and not (owned(member) and role in narrow):
                continue                       # undeclared, not a consumer's → never touched
            if (name, role) in wanted.get(member, ()):
                continue                       # still declared → keep
            if cond is not None:
                c("skip", f"{member}: conditional binding {role} on repository {name} not "
                          f"engine-owned, kept")
                continue
            extra = True
            undo(_RESOURCE_KINDS["artifact_repositories"]["args"]("remove-iam-policy-binding", ref,
                                                                   project) +
                 [f"--member={member}", f"--role={role}", "--condition=None"],
                 project, f"unbind {role} on repository {name} from {member}")
    c("ok", f"examined {len(repos)} repositories for foreign-member bindings")
    return extra


def prune_foreign_members(cfg, project):
    """Remove an UNconditional project role held by a DECLARED foreign member that the config no
    longer lists (all of them, for a `revoke: true` tombstone). Undeclared members are never
    touched (the engine owns no other project's identities), conditional bindings are reported
    and kept, and a role outside grantable-roles.txt is a stray the provisioner cannot remove.
    Not covered: once the member SA is DELETED, IAM rewrites it as `deleted:serviceAccount:…`,
    which no declared member matches; that residue is a human's to remove."""
    print("prune foreign_members:")
    derived = {}
    declared = _declared_foreign_members(cfg, project, derived)
    consumers = bool(cfg.get("image_consumers"))   # a consumer tombstone derives no member
    if not declared and not consumers:
        c("skip", "no foreign members declared")
        return
    # The repository scan runs only when some entry has (or may have had) a repository grant: one
    # carrying resource_roles, a tombstone, or image_consumers. A roles-only config needs neither
    # the AR API nor jgdGarIamAdmin. Read BEFORE any write: a short list fails closed, unchanged.
    scan = consumers or any(res or revoke for _m, _r, revoke, res in declared)
    repos = _checked_repository_list(declared, project) if scan else None
    if not scan:
        c("skip", "no repository grants declared and no tombstone — repository scan skipped")
    allow, extra = grantable_roles(strict=True), False
    narrow = foreign_grantable_roles()
    for member, roles, _revoke, _resources in declared:
        for role, conds in sorted(_project_member_bindings(project, member).items()):
            if any(x is not None for x in conds):
                c("skip", f"{member}: conditional binding {role} not engine-owned, kept")
            if None not in conds or role in roles:
                continue
            if member in derived and role not in narrow:
                c("skip", f"{member}: {role} — derived for the image read only; not this "
                          f"block's to remove, kept")
                continue
            extra = True
            if role in allow:
                undo(["projects", "remove-iam-policy-binding", project, f"--member={member}",
                      f"--role={role}", "--condition=None"], project,
                     f"unbind {role} from {member}")
            else:
                c("err", f"{member}: stray {role} (provisioner cannot remove — IP3)")
                core.STRAY.append(f"{member}: {role}")
    if scan:
        extra = _prune_foreign_repositories(declared, repos, project,
                                            _consumer_owned(cfg)) or extra
    if not extra:
        c("ok", "no extra foreign-member roles")


# ── baseline (ADR-016): a declared API list + KMS key rings and keys ──────────
# The second owner-ruled exception to ADR-001's access-only scope (after ADR-015), for exactly
# two resource kinds. Create/enable only: an API is never turned off, a key ring/key/version is
# never deleted or destroyed, and `--prune` is report-only. Config (one block per project):
#   baseline:
#     apis: [cloudresourcemanager.googleapis.com, sts.googleapis.com, cloudkms.googleapis.com]
#     kms:  [<location>/<keyring>/<key>]        # the id format of resource_roles.kms_keys
# Runs FIRST (dict order of HANDLERS): APIs, then key rings, then keys, before every access step.
_BASELINE_KEYS = {"apis", "kms"}
_BASELINE_REQUIRED_APIS = ("cloudresourcemanager.googleapis.com", "sts.googleapis.com")
_CLOUDKMS_API = "cloudkms.googleapis.com"


def _baseline(cfg):
    """(apis, kms ids, {id: rotation days}) from `baseline:`, or None when absent. A `kms` entry is a
    bare id or `{id, rotation: <n>d}`. Invalid config exits at plan time."""
    if "baseline" not in cfg:
        return None
    b = cfg["baseline"]
    if not isinstance(b, dict):
        sys.exit(f"baseline: must be a mapping with `apis` and optional `kms`, got {type(b).__name__}")
    extra = sorted(set(b) - _BASELINE_KEYS)
    if extra:
        sys.exit(f"baseline: unknown key(s) {extra}; only {sorted(_BASELINE_KEYS)} are allowed")
    apis, kms = b.get("apis"), b.get("kms") or []
    if (not isinstance(apis, list) or not apis
            or not all(isinstance(a, str) and a.strip() for a in apis)):
        sys.exit("baseline: `apis` is required: a non-empty list of service names")
    if not isinstance(kms, list):
        sys.exit("baseline: `kms` must be a list of '<location>/<keyring>/<key>' ids or "
                 "{id: ..., rotation: <n>d} mappings")
    ids, rotation = [], {}
    for entry in kms:
        if isinstance(entry, dict):
            if "id" not in entry or set(entry) - {"id", "rotation", KMS_USED_BY}:
                sys.exit(f"baseline: kms entry {entry!r} must have `id` and may have `rotation` and "
                         f"`used_by`, nothing else")
            kid = entry["id"]
            if KMS_USED_BY in entry:
                used = entry[KMS_USED_BY]
                if (not isinstance(used, list) or not used
                        or not all(isinstance(n, str) and n for n in used) or len(set(used)) != len(used)):
                    sys.exit(f"baseline: kms {kid!r} used_by must be a non-empty list of unique service "
                             f"account names, got {used!r}")
            if "rotation" in entry:
                rot = entry["rotation"]
                m = re.fullmatch(r"([0-9]+)d", rot) if isinstance(rot, str) else None
                if not m or int(m.group(1)) < 1:
                    sys.exit(f"baseline: kms {kid!r} rotation {rot!r} must be a whole number of days "
                             f">= 1, written like '90d'")
                rotation[kid] = int(m.group(1))
        elif isinstance(entry, str):
            kid = entry
        else:
            sys.exit(f"baseline: kms entry {entry!r} must be an id string or a mapping")
        if not isinstance(kid, str):
            sys.exit(f"baseline: kms id {kid!r} must be a string")
        _kms_ref(kid, "p")      # shape check, shared with resource_roles.kms_keys
        ids.append(kid)
    kms = ids
    need = list(_BASELINE_REQUIRED_APIS) + ([_CLOUDKMS_API] if kms else [])
    missing = [a for a in need if a not in apis]
    if missing:
        sys.exit(f"baseline: `apis` must also list {missing} (ADR-016 decision 2)")
    return list(dict.fromkeys(apis)), list(dict.fromkeys(kms)), rotation


# A key names the accounts that use it. Bound by the resource_roles handler, not by baseline: baseline
# runs before service_accounts creates a declared account. Adds only.
KMS_USED_BY = "used_by"
KMS_USER_ROLE = "roles/cloudkms.cryptoKeyEncrypterDecrypter"


def _kms_used_by(cfg):
    """{key id: [service account names]} for the baseline keys that carry `used_by`."""
    if _baseline(cfg) is None:
        return {}
    out = {}
    for entry in cfg["baseline"].get("kms") or []:
        if isinstance(entry, dict) and KMS_USED_BY in entry:
            names = out.setdefault(entry["id"], [])
            names += [n for n in entry[KMS_USED_BY] if n not in names]
    return out


def _carries_used_by(cfg):
    """Whether some kms entry has `used_by`, read from the raw config without validating it."""
    baseline = cfg.get("baseline")
    kms = baseline.get("kms") if isinstance(baseline, dict) else None
    return isinstance(kms, list) and any(isinstance(e, dict) and KMS_USED_BY in e for e in kms)


def _baseline_keys(cfg):
    got = _baseline(cfg)
    return set(got[1]) if got else set()


def _report_undeclared_kms(project, kms):
    """Live key rings/keys in the declared locations that config does not name: reported, never
    removed (ADR-016 decision 1). Reads only."""
    want = {tuple(k.split("/")) for k in kms}
    n = 0
    for loc in sorted({k[0] for k in want}):
        for ring in sorted(_kms_live_list(project, ["kms", "keyrings", "list", "--location", loc])):
            if not any(w[:2] == (loc, ring) for w in want):
                n += 1
                print(f"::warning::baseline: live key ring {loc}/{ring} is not declared "
                      f"(reported, never removed)")
            for key in sorted(_kms_live_list(project, ["kms", "keys", "list", "--keyring", ring,
                                                       "--location", loc])):
                if (loc, ring, key) not in want:
                    n += 1
                    print(f"::warning::baseline: live key {loc}/{ring}/{key} is not declared "
                          f"(reported, never removed)")
    return n


def _kms_live_list(project, args):
    out = gout(args + ["--format=value(name)"], project)
    return {line.rsplit("/", 1)[-1] for line in out.splitlines() if line.strip()}


def _warn_rotation_drift(kid, want_days, live_period):
    """A live key whose rotationPeriod differs from the declared one: a warning naming both values.
    Never a `~ would`, never a failure, never a mutation (cloudkms.cryptoKeys.update is not granted)."""
    live_s = int(live_period[:-1]) if re.fullmatch(r"[0-9]+s", live_period or "") else None
    if (want_days * 86400 if want_days else None) == live_s:
        return
    want = f"{want_days}d ({want_days * 86400}s)" if want_days else "none"
    print(f"::warning::baseline: kms key {kid} rotation drift: declared {want}, live "
          f"{live_period or 'none'} (reported, never changed)")


def ensure_baseline(cfg, project):
    print("baseline:")
    got = _baseline(cfg)
    if got is None:
        c("skip", "no baseline declared")
        return
    apis, kms, rotation = got
    live = set(gout(["services", "list", "--enabled", "--format=value(config.name)"],
                    project).split())
    for api in apis:
        if api in live:
            c("ok", f"api {api}")
        else:
            do(["services", "enable", api], project, f"enable api {api}")
    # cloudkms off live (declared above, so this run turns it on): every ring and key is
    # "would create" and nothing is listed against the disabled API (ADR-016 decision 3).
    kms_on = _CLOUDKMS_API in live
    rings_done = set()
    for k in kms:
        loc, ring, key = k.split("/")
        ring_live = kms_on and bool(gout(["kms", "keyrings", "describe", ring, "--location", loc,
                                          "--format=value(name)"], project))
        if ring_live:
            c("ok", f"kms key ring {loc}/{ring}")
        elif (loc, ring) not in rings_done:
            do(["kms", "keyrings", "create", ring, "--location", loc], project,
               f"create kms key ring {ring} ({loc})")
        rings_done.add((loc, ring))
        key_live = ring_live and gout(["kms", "keys", "describe", key, "--keyring", ring,
                                       "--location", loc, "--format=value(name,rotationPeriod)"],
                                      project)
        if key_live:
            c("ok", f"kms key {k}")
            _warn_rotation_drift(k, rotation.get(k), key_live.partition("\t")[2].strip())
        else:
            # A symmetric encryption key, the only kind the platform uses. Rotation is set at
            # create only (owner ruling 2026-12-05); no other attribute is reconciled.
            args = ["kms", "keys", "create", key, "--keyring", ring, "--location", loc,
                    "--purpose=encryption"]
            if k in rotation:
                nxt = (datetime.datetime.now(datetime.timezone.utc)
                       + datetime.timedelta(days=rotation[k])).strftime("%Y-%m-%dT%H:%M:%SZ")
                args += [f"--rotation-period={rotation[k]}d", f"--next-rotation-time={nxt}"]
            do(args, project, f"create kms key {key} ({loc}/{ring})"
                              + (f" rotating every {rotation[k]}d" if k in rotation else ""))
    undeclared = _report_undeclared_kms(project, kms) if kms and kms_on else 0
    print(f"  baseline: examined {len(apis)} API(s), {len(kms)} key(s); "
          f"{undeclared} undeclared live (never removed)")


def prune_baseline(cfg, project):
    """Report-only. ADR-016: no API is ever turned off and no key ring, key or version is ever
    deleted, `--prune` included."""
    print("prune baseline:")
    got = _baseline(cfg)
    if got is None:
        c("skip", "no baseline declared")
        return
    _apis, kms, _rot = got
    live = set(gout(["services", "list", "--enabled", "--format=value(config.name)"],
                    project).split())
    undeclared = _report_undeclared_kms(project, kms) if kms and _CLOUDKMS_API in live else 0
    c("ok", f"baseline is never pruned (APIs stay on, keys stay); {undeclared} undeclared live key "
            f"object(s) reported")


HANDLERS = {
    # FIRST: dict order is run order, and the APIs and keys must exist before any access step.
    "baseline": ensure_baseline,
    "service_accounts": ensure_service_accounts,
    "act_as": ensure_act_as,
    "resource_roles": ensure_resource_roles,
    # AFTER service_accounts — dict order is run order (provision.run), and this binds ON an
    # SA, so the SA has to exist first on a fresh project.
    "principals": ensure_principals,
    "foreign_members": ensure_foreign_members,
    "wif": ensure_wif,
}


# ── prune (removal reconcile) ────────────────────────────────────────────────
# A subtractive pass: remove project role bindings that config no longer declares.
# Off by default; only runs under --prune (destructive). This is the sanctioned way
# to reconcile removals via the Provision workflow (never a terminal `gcloud`).
# See ADR-001 "prune" open question + DECISIONS 2026-07-01.
def _remove_binding(project, email, role, who):
    undo(["projects", "remove-iam-policy-binding", project,
          f"--member=serviceAccount:{email}", f"--role={role}", "--condition=None"],
         project, f"unbind {role} from {who}")


def prune_service_accounts(cfg, project):
    _PLANNED_REMOVALS.clear()
    print("prune service_accounts:")
    validate_retired(cfg)
    allow = None
    for sa in cfg.get("service_accounts", []):
        name, email = sa["name"], sa_email(sa["name"], project)
        # Expanded, or every role a capability grants reads as "extra" and the pruner
        # unbinds exactly what the config just asked for. A retired SA wants NOTHING.
        want = set() if _retired(sa) else set(
            _expand_roles(sa.get("roles"), f"service_accounts: {sa['name']}"))
        _check_hm_overlap(sa, want)
        # The engine only ever writes UNconditional bindings, so it only removes those. A
        # conditional binding (declared human-managed, drifted, or any other role) is reported
        # and kept; a role held both ways plans at most ONE unconditional unbind.
        bindings = sorted(sa_project_bindings(project, email), key=lambda b: tuple(map(str, b)))
        for role, title, expr in bindings:
            if expr is not None:
                c("skip", f"{name}: conditional binding {role} ({title}) not engine-owned, kept")
        extra = sorted({r for r, _, expr in bindings if expr is None and r not in want})
        if not extra:
            c("ok", f"{name}: no extra roles")
            continue
        allow = grantable_roles() if allow is None else allow
        for role in extra:
            if role in allow:
                _remove_binding(project, email, role, name)
            else:
                # IAM would deny this revoke at apply (GCP cannot express "revoke but never
                # grant"), so planning `~ would unbind` would make the dry-run a lie. Report it
                # for a human; not a mutation, but the prune fails at the end.
                c("err", f"{name}: stray {role} (provisioner cannot remove — IP3)")
                core.STRAY.append(f"{name}: {role}")
    _prune_account_set_roles(cfg, project)
    _prune_project_made_roles(cfg, project)


def _prune_project_made_roles(cfg, project):
    """In the project-owned mode a project-made account may hold no project role: remove the direct,
    unconditional, grantable ones. Roles of declared and unmarked accounts are not touched here."""
    names = sorted(_project_made_names(cfg, project))
    if not _project_owned(cfg):
        return
    bindings = _project_policy_bindings(project, "prune service_accounts") if names else []
    allow, held_any = None, False
    for name in names:
        email, who = sa_email(name, project), f"{name} (project-made)"
        held = sorted({(str(b.get("role")), (b.get("condition") or {}).get("title"), bool(b.get("condition")))
                       for b in bindings if f"serviceAccount:{email}" in (b.get("members") or [])}, key=str)
        for role, title, conditional in held:
            held_any = True
            if conditional:
                c("skip", f"{who}: conditional binding {role} ({title}) not engine-owned, kept")
                continue
            allow = grantable_roles() if allow is None else allow
            if role in allow:
                _remove_binding(project, email, role, who)
                if core.DRY:
                    _PLANNED_REMOVALS.add((email, role))
            else:
                c("err", f"{who}: stray {role} (provisioner cannot remove — IP3)")
                core.STRAY.append(f"{who}: {role}")
    if not held_any:
        c("ok", f"project-made ({len(names)}): no project roles")


def _prune_account_set_roles(cfg, project):
    """Remove the account-set roles the key no longer lists. Only THIS project's set is touched."""
    want = _account_set_roles(cfg)
    if want is None:
        return
    member = _account_set_member(project)
    held = _project_member_bindings(project, member)
    allow = None
    for role in sorted(held):
        if held[role] - {None}:
            c("skip", f"account set: conditional binding {role} not engine-owned, kept")
        if None not in held[role] or role in want:
            continue
        allow = grantable_roles() if allow is None else allow
        if role in allow:
            undo(["projects", "remove-iam-policy-binding", project, f"--member={member}",
                  f"--role={role}", "--condition=None"], project,
                 f"unbind {role} from every service account of {project} (account set)")
            if core.DRY:
                _PLANNED_REMOVALS.add((member, role))
        else:
            c("err", f"account set: stray {role} (provisioner cannot remove — IP3)")
            core.STRAY.append(f"account set: {role}")


def provisioner_identity(cfg, project):
    """(email, scope) for whichever SA brokers access to this project.

    Default — no `provisioner:` block — is the per-project anchor SA, whose roles are bound
    ON the project, which is what `sa_project_roles` reads. A FLEET anchor instead puts one
    SA in a host project and grants it at an org/folder node; those bindings are not on the
    project and are invisible to a project-level read. `scope` (e.g. "organizations/123")
    says where to go looking, and is None for the per-project shape.
    """
    p = cfg.get("provisioner") or {}
    return (p.get("service_account") or sa_email(PROVISIONER_SA, project),
            p.get("scope") or None)


def _scope_roles(scope, email):
    """Roles bound to `email` at an org/folder node. Fails loud if it cannot read: a
    permission gap must never be indistinguishable from 'no extra roles'."""
    kind, _, ident = scope.partition("/")
    member = f"serviceAccount:{email}"
    common = ["get-iam-policy", ident, "--flatten=bindings[].members",
              f"--filter=bindings.members={member}", "--format=value(bindings.role)"]
    if kind == "organizations":
        args = ["organizations"] + common
    elif kind == "folders":
        args = ["resource-manager", "folders"] + common
    else:
        sys.exit(f"provisioner.scope must be organizations/<id> or folders/<id>, got {scope!r}")
    return [r for r in gout(args).splitlines() if r]


def _audit_scope_grants(email, scope, keep):
    """DETECT drift on a scope-scoped provisioner. Deliberately never removes anything.

    The identity holding these grants must not be able to rewrite them — that is why it
    holds a read-only custom role here and not organizationAdmin. An identity that can
    silently 'fix' its own privilege drift is not being policed. So this reports and fails;
    a human decides.
    """
    print(f"audit provisioner grants at {scope}:")
    allowed = set(keep) | {f"{scope}/roles/{SCOPE_READER_ROLE_ID}",
                           f"{scope}/roles/{FLEET_SA_ADMIN_ROLE_ID}"}
    live = _scope_roles(scope, email)
    if not live:
        # Not 'clean': the SA is supposed to hold its predefined roles here. Empty means
        # the grants moved, or this is the wrong scope — either way, say so.
        c("err", f"{email} holds NO roles at {scope} — wrong scope, or the fleet grant is gone")
        return [f"no roles bound to {email} at {scope}"]
    extra = [r for r in live if r not in allowed]
    for role in live:
        if role in allowed:
            c("ok", f"keep {role}")
    for role in extra:
        c("err", f"UNDECLARED at {scope}: {role}")
    if extra:
        c("err", "not removed by design — a scope grant is changed by a human, "
                 "not by the identity that benefits from it")
    return [f"undeclared role {r}" for r in extra]


def _wif_base(cfg, project):
    """`//iam.googleapis.com/projects/<n>/locations/global/workloadIdentityPools/<pool>/` for THIS
    project's own pool, or None when no pool is configured. Compared as a whole prefix: an
    org-name substring says nothing about WHICH pool (or project) a member comes from."""
    pool = (cfg.get("wif") or {}).get("pool")
    if not pool:
        return None
    num = str(cfg["project"].get("gcp_number") or
              gout(["projects", "describe", project, "--format=value(projectNumber)"], project))
    return f"//iam.googleapis.com/projects/{num}/locations/global/workloadIdentityPools/{pool}/"


# GCP service-account ids are 6-30 chars: [a-z]([-a-z0-9]*[a-z0-9]).
_DEPLOYER_RE = re.compile(r"^(?=.{6,30}$)[a-z][a-z0-9-]*[a-z0-9]-deployer$")


def _deployed_by(sa):
    """The deployers a runtime SA names in `deployed_by` — project-made `<deployable>-deployer`
    SAs (owner ruling 21, one writer per SA policy). Refuses anything else: it is valid only on an
    SA named `<d>-run` with no WIF links, and must be exactly [`<d>-deployer`], so a shared JGD
    identity (or another deployable's deployer) can never be granted actAs through it."""
    got = sa.get("deployed_by")
    if got is None:
        return []
    name = sa.get("name") or ""
    d = name[:-len("-run")] if name.endswith("-run") else None
    if (not isinstance(got, list) or not d or sa.get("wif_repos") or sa.get("wif_subjects")
            or got != [f"{d}-deployer"] or not _DEPLOYER_RE.match(got[0])):
        sys.exit(f"service account {name!r}: deployed_by is valid only on a '<d>-run' SA with no "
                 f"wif_repos/wif_subjects and must be exactly ['<d>-deployer'] "
                 f"(a 6-30 char SA id), got {got!r}")
    return got


# Google-managed service agents a runtime SA may DECLARE (phase 1 is declare-only: sa_audit stops
# flagging the pair; nothing is written). short name -> (agent domain label, FIXED roles). Adding an
# entry is a decision, not a commit: it blesses a Google-owned identity on a runtime SA's policy.
SERVICE_AGENTS = {
    # Pub/Sub push with OIDC auth: the agent must mint tokens for the push-auth SA
    # https://cloud.google.com/pubsub/docs/authenticate-push-subscriptions
    "pubsub": ("gcp-sa-pubsub", ["roles/iam.serviceAccountTokenCreator"]),
}

_PROJECT_NUMBERS = {}   # project id -> number; one read-only describe per run


def _project_number(project):
    """The project's number via a read-only describe, cached. Fails loudly: a service-agent member
    built from a guessed number would be a wrong identity, so there is no fallback."""
    if project not in _PROJECT_NUMBERS:
        num = (gout(["projects", "describe", project, "--format=value(projectNumber)"], project)
               or "").strip()
        if not num.isdigit():
            sys.exit(f"cannot read the project number of {project!r} (got {num!r}); "
                     f"refusing to guess a member built from it")
        _PROJECT_NUMBERS[project] = num
    return _PROJECT_NUMBERS[project]


def _service_agents(sa, project):
    """[(role, member), ...] for the Google service agents a runtime SA declares in
    `service_agents: [pubsub]`. Valid only on an SA named `<d>-run` (the `deployed_by` rule), as a
    list of names in SERVICE_AGENTS; anything else fails at plan time. The project number is read
    only when an agent is actually declared."""
    got = sa.get("service_agents")
    if got is None:
        return []
    name = sa.get("name") or ""
    if not name.endswith("-run") or len(name) == len("-run"):
        sys.exit(f"service account {name!r}: service_agents is valid only on a '<d>-run' SA")
    if not isinstance(got, list) or not got or any(g not in SERVICE_AGENTS for g in got):
        sys.exit(f"service account {name!r}: service_agents must be a non-empty list of "
                 f"{sorted(SERVICE_AGENTS)}, got {got!r}")
    num, out = _project_number(project), []
    for g in got:
        domain, roles = SERVICE_AGENTS[g]
        out += [(r, f"serviceAccount:service-{num}@{domain}.iam.gserviceaccount.com") for r in roles]
    return out


def _declared_sa_grants(cfg, project, base):
    """{target SA name: {(role, member), ...}} — what config says each SA's own policy holds.
    WIF links (`wif_repos` principalSets, `wif_subjects` principals) under workloadIdentityUser,
    `act_as` holders and `deployed_by` deployers under serviceAccountUser, `service_agents`
    (Google-managed agents, fixed roles from SERVICE_AGENTS), SA-level `resource_roles.service_accounts` and
    `principals[].resource_roles.service_accounts` under the roles they name."""
    wif_user, sa_user = "roles/iam.workloadIdentityUser", "roles/iam.serviceAccountUser"
    sas = cfg.get("service_accounts") or []
    out = {sa["name"]: set() for sa in sas}
    for sa in sas:
        got = out[sa["name"]]
        for repo in sa.get("wif_repos") or []:
            if base:
                got.add((wif_user, f"principalSet:{base}attribute.repository/{repo}"))
        for link in sa.get("wif_subjects") or []:
            if base:
                got.add((wif_user, f"principal:{base}subject/repo:{link['repo']}:environment:"
                                   f"{link['environment']}"))
        for d in _deployed_by(sa):                  # the TARGET lists its project-made deployers
            got.add((sa_user, f"serviceAccount:{sa_email(d, project)}"))
        got.update(_service_agents(sa, project))    # declare-only: ensure never writes these
        holder = f"serviceAccount:{sa_email(sa['name'], project)}"
        for target in sa.get("act_as") or []:
            out.setdefault(target, set()).add((sa_user, holder))
        for target, roles in ((sa.get("resource_roles") or {}).get("service_accounts") or {}).items():
            for role in roles or []:
                out.setdefault(target, set()).add((_qualify(role), holder))
    for p in cfg.get("principals") or []:
        member = (p or {}).get("member")
        kinds = (p or {}).get("resource_roles") or {}
        for target, roles in (kinds.get("service_accounts") or {}).items():
            for role in roles or []:
                out.setdefault(target, set()).add((_qualify(role), member))
    return out


def _live_declared_sas(cfg, project):
    """Names of the declared, not-`retire: true` SAs that `describe` proves live right now. The
    audit reads this itself: a `--prune` run and `--only sa_audit` run no step that creates SAs,
    so nothing else can say whether a declared SA exists yet. A new project has none live."""
    return [sa["name"] for sa in cfg.get("service_accounts") or [] if not _retired(sa)
            and sa_gout(["iam", "service-accounts", "describe", sa_email(sa["name"], project),
                      "--format=value(email)"], project)]


def _sa_audit_findings(cfg, project, strict=True, live=None):
    """([finding, ...], examined) — reads one policy per declared SA; mutates nothing.
    `strict=False` (the add-mode report) downgrades a missing grantable-roles.txt to a warning.
    `live` is `_live_declared_sas` when the caller already read it; None reads it here.

    A (role, member) binding is expected only when config declares that exact pair (owner ruling
    21: one writer per SA policy). There is no same-org allowance: a repo link nobody declared on a
    declared SA is UNDECLARED, whoever added it."""
    validate_retired(cfg)
    sas = cfg.get("service_accounts") or []
    base = _wif_base(cfg, project)
    declared = _declared_sa_grants(cfg, project, base)
    findings, examined = [], 0
    allow, allow_read = None, False
    listed = [None]
    for sa in sas:
        email = sa_email(sa["name"], project)
        if _retired_and_unlisted(sa, project, listed):
            c("ok", f"{sa['name']}: deleted, drop the entry")
            continue
        raw = sa_gout(["iam", "service-accounts", "get-iam-policy", email, "--project", project,
                    "--format=json"], project)
        if not raw:
            if _retired(sa):
                c("ok", f"{sa['name']}: deleted, drop the entry")
            else:
                c("skip", f"{sa['name']}: no readable policy (SA absent?)")
            continue
        examined += 1
        # F3: roles the SA HOLDS on the project (not the policy on it). Only the ones the
        # provisioner CANNOT remove are findings here; a removable extra is the pruner's work.
        want_roles = set() if _retired(sa) else set(
            _expand_roles(sa.get("roles"), f"service_accounts: {sa['name']}"))
        _check_hm_overlap(sa, want_roles)
        hm = _human_managed(sa)
        held = {}
        for b in (sa_project_bindings(project, email) if hm else ()):
            held.setdefault(b[0], set()).add(b)
        # A declared human-managed role is judged below (ok / drifted / missing), never as a stray,
        # unless the SA also holds it UNconditionally (the declaration covers only the conditional form).
        covered = {r for r, bs in held.items()
                   if r in {h[0] for h in hm} and all(b[1] is not None for b in bs)}
        extra = [r for r in sa_project_roles(project, email)
                 if r not in want_roles and r not in covered]
        if extra and not allow_read:
            allow, allow_read = grantable_roles(strict), True
        for role in extra if allow is not None else []:
            if role not in allow:
                c("err", f"STRAY on {sa['name']}: holds {role} (provisioner cannot remove — IP3)")
                findings.append(f"{sa['name']}: stray role (provisioner cannot remove — IP3) "
                                f"{role}; a human removes it")
        for role, title, expr in sorted(hm):
            if (role, title, expr) in held.get(role, ()):
                c("ok", f"{sa['name']}: ok human-managed {role} ({title})")
            elif any(b[1] is not None for b in held.get(role, ())):
                c("err", f"{sa['name']}: human-managed binding drifted: {role} is held under a "
                         f"different condition than declared ({title})")
                findings.append(f"{sa['name']}: human-managed binding drifted {role} ({title})")
            else:
                c("err", f"{sa['name']}: human-managed binding missing: {role} ({title})")
                findings.append(f"{sa['name']}: human-managed binding missing {role} ({title})")
        # ANY other live conditional binding of a human-managed role is drift, even beside the
        # exact declared one (a wider condition would otherwise hide behind it).
        for role in sorted({h[0] for h in hm}):
            for b in sorted(held.get(role, ()), key=lambda b: tuple(map(str, b))):
                if b[1] is not None and b not in hm:
                    c("err", f"{sa['name']}: human-managed binding drifted: {role} is also held "
                             f"under an undeclared condition ({b[1]})")
                    findings.append(f"{sa['name']}: human-managed binding drifted {role} ({b[1]})")
        want = declared.get(sa["name"], set())
        bad = []
        for b in json.loads(raw).get("bindings") or []:
            role = b.get("role")
            for m in b.get("members") or []:
                if (role, m) in want:
                    continue
                bad.append((role, m))
        for role, m in bad:
            c("err", f"UNDECLARED on {sa['name']}: {m} holds {role}")
        findings += [f"{sa['name']}: {m} holds {role}" for role, m in bad]
        if not bad:
            c("ok", f"{sa['name']}: every binding is declared")
    findings += _orphan_findings(cfg, project, _live_declared_sas(cfg, project) if live is None else live)
    return findings, examined


def _unknown_accounts(cfg, project, listed):
    """[(name, description)] of the listed accounts config does not know (see _orphan_findings)."""
    suffix = f"@{project}.iam.gserviceaccount.com"
    sas = cfg.get("service_accounts") or []
    known = {sa["name"] for sa in sas} | {PROVISIONER_SA}
    known.add(provisioner_identity(cfg, project)[0].split("@")[0])
    for sa in sas:
        known.update(d for d in (sa.get("deployed_by") or []) if isinstance(d, str))
    out = []
    for e, desc in listed:
        name = e[:-len(suffix)] if e.endswith(suffix) else None
        if name is not None and not name.startswith("firebase-adminsdk") and name not in known:
            out.append((name, desc))
    return out


def _project_made_names(cfg, project, listed=None):
    """The accounts the project's own automation made: the project-owned mode, unknown to config,
    marked. One selection for the audit and the prune."""
    if not _project_owned(cfg):
        return []
    listed = _account_list(project) if listed is None else listed
    return [name for name, desc in _unknown_accounts(cfg, project, listed)
            if desc.startswith(PROJECT_OWNED_MARKER)]


def _orphan_findings(cfg, project, live):
    """Live SAs of this project that config does not know. KNOWN = declared, `retire: true`
    (even while still live), named in a `deployed_by` list (a project-made deployer), or the
    anchor SA. EXCLUDED = anything not `<id>@<project>.iam.gserviceaccount.com` (Google-managed
    agents, the default compute and App Engine SAs live under other domains) and
    `firebase-adminsdk-*`. Prints how many live SAs it listed so a silent zero is visible."""
    suffix = f"@{project}.iam.gserviceaccount.com"
    listed = _account_list(project)
    if not listed and live:
        # A project where a declared SA was just proven live (`live`) cannot list zero: that is a
        # read that silently returned nothing (e.g. 'Listed 0 items'), and "0 orphans" from it
        # would be a lie. A new project (no declared SA live yet) legitimately lists none.
        sys.exit(f"sa_audit: the live service-account list for {project} came back EMPTY while "
                 f"{len(live)} declared service account(s) exist — the read is not trustworthy, "
                 f"so the orphan check proves nothing")
    owned = _project_owned(cfg)
    made = _project_made_names(cfg, project, listed)    # this engine does not read their policy
    orphans, marked_orphans = [], set()
    for name, desc in _unknown_accounts(cfg, project, listed):
        if name in made:
            continue
        orphans.append(name)
        if desc.startswith(PROJECT_OWNED_MARKER):
            marked_orphans.add(name)
    if owned:
        if made:
            c("ok", f"project-made ({len(made)}): {', '.join(sorted(made))}; their policies are "
                    f"not examined here")
        else:
            c("skip", "project-made (0)")
    set_roles, declared = _account_set_roles(cfg), None
    if set_roles is not None:
        member = _account_set_member(project) if set_roles else None
        declared = {(member, r) for r in set_roles}
    role_findings = []
    if owned or declared is not None:
        role_findings = _project_made_roles(project, [n + suffix for n in sorted(made)], declared)
    for f in role_findings:
        c("err", f)
    mark = PROJECT_OWNED_MARKER.strip()
    for name in orphans:
        if owned:
            c("err", f"ORPHAN {name}: live but not declared, not retire: true, not marked {mark}")
        elif name in marked_orphans:
            c("err", f"ORPHAN {name}: live but not declared, not retire: true, not in any "
                     f"deployed_by; marked {mark}, but this config does not set "
                     f"project.accounts: {PROJECT_OWNED}")
        else:
            c("err", f"ORPHAN {name}: live but not declared, not retire: true, not in any deployed_by")
    print(f"sa_audit: listed {len(listed)} live service account(s), "
          + (f"{len(made)} project-made, {len(role_findings)} project-role finding(s), "
             if owned else f"{len(role_findings)} project-role finding(s), " if declared is not None else "")
          + f"{len(orphans)} orphan(s)")
    return role_findings + [(f"orphan SA {n} (marked {mark}: set project.accounts: {PROJECT_OWNED} if the project "
             f"makes its own accounts; do not declare it here)" if n in marked_orphans else
             f"orphan SA {n} (declare it, or mark it retire: true)") for n in orphans]


# Every service account of one project, as an allow-policy member (Google's documented form).
_SA_SET = re.compile(r"principalSet://cloudresourcemanager\.googleapis\.com/projects/[^/]+/type/ServiceAccount")


def _project_policy_bindings(project, who):
    """The bindings of the project policy; an unreadable policy exits, it is never "grants nothing"."""
    raw = gout(["projects", "get-iam-policy", project, "--format=json"], project)
    try:
        policy = json.loads(raw) if raw.strip() else None
    except ValueError:
        policy = None
    bindings = policy.get("bindings") if isinstance(policy, dict) else None
    # A project always has a binding: `{}`, `{"bindings": null}` or an error object is a read that
    # returned nothing, not a project that grants nothing.
    if not (isinstance(bindings, list) and bindings and all(
            isinstance(b, dict) and (b.get("members") is None or (
                isinstance(b["members"], list) and all(isinstance(m, str) for m in b["members"])))
            for b in bindings)):
        sys.exit(f"{who}: the project policy of {project} could not be read")
    return bindings


def _project_made_roles(project, emails, declared=None):
    """Findings for every project-level role a project-made account holds, conditional bindings
    included, and a role given to the set of all service accounts of a project (principalSet ...
    /type/ServiceAccount). The register reads no project-level IAM, so this engine does. One read of
    the project policy, and only when there is a project-made account; an unreadable policy is a
    failure, never "holds none". Roles through a group, at folder or organization level or on a
    resource are not read (a stated limit).

    `declared`: None when `project.account_set_roles` is absent; else the (set member, role) pairs
    the config declares, which are no finding when held without a condition."""
    if not emails and declared is None:
        return []
    bindings = _project_policy_bindings(project, "sa_audit")
    held, conditional = set(), set()
    for b in bindings:
        for m in b.get("members") or []:
            if b.get("condition"):
                conditional.add((m.split(":", 1)[1] if m.startswith("serviceAccount:") else m, str(b.get("role"))))
            if m.startswith("serviceAccount:") and m.split(":", 1)[1] in emails:
                held.add((m.split(":", 1)[1], str(b.get("role"))))
            elif _SA_SET.fullmatch(m) and not (
                    declared and (m, str(b.get("role"))) in declared and not b.get("condition")):
                held.add((m, str(b.get("role"))))
    if core.DRY:
        # Only what the prune of THIS run planned to remove (filled by prune_service_accounts).
        left = (held & _PLANNED_REMOVALS) - conditional
        if left:
            c("skip", "dry run: not counted, the prune above removes them when applied: "
                      + "; ".join(f"{who} {role}" for who, role in sorted(left)))
            held -= left
    return [f"project-made SA {e} holds project role {r}, which no config grants: remove it; a "
            f"project-made account may hold no project role" for e, r in sorted(held)]


def _warn_findings(findings, examined, tail):
    orphans = [f for f in findings if f.startswith("orphan SA")]
    made = [f for f in findings if f.startswith("project-made SA")]
    strays = [f for f in findings if "stray role (provisioner cannot remove" in f]
    for f in findings:
        # orphans and strays carry their own label; only a binding finding is "UNDECLARED"
        print(f"::warning::sa_audit "
              f"{'' if f in orphans or f in strays or f in made else 'UNDECLARED '}{f}")
    n = len(findings) - len(orphans) - len(strays) - len(made)
    print(f"sa_audit: examined {examined} service account(s), {n} undeclared binding(s)"
          + (f", {len(made)} project-made role(s)" if made else "")
          + (f", {len(orphans)} orphan SA(s), {len(strays)} stray role(s)" if orphans or strays else "")
          + (f" — {tail}" if findings else ""))


def report_service_accounts(cfg, project):
    """DETECT drift on the IAM policy of every DECLARED service account, on EVERY Provision run
    (dry-run and apply). Reports `::warning::` lines plus a summary; never fails the run, never
    removes anything. The failing variant is `audit_service_accounts` (under --prune)."""
    print("sa_audit:")
    findings, examined = _sa_audit_findings(cfg, project, strict=False)
    _warn_findings(findings, examined, "a human reviews them; `--prune` fails on them")


def audit_service_accounts(cfg, project):
    """The `--prune` variant of `report_service_accounts`: same detect-only audit, but a finding
    (or examining zero SAs when some are declared) fails the run. Never removes anything.

    A project's repo-admin may bind IAM on its own SAs (ADR-010), so the identity that benefits
    from the grant can also widen it. Like `_audit_scope_grants`, this reports and fails; a human
    decides. A binding is a (role, member) pair; see `_sa_audit_findings` for what is expected."""
    print("audit service_accounts:")
    live = _live_declared_sas(cfg, project)
    findings, examined = _sa_audit_findings(cfg, project, live=live)
    _warn_findings(findings, examined, "not removed by design")
    if findings:
        c("err", "not removed by design — a binding is changed by a human, "
                 "not by the identity that benefits from it")
        other = [f for f in findings
                 if f.startswith(("orphan SA", "project-made SA"))
                 or "stray role (provisioner cannot remove" in f]
        bindings = [f for f in findings if f not in other]
        sys.exit("service account audit FAILED" + (", undeclared bindings: " + "; ".join(bindings)
                                                   if bindings else "")
                 + (": " if other and not bindings else "; " if other else "")
                 + "; ".join(other))
    if live and examined == 0:
        sys.exit("service account audit examined 0 service accounts — nothing readable, "
                 "so it proves nothing")


# The predefined roles the service's own deployer holds on its `<d>-env` secret so the sync can
# read, add, disable and destroy versions (owner ruling 24, Q3: destroy allowed, so no custom role).
_SYNC_ROLES = ("roles/secretmanager.secretAccessor", "roles/secretmanager.secretVersionManager",
               "roles/secretmanager.viewer")
_RUN_SECRET_ROLE = "roles/secretmanager.secretAccessor"


def _expected_secret_policies(cfg, project):
    """{secret name: {(role, member), ...}} derived from JGD config ALONE: every `<d>-run` that
    names `deployed_by: [<d>-deployer]` expects `<d>-env` to hold exactly the runtime accessor
    line and the deployer's sync roles. Never reads the repos register (ruling 12)."""
    out = {}
    for sa in cfg.get("service_accounts") or []:
        for deployer in _deployed_by(sa):
            d = sa["name"][:-len("-run")]
            want = {(_RUN_SECRET_ROLE, f"serviceAccount:{sa_email(sa['name'], project)}")}
            want |= {(r, f"serviceAccount:{sa_email(deployer, project)}") for r in _SYNC_ROLES}
            out[f"{d}-env"] = want
    return out


def _secret_audit_findings(cfg, project):
    """([finding, ...], examined) — reads one policy per expected secret; mutates nothing. An
    absent secret is `info` (the service may have none yet) and is not counted as examined."""
    findings, examined = [], 0
    for secret, want in sorted(_expected_secret_policies(cfg, project).items()):
        raw = gout(["secrets", "get-iam-policy", secret, "--project", project,
                    "--format=json"], project)
        if not raw:
            c("skip", f"{secret}: no such secret (or unreadable) - not examined")
            continue
        examined += 1
        have, bad = set(), []
        for b in json.loads(raw).get("bindings") or []:
            role = b.get("role")
            for m in b.get("members") or []:
                have.add((role, m))
                if b.get("condition"):
                    bad.append(f"{m} holds {role} under an IAM condition")
                elif (role, m) not in want:
                    bad.append(f"{m} holds {role}")
        bad += [f"missing: {m} should hold {role}" for role, m in sorted(want - have)]
        for f in bad:
            c("err", f"UNEXPECTED on {secret}: {f}")
        findings += [f"{secret}: {f}" for f in bad]
        if not bad:
            c("ok", f"{secret}: policy is exactly the expected one")
    return findings, examined


def _secret_audit_skipped(cfg):
    """With `project.accounts: project-owned` there is no `deployed_by`, so no expected policy: the
    project's own workflow writes and reports each `<d>-env` policy. Say so (a bare "examined 0"
    would read like a clean result), make no gcloud call, and let the audit pass."""
    if not _project_owned(cfg):
        return False
    c("skip", "skipped, project-owned: the project's own workflow writes and reports each "
              "<d>-env policy")
    print("secret_audit: examined 0 secret(s), skipped, project-owned")
    return True


def _secret_audit_summary(findings, examined, tail, absent=0):
    for f in findings:
        print(f"::warning::secret_audit {f}")
    print(f"secret_audit: examined {examined} secret(s)"
          + (f" ({absent} absent: not adopted yet)" if absent else "")
          + f", {len(findings)} finding(s)"
          + (f" - {tail}" if findings else ""))


def report_secret_policies(cfg, project):
    """DETECT drift on the policy of every `<d>-env` secret, on EVERY Provision run. Reports
    `::warning::` lines and a count; never fails, never changes anything."""
    print("secret_audit:")
    if _secret_audit_skipped(cfg):
        return
    findings, examined = _secret_audit_findings(cfg, project)
    absent = len(_expected_secret_policies(cfg, project)) - examined
    _secret_audit_summary(findings, examined, "a human reviews them; `--prune` fails on them", absent)


def audit_secret_policies(cfg, project):
    """The `--prune` variant of `report_secret_policies`: same detect-only audit, but a finding fails the run (an absent secret is
    info, devops ruling 2026-10-20; gout already fails loudly on an unreadable one). Never removes
    anything: the identity that benefits from a grant must not be the one that removes it."""
    print("audit secret_audit:")
    if _secret_audit_skipped(cfg):
        return
    findings, examined = _secret_audit_findings(cfg, project)
    absent = len(_expected_secret_policies(cfg, project)) - examined
    _secret_audit_summary(findings, examined, "not removed by design", absent)
    if findings:
        sys.exit("secret audit FAILED, unexpected policy lines: " + "; ".join(findings))


def prune_provisioner(cfg, project):
    """Remove any PROJECT role on the provisioner SA that is not in
    bootstrap/provisioner-roles.txt (the shared kept-set). Safe: projectIamAdmin is kept,
    so the SA never removes its own ability to finish the prune.

    Under a fleet anchor the SA's predefined roles live at an org/folder node instead. Those
    are audited, not pruned — see `_audit_scope_grants`. Without that audit this function
    would read a project policy that legitimately contains almost nothing and report a clean
    run while policing nothing at all.
    """
    print("prune provisioner SA:")
    email, scope = provisioner_identity(cfg, project)
    keep = provisioner_kept_roles(project, scope)
    legacy = _legacy_scope_copies(project) if scope else set()
    live = sa_project_roles(project, email)
    if live:
        for role in live:
            if role in keep:
                c("ok", f"keep {role}")
            elif role in legacy:
                # Kept, not pruned: a prune between the engine upgrade and the anchor run must
                # not strip the only working copy of the role.
                c("ok", f"keep {role}")
                print(f"::warning::legacy per-project copy of {role.rsplit('/', 1)[1]}; "
                      "remove it once the role is bound at the scope")
            else:
                _remove_binding(project, email, role, email.split("@")[0])
    elif not scope:
        c("skip", f"{email}: no readable roles (need projectIamAdmin to prune)")
    else:
        c("ok", f"{email}: no project-level roles (expected — this is a fleet provisioner)")
    if scope:
        problems = _audit_scope_grants(email, scope, keep)
        if problems:
            sys.exit(f"provisioner scope audit FAILED at {scope}: " + "; ".join(problems))


def prune_act_as(cfg, project):
    """Remove serviceAccountUser bindings BETWEEN SAs WE OWN that config no longer declares.
    Conservative: only members that are SAs declared in THIS config are ever touched — Google-
    managed service agents, the default compute SA, and human/user grants are never pruned."""
    print("prune act_as:")
    sas = cfg.get("service_accounts", [])
    owned = {sa_email(sa["name"], project) for sa in sas}
    wanted = set()
    # `service_agents` members are Google-managed (never in `owned`), so this pass never touches them.
    for sa in sas:
        for d in _deployed_by(sa):  # a declared pair: ensure_act_as adds it, so never prune it
            wanted.add((sa_email(d, project), sa_email(sa["name"], project)))
        deployer = sa_email(sa["name"], project)
        for t in sa.get("act_as") or []:
            wanted.add((deployer, sa_email(t, project)))
    extra = False
    listed = [None]
    for sa in sas:
        target = sa_email(sa["name"], project)
        if _retired_and_unlisted(sa, project, listed):
            c("skip", f"{sa['name']}: retired and deleted, no act_as members to strip")
            continue
        for member in sa_user_members(project, target):
            if not member.startswith("serviceAccount:"):
                continue
            m_email = member.split(":", 1)[1]
            if m_email not in owned or (m_email, target) in wanted:
                continue                              # unmanaged member, or a wanted binding → keep
            extra = True
            undo(["iam", "service-accounts", "remove-iam-policy-binding", target, "--project", project,
                  "--role=roles/iam.serviceAccountUser", f"--member={member}"],
                 project, f"unbind act_as {m_email.split('@')[0]} → {sa['name']}")
    if not extra:
        c("ok", "no extra act_as bindings")


def prune_wif(cfg, project):
    """Remove roles/iam.workloadIdentityUser members config no longer declares, from a DECLARED SA,
    but only members of THIS project's own WIF pool (the prefix is the ownership proof). Any other
    member (another pool or project, a user, a service account) is "not ours, kept". A
    `retire: true` SA declares no members. The project number is the validated `_project_number`,
    never `_wif_base`'s unvalidated fallback: a wrong prefix would mis-classify ownership."""
    print("prune wif:")
    validate_retired(cfg)
    pool = (cfg.get("wif") or {}).get("pool")
    if not pool:
        c("skip", "no wif.pool configured")
        c("ok", "examined 0 SAs, 0 wif members")
        return
    num = _project_number(project)
    prefix = f"//iam.googleapis.com/projects/{num}/locations/global/workloadIdentityPools/{pool}/"
    declared = _declared_sa_grants({**cfg, "project": {**(cfg.get("project") or {}),
                                                       "gcp_number": num}},
                                   project, prefix)
    wif_user = "roles/iam.workloadIdentityUser"
    extra, n_sas, n_members = False, 0, 0
    listed = [None]
    for sa in cfg.get("service_accounts", []):
        email = sa_email(sa["name"], project)
        if _retired_and_unlisted(sa, project, listed):
            c("skip", f"{sa['name']}: retired and deleted, no wif members to strip")
            continue
        want = set() if _retired(sa) else {m for r, m in declared.get(sa["name"], ()) if r == wif_user}
        n_sas += 1
        # The JSON policy, not the flattened member list: it keeps conditions. The engine writes
        # only UNconditional members, so a conditional binding is reported and kept.
        raw = sa_gout(["iam", "service-accounts", "get-iam-policy", email, "--project", project,
                    "--format=json"], project)
        for b in (json.loads(raw).get("bindings") if raw else None) or []:
            if b.get("role") != wif_user:
                continue
            cond = b.get("condition")
            for member in b.get("members") or []:
                n_members += 1
                if cond:
                    c("skip", f"{sa['name']}: {member}: conditional binding ({cond.get('title')}) "
                              f"not engine-owned, kept")
                    continue
                if member in want:
                    continue
                scheme, _, rest = member.partition(":")
                if scheme not in ("principal", "principalSet") or not rest.startswith(prefix):
                    c("skip", f"{sa['name']}: {member}: not ours, kept")
                    continue
                extra = True
                undo(["iam", "service-accounts", "remove-iam-policy-binding", email, "--project",
                      project, f"--role={wif_user}", f"--member={member}"],
                     project, f"unbind wif {member} → {sa['name']}")
    c("ok", f"examined {n_sas} SAs, {n_members} wif members")
    if not extra:
        c("ok", "no extra wif bindings")


PRUNERS = {
    "baseline": prune_baseline,
    "service_accounts": prune_service_accounts,
    "act_as": prune_act_as,
    "wif": prune_wif,
    "resource_roles": prune_resource_roles,
    "principals": prune_principals,
    "foreign_members": prune_foreign_members,
    "provisioner": prune_provisioner,
    "sa_audit": audit_service_accounts,
    "secret_audit": audit_secret_policies,
}

# Read-only and registered LAST (run order): reports on EVERY run, dry-run included, and never
# fails or fixes. Under --prune the registry above runs instead and its variant FAILS on findings.
HANDLERS["sa_audit"] = report_service_accounts
HANDLERS["secret_audit"] = report_secret_policies


# ── job_audit: the access lists of Cloud Run jobs (read-only, run only when NAMED) ──
_STARTER_ROLES = ("roles/run.jobsExecutor", "roles/run.jobsExecutorWithOverrides")


def _job_list(project):
    """[(region, name)] of every Cloud Run job, sorted. An unreadable list exits, never "none"."""
    raw = gout_strict(["run", "jobs", "list", "--project", project, "--format=json(metadata.name,metadata.labels)"])
    try:
        jobs = [(j["metadata"]["labels"]["cloud.googleapis.com/location"], j["metadata"]["name"])
                for j in _json_list(json.loads(raw))]
        if not all(isinstance(v, str) for job in jobs for v in job):
            raise ValueError("not a string")
    except (ValueError, KeyError, TypeError):
        sys.exit(f"job_audit: the Job list of {project} is not a readable JSON list")
    return sorted(jobs)


def _json_list(value):
    if not isinstance(value, list):
        raise ValueError("not a list")
    return value


def _job_lines(region, name, project):
    """[(role, member, conditional)] of one job. Read as JSON: the csv form of resource_policy cannot
    show a condition and reads a vanished job as an empty list."""
    raw = gout_strict(["run", "jobs", "get-iam-policy", name, "--region", region, "--project", project,
                       "--format=json"])
    try:
        policy = json.loads(raw)
        if not isinstance(policy, dict):
            raise ValueError("not an object")
        return sorted({(str(b["role"]), str(m), bool(b.get("condition")))
                       for b in _json_list(policy.get("bindings", []))
                       for m in _json_list(b["members"])})
    except (ValueError, KeyError, TypeError, AttributeError):
        sys.exit(f"job_audit: the access list of Cloud Run job {region}/{name} is not readable")


def audit_run_jobs(cfg, project):
    """Every access line on every Cloud Run job must be declared under `resource_roles.run_jobs`, or
    (in the project-owned mode) be the job's own marked starter account. Mutates nothing."""
    print("audit job_audit:")
    enabled = gout(["services", "list", "--enabled", "--format=value(config.name)"], project).split()
    if not enabled:
        sys.exit(f"job_audit: the enabled-API list of {project} came back empty: the read is not "
                 f"trustworthy, so the audit proves nothing")
    if "run.googleapis.com" not in enabled:
        c("skip", f"the Cloud Run Admin API (run.googleapis.com) is off in {project}: a project "
                  f"without it can hold no Job")
        print(f"job_audit: examined 0 Job(s) in {project}: the Cloud Run Admin API is off")
        return
    declared = {(name, role, f"serviceAccount:{sa_email(sa_name, project)}")
                for sa_name, kind, name, _ref, roles in _declared_resource_roles(cfg, project)
                if kind == "run_jobs" for role in roles}
    jobs, accounts, findings = _job_list(project), None, []
    for region, name in jobs:
        lines, bad = _job_lines(region, name, project), 0
        starter = sa_email(f"{name}-invoker", project)
        for role, member, conditional in lines:
            if not conditional and (f"{region}/{name}", role, member) in declared:
                continue
            if (not conditional and _project_owned(cfg) and role in _STARTER_ROLES
                    and member == f"serviceAccount:{starter}"):
                accounts = dict(_account_list(project)) if accounts is None else accounts
                if accounts.get(starter, "").startswith(PROJECT_OWNED_MARKER):
                    continue
            finding = (f"UNDECLARED on Cloud Run job {region}/{name}: {member} holds {role}"
                       + (" under an IAM condition" if conditional else ""))
            c("err", finding)
            print(f"::warning::job_audit {finding}")
            findings.append(finding)
            bad += 1
        if not bad:
            c("ok", f"Cloud Run job {region}/{name}: {len(lines)} line(s), all declared")
    print(f"job_audit: examined {len(jobs)} Job(s) in {project}, {len(findings)} finding(s)")
    if findings:
        sys.exit("job audit FAILED, undeclared lines: " + "; ".join(findings))


# Run only when `--only` names them, with or without --prune (provision.run). Read-only.
NAMED_ONLY = {"job_audit": audit_run_jobs}


# ── retire (the ONLY deleting mode) ──────────────────────────────────────────
# `--retire` runs this registry and nothing else: no add handler, no pruner. Deleting an identity
# is not reversible past 30 days, so it is its own mode with its own gate, and no add or prune
# path ever emits `service-accounts delete` (tests/test_retire.py scans every argv).
def retire_check(cfg, project):
    """(plan, blocked) for one target: READS ONLY, mutates nothing. plan = [(name, email)] that are
    marked, live and role-less; blocked = reasons a marked SA may not be deleted. The CLI runs
    this for EVERY target first and deletes only if no target is blocked (all-or-nothing)."""
    print("retire service_accounts:")
    validate_retired(cfg)
    marked = [sa for sa in cfg.get("service_accounts") or [] if _retired(sa)]
    if not marked:
        c("ok", "no service accounts marked retire: true")
        return [], []
    anchor = provisioner_identity(cfg, project)[0]
    plan, blocked = [], []
    listed = [None]
    for sa in marked:
        name, email = sa["name"], sa_email(sa["name"], project)
        if name == PROVISIONER_SA or email == anchor:
            sys.exit(f"retire refused: {email} is the provisioner identity")
        if _retired_and_unlisted(sa, project, listed) or not sa_gout(["iam", "service-accounts", "describe", email, "--format=value(email)"], project):
            c("ok", f"{name}: deleted, drop the entry")
            continue
        roles = sa_project_roles(project, email)
        if roles:
            c("err", f"{name}: still holds {', '.join(roles)} — run --prune first")
            blocked.append(f"{name}@{project} holds {', '.join(roles)}")
        else:
            plan.append((name, email))
    return plan, blocked


def retire_delete(plan, project):
    """Delete a checked plan — the only place a service account is deleted."""
    for name, email in plan:
        undo(["iam", "service-accounts", "delete", email, "--quiet"], project, f"delete sa {email}")


def retire_service_accounts(cfg, project):
    """Delete every SA marked `retire: true` that is LIVE and holds ZERO project roles — and
    delete NOTHING if any marked SA fails that check (all-or-nothing, so a half-retired set is
    never left behind). Dry-run counts the deletions and withholds them (core.undo). Single-
    target form; the CLI uses retire_check/retire_delete to extend the guarantee across targets."""
    plan, blocked = retire_check(cfg, project)
    if blocked:
        sys.exit("retire refused, nothing deleted: " + "; ".join(blocked))
    retire_delete(plan, project)


RETIRERS = {"service_accounts": retire_service_accounts}
# The two halves of a retirer, for the CLI's all-or-nothing-across-targets pass.
RETIRE_CHECKS = {"service_accounts": retire_check}
RETIRE_DELETES = {"service_accounts": retire_delete}


# ── provider contract (used by the multi-target CLI loop, ADR-003 §5) ─────────
# Every provider exposes: context(target) → the ctx its handlers take; preflight(ctx)
# → cheap reachability check; label(key, target, ctx) → the plan header string.
def context(target):
    """A gcp target's handler context is just the GCP project id string."""
    _TARGETS[target["project"]["gcp_id"]] = target
    return target["project"]["gcp_id"]


def validate(target):
    """Config-shape check the CLI runs BEFORE preflight, so every mode (even `--only wif`)
    refuses a malformed `retire: true` entry, and a bad `project.accounts`."""
    _validate_handover(target)     # first: a retired entry with handover gets the hand-over text
    validate_retired(target)
    _validate_account_set_roles(target)
    project = target.get("project") or {}
    if "accounts" not in project:
        return
    if project["accounts"] != PROJECT_OWNED:
        sys.exit(f"project.accounts must be {PROJECT_OWNED!r}, or leave the key out, "
                 f"got {project['accounts']!r}")
    for sa in target.get("service_accounts") or []:
        if "deployed_by" in sa:
            sys.exit(f"project.accounts is {PROJECT_OWNED}: service account {sa.get('name')!r} "
                     f"carries deployed_by. The project writes who may act as its accounts; "
                     f"drop the key.")
    for sa in target.get("service_accounts") or []:
        desc = sa.get("description")
        if desc is not None and not isinstance(desc, str):
            sys.exit(f"project.accounts is {PROJECT_OWNED}: service account {sa.get('name')!r}: "
                     f"its description must be a string, got {desc!r}")
        if (desc or "").lstrip().startswith(PROJECT_OWNED_MARKER.strip()):
            sys.exit(f"project.accounts is {PROJECT_OWNED}: service account {sa.get('name')!r}: "
                     f"its description may not start with '{PROJECT_OWNED_MARKER.strip()}', "
                     f"which marks accounts the project makes")
    _validate_one_writer(target)


def _validate_one_writer(cfg):
    """In the mode, `act_as`, `resource_roles.service_accounts` and `principals` may only name an
    account this config declares (not `retire: true`): they write the policy of the target, and the
    project writes the policy of the accounts it makes (one writer per policy)."""
    declared = {sa.get("name") for sa in cfg.get("service_accounts") or [] if not _retired(sa)}
    tail = ("One writer per policy: the project writes the policy of the accounts it makes; "
            "drop the line, or declare the account here.")

    def mapping(section, value):
        if value is not None and not isinstance(value, dict):
            sys.exit(f"project.accounts is {PROJECT_OWNED}: {section} must be a mapping, got {value!r}")
        return value or {}

    def check(section, targets):
        for t in targets:
            if t not in declared:
                sys.exit(f"project.accounts is {PROJECT_OWNED}: {section} names service account "
                         f"{t!r}, which this config does not declare. {tail}")
    for sa in cfg.get("service_accounts") or []:
        who = f"service account {sa.get('name')!r}"
        check(f"{who} act_as", sa.get("act_as") or [])
        rr = mapping(f"{who} resource_roles", sa.get("resource_roles"))
        check(f"{who} resource_roles.service_accounts",
              mapping(f"{who} resource_roles.service_accounts", rr.get("service_accounts")))
        mapping(f"{who} resource_roles.secrets", rr.get("secrets"))
    for p in cfg.get("principals") or []:
        p = p or {}
        who = f"principals ({p.get('member')})"
        rr = mapping(f"{who} resource_roles", p.get("resource_roles"))
        check(f"{who} resource_roles.service_accounts",
              mapping(f"{who} resource_roles.service_accounts", rr.get("service_accounts")))
    for sa in cfg.get("service_accounts") or []:
        for secret in (sa.get("resource_roles") or {}).get("secrets") or {}:
            if str(secret).endswith("-env"):
                sys.exit(f"project.accounts is {PROJECT_OWNED}: service account {sa.get('name')!r} "
                         f"resource_roles.secrets names secret {secret!r}. The project writes the "
                         f"policy of each <d>-env secret (one writer per policy); drop the line.")


_TARGETS = {}   # project id -> its target, recorded by context() for preflight() (which gets the id only)


def _account_list(project):
    """[(email, description)] of the project's service accounts; exits on an answer that is not a
    JSON list of objects with an `email`. `''` (gout's answer to "Listed 0 items") is an empty list."""
    raw = gout(["iam", "service-accounts", "list", "--format=json(email,description)"], project)
    try:
        items = json.loads(raw) if raw.strip() else []
    except ValueError:
        items = None
    if not isinstance(items, list) or not all(
            isinstance(i, dict) and isinstance(i.get("email"), str) for i in items):
        sys.exit(f"sa_audit: the live service-account list for {project} is not JSON")
    return [(i["email"], i.get("description") or "") for i in items]


def _refuse_remade_tombstones(cfg, project):
    """In the mode, a `retire: true` entry whose account is live AND marked means the project has
    made the name again: prune would remove its login link and act-as line, and --retire would
    delete it. Stop before any write of this target. No read when the config has no retired entry."""
    retired = [sa["name"] for sa in cfg.get("service_accounts") or [] if _retired(sa)]
    if not retired:
        return
    listed = _account_list(project)
    if listed:
        marked = {e for e, d in listed if d.startswith(PROJECT_OWNED_MARKER)}
    else:
        # An empty list is no evidence (see _retired_and_unlisted): read each retired account itself.
        marked = set()
        for name in retired:
            live = sa_gout(["iam", "service-accounts", "describe", sa_email(name, project),
                         "--format=value(description)"], project)   # the description ALONE: a blank
            # display name would put a leading tab first, and core.read strips it (a column shift)
            if live.startswith(PROJECT_OWNED_MARKER):
                marked.add(sa_email(name, project))
    for name in retired:
        if sa_email(name, project) in marked:
            sys.exit(f"project.accounts is {PROJECT_OWNED}: service account {name!r} is retire: "
                     f"true, but a live account of that name is marked "
                     f"{PROJECT_OWNED_MARKER.strip()}: the project has made this name again. "
                     f"Delete the retired entry from the config.")


def preflight(project):
    """Reachable + authorized? A NOT_FOUND/permission read returns '' (→ False);
    a transient/auth error still fails loud inside gout. In the project-owned mode it also stops
    on a leftover tombstone (the target is the one context() recorded for this project)."""
    ok = bool(gout(["projects", "describe", project, "--format=value(projectNumber)"], project))
    target = _TARGETS.get(project)
    if ok and target and _project_owned(target):
        _refuse_remade_tombstones(target, project)
    if ok and target:
        # before any handler writes, so that a run does not stop half way
        _check_hand_over_accounts(target, project)
        # only then: _kms_used_by validates the whole baseline block, which other modes never did
        if _carries_used_by(target):
            _check_used_by_names(target, project, _kms_used_by(target))
    return ok


def label(key, target, project):
    return f"project: {key} ({project})"
