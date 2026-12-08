"""A `retire: true` SA that the retire run JUST deleted (soft-deleted, inside its 30-day undelete
window) reads as "deleted, drop the entry", not a crash.

Spec: topology ADR-013 (SA retirement) §2, "Once the SA is gone, `sa_audit` reports `deleted, drop
the entry` and a PR drops the entry." GCP answers `describe` / `get-iam-policy` on a soft-deleted SA
with PERMISSION_DENIED "(or it may not exist)", for every caller, so the fail-loud read exits. The
engine detects a deleted retired SA from the project's `service-accounts list` instead (DECISIONS
2026-12-08). The REAL gout runs here over a stubbed gcloud (install_via_gcloud); nothing reaches
gcloud. Run: python3 tests/test_retired_soft_deleted.py   (or: python3 -m pytest tests/ -q)"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _retire_fakes import (P, PROJECT, SOFT_DELETED_ERR, call, config_root,  # noqa: E402
                           denied_reads_of, install_via_gcloud, model_gout, runner)

RETIRED = {"name": "old-bot", "retire": True}
CFG = {"service_accounts": [{"name": "keeper"}, RETIRED]}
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


def test_e_unlisted_non_retired_sa_with_denied_read_still_exits():
    """A DECLARED live SA deleted by hand stays fail-loud: only `retire: true` reads the list."""
    _soft_deleted(denied=("keeper",), live=())
    out, exc, _ = call(P.report_service_accounts, CFG, PROJECT)
    assert exc is not None and "PERMISSION_DENIED" in str(exc.code), (exc, out)


if __name__ == "__main__":
    runner(globals())
