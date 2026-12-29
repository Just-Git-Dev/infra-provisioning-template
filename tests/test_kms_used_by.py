"""`used_by` on a baseline KMS key: each named account may encrypt and decrypt with that key. Adds only.
Run: python3 tests/test_kms_used_by.py"""
import _no_cloud_cli  # noqa: F401  (no test starts a real cloud CLI; tests/_no_cloud_cli.py)
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _retire_fakes import (P, PROJECT, call, config_root, core, email, install,  # noqa: E402
                           model_gout, runner)

import provision  # noqa: E402

KEY = "europe-west1/ring/key"
ROLE = "roles/cloudkms.cryptoKeyEncrypterDecrypter"
USER, OTHER = "payments-api-run", "ledger-api-run"
REFUSED = (f"baseline: kms {KEY} used_by names {USER!r}, which is neither declared in service_accounts "
           f"nor a live account marked [project-owned]")


def _cfg(entry, sas=()):
    apis = list(P._BASELINE_REQUIRED_APIS) + [P._CLOUDKMS_API]
    return {"project": {"gcp_id": PROJECT, "github_org": "o"}, "baseline": {"apis": apis, "kms": [entry]},
            "service_accounts": list(sas)}


def _used(*names):
    return {"id": KEY, "used_by": list(names)}


def _setup(accounts=(), holders=(), key_live=True, dry=True):
    """accounts: [(name, description)]; holders: names holding ROLE on the key."""
    reads = []
    inner = model_gout()

    def gout(args, project=None):
        reads.append(list(args))
        if args[:2] == ["kms", "keys"] and args[2] == "describe":
            return "projects/p/locations/europe-west1/keyRings/ring/cryptoKeys/key" if key_live else ""
        if args[:2] == ["kms", "keys"] and args[2] == "get-iam-policy":
            return "\n".join(f"{ROLE},serviceAccount:{email(n)}" for n in holders)
        if args[:3] == ["iam", "service-accounts", "list"]:
            return json.dumps([{"email": email(n), "description": d} for n, d in accounts])
        return inner(args, project)

    return install(gout, dry), reads


def _ensure(cfg):
    return call(P.ensure_resource_roles, cfg, PROJECT)


def _binds(rec):
    return [a for a in rec.calls if "add-iam-policy-binding" in a]


def _lists(reads):
    return [a for a in reads if a[:3] == ["iam", "service-accounts", "list"]]


def test_marker_constant_exists():
    assert P.KMS_USED_BY == "used_by"


def test_binds_for_a_live_marked_undeclared_account():
    marked = [(USER, "[project-owned] x")]
    _setup(accounts=marked)
    out, exc, _ = _ensure(_cfg(_used(USER)))
    assert exc is None and out.count("~ would") == 1 and core.MUTATIONS == 1, (exc, out)
    rec, _ = _setup(accounts=marked, dry=False)
    out, exc, _ = _ensure(_cfg(_used(USER)))
    assert exc is None and len(_binds(rec)) == 1, (exc, out, rec.calls)
    assert f"--role={ROLE}" in _binds(rec)[0] and f"--member=serviceAccount:{email(USER)}" in _binds(rec)[0]


def test_binds_for_a_declared_account():
    rec, reads = _setup(dry=False)
    out, exc, _ = _ensure(_cfg(_used(USER), sas=[{"name": USER}]))
    assert exc is None and len(_binds(rec)) == 1 and _lists(reads) == [], (exc, out, reads)


def test_held_is_ok():
    rec, _ = _setup(holders=[USER], dry=False)
    out, exc, _ = _ensure(_cfg(_used(USER), sas=[{"name": USER}]))
    assert exc is None and rec.calls == [] and "would" not in out and "(baseline used_by)" in out, out
    assert "::warning::" not in out, out


def test_refuses_an_unknown_or_unmarked_name():
    for accounts in ([], [(USER, "made by hand")]):
        rec, _ = _setup(accounts=accounts, dry=False)
        out, exc, _ = _ensure(_cfg(_used(USER)))
        assert exc is not None and exc.code == REFUSED and rec.calls == [], (exc, out)
    rec, _ = _setup(dry=False)
    out, exc, _ = _ensure(_cfg(_used(USER), sas=[{"name": USER, "retire": True}]))
    assert exc is not None and exc.code == REFUSED, (exc, out)


def test_refuses_bad_shapes():
    for bad in ([], "x", [USER, USER], [1], [""], None):
        out, exc, _ = call(P._baseline, _cfg({"id": KEY, "used_by": bad}))
        want = f"baseline: kms {KEY!r} used_by must be a non-empty list of unique service account names, got {bad!r}"
        assert exc is not None and exc.code == want, (bad, exc)
    entry = {"id": KEY, "used_by": [USER], "purpose": "x"}
    out, exc, _ = call(P._baseline, _cfg(entry))
    assert exc is not None and exc.code == (f"baseline: kms entry {entry!r} must have `id` and may have "
                                            f"`rotation` and `used_by`, nothing else"), exc


def test_key_created_by_this_run_is_would_in_dry_run():
    rec, _ = _setup(key_live=False)
    out, exc, _ = _ensure(_cfg(_used(USER), sas=[{"name": USER}]))
    assert exc is None and out.count("~ would") == 1 and rec.calls == [], (exc, out)
    _setup(key_live=False, dry=False)
    out, exc, _ = _ensure(_cfg(_used(USER), sas=[{"name": USER}]))
    assert exc is not None and "does not exist" in str(exc.code), (exc, out)


def test_prune_resource_roles_spares_a_used_by_line():
    sas = [{"name": USER}, {"name": OTHER,
                            "resource_roles": {"kms_keys": {KEY: ["cloudkms.cryptoKeyDecrypter"]}}}]
    rec, _ = _setup(holders=[USER], dry=False)
    out, exc, _ = call(P.prune_resource_roles, _cfg(_used(USER), sas), PROJECT)
    assert exc is None and rec.calls == [], (exc, out, rec.calls)


def test_a_name_taken_out_is_warned_never_removed():
    sas = [{"name": USER}]
    for fn in (P.ensure_resource_roles, P.prune_resource_roles):
        rec, _ = _setup(holders=[USER, OTHER], dry=False)
        out, exc, _ = call(fn, _cfg(_used(USER), sas), PROJECT)
        assert exc is None and rec.calls == [], (exc, out, rec.calls)
        if fn is P.ensure_resource_roles:
            assert (f"::warning::resource_roles: KMS key {KEY}: serviceAccount:{email(OTHER)} holds {ROLE} "
                    f"but no used_by or kms_keys line names it (the engine never removes it; a person does)") in out, out
            assert out.count("::warning::") == 1, out


def test_without_used_by_nothing_changes():
    rec, reads = _setup(holders=[OTHER], dry=False)
    for fn in (P.ensure_resource_roles, P.prune_resource_roles):
        out, exc, _ = call(fn, _cfg({"id": KEY}), PROJECT)
        assert exc is None and "no resource_roles declared" in out, out
    assert reads == [] and rec.calls == []


def test_a_key_that_lost_its_last_name_is_still_checked():
    cfg = _cfg({"id": KEY}, sas=[{"name": USER}])
    cfg["baseline"]["kms"].append({"id": KEY + "2", "used_by": [USER]})
    rec, _ = _setup(holders=[USER, OTHER], dry=False)
    out, exc, _ = _ensure(cfg)
    assert exc is None and rec.calls == [], (exc, out, rec.calls)
    assert f"::warning::resource_roles: KMS key {KEY}: serviceAccount:{email(OTHER)} holds" in out, out


def test_the_warning_says_who_removes_the_line():
    sas = [{"name": USER}, {"name": OTHER},
           {"name": "keeper", "resource_roles": {"kms_keys": {KEY: ["cloudkms.cryptoKeyDecrypter"]}}}]
    _setup(holders=[USER, OTHER])
    out, exc, _ = _ensure(_cfg(_used(USER), sas))
    assert exc is None, (exc, out)
    assert ("(`--prune resource_roles` removes it: the account is declared here and the key is named "
            "under resource_roles.kms_keys)") in out, out
    rec, _ = _setup(holders=[USER, OTHER], dry=False)
    call(P.prune_resource_roles, _cfg(_used(USER), sas), PROJECT)
    assert [a for a in rec.calls if f"--member=serviceAccount:{email(OTHER)}" in a], rec.calls


def test_an_unknown_name_stops_the_run_before_any_write():
    cfg = _cfg(_used(USER))
    config_root(cfg={k: v for k, v in cfg.items() if k != "project"})
    rec, _ = _setup(key_live=False, dry=False)
    out, exc, _ = call(provision.run, "k", apply=True)
    assert exc is not None and exc.code == REFUSED, (exc, out)
    assert rec.calls == [], rec.calls


def test_no_early_read_without_used_by():
    _rec, reads = _setup()
    P._TARGETS[PROJECT] = _cfg({"id": KEY})
    try:
        assert P.preflight(PROJECT)
    finally:
        P._TARGETS.clear()
    assert [a[:2] for a in reads] == [["projects", "describe"]], reads


def test_a_mark_in_the_middle_of_a_description_is_no_mark():
    rec, _ = _setup(accounts=[(USER, "was [project-owned] once")], dry=False)
    out, exc, _ = _ensure(_cfg(_used(USER)))
    assert exc is not None and exc.code == REFUSED and rec.calls == [], (exc, out)


def test_a_holder_that_kms_keys_declares_is_not_warned():
    sas = [{"name": USER}, {"name": OTHER, "resource_roles": {"kms_keys": {KEY: [ROLE]}}}]
    _setup(holders=[USER, OTHER])
    out, exc, _ = _ensure(_cfg(_used(USER), sas))
    assert exc is None and "::warning::" not in out, (exc, out)


def test_a_holder_of_another_project_is_not_warned():
    foreign = "serviceAccount:x@other.iam.gserviceaccount.com"
    rec, _ = _setup()
    inner = P.gout
    P.gout = lambda args, project=None: (f"{ROLE},{foreign}" if args[:3] == ["kms", "keys", "get-iam-policy"]
                                         else inner(args, project))
    out, exc, _ = _ensure(_cfg(_used(USER), [{"name": USER}]))
    assert exc is None and "::warning::" not in out, (exc, out)


def test_a_malformed_baseline_without_used_by_adds_no_exit_to_preflight():
    for entry in ({"id": KEY, "purpose": "x"}, "not-a-key"):
        _setup()
        config_root(cfg={k: v for k, v in _cfg(entry).items() if k != "project"})
        out, exc, _ = call(provision.run, "k", only="sa_audit")
        assert exc is None, (entry, exc, out)


if __name__ == "__main__":
    runner(globals())
