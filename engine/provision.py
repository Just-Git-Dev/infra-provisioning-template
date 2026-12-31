#!/usr/bin/env python3
"""Provisioning engine — provision one project from its config.yaml.

This is the CLI + orchestration. The reconcile discipline (dry-run gate, fail-loud
read, plan printer) lives in `engine/core.py`; the resource handlers live in
`engine/providers/<kind>.py`: `gcp` (access/identity broker: service_accounts +
act_as + wif) and `kubernetes` (tenancy/identity + exposure infra). See ADR-003.

Plan-first and idempotent: every handler describes-then-creates / add-binding, so
re-runs converge and never duplicate. Dry-run prints an ACCURATE plan (existence is
checked even in dry-run — only mutations are withheld) and changes nothing.

  python3 engine/provision.py <key>                         # plan (add) all subsystems
  python3 engine/provision.py <key> --apply                 # apply (add)
  python3 engine/provision.py <key> --only wif              # one subsystem
  python3 engine/provision.py <key> --prune                # plan removals (subtractive)
  python3 engine/provision.py <key> --retire               # plan deletion of `retire: true` SAs
  python3 engine/provision.py <key> --config-root /path     # configs live elsewhere (see below)

`<key>` is a folder under `<config-root>/projects/`. **--config-root** decouples the
engine (this repo) from the CONFIGS (the caller's repo): it defaults to
$PROVISION_CONFIG_ROOT or the current directory, so when this engine is consumed as a
composite action the caller's checked-out workspace supplies `projects/<key>/config.yaml`
while the engine code lives at $GITHUB_ACTION_PATH. Run in-repo (configs under ./projects)
and it just works with the default.

Auth: in CI the workflow authenticates via WIF as the provisioner SA before this runs;
locally it uses your active gcloud account.
"""
import argparse
import importlib
import os
import sys

try:
    import yaml
except ImportError:
    sys.exit("PyYAML required: pip install pyyaml")

import core

# kind → provider module name (ADR-003 §5). Order is topological: gcp before kubernetes, so a
# KSA's Workload-Identity reference to a GCP SA resolves. A module is imported only when a config has
# a target of its kind: a fault in one provider cannot stop a run that does not use it.
PROVIDERS = {"gcp": "providers.gcp", "kubernetes": "providers.kubernetes"}


def load_providers(targets):
    """{kind: module} for the kinds these targets use. All of them are resolved before any target runs.
    An entry of PROVIDERS that is not a name is used as it is (the tests put stubs there)."""
    loaded = {}
    for target in targets:
        kind = target["kind"]
        if kind not in PROVIDERS:
            sys.exit(f"unknown target kind {kind!r}; known kinds: {', '.join(PROVIDERS)}")
        entry = PROVIDERS[kind]
        loaded[kind] = importlib.import_module(entry) if isinstance(entry, str) else entry
    return loaded


def check_only(only, prune, providers):
    """--only must name a subsystem of a provider this config uses: add or prune by mode, or one that
    runs only when named."""
    valid = set()
    for p in providers.values():
        valid |= set(p.PRUNERS if prune else p.HANDLERS) | set(getattr(p, "NAMED_ONLY", {}))
    if only not in valid:
        sys.exit(f"--only {only!r} invalid for {'prune' if prune else 'add'} mode of this config "
                 f"(target kinds: {', '.join(providers)}); choose from {sorted(valid)}")


def targets_of(cfg):
    """The provider targets for a config. A config with explicit `targets:` is used as-is;
    a bare/legacy config (no `targets:`) auto-wraps to a single `kind: gcp` target that IS
    the whole config — so the three existing access-broker configs are unchanged (ADR-003
    §5, backwards-compatible)."""
    targets = cfg.get("targets")
    if targets:
        return [{**t, "kind": t.get("kind", "gcp")} for t in targets]
    return [{**cfg, "kind": "gcp"}]


def config_root():
    """Root that holds `projects/<key>/config.yaml`. Decouples the engine (this repo) from
    the CONFIGS (the caller's repo): $PROVISION_CONFIG_ROOT, else the current directory. As
    a composite action the caller's workspace supplies the configs while the engine code
    lives at $GITHUB_ACTION_PATH; run in-repo and the default (cwd) just works.

    The implementation lives in `core` so providers can reach it without importing this
    module (which imports them). Kept here as the CLI's name for the same thing."""
    return core.config_root()


def _retire_all(project_key, targets, providers, mode):
    """Retire mode, ALL-OR-NOTHING ACROSS TARGETS: validate and check every target's retire set
    first (reads only), and delete only if no target is blocked. A provider without RETIRERS is
    skipped before preflight, so no add handler or pruner can run under --retire."""
    checked, blocked = [], []
    for target in targets:
        provider = providers[target["kind"]]
        if not getattr(provider, "RETIRERS", None):
            continue
        validate = getattr(provider, "validate", None)
        if validate:
            validate(target)
        ctx = provider.context(target)
        print(f"{provider.label(project_key, target, ctx)}   mode: {mode}")
        if not provider.preflight(ctx):
            sys.exit(f"cannot access {target['kind']} target ({ctx}) — check auth/permissions")
        for name in provider.RETIRE_CHECKS:
            print()
            plan, why = provider.RETIRE_CHECKS[name](target, ctx)
            blocked += why
            checked.append((provider, name, plan, ctx))
    if blocked:
        sys.exit("retire refused, nothing deleted (checked every target first): " + "; ".join(blocked))
    for provider, name, plan, ctx in checked:
        provider.RETIRE_DELETES[name](plan, ctx)


def run(project_key, apply=False, only=None, prune=False, retire=False):
    core.DRY = not apply
    core.MUTATIONS = 0
    core.STRAY = []
    cfg_path = os.path.join(config_root(), "projects", project_key, "config.yaml")
    if not os.path.exists(cfg_path):
        sys.exit(f"no config at {cfg_path}")
    with open(cfg_path) as fh:
        cfg = yaml.safe_load(fh)

    if cfg.get("targets") and "account_set_roles" in (cfg.get("project") or {}):
        sys.exit("project.account_set_roles is set at the top of a config with targets:, where it is not "
                 "read. Set it under project: of each target.")

    if cfg.get("targets") and "accounts" in (cfg.get("project") or {}):
        # Read nowhere: each target carries its own `project:`. Ignoring it would leave a marked
        # account to --retire, so refuse it before any target and any gcloud call.
        sys.exit("project.accounts is set at the top of a config with targets:, where it is not "
                 "read. Set it under project: of each target.")

    mode = ("PRUNE " if prune else "RETIRE " if retire else "") + ("APPLY" if apply else "DRY-RUN")
    targets = targets_of(cfg)
    providers = load_providers(targets)
    if only and not retire:
        check_only(only, prune, providers)
    if retire:
        _retire_all(project_key, targets, providers, mode)
    for target in ([] if retire else targets):
        provider = providers[target["kind"]]
        validate = getattr(provider, "validate", None)
        if validate:
            validate(target)
        ctx = provider.context(target)
        registry = provider.PRUNERS if prune else provider.HANDLERS
        print(f"{provider.label(project_key, target, ctx)}   mode: {mode}")
        if not provider.preflight(ctx):
            sys.exit(f"cannot access {target['kind']} target ({ctx}) — check auth/permissions")
        # --only names one subsystem; run it only on targets whose provider has it.
        named = getattr(provider, "NAMED_ONLY", {}) if only else {}
        for name in ([only] if only else list(registry)):
            table = named if name in named else registry
            if name not in table:
                continue
            print()
            table[name](target, ctx)

    # The trailer is DERIVED from what was actually reported, never asserted independently:
    # a fixed string here can contradict the plan above it, and a reader who trusts the
    # summary over the body then draws the opposite conclusion (see DECISIONS 2026-09-05).
    n = core.MUTATIONS
    noun = "removal" if prune else "deletion" if retire else "change"
    count = f"no {noun}s" if n == 0 else f"{n} {noun}" + ("" if n == 1 else "s")
    verb = "planned" if core.DRY else "applied"
    word = "prune" if prune else "retire" if retire else None
    if core.DRY:
        label = f"{word} dry-run" if word else "dry-run"
    else:
        label = word or "apply"
    print(f"\n{label} complete — {count} {verb}.")
    if prune and core.STRAY:
        # Roles the provisioner cannot remove (IP3): listed above, not counted, but never a clean run.
        sys.exit(f"prune found {len(core.STRAY)} stray role(s) the provisioner cannot remove — "
                 "a human removes them: " + "; ".join(core.STRAY))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("--apply", action="store_true", help="apply changes (default: dry-run)")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--retire", action="store_true",
                      help="the ONLY deleting mode: delete service accounts marked `retire: true` "
                           "that are live and hold zero project roles (nothing if any marked SA fails); "
                           "runs no add handler or pruner; --only is not valid with it")
    mode.add_argument("--prune", action="store_true",
                    help="subtractive: REMOVE bindings/objects config no longer declares "
                         "(gcp: role bindings; kubernetes: managed netpol/rbac/ksa — never a namespace)")
    ap.add_argument("--only", help="single subsystem/pruner of a provider this config uses "
                    "(a name it does not have is refused with the list of valid ones)")
    ap.add_argument("--config-root", help="root holding projects/<key>/config.yaml "
                    "(default: $PROVISION_CONFIG_ROOT or cwd)")
    args = ap.parse_args()
    if args.config_root:
        os.environ["PROVISION_CONFIG_ROOT"] = args.config_root
    if args.retire and args.only:
        ap.error("--only is invalid in retire mode (it runs exactly the retire pass)")
    run(args.project, apply=args.apply, only=args.only, prune=args.prune, retire=args.retire)


if __name__ == "__main__":
    main()
