"""`handover`: the engine writes the project-owned mark once, on an account that already exists.
Run: python3 tests/test_handover.py"""
import _no_cloud_cli  # noqa: F401  (no test starts a real cloud CLI; tests/_no_cloud_cli.py)
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _retire_fakes import (P, PROJECT, call, config_root, core, email, install,  # noqa: E402
                           model_gout, runner)

import provision  # noqa: E402
import hashlib  # noqa: E402

FIXTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "handover-cases.json")
with open(FIXTURE, "rb") as fh:
    RAW = fh.read()
CASES = {c["id"]: c for c in json.loads(RAW)["cases"]}
MARK = "[project-owned] "
RUN, DEP = "payments-api-run", "payments-api-deployer"
PLAIN = [c for c in CASES.values() if c["handover"] == "project-owned" and "refused_bytes" not in c]


def _setup(live, dry=True):
    """live: {name: (displayName, description)}."""
    reads = []
    inner = model_gout(live=list(live))

    def gout(args, project=None):
        reads.append(list(args))
        if args[:3] == ["iam", "service-accounts", "describe"]:
            name = args[3].split("@")[0]
            if name not in live:
                return ""
            dn, desc = live[name]
            if any(a.startswith("--format=json") for a in args):
                return json.dumps({k: v for k, v in (("displayName", dn), ("description", desc)) if v})
            return f"{dn}\t{desc}".strip()
        if args[:2] == ["iam", "service-accounts"] and args[2] == "list":
            return json.dumps([{"email": email(n), "description": d} for n, (_, d) in live.items()])
        return inner(args, project)

    return install(gout, dry), reads


def _cfg(*entries, mode=False):
    project = {"gcp_id": PROJECT, "github_org": "o"}
    if mode:
        project["accounts"] = "project-owned"
    return {"project": project, "service_accounts": list(entries)}


def _entry(case, **over):
    e = {"name": case["name"], "description": case["description"], "handover": case["handover"]}
    if case["display_name"] is not None:
        e["display_name"] = case["display_name"]
    return {**e, **over}


def _ensure(cfg):
    def go():
        P.validate(cfg)
        P.ensure_service_accounts(cfg, PROJECT)
    return call(go)


def _updates(rec, name):
    return [a for a in rec.calls if a[:3] == ["iam", "service-accounts", "update"] and a[3] == email(name)]


def _flag(argv, flag):
    got = [a[len(flag) + 1:] for a in argv if a.startswith(flag + "=")]
    return got[0] if got else None


def test_fixture_checksum():
    assert hashlib.sha256(RAW).hexdigest() == "b15ec2bc3590eac8e936e3a66fa68111af7373bd5310a9390c9402c4373442a4"


def test_fixture_cases_project_owned():
    assert len(PLAIN) == 6, [c["id"] for c in PLAIN]
    for case in PLAIN:
        name = case["name"]
        rec, _ = _setup({name: ("x", P._described(case["description"]))}, dry=False)
        out, exc, _ = _ensure(_cfg(_entry(case)))
        assert exc is None, (case["id"], exc, out)
        ups = _updates(rec, name)
        assert len(ups) == 1 and len(rec.calls) == 1, (case["id"], rec.calls)
        assert _flag(ups[0], "--description") == case["live_description"], (case["id"], ups)
        assert _flag(ups[0], "--display-name") == case["live_display_name"], (case["id"], ups)
    print(f"examined {len(PLAIN)} fixture case(s)")


def test_fixture_case_in_sync_writes_nothing():
    for case in PLAIN:
        rec, _ = _setup({case["name"]: (case["live_display_name"] or "anything", case["live_description"])},
                        dry=False)
        out, exc, _ = _ensure(_cfg(_entry(case)))
        assert exc is None and "would" not in out and rec.calls == [], (case["id"], out, rec.calls)
        assert f"sa {email(case['name'])} (handed over)" in out, out


def test_fixture_refused_case():
    case = CASES["241-bytes-refused"]
    rec, reads = _setup({case["name"]: ("x", "y")})
    out, exc, _ = _ensure(_cfg(_entry(case)))
    assert exc is not None and "is 241 bytes, the limit is 240" in str(exc.code), (exc, out)
    assert reads == [] and rec.calls == []


def _withdrawn_entry():
    case = CASES["withdrawn-deployer"]
    return {"name": RUN, "description": "Runtime", "handover": case["handover"], "deployed_by": [DEP],
            "handover_deployer": {"description": case["description"]}}


def test_fixture_withdrawn_deployer():
    case = CASES["withdrawn-deployer"]
    rec, _ = _setup({RUN: ("x", MARK + "Runtime"), DEP: ("x", MARK + case["description"])}, dry=False)
    out, exc, _ = _ensure(_cfg(_withdrawn_entry()))
    assert exc is None, (exc, out)
    assert _flag(_updates(rec, DEP)[0], "--description") == case["live_description"], rec.calls
    assert _flag(_updates(rec, DEP)[0], "--display-name") is None
    assert _flag(_updates(rec, RUN)[0], "--description") == P._described("Runtime"), rec.calls
    assert f"withdraw hand-over of {email(DEP)}" in out, out


def test_no_suffix_and_no_clip_at_exactly_240():
    case = CASES["exactly-240-bytes"]
    rec, _ = _setup({case["name"]: ("x", "old")}, dry=False)
    _ensure(_cfg(_entry(case)))
    value = _flag(rec.calls[0], "--description")
    assert len(value.encode("utf-8")) == 256 and P.PROVENANCE not in value, value


def test_handover_never_creates():
    want = (f"handover: service account {RUN} does not exist in p: a hand-over marks an existing account, "
            f"it never creates one")
    for dry in (True, False):
        for value in ("project-owned", "withdrawn"):
            rec, _ = _setup({}, dry=dry)
            out, exc, _ = _ensure(_cfg({"name": RUN, "description": "d", "handover": value}))
            assert exc is not None and exc.code == want, (exc, out)
            assert rec.calls == [] and core.MUTATIONS == 0


def test_grants_are_still_ensured():
    config_root()
    binds = []
    for extra in ({}, {"handover": "project-owned", "handover_deployer": {"description": "Deploys"}}):
        rec, _ = _setup({RUN: ("x", "old"), DEP: ("x", "old")}, dry=False)
        entry = {"name": RUN, "description": "Runtime", "roles": ["logging.logWriter"], "deployed_by": [DEP]}
        out, exc, _ = _ensure(_cfg({**entry, **extra}))
        assert exc is None, (exc, out)
        binds.append([a for a in rec.calls if "add-iam-policy-binding" in a])
    assert binds[0] and binds[0] == binds[1], binds
    assert _flag(_updates(rec, DEP)[0], "--description") == MARK + "Deploys", rec.calls


def test_blank_live_display_name_is_read_correctly():
    rec, _ = _setup({RUN: ("", MARK + "d")}, dry=False)
    out, exc, _ = _ensure(_cfg({"name": RUN, "description": "d", "handover": "project-owned"}))
    assert exc is None and rec.calls == [], (out, rec.calls)


def _refused(entry, text, mode=False, extra=()):
    rec, reads = _setup({RUN: ("x", "y")})
    out, exc, _ = call(P.validate, _cfg(entry, *extra, mode=mode))
    assert exc is not None and exc.code == text, (text, exc, out)
    assert reads == [] and rec.calls == []


def test_each_refusal():
    who = f"service account {RUN!r}: "
    ok = {"name": RUN, "description": "d", "handover": "project-owned"}
    dep = {**ok, "deployed_by": [DEP]}
    _refused({**ok, "handover": "yes"}, who + "handover must be 'project-owned' or 'withdrawn', got 'yes'")
    _refused({**ok, "retire": True}, who + "handover is not valid on a retire: true entry")
    for key in ("wif_repos", "wif_subjects"):
        _refused({**ok, key: ["o/r"]}, who + "handover is not valid on an account with a GitHub sign-in "
                                            "(wif_repos / wif_subjects)")
    _refused(ok, f"project.accounts is project-owned: service account {RUN!r} carries handover. Apply the "
                 f"hand-over first, then remove the entry and set the mode.", mode=True)
    for desc in (None, 7, "", "\n\n"):
        _refused({**ok, "description": desc}, who + "handover needs a description (the register's text, "
                                                    "byte for byte)")
    _refused({**ok, "description": MARK + "d"}, who + "a handover description may not start with "
                                                      "'[project-owned]': the engine adds the marker")
    _refused({**ok, "description": "é" * 121}, who + "handover description is 242 bytes, the limit is 240 "
             "(Google allows 256 and the marker takes 16); the engine never cuts a hand-over text")
    for desc in (" d", "d ", "a\tb", "a\nb"):
        _refused({**ok, "description": desc}, who + "a handover description may not begin or end with "
                                                    "white space or hold a control character")
    _refused({"name": RUN, "display_name": "n"}, who + "display_name is read only on an entry with handover")
    for dn in ("", 3, "n" * 101):
        _refused({**ok, "display_name": dn}, who + "display_name must be a non-empty string of at most 100 bytes")
    hd = {"description": "d"}
    for entry in ({**ok, "handover_deployer": hd}, {"name": RUN, "deployed_by": [DEP], "handover_deployer": hd}):
        _refused(entry, who + "handover_deployer needs handover and deployed_by on the same entry")
    _refused(dep, who + "handover with deployed_by needs handover_deployer: {description, display_name}")
    _refused({**dep, "handover_deployer": {**hd, "roles": [], "a": 1}},
             who + "handover_deployer may hold only description and display_name, got ['a', 'description', 'roles']")
    _refused({**dep, "handover_deployer": hd}, who + f"handover_deployer names {DEP!r}, which is also declared "
             f"in service_accounts; give that entry its own handover", extra=({"name": DEP},))
    _refused({**dep, "handover_deployer": {}}, who + "handover needs a handover_deployer.description "
             "(the register's text, byte for byte)")
    _refused({**dep, "handover_deployer": {"description": "d", "display_name": ""}},
             who + "handover_deployer.display_name must be a non-empty string of at most 100 bytes")


def test_more_than_one_deployer_is_refused_before_any_write():
    other = "payments-api-releaser"
    want = (f"service account {RUN!r}: handover needs exactly one deployed_by account, got: {DEP}, {other}")
    for value in ("project-owned", "withdrawn"):
        for dry in (True, False):
            rec, reads = _setup({RUN: ("x", "y"), DEP: ("x", "y"), other: ("x", "y")}, dry=dry)
            out, exc, _ = _ensure(_cfg({"name": RUN, "description": "d", "handover": value,
                                        "deployed_by": [DEP, other],
                                        "handover_deployer": {"description": "Deploys"}}))
            assert exc is not None and exc.code == want, (value, dry, exc, out)
            assert reads == [] and rec.calls == [] and core.MUTATIONS == 0, (reads, rec.calls)


def test_audit_does_not_call_a_declared_marked_account_an_orphan():
    _setup({RUN: ("x", MARK + "d")})
    config_root()
    out, exc, _ = call(P.report_service_accounts,
                       _cfg({"name": RUN, "description": "d", "handover": "project-owned"}), PROJECT)
    assert exc is None and "ORPHAN" not in out, (exc, out)


def test_marked_account_without_the_key_is_refused():
    want = (f"service account {RUN!r} is marked [project-owned] but its entry has no handover: set handover "
            f"to project-owned or withdrawn")
    for dn in ("Name", ""):
        for dry in (True, False):
            rec, _ = _setup({RUN: (dn, MARK + "d")}, dry=dry)
            out, exc, _ = _ensure(_cfg({"name": RUN, "description": "d"}))
            assert exc is not None and exc.code == want, (dn, dry, exc, out)
            assert rec.calls == [] and "would" not in out, out


def test_after_withdrawn_the_keys_can_be_dropped():
    case = CASES["withdrawn-deployer"]
    _setup({RUN: ("Runtime", P._described("Runtime")), DEP: ("x", case["live_description"])})
    out, exc, _ = _ensure(_cfg({"name": RUN, "description": "Runtime", "deployed_by": [DEP]}))
    assert exc is None and "would" not in out, (exc, out)


def test_deployed_by_must_be_the_derived_deployer_before_any_write():
    entry = {"name": "api-run", "description": "d", "handover": "project-owned",
             "deployed_by": ["shared-admin"], "handover_deployer": {"description": "Deploys"}}
    for only in (None, "service_accounts"):
        for apply in (False, True):
            config_root(cfg={"service_accounts": [entry]})
            rec, reads = _setup({"api-run": ("x", "y"), "shared-admin": ("x", "y")}, dry=not apply)
            out, exc, _ = call(provision.run, "k", apply=apply, only=only)
            assert exc is not None and "deployed_by is valid only on" in str(exc.code), (only, exc, out)
            assert reads == [] and rec.calls == [], (reads, rec.calls)


def test_a_missing_hand_over_account_stops_the_run_before_any_write():
    first = {"name": RUN, "description": "d", "handover": "project-owned", "deployed_by": [DEP],
             "handover_deployer": {"description": "Deploys"}}
    second = {"name": "ledger-api-run", "description": "d", "handover": "project-owned"}
    for entries, live, missing in (([first, second], [RUN, DEP], "ledger-api-run"), ([first], [RUN], DEP)):
        config_root(cfg={"service_accounts": entries})
        rec, _ = _setup({n: ("x", "y") for n in live}, dry=False)
        out, exc, _ = call(provision.run, "k", apply=True)
        assert exc is not None and f"service account {missing} does not exist" in str(exc.code), (exc, out)
        assert rec.calls == [], rec.calls


def test_display_name_drift_alone_is_written():
    rec, _ = _setup({RUN: ("Old name", MARK + "d")}, dry=False)
    out, exc, _ = _ensure(_cfg({"name": RUN, "description": "d", "display_name": "New name",
                                "handover": "project-owned"}))
    assert exc is None and _flag(_updates(rec, RUN)[0], "--display-name") == "New name", (out, rec.calls)


def test_unreadable_metadata_fails():
    for raw in ("[]", "not json"):
        rec, _ = _setup({RUN: ("x", "y")}, dry=False)
        inner = P.gout
        P.gout = lambda args, project=None, raw=raw: (
            raw if "--format=json(displayName,description)" in args else inner(args, project))
        out, exc, _ = _ensure(_cfg({"name": RUN, "description": "d", "handover": "project-owned"}))
        assert exc is not None and exc.code == f"handover: the live metadata of {RUN} is not readable", (exc, out)
        assert rec.calls == []


def test_in_the_mode_a_marked_declared_account_is_not_refused():
    _setup({RUN: ("x", MARK + "d")})
    out, exc, _ = _ensure(_cfg({"name": RUN, "description": "d"}, mode=True))
    assert exc is None, (exc, out)


if __name__ == "__main__":
    runner(globals())
