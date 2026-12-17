"""A `retire: true` SA that the retire run JUST deleted (soft-deleted, inside its 30-day undelete
window) reads as "deleted, drop the entry", not a crash.

Spec: topology ADR-013 (SA retirement) §2, "Once the SA is gone, `sa_audit` reports `deleted, drop
the entry` and a PR drops the entry." GCP answers `describe` / `get-iam-policy` on a soft-deleted SA
with PERMISSION_DENIED "(or it may not exist)", for every caller, so the fail-loud read exits. The
engine detects a deleted retired SA from the project's `service-accounts list` instead (DECISIONS
2026-12-08). The REAL gout runs here over a stubbed gcloud (install_via_gcloud); nothing reaches
gcloud. Run: python3 tests/test_retired_soft_deleted.py   (or: python3 -m pytest tests/ -q)"""
import _no_cloud_cli  # noqa: F401  (no test starts a real cloud CLI; tests/_no_cloud_cli.py)
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _retire_fakes import (P, PROJECT, SOFT_DELETED_ERR, call, config_root,  # noqa: E402
                           denied_reads_of, install_via_gcloud, model_gout, runner)

RETIRED = {"name": "old-bot", "retire": True}
CFG = {"project": {"gcp_id": PROJECT, "github_org": "o"}, "service_accounts": [{"name": "keeper"}, RETIRED]}
WIF_CFG = {**CFG, "wif": {"pool": "github-actions", "provider": "github"}}


def _soft_deleted(denied=("old-bot",), live=("keeper",)):
    """By default old-bot is soft-deleted: absent from the list, and every read of it is denied
    (as GCP does). `denied` SAs fail their describe/get-iam-policy; `live` SAs are listed."""
    config_root()
    model = model_gout(live=list(live))
    install_via_gcloud(lambda a, p, m=model: m(a, p), denied_reads_of(*denied), stderr=SOFT_DELETED_ERR)


# a. the audit, in both variants
def test_a_audit_reports_soft_deleted_retired_sa_as_deleted_not_a_crash():
    for fn in (P.report_service_accounts, P.audit_service_accounts):
        _soft_deleted()
        out, exc, _ = call(fn, CFG, PROJECT)
        assert exc is None, (fn.__name__, exc, out)
        assert "old-bot: deleted, drop the entry" in out, (fn.__name__, out)
        assert "UNDECLARED" not in out and "orphan SA" not in out, (fn.__name__, out)


def test_a_audit_findings_has_no_finding_for_soft_deleted_retired_sa():
    _soft_deleted()
    out, exc, ret = call(P._sa_audit_findings, CFG, PROJECT)
    assert exc is None and ret[0] == [], (exc, ret, out)


# b. a re-run of the retire mode
def test_b_retire_check_soft_deleted_sa_is_deleted_and_not_in_plan():
    _soft_deleted()
    out, exc, ret = call(P.retire_check, CFG, PROJECT)
    assert exc is None, (exc, out)
    assert "old-bot: deleted, drop the entry" in out, out
    assert ret == ([], []), ret


def test_b_retire_mode_deletes_nothing_for_soft_deleted_sa():
    _soft_deleted()
    out, exc, _ = call(P.retire_service_accounts, CFG, PROJECT)
    assert exc is None and "delete sa" not in out, (exc, out)


# c. the WIF pruner
def test_c_wif_prune_skips_soft_deleted_retired_sa():
    P._PROJECT_NUMBERS.clear()
    _soft_deleted()
    out, exc, _ = call(P.prune_wif, WIF_CFG, PROJECT)
    assert exc is None, (exc, out)
    assert "unbind wif" not in out, out


def test_c_act_as_prune_skips_soft_deleted_retired_sa():
    _soft_deleted()
    out, exc, _ = call(P.prune_act_as, CFG, PROJECT)
    assert exc is None, (exc, out)
    assert "unbind act_as" not in out, out


def test_c_every_pruner_in_registry_order_survives_soft_deleted_retired_sa():
    """A full `--prune` runs every pruner in order: a crash in an early one hides whether a later
    one is fixed, so the whole registry runs here, not one `--only`."""
    _soft_deleted()
    P._PROJECT_NUMBERS.clear()
    for name, fn in P.PRUNERS.items():
        out, exc, _ = call(fn, WIF_CFG, PROJECT)
        assert exc is None, (name, exc, out)


def test_c_empty_list_is_no_evidence_a_retired_sa_is_deleted():
    """`Listed 0 items` (exit 0) reads as ''. An empty list must not make a LIVE retired SA read as
    deleted: the per-SA read decides, so a live one is still read (and here, denied → exit)."""
    for fn in (P.prune_wif, P.prune_act_as, P.retire_check, P.report_service_accounts):
        P._PROJECT_NUMBERS.clear()
        config_root()
        model = model_gout(live=["keeper", "old-bot"], list_returns="")
        install_via_gcloud(lambda a, p, m=model: m(a, p), denied_reads_of("old-bot"))
        out, exc, _ = call(fn, WIF_CFG, PROJECT)
        assert exc is not None and "PERMISSION_DENIED" in str(exc.code), (fn.__name__, exc, out)
        assert "deleted, drop the entry" not in out, (fn.__name__, out)


# d/e. negatives: a LISTED SA whose read is denied is a real failure and still exits
def test_d_listed_retired_sa_with_denied_policy_read_still_exits():
    for fn in (P.report_service_accounts, P.retire_check):
        _soft_deleted(denied=("old-bot",), live=("keeper", "old-bot"))
        out, exc, _ = call(fn, CFG, PROJECT)
        assert exc is not None and "PERMISSION_DENIED" in str(exc.code), (fn.__name__, exc, out)
    P._PROJECT_NUMBERS.clear()
    _soft_deleted(denied=("old-bot",), live=("keeper", "old-bot"))
    out, exc, _ = call(P.prune_wif, WIF_CFG, PROJECT)
    assert exc is not None and "PERMISSION_DENIED" in str(exc.code), (exc, out)


def test_e_listed_non_retired_sa_with_denied_policy_read_still_exits():
    for fn in (P.report_service_accounts, P.prune_wif):
        P._PROJECT_NUMBERS.clear()
        _soft_deleted(denied=("keeper",), live=("keeper",))
        out, exc, _ = call(fn, CFG if fn is not P.prune_wif else WIF_CFG, PROJECT)
        assert exc is not None and "PERMISSION_DENIED" in str(exc.code), (fn.__name__, exc, out)


def test_e_unlisted_non_retired_sa_with_denied_read_reads_as_missing():
    """Since v1.19.1 any SA whose denied read is not in a non-empty list is missing (a never-created
    account answers PERMISSION_DENIED too): the declared SA is skipped, not a hard stop. The list is
    non-empty here (one other account), so the list can speak."""
    _soft_deleted(denied=("keeper",), live=("other",))
    out, exc, _ = call(P.report_service_accounts, CFG, PROJECT)
    assert exc is None and "keeper: no readable policy (SA absent?)" in out, (exc, out)


if __name__ == "__main__":
    runner(globals())
