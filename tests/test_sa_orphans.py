"""sa_audit orphan check: a live SA that config neither declares, retires, nor names in a
`deployed_by` list. Run: python3 tests/test_sa_orphans.py   (or: python3 -m pytest tests/ -q)"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _retire_fakes import (P, PROJECT, call, config_root, install, install_via_gcloud,  # noqa: E402
                           model_gout, runner)

CFG = {"service_accounts": [{"name": "keeper"}, {"name": "api-run", "deployed_by": ["api-deployer"]},
                            {"name": "old-bot", "retire": True}]}
# Everything that must NOT be reported, as `service-accounts list` would return it.
EXCLUDED = ["123-compute@developer.gserviceaccount.com",
            "service-123@gcp-sa-pubsub.iam.gserviceaccount.com",
            f"{PROJECT}@appspot.gserviceaccount.com",
            f"firebase-adminsdk-abc12@{PROJECT}.iam.gserviceaccount.com",
            f"{P.PROVISIONER_SA}@{PROJECT}.iam.gserviceaccount.com",
            "service-123@containerregistry.iam.gserviceaccount.com"]


def _live(*extra):
    config_root()
    return install(model_gout(live=["keeper", "api-run", "api-deployer", "old-bot", *extra],
                              extra_listed=EXCLUDED))


def test_orphan_reported_for_undeclared_live_sa():
    _live("ghost")
    out, exc, ret = call(P._sa_audit_findings, CFG, PROJECT)
    assert exc is None, exc
    findings, _ = ret
    assert any("ghost" in f and "orphan" in f.lower() for f in findings), (findings, out)
    assert "ORPHAN ghost" in out, out


def test_google_managed_and_default_sas_not_orphans():
    # known = declared, retire:true (even while live), and named in deployed_by; excluded =
    # Google-managed agents, default compute / App Engine SAs, firebase-adminsdk, the anchor SA.
    _live("ghost")
    _, exc, ret = call(P._sa_audit_findings, CFG, PROJECT)
    orphans = [f for f in ret[0] if "orphan" in f.lower()]
    assert exc is None and len(orphans) == 1 and "ghost" in orphans[0], orphans


def test_retired_absent_sa_is_ok_not_skip():
    config_root()
    install(model_gout(live=["keeper", "api-run", "api-deployer"], extra_listed=EXCLUDED))
    out, exc, ret = call(P._sa_audit_findings, CFG, PROJECT)
    assert exc is None and ret[0] == [], (exc, ret)
    assert "old-bot" in out and "deleted, drop the entry" in out, out
    assert "no readable policy" not in out, out


def test_orphan_fails_prune_variant_and_warns_in_report_variant():
    _live("ghost")
    out, exc, _ = call(P.report_service_accounts, CFG, PROJECT)
    assert exc is None, exc
    assert "::warning::" in out and "ghost" in out, out
    _live("ghost")
    out, exc, _ = call(P.audit_service_accounts, CFG, PROJECT)
    assert exc is not None and "ghost" in str(exc.code), (exc, out)


def test_orphan_summary_states_examined_count():
    _live("ghost")
    out, _, _ = call(P.report_service_accounts, CFG, PROJECT)
    # 4 declared/retired/deployer SAs + ghost are live in the project; the excluded ones are listed too
    assert f"listed {5 + len(EXCLUDED)} live service account(s), 1 orphan(s)" in out, out


def _list_args(a):
    return a[:3] == ["iam", "service-accounts", "list"]


def test_sa_list_read_failure_ends_run_nonzero_not_zero_orphans():
    config_root()
    model = model_gout(live=["keeper", "api-run", "api-deployer", "old-bot"])
    for fn in (P.report_service_accounts, P.audit_service_accounts):
        install_via_gcloud(lambda a, p, m=model: m(a, p), _list_args)
        out, exc, _ = call(fn, CFG, PROJECT)
        assert exc is not None and "PERMISSION_DENIED" in str(exc.code), (fn.__name__, exc, out)
        assert "0 orphan(s)" not in out, out


def test_empty_live_list_with_declared_sas_is_an_error_not_zero_orphans():
    config_root()
    install(model_gout(live=["keeper", "api-run", "api-deployer", "old-bot"], list_returns=""))
    out, exc, _ = call(P._sa_audit_findings, CFG, PROJECT)
    assert exc is not None and "EMPTY" in str(exc.code), (exc, out)
    assert "0 orphan(s)" not in out, out
    # control: only retired SAs declared -> an empty list is plausible (all deleted), not an error
    install(model_gout(live=[], list_returns=""))
    out, exc, ret = call(P._sa_audit_findings, {"service_accounts": [{"name": "old-bot", "retire": True}]},
                         PROJECT)
    assert exc is None and ret[0] == [], (exc, out)


def _new_project():
    """A brand-new project: config declares SAs, none exist yet, so every describe is 'not found'
    and the live list is empty."""
    config_root()
    install(model_gout(live=[], list_returns=""))


def test_new_project_passes_the_audit_in_a_normal_run():
    _new_project()
    out, exc, _ = call(P.report_service_accounts, CFG, PROJECT)
    assert exc is None, (exc, out)
    assert "listed 0 live service account(s), 0 orphan(s)" in out, out


def test_new_project_passes_the_audit_under_prune():
    _new_project()
    out, exc, _ = call(P.audit_service_accounts, CFG, PROJECT)
    assert exc is None, (exc, out)


def test_new_project_passes_the_audit_under_only_sa_audit():
    # --only sa_audit runs the one HANDLERS entry (provision.py), with no step that creates SAs
    _new_project()
    assert P.HANDLERS["sa_audit"] is P.report_service_accounts
    out, exc, _ = call(P.HANDLERS["sa_audit"], CFG, PROJECT)
    assert exc is None, (exc, out)


def test_live_declared_sa_with_unreadable_policy_and_nothing_examined_still_fails():
    config_root()
    base = model_gout(live=["keeper", "api-run"], list_returns=json.dumps(
        [{"email": "keeper@x", "description": ""}, {"email": "api-run@x", "description": ""}]))

    def gout(args, project=None):
        return "" if args[:3] == ["iam", "service-accounts", "get-iam-policy"] else base(args, project)

    install(gout)
    out, exc, _ = call(P.audit_service_accounts, CFG, PROJECT)
    assert exc is not None and "examined 0 service accounts" in str(exc.code), (exc, out)


def test_findings_are_labelled_orphan_and_stray_not_undeclared():
    config_root(allow=["roles/artifactregistry.writer"])
    install(model_gout(live=["keeper", "api-run", "api-deployer", "old-bot", "ghost"],
                       roles={"keeper": ["roles/owner"]}, extra_listed=EXCLUDED))
    out, exc, _ = call(P.report_service_accounts, CFG, PROJECT)
    assert exc is None, exc
    warn = [l for l in out.splitlines() if l.startswith("::warning::")]
    assert any("orphan SA" in l and "ghost" in l for l in warn), warn
    assert any("stray role (provisioner cannot remove — IP3)" in l and "roles/owner" in l for l in warn), warn
    assert not any("UNDECLARED" in l for l in warn), warn
    install(model_gout(live=["keeper", "api-run", "api-deployer", "old-bot", "ghost"],
                       roles={"keeper": ["roles/owner"]}, extra_listed=EXCLUDED))
    _, exc, _ = call(P.audit_service_accounts, CFG, PROJECT)
    assert exc is not None and "undeclared bindings" not in str(exc.code), exc
    assert "orphan SA" in str(exc.code) and "stray role (provisioner cannot remove — IP3)" in str(exc.code)




# ── project.accounts: project-owned (DECISIONS 2026-12-16, v1.19.0) ─────────────────────────────
MARK = "[project-owned] "
OWNED = {"project": {"accounts": "project-owned"},
         "service_accounts": [{"name": "keeper"}, {"name": "old-bot", "retire": True}]}
PLAIN = {"service_accounts": OWNED["service_accounts"]}


def _owned_live(*marked, unmarked=(), descriptions=None):
    """keeper is declared and live; `marked` accounts are live with the marker, `unmarked` without."""
    config_root()
    desc = {n: MARK + "made by the project" for n in marked}
    desc.update(descriptions or {})
    return install(model_gout(live=["keeper", *marked, *unmarked], descriptions=desc,
                              extra_listed=EXCLUDED))


def test_the_names_the_config_repo_looks_for():
    assert P.PROJECT_OWNED == "project-owned"
    assert P.PROJECT_OWNED_MARKER == "[project-owned] "


def test_audit_counts_marked_account_as_project_made_when_opted_in():
    _owned_live("worker-run", "api-run", "api-deployer")
    out, exc, ret = call(P.report_service_accounts, OWNED, PROJECT)
    assert exc is None, (exc, out)
    lines = out.splitlines()
    n = 1 + 3 + len(EXCLUDED)
    made = ("  ✓ project-made (3): api-deployer, api-run, worker-run; their policies are not "
            "examined here")
    assert made in lines, out
    assert f"sa_audit: listed {n} live service account(s), 3 project-made, 0 project-role finding(s), 0 orphan(s)" in lines, out
    assert "sa_audit: examined 1 service account(s), 0 undeclared binding(s)" in lines, out
    assert "ORPHAN" not in out and "::warning::" not in out, out
    assert lines.index(made) < next(i for i, l in enumerate(lines)
                                    if l.startswith("sa_audit: listed")), out


def test_audit_with_no_project_made_account_yet_says_so():
    _owned_live()
    out, exc, _ = call(P.report_service_accounts, OWNED, PROJECT)
    assert exc is None, (exc, out)
    assert "  · project-made (0)" in out.splitlines(), out
    assert ", 0 project-made, 0 project-role finding(s), 0 orphan(s)" in out, out


def test_audit_flags_unmarked_account_when_opted_in():
    _owned_live("api-run", unmarked=["stray"])
    out, exc, ret = call(P.report_service_accounts, OWNED, PROJECT)
    assert exc is None, (exc, out)         # a finding never fails the report
    lines = out.splitlines()
    assert "  ✗ ORPHAN stray: live but not declared, not retire: true, not marked [project-owned]" \
        in lines, out
    assert "::warning::sa_audit orphan SA stray (declare it, or mark it retire: true)" in lines, out
    assert "  ✓ project-made (1): api-run; their policies are not examined here" in lines, out
    # order: the project-made line, then the ORPHAN lines, then the summary
    i = [n for n, l in enumerate(lines) if "project-made (1)" in l or "ORPHAN stray" in l
         or l.startswith("sa_audit: listed")]
    assert i == sorted(i) and len(i) == 3, (i, out)
    assert ", 1 project-made, 0 project-role finding(s), 1 orphan(s)" in out, out


def test_audit_flags_marked_account_without_opt_in():
    _owned_live("api-run")
    out, exc, ret = call(P.report_service_accounts, PLAIN, PROJECT)
    assert exc is None, (exc, out)
    assert ("  ✗ ORPHAN api-run: live but not declared, not retire: true, not in any deployed_by; "
            "marked [project-owned], but this config does not set project.accounts: "
            "project-owned") in out.splitlines(), out
    assert ("::warning::sa_audit orphan SA api-run (marked [project-owned]: set project.accounts: "
            "project-owned if the project makes its own accounts; do not declare it here)") in out, out
    assert "project-made" not in out and "1 orphan(s)" in out, out


def test_unmarked_account_without_opt_in_reads_exactly_as_today():
    _owned_live(unmarked=["stray"])
    out, _, _ = call(P.report_service_accounts, PLAIN, PROJECT)
    assert "  ✗ ORPHAN stray: live but not declared, not retire: true, not in any deployed_by" \
        in out.splitlines(), out
    assert "::warning::sa_audit orphan SA stray (declare it, or mark it retire: true)" in out, out


def test_marker_needs_the_exact_prefix():
    bad = {"nospace": "[project-owned]made", "upper": "[Project-Owned] made",
           "mid": "made by [project-owned] hand", "lead": " [project-owned] made", "none": ""}
    _owned_live(unmarked=list(bad), descriptions=bad)
    out, exc, _ = call(P.report_service_accounts, OWNED, PROJECT)
    assert exc is None, (exc, out)
    for name in bad:
        assert f"ORPHAN {name}: live but not declared" in out, (name, out)
    assert "project-made (0)" in out and f", 0 project-made, 0 project-role finding(s), {len(bad)} orphan(s)" in out, out


def test_empty_account_list_is_empty_not_bad_json():
    for cfg, tail in ((OWNED, "0 project-made, 0 project-role finding(s), 0 orphan(s)"), (PLAIN, "0 orphan(s)")):
        for empty in ("", "[]"):
            config_root()
            install(model_gout(live=[], list_returns=empty))
            out, exc, ret = call(P._orphan_findings, cfg, PROJECT, set())
            assert exc is None and ret == [], (cfg is OWNED, empty, exc, out)
            assert f"sa_audit: listed 0 live service account(s), {tail}" in out, out
            # a declared account proven live cannot list zero: today's EMPTY exit
            out, exc, _ = call(P._orphan_findings, cfg, PROJECT, {"keeper"})
            assert exc is not None and "came back EMPTY" in str(exc.code), (empty, exc, out)


def test_unreadable_account_list_exits():
    msg = "sa_audit: the live service-account list for p is not JSON"
    for cfg in (OWNED, PLAIN):
        for bad in ("keeper@p.iam.gserviceaccount.com", "{}", '{"email": "x"}', "[1]",
                    '[{"description": "x"}]', '["a@p.iam.gserviceaccount.com"]', "[{"):
            config_root()
            install(model_gout(live=[], list_returns=bad))
            out, exc, _ = call(P._orphan_findings, cfg, PROJECT, set())
            assert exc is not None and msg in str(exc.code), (bad, exc, out)


def test_project_made_account_does_not_fail_prune():
    _owned_live("api-run", "worker-run")
    out, exc, _ = call(P.audit_service_accounts, OWNED, PROJECT)
    assert exc is None, (exc, out)
    assert "project-made (2)" in out, out
    # control: an unmarked orphan still fails the prune variant
    _owned_live("api-run", unmarked=["stray"])
    out, exc, _ = call(P.audit_service_accounts, OWNED, PROJECT)
    assert exc is not None and "orphan SA stray" in str(exc.code), (exc, out)
    assert "api-run" not in str(exc.code), exc


def _refuse(cfg, text):
    _, exc, _ = call(P.validate, cfg)
    assert exc is not None and text in str(exc.code), (text, exc)


def test_accounts_mode_refuses_any_other_value():
    for value in ("Project-Owned", "project_owned", "", None, True, False, 1, ["project-owned"]):
        _refuse({"project": {"accounts": value}},
                f"project.accounts must be 'project-owned', or leave the key out, got {value!r}")
    _, exc, _ = call(P.validate, {"project": {"accounts": "project-owned"}})
    assert exc is None, exc
    _, exc, _ = call(P.validate, {"project": {}})
    assert exc is None, exc


def test_project_owned_refuses_deployed_by_and_a_marked_description():
    own = {"accounts": "project-owned"}
    _refuse({"project": own, "service_accounts": [{"name": "keeper"},
                                                  {"name": "api-run", "deployed_by": ["x-deployer"]}]},
            "project.accounts is project-owned: service account 'api-run' carries deployed_by. "
            "The project writes who may act as its accounts; drop the key.")
    _refuse({"project": own, "service_accounts": [{"name": "keeper",
                                                   "description": "[project-owned] by hand"}]},
            "project.accounts is project-owned: service account 'keeper': its description may not "
            "start with '[project-owned]', which marks accounts the project makes")
    # deployed_by is checked before the description
    _refuse({"project": own, "service_accounts": [{"name": "a", "deployed_by": ["x-deployer"],
                                                   "description": "[project-owned] z"}]},
            "carries deployed_by")
    # retired accounts are validated first, and their message wins
    _refuse({"project": {"accounts": "nope"},
             "service_accounts": [{"name": "x", "retire": "yes"}]}, "retire must be true or false")
    # without the mode, deployed_by and the marker text stay allowed (v1.18.0)
    _, exc, _ = call(P.validate, {"service_accounts": [
        {"name": "api-run", "deployed_by": ["api-deployer"], "description": "[project-owned] z"}]})
    assert exc is None, exc




# ── review 2026-12-17: project roles of a project-made account, one writer, leftover tombstone ──
import provision  # noqa: E402  (engine/ is on sys.path via _retire_fakes)

MADE_EMAIL = f"api-run@{PROJECT}.iam.gserviceaccount.com"
ROLE_LINE = (f"project-made SA {MADE_EMAIL} holds project role roles/editor, which no config "
             f"grants: remove it, or declare the account here")


def _with_policy(base, policy, calls=None):
    """Wrap a model_gout: the project's JSON policy is `policy` (a string), and every read is logged."""
    def gout(args, project=None):
        if calls is not None:
            calls.append(list(args))
        if args[:2] == ["projects", "get-iam-policy"] and "--format=json" in args:
            return policy
        return base(args, project)
    return gout


def test_project_made_account_holding_a_project_role_is_a_finding():
    config_root()
    member = f"serviceAccount:{MADE_EMAIL}"
    base = model_gout(live=["keeper", "api-run", "worker-run"],
                      descriptions={"api-run": MARK + "x", "worker-run": MARK + "y"},
                      extra_listed=EXCLUDED)
    pol = json.dumps({"bindings": [
        {"role": "roles/editor", "members": [member, "user:someone@example.com"]},
        {"role": "roles/viewer", "members": ["serviceAccount:keeper@x"]},
        {"role": "roles/run.invoker", "members": [f"serviceAccount:worker-run@{PROJECT}.iam.gserviceaccount.com"],
         "condition": {"title": "t", "expression": "request.time < timestamp('2030-01-01T00:00:00Z')"}}]})
    install(_with_policy(base, pol))
    out, exc, _ = call(P.report_service_accounts, OWNED, PROJECT)
    assert exc is None, (exc, out)                     # never fails a dry-run or an apply
    lines = out.splitlines()
    assert f"  ✗ {ROLE_LINE}" in lines and f"::warning::sa_audit {ROLE_LINE}" in lines, out
    assert any("worker-run@p" in l and "roles/run.invoker" in l for l in lines), out   # conditional counts
    assert ", 2 project-made, 2 project-role finding(s), 0 orphan(s)" in out, out
    # order: project-made line, then the role lines
    first = next(i for i, l in enumerate(lines) if "project-made (2)" in l)
    assert first < next(i for i, l in enumerate(lines) if "holds project role" in l), out
    # the prune variant fails, and removes nothing
    rec = install(_with_policy(base, pol))
    out, exc, _ = call(P.audit_service_accounts, OWNED, PROJECT)
    assert exc is not None and "project-made SA" in str(exc.code) and "roles/editor" in str(exc.code), (exc, out)
    assert rec.calls == [], rec.calls


def test_project_policy_of_a_project_made_account_unreadable_is_a_failure_not_none():
    config_root()
    base = model_gout(live=["keeper", "api-run"], descriptions={"api-run": MARK + "x"}, extra_listed=EXCLUDED)
    for bad in ("", "not json", "[]"):
        install(_with_policy(base, bad))
        out, exc, _ = call(P.report_service_accounts, OWNED, PROJECT)
        assert exc is not None and "the project policy of p could not be read" in str(exc.code), (bad, exc, out)


def test_no_project_policy_read_without_a_project_made_account():
    config_root()
    calls = []
    base = model_gout(live=["keeper"], extra_listed=EXCLUDED)
    install(_with_policy(base, "", calls))
    out, exc, _ = call(P._orphan_findings, OWNED, PROJECT, set())
    assert exc is None, (exc, out)
    assert not any(a[:2] == ["projects", "get-iam-policy"] for a in calls), calls
    assert "0 project-made, 0 project-role finding(s), 0 orphan(s)" in out, out


def test_mode_refuses_a_target_that_this_config_does_not_declare():
    own = {"accounts": "project-owned"}
    decl = [{"name": "pubsub-push"}, {"name": "ci", "act_as": ["pubsub-push"]}]
    _, exc, _ = call(P.validate, {"project": own, "service_accounts": decl})
    assert exc is None, exc
    tail = ("One writer per policy: the project writes the policy of the accounts it makes; declare "
            "the account here, or drop the line.")
    _refuse({"project": own, "service_accounts": [{"name": "ci", "act_as": ["api-run"]}]},
            "project.accounts is project-owned: service account 'ci' act_as names service account "
            "'api-run', which this config does not declare. " + tail)
    _refuse({"project": own, "service_accounts": [
        {"name": "ci", "resource_roles": {"service_accounts": {"api-run": ["iam.serviceAccountAdmin"]}}}]},
            "service account 'ci' resource_roles.service_accounts names service account 'api-run'")
    _refuse({"project": own, "service_accounts": [{"name": "ci"}],
             "principals": [{"member": "user:a@example.com",
                             "resource_roles": {"service_accounts": {"api-run": ["x"]}}}]},
            "principals (user:a@example.com) resource_roles.service_accounts names service account 'api-run'")
    # a retired entry is not declared; validate_retired already refuses a reference to it, first
    _refuse({"project": own, "service_accounts": [{"name": "api-run", "retire": True},
                                                  {"name": "ci", "act_as": ["api-run"]}]},
            "is retire: true but is still referenced")
    # without the mode nothing changes
    _, exc, _ = call(P.validate, {"service_accounts": [{"name": "ci", "act_as": ["api-run"]}]})
    assert exc is None, exc


def test_mode_description_checks_strip_white_space_and_need_a_string():
    own = {"accounts": "project-owned"}
    _refuse({"project": own, "service_accounts": [{"name": "k", "description": "  [project-owned] x"}]},
            "its description may not start with '[project-owned]'")
    _refuse({"project": own, "service_accounts": [{"name": "k", "description": 5}]},
            "service account 'k': its description must be a string, got 5")
    _, exc, _ = call(P.validate, {"project": own, "service_accounts": [{"name": "k"}, {"name": "j", "description": None}]})
    assert exc is None, exc


def _tombstone_cfg(key="k"):
    config_root(cfg={"project": {"gcp_id": PROJECT, "github_org": "o", "accounts": "project-owned"},
                     "service_accounts": [{"name": "api-run", "retire": True}]}, key=key)


def test_a_live_marked_tombstone_stops_every_mode():
    want = ("project.accounts is project-owned: service account 'api-run' is retire: true, but a live "
            "account of that name is marked [project-owned]: the project has made this name again. "
            "Delete the retired entry from the config.")
    for kw in ({}, {"apply": True}, {"prune": True}, {"prune": True, "apply": True},
               {"retire": True}, {"retire": True, "apply": True}):
        _tombstone_cfg()
        rec = install(model_gout(live=["api-run"], descriptions={"api-run": MARK + "x"}))
        out, exc, _ = call(provision.run, "k", **kw)
        assert exc is not None and str(exc.code) == want, (kw, exc, out)
        assert rec.calls == [], (kw, rec.calls)               # before any write
    # control: live but NOT marked is the ordinary retire flow, and no read is made when nothing is retired
    _tombstone_cfg()
    install(model_gout(live=["api-run"]))
    out, exc, _ = call(provision.run, "k")
    assert "made this name again" not in (out + str(getattr(exc, "code", ""))), (exc, out)


def test_every_mode_refuses_a_bad_accounts_key_before_any_gcloud_call():
    def no_gcloud(args, project=None, check=True):
        raise AssertionError(f"gcloud was called before validate: {args!r}")
    for kw in ({}, {"apply": True}, {"only": "wif"}, {"prune": True}, {"retire": True}):
        config_root(cfg={"project": {"gcp_id": PROJECT, "github_org": "o", "accounts": "yes"},
                         "service_accounts": [{"name": "k"}]}, key="k")
        install(no_gcloud)
        out, exc, _ = call(provision.run, "k", **kw)
        assert exc is not None and "project.accounts must be 'project-owned'" in str(exc.code), (kw, exc, out)


def test_declared_or_retired_wins_over_the_marker():
    config_root()
    install(model_gout(live=["keeper", "old-bot"], descriptions={"keeper": MARK + "x", "old-bot": MARK + "y"},
                       extra_listed=EXCLUDED))
    out, exc, _ = call(P._orphan_findings, OWNED, PROJECT, {"keeper"})
    assert exc is None, (exc, out)
    assert "project-made (0)" in out and "ORPHAN" not in out, out
    assert ", 0 project-made, 0 project-role finding(s), 0 orphan(s)" in out, out


if __name__ == "__main__":
    runner(globals())
