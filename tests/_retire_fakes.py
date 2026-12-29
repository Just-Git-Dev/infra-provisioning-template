"""Shared stubs for the SA-retirement tests (test_retire / test_sa_orphans / test_stray_roles).

Every cloud seam is replaced: `P.gout` (reads) is driven from a small model of a project, and
`P.gcloud` (mutations) records its argv. Nothing here can reach gcloud.
"""
import io
import json
import os
import subprocess
import sys
import tempfile
from contextlib import redirect_stderr, redirect_stdout

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "engine"))
import core  # noqa: E402
from providers import gcp as P  # noqa: E402

ORIG_GOUT, ORIG_GCLOUD = P.gout, P.gcloud
PROJECT = "p"


def email(name, project=PROJECT):
    return f"{name}@{project}.iam.gserviceaccount.com"


def model_gout(live=(), roles=None, extra_listed=(), list_returns=None, projects=None,
               descriptions=None):
    """gout stub. `live`/`roles` model project PROJECT; `projects={"q": (live, roles)}` adds more.

    live: SA names that exist. roles: {sa name: [project roles it holds]}.
    extra_listed: raw emails that `service-accounts list` also returns (Google-managed etc.).
    descriptions: {sa name: live description}; a name not in it has none.
    list_returns: if not None, `service-accounts list` returns exactly this string.
    `service-accounts list` answers in the format the call asks for: JSON for `json(...)`, one
    email per line for `value(email)` (the 2026-12-09 RCA: a stub must not answer the wrong one)."""
    model = {PROJECT: (list(live), roles or {})}
    model.update({k: (list(v[0]), v[1]) for k, v in (projects or {}).items()})

    def gout(args, project=None):
        j = " ".join(args)
        is_list = args[:2] == ["iam", "service-accounts"] and args[2] == "list"
        if args[:2] in (["projects", "get-iam-policy"], ["projects", "describe"]):
            pid = args[2]
        elif is_list:
            pid = project
        else:
            pid = args[3].split("@")[1].split(".")[0]
        live_p, roles_p = model[pid]
        by_email = {email(n, pid): n for n in live_p}
        if is_list:
            if list_returns is not None:
                return list_returns
            if "--format=value(email)" in args:
                return "\n".join([email(n, pid) for n in live_p] + list(extra_listed))
            if not any(a.startswith("--format=json") for a in args):
                raise AssertionError(f"stub does not model service-accounts list {args!r}")
            return json.dumps([{"email": email(n, pid), "description": (descriptions or {}).get(n, "")}
                               for n in live_p] + [{"email": e, "description": ""}
                                                   for e in extra_listed])
        if args[:2] == ["iam", "service-accounts"] and args[2] == "describe":
            if args[3] not in by_email:
                return ""
            n = by_email[args[3]]
            desc = (descriptions or {})[n] if n in (descriptions or {}) else P._described("")
            return desc if "--format=value(description)" in args else "x\t" + desc
        if args[:2] == ["iam", "service-accounts"] and args[2] == "get-iam-policy":
            return json.dumps({"bindings": []}) if args[3] in by_email else ""
        if args[:2] == ["projects", "get-iam-policy"] and "--format=json" in args:
            # a real project always has a binding (an owner), so an empty `bindings` is not modelled
            return json.dumps({"bindings": [{"role": "roles/owner", "members": ["user:owner@example.com"]}]
                               + [{"role": r, "members": [f"serviceAccount:{em}"]}
                                  for em, n in by_email.items() for r in roles_p.get(n, [])]})
        if args[:2] == ["projects", "get-iam-policy"]:
            for em, n in by_email.items():
                if f"bindings.members=serviceAccount:{em}" in j:
                    return "\n".join(roles_p.get(n, []))
            return ""
        if args[:2] == ["projects", "describe"]:
            return "123"
        return ""

    return gout


# What GCP answers on `describe` / `get-iam-policy` of a SOFT-DELETED service account (deleted, still
# in its 30-day undelete window) — for every caller, the project Owner included. It is NOT one of
# gcp._ABSENT_MARKERS, so the real gout exits on it (engine DECISIONS 2026-12-08).
SOFT_DELETED_ERR = ("ERROR: (gcloud.iam.service-accounts.get-iam-policy) PERMISSION_DENIED: Permission "
                    "'iam.serviceAccounts.getIamPolicy' denied on resource (or it may not exist).")


def denied_reads_of(*names, project=PROJECT):
    """fail_on for install_via_gcloud: `describe` / `get-iam-policy` naming one of these SAs."""
    emails = {email(n, project) for n in names}
    return lambda args: (args[:2] == ["iam", "service-accounts"]
                         and args[2] in ("describe", "get-iam-policy") and args[3] in emails)


def install_via_gcloud(model, fail_on, stderr="ERROR: PERMISSION_DENIED"):
    """Use the REAL gout (fail-loud read) over a stubbed gcloud: `model(args, project)` answers
    reads, and any argv for which `fail_on(args)` is true fails with `stderr` (PERMISSION_DENIED).
    Proves a failed read ends the run instead of reading as an empty (clean) result."""
    core.DRY = True
    core.MUTATIONS = 0
    core.STRAY = []

    def gcloud(args, project=None, check=True):
        if fail_on(args):
            raise subprocess.CalledProcessError(1, ["gcloud"] + args, stderr=stderr)
        return subprocess.CompletedProcess(args, 0, stdout=model(args, project), stderr="")

    P.gout = ORIG_GOUT
    P.gcloud = gcloud


def install_with_stderr(model, warn_on, stderr):
    """install_via_gcloud with nothing failing, but every argv for which `warn_on(args)` is true
    succeeds AND carries `stderr`: gcloud's partial-list warnings arrive with exit 0."""
    install_via_gcloud(model, lambda args: False)
    inner = P.gcloud

    def gcloud(args, project=None, check=True):
        r = inner(args, project, check)
        if warn_on(args):
            r.stderr = stderr
        return r

    P.gcloud = gcloud


class Recorder:
    """P.gcloud stub: records argv, never runs anything."""

    def __init__(self):
        self.calls = []

    def __call__(self, args, project=None, check=True):
        self.calls.append(list(args))
        return subprocess.CompletedProcess(args, 0, stdout="", stderr="")


def install(gout, dry=True):
    core.DRY = dry
    core.MUTATIONS = 0
    if hasattr(core, "STRAY"):
        core.STRAY = []
    P.gout = gout
    rec = Recorder()
    P.gcloud = rec
    return rec


def call(fn, *a, **k):
    """(stdout+stderr, SystemExit-or-None, return value). Never lets SystemExit escape."""
    buf, err = io.StringIO(), io.StringIO()
    exc, ret = None, None
    with redirect_stdout(buf), redirect_stderr(err):
        try:
            ret = fn(*a, **k)
        except SystemExit as e:
            exc = e
    return buf.getvalue() + err.getvalue(), exc, ret


def config_root(allow=("roles/run.developer",), cfg=None, key="k"):
    """A temp CONFIG ROOT (not the engine checkout) with its own grantable-roles.txt and,
    optionally, projects/<key>/config.yaml. Also exported as $PROVISION_CONFIG_ROOT."""
    import yaml
    scratch = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".scratch")
    os.makedirs(scratch, exist_ok=True)     # never the system tmp dir
    root = tempfile.mkdtemp(prefix="cfgroot-", dir=scratch)
    os.makedirs(os.path.join(root, "bootstrap"))
    with open(os.path.join(root, "bootstrap", "grantable-roles.txt"), "w") as fh:
        fh.write("# test allow-list\n" + "\n".join(allow) + "\n")
    if cfg is not None:
        os.makedirs(os.path.join(root, "projects", key))
        with open(os.path.join(root, "projects", key, "config.yaml"), "w") as fh:
            yaml.safe_dump({"project": {"gcp_id": PROJECT, "github_org": "o"}, **cfg}, fh)
    os.environ["PROVISION_CONFIG_ROOT"] = root
    return root


def deletes(rec):
    """Every recorded gcloud argv that deletes a service account."""
    return [a for a in rec.calls if a[:2] == ["iam", "service-accounts"] and "delete" in a]


def runner(globs):
    fns = [v for k, v in sorted(globs.items()) if k.startswith("test_")]
    failed = 0
    for fn in fns:
        try:
            fn()
            print(f"PASS {fn.__name__}")
        except BaseException as e:
            failed += 1
            print(f"FAIL {fn.__name__}: {type(e).__name__}: {e}")
    print(f"\n{len(fns)-failed}/{len(fns)} passed")
    sys.exit(1 if failed else 0)
