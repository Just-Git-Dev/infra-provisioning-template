"""A config that uses none of the newer keys plans and applies exactly what v1.19.1 did: the same
mutating argv lists and the same `~ ` / `+ ` / `- ` lines, in add and --prune mode, dry run and apply.
The expectation was recorded ONCE from the untouched tree (`--record`); do not re-record it to make a
change pass. Run: python3 tests/test_no_new_keys_no_change.py"""
import _no_cloud_cli  # noqa: F401  (no test starts a real cloud CLI; tests/_no_cloud_cli.py)
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _retire_fakes import (P, call, config_root, install, model_gout, runner)  # noqa: E402

import provision  # noqa: E402

RECORDED = os.environ.get("CALLS_FIXTURE") or os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                           "fixtures", "calls-v1.19.1.json")
KEY = "europe-west1/ring/key"
APIS = ["cloudresourcemanager.googleapis.com", "iam.googleapis.com", "cloudkms.googleapis.com",
        "run.googleapis.com"]

CONFIGS = {
    "plain": {"service_accounts": [{"name": "payments-api-run", "description": "Runtime account",
                                    "roles": ["logging.logWriter"]}]},
    "baseline": {
        "provisioner": {"service_account": "prov@host.iam.gserviceaccount.com",
                        "scope": "organizations/123456789012"},
        "baseline": {"apis": list(P._BASELINE_REQUIRED_APIS) + [P._CLOUDKMS_API],
                     "kms": [{"id": KEY}]},
        "service_accounts": [{"name": "payments-api-run", "description": "Runtime account",
                              "roles": ["logging.logWriter"], "deployed_by": ["payments-api-deployer"],
                              "resource_roles": {"kms_keys": {KEY: ["cloudkms.cryptoKeyDecrypter"]}}}]},
    "mode": {"project": {"accounts": "project-owned"}},
}
MARKED = ("payments-api-run", "payments-api-deployer")


def _gout(name):
    marked = {n: "[project-owned] Account of " + n for n in MARKED} if name == "mode" else {}
    live = list(marked) or (["payments-api-deployer"] if name == "baseline" else [])
    inner = model_gout(live=live, descriptions=marked)

    def gout(args, project=None):
        if args[:3] == ["services", "list", "--enabled"]:
            return "\n".join(APIS + list(P._BASELINE_REQUIRED_APIS))
        if args[:2] == ["kms", "keyrings"] or args[:2] == ["kms", "keys"]:
            return "projects/p/locations/europe-west1/keyRings/ring" if args[2] == "describe" else ""
        if args[0] == "secrets":
            return ""
        if args[0] == "organizations":
            scope = "organizations/123456789012"
            return "\n".join(sorted(P.provisioner_kept_roles("p", scope)))
        return inner(args, project)

    return gout


def _run_all():
    got = {}
    for name, cfg in CONFIGS.items():
        cfg = dict(cfg)
        cfg["project"] = {"gcp_id": "p", "github_org": "o", **cfg.get("project", {})}
        for prune in (False, True):
            for apply in (False, True):
                config_root(allow=["roles/logging.logWriter"], cfg=cfg)
                rec = install(_gout(name), dry=not apply)
                P._PROJECT_NUMBERS.clear()
                # a custom-role lookup is a read through gcloud, not a mutation: preset it
                P._ROLE_STATE.clear()
                P._ROLE_STATE["organizations/123456789012/roles/deployerReader"] = True
                out, exc, _ = call(provision.run, "k", apply=apply, prune=prune)
                label = f"{name}{' prune' if prune else ''}{' apply' if apply else ' dry-run'}"
                got[label] = {
                    "exit": None if exc is None else str(exc.code),
                    "calls": rec.calls,
                    "lines": [ln for ln in out.splitlines() if ln.startswith(("  ~ ", "  + ", "  - "))],
                }
    return got


def test_calls_and_lines_equal_the_recorded_v1_19_1():
    with open(RECORDED) as fh:
        want = json.load(fh)
    got = json.loads(json.dumps(_run_all()))
    assert sorted(got) == sorted(want) and len(got) == 12, sorted(got)
    for label in sorted(want):
        for k in ("exit", "calls", "lines"):
            assert got[label][k] == want[label][k], f"{label} {k}: {got[label][k]!r} != {want[label][k]!r}"
    print(f"examined {len(got)} runs, {sum(len(v['calls']) for v in got.values())} mutating call(s)")


def test_the_mode_config_makes_no_mutating_call():
    got = _run_all()
    mode = [v for k, v in got.items() if k.startswith("mode")]
    assert len(mode) == 4 and all(v["calls"] == [] and v["exit"] is None for v in mode), mode


if __name__ == "__main__":
    if "--record" in sys.argv:
        with open(RECORDED, "w") as fh:
            json.dump(_run_all(), fh, indent=1, sort_keys=True)
            fh.write("\n")
        sys.exit(0)
    runner(globals())
