# AGENTS.md — infra-provisioning-template

Guidance for coding agents working in this repo. (`CLAUDE.md` is not maintained separately —
Claude Code reads this file. One convention across the `Just-Git-Dev` org.)

## What this repo is

A **topology-free** provisioning engine, published two ways: a composite action
(`Just-Git-Dev/infra-provisioning-template@v1`) and a GitHub template. It carries **zero**
project ids, service accounts, or secrets — consumers supply all of that as
`projects/<key>/config.yaml` in their own repo.

Its first and currently only consumer is the private `Just-Git-Dev/infra-provisioning`,
which pins a **full commit SHA**, not `@v1`.

## The rules that matter here

- **This repo is on a consumer's supply chain.** The action runs as their provisioner
  service account, with IAM-admin rights over their projects. Third-party actions are
  SHA-pinned (CI job `third-party actions are SHA-pinned` enforces it across
  `.github/workflows` *and* `action.yml`), and a `run:` body must not `curl | bash`
  anything — the pin gate (`make zizmor`) audits `uses:` refs and cannot see what a step downloads.
- **Caller-controlled values reach the shell via `env:`, never `${{ }}` interpolation**
  into a `run:` body. Interpolation splices the raw string into the program text before
  bash sees it. `github.*` context set by the runner is fine to interpolate.
- **Dry-run is the default and it is accurate.** Existence is checked; only mutations are
  withheld. A `~ would` line is a real change an apply would make, so **zero `~ would`
  lines = zero drift**. Never add a code path that makes dry-run guess.
- **The engine only owns objects it can drift-detect honestly.** That is why it provisions
  Namespace/RBAC/KSA/Service/Ingress but *not* the Deployment or ConfigMap/Secret — it
  selects the workload from outside, by label or name, so it never fights the consumer's CD.
- **Access, never resources.** The gcp provider brokers who-may-do-what: `service_accounts`,
  `act_as`, `resource_roles`, `wif`. `resource_roles` binds a role ON a resource (a secret, a
  single SA) and deliberately does NOT create one — an absent target fails loud. Adding a
  handler that CREATES an app-owned resource crosses the ADR-001 line and needs a decision,
  not just a commit; `tests/test_engine.py::test_handlers_are_access_only` guards the set.
- **`baseline` is the one owner-ruled resource exception** (ADR-016, in the config repo): a per-project
  API list and KMS key rings/keys, create/enable only, first in `HANDLERS`, `--prune` report-only. Never
  add a disable/delete/destroy path to it. A `deployed_by` deployer also gets the org role
  `deployerReader` (R13), org taken from `provisioner.scope`.
- **Account-set roles** (`project.account_set_roles`) give a project role to EVERY service account of
  the project (`principalSet://cloudresourcemanager.googleapis.com/projects/<number>/type/ServiceAccount`).
  A role must be in the config root's `bootstrap/account-set-grantable-roles.txt` AND
  `grantable-roles.txt`; no capabilities. Key absent: the set is neither read nor written. `[]`: this
  config owns the set and wants no role on it (the way back: set `[]`, prune, drop the key).
  `ensure_service_accounts` binds one role per call, the prune removes an undeclared grantable one,
  and `sa_audit` accepts only a declared, unconditional pair on THIS project's set.
- `--prune` runs only the removal steps, never the add steps. Where one grant replaces another, go in this order: apply without `--prune`, read the new grant back, then `--prune`. This holds for set roles and `used_by` above all.
- **`job_audit` is named-only** (`NAMED_ONLY`, never in `HANDLERS`/`PRUNERS`): it runs only under
  `--only job_audit`, because the provisioner may not list Jobs and `sa_audit` runs on every apply. It
  mutates nothing. A line on a Job's access list passes only when `resource_roles.run_jobs` declares it,
  or, in the project-owned mode, when it gives an executor role to the marked `<job>-invoker` of that
  Job. **Stated limit:** in the mode the rule goes by names; a marked account named
  `<other-job>-invoker` on its own Job passes. The project's own report covers that. Also: gcloud makes one
  list call per run and follows no continue token; and a project with the Run API off is counted as 0 Jobs
  because none can run there, not because none can exist.
- **Hand-over** (`handover: project-owned | withdrawn` on a `service_accounts` entry) writes the
  `[project-owned] ` mark once, on an account that already exists (never creates). The text is written
  exactly: no provenance suffix, never clipped, at most 240 bytes; `handover_deployer` gives the text of
  the `deployed_by` account, which must be exactly one (one text cannot belong to two accounts). A marked account under an entry without `handover` (mode off) stops the run,
  so the way back is `withdrawn`, apply, then drop the keys. Grants, audits and pruners read the entry as
  before. `tests/fixtures/handover-cases.json` is shared with the register workflows; do not edit it alone.
- **A baseline KMS key names who uses it** (`used_by` on the `baseline.kms` mapping): each name gets
  `roles/cloudkms.cryptoKeyEncrypterDecrypter`, bound by `resource_roles` (after the accounts exist). A
  name must be a declared, not-retired account or a live marked one. It only adds. A holder of that role that no `used_by` or `resource_roles.kms_keys` line names is warned about. `--prune resource_roles` removes its line only when the account is declared in `service_accounts` and the key is also named under some `resource_roles.kms_keys`; otherwise a person removes it. The check covers every baseline key, but only while some key carries `used_by`: after the last `used_by` in the config is removed, nothing is read or warned.
- **`resource_roles` kinds with a location in the key.** `artifact_repositories` is
  `<location>/<repo>`; `run_services` is `<region>/<service>` (exactly one `/`; gcloud args
  `run services <verb> <service> --region <region> --project <p>`, because `describe` refuses a
  full resource name; absent marker `Cannot find service`); `kms_keys` is
  `<location>/<keyring>/<key>` (exactly two `/`; full-name ref, no `--project` in the read args);
  `run_jobs` is `<region>/<job>` (one `/`; args `run jobs <verb> <job> --region <region> --project <p>`;
  absent marker `Cannot find job [`); `cloudtasks_queues` is `<location>/<queue>` (one `/`; args
  `tasks queues <verb> <queue> --location <location> --project <p>`; absent is `NOT_FOUND`, already a
  marker). A malformed key
  fails loud. Every kind needs a `_FOREIGN_ROLES` entry (empty set for these four). None is
  allowed under `principals:` (ADR-008). Their grants need the project-scoped custom role
  `jgdResourceIamAdmin` (listed in `bootstrap/provisioner-roles.txt`, twin of `jgdSecretIamAdmin`);
  `cloudtasks_queues` needs `jgdQueueIamAdmin` instead (its permissions are TESTING-level, so it is a separate role);
  `artifact_repositories` needs `jgdGarIamAdmin` (repositories get/getIamPolicy/setIamPolicy/list + locations.list).
- **`foreign_members` may carry `resource_roles`** (only `artifact_repositories`, roles from
  `foreign-grantable-roles.txt`), beside or instead of project `roles`. Ensure binds per repo with
  the foreign member (never an own SA's email). `--prune foreign_members` lists EVERY AR repo in
  the project and removes a declared member's binding config no longer lists; a configured repo
  absent from that list fails the run (positive control), never "nothing to remove".
- **`image_consumers` derives registry readers; never hand-copy them.** It reads the consumer's
  sibling config (`<config-root>/projects/<key>/config.yaml`) and grants repo-scoped
  `artifactregistry.reader` to its Cloud Run agent, the `deployed_by` deployers of its `<d>-run`
  SAs, and the SAs whose `act_as` names a `<d>-run` SA. A derived member hand-written under
  `foreign_members` fails the run. Prune withdraws a consumer identity that is no longer derived.
  After an apply, a Policy Troubleshooter read-back must print `N of N` (UNKNOWN = CANNOT-VERIFY = fail).
- **`prune_wif` owns `workloadIdentityUser`; the own-pool prefix is the ownership proof.** It
  removes a member only from a DECLARED SA, only if the member starts with THIS project's pool
  prefix (`principal[Set]://iam.googleapis.com/projects/<num>/locations/global/workloadIdentityPools/<pool>/`),
  and only if config no longer declares it. ANY undeclared own-pool member goes, including types
  `ensure_wif` never writes (`attribute.repository_owner`, `/*`, `subject/...`): owner ruling.
  Any other member is "not ours, kept"; a CONDITIONAL binding is reported and kept. `retire: true`
  declares no members (and runs `validate_retired`). No `wif.pool` -> skip. The validated
  `_project_number` wins over `project.gcp_number`. Prints `examined N SAs, M wif members` every
  run. `sa_audit` stays report-only.
- **`human_managed_roles` are declared, never granted.** `[{role, condition: {title, expression}}]`
  per SA; the engine never adds or removes them and `grantable-roles.txt` stays unchanged. The
  audit treats an exact match as ok, ANY other live conditional binding of that role (also beside
  the exact one) as `human-managed binding drifted`, the same role held unconditionally as stray,
  and a declared-but-absent entry as `human-managed binding missing` (fails the audit). A role
  both human-managed and wanted exits at plan time. `prune service_accounts` removes only
  UNconditional bindings (deduped to one unbind per role); a conditional binding of any role is
  reported `not engine-owned, kept`, never planned for removal.
- **One writer per service-account policy** (owner ruling 21). Every SA declared in config is
  written ONLY by this engine; the project's own automation writes only `<deployable>-deployer`
  SAs. `sa_audit` therefore has no same-org allowance: on a declared SA only declared
  `(role, member)` pairs pass. A runtime SA names its project-made deployers with
  `deployed_by: [<d>-deployer]` (entries must end `-deployer`; `ensure_act_as` binds them as
  `serviceAccountUser`, `prune_act_as` never removes them). A Google-managed service agent is
  DECLARED (not written, phase 1) with `service_agents: [pubsub]` on a `<d>-run` SA: the allowlist
  `SERVICE_AGENTS` in `providers/gcp.py` maps each name to its agent domain and FIXED role(s)
  (`pubsub` -> `gcp-sa-pubsub` -> `serviceAccountTokenCreator`); the member is derived from the
  project number (read-only `gcloud projects describe`, fails loudly). Widening the allowlist is a
  decision, not a commit. With `project.accounts: project-owned` it also makes and writes the
  `<deployable>-run` accounts; this config declares none of them. `sa_audit` then counts a live
  account whose description starts `[project-owned] ` (`PROJECT_OWNED_MARKER`) as project-made, not
  an orphan, and does not read its policy; without the key such an account is an orphan with a hint.
  The mode refuses `deployed_by`, a declared `[project-owned]` description, an `act_as` /
  `resource_roles.service_accounts` / `principals` target this config does not declare, and an `-env`
  secret under `resource_roles.secrets` (`validate()`); one writer per policy. `sa_audit` also reports a
  project role held by a project-made account (one `projects get-iam-policy` read; an unreadable policy
  exits), and a live marked account under a `retire: true` entry stops every mode in `preflight`, even
  when the account list comes back empty. `project.accounts` beside `targets:` at the top is refused.
- **Project roles of project-made accounts** are removed by `--prune service_accounts` (mode only):
  direct, unconditional, grantable ones; an ungrantable one is stray, a conditional one is kept and stays
  a finding. In a DRY run the `sa_audit` of the same run leaves out exactly the removals planned and
  lists them; an apply and `--only sa_audit` leave nothing out.
- **`secret_audit` is detect-only** (owner ruling 24). For each `<d>-run` that names
  `deployed_by: [<d>-deployer]`, it reads the policy of secret `<d>-env` and flags anything but
  `<d>-run` → `secretAccessor` and `<d>-deployer` → `secretAccessor` + `secretVersionManager` +
  `viewer` (a missing line, an extra member or role, any IAM condition). The expectation is derived
  from the JGD config alone, never from the repos register. It never mutates, prints
  `examined N secret(s)`, treats an absent secret as `info` (not examined), and its `--prune`
  variant fails on a finding only (all absent prints the absent count, exit 0). With
  `project.accounts: project-owned` there is no `deployed_by`, so it makes no gcloud call and prints
  `examined 0 secret(s), skipped, project-owned` (no warning, never fails). Run it alone with
  `--only secret_audit`; the secret's policy has one writer, the project's `repos-secrets`.
- **`principals` is the one block whose member is a HUMAN.** Top-level (not under an SA), kind
  `service_accounts` only, and the role must be in `bootstrap/principal-grantable-roles.txt`.
  IAM does not gate it — `modifiedGrantsByRole` covers project/folder/org policies, not SA
  resource policies — so that file *is* the control. Widening it, or adding a kind, is a
  decision, not a commit. A target SA absent but declared in the same config (not `retire: true`)
  is planned in a dry-run (`~ would` per role, counted); an apply and an undeclared SA still exit.
- **`foreign_members` is the one block whose member is ANOTHER project's service account.**
  Top-level, project roles from the engine's `bootstrap/foreign-grantable-roles.txt` (and the
  config root's `grantable-roles.txt`), `serviceAccount:` members that are none of this project's
  identities (own SAs, compute/App Engine defaults, its agents, the provisioner), a required
  `reason`, no conditions or capabilities. Prune touches only declared members; a grant is
  withdrawn with a `revoke: true` tombstone, never by deleting the entry. A line of the roles file
  ending `repository-only` (the Artifact Registry writer) is allowed only under `resource_roles:
  artifact_repositories`: `foreign_grantable_roles()` leaves it out, `foreign_repository_roles()`
  adds it, and the engine's plan-time check (not IAM) enforces it. Prune stays on the first set.
- **Adding a provider is a new `providers/<kind>.py`** satisfying the contract core drives
  (`HANDLERS`/`PRUNERS`, `context(target)`, `preflight(ctx)`, `label(key, target, ctx)`).
  Core, the CLI and existing providers stay untouched.

- **Every `pip install` is hash-locked.** `action.yml` installs `requirements-action.txt` (one pyyaml x86_64
  cp312 hash) with `--require-hashes --only-binary :all:`; the CI gate installs `requirements-ci.txt`, generated
  by `make lock` from `requirements-ci.in`. Never add an unhashed install (`tests/test_hash_locked_installs.py`).
  Update recipes: README "Local gate". A caller runner with another python/CPU fails loudly, by design.

## Before you push

```bash
make prepush    # the fast publish checks the pre-push hook runs; `make hooks` installs the hook
```

The suites run in GitHub CI (the merge gate), not on the laptop (owner rule 2026-12-14); reproduce one
CI job with `make <target>`. `make ci` is retired and exits non-zero. See README "Local gate".

`main` is protected: PR required, `test` / `shellcheck` / `third-party actions are
SHA-pinned` must pass, and admins are not exempt.

## Releasing

Tag `vX.Y.Z` on the merge commit, then move the floating `v1` alias to it. Keep `v1`
pointing at a **real** semver tag — never at an untagged commit — so `v1` and the newest
`v1.x` never disagree. Record the why in `DECISIONS.md`.

**Moving `v1` is the step that gets skipped** — three consecutive releases (v1.4.0, v1.5.x,
v1.6.0) left it stranded on v1.3.0, so `@v1` served code predating three real fixes until
2026-09-06. Prose did not prevent that; the check below is what to actually run. Note
`tag.annotate` may be on globally, so every `git tag` needs `-m`.

```bash
SHA=$(git rev-parse origin/main)          # the merge commit
git tag -a vX.Y.Z -m "vX.Y.Z — <one line>" "$SHA" && git push origin vX.Y.Z
git tag -f -a v1 -m "v1 -> vX.Y.Z ($(git rev-parse --short "$SHA"))" "$SHA"
git push -f origin v1

# VERIFY AGAINST THE REMOTE, not the local clone — this is the step that catches a skip:
git ls-remote origin 'refs/tags/v1^{}' | cut -f1        # must equal $SHA
git ls-remote origin 'refs/tags/vX.Y.Z^{}' | cut -f1    # must equal $SHA
```

A release is not finished until both of those print the same SHA. `v1` is a convenience for
readers of the examples — **production consumers pin a full commit SHA**, which is why a
stale alias can go three releases without anyone noticing.
