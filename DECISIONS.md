# Decisions — infra-provisioning-template

The WHY log for this repo. Commit messages say *what* changed; this says *why*, and what
the alternatives were. Newest first.

## Index

53 entries. Newest first.

- [2026-12-31 — A provider is loaded only when a config uses it](#2026-12-31--a-provider-is-loaded-only-when-a-config-uses-it)
- `2026-12-31` — [zizmor replaces our own action-pin check](#2026-12-31--zizmor-replaces-our-own-action-pin-check)
- [2026-12-29 — Review fixes: check names before the first write, and check the derived deployer before a hand-over](#2026-12-29--review-fixes-check-names-before-the-first-write-and-check-the-derived-deployer-before-a-hand-over)
- [2026-12-29 — A baseline KMS key names the accounts that use it (used_by)](#2026-12-29--a-baseline-kms-key-names-the-accounts-that-use-it-used_by)
- [2026-12-29 — Prune removes project roles of project-made accounts; a dry run's audit leaves out what the same run removes](#2026-12-29--prune-removes-project-roles-of-project-made-accounts-a-dry-runs-audit-leaves-out-what-the-same-run-removes)
- [2026-12-29 — The engine writes the project-owned marker once, on a hand-over](#2026-12-29--the-engine-writes-the-project-owned-marker-once-on-a-hand-over)
- [2026-12-29 — A read-only audit of Cloud Run job access lists that runs only when named](#2026-12-29--a-read-only-audit-of-cloud-run-job-access-lists-that-runs-only-when-named)
- [2026-12-29 — A role for every service account of a project (account_set_roles)](#2026-12-29--a-role-for-every-service-account-of-a-project-account_set_roles)
- `2026-12-17` — [A missing service account reads as missing (v1.19.1)](#2026-12-17--a-missing-service-account-reads-as-missing-v1191)
- [2026-12-16 — Project-owned accounts: the opt-in, audits that state what they skip, principals planned from empty, a repository-only writer (spec for v1.19.0)](#2026-12-16--project-owned-accounts-the-opt-in-audits-that-state-what-they-skip-principals-planned-from-empty-a-repository-only-writer-spec-for-v1190)
- [2026-12-14 — Pre-push keeps only fast publish checks; suites run in CI; local secret scan](#2026-12-14--pre-push-keeps-only-fast-publish-checks-suites-run-in-ci-local-secret-scan)
- [2026-12-11 — Every pip install is hash-locked](#2026-12-11--every-pip-install-is-hash-locked)
- [2026-12-09 — Registry readers are derived from the consumer's config (image_consumers), with a Policy Troubleshooter read-back](#2026-12-09--registry-readers-are-derived-from-the-consumers-config-image_consumers-with-a-policy-troubleshooter-read-back)
- [2026-12-09 — prune foreign_members lists repositories as json(name): value(name) prints the short name (RCA)](#2026-12-09--prune-foreign_members-lists-repositories-as-jsonname-valuename-prints-the-short-name-rca)
- [2026-12-09 — Anchor scripts: gcloud | grep -q under pipefail read a bound role as absent (SIGPIPE race)](#2026-12-09--anchor-scripts-gcloud--grep--q-under-pipefail-read-a-bound-role-as-absent-sigpipe-race)
- [2026-12-08 — A foreign member may be granted on named Artifact Registry repositories (resource_roles); prune scans every repository](#2026-12-08--a-foreign-member-may-be-granted-on-named-artifact-registry-repositories-resource_roles-prune-scans-every-repository)
- [2026-12-08 — A just-deleted `retire: true` SA is detected from the SA list, not its policy read (v1.15.1)](#2026-12-08--a-just-deleted-retire-true-sa-is-detected-from-the-sa-list-not-its-policy-read-v1151)
- [2026-12-07 — A bind that races the creation of its service account is retried (90 s, this-run SAs only)](#2026-12-07--a-bind-that-races-the-creation-of-its-service-account-is-retried-90-s-this-run-sas-only)
- [2026-12-07 — SA audit guards fail only when a declared SA was proven live this run](#2026-12-07--sa-audit-guards-fail-only-when-a-declared-sa-was-proven-live-this-run)
- [2026-12-05 — baseline KMS rotation is set at create (ADR-016, owner 2026-12-05)](#2026-12-05--baseline-kms-rotation-is-set-at-create-adr-016-owner-2026-12-05)
- [2026-12-05 — baseline subsystem and deployerReader grant (ADR-016, R13)](#2026-12-05--baseline-subsystem-and-deployerreader-grant-adr-016-r13)
- [2026-11-27 — Provisioner custom roles live at the provisioner's reach ({scope}), not in every project](#2026-11-27--provisioner-custom-roles-live-at-the-provisioners-reach-scope-not-in-every-project)
- [2026-11-27 — foreign_members: a project role for another project's service account](#2026-11-27--foreign_members-a-project-role-for-another-projects-service-account)
- [2026-11-23 — A laptop pre-push check refuses consumer names](#2026-11-23--a-laptop-pre-push-check-refuses-consumer-names)
- [2026-11-23 — This public repo names no consumer project, person or org id](#2026-11-23--this-public-repo-names-no-consumer-project-person-or-org-id)
- [2026-11-20 — resource_roles gains run_jobs and cloudtasks_queues; jgdResourceIamAdmin grows to twelve permissions and jgdQueueIamAdmin is added](#2026-11-20--resource_roles-gains-run_jobs-and-cloudtasks_queues-jgdresourceiamadmin-grows-to-twelve-permissions-and-jgdqueueiamadmin-is-added)
- [2026-11-16 — resource_roles gains run_services and kms_keys; jgdResourceIamAdmin custom role](#2026-11-16--resource_roles-gains-run_services-and-kms_keys-jgdresourceiamadmin-custom-role)
- [2026-11-14 — Fleet provisioner loses service-account delete: jgdFleetSaAdmin replaces iam.serviceAccountAdmin](#2026-11-14--fleet-provisioner-loses-service-account-delete-jgdfleetsaadmin-replaces-iamserviceaccountadmin)
- [2026-11-14 — prune_wif owns workloadIdentityUser; human_managed_roles are declared, never granted](#2026-11-14--prune_wif-owns-workloadidentityuser-human_managed_roles-are-declared-never-granted)
- [2026-11-13 — SA retirement: `retire: true`, a `--retire` deleter mode, orphan and stray-role detection](#2026-11-13--sa-retirement-retire-true-a---retire-deleter-mode-orphan-and-stray-role-detection)
- [2026-10-21 — Dry-run verifies a custom role exists before planning its binding](#2026-10-21--dry-run-verifies-a-custom-role-exists-before-planning-its-binding)
- [2026-10-20 — secret_audit: detect-only audit of the policy of each <d>-env secret](#2026-10-20--secret_audit-detect-only-audit-of-the-policy-of-each-d-env-secret)
- [2026-10-20 — service_agents: declare a Google service agent's role on a runtime SA (phase 1, declare-only)](#2026-10-20--service_agents-declare-a-google-service-agents-role-on-a-runtime-sa-phase-1-declare-only)
- [2026-10-20 — deployed_by hardening: deployer must exist, own-deployer only, prune-safe](#2026-10-20--deployed_by-hardening-deployer-must-exist-own-deployer-only-prune-safe)
- [2026-10-20 — One writer per SA policy: sa_audit loses the same-org allowance, new deployed_by key](#2026-10-20--one-writer-per-sa-policy-sa_audit-loses-the-same-org-allowance-new-deployed_by-key)
- [2026-10-20 — sa_audit is role-aware and runs on every Provision run](#2026-10-20--sa_audit-is-role-aware-and-runs-on-every-provision-run)
- [2026-10-20 — `wif_subjects` (environment-scoped WIF link) and `sa_audit` (detect-only SA policy audit under `--prune`)](#2026-10-20--wif_subjects-environment-scoped-wif-link-and-sa_audit-detect-only-sa-policy-audit-under---prune)
- [2026-10-19 — Local gate == CI: make ci, ci.yml calls the same targets, pre-push hook](#2026-10-19--local-gate--ci-make-ci-ciyml-calls-the-same-targets-pre-push-hook)
- [2026-10-19 — CI pins actionlint and shellcheck](#2026-10-19--ci-pins-actionlint-and-shellcheck)
- [2026-09-23 — `v1.7.0` cut on `a016dda`: capability expansion, a minor](#2026-09-23--v170-cut-on-a016dda-capability-expansion-a-minor)
- [2026-09-18 — `capability:<name>`: a friendly name for a set of roles, defined next to the configs](#2026-09-18--capabilityname-a-friendly-name-for-a-set-of-roles-defined-next-to-the-configs)
- [2026-09-06 — `v1` had been stranded on v1.3.0 for three releases; moved, and the release step given a verify command](#2026-09-06--v1-had-been-stranded-on-v130-for-three-releases-moved-and-the-release-step-given-a-verify-command)
- [2026-09-06 — `principals`: a human/group member on one service account, guarded by a file rather than by IAM](#2026-09-06--principals-a-humangroup-member-on-one-service-account-guarded-by-a-file-rather-than-by-iam)
- [2026-09-05 — RCA: the run trailer was a fixed string, so it contradicted the plan above it](#2026-09-05--rca-the-run-trailer-was-a-fixed-string-so-it-contradicted-the-plan-above-it)
- [2026-08-24 — `resource_roles` grows pub/sub and Artifact Registry kinds](#2026-08-24--resource_roles-grows-pubsub-and-artifact-registry-kinds)
- [2026-08-24 — RCA: the engine test runner sat mid-file, so 20 of 37 tests never ran](#2026-08-24--rca-the-engine-test-runner-sat-mid-file-so-20-of-37-tests-never-ran)
- [2026-08-23 — RCA: a dry-run anchor printed `+`, so it read as if it had changed something](#2026-08-23--rca-a-dry-run-anchor-printed--so-it-read-as-if-it-had-changed-something)
- [2026-08-23 — the provisioner gets a custom role for secret IAM, because `projectIamAdmin` stops at the project](#2026-08-23--the-provisioner-gets-a-custom-role-for-secret-iam-because-projectiamadmin-stops-at-the-project)
- [2026-08-23 — RCA: `prune_resource_roles` planned to tear down every `act_as` grant](#2026-08-23--rca-prune_resource_roles-planned-to-tear-down-every-act_as-grant)
- [2026-08-23 — `resource_roles`: bind a role on one resource, because project scope was the only scope](#2026-08-23--resource_roles-bind-a-role-on-one-resource-because-project-scope-was-the-only-scope)
- [2026-08-21 — caller inputs move to `env:`; CI grows actionlint and lints `action.yml` itself](#2026-08-21--caller-inputs-move-to-env-ci-grows-actionlint-and-lints-actionyml-itself)
- [2026-08-20 — SHA-pin this repo's own actions and enforce it in CI](#2026-08-20--sha-pin-this-repos-own-actions-and-enforce-it-in-ci)
- [2026-08-20 — port the two mutation-path engine fixes from the consumer; release v1.0.1](#2026-08-20--port-the-two-mutation-path-engine-fixes-from-the-consumer-release-v101)

## 2026-12-31 — A provider is loaded only when a config uses it

What: `provision.py` maps a target `kind` to a module name and imports it only when the config has a target of that kind. `--only` is checked after the config is read, against the providers that config loaded. All target kinds are resolved before any target runs.

Why: both providers were imported on every run, so a fault in one stopped every run of every config, also configs that never use it.

Visible changes: `--only ksa` on a config with no Kubernetes target is refused instead of doing nothing (the same holds for any name the loaded providers do not have). A refused `--only` now exits 1, not 2, and `--help` no longer lists the names; the refusal does. An unknown `kind` gives a message instead of a `KeyError`, and no earlier target has run by then.

For a repo whose tests import `provision`: `ALL_HANDLERS`, `ALL_PRUNERS` and `ALL_NAMED_ONLY` are gone and `PROVIDERS` holds module names; use `load_providers([{"kind": "gcp"}])["gcp"]`. The action's inputs did not change.

Rejected: keeping a second, hand-written list of the names in `provision.py` for the early check and the help text; it would drift from the providers.

## 2026-12-31 — zizmor replaces our own action-pin check

What: removed `scripts/check_pinned_actions.py`, `make pinned` and its two tests. zizmor (`make zizmor`, policy `zizmor.yml`, version 1.31.1, checksummed in ci.yml) now rejects unpinned actions in `.github/workflows` and `action.yml`. The required CI job keeps the name `third-party actions are SHA-pinned`, so branch protection is unchanged.

Why: an established tool does the same check and more; less code of our own to maintain.

Evidence: a planted `uses: actions/checkout@v4` in a scratch copy of ci.yml and of action.yml each made `make zizmor` fail (unpinned-uses); without it, green. The first run also found four checkouts keeping credentials and one `${{ inputs.project }}` expanded into a run block in provision.yml; both are fixed.

To bring it back: the commit before this removal, a2b3dfb.

## 2026-12-29 — Review fixes: check names before the first write, and check the derived deployer before a hand-over

**Symptom** (found in review, before any release). A hand-over could mark a shared account named in `deployed_by`; a missing hand-over account or unknown `used_by` name stopped a run after it had already written; a key whose last name was removed was never looked at.

**Root cause.** The `deployed_by` shape rule ran in `act_as`, after `service_accounts` had written; existence checks sat next to each write; the holder check looped over keys with `used_by` only.

**Why it was not caught.** Each step was tested alone, not a whole run with a bad entry, and no test removed a name completely.

**Fix.** `validate` applies the deployer rule; `preflight` checks hand-over accounts and `used_by` names (no new read for a config without either); every baseline key is checked while any key carries `used_by`. The top-level `account_set_roles` beside `targets:` is refused.

**Prevention.** Tests run `provision.run` and assert zero mutating calls for each refusal. Known limit: after the last `used_by` in a config is removed, nothing is read.

## 2026-12-29 — A baseline KMS key names the accounts that use it (used_by)

**Context.** An account that uses a key had to be declared here with `resource_roles.kms_keys`, which an account the project makes itself is not.

**Decision.** `used_by` on the key binds the encrypt and decrypt role, in the `resource_roles` step: `baseline` runs before a declared account exists. The pruner counts the line as declared. It only adds; a holder nothing names is a warning.

**Alternative rejected.** A pruner for this one line: a person removes it.

## 2026-12-29 — Prune removes project roles of project-made accounts; a dry run's audit leaves out what the same run removes

**Context.** A project-made account may hold no project role, but the engine could only report one, so a person had to remove it by hand.

**Decision.** `--prune service_accounts` removes the direct, unconditional, grantable roles of project-made accounts. The audit of the same dry run does not count a removal that run planned, and lists it, so the dry run does not fail on what its own apply fixes.

**Changes.** The 2026-12-16 entry made such a role a finding only.

## 2026-12-29 — The engine writes the project-owned marker once, on a hand-over

**Context.** A project that takes over its accounts has its own automation accept only marked accounts. The accounts that already exist carry no mark.

**Decision.** `handover` on an entry makes this engine write the mark plus the register's text, exactly: no provenance suffix and no clipping, because both sides must compare the same bytes. It never creates an account. A marked account whose entry lost the key stops the run, so a hand-over is not undone by deleting a line.

**Supersedes.** The 2026-12-16 entry, where only the project's own automation wrote the marker.

## 2026-12-29 — A read-only audit of Cloud Run job access lists that runs only when named

**Context.** A Job's access list says who may start it, and nothing read it. The provisioner may read and write one Job's list but may not list Jobs, and `sa_audit` runs on every Provision run, applies included.

**Decision.** `--only job_audit` is a third registry, `NAMED_ONLY`: never part of a run of everything, so it runs under an identity that can list Jobs. An API that is off is recognised from the enabled-API list, with an empty list as a failed read, not from gcloud's error text. A list that a region did not answer fails the run (gcloud only warns and exits 0).

**Alternative rejected.** Adding it to `sa_audit`: every apply would fail on the missing list permission.

## 2026-12-29 — A role for every service account of a project (account_set_roles)

**Context.** Some project roles (the telemetry ones) are wanted on every service account of a project, including accounts the project's own automation makes, which this config does not declare.

**Decision.** `project.account_set_roles` binds a role on the project's service-account set. It has its own allow-list file in the config root, and each role must also be grantable so the provisioner can take it back. It lives inside the `service_accounts` handler and pruner: no new handler name, so a consumer's fixed `--only` list stays right. A config without the key makes the same reads and writes as before.

**Supersedes.** The 2026-12-16 entry's "every grant to an account set is a finding" now holds for undeclared sets only: another project's set, a conditional binding and an unlisted role stay findings.

**Alternative rejected.** Listing the roles on each account: it needs a devops change for every new service.

## 2026-12-17 — A missing service account reads as missing (v1.19.1)

**Symptom.** The first dry-run of a new project stopped partway with `PERMISSION_DENIED ... (or it may not exist)` on an account it was about to create.

**Root cause.** For an account that does not exist, `describe` and `get-iam-policy` answer NOT_FOUND or PERMISSION_DENIED at random, about half each, for the project Owner too (measured 2026-12-17, read-only). The entry of 2026-12-08 said a never-created account always gives NOT_FOUND: that was wrong. A live account answered correctly in all 14 reads measured, and `service-accounts list` was steady. The engine stops on a denied read, so a run with several new accounts almost never finished.

**Decision.** A denied read of ONE service account is settled by the account list of its project (`sa_gout`; the rule is in the README). In the list: a real permission fault, stop. Not in a list that holds others: missing. An empty list is no evidence, so the read is asked again, 10 times at most. An account created in this run is never read as missing on a DENIED answer: the list is not used for it, the read is asked again on the bind-retry schedule (90 s), and the first answer that is not denied is used. A NOT_FOUND among them reads as missing, as it did before; `_describe_created` and the bind retry add their own waits, so the total can be longer than 90 s. We chose to correct the text rather than make the code ignore NOT_FOUND for created accounts, because those two places already own that wait.

**This reverses the 2026-12-08 rule** that a declared account that vanishes stays fail-loud (and the same sentence in the v1.19.0 spec and the correction of 2026-12-17, now marked superseded). A declared, not-retired account that is gone and whose read is denied used to stop `--prune` and `sa_audit`; it now reads as missing. Effect: both go on, as they already did when the answer was NOT_FOUND. Only `sa_audit` prints `no readable policy (SA absent?)`; `--prune --only act_as`, `wif` or `service_accounts` says nothing about the account, and a dry-run shows `would create`. The audit does not turn it into a finding in this release (a maintainer's choice, not put to the owner); it is open in `TODO.md`. Measured by the reviewer, 60 stubbed runs each with one declared account deleted by hand: `--prune --only sa_audit` stopped 42 of 60 before and 0 of 60 now. The next apply makes the account again, as a new identity with none of the old roles.

**Known limit.** On an empty list, ten denied answers in a row stop a good run (about 6 of 400 stubbed dry-runs at 29 reads each); a re-run clears it. A list call that fails with NOT_FOUND is not an empty list: the run stops showing both errors.

**Alternative rejected.** PERMISSION_DENIED as a general "absent" text: it would hide real permission faults on every other read.

**Why it was not caught.** The test stubs always answered NOT_FOUND for a missing account, because the entry of 2026-12-08 said so.

**Prevention.** A dry-run test with several missing accounts and both answers mixed must give the same plan as NOT_FOUND alone.

## 2026-12-16 — Project-owned accounts: the opt-in, audits that state what they skip, principals planned from empty, a repository-only writer (spec for v1.19.0)

**Status: built, released in v1.19.0.** Nothing here existed in v1.18.0. This entry was the spec the builder implemented, test first. Code references are to `engine/providers/gcp.py` as of v1.18.0.

**Why.** Some projects let this engine do the one-time setup only: APIs, the login pool, and a few top-level accounts. The project's own automation (run as a `repo-admin` account) then creates its service accounts, says who may act as them, and writes the policy of each `<d>-env` secret. v1.18.0 does not fit that split in four places:
- a from-empty dry-run stops at `principals`;
- every project-made account reads as an orphan;
- the secret audit examines nothing and does not say why;
- a staging pipeline cannot be allowed to push to a registry held in another project.

**Off means today.** Without the `project.accounts` key, items 2 and 3 print, write and exit exactly as v1.18.0 does (item 7, the duplicate check in the role file, applies to everyone). One line differs, for an account no current caller has: a marked one (item 2) is an orphan today and stays one, with a hint added. Items 1 and 4 have no switch. Item 1 changes only a dry-run that exits today; item 4 accepts only a config that is refused today.

### 1. `principals` plans a binding on an account the same run will create

Today `ensure_principals` exits when the target account is absent (`:1062-1068`), in dry-run too, so a from-empty dry-run never reaches `foreign_members` or `wif`. An account counts as **declared here** when it is listed under `service_accounts:` of the same config without `retire: true`.

| Target account | Dry-run | Apply |
|---|---|---|
| live, role held | `✓` line, as today | same |
| live, role not held | `~ would` line, as today | binds, as today |
| absent, declared here | **new:** one `~ would` line per role, counted as a planned change; go on to the next principal | as today: `service_accounts` has just created it, so the describe waits for it (up to 90 s), then binds; still absent = exit 1 |
| absent, not declared here | exits 1, today's message | exits 1, today's message |

The new line is the one a live, unbound account gets today:

```
  ~ would   bind roles/iam.serviceAccountTokenCreator on service account log-reader → user:someone@example.com
```

- The policy of an absent account is not read.
- The exit message is unchanged: `principals: service account 'x' does not exist in <project>. Declare it under ...`.
- `--only principals --apply` on an empty project still exits, because that run creates no account. Its dry-run prints `~ would`: run the full apply.
- `--prune principals` is unchanged.
- Not changed: `resource_roles.service_accounts` naming an absent account still exits. No known config needs it from empty.

### 2. The opt-in: `accounts: project-owned`

```yaml
project:
  gcp_id: my-project-staging
  accounts: project-owned        # default: key absent = this config declares every account
```

**Validation** runs in `validate()`, so every mode refuses a bad config before its first gcloud call: dry-run, apply, `--only`, `--prune`, `--retire`. Each case exits 1:

| Config | Message |
|---|---|
| any value but the exact string `project-owned` (an empty value and `true` included) | `project.accounts must be 'project-owned', or leave the key out, got <value!r>` |
| in the mode, an account with a `deployed_by` key | `project.accounts is project-owned: service account '<name>' carries deployed_by. The project writes who may act as its accounts; drop the key.` |
| in the mode, a declared `description` starting with `[project-owned]`, after leading white space is stripped | `project.accounts is project-owned: service account '<name>': its description may not start with '[project-owned]', which marks accounts the project makes` |
| in the mode, a declared `description` that is not a string | `project.accounts is project-owned: service account '<name>': its description must be a string, got <value!r>` |
| in the mode, a target in an `act_as` list, a `resource_roles.service_accounts` key, or a `principals` entry's `resource_roles.service_accounts` key, that is not declared under `service_accounts:` of this config without `retire: true` | `project.accounts is project-owned: <section> names service account '<target>', which this config does not declare. One writer per policy: the project writes the policy of the accounts it makes; drop the line, or declare the account here.` where `<section>` is `service account '<name>' act_as`, `service account '<name>' resource_roles.service_accounts`, or `principals (<member>) resource_roles.service_accounts` |
| in the mode, `resource_roles.secrets` of a declared account names a secret ending `-env` | `project.accounts is project-owned: service account '<name>' resource_roles.secrets names secret '<secret>'. The project writes the policy of each <d>-env secret (one writer per policy); drop the line.` |
| in the mode, `resource_roles`, its `service_accounts` or its `secrets` (of an account, or of a `principals` entry) is a list or any other value that is not a mapping | `project.accounts is project-owned: <section> must be a mapping, got <value!r>` where `<section>` is `service account '<name>' resource_roles`, `... resource_roles.service_accounts`, `... resource_roles.secrets`, or `principals (<member>) resource_roles` / `resource_roles.service_accounts` |
| a config with `targets:` that also sets `project.accounts` at its top | `project.accounts is set at the top of a config with targets:, where it is not read. Set it under project: of each target.` (a key that is ignored without a word could leave a marked account to `--retire`) |

The last row is checked by `provision.run` before any target and before any gcloud call, in every mode. A config without `targets:` is unchanged.

A config that declares both accounts and writes `act_as: [pubsub-push]` on one of them still passes.

**Order:** `validate()` calls `validate_retired` first, then these checks, in the order of the table (every `deployed_by` first, then every description, then the targets, then the `-env` secrets; a section that is not a mapping is refused where it is first read).

**A leftover tombstone.** In the mode, an entry with `retire: true` whose account is live AND marked stops the run before any write of that target, in dry-run, apply, `--prune` and `--retire` ("before any write" holds per target: with several `targets:`, a target before it has already written when a later one stops; `--retire` checks every target before it deletes anything): the project has made this name again, and the retired entry would let prune remove its login link and act-as line and `--retire` delete it. Exit 1: `project.accounts is project-owned: service account '<name>' is retire: true, but a live account of that name is marked [project-owned]: the project has made this name again. Delete the retired entry from the config.` This needs the live list, so it runs in the preflight of the target, after the reachability read and before the first handler. It makes no read when the config has no retired entry. **An empty list is no evidence** (as in `_retired_and_unlisted`): when the list comes back empty and an entry is retired, the check reads each retired account with `iam service-accounts describe` (`--format=value(description)`, the description alone: with a second column a blank display name puts a tab first, `core.read` strips it, and the description reads as the display name) and judges the marker from that description; an answer of `''` (not found) is not marked, and a denied read exits, as everywhere else. Without this, an empty answer would read as "nothing is marked" and `--retire --apply` would delete the live account.

`deployed_by` is refused because it would make a second writer, and because item 3 would leave its secret unaudited. The three target rules are refused for the same reason: they write the policy of an account the project makes. The engine does not judge account names: a rule such as "no account ending `-run`" belongs to the config repo's tests.

**Names the code must use:** `PROJECT_OWNED = "project-owned"` and `PROJECT_OWNED_MARKER = "[project-owned] "`. The config repo's tests look for the first one, to prove the pinned engine knows the mode. An older engine ignores the key silently.

**The marker.** An account is **marked** when its live description starts with exactly `[project-owned] `, one trailing space included, case-sensitive. The shared register workflows write the same prefix.

**The account audit** (`_orphan_findings`, `:2222-2251`) lists accounts with `--format=json(email,description)` instead of `value(email)`. A missing description counts as empty. Who is known and who is excluded does not change. The answer is read like this, with the mode on or off:

| Answer | Meaning |
|---|---|
| `''` (what `gout` returns for "Listed 0 items", `:47-55`) or `[]` | an empty list, never a parse failure. As today: `listed 0` if no declared account is live, else the "came back EMPTY" exit |
| a JSON list | the accounts |
| anything else: text that is not JSON, JSON that is not a list, or a list with an entry that is not an object or has no `email` | exits 1: `sa_audit: the live service-account list for <project> is not JSON` |

For each account that is neither known nor excluded:

| | Marked | Not marked |
|---|---|---|
| **Mode on** | project-made: not a finding | ORPHAN |
| **Mode off** | ORPHAN, with a hint | ORPHAN, exactly as today |

Mode on, clean (names sorted):

```
  ✓ project-made (3): api-deployer, api-run, worker-run; their policies are not examined here
sa_audit: listed 13 live service account(s), 3 project-made, 0 project-role finding(s), 0 orphan(s)
sa_audit: examined 9 service account(s), 0 undeclared binding(s)
```

With none yet, the first line is `  · project-made (0)`. **Order of the lines with the mode on:** the project-made line, then one project-role line per account and role, then one ORPHAN line per orphan, then the `listed` summary.

**Project roles of a project-made account.** The register reads no project-level IAM, so this engine does. With the mode on and at least one project-made account, the audit reads the project's policy once (`projects get-iam-policy --format=json`) and reports every project-level role a project-made account holds, conditional bindings included, and every role given to a set of accounts: a member `principalSet://cloudresourcemanager.googleapis.com/projects/<number>/type/ServiceAccount` is every service account of that project, so every project-made account holds the role (the set of any project is reported, one line per role, with the member written out). A policy that cannot be read exits 1 with `sa_audit: the project policy of <project> could not be read`; it never reads as "holds none". Unreadable means: not JSON, not an object, or `bindings` missing, `null`, empty or not a list of objects (a `members` that is not a list of strings is the same). A project always has a binding, so `{}` is a read that returned nothing. No read is made when there is no project-made account. One line per account and role, sorted by email then role, same style as the ORPHAN line:

```
  ✗ project-made SA api-run@my-project-staging.iam.gserviceaccount.com holds project role roles/editor, which no config grants: remove it; a project-made account may hold no project role
::warning::sa_audit project-made SA api-run@my-project-staging.iam.gserviceaccount.com holds project role roles/editor, which no config grants: remove it; a project-made account may hold no project role
```

The text does not say "declare the account here": a declared account is written by this engine, and its next apply would overwrite the description and lose the marker, so the account would have two writers. For a set the line reads `project-made SA principalSet://cloudresourcemanager.googleapis.com/projects/<number>/type/ServiceAccount holds project role <role>, which no config grants: remove it; a project-made account may hold no project role`.

It is a finding of the same weight as an ORPHAN: printed in dry-run and apply, never failing them; it fails `--prune`, which removes nothing. The summary counts these lines (`N project-role finding(s)`), also when it is 0. The prefix of the finding is `project-made SA`.

Mode on, not marked:

```
  ✗ ORPHAN stray: live but not declared, not retire: true, not marked [project-owned]
::warning::sa_audit orphan SA stray (declare it, or mark it retire: true)
```

Mode off, marked:

```
  ✗ ORPHAN api-run: live but not declared, not retire: true, not in any deployed_by; marked [project-owned], but this config does not set project.accounts: project-owned
::warning::sa_audit orphan SA api-run (marked [project-owned]: set project.accounts: project-owned if the project makes its own accounts; do not declare it here)
```

Every orphan finding keeps the prefix `orphan SA`, because the summary and the prune failure sort findings by it (`:2255`, `:2290`).

**Dry-run and apply** print the same lines, and a finding never fails either: the audit only reads. Under `--prune` an ORPHAN fails the run as today, and so does a project-role finding; a project-made account as such never does.

**What the counts mean.** `listed` = every live account of the project, Google's own included. `examined` = declared accounts whose policy was read. `project-made` = marked accounts, recognised by name and description only. This engine reads what a project-made account HOLDS on the project (the project-role lines above), not who may act as it. In place of that, the project runs its four register workflows every week in report-only mode: accounts, login links, who may act and deploy, secrets. Each fails on a line the register does not explain. So such a line shows within a week, not at the next run of this engine.

**Known limits.**
- The project-role check reads the policy of the project only. A role given through a `group:` member, at folder or organization level, or on a resource, is not read.
- `resource_roles.secrets` of a declared account may not name a secret ending `-env` (refused by `validate()`), because the project writes those policies; the register's weekly secrets report is what shows any other secret binding.
- The `repo-admin` account may edit descriptions, so it could mark a rogue account. The weekly report of the register's account workflow names every marked account missing from the register.
- If a marked account is later declared here, the next apply overwrites its description and the marker is gone. One account has one owner.
- `image_consumers` derives readers from `deployed_by` and `act_as` on `<d>-run` accounts. A consumer in this mode declares none, so only its Cloud Run agent is derived. Any other account that rolls a service there needs its own `foreign_members` line.
- A derived identity cannot also get a hand-written writer line (item 4): a hand-written entry for a derived member exits "drop the hand-written entry". Item 4 cannot give a writer to an identity that `image_consumers` derives.
- A writer line deleted from `foreign_members` without `revoke: true` stays live on the repository, and prune prints clean, because it touches only declared members. Withdraw it with `revoke: true`.

### 3. The secret audit says it was skipped

The expected policy of each `<d>-env` secret comes from `deployed_by` (`:2308-2319`). In the mode there is none, and "examined 0" alone would read like a clean result. The weekly report-only run of the project's secrets workflow takes over this check. With the mode on, the audit makes no gcloud call and prints:

```
  · skipped, project-owned: the project's own workflow writes and reports each <d>-env policy
secret_audit: examined 0 secret(s), skipped, project-owned
```

Dry-run, apply and `--prune` print the same two lines under their usual header, with no `::warning::`, and the audit passes. Mode off: unchanged.

### 4. A foreign account may push to one named repository

`bootstrap/foreign-grantable-roles.txt` gains one line and one optional word:

```
roles/artifactregistry.reader
roles/artifactregistry.writer repository-only
```

- `foreign_grantable_roles()` keeps its name and meaning: roles allowed on the whole project. It leaves `repository-only` lines out, so it still returns only the reader.
- New `foreign_repository_roles()`: it calls `foreign_grantable_roles()` and adds the `repository-only` lines. It must call it, not read the first set again: the tests patch that function (`tests/test_foreign_members.py:68-82`).
- Both functions read the file through one shared parser, so both exit on a line it cannot read.
- **Item 7 (applies with or without the mode key).** The same parser refuses a role listed twice, whatever the words: `bootstrap/foreign-grantable-roles.txt: <role> is listed twice (lines <a> and <b>)`. Without it a role listed once bare and once `repository-only` would resolve to project-wide. The file holds no duplicate today.
- `_derived_foreign_members` (`:1384`) still gets the first set: it derives readers only.
- The file's header says its roles are granted "at PROJECT level". Change that to: "Roles a config may grant to ANOTHER project's service account: on the whole project, or, for a line ending `repository-only`, only on a named Artifact Registry repository". Say there too why the writer is listed: a staging pipeline pushes to the one registry.
- Any other second word, or a third word, exits 1: `bootstrap/foreign-grantable-roles.txt: cannot read line '<line>'; write '<role>' or '<role> repository-only'`. `<line>` is the line without its `#` comment, stripped.

**What enforces "never project-wide":** `_foreign_role_list` (`:1187-1208`), in the engine, at plan time. An entry's `roles` are checked against the first set, its `resource_roles` against the second. `_declared_foreign_members` runs that check in dry-run, apply and prune, before any write of this step. **IAM does not enforce it:** the config root's `grantable-roles.txt` may list the writer for a project's own accounts, and then the provisioner's IAM condition would accept a project-wide grant. That condition does not cover a repository's policy at all. The engine still asks for the role on both lists.

```yaml
foreign_members:
  - member: serviceAccount:github-releaser@my-project-staging.iam.gserviceaccount.com
    resource_roles:
      artifact_repositories:
        asia-southeast1/backend: [artifactregistry.writer]
    reason: "staging builds each image once and pushes it to this project's registry"
```

| Case | Dry-run | Apply |
|---|---|---|
| writer on a repository, not held | `  ~ would   bind roles/artifactregistry.writer on repository asia-southeast1/backend → <member>` | `  +   bind roles/artifactregistry.writer on repository asia-southeast1/backend → <member>` |
| already held | `  ✓   repository asia-southeast1/backend: roles/artifactregistry.writer → <member>` | same |
| writer under `roles:` | exits 1, message below | same; this step writes nothing |
| repository missing | exits 1, as today | same |

Message: `foreign_members: <member> would be granted roles/artifactregistry.writer on the whole project; bootstrap/foreign-grantable-roles.txt allows it only on a named repository (resource_roles: artifact_repositories)`.

- **Prune keeps its reach.** Its two uses of the list (`:1657`, `:1700`) stay on `foreign_grantable_roles()`, so the undeclared writer binding of a consumer identity that is neither derived nor declared any more is left alone, as today. An identity that is derived or declared now loses any repository binding this config does not list, the writer included, also as today. A hand-written writer line is withdrawn like any other: replace it with `revoke: true`, then run `--prune foreign_members`.
- **What the role can do** (`gcloud iam roles describe roles/artifactregistry.writer`, read 2026-12-16): upload and download images, create tags and **move** them (`tags.update`). It has no delete on images, versions, tags or repositories; its only delete is `attachments.delete` (metadata attached to an image). So a holder cannot delete an image, but can point a tag at another one: deploy by digest.

### Tests (red first)

Named in the plan:
- `test_principals_dry_run_would_bind_for_same_config_sa`
- `test_principals_still_exits_for_undeclared_sa` (dry-run and apply)
- `test_from_empty_dry_run_runs_every_handler` (reaches `secret_audit`)
- `test_audit_counts_marked_account_as_project_made_when_opted_in`
- `test_audit_flags_marked_account_without_opt_in`
- `test_audit_flags_unmarked_account_when_opted_in`
- `test_secret_audit_reports_skipped_when_project_owned` (report and prune; no gcloud call)
- `test_foreign_writer_allowed_only_on_a_repository`

Added by this spec:
- `test_principals_apply_still_exits_when_a_declared_account_is_absent`
- `test_accounts_mode_refuses_any_other_value`
- `test_project_owned_refuses_deployed_by_and_a_marked_description`
- `test_marker_needs_the_exact_prefix` (no trailing space, other case, marker mid-text: all ORPHAN)
- `test_empty_account_list_is_empty_not_bad_json` (`''` and `[]`, mode on and off: `listed 0` when no declared account is live; today's EMPTY exit when one is)
- `test_unreadable_account_list_exits` (text that is not JSON)
- `test_project_made_account_does_not_fail_prune`
- `test_foreign_role_file_refuses_an_unknown_word`
- `test_prune_leaves_a_consumers_undeclared_writer_alone`

Added by the review (2026-12-17):
- `test_project_made_account_holding_a_project_role_is_a_finding` (report: printed, no failure; prune fails; conditional binding counted; unreadable policy exits; no read without a project-made account; summary count also at 0) in `tests/test_sa_orphans.py`
- `test_mode_refuses_a_target_that_this_config_does_not_declare` (the three sections; the passing `act_as` case) in `tests/test_sa_orphans.py`
- `test_a_live_marked_tombstone_stops_every_mode` (dry-run, apply, prune, retire; via `provision.run`) in `tests/test_sa_orphans.py`
- `test_every_mode_refuses_a_bad_accounts_key_before_any_gcloud_call` (through `provision.run`) in `tests/test_sa_orphans.py`
- `test_declared_or_retired_wins_over_the_marker` in `tests/test_sa_orphans.py`
- `test_prune_keeps_a_derived_identitys_project_wide_writer` in `tests/test_image_consumers.py`
- `test_foreign_role_file_refuses_a_duplicate_role`, and the repaired `test_derived_foreign_members_still_get_the_project_wide_set_only` (it must run the derivation) in `tests/test_foreign_members.py`
- the description checks: leading white space, a non-string description

Added by the second review (2026-12-17), all in `tests/test_sa_orphans.py`: `test_empty_account_list_does_not_hide_a_live_marked_tombstone`, `test_project_policy_shapes_that_are_not_a_policy_are_unreadable`, `test_account_set_holding_a_project_role_is_a_finding`, `test_role_finding_text_does_not_tell_the_operator_to_declare_the_account`, `test_a_project_role_shared_with_another_member_is_found`, `test_another_projects_account_of_the_same_name_is_not_reported`, `test_audit_summary_and_prune_failure_count_role_findings_apart`, `test_one_writer_check_covers_every_account`, `test_every_retired_entry_is_checked_for_a_marked_account`, `test_tombstone_stop_needs_the_mode`, `test_tombstone_check_reads_no_list_without_a_retired_entry`, `test_mode_refuses_an_env_secret_and_a_section_that_is_not_a_mapping`, `test_accounts_key_beside_targets_is_refused`. Added by the third review (same day), same file: `test_blank_display_name_does_not_hide_a_live_marked_tombstone`, `test_every_retired_entry_is_read_when_the_account_list_is_empty`, `test_the_marker_in_an_empty_list_fallback_needs_the_exact_prefix`, `test_only_a_service_account_set_is_an_account_set`, `test_a_bad_binding_after_a_good_one_is_unreadable`, `test_env_secret_rule_is_the_suffix_and_covers_every_secret`, `test_accounts_key_beside_targets_is_refused_whatever_its_value`. The guard against a real cloud CLI (fourth review, same day) is the module `tests/_no_cloud_cli.py`, which every test file imports first: `make tests` starts each file as a plain script and never loads `conftest.py`, so a guard in `conftest.py` alone was missing exactly where CI runs. `tests/test_no_real_cloud_cli.py` holds its tests and one that fails when a test file does not import it. **Stopped:** `subprocess.run`, `call`, `check_call`, `check_output` and `Popen` (also imported by name after the guard loads) with gcloud, kubectl, gsutil, bq, gh, docker, helm, terraform, aws or az, by bare name or any path, with an AssertionError before the process starts; and, through failing stubs for the same names first on PATH (`tests/stubbin/`, exit 97), `shell=True`, `os.system`, `os.popen`, `subprocess.getoutput`, `os.spawnlp`, `bash -c`, `env <cli>` and child processes that keep PATH. **Not stopped:** a program that resets PATH itself, an absolute path started through a shell or a child that resets PATH, a CLI not in the list, `Popen` imported by name before the guard loads, and the bootstrap-script tests, which start bash scripts and rely on their own stubs on PATH. `scripts/test_check_secrets.py` is outside `tests/` and not covered. The guard's own test puts marker-writing stubs first on PATH, so it is harmless when the guard is missing.

**Where the new tests go**

| File | Tests |
|---|---|
| `tests/test_engine.py` | the three on `principals`, and `test_from_empty_dry_run_runs_every_handler` |
| `tests/test_sa_orphans.py` | the account audit, the marker, the account list, and the two on `validate()` |
| `tests/test_secret_audit.py` | the secret audit |
| `tests/test_foreign_members.py` | the writer and the role file |
| `tests/test_image_consumers.py` | `test_prune_leaves_a_consumers_undeclared_writer_alone` |

**Existing tests that change**
- `test_principals_absent_target_sa_fails_loud` (`tests/test_engine.py:1339`) breaks: its config declares `log-reader`, and it expects an exit in a dry-run. Its config drops the `service_accounts` entry, so it covers the undeclared account. The declared case is the new `test_principals_dry_run_would_bind_for_same_config_sa`.
- `test_engine_foreign_list_is_seeded_with_exactly_image_read` stays green; extend it to pin `foreign_repository_roles()` to exactly the reader and the writer.

**Account-list stubs** must answer in the format the call asks for (the 2026-12-09 RCA on `value(name)`): `value(email)` is still used by `_listed_sa_emails`, so a stub may need both.

| Stub | Change |
|---|---|
| `tests/_retire_fakes.py`, `model_gout` | answers JSON when asked for JSON; it has no descriptions today and needs a way to set one |
| `tests/test_sa_orphans.py`, `test_live_declared_sa_with_unreadable_policy_and_nothing_examined_still_fails` | its list is the plain text `keeper@x\napi-run@x`; give it as JSON, or the run stops at "is not JSON" before "examined 0 service accounts" |
| `tests/test_repo_links.py` | two stubs: `_with_live_list` (`:78`), also used by `tests/test_service_agents.py`, and the local `reads` at `:430` |
| `tests/test_human_managed.py:32` | returns the bare email for every list call |
| `tests/test_wif_prune.py:46`, `tests/test_retired_soft_deleted.py`, `tests/test_stray_roles.py` | none: the first asks for `value(email)` only, the other two use the shared fake |

**Docs in the same change**
- `README.md`: `principals`, `foreign_members`, the new key, the orphan rule.
- `AGENTS.md`: both audits, `foreign_members`, and the bullet "One writer per service-account policy" (`:83-92`). It says the project's own automation writes only `<deployable>-deployer` accounts. Add: "With `project.accounts: project-owned` it also makes and writes the `<deployable>-run` accounts; this config declares none of them."
- The header of `bootstrap/foreign-grantable-roles.txt` (item 4).
- This file, the entry of 2026-12-08 on retired accounts, which says under "Alternatives" that a deleted account "cannot be re-created for 30 days anyway". Leave that text and add one line below it: "**Correction (2026-12-17):** Google lets a deleted account's name be used again at once. The new account is a new identity and has none of the old roles. The decision stands: a denied read of an account that is not retired still stops the run." *(Superseded by the entry of 2026-12-17, v1.19.1: that last sentence no longer holds.)*

**All files of this change:** `engine/providers/gcp.py`, `bootstrap/foreign-grantable-roles.txt`, `README.md`, `AGENTS.md`, `DECISIONS.md` (that one line only), `tests/_retire_fakes.py`, and in `tests/`: `test_engine.py`, `test_sa_orphans.py`, `test_secret_audit.py`, `test_foreign_members.py`, `test_image_consumers.py`, `test_repo_links.py`, `test_human_managed.py`.

**Alternatives rejected.**
- *Switch the orphan check off in the mode:* a hand-made account would then go unseen.
- *List the project's accounts in this config:* two owners for one list.
- *A second role file for repositories:* two lists to keep apart; one word on the line shows the limit where the role is added.
- *Let the staging pipeline log in as the other project's build account:* that account can deploy there.

## 2026-12-14 — Pre-push keeps only fast publish checks; suites run in CI; local secret scan

**What:** the pre-push hook now runs `make prepush` instead of `make ci`. `make prepush` runs the fast publish checks (`PREPUSH_CHECKS`: tools, actionlint, canary, shellcheck, composite, pinned) and then the laptop-only checks (`LOCAL_CHECKS`: names, secrets). The test suites (`CI_ONLY_CHECKS`: venv, tests) run only in GitHub CI, which is the merge gate. `make ci` is retired: it exits 2 and names `make prepush`. The hook no longer suggests bypassing it.

**Why:** owner rule 2026-12-14. A public repo runs its tests in GitHub Actions, which is free and unlimited for public repos. A pushed branch of a public repo is public at once, so the laptop keeps only the checks that guard what gets published: lint, names, and a secret scan.

**Secret scan:** `make secrets` runs a vendored copy of the fleet scanner (`scripts/check_secrets.py`, `scripts/secret_scan_pins.json`, `scripts/test_check_secrets.py`; written by the scanner skill's `vendor.sh`, never by hand). It runs pinned gitleaks over exactly the commits being pushed. The hook passes those commits in a ranges file (`PUSH_RANGES_FILE`), which is deleted on exit. `make tools-gitleaks` downloads gitleaks and checks its sha256. With no network and no cached binary, the push is refused, by design. `.secret-scan-waivers.json` starts empty. CI installs the same pinned gitleaks in the `test` job and runs the scanner's own tests there.

**`venv` stays CI-only** but can be reached from the hook, as a prerequisite of `composite` and `pinned`. It installs tools and runs no suite.

**Tests:** `tests/test_ci_make_targets.py` checks the three lists, that the hook reaches no suite, the `make ci` stub, the scanner wiring and the gitleaks pin. `tests/test_pre_push_hook.py` checks that the hook runs exactly `make prepush`, the ranges file for six push shapes, and that no bypass text remains. Both were red first (6 and 9 failing) and are now green (32 passed).

## 2026-12-11 — Every pip install is hash-locked

**Context.** `action.yml` installed PyYAML with an unpinned `pip install pyyaml` on the caller's runner, and the CI gate's `requirements-ci.txt` was version-pinned but unhashed. The action runs under a provisioner identity with IAM-admin rights, so a swapped PyPI artefact would run beside that identity.

**Decision.** Every `pip install` is hash-locked (`--require-hashes --only-binary :all:`, `-r` a hashed file). The action installs `requirements-action.txt`: one pyyaml 6.0.3 line, hashing only the cp312 manylinux x86_64 wheel, maintained by hand with a 2-command recipe (`pip download` for that platform, then `shasum -a 256` compared with PyPI's JSON). A caller runner with another python or CPU fails loudly with no matching hash, by design. The CI gate's `requirements-ci.txt` is generated with every platform's hashes by `make lock` (a pinned `pip-tools` in `.venv-lock`, from `requirements-ci.in`); `make venv` installs it with `--require-hashes`. `make lock` is a maintenance command, not part of `make ci`. `tests/test_hash_locked_installs.py` fails `make ci` on any unhashed install, on a file with an unhashed line, and when the `.in` and `.txt` versions disagree.

**Rulings.** Owner rulings Q2, Q3, Q5, Q6 of 2026-12-11: hash the CI requirements too (Q2), one x86_64 hash and no aarch64 (Q3), fix the action's install in this repo first and release (Q5), `pip-tools` plus `make lock` for the generated file (Q6). Supersedes nothing.

## 2026-12-09 — Registry readers are derived from the consumer's config (image_consumers), with a Policy Troubleshooter read-back

**What.** A new top-level config block, `image_consumers: [{project, repositories}]`, in the config of a project whose images another project runs. The engine reads the consumer's sibling config (`<config-root>/projects/<key>/config.yaml`) and DERIVES repo-scoped `artifactregistry.reader` grants for: the consumer's Cloud Run service agent; every `deployed_by` deployer of a live `<d>-run` SA; every live SA whose `act_as` names a live `<d>-run` SA. These are ordinary foreign members (`engine/providers/gcp.py`, `_derived_foreign_members`). The run fails if a derived member is also hand-written under `foreign_members`. Prune also withdraws a consumer identity's binding on this project's repositories once it is no longer derived nor declared. After an apply, a Policy Troubleshooter read-back checks each derived member's effective `downloadArtifacts` and prints `N of N principals can read`. Tests: `tests/test_image_consumers.py` (26).

**Why (owner, 2026-12-09: "no just-in-time fixes … templatised so that it's deterministic for every run").** A consumer's stage roll failed with PERMISSION_DENIED on `downloadArtifacts`. The deployer that rolls the stage service had never been granted read on the prod repository. The prod config's reader list was copied by hand from the two entries that already existed. Nobody derived it from who actually deploys. The need was written down in the consumer's own config (`deployed_by`), but nothing turned it into a grant. Deriving the readers from that one source makes the reader set a function of the staging config, so it cannot drift.

**Owner rulings (2026-12-09).** Q1: derive from the staging config (agent + `deployed_by` + `act_as` holders of runtime SAs); prod names only its consumers. Q2: no interim hand entries. Q3: the read-back uses Policy Troubleshooter. N must equal the derived count, and only `CAN_ACCESS` passes. Q4: our `deployed_by`/`act_as` declarations are the only source of deploy identities, with no consumer-published manifest for now.

**Design choices.**
- *Fail on a derived + hand-written duplicate*, rather than merging. Two sources for one grant is the drift this replaces.
- *Prune owns consumer identities on this project's repositories.* Without that, a deployer dropped from the consumer config would no longer be declared, and prune never touches undeclared members, so its grant would be orphaned. Ownership is limited to identities in the consumer project's domain and its Cloud Run agent, to roles on the foreign-grantable list, and to unconditional bindings. A hand-declared consumer identity is kept. At project level, a derived member is declared only for the image read: prune removes only foreign-grantable roles from it, never a role it holds for another reason (review finding: a stage agent's unrelated project role would otherwise have been removed, or become a stray that fails every prune).
- *A whole consumer is withdrawn with a tombstone*, `{project, revoke: true}`. Deleting the entry would orphan its identities' grants, because they would then be neither derived nor owned. The same tombstone rule applies to SAs and foreign members.
- *Order:* the reader set changes only when prod is applied. Apply the consumer first (its SAs must exist), then prod. Documented rather than automated: provision runs per project.
- *Read-back fails closed.* `UNKNOWN_*` or an empty answer is CANNOT-VERIFY, never a pass. `--quiet`, because without it gcloud asks interactively whether to enable the API and hangs the run (seen live 2026-12-09). No `--billing-project`: it sends a quota-project header that needs `serviceusage.services.use`, which the provisioner does not hold. The call bills the caller's home project instead, the same way the existing host-billed pubsub/kms/run reads do.
- *Rollout prerequisite (anchor, owner-run).* `policytroubleshooter.googleapis.com` is enabled on none of the admin project, the prod project or its staging project (read live 2026-12-09, with `iam.googleapis.com` as the positive control). The provisioner also needs read access to every policy on the path (including deny policies). Otherwise the troubleshooter answers `UNKNOWN_INFO`, and the apply fails at the read-back.

**Alternatives rejected.** A config test that compares hand lists with deployers: it detects drift but still needs a hand fix on every change. A project-level reader for the whole staging project: too wide, and the 2026-12-08 repository-scope change narrowed exactly that grant. A manifest published by the consumer: Q4, deferred.

## 2026-12-09 — prune foreign_members lists repositories as json(name): value(name) prints the short name (RCA)

**What.** `_list_artifact_repositories` (`engine/providers/gcp.py`) lists repositories with `--format=json(name)` and reads each item's `name`. It used `--format=value(name)`.

**RCA.**
- *Symptom:* the first live `--prune foreign_members` dry-run on a config that declares `artifact_repositories` exited 1 with `prune foreign_members: unexpected repository name 'backend'`, before it read any policy.
- *Root cause:* in `value()` output, gcloud's display transform for `artifacts repositories list` shortens `name` to the bare repository id. Live gcloud 580 printed `backend`; `json(name)` on the same call prints the API's full `projects/<p>/locations/<l>/repositories/<r>`. The parser accepts only the full form, so every real list failed. It failed closed: nothing was removed.
- *Why it wasn't caught:* the test stub for `artifacts repositories list` printed full paths no matter which `--format` was asked for, so it modelled the API, not gcloud's output. No live dry-run ran before v1.16.0 shipped.
- *Fix:* `json(name)`, parsed as JSON. Any item without a full name still fails closed. Checked live (read-only): the fixed function returns `{'asia-southeast1/backend': 'projects/…/repositories/backend'}`.
- *Prevention:* the stub (`_gcloud_ar_list` in `tests/test_foreign_members.py`) now prints what gcloud really prints for each format: short names for `value(name)`, full JSON for `json(name)`, and it raises on any other format. The five prune tests failed on the old engine with the live error message, and they pass on the fix.

**Not affected.** The other `value(name)` calls (`_kms_live_list`, the kms ring/key describes) take the last path segment or check only for non-empty output, so either form works for them.

## 2026-12-09 — Anchor scripts: gcloud | grep -q under pipefail read a bound role as absent (SIGPIPE race)

- **Symptom:** the anchor dry-run tests (and, in principle, a real anchor run) intermittently read a role that IS bound as absent, so a legacy-binding removal was skipped or a grant re-announced.
- **Root cause:** the bootstrap scripts run under `set -o pipefail` and tested bindings with `gcloud ... | grep -qx ROLE`. `grep -q` exits at its first match and closes the pipe; if gcloud is still writing the rest of the policy it dies of SIGPIPE (141), and pipefail then fails the whole pipeline although the match was found. Whether it happens depends on write timing.
- **Why it wasn't caught:** the stubbed gcloud wrote its whole answer in one burst, so grep never closed the pipe early; the race needs a producer that writes in chunks, which no test modelled.
- **Fix:** every `gcloud ... | grep -q` in `bootstrap/anchor.sh` and `bootstrap/fleet-anchor.sh` now reads `grep ... >/dev/null`, which reads to EOF (the `project_has_role`, `folder_has_role`, `org_has_role` helpers and the two workload-identity binding checks). Left as is: `grep -qx ... <<<"$var"` and `printf ... "$have" | grep -qx` (the producer is a shell builtin writing a small buffer in one write, no SIGPIPE) and the `ci.yml` `shellcheck --version | grep -qx` (single short write).
- **Prevention:** `tests/test_anchor.py` gains a chunked-write gcloud stub (`STUB_SLOW_READ`) that forces the race on every run, and a static test banning `2>/dev/null | grep -q...` in `bootstrap/*.sh`.

## 2026-12-08 — A foreign member may be granted on named Artifact Registry repositories (resource_roles); prune scans every repository

**Context.** `foreign_members` could grant another project's SA only a PROJECT role. A staging
project that reads prod's images therefore got `artifactregistry.reader` on every repository in
prod, not just the one or two it needs. The engine's repo-level path (`resource_roles`) was
hard-wired to the project's own SAs, and the provisioner held no `artifactregistry.*` permission,
so it could not write a repository's policy.

**Decision (owner rulings 2026-12-08, Q1-Q4).**
1. A `foreign_members` entry may carry `resource_roles` beside or instead of `roles`, at least
   one of the two. Same shape as an own SA's block; many repositories per entry.
2. Only `artifact_repositories`, and only roles on `foreign-grantable-roles.txt` (and the config
   root's `grantable-roles.txt`). Any other kind is refused until the owner asks for it.
3. `--prune foreign_members` lists EVERY Artifact Registry repository in the project, in all
   locations, and removes a declared member's binding that config no longer lists. A repository
   config names but the list lacks fails the run before any write. That positive control stops
   a short or empty list from reading as "nothing to remove".
4. Migration is add, confirm, remove: apply the repository grant beside the project role, the
   consumer confirms a deploy, then drop `roles` and prune.
5. New custom role `jgdGarIamAdmin`: `artifactregistry.repositories.{get,getIamPolicy,
   setIamPolicy,list}` + `artifactregistry.locations.list`. The last one was added at build time.
   gcloud's `artifacts repositories list --location=all` calls `projects.locations.list`
   first (googlecloudsdk command_lib/artifacts/util.py `ListRepositories`, read 2026-12-08), and
   `list-testable-permissions` shows the permission is supported in custom roles.
6. Review fixes (critic, same day), all from that gcloud source. `--location=all`, because an
   omitted location falls back to the `artifacts/location` property and silently lists one
   location. A new `gout_strict` read fails on "Failed to list repositories": `ListLocationRepos`
   turns a location's HTTP 5xx into that stderr warning plus an empty list, with exit 0. Repo
   policies are read as JSON with conditions, conditional bindings are kept, and writes pass
   `--condition=None`: gcloud refuses a non-interactive add or remove without it once a policy
   holds a condition. The scan runs only when an entry has `resource_roles` or is a tombstone,
   so roles-only configs do not newly need the AR API or `jgdGarIamAdmin`. Every repository's
   existence is checked before ensure's first write.
7. Rollout: the anchor creates `jgdGarIamAdmin` before any config that uses repository grants
   runs on this version.

**Alternatives.** Keep project-level grants (rejected: over-broad). Scan only the repositories
config names (rejected by the owner in Q3: a repository dropped from config would keep its
grant forever). Put the AR permissions in `jgdResourceIamAdmin` (rejected: a separate role keeps
the list permissions visible and lets each role be reconciled on its own).

**Not covered.** Own-SA `resource_roles` still reads the flattened policy (no conditions); that
is existing behaviour, not changed here. Pub/Sub foreign grants stay out of scope.

## 2026-12-08 — A just-deleted `retire: true` SA is detected from the SA list, not its policy read (v1.15.1)

**Decision.** A `retire: true` SA that is not in the project's `iam service-accounts list` counts as deleted. The engine never reads its policy or `describe`s it. The SA audit (both variants) and `retire_check` print `deleted, drop the entry`, and `prune act_as` / `prune wif` skip it because there are no members to strip. A retired SA that IS listed is read as before, so a PERMISSION_DENIED there still exits. A declared SA that is not retired and vanishes stays fail-loud. The list is read at most once per call site, and only when a retired SA is met (`_listed_sa_emails`, `_retired_and_unlisted`).

**Why.** GCP answers `describe` / `get-iam-policy` on a soft-deleted SA (deleted, inside its 30-day undelete window) with `PERMISSION_DENIED … (or it may not exist)`. It does this for every caller, the project Owner included. A never-created SA instead returns NOT_FOUND. Both behaviours were observed live in one topology repo's daily `sa-audit` on 2026-12-07. PERMISSION_DENIED is deliberately not in `_ABSENT_MARKERS`, so the fail-loud `gout` exited. Topology ADR-013 §2 promises `deleted, drop the entry` once the SA is gone. The `service-accounts list` read is already fail-loud and already used by the orphan check. On that run it left out the soft-deleted SA.

**Safety.** An EMPTY list is no evidence: gcloud prints `Listed 0 items` with exit 0, which reads as ''. If an empty list counted, a LIVE retired SA would read as deleted. The audit would print `drop the entry` for it, and `prune act_as` / `prune wif` would leave its grants in place with no red. So with an empty list the per-SA read decides, exactly as before this change. A soft-deleted SA in a project that lists nothing at all still exits, which is the honest signal (critic review of the first draft, 2026-12-08).

**RCA.**
- *Symptom:* the daily `sa-audit` went red the day after a retire run deleted an SA whose `retire: true` stub was still in config. The run exited with `read failed (not an 'absent' result): iam service-accounts get-iam-policy …`. The same failure awaits a re-run of `--retire` (`describe`) and every full `--prune` (`prune act_as`, which runs before `prune wif`).
- *Root cause:* four sites decided "deleted" from a per-SA read that returns '' only on an absent marker. GCP returns 403, not 404, for a soft-deleted SA.
- *Why it wasn't caught:* the fakes modelled a deleted SA as an empty read (`model_gout(live=[])`), which is the NOT_FOUND shape. No test ran the real `gout` over a soft-deleted SA, and the first real retire was also the first time an SA reached that state.
- *Fix:* the list rule above, at all four sites. The first draft missed `prune act_as`; a critic review found it.
- *Prevention:* `tests/test_retired_soft_deleted.py` runs the real `gout` with GCP's soft-deleted error text (`_retire_fakes.SOFT_DELETED_ERR`). It failed 5/8 before the fix; the `prune act_as`, whole-registry and empty-list tests added after review failed 3/11 the same way. It runs every pruner in registry order, because a crash in an early pruner hides whether a later one is fixed. Its negatives pin that a listed SA's denied read, and a non-retired SA's, still exit.

**Alternatives.** Add PERMISSION_DENIED (or "may not exist") to `_ABSENT_MARKERS`: that would hide real permission faults on every read. Treat a denied read of a retired SA as deleted: that cannot tell a soft-deleted SA from a live one the identity cannot read, which matters to `retire_check`. Apply the list rule to non-retired SAs too: such an SA cannot be re-created for 30 days anyway, so a crash is the honest signal.

**Correction (2026-12-17):** Google lets a deleted account's name be used again at once. The new account is a new identity and has none of the old roles. The decision stands: a denied read of an account that is not retired still stops the run. *(Superseded by the entry of 2026-12-17, v1.19.1: that last sentence no longer holds.)*

## 2026-12-07 — A bind that races the creation of its service account is retried (90 s, this-run SAs only)

**Decision.** A role bind that names a service account (SA) created earlier in the same apply is retried when it fails because GCP cannot see the SA yet: up to 7 attempts, waiting 2, 4, 8, 16, 30 and 30 s between them (90 s), then the run fails with a message naming the SA and saying it waited 90 s. Everything else fails at once, as before.

**Why.** The engine creates an SA and binds roles to it in one run. IAM can lag the create by a few seconds, so the first bind fails `INVALID_ARGUMENT: Service account … does not exist`, the apply stops, and the SA is left with no roles; a re-run succeeds. This was seen live twice (see the create-then-bind race RCA in the topology repo's DECISIONS, 2026-09-06, defect 2). A dry-run cannot catch it, because it never creates the SA.

**Rulings (owner, 2026-12-07).**
- Only binds naming an SA created earlier in this run are retried; a bind naming a pre-existing SA fails at once (a real typo or a deleted SA must not wait 90 s). The set is kept in `_CREATED`, reset at the top of `ensure_service_accounts` and filled only after a real create, so a dry-run never fills it.
- Project-level and other-resource binds retry on `Service account` + `does not exist`; binds made ON an SA (`iam service-accounts add-iam-policy-binding`) also retry on `NOT_FOUND`. The ON-an-SA error text has not been observed live; the first real apply is the check.
- The pre-bind `describe` in `resource_roles` and `principals` gets the same wait for an SA created this run.
- Sites: SA project roles, `act_as` / `deployed_by`, `resource_roles`, `principals`, `wif` SA bindings. Not the deployer-reader bind (that deployer is made by the project, never this engine).
- A WIF pool created in the same run may lag the same way; never seen, out of scope.

**How.** The retry runs inside the closure handed to `core.do`, so the mutation is counted once and dry-run is untouched. On giving up it re-raises `CalledProcessError` (the only type `core.do` catches) with the wait note appended to gcloud's own stderr. The wait goes through the `_sleep` seam, which tests stub.

**Alternatives.** Retry every "does not exist" bind (a typo would wait 90 s before failing); a fixed sleep after each create (slows every apply, still a guess); re-run the whole apply on failure (hides real errors).

## 2026-12-07 — SA audit guards fail only when a declared SA was proven live this run

**Decision.** The two SA-audit guards ("the live service-account list came back EMPTY" and "examined 0 service accounts") fail only when a declared, not-`retire: true` SA was proven live this run. The audit proves it itself with one `describe` per such SA through the normal read helper, so a permission error still exits loud.

**Why.** A brand-new project's config declares SAs that do not exist yet, so its live list is empty and its dry-run failed its own audit on a correct result. Both guards exist to catch a read that silently returned nothing; that is only possible when something is known to be live. The audit must read this itself: `--prune` uses a separate handler list and `--only sa_audit` runs that one handler, so the step that creates SAs is not there to hand it anything.

**Trade-off.** Right after a first apply, a lagging `describe` makes the audit treat a fresh SA as not live and pass; that is the safe direction. No general "could not check" state was built: the engine's read helper already exits on any unexpected error, and empty answers on whole-policy reads truly mean "none".

**Alternatives.** Ask the SA-creation step to pass its result to the audit (not available under `--prune` or `--only`); skip the guards when the list is empty (loses the case they exist for).

## 2026-12-05 — baseline KMS rotation is set at create (ADR-016, owner 2026-12-05)

Owner ruling 2026-12-05 (ADR-016 point 2): KMS rotation is set at create, never fixed afterwards.
- A `baseline.kms` entry is a bare id or `{id, rotation: <n>d}` (whole days, n >= 1; anything else is refused at plan time).
- Create passes `--rotation-period=<n>d` and `--next-rotation-time=<now + n days, UTC>`. The key is still a symmetric encryption key.
- A live key whose `rotationPeriod` differs from the declared one (declared vs none, none vs declared, or two values) prints a `::warning::` with both values. It is not a `~ would`, never fails, and nothing is changed.
Why: setting rotation at create needs only `cloudkms.cryptoKeys.create`; fixing a live key needs `cloudkms.cryptoKeys.update`, which can change other key settings, so `jgdProjectBaseline` stays at its 12 permissions.

## 2026-12-05 — baseline subsystem and deployerReader grant (ADR-016, R13)

Context: Wave 3 of the staging-by-code plan (R8 baseline, R13 deployerReader). Decisions:
- `baseline:` is a new gcp handler placed FIRST in `HANDLERS` (dict order is run order), with a report-only pruner. Create/enable only: no API is turned off, no key ring/key/version deleted or destroyed, `--prune` included. Config keys exactly `apis` (required; must include cloudresourcemanager, sts, and cloudkms when `kms` is non-empty) and `kms` (`<location>/<keyring>/<key>`); anything else is refused.
- With `cloudkms` off live, no KMS list is issued (the ADR's "API not enabled" error shape is unverified), so every declared ring/key is "would create". A `resource_roles.kms_keys` grant on a key declared in `baseline.kms` is "would bind" in dry-run only; after an apply a still-missing key fails loud as before.
- R13: `deployed_by` deployers also get `organizations/<scope-org>/roles/deployerReader` on the project, from `ensure_act_as`, once per deployer. The org comes from `provisioner.scope`; absent or non-org scope exits at plan time rather than skipping, because a silent skip would hide missing access. Six read-only perms (run.services/jobs/revisions list+get as amended 2026-12-05). The role is defined and applied in the config repo, never by this engine; `require_role_exists` guards it.
- `jgdProjectBaseline` (12 perms per ADR-016 point 5) is added to `provisioner-roles.txt` and to both anchor scripts here, because `--prune provisioner` reads this repo's own copy and would prune an unlisted role. The config repo's own fleet-anchor.sh and `FLEET_READER_PERMS` (reads for the dry-run reader) are NOT touched by this repo.
- Existing deployed_by tests now carry a `provisioner.scope` (tests/test_repo_links.py): the behaviour change is intended.
Why not a separate `deployer_reader` handler: the grant is derived from `deployed_by` and needs the same deployer-exists check; one place keeps them in step.

## 2026-11-27 — Provisioner custom roles live at the provisioner's reach ({scope}), not in every project

Provisioner custom roles (`jgdSecretIamAdmin`, `jgdResourceIamAdmin`, `jgdQueueIamAdmin`) used to be defined and bound in every project (`projects/{project}/roles/<id>`), so onboarding a project under an org meant a per-project anchor step before the provisioner could set IAM on a resource there. `bootstrap/provisioner-roles.txt` now says `{scope}/roles/<id>`: the provisioner's reach. Under an org reach the roles are created once at the org and bound once at the org node, so a new project under the org needs no anchor step. With no scope in the config, `{scope}` resolves to `projects/<id>`, so a per-project anchor behaves as before; `{project}` is still substituted, so older roles files keep working.
Engine: `provisioner_kept_roles(project, scope)` takes the config's scope, so each config is audited against its own org (computed per call). Under an org/folder scope a project-level binding of the legacy `projects/<id>/roles/<id>` form is KEPT with a `::warning::`, so a prune between the engine upgrade and the anchor run cannot strip the only working copy.
Anchors: `fleet-anchor.sh` creates `{scope}` roles with `--organization=` under REACH=org, per project under REACH=grant, and refuses REACH=folder up front (a custom role cannot be defined at a folder). Consequence: a folder reach needs a roles file with no `{scope}` lines.
Not done here: the fleet anchor does not yet remove the legacy per-project copies, although the engine warning says it will. Until it does, they linger (kept, warned).

## 2026-11-27 — foreign_members: a project role for another project's service account

**Context.** A staging project is meant to be a copy of prod, and to run prod's exact image digests rather than rebuild them. Its Cloud Run service agent therefore needs `artifactregistry.reader` on the prod project. The engine could not express that, because every member it built was `serviceAccount:<name>@<this project>`. The same grant comes back for every project that gets a staging copy, so it belongs in the engine, not in a hand-run command.

**Decision.** A top-level `foreign_members:` block, set in the config of the project that GRANTS the role: `member`, `roles` and a required `reason`. Ensure binds each role unconditionally, one role per call. `--prune foreign_members` removes only an unconditional role held by a declared member that the config no longer lists.

**Why so narrow.**
- **Members.** Well-formed `serviceAccount:` members only. Humans already have `principals:`, scoped to one SA.
- **Never this project's own identities:** its SAs, its default compute and App Engine SAs, its Google agents, or the provisioner. A config cannot use this block to dodge `service_accounts:`. The default compute SA's auto-granted editor would become a permanent stray. The provisioner would be fought by `prune_provisioner` on every run.
- **Roles.** Only those in a NEW engine-side `bootstrap/foreign-grantable-roles.txt`, seeded with `artifactregistry.reader`. The project list carries admin roles, and a foreign grant should not inherit them. A role must also be in the config root's `grantable-roles.txt`. Under the fleet anchor that is the IAM-enforced list. Under a per-project anchor it is only a plan-time convention.
- **No capabilities and no conditions.**
- **A required `reason`,** because the grant is invisible from the member's own project.

**Revoking (a review finding before release).** Prune touches only declared members, so deleting an entry would leave its grant with no way out but a terminal command. A grant is therefore withdrawn the way an SA is retired: a `revoke: true` tombstone (member + reason, no roles) that ensure skips and `--prune foreign_members` strips.

**Alternatives rejected.**
- A registry-level grant (only the one GAR repository) is tighter, but it needs Artifact Registry IAM rights the fleet provisioner does not hold, which means a re-anchor. Project level matches what the project's own CI readers already get.
- Staging rebuilding its own images would need no cross-project grant, but staging would then test different bytes from the ones prod runs, and gain a build path prod does not have.
- A `service_agents`-style declare-only entry was not enough. Nothing would write the grant, so it would stay a hand step.

**Not covered.** The engine cannot see the member's project, so a member that does not exist yet (a service agent appears only once its API is enabled) fails at apply, in gcloud, not at plan.

## 2026-11-23 — A laptop pre-push check refuses consumer names

**Context.** The 2026-11-23 rule below (no consumer project, person or org id in this public repo) was enforced by a manual grep before each push. That habit is how 59 such lines got in. Something must refuse the push instead.

**Decision.** A laptop-only `names` check, run by `make ci` (so the pre-push hook runs it) after the CI-mirrored `CHECKS`, listed in a separate `LOCAL_CHECKS`. `scripts/check_names.py` is vendored from the fleet skill `public-name-guard`. It scans tracked file paths and text (CODEOWNERS exempt) and the messages of the commits being pushed (`origin/main..HEAD`). It prints `file:line: pattern #k`, never the matched text.

**Why the list is not in this repo.** The list of forbidden names is itself a mention. It lives in a laptop file outside every repo.

**Why no list fails (owner, 2026-11-23).** A guard that skips when unconfigured passes silently on the one machine that forgot it.

**Why laptop-only, not CI (owner, 2026-11-24).** A CI job was built and dropped before merge: "let's just keep it as laptop hook, we'll not overcomplicate it for now". CI would have needed the list as a repo secret (a variable prints unmasked in public logs), re-set on every list change, and would fail every fork PR. Accepted gaps: PR titles and descriptions, files edited on github.com, pushes from another machine or with `--no-verify`. `names` sits outside `CHECKS`, so `tests/test_ci_make_targets.py` (which makes `CHECKS` equal ci.yml) stays exact.

**Why older history is not scanned.** It still holds names, and the owner ruled out a rewrite (consumers pin this engine by SHA).

**Not covered.** The list is shared with `reusable-workflows`, which allows the pseudonyms "consumer A-D"; this repo bans them, and that stricter half is still by review.

## 2026-11-23 — This public repo names no consumer project, person or org id

**Context.** This repo is public, and the engine is generic: everything project-specific reaches it through a consumer's own `config.yaml` in that consumer's private repo. Yet tests, fixtures, bootstrap usage comments and this log still carried real consumer project names, GitHub orgs, domains, service names, a real GCP organization number, a real service-account uid, and the account email from recorded `gcloud` output. They came in with the engine when it moved out of a private repo, and later entries kept using live projects as examples.

**Decision (owner, 2026-11-23): no mention at all.** Not pseudonyms ("consumer A") either: neutral placeholders only. GitHub org `ExampleOrg`, project `my-project` / `my-proj`, domain `example.com`, org id `123456789012`, account `owner@example.com`, service names `api` / `worker`, and prose says "a consumer project". Recorded fixtures keep the real `gcloud` output shape with the identifiers swapped. The one exception is `CODEOWNERS`, where GitHub needs a real handle.

**Scope.** Current files only (59 matching lines across 12 files on `main` before, 0 after; the 2 identical grep runs are the evidence). Git history, tags and closed PRs still hold the old text. Rewriting them is a separate owner decision, because consumers pin this engine by commit SHA and a rewrite would break every pin.

**Rejected.** Pseudonyms as in the reusable-workflows repo ("consumer A-D"): the owner asked for no mention at all, and a stable pseudonym still tells a reader how many consumers exist and which entries concern the same one.

## 2026-11-20 — resource_roles gains run_jobs and cloudtasks_queues; jgdResourceIamAdmin grows to twelve permissions and jgdQueueIamAdmin is added

**Context.** A consumer needs one identity to execute a Cloud Run Job and another to enqueue to a Cloud Tasks queue. Both are per-resource grants, which today can only be made by hand, invisible to the plan and to zero-drift. Same motive as the 2026-11-16 entry; the owner chose to extend the engine rather than hand-grant.

**Decision.** `run_jobs`, key `<region>/<job>` (exactly one `/`, both non-empty), gcloud args `run jobs <verb> <job> --region <region> --project <p>` (same region rule as `run services`). An absent job prints `Cannot find job [x].`, which is not in `_ABSENT_MARKERS`, so the bracketed marker `Cannot find job [` is added (bracketed so unrelated text cannot match). `cloudtasks_queues`, key `<location>/<queue>` (exactly one `/`, both non-empty), args `tasks queues <verb> <queue> --location <location> --project <p>`. An absent queue prints `NOT_FOUND: Queue does not exist` (probed read-only), already a marker. Both get an empty `_FOREIGN_ROLES` set and are refused under `principals:` (ADR-008). Both subcommands have get/add/remove-iam-policy-binding.

**Custom role.** `jgdResourceIamAdmin` gains `run.jobs.{get,getIamPolicy,setIamPolicy}`: nine permissions become twelve. The three `cloudtasks.queues.{get,getIamPolicy,setIamPolicy}` permissions live in a new role, `jgdQueueIamAdmin` (see the ruling below). Both are pinned exactly in both anchor scripts and `tests/test_anchor.py`. The provisioner holds both roles, so `provisioner-roles.txt` gains a `jgdQueueIamAdmin` line.

**Rollout order.** This change creates nothing live. A consumer must (1) bump its engine pin, (2) copy the new permissions into its anchor and re-run it (the role definition is updated in place), (3) grant its fleet reader `run.jobs.{get,getIamPolicy}` and `cloudtasks.queues.{get,getIamPolicy}` so dry-runs can read, (4) enable the Cloud Tasks API in the host project, and only then (5) declare rows. Declaring first fails PERMISSION_DENIED on the dry-run's `describe`. The resource must also already exist: the engine fails loud on an absent job or queue. Before the first `--prune`, declare every grant a config-owned SA already holds on a job or queue (for example a hand-made `run.invoker` on the job), or that grant is removed. The existence check is `describe`, not `get-iam-policy`: `gcloud run jobs get-iam-policy` on a missing job exits 0 with an empty policy.

**Trade-off.** As with the other kinds, `setIamPolicy` on a job or queue lets the provisioner grant ANY role on it, and the `grantable-roles.txt` conditions do not reach resource-level grants. The provisioner already holds conditional project IAM admin, so this widens reach, not trust tier.

**Ruling (owner, 2026-11-23): the queue permissions live in their own custom role, `jgdQueueIamAdmin`.** `cloudtasks.queues.getIamPolicy` and `cloudtasks.queues.setIamPolicy` are TESTING-level custom-role permissions (re-checked 2026-11-23 with `gcloud iam list-testable-permissions` on a consumer's project: support level TESTING, stage BETA; the other `cloudtasks.queues.*` permissions have no limit). `gcloud iam roles create|update` prompts for confirmation when a role carries them, and Google may change or withdraw them without notice. So `jgdQueueIamAdmin` holds exactly `cloudtasks.queues.{get,getIamPolicy,setIamPolicy}`, and `jgdResourceIamAdmin` keeps the other twelve (services, topics, keys, jobs). If Google withdraws one, only queue grants and the queue role's update are affected; the shared role every other per-resource grant depends on still updates. The owner rejected keeping them in the shared role (simpler, but one unsupported permission could block the shared role's updates) and dropping queue-level grants for a project-wide `cloudtasks.enqueuer` (contradicts the consumer's ruling to grant on the one queue only). Cost: a second role in both anchor scripts, `provisioner-roles.txt`, and the anchor tests.

## 2026-11-16 — resource_roles gains run_services and kms_keys; jgdResourceIamAdmin custom role

**Context.** Per-resource grants on Cloud Run services and KMS keys were made by hand-run project bootstrap scripts, invisible to the plan and to zero-drift. Two new `resource_roles` kinds move them into config so those scripts can stop making them.

**Decision.** `run_services`, key `<region>/<service>` (exactly one `/`, both parts non-empty). It uses `gcloud run services <verb> <service> --region <region> --project <p>` because `describe` refuses a full resource name ("You must specify a region"). `kms_keys`, key `<location>/<keyring>/<key>` (exactly two `/`, all non-empty), addressed by the full `projects/<p>/locations/<l>/keyRings/<k>/cryptoKeys/<c>` name, so its read args carry no `--project`, like GAR (the binding mutations still get `--project` from `gcloud()`, as every kind does). A malformed key fails loud. New absent marker `"Cannot find service ["` (Cloud Run does not say NOT_FOUND; the bracket keeps it from matching a "Cannot find service account" message); KMS already matches `NOT_FOUND`. Both get an empty `_FOREIGN_ROLES` entry and are NOT allowed under `principals:` (ADR-008 stays limited to service accounts). Pruning is unchanged: only declared SAs and `deleted:` members, so `allUsers` with `roles/run.invoker` is never touched.

**Custom role.** `projects/{project}/roles/jgdResourceIamAdmin`, twin of `jgdSecretIamAdmin`, listed in `bootstrap/provisioner-roles.txt` so `--prune provisioner` and the scope audit keep it. Nine permissions: `run.services.{get,getIamPolicy,setIamPolicy}`, `pubsub.topics.{get,getIamPolicy,setIamPolicy}`, `cloudkms.cryptoKeys.{get,getIamPolicy,setIamPolicy}`. Project-scoped, so the org scope audit is unaffected. The nine are pinned in both reference anchors by `tests/test_anchor.py`, because a typo in a permission name passes every dry-run and only fails on the live `roles create`. `pubsub_subscriptions` and `artifact_repositories` are deliberately NOT covered: no consumer config declares them yet, so the provisioner would hold permissions nothing uses. A declaration of either still fails at `describe` with PERMISSION_DENIED until the role is widened, and that widening is a separate change.

**Rollout order.** This template change creates nothing live. A consumer must (1) bump its engine pin, (2) copy the `jgdResourceIamAdmin` case and the `provisioner-roles.txt` line into its own anchor and run it, and only then (3) declare `run_services` / `kms_keys` rows. Declaring first fails PERMISSION_DENIED on the dry-run's `describe`. Before the first `--prune` on a resource, declare every grant a config-owned SA holds there, or prune removes the undeclared ones.

**Trade-off.** `setIamPolicy` on a resource lets the provisioner grant ANY role on that resource, and the `grantable-roles.txt` conditions do not reach resource-level grants (same as secrets today). The provisioner already holds conditional project IAM admin, so this widens reach, not trust tier.

## 2026-11-14 — Fleet provisioner loses service-account delete: jgdFleetSaAdmin replaces iam.serviceAccountAdmin

**Decision (owner ruling Q1 = b of the SA-retire plan, made in the config repo).** The fleet provisioner no longer holds org `roles/iam.serviceAccountAdmin`. It holds the org custom role `jgdFleetSaAdmin`: that predefined role's 19 permissions (read live 2026-11-14) minus `iam.serviceAccounts.delete`, `iam.serviceAccounts.undelete` and `iam.serviceAccounts.disable`, so 16. Only the separate retirer identity can delete a service account.

- **`bootstrap/provisioner-roles.txt`** drops `roles/iam.serviceAccountAdmin` (2 predefined roles + `jgdSecretIamAdmin` remain). The engine reads this file for `--prune`.
- **Engine:** `_audit_scope_grants` allows `<scope>/roles/jgdFleetSaAdmin` by name (`FLEET_SA_ADMIN_ROLE_ID`, like `SCOPE_READER_ROLE_ID`), so the daily scope audit neither flags the new role nor misses a leftover `roles/iam.serviceAccountAdmin`, which now reports as undeclared. No handler needs a stripped permission: the engine's service-accounts calls are create, describe, update, get-iam-policy and add/remove-iam-policy-binding; the only `delete` is `--retire`, run by the retirer identity.
- **Reference anchor:** `fleet-anchor.sh` defines the role, binds it at the scope node, and only then removes the old org binding (add before remove). `REACH=grant` has no org, so it warns and binds none.
- **Cost:** the per-project `anchor.sh` no longer grants service-account admin (it is the superseded rollback path); `iam.serviceAccountApiKeyBindings.delete` and `deleteTagBinding` stay.
- **Rollout:** a topology repo that pins this engine must re-anchor (create the role, swap the binding) after bumping the pin. Bumping the pin before the re-anchor makes the scope audit flag the old binding as undeclared until the re-anchor runs.

## 2026-11-14 — prune_wif owns workloadIdentityUser; human_managed_roles are declared, never granted

**Decision.** Two engine features, both owner rulings of 2026-11-14.

**1. `prune_wif` owns `roles/iam.workloadIdentityUser`; the own-pool prefix is the ownership proof.** `--prune --only wif` (and a plain `--prune`) removes a member from a declared SA only if the member is from this project's own WIF pool (`principalSet:` or `principal:` + `//iam.googleapis.com/projects/<num>/locations/global/workloadIdentityPools/<pool>/`) and config no longer declares it. Everything else (another pool, `user:`, `serviceAccount:`, an undeclared SA) is reported "not ours, kept". A `retire: true` SA declares no members. No `wif.pool` means skip. `sa_audit` stays report-only. Why: narrowing `wif_repos` to `wif_subjects` left the repo-wide principalSet live because nothing pruned it, and `--only wif` was rejected in prune mode. Owner ruling: the own pool is engine territory, so ANY undeclared member of it is removed, including member types `ensure_wif` never writes (`attribute.repository_owner`, `/*`, `subject/...`); the prefix proves pool ownership, not authorship of each member. A looser rule (any workloadIdentityUser member) could remove a human's or another pool's grant. Review rulings, same day: only UNconditional bindings are removed (a conditional one is reported and kept); a run prints `examined N SAs, M wif members`; the validated `_project_number` wins over `project.gcp_number` and a non-number exits; `validate_retired` runs first, as in `prune service_accounts` (same guard, harmless here).

**2. `human_managed_roles`: declared, never granted.** Per-SA list of `{role, condition: {title, expression}}`. The engine neither adds nor removes it; `sa_audit` and `prune service_accounts` accept an exact match (role + member + title + expression) instead of calling it a stray. A different condition, or any other live conditional binding of the role even beside the exact one, is `human-managed binding drifted`; the same role held unconditionally stays stray; a role both human-managed and wanted exits at plan time (ensure would bind it with `--condition=None`); `prune service_accounts` removes only UNconditional bindings (the only kind the engine writes), reports any conditional one as "not engine-owned, kept", and plans at most one unbind per role (review rulings, 2026-11-14); a declared entry absent live is `human-managed binding missing` and FAILS the audit (config is the source of truth, so a vanished binding is drift, not silence). Why not `grantable-roles.txt`: adding the role there would give the provisioner the power to grant it (and to grant it unconditionally). An IAM condition is human-approved scope, so a human keeps ownership and the engine only recognises it.

**Alternatives rejected.** Letting the engine grant conditional bindings; widening the allow-list; a prune that removes any workloadIdentityUser member; ignoring a missing human-managed binding.

## 2026-11-13 — SA retirement: `retire: true`, a `--retire` deleter mode, orphan and stray-role detection

**Decision.** `service_accounts[].retire: true` marks an SA for deletion. Add mode skips it, `--prune` strips all its project roles, and a new `--retire` mode (action input `retire`) is the only code path that deletes. `--retire` runs only the retire pass, deletes an SA only if it is marked, live and holds zero project roles, and deletes nothing if any marked SA fails that check. Dry-run stays the default and the delete goes through `core.undo`, so it is counted and withheld.

**Why a separate mode.** Removing roles (prune) and deleting the identity are different blast radii; deletion is not fully reversible (30-day undelete only). Keeping it out of the add and prune paths lets a test prove those never emit `service-accounts delete`, and lets a caller give the retire run its own identity and approval. The separation is in code; whether the identity running the engine also lacks delete permission is the caller's (topology's) decision.

**Orphans.** `sa_audit` lists live SAs and reports any that config neither declares, marks `retire: true`, nor names in a `deployed_by` list (project-made deployers are known, not orphans). Google-managed agents, the default compute SA, `firebase-adminsdk-*` and the anchor SA are excluded. Warns on every run; fails under `--prune`.

**Stray roles (no revoke identity).** GCP cannot allow "revoke any role, grant none": `modifiedGrantsByRole` lists roles modified by a grant or a revoke without telling them apart. So a role outside `grantable-roles.txt` cannot be removed by the provisioner, and prune used to print `~ would unbind` for it that apply was then denied on, which broke the dry-run-is-accurate rule. Now such a role is reported `stray`, not counted as a mutation, makes `--prune` exit non-zero, and `sa_audit` reports it. The allow-list is read from `core.config_root()` (the topology copy), not the engine checkout, because the two copies differ.

**Alternatives rejected.** An unconditioned revoke identity (could also grant `roles/owner`); a fixed trailer or silent skip for stray roles.

**Not here.** Narrowing the provisioner's own delete permission, the identity that runs `--retire`, and workflows are topology-side.

## 2026-10-21 — Dry-run verifies a custom role exists before planning its binding

**Symptom.** A consumer project's dry-run printed `~ would bind organizations/<org-id>/roles/repoAdmin → repo-admin`, but that custom role did not exist; the apply then failed `INVALID_ARGUMENT: Role (...) does not exist in the resource's hierarchy`.

**Root cause.** `ensure_service_accounts` / `ensure_resource_roles` asked only "does the SA already hold this role?" (`sa_has_role`). For a custom role that is false whether the role is missing or the binding is, so dry-run planned a bind the apply could not make. Dry-run guessed that the role exists.

**Why it wasn't caught.** Tests used a custom role name (`projects/p/roles/jgdCustom`) that never existed and the stubs answered "" to everything, so "role absent" and "binding absent" were indistinguishable and the planned bind looked right.

**Fix.** `require_role_exists()` in `providers/gcp.py` runs `gcloud iam roles describe <name> --organization=<id>|--project=<id> --format=value(name,stage,deleted)` for every `organizations/<o>/roles/x` / `projects/<p>/roles/x` before planning its binding, in dry-run and apply, one lookup per role per run. NOT_FOUND, stage DISABLED or `deleted` true = missing: SystemExit naming the role and pointing at bootstrap/manage-roles.sh / manage-custom-roles.yml. Any other lookup error (PERMISSION_DENIED, network) fails closed via `core.read`. Predefined `roles/...` need no lookup. The deleted/disabled branch is unverified against a real deleted role (none to record). Tests: `tests/test_custom_role_exists.py` with recorded gcloud output in `tests/fixtures/`. NOTE: the provisioner SA needs `iam.roles.get` (roles/iam.roleViewer); none of its kept roles in bootstrap/provisioner-roles.txt carries it, so a consumer must grant it before this lookup works live.

**Prevention.** The rule "a `~ would` is a change apply can make" now holds for custom roles; stubs for role bindings must model role existence separately from binding existence, with recorded fixtures.

## 2026-10-20 — secret_audit: detect-only audit of the policy of each <d>-env secret

**What.** A new detect-only engine subsystem `secret_audit` (gcp provider). For every runtime SA named
`<d>-run` that declares `deployed_by: [<d>-deployer]`, it reads the IAM policy of the secret `<d>-env`
and compares it with the policy derived from the JGD config ALONE (never from the repos register):
`<d>-run` holds `roles/secretmanager.secretAccessor`, and `<d>-deployer` holds the sync roles
`roles/secretmanager.secretAccessor`, `roles/secretmanager.secretVersionManager` and
`roles/secretmanager.viewer`. Nothing else, and no IAM condition. A missing line, an extra member, an
extra role or a conditioned binding is a finding. It is registered like `sa_audit`: a reporting handler
on every run (`::warning::`, never fails) and a failing `--prune` variant, so `--only secret_audit`
works and the daily sa-audit workflow can add it later. It prints `examined N secret(s)`.

**Detect-only contract.** It issues no mutating gcloud call, ever: no add/remove binding, no
set-iam-policy, no create. A secret that does not exist is `info` (the service may have no secret yet)
and is not counted as examined. The failing variant fails on a finding only (devops ruling 2026-10-20, superseding the earlier
"fail on zero examined"): it still states what it examined, `examined 0 secret(s) (N absent: not
adopted yet)`, and exits 0; an unreadable secret already fails loudly in `gout`.

**Why.** Owner ruling 24 (design `plans/2026-10-20-repos-as-code-secrets-design.md` in
infra-provisioning, section 8): a `<d>-env` secret's policy has one writer, the project's
`repos-secrets` feature, and JGD declares no binding on it. Detection is the only control that sees a
human or a compromised repo widening it, because the project's `repo-admin` can set IAM on secrets by
design.

**Alternatives.** Reading the register to learn which services have a secret (rejected: ruling 12,
derive from JGD); a pruner that removes extra lines (rejected: the identity that benefits from a grant
must not be the one that removes it, the `sa_audit` rule); a custom no-destroy syncer role (superseded
by owner Q3: the sync destroys old versions, so the predefined roles apply).

**Check.** `tests/test_secret_audit.py`; `tests/test_engine.py::test_handlers_are_access_only` lists
the new registry entry. Not wired into any workflow yet: the pin bump and the daily audit are a later
wave.

## 2026-10-20 — service_agents: declare a Google service agent's role on a runtime SA (phase 1, declare-only)

**Decision.** New gcp config key `service_agents: [pubsub]` on a `<d>-run` SA DECLARES a known
Google-managed service agent's FIXED role on that SA, so the exact `sa_audit` (v1.8.0) stops
flagging it. Phase 1 is declare-only: `_declared_sa_grants` includes the pair; `ensure_act_as`
and every other ensure path write nothing for it; prune never touches it (Google agents are never
`owned`). An undeclared agent, or a declared agent holding any other role, is still flagged.

**Why.** Owner ruling 21 (one writer per SA policy, no same-org allowance) left a real, Google-
required grant with no config route: on one consumer project the Pub/Sub agent
`service-<number>@gcp-sa-pubsub.iam.gserviceaccount.com` must hold
`roles/iam.serviceAccountTokenCreator` on `api-run` for push OIDC auth
(https://cloud.google.com/pubsub/docs/authenticate-push-subscriptions). SA-level
`resource_roles` members are always declared SAs and `principals` refuses `serviceAccount:`.
A per-SA key with an ALLOWLIST (short name -> agent domain + fixed roles) keeps the control
tight: widening `SERVICE_AGENTS` is a decision, not a commit. The project number is read with a
read-only `gcloud projects describe` (cached per run); the run fails loudly if it cannot be
read, never guessing a member.

**Config.**

    service_accounts:
      - name: api-run
        service_agents: [pubsub]

Unknown name, non-list/empty value, or a non-`-run` SA fails at plan time.

**Phase 2 (designed, not built).** JGD ENSURES the binding (`add-iam-policy-binding`, idempotent
via the existing has-member check) with retry/backoff, because a Google agent is created lazily
(first Pub/Sub use) and may not exist when the SA policy is written; then the project drops its
own bootstrap script lines for that grant.
Until then the project script stays the writer and this key only keeps the audit honest.

**For infra-provisioning (not edited here).** Its CLAUDE.md line "Declare only SAs we own. Omit
Google-managed service agents" needs a carve-out: still omit agents as SA ENTRIES, but they may
appear via `service_agents` on a runtime SA.

## 2026-10-20 — deployed_by hardening: deployer must exist, own-deployer only, prune-safe

Follow-up to the entry above, from the W7 critic's review of the `deployed_by` work.

**What changed in the engine.**
- `ensure_act_as` describes each named deployer first; an absent one is a hard `sys.exit`
  ("deployer X absent: run F6 (repos-sa) first") in BOTH dry-run and apply. Before, a dry-run printed
  "would bind" while apply aborted mid-run on the nonexistent member and skipped every later handler.
- `deployed_by` is valid only on an SA named `<d>-run` with no `wif_repos`/`wif_subjects`, and must be
  exactly `[<d>-deployer]`. A shared JGD identity or another deployable's deployer can no longer be
  granted actAs through it. The deployer id regex now carries the GCP 6-30 char bound.
- `prune_act_as` adds the `deployed_by` pairs to `wanted`, so even a declared `*-deployer` SA cannot
  make prune undo what ensure just added.

**Why.** Rulings 14 (no cross-deployability) and 21 (one writer per SA policy): the key is the
target-side spelling of one deployer-to-runtime pair, nothing wider. The regex lives only in the
engine; the consumer's config test imports no engine code, so it keeps its own copy (noted there).

## 2026-10-20 — One writer per SA policy: sa_audit loses the same-org allowance, new deployed_by key

**What.** (1) `sa_audit` loses its same-org allowance: `_own_pool_same_org` and the branch that used
it are deleted, so on a declared SA only the `(role, member)` pairs config declares pass. A repo link
nobody declared (an own-pool principalSet or an environment subject of the same org) is UNDECLARED,
whoever added it. (2) New key `deployed_by: [<deployable>-deployer]` on a runtime SA (the TARGET):
`_declared_sa_grants` counts it, `ensure_act_as` binds each deployer as `roles/iam.serviceAccountUser`
on that SA, `prune_act_as` leaves it alone (the member is not a declared SA), and an entry that does
not match `<name>-deployer` stops the run ("deployed_by must be a non-empty list of ...").

**Why (owner ruling 21, one writer per service-account policy; plan
`infra-provisioning/plans/2026-10-20-repos-as-code-ownership-design.md` option A).** This supersedes
the same-org allowance kept by the entry "sa_audit is role-aware and runs on every Provision run". That
allowance existed so the project's F5 links on JGD-declared SAs would not be flagged. Under ruling 21
the project never writes a JGD SA, so the reason is gone, and the allowance had become the hole: a
project identity could link any same-org repo to `github-cleaner` (`artifactregistry.admin`) and the
audit passed it. The key sits on the TARGET because the holder (`<d>-deployer`) is made by the project,
not declared in JGD config, so `act_as` (declared on the holder) cannot express it.

**Alternatives.** Keep the allowance but narrow it to `wif_repos` SAs: still lets a project add links
to JGD SAs. A `deployed_by` on the deployer: the deployer is not a JGD SA. Rejected both.

**repoAdmin pin.** Re-checked: `iam.serviceAccounts.setIamPolicy`/`getIamPolicy` are still needed,
because F5 links and F6 manage the project-made deployers; `update` for F6's description rewrite;
`run.services.create` for F7. Nothing in the pin is dropped; the narrowing is by name and by audit.

**Release.** None yet; consumers (`infra-provisioning` `provision.yml`) stay on the old pin until the
owner asks for a tag.

## 2026-10-20 — sa_audit is role-aware and runs on every Provision run

**What.** `sa_audit` (the detect-only audit of the IAM policy of every DECLARED service account) now
(1) judges `(role, member)` pairs, not members, (2) knows SA-level `resource_roles.service_accounts`, and
(3) runs on EVERY Provision run, dry-run included, as a `::warning::` report. It still FAILS the run only
under `--prune`, and it never mutates in either mode (tests assert zero mutating calls in both).

**Why (adversarial review, critic W3 B2/M1/M5).** The first version accepted any same-org WIF member
whatever role it held. So the identity the audit exists to police could widen itself unseen:
repo-admin binding `roles/iam.serviceAccountTokenCreator` on another SA to its own subject principal
read as OK. It also passed a member of ANOTHER pool whose string merely contained the org, and an
`act_as` holder or `principals:` member holding `roles/owner`. And a project declaring
`resource_roles.service_accounts` failed every `--prune` run with a false UNDECLARED.

**Rules now.** The declared set is built from config as `(role, member)` pairs: `wif_repos` principalSets
and `wif_subjects` principals under `roles/iam.workloadIdentityUser`; `act_as` holders under
`roles/iam.serviceAccountUser`; `resource_roles.service_accounts` and `principals[].resource_roles.service_accounts`
under the roles they name. A pair not declared is UNDECLARED, except a member of THIS project's own pool
(full `projects/<number>/.../workloadIdentityPools/<pool>/` prefix, not an org-name substring) whose repository
is in the project's org holding `workloadIdentityUser`. An SA config links ONLY by `wif_subjects` gets no
such leniency: a repo-wide principalSet (a link added to repo-admin) or another environment is UNDECLARED.
*(The same-org exception is SUPERSEDED 2026-10-20 by "One writer per SA policy": it is deleted; only
declared pairs pass on any declared SA.)*

**Why report on every run.** The plan says "Provision reports". With the failure under `--prune` only and no
schedule running `--prune`, detection was off unless a human remembered. The audit reads one policy per
declared SA and mutates nothing, so it is safe on every run; a warning does not block a dry-run or apply.
`--prune` keeps the failing variant (and now also fails when it examines zero SAs although some are declared:
a check that cannot say how many items it examined is not evidence). Both print "examined N".

**Also.** `tests/test_repo_links.py` was not in `make tests`; it is now.

**Check.** `tests/test_repo_links.py` (role-aware cases, M1, both modes, zero-mutation) and
`tests/test_engine.py` (the handler registry now lists `sa_audit`).

## 2026-10-20 — `wif_subjects` (environment-scoped WIF link) and `sa_audit` (detect-only SA policy audit under `--prune`)

**What.** Two additions to the service-account section of the engine. `wif_subjects: [{repo, environment}]`
on an SA binds `roles/iam.workloadIdentityUser` for the single identity
`principal://iam.googleapis.com/projects/<number>/locations/global/workloadIdentityPools/<pool>/subject/repo:<Org>/<repo>:environment:<env>`
(idempotent, same shape as `wif_repos`). `sa_audit` is a detect-only audit of the IAM policy of every
DECLARED service account; it runs under `--prune` beside the existing audits, reports each binding it
does not recognise, never removes one, and fails the run.

**Why `wif_subjects`.** `wif_repos` binds the repo-wide `principalSet` (`attribute.repository/<Org>/<repo>`),
so a job on ANY branch or workflow of that repo may impersonate the SA. For an SA that can create
service accounts and bind IAM on its own project, that is too wide: a pull-request branch could use it.
The `principal://…/subject/repo:<Org>/<repo>:environment:<env>` member matches only a job that runs in
that GitHub environment, so the environment's required reviewers and branch rule become the gate.
It is a separate key, not a flag on `wif_repos`, so the two member shapes are never confused and an
SA can hold either.

**Why `sa_audit`.** A project's own admin identity may set IAM on its service accounts, so the identity
that benefits from a grant can also widen it. Same reasoning as the provisioner-scope audit: an identity
that can silently "fix" its own drift is not being policed, so this reports and fails and a human
decides. *(Superseded in part by the entry "sa_audit is role-aware and runs on every Provision run"
above: the member-only rule here was too lax and the audit is no longer `--prune`-only.)*

**Why not remove what it finds.** The pruners remove only what this repo can prove it owns. A binding on
an SA that nobody declared may be another subsystem's, or a break-glass grant; deleting it from a
reconcile loop is the failure the conservative pruners exist to avoid.

**Why only under `--prune`.** *(Superseded: it now also reports on every run; only the FAILURE stays
under `--prune`. See the review-fix entry.)* It reads one policy per declared SA, and a failing audit
blocks the run; `--prune` is already the destructive-adjacent path that humans run on purpose.

**Check.** `tests/test_repo_links.py` and `tests/test_engine.py` cover the member shape, idempotence,
and the audit's report-and-fail behaviour.

## 2026-10-19 — Local gate == CI: make ci, ci.yml calls the same targets, pre-push hook

**Decision.** `make ci` runs exactly the checks `.github/workflows/ci.yml` runs, in CI's order, and `ci.yml` calls the same make targets (`venv`, `tests`, `tools`, `actionlint`, `canary`, `shellcheck`, `composite`, `pinned`). A committed `.githooks/pre-push` (installed by `make hooks`) runs `make ci` on the commit being pushed.

**Why.** Local checks were retyped by hand and drifted from `ci.yml`, so PRs went red for checks the local run had skipped. One definition per check (a make target) removes the drift; `tests/test_ci_make_targets.py` fails if a `run:` step is not `make <target>`, or if the Makefile's `CHECKS` and `ci.yml` disagree. Mirrors the same gate in the sibling topology repo.

**Details.** Python deps live in `requirements-ci.txt` (pyyaml, pytest), installed into a gitignored `.venv` locally and by `make venv` in CI. `make tools` fails when the local shellcheck or actionlint differs from CI's pin. The inline `grep -rnP` pin check became `scripts/check_pinned_actions.py`: BSD grep has no `-P`, so run locally it errored and the step still passed. `raven-actions/actionlint` (which installed and ran actionlint) was replaced by a checksummed pinned release install plus `make actionlint`, so CI and laptop run the same command; the version stays 1.7.12. The hook refuses a dirty tree or a pushed ref whose sha is not HEAD, scrubs git's env, and skips pure deletions. No change to `action.yml` or to what any check checks. Consumers pin this action by commit SHA, so merging this changes nothing for them.

## 2026-10-19 — CI pins actionlint and shellcheck

**Context.** `raven-actions/actionlint` is SHA-pinned, but its `version` input defaults to
`latest`, so each run fetched the newest actionlint. It runs whatever `shellcheck` is on PATH,
which is the runner image's copy and moves with each image update. The `shellcheck` job's
bootstrap and composite-action steps used that image copy too. So lint rules could change with no
commit here. Owner decision, 2026-10-19: pin both everywhere in the fleet, starting with the
devops repos; `reusable-workflows` went first (its PR #134, DECISIONS 2026-10-19).

**Decision.** The same change as `reusable-workflows`. `version: 1.7.12` on the actionlint step.
The job's first step downloads the shellcheck v0.11.0 release, checks its SHA-256, asserts
`--version`, and puts it first on PATH, so the bootstrap and composite-action steps use it as
well. actionlint also gets that path explicitly (`flags: -shellcheck=…`), because a wrong path
does not fail: actionlint prints `Rule "shellcheck" was disabled` and exits 0. A canary step after
the action runs the same actionlint binary and shellcheck path on a one-step workflow with a known
SC2086, and fails unless SC2086 is reported. A rule change now arrives only by bumping these
values.

**Not changed.** CI only; the engine and the composite action are untouched, so no release.

## 2026-09-23 — `v1.7.0` cut on `a016dda`: capability expansion, a minor

**What.** Tag `v1.7.0` on `a016dda`, the squash-merge of #21 (`capability:<name>`, entry below).
The consumer already pins that SHA — it was bumped before the tag existed, which is safe
because the pin is the commit, not the name.

**Why a minor.** A config that uses no `capability:` entry expands to exactly the roles it
listed before, so every existing consumer config behaves unchanged; the new syntax only adds.

**`v1` NOT yet moved — the release is not finished.** Moving the alias is a force-push of a tag;
the agent's auto-mode classifier denied it, so it waits on the owner (run the `AGENTS.md`
§Releasing `v1` lines and both `ls-remote` checks). Until then `@v1` serves v1.6.0 — the exact
stranding the 2026-09-06 entry describes. Nothing breaks (the real consumer pins a SHA), which
is precisely why it has to be done on purpose.

## 2026-09-18 — `capability:<name>`: a friendly name for a set of roles, defined next to the configs

**What.** `roles:` entries may now read `capability:observability-read`, expanding to the roles
that capability names. The map is `<config-root>/bootstrap/capabilities.yaml` — the CONFIG
repo's, not this one's.

**Why now.** The post-deploy metrics probe (`reusable-workflows/verify-metrics-arrival.yml`,
shipped the same day) needs a service account that can *both* list metric descriptors and read
Cloud Run logs. No SA in the fleet could do both. Granting that is two roles that only make
sense together, about to be repeated across every project that adopts the probe — which is
exactly when a list of role strings stops being reviewable. `capability:observability-read`
says what the grant is FOR; `[logging.viewer, monitoring.viewer]`, repeated four times, says
only what it is.

**Why the map lives at the CONFIG root and not here.** `core.ROOT` is this repo, and since
ADR-003 Phase 1c this repo is consumed by `infra-provisioning` as a SHA-pinned composite
action. A map here would mean an engine release plus a SHA bump every time someone adds a
capability — which is strictly worse than typing the two roles out, and would have killed the
idea. At the config root, the capability's definition and its first use land in the same PR
and are reviewed together. `config_root()` moved from `provision.py` into `core.py` for this:
providers need it, and importing the CLI from a provider is a cycle.

**Expansion happens BEFORE the per-role binding loop**, so a capability of N roles still emits
N one-role `add-iam-policy-binding` calls. `bootstrap/grantable-roles.txt` states the reason:
`hasOnly()` accepts at most 10 roles, so the allow-list is chunked into separate conditional
bindings, and that only works because every `setIamPolicy` call modifies exactly one role. A
batched capability would satisfy neither chunk and be denied — with an error that looks nothing
like its cause. `test_one_role_per_set_iam_policy_call` still passes unchanged, and
`test_capability_roles_are_bound_one_per_call` is its twin on the new path.

**An unknown capability fails at plan time**, listing the known ones. Note what this is *not*
consistent with: an unknown ROLE is not rejected at plan time at all — it fails later, inside
gcloud. That asymmetry is intentional. A role string is passed through to an API that will
reject it; a capability name is resolved *by us*, and a name we do not recognise resolving to
"no roles" would bind nothing while the config reads as a grant. Shipping that in a change
whose entire purpose is removing a silent-failure mode would be self-defeating, so it raises
`SystemExit` during the dry-run plan, in the style of `_declared_principals`.

**The pruner expands too**, which was the one genuinely dangerous corner. `prune_service_accounts`
asks "which live roles does the config not declare?". Comparing against the unexpanded list
makes every capability-granted role look extra, so the next `--prune` would unbind precisely
what the config just granted — and the plan would read as a correct cleanup.
`test_prune_does_not_unbind_what_a_capability_granted` pins it.

**Rejected:** a bare friendly name in `roles:` (ambiguous with a short role name like
`logging.viewer`, and `_qualify` would turn a typo into `roles/<typo>` and hand it to gcloud);
and a `capabilities:` block inside each `config.yaml` (per-project copies of a fleet-wide
definition is the duplication this removes).

---

## 2026-09-06 — `v1` had been stranded on v1.3.0 for three releases; moved, and the release step given a verify command

**What.** The floating `v1` alias moved from `123ef51` (v1.3.0) to `bdf536a` (v1.6.0), and
`AGENTS.md`'s Releasing section gained a copy-pasteable command block ending in a
**remote** verification.

**What was wrong.** `AGENTS.md` has always said to move `v1` onto each release and to keep it
from disagreeing with the newest `v1.x`. Three consecutive releases — v1.4.0, v1.5.x and
v1.6.0 — did not, so `@v1` served code predating three real fixes: the dry-run trailer that
contradicted its own plan (#17), the WIF provider `displayName` reconcile (#16), and the
metadata reconcile that never converged (#15). For a tool that runs as a consumer's
provisioner SA with IAM-admin rights, the first of those is the worst kind of bug to serve
from a floating pointer: an operator reading "no changes" while changes were planned.

**Why it went unnoticed for three releases, which is the part worth fixing.** The rule was
correct and written down; it simply was not executed, and nothing observed the omission. The
real consumer pins a full commit SHA — so `v1` being stale broke nothing anyone tested, and
the only signal would have been someone manually comparing two refs. A rule whose violation
produces no symptom will drift.

**The fix is a verify step, not a stronger sentence.** The new block ends with
`git ls-remote origin 'refs/tags/v1^{}'` and the same for the version tag, and states that a
release is not finished until both print the same SHA. It checks the **remote**, because the
failure mode is forgetting to push, and a local clone looks correct either way. It also notes
that `tag.annotate` may be enabled globally, which makes a bare `git tag` fail.

**Considered and rejected: retiring `v1` entirely.** Deleting it forces everyone onto an
explicit `vX.Y.Z` or SHA, which is the posture this repo actually wants. But it hard-breaks
any unknown `@v1` consumer instead of silently correcting them, and the README examples use
`@vN` for readability. Measured blast radius made moving it clearly safe: public repo, **0
forks, 0 stars**, and the one known consumer pins a SHA. Retiring it stays available later if
the alias keeps drifting.

**A CI guard was considered and not built** — a job asserting `v1` matches the newest `v1.x`
would catch this mechanically. It is the right end state; it was left out to keep this change
docs-only, and because a tag-push is not a PR event, so the guard needs its own trigger design.

---

## 2026-09-06 — `principals`: a human/group member on one service account, guarded by a file rather than by IAM

**What.** A new top-level `principals:` block, one handler (`ensure_principals`) and one pruner
(`prune_principals`), plus `bootstrap/principal-grantable-roles.txt` seeded with exactly
`roles/iam.serviceAccountTokenCreator`.

**Why.** Every member this provider built was `serviceAccount:{email}` — `ensure_act_as`,
`ensure_wif`, `ensure_resource_roles` and both pruners. A human could therefore be granted
nothing, which is how the consumer shipped three `log-reader` SAs that nobody could impersonate:
`roles/owner` carries `iam.serviceAccounts.actAs` but **not** `getAccessToken`, so every
`--impersonate-service-account` call returned PERMISSION_DENIED. The missing grant is
`serviceAccountTokenCreator` for the person, bound *on* the SA.

**Why not a one-time terminal grant in the consumer.** It would be invisible to the plan, not
prunable, and not covered by "zero drift" — the exact failure `resource_roles` was added to end.

**Why a separate block, not a member type inside `resource_roles`.** `resource_roles` is nested
under the SA that *receives* the access; a human has no owning SA to nest under. More
importantly, `prune_resource_roles`' safety rule — "only ever touch a member that is a service
account THIS config declares" — is what makes it safe against a live project. Admitting humans
would force that rule to grow a second clause inside the function whose blast radius is already
the hardest to reason about. A separate pruner leaves it untouched and gives the new member type
its own narrower rule.

**The residual risk, stated rather than mitigated.** `grantable-roles.txt` is enforced by an IAM
Condition (`modifiedGrantsByRole`) and a role missing from it is denied by GCP. That attribute
covers **project/folder/org** allow policies only — a service-account resource policy has no
equivalent, so a provisioner holding `iam.serviceAccountAdmin` is unconditioned here.
`principal-grantable-roles.txt` is therefore a CI gate and a review artifact, not a security
control: a config naming `roles/owner` under `principals` is caught by the consumer's
`tests/test_configs.py`, by the reviewer, and by nothing else. This is the posture every
resource-scoped SA binding has always had; what is new is a **human** on the receiving end,
which is a genuine widening and the reason the allow-list starts at one role and the kind is
restricted to `service_accounts`.

**Alternatives rejected.** (a) No allow-list, rely on review alone — nothing then fails in CI, and
the diff that widens this is exactly the diff that most needs a mechanical check. (b) Open all
five `_RESOURCE_KINDS` to human principals — adding a kind later is a one-line change; opening
them all in the same commit is not a decision anyone made. (c) Accept `group:` only, to force the
group shape from day one — that blocks the immediate unblock on creating a group first; the
schema accepts `group:` so the migration is a config edit when a second person needs access.

**Guarded by.** `tests/test_engine.py` — twelve new cases, including
`test_prune_principals_leaves_foreign_human_bindings` (two human subjects, so it cannot pass
vacuously) and `test_principal_grantable_roles_is_seeded_with_exactly_token_creator`, which turns
widening the file into a deliberate test edit. `test_handlers_are_access_only` was updated
deliberately: growing that set is a scope decision by design. The scope line itself is unmoved —
`principals` grants access and creates nothing. Full reasoning in the consumer's ADR-008.

---

## 2026-09-05 — RCA: the run trailer was a fixed string, so it contradicted the plan above it

**Symptom.** A prune dry-run planned a removal and then closed by denying it. On
infra-provisioning run 33943386538 the body printed
`~ would unbind roles/artifactregistry.repoAdmin from github-cleaner` and the last line read
`prune dry-run complete — no removals.` The additive branch had the same defect: run
33943215546 planned `~ would bind roles/artifactregistry.admin → github-cleaner` and closed
`dry-run complete — no changes.` An operator who trusts the summary over the body concludes the
prune is a no-op and skips it — and skipping *this* prune would have stranded a binding, because
removing the role from the allow-list first makes it undeletable by the fleet SA.

**Root cause.** `provision.run()` selected the trailer from `prune`/`DRY` alone
(`provision.py:93`) — the flags describing what the run was *asked* to do — with no reference to
what it actually reported. The phrase "no removals" was therefore never a finding; it was a
label on a mode, and it was printed identically whether zero or fifty removals were planned. The
originating mistake is asserting an outcome next to the evidence rather than deriving it from
the evidence.

**Why it wasn't caught.** The test suite drove handlers directly (`drive()` calls one handler
and asserts its printed lines) and never called `provision.run()`, so no test had ever observed
a trailer. The output was also self-consistent in the common case — most runs genuinely plan
nothing, so the string was right for the wrong reason on almost every run anyone looked at.

**Fix.** `core.do`/`core.undo` are the only places a mutation is ever printed, so they now
increment `core.MUTATIONS`; `run()` resets it and derives the trailer from the count
(`prune dry-run complete — 1 removal planned.`). This makes the summary consistent with the body
*by construction* rather than by the author remembering to keep them in step — the same
correction as the [2026-08-23 dry-run anchor
RCA](#2026-08-23--rca-a-dry-run-anchor-printed--so-it-read-as-if-it-had-changed-something),
where reporting also drifted from what the run had done.

**Prevention.** Four tests, driving `provision.run()` end-to-end against a stub provider — the
outermost level where a trailer is observable. Two are the red repros (one per branch), one
pins the zero case so the fix cannot simply invert the bug, and one guards the counter against
leaking between runs, since it is module state.

## 2026-08-24 — `resource_roles` grows pub/sub and Artifact Registry kinds

**Decision.** `resource_roles` accepts three more kinds — `pubsub_topics`,
`pubsub_subscriptions` and `artifact_repositories` — alongside the original `secrets` and
`service_accounts`.

**Why.** The kinds shipped in ADR-005 were the two we happened to need that week, not a
considered boundary. Everything the ADR says about secrets is equally true of a topic: it is
an **app-owned resource** the broker only ever *binds* on, and a grant on it was invisible to
the plan, unprunable, and **not covered by "zero drift"**. Leaving the other kinds out meant
the honest answer to "is this project's access fully described?" stayed *no* for any project
using pub/sub or GAR — which is all of them.

A live read of a consumer project while scoping this proved the gap is not theoretical: a topic
still carries `roles/pubsub.publisher` for a deleted `*-api-run` service account, the
**pre-rename** SA (`deleted:` principal, residue of the 2026-08-20 `<component>-<role>`
rename). Four months of clean project-scope plans could never see it, because it is not a
project-scope binding.

**Shape.** No new code paths — `_RESOURCE_KINDS` is a table, and these are three more rows.
That is the point of the table, and it is the argument for having generalised `act_as` into
`resource_roles` rather than special-casing secrets.

**The one wrinkle: GAR needs a location.** `gcloud artifacts repositories describe backend`
fails *argument parsing* ("Failed to find attribute [location]") before it reaches the API — a
repository is per-location and a bare name is ambiguous. Options considered:

1. **A separate `location:` key per repo** — makes the value a mapping instead of a role list,
   so this one kind stops looking like every other kind.
2. **Default the location** from a project-level setting — a wrong default binds IAM on a repo
   the operator did not mean, silently, and only in projects that have several.
3. **Encode it in the key: `<location>/<repo>`** ← chosen. The key stays a plain string, the
   value stays a role list, and the engine builds the fully-qualified
   `projects/<p>/locations/<l>/repositories/<r>` — which gcloud accepts as the positional and
   which already carries the project, so `--project` is not passed alongside it. A key with no
   location **fails loud at plan time**, consistent with how an absent resource is handled.

**`_FOREIGN_ROLES` is empty for all three.** That set exists because an SA named under
`resource_roles` is often an `act_as` target too, and `serviceAccountUser` there belongs to
another subsystem. No subsystem writes bindings on topics, subscriptions or GAR repos, so
nothing is exempt and the pruner sees all of it. Revisit if one ever does.

**Also fixed here:** an unbound resource prints a bare `,` under the engine's flatten+csv
format pair (seen live on both GAR repos and on an unbound subscription). `resource_policy`
split that into a `('', '')` pair. It was harmless in both callers by luck — `ensure` compares
against a member and `prune` skips anything not `serviceAccount:` — so this is hardening, not
a bug fix. Filtering it at the seam means the next kind cannot inherit the trap.

**Not done:** no config declares the new kinds yet. Adopting them in consumer configs —
and deciding whether that stale `deleted:` topic binding gets pruned — is a separate,
apply-bearing change.

---

## 2026-08-24 — RCA: the engine test runner sat mid-file, so 20 of 37 tests never ran

**Symptom.** `python3 tests/test_engine.py` printed `17/17 passed` and CI was green — while
the file defined **37** tests. The 20 below the runner had never executed, including *every*
`resource_roles` test (the whole of ADR-005) and the `jgdSecretIamAdmin` /
`provisioner_kept_roles` tests written for v1.2.0. Found on 2026-08-24 when new tests appended
to the file were Red-by-construction and the suite still reported all-pass.

**Root cause.** The `if __name__ == "__main__":` block collects tests with
`[v for k, v in sorted(globals().items()) if k.startswith("test_")]` — a snapshot of
`globals()` **at the moment it runs**. Python executes top to bottom, so it can only ever see
definitions *above* it. The block sat at line 264 of 439. Every test appended afterwards
landed below it and was silently invisible. Nothing appends to `globals()` retroactively, so
the failure is total and permanent for anything below that line.

**Why it wasn't caught.** The runner reports `N/N passed` where **N is what it collected**,
not what the file defines. A denominator computed from the same wrong set can never disagree
with itself, so the output looked healthier the more tests it dropped. The two later suites
(`test_kubernetes.py`, `test_anchor.py`) happen to keep their runner last and are unaffected —
verified, not assumed. This is the "a green tick means the check did not run" class: the gate
stopped checking and said nothing.

**Fix.** Move the block to the end of the file, with a comment saying it must stay there and
why. Also broadened its `except AssertionError` to `except BaseException`, so a handler that
raises `SystemExit` (several fail-loud paths do, by design) fails **one** test instead of
aborting the whole suite at that point — the same under-reporting failure by a different
route. With both fixed: 37/37 collected, 30 passing before the new feature landed, 37 after.

**Prevention.** The structural fix is the comment plus the end-of-file placement; a test that
asserts its own collection count would just be another number derived from the same snapshot.
The honest guard is the one now in place: the runner cannot silently under-collect when there
is nothing below it, and CI fails loudly on an unexpected exception rather than stopping.

---

## 2026-08-23 — RCA: a dry-run anchor printed `+`, so it read as if it had changed something

**Symptom.** `DRY_RUN=1 ./anchor.sh` printed 14 yellow `+` lines — the same vocabulary a real
run uses for "created it" — and printed **no** `~ would:` line for the `jgdSecretIamAdmin`
custom role or the WIF impersonation binding. The operator's one pre-flight check before a
fleet-wide IAM change read as a run that had already mutated, while silently omitting two of
the things it was about to do. Found while reviewing the v1.2.0 custom-role work; the defect
is older than that work and affects both `anchor.sh` and `fleet-anchor.sh`.

**Root cause.** Two independent mistakes, both from treating `do_or_dry` as if the dry-run
gate lived inside the *call site* rather than inside the *helper*:

1. `do_or_dry ... >/dev/null && add "…"` — the `>/dev/null` belongs to the whole `do_or_dry`
   invocation, not to the `gcloud` inside it. It was there to swallow gcloud's chatter on a
   real run; in dry-run there is no gcloud, and the only thing on stdout is the `~ would:`
   announcement, so the redirect ate exactly the line it must not.
2. `add` was unconditional. `do_or_dry` returns 0 in dry-run (nothing ran, nothing failed),
   so `&& add` always fired — and the four call sites that put `add` on its own line never
   consulted `DRY_RUN` at all.

**Why it wasn't caught.** The bootstrap scripts had **no behavioural test** — CI ran
`shellcheck bootstrap/*.sh`, which checks that the shell is well-formed, not that a dry run
tells the truth. Both symptoms are visible only by *running* the script, and running it
appeared to need GCP access, so nobody did. And the failure is a silent lie rather than an
error: every dry run "worked".

**Fix.** The gate moves entirely into the two helpers. The script saves its own stdout as
fd 3 (`exec 3>&1`) and `do_or_dry` prints its `~ would:` line there, so no call site's
redirect can hide it; `add` returns early when `DRY_RUN=1`, since `do_or_dry` has already
announced the intent. No call site changed — which is the point: 20-odd sites cannot each be
relied on to remember the rule.

**Prevention.** `tests/test_anchor.py` runs **both** anchors end-to-end with a stub `gcloud`
on `PATH` that answers every read as "absent", and asserts: no `+` in dry-run, a `~ would:`
line for each of the two previously-swallowed operations, zero gcloud mutations in dry-run —
and, so the guard cannot swing the other way, that a real run *does* still print `+` and
*does* mutate. Wired into CI's engine-test job. The stub also removes the "you need GCP to
run it" excuse: these scripts are now testable like any other code.

---

## 2026-08-23 — the provisioner gets a custom role for secret IAM, because `projectIamAdmin` stops at the project

Found the only way it could be: the **first real apply** of `resource_roles.secrets`, running as
the provisioner SA in CI, failed `PERMISSION_DENIED` on `secretmanager.secrets.get`.

**Problem.** This engine's central claim about the provisioner is that it *"GRANTS roles to app
SAs via `projectIamAdmin` without HOLDING them"*. That is true — for **project-level** bindings,
which need only `resourcemanager.projects.setIamPolicy`. It does not generalise to a resource.
Binding a role on a **secret** needs `secretmanager.secrets.setIamPolicy` **on that secret**, and
reading the policy first needs `secrets.get` / `secrets.getIamPolicy`. `projectIamAdmin` confers
none of the three. So `resource_roles.secrets` shipped in v1.1.0 could be *declared* and *planned*
but never *applied*.

(`resource_roles.service_accounts` works untouched: `iam.serviceAccountAdmin`, already in the
kept-set, includes `serviceAccounts.get`/`setIamPolicy`. The gap is specific to secrets.)

**Why not `roles/secretmanager.admin`.** It includes `secretmanager.versions.access`. Granting it
would let the identity broker — an SA that every consumer's CI can reach through WIF — read every
secret **payload** in the fleet. That trades a provisioning convenience for the crown jewels. No
predefined role offers `setIamPolicy` without payload access; this was checked against
`includedPermissions`, not inferred from names.

**Decision.** A project-scoped **custom role**, `jgdSecretIamAdmin`, with exactly three
permissions — `secretmanager.secrets.get`, `.getIamPolicy`, `.setIamPolicy` — created and
**reconciled** (not merely created) by the anchor scripts, which a human already runs once with
Owner. It cannot create, delete, or read a secret; it can only manage who may access one.

Not to be confused with `jgdSecretsProvisioner`, removed 2026-07-01 when this repo stopped
creating secrets. That role created them. This one deliberately cannot.

**Mechanism.** `provisioner-roles.txt` stays the single source of truth and gains a `{project}`
placeholder: a line carrying it is a project-scoped custom role, substituted by both the shell
and the engine. Three consequences fell out and are handled:

- `fleet-anchor.sh` grants at folder/org scope too, where a project-scoped custom role **does not
  exist**. Those grants are skipped there and made per-project instead.
- `prune_provisioner` compares against the live policy, which reports custom roles as
  `projects/<p>/roles/<id>`. Without substitution it would unbind the role the anchor had just
  granted, on every run. `provisioner_kept_roles()` now takes the project.
- `_qualify()` prefixed anything without a `roles/` prefix, so a custom role became
  `roles/projects/...` — rejected by gcloud only at apply time. It now leaves any
  `.../roles/...` alone, and the two open-coded copies of that logic were folded into it.

**Tradeoff.** A custom role is one more object to reconcile, and it puts a *definition* in the
anchor script rather than in config. That is the cost of least privilege here: the alternative is
a predefined role that reads secret payloads. The permission set is reconciled on every anchor
run, so adding a permission later reaches projects anchored earlier.

**Verified.** 59 tests pass (3 new: the qualifier, the substitution, and a `prune_provisioner`
guard proving the custom role survives a prune). `shellcheck` clean on both anchor scripts —
including no `tr` set-vs-word trap, using `--format='value[delimiter=","]'` so the separator is
deterministic rather than guessed (the SC2020 lesson of 2026-07-24).

---

## 2026-08-23 — RCA: `prune_resource_roles` planned to tear down every `act_as` grant

Found in the first dry-run of `resource_roles` against a live project, before any apply.

**Symptom.** `provision.py <project> --prune` planned four unbinds where two were expected:

```
~ would unbind roles/iam.serviceAccountUser on service account api-run from github-releaser
~ would unbind roles/iam.serviceAccountUser on service account api-run from github-rotator
```

Those two are the project's **`act_as` impersonation grants**. Applying that plan would have
stopped both CI identities from deploying Cloud Run as the runtime SA — a live outage, from the
pruner shipped one commit earlier.

**Root cause.** `prune_resource_roles` treated *every* binding on a named resource as its own to
reconcile. Its keep-rule was "is this member an SA this config declares, and is this exact
(resource, role, member) triple declared under `resource_roles`?" An `act_as` grant satisfies the
first half and fails the second — it is declared under `act_as:`, a different subsystem — so it
read as undeclared drift. The `api-run` SA is both an `act_as` target and (now) a `resource_roles`
resource, and nothing in the pruner knew the difference.

**Why it wasn't caught.** Every unit test drove one subsystem in isolation against a hand-written
policy fixture, and no fixture mixed subsystems: the `resource_roles` fixtures contained only
`resource_roles` bindings. The bug lives exactly in the overlap, which is a shape the test data
never had. `prune_act_as` had the mirror-image protection (it only touches serviceAccountUser)
purely because it was written to do one role — the invariant was never stated, so the new pruner
did not inherit it.

**What did catch it:** running the dry-run against a real project before applying. Dry-run is
accurate by construction here, so the plan showed the real bindings a fixture had never modelled.

**Fix.** An explicit `_FOREIGN_ROLES` table: bindings whose (kind, role) belongs to another
subsystem — `iam.serviceAccountUser` (act_as) and `iam.workloadIdentityUser` (wif) on
`service_accounts` — are skipped by `prune_resource_roles`. `deleted:` principals are exempt from
the exemption: no subsystem wants a dangling identity, and `prune_act_as` only ever touches
members it owns, so nothing else would ever clear one.

**Prevention.** Two regression tests, both red before the fix. One drives `prune_resource_roles`
against a policy carrying act_as and wif bindings and asserts it plans nothing; the other asserts
a `deleted:` holder of a foreign role IS still pruned, so the exemption cannot be widened into a
leak. The invariant is now written down in the docstring: **a pruner reconciles only the bindings
its own subsystem declares.** Any future pruner that names a shared resource inherits the rule.

---

## 2026-08-23 — `resource_roles`: bind a role on one resource, because project scope was the only scope

**Problem.** The gcp provider could bind IAM at **project scope only**. `act_as` was the single
exception, and it is hard-wired to one role (`iam.serviceAccountUser`) on one kind of resource.
That had two consequences, and the second is the worse one:

1. **It pushed configs toward over-granting.** An SA that needs `setIamPolicy` on exactly one
   service account had no way to say so, so it got project-wide `iam.serviceAccountAdmin`. Paired
   with `resourcemanager.projectIamAdmin` that is a full project-takeover primitive, and the
   consumer had exactly that live on a CI rotator impersonable from two repos.
2. **It made "zero drift" quietly narrower than it sounds.** Operators still needed those grants,
   so they bound them by hand at resource scope, where the engine could not see them. A clean
   dry-run said nothing about them: not planned, not pruned, not reported. In the consumer's fleet
   that turned out to be a `secretmanager.admin` on one project's secret and three more grants on
   another's — all real, all invisible.

**Decision.** A fourth subsystem, `resource_roles`, declared on the SA that receives the access:

```yaml
resource_roles:
  service_accounts: { app-run: [iam.serviceAccountAdmin] }
  secrets:          { app-env: [secretmanager.admin] }
```

It is a generalisation of a shape the provider already had rather than a new concept — `act_as`
is exactly a resource-scoped binding — so it costs one handler, one pruner, and no change to
`core.py`, the CLI, or the provider contract.

**The scope line is unmoved, and that is deliberate.** ADR-001 says this engine brokers *access*;
app repos own *resources*. `resource_roles` binds ON a resource and **never creates one**. An
absent target raises, with a message naming the app repo as its owner. The tempting alternative —
skip a missing resource with a warning — was rejected: it makes a clean plan a lie about access
that does not exist, which is the one property this engine sells.

**Prune conservatism.** Only resources the config *names* are examined, so blast radius is bounded
by the config rather than by everything in the project. Within those, a member is touched only if
it is an SA this config declares — same rule as `prune_act_as`. The one addition is `deleted:`
principals: they reference an identity that no longer exists, cannot be a legitimate grant, and
are the residue an SA rename leaves behind. Humans, Google-managed service agents, and SAs from
other projects are never touched.

**Tradeoff.** One extra `get-iam-policy` read per named resource per run, and a config that can
now fail the whole plan on a missing secret. Both are the intended shape: the read is what makes
the grant visible at all, and failing closed on a missing resource is the point.

**Verified.** 54 tests pass (8 new, written failing first). The live gcloud output shape the
pruner parses — `--flatten='bindings[].members' --format='csv[no-heading](bindings.role,bindings.members)'`
— was captured from a real secret policy before the parser was written, not guessed; the fixture
in `test_prune_resource_roles_removes_undeclared_owned_sa` is that exact output.

---

## 2026-08-21 — caller inputs move to `env:`; CI grows actionlint and lints `action.yml` itself

Found in an org-wide cleanup review of the four `Just-Git-Dev` repos.

**`action.yml` spliced caller inputs into the shell.** The Provision step interpolated
`${{ inputs.project }}`, `${{ inputs.apply }}`, `${{ inputs.prune }}` and
`${{ inputs.only }}` directly into its `run:` body. GitHub expands `${{ }}` into the
program *text* before bash parses it, so a value containing a quote or `$(…)` is code, not
data. These inputs arrive from a consumer's `workflow_dispatch` — from whoever can click
Run — and this action executes as their provisioner SA with IAM-admin rights. All four now
arrive as `env:` vars, the way `config-root` already did. `github.action_path` stays
interpolated: the runner sets it, not the caller.

Nothing was exploitable today, and that is the point of doing it now. The fix is two lines
per input and it removes the shape, so no future value has to be audited for it.

**CI never lint-checked this repo's own shell.** The `shellcheck` job ran
`shellcheck bootstrap/*.sh` — the two anchor scripts a human runs once — and nothing else.
The `run:` bodies in `ci.yml` and, more importantly, in `action.yml` were unchecked. Added
actionlint (SHA-pinned `raven-actions/actionlint@3d39aea`, matching the two consumer repos)
for the workflows.

`action.yml` needed its own step, because **actionlint lints workflows and does not read
`action.yml`** — a composite action is the one file in a repo like this that is guaranteed
to run in someone else's cloud, and it was the one file no linter looked at.
`scripts/extract_action_shell.py` pulls the `run:` bodies into one script and shellchecks
it. Two details it has to get right, both learned by hitting them: each body is wrapped in
a subshell so one step's `set -e` does not leak into the next (the runner gives each step
its own shell), and `${{ … }}` is replaced with a placeholder first — shellcheck reads it
as a malformed parameter expansion and fails SC2296, which is exactly why actionlint
substitutes expressions before it shellchecks a workflow body.

**The pin gate now scans `action.yml` too.** It only looked at `.github/workflows`, so a
`uses:` added to the composite action — the code that runs inside every consumer's
provisioning job — would have been unguarded by the job whose whole purpose is guarding it.

**Also in this pass:** `CODEOWNERS` and `.github/dependabot.yml` (both matching
`reusable-workflows`; dependabot bumps a pinned SHA *and* its `# vX.Y.Z` comment, so pinning
costs nothing to maintain), and an `AGENTS.md` — the org's convention, adopted here so the
three repos stop each using a different filename for the same thing.

**Repo settings changed alongside this, outside the diff:** `main` is now protected (PR
required, the three CI jobs required, admins not exempt) — it had no protection at all while
carrying a floating `v1` tag — and `v1.0.2` was cut so the `v1` alias points at a real semver
tag rather than an untagged commit.

---

## 2026-08-20 — SHA-pin this repo's own actions and enforce it in CI

**Context.** Both consumer repos (`infra-provisioning`, `reusable-workflows`) pin every
third-party action to a full commit SHA and enforce it with a CI job that rejects any
`uses: owner/repo@<non-40-hex>`. This repo did not — it used `actions/checkout@v5`,
`actions/setup-python@v5`, `google-github-actions/auth@v3`, `setup-gcloud@v3`.

**Why it matters more here than it looks.** This repo is now *on the supply chain* of every
consumer that pins the action. A moved tag in **our** workflows is one more way to change what
runs against **their** cloud — and the engine here mints cloud credentials and rewrites IAM.
The exemption was never justified; it was just never noticed. Surfaced while dogfooding the
action from `infra-provisioning` (that repo's TODO, 2026-08-20).

**Decision.** Pin all seven references to full SHAs (verified against upstream's tag →
commit mapping, and identical to what `infra-provisioning` already pins), and add the same
`third-party actions are SHA-pinned` job so the rule is enforced rather than remembered.
Also set `defaults.run.shell: bash` — GitHub's implicit default omits `pipefail`.

**Including the scaffold's self-reference.** `.github/workflows/provision.yml` is the caller a
new adopter copies via "Use this template", and its `uses:` pointed at our own `@v1`. Pinned to
`b35575b…` (`v1.0.1`) too. A tag there would be *teaching* the mutable-ref habit to every
adopter, and this repo has just demonstrated what a stale `@v1` costs: it sat three releases
behind the code it was extracted from. Adopters bump the SHA and the trailing comment together.

**Not done:** the `v1` alias still exists and still moves. It is the documented entry point in
the README and removing it is a breaking change for anyone already pinned to it. The gate makes
*our* references honest; consumers still have to choose a SHA.

## 2026-08-20 — port the two mutation-path engine fixes from the consumer; release v1.0.1

**Context.** This repo was extracted from `Just-Git-Dev/infra-provisioning` on 2026-07-14
(ADR-003 Phase 1c) and tagged `v1.0.0` / `v1`. It has not moved since. The consumer, still
running its **vendored** copy of the same engine, fixed two real bugs on 2026-07-24
(`dc66922`, RCA in that repo's `DECISIONS.md`). Those fixes never reached here, so the
published action was **behind the code it was extracted from**.

That is the blocking issue for the Phase 1c dogfood: pointing `infra-provisioning` at
`@v1` would delete its fixed vendored engine and call a buggy one — a silent regression of
two shipped fixes.

### RCA

- **Symptom.** `gcloud iam service-accounts create` failed with `INVALID_ARGUMENT`, and the
  engine printed nothing useful — the failure was invisible in the workflow log.
- **Root cause (two, stacked).**
  1. `providers/gcp.py` truncated the SA description to `[:100]` **characters**; GCP's
     `displayName` limit is 100 **bytes**. A description containing multibyte characters
     (an em-dash, 3 bytes) produced a >100-byte value and the create was rejected.
  2. `core.do()` / `core.undo()` called `run()` bare. `subprocess.run(check=True)` raises
     `CalledProcessError`, whose `stderr` was never read — so the real gcloud message was
     lost. `core.read()` had been fail-loud since ADR-003; the mutation path had not.
- **Why it wasn't caught.** The whole test suite drives handlers in **dry-run**, where
  `core.do` returns before `run()` is ever called. No test exercised the mutation path at
  all, so neither bug was reachable from CI. This is the same reason the dogfood's
  "zero `~ would` = parity" gate cannot catch it: dry-run withholds exactly the code that
  is broken.
- **Fix.** Truncate on the encoded byte string and drop a partial trailing multibyte char
  (`.encode()[:100].decode("utf-8", "ignore")`); wrap `run()` in `do`/`undo` and
  `sys.exit()` with gcloud's stderr, mirroring `core.read`.
- **Prevention.** Two regression tests in `tests/test_engine.py` that run with
  `core.DRY = False` — `test_do_surfaces_gcloud_stderr_on_failure` and
  `test_service_account_display_name_truncated_by_bytes` — the suite's first coverage of
  the apply path.

**Decision.** Port the fixes verbatim rather than re-deriving them, and verify by
**byte-identity**: `engine/core.py` and `engine/providers/gcp.py` are now `diff`-clean
against `infra-provisioning@main`. `engine/provision.py` deliberately stays divergent —
it carries the `--config-root` decoupling that only exists here, which is the extraction
itself.

**Alternative rejected.** "Fix it in the consumer's next release instead." There is no
consumer release — the consumer *is* the vendored copy. Leaving the drift means every
future adopter of `@v1` gets the bugs.

**Consequence.** Released as **`v1.0.1`**; `v1` moved to it. Callers should pin the
commit SHA with `# v1.0.1` in a trailing comment (the org's supply-chain rule), not the
mutable tag.
