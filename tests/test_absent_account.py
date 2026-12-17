"""A service account that does not exist answers `describe` / `get-iam-policy` with NOT_FOUND or, at
random, PERMISSION_DENIED "(or it may not exist)". The engine must read both as "missing" when the
account list says so, and stop on a real permission fault (README, "A missing service account ...").
Run: python3 tests/test_absent_account.py   (or: python3 -m pytest tests/ -q)"""
import _no_cloud_cli  # noqa: F401  (no test starts a real cloud CLI; tests/_no_cloud_cli.py)
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _retire_fakes import ORIG_GOUT, P, PROJECT, call, core, email, runner  # noqa: E402

NF = ("ERROR: (gcloud.iam.service-accounts.describe) NOT_FOUND: Unknown service account "
      "projects/p/serviceAccounts/x.")
PD = ("ERROR: (gcloud.iam.service-accounts.describe) PERMISSION_DENIED: Permission "
      "'iam.serviceAccounts.get' denied on resource (or it may not exist).")
LIST_ERR = "ERROR: (gcloud.iam.service-accounts.list) UNAVAILABLE: backend down"


class Stub:
    """P.gcloud stub. `live`: SA names that exist. `answers`: what a read of a MISSING account says,
    cycled per read: "nf" / "pd". `listing`: emails the list returns; None = the live accounts."""

    def __init__(self, live=("keeper",), answers=("nf",), listing=None, list_fails=False, other=None,
                 list_err=LIST_ERR):
        self.live, self.answers, self.listing = list(live), list(answers), listing
        self.list_fails, self.other, self.list_err = list_fails, other, list_err
        self.reads, self.lists, self.calls, self.n = [], 0, [], 0

    def __call__(self, args, project=None, check=True):
        self.calls.append(list(args))
        if args[:3] == ["iam", "service-accounts", "list"]:
            self.lists += 1
            if self.list_fails:
                raise subprocess.CalledProcessError(1, args, stderr=self.list_err)
            em = self.listing if self.listing is not None else [email(n) for n in self.live]
            return subprocess.CompletedProcess(args, 0, stdout="\n".join(em), stderr="")
        if args[:2] == ["iam", "service-accounts"] and args[2] in ("describe", "get-iam-policy"):
            self.reads.append(args[3])
            if args[3] in [email(n) for n in self.live]:
                return subprocess.CompletedProcess(args, 0, stdout="x\t" if args[2] == "describe" else "",
                                                   stderr="")
            ans = self.other or self.answers[self.n % len(self.answers)]
            self.n += 1
            if ans == "good":
                return subprocess.CompletedProcess(args, 0, stdout="x", stderr="")
            raise subprocess.CalledProcessError(
                1, args, stderr={"nf": NF, "pd": PD}.get(ans, ans))
        if args[:2] == ["projects", "describe"]:
            return subprocess.CompletedProcess(args, 0, stdout="123", stderr="")
        return subprocess.CompletedProcess(args, 0, stdout="", stderr="")


def _install(stub):
    core.DRY, core.MUTATIONS = True, 0
    core.STRAY = []
    P.gout = ORIG_GOUT
    P._CREATED.clear()
    P.gcloud = stub
    P._sleep = lambda s: None


def _read(stub, email_=None, kind="policy"):
    _install(stub)
    em = email_ or email("ghost")
    args = (["iam", "service-accounts", "describe", em, "--format=value(email)"] if kind == "describe"
            else ["iam", "service-accounts", "get-iam-policy", em, "--project", PROJECT,
                  "--format=json"])
    return call(P.sa_gout, args, PROJECT)


def _reads_of(stub, em):
    return [r for r in stub.reads if r == em]


def test_not_found_is_missing_without_reading_the_list():
    s = Stub(answers=("nf",))
    for kind in ("describe", "policy"):
        _, exc, ret = _read(s, kind=kind)
        assert exc is None and ret == "", (kind, exc, ret)
    assert s.lists == 0, s.lists


def test_denied_and_list_without_it_is_missing_both_reads():
    for kind in ("describe", "policy"):
        s = Stub(answers=("pd",))
        _, exc, ret = _read(s, kind=kind)
        assert exc is None and ret == "", (kind, exc, ret)
        assert s.lists == 1, s.lists


def test_denied_and_listed_is_a_real_fault_with_the_original_error():
    s = Stub(live=(), answers=("pd",), listing=[email("keeper")])   # read says denied, list holds it
    _, exc, _ = _read(s, email_=email("keeper"))
    assert exc is not None and "PERMISSION_DENIED" in str(exc.code), exc
    assert s.lists == 1 and len(_reads_of(s, email("keeper"))) == 1, (s.lists, s.reads)


def test_denied_and_empty_list_asks_again_and_a_not_found_is_missing():
    s = Stub(answers=("pd", "pd", "nf"), listing=[])
    _, exc, ret = _read(s)
    assert exc is None and ret == "", (exc, ret)
    assert len(_reads_of(s, email("ghost"))) == 3, s.reads


def test_denied_and_empty_list_a_good_answer_is_used():
    s = Stub(answers=("pd", "pd", "good"), listing=[])
    _, exc, ret = _read(s, kind="describe")
    assert exc is None and ret == "x", (exc, ret)


def test_denied_and_empty_list_all_denied_stops_after_ten_reads_with_original_error():
    s = Stub(answers=("pd",), listing=[])
    _, exc, _ = _read(s)
    assert exc is not None and "PERMISSION_DENIED" in str(exc.code), exc
    assert len(_reads_of(s, email("ghost"))) == 10, len(_reads_of(s, email("ghost")))


def test_denied_and_list_unreadable_stops_showing_both_errors():
    s = Stub(answers=("pd",), list_fails=True)
    _, exc, _ = _read(s)
    msg = str(exc.code) if exc else ""
    assert "PERMISSION_DENIED" in msg and "UNAVAILABLE" in msg, (exc,)


def test_other_error_on_an_account_read_stays_a_hard_stop_without_a_list_read():
    s = Stub(answers=("pd",), other="ERROR: UNAVAILABLE: try later")
    _, exc, _ = _read(s)
    assert exc is not None and "UNAVAILABLE" in str(exc.code) and s.lists == 0, (exc, s.lists)


def test_denied_on_anything_that_is_not_a_service_account_stays_a_hard_stop():
    class S(Stub):
        def __call__(self, args, project=None, check=True):
            if args[:2] == ["projects", "describe"] or args[:2] == ["secrets", "get-iam-policy"]:
                raise subprocess.CalledProcessError(1, args, stderr=PD)
            return super().__call__(args, project, check)
    s = S(listing=[])
    _install(s)
    for args in (["projects", "describe", "p"], ["secrets", "get-iam-policy", "s", "--project", "p"]):
        _, exc, _ = call(P.sa_gout, args, PROJECT)
        assert exc is not None and "PERMISSION_DENIED" in str(exc.code), (args, exc)
    assert s.lists == 0, s.lists
    assert "PERMISSION_DENIED" not in " ".join(P._ABSENT_MARKERS)
    assert "may not exist" not in " ".join(P._ABSENT_MARKERS)


def test_account_created_this_run_denied_is_never_missing():
    """Apply: a just-created account may be absent from the list. A denied read is not 'missing'
    (that would create it twice): it is asked again, and a good answer is used."""
    s = Stub(answers=("pd", "pd", "good"), listing=["someone-else@p.iam.gserviceaccount.com"])
    _install(s)
    P._CREATED.add(email("ghost"))
    _, exc, ret = call(P.sa_gout, ["iam", "service-accounts", "describe", email("ghost"),
                                   "--format=value(email)"], PROJECT)
    assert exc is None and ret == "x", (exc, ret)
    s2 = Stub(answers=("pd",), listing=["someone-else@p.iam.gserviceaccount.com"])
    _install(s2)
    P._CREATED.add(email("ghost"))
    _, exc, _ = call(P.sa_gout, ["iam", "service-accounts", "describe", email("ghost"),
                                 "--format=value(email)"], PROJECT)
    assert exc is not None and "PERMISSION_DENIED" in str(exc.code), exc
    assert not any(a[:3] == ["iam", "service-accounts", "create"] for a in s2.calls)


# ── the whole dry-run: the same plan whatever the stub answers ──────────────────────────────────
CFG = {"project": {"gcp_id": PROJECT, "github_org": "o"},
       "wif": {"pool": "pool", "provider": "prov"},
       "service_accounts": [
           {"name": "keeper", "wif_repos": ["o/r1"], "act_as": ["a-run", "b-run"]},
           {"name": "a-run", "wif_repos": ["o/r2"], "act_as": ["b-run", "keeper"],
            "wif_subjects": [{"repo": "o/r2", "environment": "prod"}]},
           {"name": "b-run", "wif_repos": ["o/r3"], "act_as": ["c-run"]},
           {"name": "c-run", "act_as": ["a-run"]},
           {"name": "d-run", "wif_repos": ["o/r4"]}]}


def _plan(answers):
    s = Stub(live=("keeper",), answers=answers)
    _install(s)
    out = []
    for h in (P.ensure_service_accounts, P.ensure_wif, P.ensure_act_as):
        o, exc, _ = call(h, CFG, PROJECT)
        assert exc is None, (h.__name__, exc, o)
        out.append(o)
    return "\n".join(out), core.MUTATIONS, s


def test_dry_run_with_several_missing_accounts_gives_the_same_plan_for_any_answers():
    base, n_base, s0 = _plan(("nf",))
    assert n_base > 0 and "would" in base, base
    assert s0.lists == 0
    mixed, n_mixed, s1 = _plan(("nf", "pd"))
    assert (mixed, n_mixed) == (base, n_base), (base, mixed)
    assert s1.lists > 0                 # the denied answers did go through the list
    only_pd, n_pd, _ = _plan(("pd",))
    assert (only_pd, n_pd) == (base, n_base), (base, only_pd)
    other_order, n_o, _ = _plan(("pd", "nf"))
    assert (other_order, n_o) == (base, n_base)


# ── every call site goes through sa_gout: put one back to `gout` and its test turns red ───────────
def _missing_ghost_stub(**kw):
    """keeper is live and listed; ghost is missing and every read of it is denied; the list is not empty."""
    s = Stub(live=("keeper",), answers=("pd",), **kw)
    _install(s)
    return s


def test_site_describe_created_first_and_loop_reads():
    _missing_ghost_stub()
    args = ["iam", "service-accounts", "describe", email("ghost"), "--project", PROJECT]
    _, exc, ret = call(P._describe_created, args, email("ghost"))
    assert exc is None and ret == "", (exc, ret)
    s = Stub(live=("keeper",), answers=("nf", "pd", "good"))      # created: absent, then denied, then good
    _install(s)
    P._CREATED.add(email("ghost"))
    _, exc, ret = call(P._describe_created, args, email("ghost"))
    assert exc is None and ret == "x", (exc, ret)


def test_site_sa_user_members_and_resource_policy():
    _missing_ghost_stub()
    _, exc, ret = call(P.sa_user_members, PROJECT, email("ghost"))
    assert exc is None and ret == [], (exc, ret)
    _, exc, ret = call(P.resource_policy, "service_accounts", email("ghost"), PROJECT)
    assert exc is None and ret == [], (exc, ret)


def test_site_ensure_act_as_target_and_deployer():
    cfg = {"project": {"gcp_id": PROJECT, "github_org": "o"},
           "service_accounts": [{"name": "keeper", "act_as": ["ghost"]}, {"name": "ghost"}]}
    _missing_ghost_stub()
    out, exc, _ = call(P.ensure_act_as, cfg, PROJECT)
    assert exc is None and "would" in out and "act_as keeper" in out, (exc, out)
    cfg = {"project": {"gcp_id": PROJECT, "github_org": "o"},
           "service_accounts": [{"name": "ghost-run", "deployed_by": ["ghost-deployer"]}]}
    _missing_ghost_stub()
    out, exc, _ = call(P.ensure_act_as, cfg, PROJECT)
    assert exc is not None and "deployer ghost-deployer absent" in str(exc.code), (exc, out)


def test_site_prune_wif_and_live_declared_sas():
    cfg = {"project": {"gcp_id": PROJECT, "github_org": "o"}, "wif": {"pool": "pool", "provider": "prov"},
           "service_accounts": [{"name": "keeper"}, {"name": "ghost"}]}
    _missing_ghost_stub()
    P._PROJECT_NUMBERS.clear()
    out, exc, _ = call(P.prune_wif, cfg, PROJECT)
    assert exc is None, (exc, out)
    _missing_ghost_stub()
    _, exc, ret = call(P._live_declared_sas, cfg, PROJECT)
    assert exc is None and ret == ["keeper"], (exc, ret)


def _empty_list_then_missing():
    s = Stub(live=("keeper",), answers=("pd", "pd", "nf"), listing=[])
    _install(s)
    return s


def test_site_retire_check_describe():
    cfg = {"service_accounts": [{"name": "keeper"}, {"name": "old-bot", "retire": True}]}
    _empty_list_then_missing()
    out, exc, _ = call(P.retire_check, cfg, PROJECT)
    assert exc is None and "old-bot: deleted, drop the entry" in out, (exc, out)


def test_site_refuse_remade_tombstones_describe():
    cfg = {"service_accounts": [{"name": "keeper"}, {"name": "old-bot", "retire": True}]}
    _empty_list_then_missing()
    _, exc, _ = call(P._refuse_remade_tombstones, cfg, PROJECT)
    assert exc is None, exc


# ── the loops keep any other error a hard stop; the account-domain check; the list's own errors ──
def test_other_error_during_either_reask_loop_is_a_hard_stop():
    s = Stub(answers=("pd", "ERROR: UNAVAILABLE: later"), listing=[])        # empty-list loop
    _, exc, _ = _read(s)
    assert exc is not None and "UNAVAILABLE" in str(exc.code), exc
    s = Stub(answers=("pd", "ERROR: UNAVAILABLE: later"))                    # created-this-run loop
    _install(s)
    P._CREATED.add(email("ghost"))
    _, exc, _ = call(P.sa_gout, ["iam", "service-accounts", "describe", email("ghost")], PROJECT)
    assert exc is not None and "UNAVAILABLE" in str(exc.code), exc


def test_only_project_made_accounts_are_settled_by_the_list():
    for em in ("123-compute@developer.gserviceaccount.com", "ghost@example.com"):
        s = Stub(answers=("pd",), listing=[])
        _, exc, _ = _read(s, email_=em)
        assert exc is not None and "PERMISSION_DENIED" in str(exc.code) and s.lists == 0, (em, exc, s.lists)


def test_a_list_that_fails_with_not_found_is_not_an_empty_list():
    s = Stub(answers=("pd",), list_fails=True,
             list_err="ERROR: (gcloud.iam.service-accounts.list) NOT_FOUND: gone")
    _, exc, _ = _read(s)
    msg = str(exc.code) if exc else ""
    assert "PERMISSION_DENIED" in msg and "NOT_FOUND: gone" in msg, msg
    assert len(_reads_of(s, email("ghost"))) == 1, s.reads       # stopped at once, no ten reads


def test_created_account_denied_then_not_found_reads_as_missing_and_never_creates():
    """Said exactly in README: the first non-denied answer is used. NOT_FOUND reads as missing, as it did
    before; a created account's own waits live in _describe_created and the bind retry."""
    s = Stub(answers=("pd", "nf"))
    _install(s)
    P._CREATED.add(email("ghost"))
    _, exc, ret = call(P.sa_gout, ["iam", "service-accounts", "describe", email("ghost")], PROJECT)
    assert exc is None and ret == "", (exc, ret)
    assert not any(a[:3] == ["iam", "service-accounts", "create"] for a in s.calls)


if __name__ == "__main__":
    runner(globals())
