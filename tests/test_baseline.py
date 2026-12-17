"""R13 `deployerReader` grant for `deployed_by` deployers, and the ADR-016 `baseline:` subsystem.

Same seam as test_repo_links.py: a recording gcloud stub plus scripted reads. Dry-run tests set
core.DRY = True so `~ would` lines are what is asserted; the 'never removes' tests run in apply
mode against every call that would really reach gcloud.
"""
import _no_cloud_cli  # noqa: F401  (no test starts a real cloud CLI; tests/_no_cloud_cli.py)
import datetime
import os
import re
import sys

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "engine"))
import core  # noqa: E402
from providers import gcp as P  # noqa: E402
from test_repo_links import _run_mode  # noqa: E402

ORG = "organizations/111111111111"
READER = f"{ORG}/roles/deployerReader"
DEPLOYER = "api-deployer@p.iam.gserviceaccount.com"
KEY = "global/ring-a/key-a"
REQUIRED = ["cloudresourcemanager.googleapis.com", "sts.googleapis.com"]


def _dcfg(sas=None, scope=ORG):
    cfg = {"project": {"github_org": "Example-Org"},
           "service_accounts": sas if sas is not None else
           [{"name": "api-run", "deployed_by": ["api-deployer"]}]}
    if scope:
        cfg["provisioner"] = {"service_account": "fleet@host.iam.gserviceaccount.com", "scope": scope}
    return cfg


def _dreads(held=(), role_exists=True):
    """Deployers exist; `held` = emails that already hold deployerReader on the project."""
    P._ROLE_STATE.clear()
    P._ROLE_STATE[READER] = role_exists      # the per-run role lookup cache (a gcloud read)
    def reads(args):
        if args[:3] == ["iam", "service-accounts", "describe"]:
            return args[3]
        if args[:2] == ["projects", "get-iam-policy"]:
            return READER if any(f"serviceAccount:{e}" in " ".join(args) for e in held) else ""
        if "get-iam-policy" in args:        # act_as binding already present
            return "roles/iam.serviceAccountUser"
        return ""
    return reads


def _reader_adds(rec):
    return [c for c in rec.calls if "add-iam-policy-binding" in c and f"--role={READER}" in c]


# ── R13: deployerReader ──────────────────────────────────────────────────────
def test_deployer_reader_missing_is_would_bind_in_dry_run():
    rec, out, msg = _run_mode(P.ensure_act_as, _dcfg(), _dreads(), True)
    assert msg is None, (msg, out)
    assert f"bind {READER}" in out and "would" in out and "api-deployer" in out, out
    assert rec.calls == [], rec.calls           # dry-run withholds the mutation


def test_deployer_reader_binds_org_role_on_the_project_in_apply():
    rec, out, msg = _run_mode(P.ensure_act_as, _dcfg(), _dreads(), False)
    assert msg is None, (msg, out)
    adds = _reader_adds(rec)
    assert len(adds) == 1, rec.calls
    assert f"--member=serviceAccount:{DEPLOYER}" in adds[0] and "--condition=None" in adds[0]
    assert adds[0][:3] == ["projects", "add-iam-policy-binding", "p"], adds[0]


def test_deployer_reader_present_is_idempotent_nothing_would():
    rec, out, msg = _run_mode(P.ensure_act_as, _dcfg(), _dreads(held=[DEPLOYER]), True)
    assert msg is None, (msg, out)
    assert "would" not in out, out
    assert _reader_adds(rec) == []


def test_one_deployer_named_in_several_lines_is_granted_once():
    sas = [{"name": "api-run", "deployed_by": ["api-deployer"]},
           {"name": "api-run", "deployed_by": ["api-deployer"]}]
    rec, out, msg = _run_mode(P.ensure_act_as, _dcfg(sas), _dreads(), False)
    assert msg is None, (msg, out)
    assert len(_reader_adds(rec)) == 1, rec.calls


def test_deployer_reader_needs_an_org_scope_and_fails_loud_without():
    for scope in (None, "folders/9"):
        rec, out, msg = _run_mode(P.ensure_act_as, _dcfg(scope=scope), _dreads(), True)
        assert msg and "organizations/" in msg and "deployerReader" in msg, (scope, msg)


def test_deployer_reader_role_must_exist():
    rec, out, msg = _run_mode(P.ensure_act_as, _dcfg(), _dreads(role_exists=False), True)
    assert msg and "does not exist" in msg and READER in msg, msg


def test_no_deployed_by_means_no_deployer_reader_and_no_scope_needed():
    rec, out, msg = _run_mode(P.ensure_act_as, _dcfg([{"name": "x-run"}], scope=None), _dreads(), True)
    assert msg is None and rec.calls == []


# ── ADR-016: baseline ────────────────────────────────────────────────────────
def _bcfg(apis=None, kms=None, **extra):
    b = {"apis": REQUIRED + ["cloudkms.googleapis.com"] if apis is None else apis}
    if kms is not None:
        b["kms"] = kms
    b.update(extra)
    return {"project": {"github_org": "Example-Org"}, "baseline": b, "service_accounts": []}


def _breads(enabled=(), rings=(), keys=(), live_rings=None, live_keys=None, key_rot=None):
    """enabled: API names live; rings: 'loc/ring' live; keys: 'loc/ring/key' live."""
    def reads(args):
        if args[:3] == ["services", "list", "--enabled"]:
            return "\n".join(enabled)
        if args[:3] == ["kms", "keys", "describe"] and "--location" not in args:
            return ""       # resource_roles' full-name describe: the key is absent
        if args[:3] == ["kms", "keyrings", "describe"]:
            return f"x/{args[3]}" if f"{args[args.index('--location') + 1]}/{args[3]}" in rings else ""
        if args[:3] == ["kms", "keys", "describe"]:
            loc, ring = args[args.index("--location") + 1], args[args.index("--keyring") + 1]
            kid = f"{loc}/{ring}/{args[3]}"
            return f"{args[3]}\t{(key_rot or {}).get(kid, '')}" if kid in keys else ""
        if args[:3] == ["kms", "keyrings", "list"]:
            return "\n".join(live_rings or [])
        if args[:3] == ["kms", "keys", "list"]:
            return "\n".join(live_keys or [])
        return ""
    return reads


_KMS = "cloudkms.googleapis.com"
ALL_APIS = REQUIRED + ["cloudkms.googleapis.com"]


def test_baseline_is_registered_first_and_pruner_is_report_only():
    assert list(P.HANDLERS)[0] == "baseline", list(P.HANDLERS)
    assert "baseline" in P.PRUNERS


def test_baseline_empty_project_would_enable_every_api_and_create_ring_and_key():
    rec, out, msg = _run_mode(P.ensure_baseline, _bcfg(kms=[KEY]), _breads(), True)
    assert msg is None, (msg, out)
    for api in ALL_APIS:
        assert f"would enable api {api}" in out, out
    assert "would create kms key ring ring-a" in out and "would create kms key key-a" in out, out
    assert rec.calls == []
    # cloudkms is off live, so nothing may be listed against it (read as 'would create').
    assert not any(c[:2] == ["kms", "keyrings"] for c in rec.calls)


def test_baseline_zero_drift_prints_no_would():
    rec, out, msg = _run_mode(P.ensure_baseline, _bcfg(kms=[KEY]),
                              _breads(enabled=ALL_APIS + ["iam.googleapis.com"],
                                      rings=["global/ring-a"], keys=[KEY]), True)
    assert msg is None, (msg, out)
    assert "would" not in out and "examined 3 API(s), 1 key(s)" in out, out


def test_baseline_apply_creates_symmetric_encryption_key_and_enables_apis():
    rec, out, msg = _run_mode(P.ensure_baseline, _bcfg(kms=[KEY]),
                              _breads(enabled=["sts.googleapis.com", _KMS], rings=["global/ring-a"]), False)
    assert msg is None, (msg, out)
    assert ["services", "enable", "cloudresourcemanager.googleapis.com"] in rec.calls, rec.calls
    keys = [c for c in rec.calls if c[:3] == ["kms", "keys", "create"]]
    assert len(keys) == 1 and "--purpose=encryption" in keys[0] and "key-a" in keys[0], rec.calls
    assert not [c for c in rec.calls if c[:3] == ["kms", "keyrings", "create"]]


def test_baseline_never_removes_anything_and_reports_undeclared_live_keys():
    reads = _breads(enabled=ALL_APIS + ["extra.googleapis.com"], rings=["global/ring-a"],
                    keys=[KEY], live_rings=["projects/p/locations/global/keyRings/ring-a",
                                            "projects/p/locations/global/keyRings/ring-old"],
                    live_keys=["projects/p/locations/global/keyRings/ring-a/cryptoKeys/key-old"])
    for handler in (P.ensure_baseline, P.PRUNERS["baseline"]):
        for dry in (True, False):
            rec, out, msg = _run_mode(handler, _bcfg(kms=[KEY]), reads, dry)
            assert msg is None, (msg, out)
            bad = [c for c in rec.calls if any(w in " ".join(c) for w in
                   ("disable", "delete", "destroy", "remove", "update"))]
            assert bad == [], bad
            assert "key-old" in out and "ring-old" in out and "never removed" in out, out


def test_baseline_absent_block_is_a_skip():
    rec, out, msg = _run_mode(P.ensure_baseline, {"project": {}}, _breads(), True)
    assert msg is None and rec.calls == [] and "no baseline" in out, out


def test_baseline_refuses_bad_config():
    cases = [
        (_bcfg(foo=1), "foo"),                                         # unknown key
        (_bcfg(apis=["sts.googleapis.com"]), "cloudresourcemanager"),  # required API missing
        (_bcfg(apis=REQUIRED, kms=[KEY]), "cloudkms.googleapis.com"),  # kms needs cloudkms
        (_bcfg(kms=["global/ring-only"]), "<location>/<keyring>/<key>"),
        ({"project": {}, "baseline": {"kms": []}}, "apis"),            # apis required
        ({"project": {}, "baseline": ["x"]}, "mapping"),
    ]
    for cfg, needle in cases:
        rec, out, msg = _run_mode(P.ensure_baseline, cfg, _breads(), True)
        assert msg and needle in msg, (needle, msg)
        assert rec.calls == []


def test_baseline_without_kms_does_not_need_cloudkms_and_touches_no_kms():
    rec, out, msg = _run_mode(P.ensure_baseline, _bcfg(apis=REQUIRED), _breads(enabled=REQUIRED), True)
    assert msg is None and "would" not in out, (msg, out)


def test_kms_grant_on_a_key_the_run_creates_is_would_in_dry_run_not_a_failure():
    cfg = _bcfg(kms=[KEY])
    cfg["service_accounts"] = [{"name": "api-run",
                                "resource_roles": {"kms_keys": {KEY: ["cloudkms.cryptoKeyEncrypterDecrypter"]}}}]
    rec, out, msg = _run_mode(P.ensure_resource_roles, cfg, _breads(), True)
    assert msg is None, (msg, out)
    assert "bind roles/cloudkms.cryptoKeyEncrypterDecrypter on KMS key" in out and "would" in out, out


def test_kms_grant_on_an_undeclared_missing_key_still_fails_loud():
    cfg = _bcfg(kms=["global/ring-a/other"])
    cfg["service_accounts"] = [{"name": "api-run",
                                "resource_roles": {"kms_keys": {KEY: ["cloudkms.admin"]}}}]
    rec, out, msg = _run_mode(P.ensure_resource_roles, cfg, _breads(), True)
    assert msg and "does not exist" in msg, msg

# ── rotation (owner ruling 2026-12-05: set at create, drift is a warning) ────
ROT = {"id": KEY, "rotation": "90d"}


def _creates(rec):
    return [c for c in rec.calls if c[:3] == ["kms", "keys", "create"]]


def test_create_with_rotation_passes_period_and_next_rotation_time():
    rec, out, msg = _run_mode(P.ensure_baseline, _bcfg(kms=[ROT]),
                              _breads(enabled=ALL_APIS, rings=["global/ring-a"]), False)
    assert msg is None, (msg, out)
    (call,) = _creates(rec)
    assert "--rotation-period=90d" in call and "--purpose=encryption" in call, call
    nxt = [a for a in call if a.startswith("--next-rotation-time=")]
    assert len(nxt) == 1 and re.fullmatch(r"--next-rotation-time=\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", nxt[0]), call
    got = datetime.datetime.strptime(nxt[0].split("=", 1)[1], "%Y-%m-%dT%H:%M:%SZ")
    delta = got - datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    assert datetime.timedelta(days=89, hours=23) < delta < datetime.timedelta(days=90, hours=1), delta


def test_create_without_rotation_has_no_rotation_args_for_bare_and_mapping_forms():
    for entry in (KEY, {"id": KEY}):
        rec, out, msg = _run_mode(P.ensure_baseline, _bcfg(kms=[entry]),
                                  _breads(enabled=ALL_APIS, rings=["global/ring-a"]), False)
        (call,) = _creates(rec)
        assert not [a for a in call if "rotation" in a], call


def test_bad_rotation_values_are_refused_at_validation():
    for bad in ("0d", "-1d", "90", "1.5d", "d", "90D", "90h", 90, None, True, ""):
        rec, out, msg = _run_mode(P.ensure_baseline, _bcfg(kms=[{"id": KEY, "rotation": bad}]),
                                  _breads(), True)
        assert msg and "rotation" in msg, (bad, msg)
        assert rec.calls == []
    for bad in ({"rotation": "90d"}, {"id": KEY, "rotate": "90d"}, {"id": "global/x", "rotation": "9d"}):
        rec, out, msg = _run_mode(P.ensure_baseline, _bcfg(kms=[bad]), _breads(), True)
        assert msg, bad


def test_matching_existing_key_gives_zero_output_and_no_calls():
    rec, out, msg = _run_mode(P.ensure_baseline, _bcfg(kms=[ROT]),
                              _breads(enabled=ALL_APIS, rings=["global/ring-a"], keys=[KEY],
                                      key_rot={KEY: "7776000s"}), True)
    assert msg is None and "would" not in out and "::warning::" not in out and "rotation" not in out, out
    assert rec.calls == []


def test_rotation_drift_warns_with_both_values_and_is_never_a_would_or_mutation():
    cases = [({KEY: "2592000s"}, ROT), ({}, ROT), ({KEY: "7776000s"}, KEY)]
    for live, entry in cases:
        for dry in (True, False):
            rec, out, msg = _run_mode(P.ensure_baseline, _bcfg(kms=[entry]),
                                      _breads(enabled=ALL_APIS, rings=["global/ring-a"], keys=[KEY],
                                              key_rot=live), dry)
            assert msg is None, (msg, out)
            warn = [l for l in out.splitlines() if l.startswith("::warning::") and "rotation" in l]
            assert len(warn) == 1 and KEY in warn[0], out
            assert "would" not in out, out
            assert rec.calls == [], rec.calls
    rec, out, msg = _run_mode(P.ensure_baseline, _bcfg(kms=[ROT]),
                              _breads(enabled=ALL_APIS, rings=["global/ring-a"], keys=[KEY],
                                      key_rot={KEY: "2592000s"}), True)
    assert "90d" in out and "2592000s" in out, out
    rec, out, msg = _run_mode(P.ensure_baseline, _bcfg(kms=[ROT]),
                              _breads(enabled=ALL_APIS, rings=["global/ring-a"], keys=[KEY]), True)
    assert "90d" in out and "none" in out, out


def test_no_update_permission_for_rotation():
    anchor = open(os.path.join(os.path.dirname(__file__), "..", "bootstrap", "fleet-anchor.sh")).read()
    perms = [l for l in anchor.split("jgdProjectBaseline)", 1)[1].splitlines()
             if l.strip().startswith("perms=")][0]
    assert "cryptoKeys.update" not in perms and len(perms.split(",")) == 12


def test_provisioner_roles_lists_the_baseline_role_and_anchor_defines_it():
    root = os.path.join(os.path.dirname(__file__), "..", "bootstrap")
    assert "{scope}/roles/jgdProjectBaseline" in open(os.path.join(root, "provisioner-roles.txt")).read()
    for script in ("fleet-anchor.sh", "anchor.sh"):
        anchor = open(os.path.join(root, script)).read()
        assert "jgdProjectBaseline)" in anchor, script
        perms = [l for l in anchor.split("jgdProjectBaseline)", 1)[1].splitlines()
                 if l.strip().startswith("perms=")][0]
        assert len(perms.split(",")) == 12, perms         # the ADR-016 point 5 table, exactly
        for perm in ("serviceusage.services.enable", "cloudkms.keyRings.create", "cloudkms.cryptoKeys.create"):
            assert perm in perms, (script, perm)
        for banned in ("disable", "delete", "destroy", "update", "setIamPolicy", "crypt"):
            assert banned not in perms.replace("cloudkms.cryptoKeys", ""), (script, banned)


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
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
