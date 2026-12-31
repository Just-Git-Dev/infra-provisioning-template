# infra-provisioning-template

A **topology-free, config-driven provisioning engine** for GCP access/identity and GKE
tenancy — consumable **two ways**:

1. **As a composite action** — `uses: Just-Git-Dev/infra-provisioning-template@v1`. Your
   private repo holds only `projects/<key>/config.yaml`; this repo holds the shared engine.
2. **As a GitHub template** — click **“Use this template”** to scaffold your own config repo
   (engine + example config + bootstrap + workflow), then customize.

The engine carries **zero topology** — no project ids, no service accounts, no secrets. You
supply those as config in your own repo. Dry-run is the default; nothing changes without
`apply: true`.

## What it provisions

Two providers, selected per-target via a `kind` discriminator in `config.yaml`:

| Provider | Owns (access/identity + tenancy — NOT workloads) |
|---|---|
| **gcp** | service accounts + their project IAM roles (`service_accounts`), SA→SA impersonation (`act_as`, and `deployed_by: [<d>-deployer]` declared on the runtime SA; `service_agents: [pubsub]` declares a Google service agent's fixed role on a `<d>-run` SA so `sa_audit` accepts it, declare-only), **roles scoped to a single resource** (`resource_roles`), app-repo Workload-Identity Federation (`wif`), and a per-project `baseline` (API list + KMS key rings/keys, create-only) |
| **kubernetes** | Namespace, ResourceQuota, NetworkPolicy, RBAC, KSA + Workload-Identity (`namespace`/`quota`/`network_policy`/`rbac`/`ksa`); and standing exposure infra — Service, Certificate, Ingress, HPA, PDB |

**Deliberately not owned:** the Deployment/workload + image (your CD owns those) and
ConfigMap/Secret. Every object the engine owns is one it can drift-detect honestly — it
selects the workload by label or by name from outside, so it never fights your deploys.

## Quick start (template mode)

1. **Use this template** → create your (private) config repo.
2. Copy `projects/EXAMPLE/` → `projects/<your-key>/` and edit `config.yaml`
   ([schema below](#config-schema)).
3. **Bootstrap trust once** (a human with Owner, keyless WIF — see [`bootstrap/`](bootstrap/)):
   ```bash
   PROVISIONER_REPO=YourOrg/your-config-repo ./bootstrap/anchor.sh          # per-project anchor
   # or the fleet model (one SA reaches all projects):
   HOST_PROJECT=your-admin-project ./bootstrap/fleet-anchor.sh
   ```
4. **Dry-run, then apply** via the Provision workflow (`.github/workflows/provision.yml`):
   dispatch it with your project key; leave `apply` unticked to plan. **Zero `~ would` lines
   = zero drift.** Tick `apply` to converge.

## Quick start (action mode)

Keep your configs in your own repo and call the engine:

```yaml
# .github/workflows/provision.yml (in YOUR repo)
permissions: { contents: read, id-token: write }
jobs:
  provision:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v5
      - uses: google-github-actions/auth@v3          # keyless WIF; pin to a SHA for production
        with: { workload_identity_provider: <...>, service_account: <...> }
      - uses: google-github-actions/setup-gcloud@v3
      # for kubernetes targets: gcloud container clusters get-credentials <cluster> ...
      - uses: Just-Git-Dev/infra-provisioning-template@v1
        with:
          project: <your-key>
          apply: ${{ inputs.apply }}      # default false = dry-run
```

The action runs the engine against **your** checked-out `projects/<key>/config.yaml`
(`config-root` defaults to the caller workspace). **You authenticate first** (GCP, and
kubectl for k8s targets); the action just runs the reconcile.

### Action inputs

| Input | Default | Meaning |
|---|---|---|
| `project` | — (required) | folder under `projects/` |
| `apply` | `false` | apply changes (default: dry-run/plan) |
| `prune` | `false` | subtractive reconcile — remove bindings/objects config no longer declares |
| `only` | `''` | run a single subsystem/pruner (prune mode adds `wif`, see below) |
| `retire` | `false` | the ONE deleting mode: delete service accounts marked `retire: true` (see below). Mutually exclusive with `prune`; `only` is invalid with it |
| `config-root` | `${{ github.workspace }}` | root holding `projects/<key>/config.yaml` |

## Config schema

See the fully-worked [`projects/EXAMPLE/config.yaml`](projects/EXAMPLE/config.yaml). A bare
config (no `targets:` key) auto-wraps to a single `kind: gcp` target, so GCP-only users can
skip the wrapper. Explicit `targets:` mix `gcp` + `kubernetes`, applied **gcp-first** so a
KSA's Workload-Identity reference to a GCP SA resolves.

### `project.account_set_roles` — a role for every service account of the project

```yaml
project:
  gcp_id: your-gcp-project
  account_set_roles: [logging.logWriter, cloudtrace.agent]
```

- Each role is bound once, on the set of all service accounts of the project, so an account made later holds it too.
- A role is written as in a `roles:` list; capabilities are refused. It must be listed in the config root's
  `bootstrap/account-set-grantable-roles.txt` (one role per line, `#` comments) and in `bootstrap/grantable-roles.txt`.
- Without the key the engine never reads or writes the set. `[]` means "no role on the set": set it, run
  `--prune`, then drop the key.
- `--prune` runs only the removal steps, never the add steps. Where one grant replaces another, go in this order: apply without `--prune`, read the new grant back, then `--prune`. For example, to swap a set role: list both, apply, read back, then list only the new one and prune.
- `--prune` removes an unconditional grantable role the key does not list, and reports one it cannot remove as stray.
  A conditional binding is kept. `sa_audit` reports every set role that is not declared, and every role held by
  another project's set.

### `--only job_audit` — a read-only audit of Cloud Run job access lists

It runs only when named (`--only job_audit`, with or without `--prune` or `--apply`) and changes nothing.
Every line on every Job's access list must be declared under `resource_roles.run_jobs`, or, with
`project.accounts: project-owned`, be an executor role for that Job's own marked `<job>-invoker` account.
Any other line fails the run. It prints how many Jobs it examined; with the Cloud Run Admin API off it
examines 0 and passes. A list that any region did not answer fails the run.

Two limits. gcloud makes one list call per run and follows no continue token, so Jobs beyond the first answer
are not examined. A project with the Run API off is counted as 0 Jobs because none can run there, not because
none can exist.

### `handover` — give an existing account to the project's own automation

```yaml
service_accounts:
  - name: payments-api-run
    description: Runtime account of payments-api; owned by the payments team
    display_name: Payments API runtime          # optional; read only with handover
    handover: project-owned
    deployed_by: [payments-api-deployer]
    handover_deployer:                          # required with handover + deployed_by
      description: Deploy account of payments-api; owned by the payments team
```

- The account's description becomes `[project-owned] ` + your text, byte for byte: no provenance suffix, never cut.
  The limit is 240 bytes. Without `display_name` the live display name is left alone.
- With `handover` (either value), `deployed_by` may name exactly one account: one text cannot belong to two.
- The account must exist: a hand-over never creates one. Every hand-over account and every `used_by` name is
  checked before the first write of that target, in every mode. Its grants are ensured as before.
- Not valid on a `retire: true` entry, on an account with `wif_repos` / `wif_subjects`, or with
  `project.accounts: project-owned` (apply the hand-over first, then remove the entry and set the mode).
- To take it back, set `handover: withdrawn`, apply, then drop the keys. Deleting the keys of a marked
  account stops the run.

### `used_by` — the accounts that use a baseline KMS key

```yaml
baseline:
  kms:
    - id: asia-southeast1/your-ring/your-key
      used_by: [payments-api-run]
```

Each named account gets `roles/cloudkms.cryptoKeyEncrypterDecrypter` on that key. A name must be declared in
`service_accounts` (not retired) or be a live account marked `[project-owned]`. It only adds. A holder of that role that no `used_by` or `resource_roles.kms_keys` line names is warned about. `--prune resource_roles` removes its line only when the account is declared in `service_accounts` and the key is also named under some `resource_roles.kms_keys`; otherwise a person removes it. The check covers every baseline key, but only while some key carries `used_by`: after the last `used_by` in the config is removed, nothing is read or warned.

`--prune` runs only the removal steps, never the add steps. Where one grant replaces another, go in this order: apply without `--prune`, read the new grant back, then `--prune`. So to move a key from a `resource_roles` line to `used_by`, apply with `used_by` first and read the
key's policy back before any prune.

### `capability:<name>` — one friendly name for a SET of roles

A capability is an alias for the roles some job actually needs. `capability:observability-read`
is a reviewable statement of intent; `[logging.viewer, monitoring.viewer]` repeated across
projects is a list nobody re-reads.

```yaml
service_accounts:
  - name: log-reader
    roles:
      - capability:observability-read       # expands to every role the capability names
      - run.viewer                          # plain roles are unchanged
```

The map lives **with the configs**, at `<config-root>/bootstrap/capabilities.yaml`:

```yaml
observability-read: [logging.viewer, monitoring.viewer]
```

Three things about that are deliberate:

- **It is read from the config root, never from this repo.** The engine is consumed as a
  SHA-pinned composite action, so a map living here would need an engine release plus a SHA
  bump for every new capability — the whole cost this mechanism exists to avoid. Definition
  and use then land in the same PR, reviewed together.
- **Expansion happens before the binding loop**, so a capability of N roles still emits N
  one-role bindings. That is load-bearing, not cosmetic: the fleet provisioner's grant is
  fenced by `modifiedGrantsByRole ... hasOnly([...])`, capped at 10 roles and chunked across
  several conditional bindings, and a call touching two chunks satisfies neither.
- **An unknown capability fails at PLAN time**, listing the ones that exist. An unknown *role*
  is not caught here — it fails later, in `gcloud` — but a friendly name that behaved the same
  way would add a new silent-failure mode to a mechanism whose point is legible grants.

The pruner expands capabilities too. It has to: comparing live roles against the *unexpanded*
list would make every capability-granted role look undeclared, and the next `--prune` would
unbind exactly what the config just asked for.

### `baseline` — a project's API list and KMS key rings and keys

A second, narrow exception to the access-only scope (the design of record is ADR-016 in the config
repo). One top-level block per project config; it runs FIRST, before any access subsystem:

    baseline:
      apis:                                  # required; each one is turned on, NEVER off
        - cloudresourcemanager.googleapis.com   # required
        - sts.googleapis.com                    # required
        - cloudkms.googleapis.com               # required when `kms:` is not empty
      kms:                                   # optional; <location>/<keyring>/<key>, the id format of resource_roles.kms_keys
        - global/app-ring/app-key
        - {id: global/app-ring/rotating-key, rotation: 90d}   # optional rotation: whole days >= 1

- A `kms` entry is a bare id or `{id, rotation: <n>d}`. Rotation is set at CREATE only: the key gets
  `--rotation-period=<n>d` and `--next-rotation-time` one period from now. A live key whose
  `rotationPeriod` differs (including declared-vs-none and the reverse) prints a
  `::warning::` naming both values; it is never a `~ would`, never fails and is never changed
  (`cloudkms.cryptoKeys.update` is not granted). A bad rotation value is refused.
- A missing API is enabled; a missing key ring, then key, is created (symmetric encryption, no other
  attribute is reconciled). A key ring, key or key version is **never deleted or destroyed**, and
  `--prune` is report-only: a live key or ring the config does not name is printed as a warning.
- Dry-run is accurate. On a project where `cloudkms` is still off, nothing is listed against it:
  every declared ring and key reads `~ would create`, and a `resource_roles.kms_keys` grant on a key
  declared here reads `~ would bind` instead of failing "does not exist". Once applied, a grant on a
  still-missing key fails loud again.
- Any other key under `baseline:` is refused. Needs the org custom role `jgdProjectBaseline`
  (`bootstrap/provisioner-roles.txt`, created by the anchor scripts).

### `deployed_by` also grants `deployerReader` (R13)

Every deployer named in a runtime SA's `deployed_by: [<d>-deployer]` is also bound, on the project,
to the org custom role `organizations/<id>/roles/deployerReader`, with `<id>` taken from
`provisioner.scope` (which must be `organizations/<id>` when any `deployed_by` is present, else the
plan exits). The role is read-only (`run.services.{list,get}`, `run.jobs.{list,get}`,
`run.revisions.{list,get}`), is defined in the config repo and must exist (a missing role fails the
plan, like any org custom role). A deployer named on several lines is bound once; dry-run prints
`~ would bind` for a missing binding and nothing once it is present.

### `resource_roles` — bind a role on ONE resource, not the whole project

`roles:` grants at **project** scope. When an SA needs a permission on exactly one secret or
one other service account, a project role is far more than it needs — and until this existed,
the resource-scoped grant people reached for instead was invisible to the engine: not in the
plan, not prunable, and **not covered by "zero drift"**.

```yaml
service_accounts:
  - name: ci-rotator
    roles: [run.admin]                      # project-scope
    resource_roles:                         # resource-scope
      service_accounts:      { app-run: [iam.serviceAccountAdmin] }
      secrets:               { app-env: [secretmanager.admin] }
      pubsub_topics:         { orders.created: [pubsub.publisher] }
      pubsub_subscriptions:  { orders-worker-sub: [pubsub.subscriber] }
      artifact_repositories: { asia-southeast1/backend: [artifactregistry.writer] }
      run_services:          { asia-south1/api: [run.invoker] }
      kms_keys:              { global/my-ring/my-key: [cloudkms.cryptoKeyEncrypterDecrypter] }
      run_jobs:              { asia-south1/nightly-sweep: [run.jobsExecutorWithOverrides] }
      cloudtasks_queues:     { asia-south1/sweep-queue: [cloudtasks.enqueuer] }
```

Supported kinds: `service_accounts`, `secrets`, `pubsub_topics`, `pubsub_subscriptions`,
`artifact_repositories`, `run_services`, `kms_keys`, `run_jobs` and `cloudtasks_queues`. An Artifact Registry repository is
per-location and a bare name is ambiguous to `gcloud`, so its key carries one:
**`<location>/<repo>`** — a name without a location fails loud at plan time rather than
binding somewhere unintended. Four more kinds carry their location the same way:

| Kind | Key | Shape rule | How it is addressed |
|---|---|---|---|
| `run_services` | `<region>/<service>` | exactly one `/`, both parts non-empty, else fail loud | `gcloud run services <verb> <service> --region <region> --project <project>` (`describe` refuses a full resource name: "You must specify a region") |
| `kms_keys` | `<location>/<keyring>/<key>` | exactly two `/`, all parts non-empty, else fail loud | `gcloud kms keys <verb> projects/<p>/locations/<l>/keyRings/<k>/cryptoKeys/<c>` — the full name carries the project, so the read args have no `--project` (like GAR; binding mutations still get it from `gcloud()`) |
| `run_jobs` | `<region>/<job>` | exactly one `/`, both parts non-empty, else fail loud | `gcloud run jobs <verb> <job> --region <region> --project <project>` (same region rule as services) |
| `cloudtasks_queues` | `<location>/<queue>` | exactly one `/`, both parts non-empty, else fail loud | `gcloud tasks queues <verb> <queue> --location <location> --project <project>` |

An absent Cloud Run service (`Cannot find service`), job (`Cannot find job`), key or queue
(`NOT_FOUND`) fails loud like any
other absent resource. None of these kinds is allowed under `principals:` (that stays limited to
`service_accounts`, ADR-008), and pruning follows the other kinds: only declared SAs and
`deleted:` members are removed, so e.g. `allUsers` with `roles/run.invoker` is never touched.
The first three need the `jgdResourceIamAdmin` custom role and `cloudtasks_queues` needs `jgdQueueIamAdmin` (see Safety notes).
The engine **binds** on these resources and
never creates them — a resource that does not exist fails loud rather than being skipped,
because a silent skip would make a clean plan a lie. `--prune` removes undeclared bindings
**only from the resources your config names**, and only for members that are SAs the config
declares, plus `deleted:` principals (residue an SA rename leaves behind — never a real grant).
Humans, Google-managed service agents and SAs from other projects are never touched.

### `principals` — grant a HUMAN or GROUP a role on one service account

`resource_roles` answers "which resources may this **service account** reach". `principals`
answers the mirror question: "which **human** may assume this service account". The two are
separate blocks on purpose — `resource_roles` is nested *under* the SA that receives the
access, and a human principal has no owning SA to nest under (see
`docs/adr/ADR-008` in the consumer repo for the full reasoning).

```yaml
principals:                                     # TOP-LEVEL, not under a service account
  - member: user:someone@example.com            # or group:log-readers@example.com
    resource_roles:
      service_accounts:
        log-reader: [iam.serviceAccountTokenCreator]
```

Deliberately narrow, and it fails loud rather than widening quietly:

- **Kind `service_accounts` only.** Secrets, pub/sub and GAR are not open to human principals.
- **The role must appear in `bootstrap/principal-grantable-roles.txt`** — an allow-list seeded
  with exactly `roles/iam.serviceAccountTokenCreator`. Anything else exits non-zero at plan time.
- **The member must carry a `user:` or `group:` prefix.** A bare string would be handed to
  `gcloud` and could bind something unintended; a `serviceAccount:` member belongs in
  `resource_roles`, not here, and is rejected with that message.
- **The target SA must already exist, or be declared in the same config.** Same fail-loud rule as
  `resource_roles`: the block binds, it never creates. An absent account that this config declares
  under `service_accounts:` (not `retire: true`) is the one exception, and only in a dry-run: the
  apply creates it first, so the dry-run prints one `~ would   bind <role> on service account <name> → <member>`
  line per role, counted as a planned change, and goes on (its policy is not read). An apply, and
  an undeclared account, still exit 1. `--only principals --apply` on an empty project still exits,
  because that run creates no account; run the full apply.

`--prune principals` removes a binding only when the member, the resource **and** the role are
all ones this config declares. A human binding the config does not mention — anyone else's
grant on the same SA — is left alone.

### `foreign_members` — a project role for ANOTHER project's service account

Every other member the engine builds is one of this project's own SAs. `foreign_members` is the
one place a config grants a **project** role to an identity it does not own. The first use is a
staging project whose Cloud Run service agent pulls the prod project's images by digest, so
staging runs exactly the bytes prod will run:

```yaml
foreign_members:                                 # TOP-LEVEL, in the config of the GRANTING project
  - member: serviceAccount:service-<staging number>@serverless-robot-prod.iam.gserviceaccount.com
    roles: [artifactregistry.reader]
    reason: "staging pulls this project's images by digest"
```

- **A well-formed `serviceAccount:` member that is not this project's own.** Refused: this
  project's SAs (declare them under `service_accounts:`), its default compute and App Engine SAs,
  its own Google service agents, and the provisioner (prune would remove what ensure granted).
  A human or group goes through `principals:`.
- **Roles from the engine's `bootstrap/foreign-grantable-roles.txt`**, seeded with only
  `artifactregistry.reader`. Widening it is a reviewed engine change. A role must also be in the
  config root's `grantable-roles.txt`. Under the fleet anchor, that is the list the provisioner's
  IAM condition enforces, so the check turns an apply-time 403 into a plan-time error. No
  capabilities.
- **`reason` is required.** The grant cannot be seen from the member's own project.
- **No conditions.** Bindings are written unconditionally, one role per call.
- **The member must exist.** A Google service agent appears only once its API is enabled in the
  member's project, so enable it there first. The engine cannot check another project, so a
  missing member fails at apply, in gcloud.

#### `resource_roles` on a foreign member — grant on named registries, not the whole project

A project role reaches every resource of that type in the project. When the member needs only one
or two Artifact Registry repositories, grant on those instead. The block has the same shape as an
own SA's `resource_roles`, and one entry may list many repositories:

```yaml
foreign_members:
  - member: serviceAccount:github-releaser@<staging project>.iam.gserviceaccount.com
    resource_roles:
      artifact_repositories:
        asia-southeast1/backend:  [artifactregistry.reader]
        asia-southeast1/frontend: [artifactregistry.reader]
    reason: "staging resolves this project's image digests"
```

- **An entry carries `roles`, `resource_roles`, or both, but at least one of them.** Both at
  once is the migration step: add the repository grant, confirm the consumer still works, then
  drop `roles` and run `--prune foreign_members` to remove the project grant.
- **Only `artifact_repositories` is accepted.** Any other kind fails at plan time until the
  engine is changed to allow it.
- **The same role checks as project roles:** each role must be in
  `bootstrap/foreign-grantable-roles.txt` and in the config root's `grantable-roles.txt`, and
  no capabilities.
- **Each key is `<location>/<repo>`**, and the repository must exist. A bare name or a missing
  repository fails loud. The engine never creates a repository.
- Dry-run prints one `~ would bind <role> on repository <location>/<repo>` line per missing grant.
- **The provisioner needs the `jgdGarIamAdmin` custom role** (see Safety notes).

`--prune foreign_members` removes an unconditional role only when the member is declared here and
the role is not. It never touches an undeclared member, and it keeps conditional bindings. A role
the provisioner cannot remove is reported as a stray, and the prune fails.

For repositories, prune lists **every** Artifact Registry repository in the project
(`--location=all`), not just the ones config names. On each one it removes any unconditional
binding a declared foreign member holds that config does not list, so a repository dropped from
`resource_roles` loses its grant too. It prints how many repositories it examined. Prune fails,
before it changes anything, if a repository that config names is not in that list, if the list
call fails, or if gcloud warns that it skipped a location. gcloud reports a location's server
error only as a warning and still exits 0. Other members on those repositories are never touched.
Conditional bindings are reported and kept.

The scan runs only when some entry carries `resource_roles` or is a `revoke: true` tombstone. A
config with only project `roles` needs neither the Artifact Registry API nor `jgdGarIamAdmin`.

**Rollout order:** create `jgdGarIamAdmin` at the provisioner's reach (run the anchor) before any
config that uses repository grants runs on this engine version. Without the role, ensure and prune
fail with PERMISSION_DENIED.

**To withdraw a grant, do not delete the entry.** That would orphan the binding, because prune
touches only declared members. Replace `roles` and `resource_roles` with `revoke: true`, keep
`member` and `reason`, and run `--prune foreign_members`. That removes the member's project roles
and its bindings on every repository. Then drop the entry. A member SA that was already deleted
shows up as `deleted:serviceAccount:…`; no entry matches that form, so a human removes it.

#### A foreign account may push to one named repository

`bootstrap/foreign-grantable-roles.txt` lists `roles/artifactregistry.writer` with the word
`repository-only`. It is allowed under `resource_roles: artifact_repositories`, and only there, so a
staging pipeline can push the one image it builds to this project's registry:

```yaml
foreign_members:
  - member: serviceAccount:github-releaser@my-project-staging.iam.gserviceaccount.com
    resource_roles:
      artifact_repositories:
        asia-southeast1/backend: [artifactregistry.writer]
    reason: "staging builds each image once and pushes it to this project's registry"
```

Under `roles:` the engine exits at plan time (dry-run, apply and prune alike): `would be granted
roles/artifactregistry.writer on the whole project; ... allows it only on a named repository`. The
engine enforces this, IAM does not: the config root's `grantable-roles.txt` may list the writer for
the project's own accounts, and the provisioner's IAM condition does not cover a repository's policy.
The role must be on both lists. The role can upload and download images and create and **move**
tags; it has no delete on images, versions, tags or repositories, so deploy by digest. `--prune
foreign_members` keeps its reach (project-wide roles only): the undeclared writer binding of a
consumer identity that is neither derived nor declared any more is left alone, as before. An identity
that is derived or declared now loses any repository binding this config does not list, the writer
included, also as before. A role listed twice in the roles file is refused, naming both lines. Withdraw a hand-written one with `revoke: true`, then
`--prune foreign_members`.

### `project.accounts: project-owned` — the project makes its own accounts

```yaml
project:
  gcp_id: my-project-staging
  accounts: project-owned        # default: key absent = this config declares every account
```

For a project that lets this engine do the one-time setup only, while its own automation (a
`repo-admin` account) creates its service accounts, says who may act as them and writes the policy
of each `<d>-env` secret. Any value but the exact string `project-owned` exits 1 in every mode. In
the mode, an account with `deployed_by`, a declared `description` starting `[project-owned]` (leading
white space ignored) or not a string, or a target of `act_as`, `resource_roles.service_accounts` or
`principals` that this config does not declare (one writer per policy), exits 1 too. A
`retire: true` entry whose account is live and marked also stops every mode before any write of
that target (with several `targets:`, a target before it has already written): the project has
made the name again, so delete the entry. When the account list comes back empty, each retired
account is read on its own, so an empty answer does not hide a live marked account. Under
`resource_roles.secrets` a declared account may not name a secret ending `-env` (the project writes
those policies), and `resource_roles` must be a mapping. A config with `targets:` may not set
`project.accounts` at its top, where it is not read: set it under `project:` of each target.
Without the key nothing changes.

- **The orphan rule.** A live account whose description starts with exactly `[project-owned] `
  (one trailing space, case-sensitive) is **marked**. With the mode on, `sa_audit` counts a marked
  account that is neither declared nor excluded as project-made (`✓ project-made (N): a, b; their
  policies are not examined here`); an unmarked one is an ORPHAN. With the mode off, a marked one
  is an ORPHAN with a hint to set the key. Findings warn, and fail only under `--prune`; a
  project-made account as such never fails it. This engine does not read who may act as a
  project-made account: the project's weekly report-only register runs do. It does read what such an
  account HOLDS on the project (the register reads no project-level IAM): one `projects
  get-iam-policy` read, and every project-level role a project-made account holds, conditional
  bindings included, is a line `project-made SA <email> holds project role <role>, which no config
  grants: remove it; a project-made account may hold no project role`. A role given to the set of
  all service accounts of a project (`principalSet://cloudresourcemanager.googleapis.com/projects/<number>/type/ServiceAccount`)
  is a line with that member in place of the email. It warns in a dry-run and an apply and fails
  `--prune`; the audit itself removes nothing.
  An unreadable policy (not JSON, no `bindings` list) exits, never
  "holds none". Roles given through a group, at folder or organization level, or on a resource are
  not read. The summary counts
  `N project-role finding(s)`. The account list is read as
  `--format=json(email,description)`; `''` or `[]` is an empty list, and anything that is not a
  JSON list of objects with an `email` exits `the live service-account list for <project> is not JSON`.
- **The prune of project-made accounts.** With the mode on, `--prune service_accounts` removes project roles of
  the accounts that are marked `[project-owned]` and not declared here. It removes a role the account holds
  directly, without a condition, that is in `grantable-roles.txt`. A role outside that file is reported as stray
  and fails the prune; a conditional binding is kept and stays a finding. Roles of declared or unmarked accounts
  are not touched by this step. In a dry run, the audit of the same run leaves out exactly the planned removals
  and lists them; an apply and `--only sa_audit` leave nothing out.
- **The secret audit says it was skipped.** Its expected policy comes from `deployed_by`, so with the
  mode on it makes no gcloud call and prints `skipped, project-owned` and
  `secret_audit: examined 0 secret(s), skipped, project-owned`, with no warning, in every mode.
- **Limits.** The `repo-admin` account may edit descriptions, so it could mark a rogue account; the
  register's weekly report names every marked account missing from it. A marked account that is later
  declared here loses its marker at the next apply: one account has one owner. `image_consumers` derives
  readers from `deployed_by` and `act_as` on `<d>-run` accounts, so in this mode only the consumer's
  Cloud Run agent is derived; any other account that rolls a service there needs its own
  `foreign_members` line. A derived identity cannot also get a hand-written writer line (the entry
  exits "drop the hand-written entry"). A writer line deleted without `revoke: true` stays live on
  the repository while prune prints clean.

### `image_consumers` — registry readers derived from the consumer's config

A prod project whose images another project runs (a staging project that deploys prod's exact
digests) does not list that project's readers by hand. A hand-copied list once missed the stage
deployers, and a stage roll failed with PERMISSION_DENIED on `downloadArtifacts`. Instead, the prod
config names only who consumes its images and from which repositories:

```yaml
image_consumers:                                 # TOP-LEVEL, in the config of the PROD project
  - project: shop-staging                     # a folder under <config-root>/projects/
    repositories: [asia-southeast1/backend]      # <location>/<repo>, at least one
```

The engine reads `<config-root>/projects/shop-staging/config.yaml` and grants
`artifactregistry.reader` on each listed repository to:

- the consumer's **Cloud Run service agent**, `service-<number>@serverless-robot-prod…` (the number
  is read live), because Cloud Run pulls the image;
- every **`deployed_by` deployer** of a live `<d>-run` SA, because a deployer can roll a revision,
  and a roll (`run services update`) reads the image again;
- every live SA whose **`act_as`** names a live `<d>-run` SA, because it deploys AS that runtime SA.

An SA that deploys no runtime SA (a cleaner, a reader) gets nothing. A `retire: true` SA gets
nothing. The role is fixed, and the grant is only on the listed repositories, never the project.
The dry-run prints each derived member and the rule that produced it.

Derived members are ordinary foreign members, so the `foreign_members` rules apply:
the foreign-grantable role list, the own-identity refusal, and the repository-exists check.
A member that is derived may **not** also be hand-written under `foreign_members`. Each grant has
one source, and the run fails if there are two.
A consumer config that is missing, or that has no `project.gcp_id`, fails the run.

**Prune.** `--prune foreign_members` keeps every derived grant. On this project's repositories, it
also removes a foreign-grantable binding held by any identity of a consumer project (its SAs, its
Cloud Run agent) that is neither derived nor hand-declared. A deployer dropped from the consumer
config therefore loses read on the next prune, with no tombstone needed. Conditional bindings are
kept. A derived member is declared only for the image read, so prune never removes a project role
it holds for any other reason.

**Dropping a whole consumer.** Do not delete the entry: once it is gone, its identities are
neither derived nor owned, and their grants would be orphaned. Replace it with
`{project: <key>, revoke: true}` (no `repositories`). Ensure binds nothing for it, and
`--prune foreign_members` withdraws every repository grant its identities hold here. Drop the
tombstone once the prune has run.

**Order.** The reader set changes only when the PROD project is applied. After adding a deployer
to the consumer config, apply the consumer first, so its SA exists, then apply prod.

**Read-back.** After an apply, the engine asks Policy Troubleshooter for each derived member's
effective `artifactregistry.repositories.downloadArtifacts` on each repository. It prints
`read-back <repo>: N of N principals can read`, where N is the derived count. Only `CAN_ACCESS`
counts. A denial, after retries for propagation, fails the run. So does an `UNKNOWN_*` answer or
no answer, reported as CANNOT-VERIFY. The call is billed to the provisioner's own project, which
must have `policytroubleshooter.googleapis.com` enabled. The provisioner must also be able to read
every policy on the path (the repository, the project, its folders and organization, and deny
policies), or the answer is `UNKNOWN_INFO`. Dry-runs skip the read-back.

### `retire: true` — mark a service account for deletion

```yaml
service_accounts:
  - name: old-bot
    retire: true
    reason: replaced by new-bot   # optional; `description` is also allowed
```

A retired entry may carry only `name`, `retire`, and an optional `description`/`reason`.
Validation fails the run if it also has `roles`, `act_as`, `wif_repos`, `wif_subjects`,
`deployed_by`, `service_agents`, `resource_roles`, or if any other entry names it in `act_as`
or `deployed_by` or a `resource_roles.service_accounts` / `principals` target.

- Add mode never creates it and never binds to it.
- `--prune` strips every project role it holds (`want = {}`).
- `--retire` (action input `retire: true`) is the only mode that deletes. It runs ONLY the
  retire pass: no add handlers, no pruners. It deletes an SA only if the SA is marked
  `retire: true`, is live, and holds zero project roles, and it checks every marked SA first and
  deletes nothing if any one still holds a role. Dry-run is the default: the deletion is counted
  and printed `~ would delete`, never performed. An already-absent SA reports
  `deleted, drop the entry`; drop the entry in a follow-up change. A retired SA counts as deleted
  when `iam service-accounts list` leaves it out, because GCP may answer its policy read with
  PERMISSION_DENIED instead of NOT_FOUND (the next bullet). `sa_audit`, `prune act_as` and `prune wif`
  use the same rule. An empty list proves nothing, so the SA's own read decides then.
- **A missing service account can answer `NOT_FOUND` or `PERMISSION_DENIED`, at random.** Measured
  read-only as project Owner: for an account that does not exist (never created, or deleted),
  `describe` and `get-iam-policy` answer, about half each, `NOT_FOUND` or `PERMISSION_DENIED ...
  (or it may not exist)`. A live account answered correctly in all 14 reads measured. So the engine reads every
  single-account `describe` / `get-iam-policy` through one helper (`sa_gout`) with this rule:
  1. `NOT_FOUND` = missing.
  2. `PERMISSION_DENIED` on that read: read the account list of the project the account lives in
     (read fresh each time, never kept from before the run created an account). The account is
     in the list: a real permission fault, the run stops with the original error. The list is not
     empty and does not hold it: missing. The list is empty (exit 0, nothing in it): no evidence,
     so the same read is asked again, at most 10 times in all; any `NOT_FOUND` = missing, any good
     answer is used, all denied stops with the original error (ten denials in a row on an empty
     list can stop a good run by bad luck; a re-run clears it). The list cannot be read, and that
     includes a list call that fails with NOT_FOUND: stop, both errors shown.
  3. `PERMISSION_DENIED` on anything that is not a service account stays a hard stop; it is never
     added to the general list of absent texts.
  4. Any other error stays a hard stop.
  5. A missing account reads exactly as a `NOT_FOUND` one did (empty), never as "exists with no
     grants".
  Apply mode: an account this run created may be absent from the list for a short time, so the list
  is not used for it. A denied read of such an account is never taken as "missing" (that would create
  it twice or drop a check): it is re-asked on the bind-retry schedule (waits of 2, 4, 8, 16, 30,
  30 s, 90 s in all, per read), and the first answer that is not denied is used. A `NOT_FOUND` among
  them reads as missing, exactly as it did before; the places that wait for a new account
  (`resource_roles` / `principals` existence check, the bind retry) add their own waits, so the
  total can be longer than 90 s. If it stays denied for the whole schedule the run stops with the
  original error.
- `sa_audit` reports an **orphan**: a live `<name>@<project>.iam.gserviceaccount.com` that config
  neither declares, nor marks `retire: true`, nor names in a `deployed_by` list. Google-managed
  agents, the default compute SA, `firebase-adminsdk-*` and the anchor SA are excluded. It warns
  on every run and fails under `--prune`. With `project.accounts: project-owned` a marked live
  account is project-made, not an orphan (see that section).
- **Stray roles.** A project role an SA holds that config does not declare AND that is outside
  `<config-root>/bootstrap/grantable-roles.txt` cannot be removed by the provisioner (IAM denies
  the revoke: GCP cannot express "revoke but never grant"). `--prune` reports it as
  `stray`, does not count it as a removal, and exits non-zero at the end; `sa_audit` reports it
  too. A human removes it. The allow-list is read from the CONFIG root, not the engine checkout.
  If that file is missing, `--prune` and the `--prune` audit fail; the plain add-mode audit only
  prints a `::warning::` that the stray-role check was SKIPPED.
- `--retire` is all-or-nothing across every target of a config: all targets are checked first,
  and nothing is deleted if any marked SA in any target fails the check. A failed or EMPTY live
  service-account list fails the audit; it never reads as "0 orphans".

### `--prune --only wif` — remove WIF members config no longer declares

`prune_wif` removes a `roles/iam.workloadIdentityUser` member from a service account only when
ALL of these hold: the SA is declared in this config; the member comes from THIS project's own
WIF pool (`principalSet:` or `principal:` followed by
`//iam.googleapis.com/projects/<number>/locations/global/workloadIdentityPools/<pool>/`); and
config no longer declares that member (`wif_repos` / `wif_subjects`). The own-pool prefix is the
ownership proof: ANY undeclared member of this project's own pool is removed, including member
types `ensure` never writes (`attribute.repository_owner/...`, `/*`, `subject/...`). The pool is
treated as engine territory; that is an owner ruling, not a claim that the engine wrote each one.

Everything else is reported `not ours, kept` and left alone: a member of another pool, a `user:`,
a `serviceAccount:`, and any SA the config does not declare. Only UNconditional bindings are
removed: a member under a CONDITIONAL `workloadIdentityUser` binding is reported
`conditional binding (<title>) not engine-owned, kept`. A `retire: true` SA declares no
members, so its own-pool members are removed (a malformed tombstone exits first, via the same
`validate_retired` guard as `prune service_accounts`). With no `wif.pool` in the config the
pruner reports `skip`. The project number is read with `_project_number` (read-only, fails loudly
on a non-number); it wins over any `project.gcp_number` in the config. Every run prints
`examined N SAs, M wif members`, also when nothing is extra. A dry-run prints
`would unbind wif <member> → <sa>` and counts it in the trailer; with nothing
extra it prints `ok no extra wif bindings`. A plain `--prune` runs it too. The nightly `sa_audit`
stays report-only.

Example: narrowing `wif_repos: [org/app]` to `wif_subjects: [{repo: org/app, environment: ops}]`
leaves the old repo-wide `principalSet` live until `--prune --only wif` removes it.

### `human_managed_roles` — a conditional project role a human owns

```yaml
service_accounts:
  - name: releaser
    human_managed_roles:
      - role: roles/secretmanager.admin
        condition:
          title: base-secrets-only
          expression: resource.name.startsWith("projects/42/secrets/base-")
```

The engine **never grants or removes** these. It only DECLARES them so the audit and the pruner
stop calling a human-approved conditional binding a stray. `role` must be a qualified string;
`condition.title` and `condition.expression` must be non-empty strings; anything else exits at
plan time. `grantable-roles.txt` is unchanged, so the provisioner gains no power.

- `sa_audit`: a live binding matching role + member + condition title + expression exactly prints
  `ok human-managed <role> (<title>)`. The same role under a different condition is a finding
  `human-managed binding drifted`, and so is ANY other live conditional binding of a
  human-managed role that is not an exact declared entry, even when the exact one is also live
  (a wider `startsWith(...)` binding cannot hide behind it). The same role held UNconditionally
  is still a stray (the declaration covers only the conditional form). A declared entry absent
  live is a finding `human-managed binding missing`, and it **fails the audit** (config is the
  source of truth).
- A role listed in `human_managed_roles` that the same SA also wants (`roles`, or a capability's
  expansion) exits at plan time: ensure would bind it unconditionally.
- `--prune service_accounts`: the engine only ever writes UNconditional bindings, so it only
  removes those. Every live CONDITIONAL binding (declared human-managed, drifted, or any other
  role) is never planned for removal; it prints `conditional binding <role> (<title>) not
  engine-owned, kept`. A role held both conditionally and unconditionally plans at most ONE
  unconditional unbind, and only if an unconditional binding really exists.

## The engine (`engine/`)

- `core.py` — provider-agnostic reconcile discipline: dry-run gate, `do()`/`undo()`,
  fail-loud `read()`, plan printer. **Dry-run is accurate** — existence is checked, only
  mutations are withheld, so a `~ would` line is a real change an apply would make.
- `providers/gcp.py` — the `gcloud` seam + access handlers/pruners. A custom role
  (`organizations/<id>/roles/x`, `projects/<id>/roles/x`) is verified to exist
  (`gcloud iam roles describe`, needs `iam.roles.get`) before its binding is planned; a missing
  one fails the run instead of printing `~ would`.
- `providers/kubernetes.py` — the `kubectl` seam + tenancy/identity + exposure handlers/pruners.
- `provision.py` — the CLI: load config → dispatch to provider target(s).

A provider module is imported only when the config has a target of its kind, so a config with no
Kubernetes target never loads `providers/kubernetes.py`, and a fault in that file cannot stop its run.
`--only` is therefore checked after the config is read, against the providers that config loaded:
`--only ksa` on a config with no Kubernetes target is refused, with the names that are valid for it.
An unknown target `kind` is refused before any target runs.

```bash
python3 engine/provision.py <key>                 # dry-run all subsystems (uses ./projects)
python3 engine/provision.py <key> --apply         # apply
python3 engine/provision.py <key> --only wif      # one subsystem
python3 engine/provision.py <key> --prune         # plan removals (subtractive)
python3 engine/provision.py <key> --prune --only wif   # remove own-pool WIF members config dropped
python3 engine/provision.py <key> --retire        # plan deletion of `retire: true` SAs
python3 tests/test_engine.py && python3 tests/test_kubernetes.py   # seams stubbed; no cloud
```

## Local gate

The pre-push hook runs `make prepush`: the fast publish checks (`PREPUSH_CHECKS`: `tools`,
`actionlint`, `canary`, `shellcheck`, `composite`, `zizmor`), then the laptop-only `LOCAL_CHECKS`
(`names`, and `secrets`, a pinned gitleaks scan of only the commits being pushed).
Why: this repo is public, so a pushed branch is public at once; the hook keeps only the checks that
guard publishing, and the suites run in GitHub CI, not on the laptop (owner rule 2026-12-14). CI runs
every check and is the merge gate. `ci.yml` calls the same make targets as the hook, so the two cannot
drift (`tests/test_ci_make_targets.py` fails if they do). To reproduce one CI job, run
`make <target>`. `make ci` is retired: it exits non-zero and names `make prepush`.

- `make hooks` once per clone: installs the committed pre-push hook (`core.hooksPath=.githooks`).
- `make prepush` is what the hook runs. It stops at the first failing check, names the target, and
  prints how many checks ran (`prepush: OK, N of N checks ran and passed`). `composite`
  needs `.venv`, so a fresh clone's first run builds it once.
- `make secrets` (laptop only) scans only the commits being pushed with a pinned gitleaks
  (`make tools-gitleaks` installs it, checksum-verified, into the gitignored `.tools/bin`). A real
  finding blocks the push; the secret is removed from the commits and rotated, never waived. A false
  positive can be listed in `.secret-scan-waivers.json` by fingerprint, with a reason of at least 20
  characters. The scan fails closed when it cannot run.
- What CI runs, each one a make target you can run on demand: `venv` (`.venv` built from
  `requirements-ci.txt`, the same file CI installs), `tests` (engine, kubernetes, bootstrap anchors,
  and the gate's own tests), plus the `PREPUSH_CHECKS` above: `tools` (local shellcheck/actionlint
  must equal CI's pinned versions, else it prints the install hint), `actionlint`, `canary`,
  `shellcheck`, `composite` (the composite action's `run:` bodies) and `zizmor` (security audit, unpinned refs among it).
- **Every `pip install` is hash-locked** (`pip install --require-hashes --only-binary :all: -r <hashed file>`),
  because this action runs under a provisioner identity with IAM-admin rights and a swapped PyPI artefact
  would run beside it. `tests/test_hash_locked_installs.py` fails CI on an unhashed install in
  `action.yml` or `.github/workflows/`. Two files, two update paths:
  - `requirements-ci.txt` (the CI gate's deps, every platform's hashes) is GENERATED from
    `requirements-ci.in` by `make lock` (a pinned `pip-tools`, `requirements-lock.txt`, in `.venv-lock`).
    Edit the `.in`, run `make lock`, commit both. `make lock` is a maintenance command, not part of `make prepush`.
  - `requirements-action.txt` (what `action.yml` installs on the CALLER's runner) is hand-maintained with ONE
    hash: the cp312 manylinux x86_64 wheel. Update: `pip download pyyaml==<v> --only-binary :all: --no-deps
    --platform manylinux2014_x86_64 --python-version 3.12 --implementation cp -d <dir>`, then
    `shasum -a 256 <dir>/*.whl` and compare with `https://pypi.org/pypi/PyYAML/<v>/json`.
  - Runner-python risk: that hash fits CPython 3.12 on x86_64 (`ubuntu-latest`). A caller runner with another
    python or an arm CPU fails loudly with no matching hash, by design; add its line deliberately.
- `make names` (laptop only, not in CI): this repo is public and names no consumer project, person
  or org id. The check reads a list of forbidden patterns that is NOT in the repo (the list would
  itself be a mention): `$NAME_DENYLIST_FILE`, else `~/.config/jgd/public-denylist.txt`. It scans
  tracked files and the messages of the commits being pushed (`NAMES_RANGE`, default
  `origin/main..HEAD`). It prints only `file:line: pattern #k`, never the matched text, and FAILS
  when no list is found. Not covered: PR titles and descriptions, web edits, and pushes from
  another machine.
  `scripts/check_names.py` is vendored: change the canonical copy and re-vendor, never edit it here.
- The hook checks the commit being pushed, not just the tree: it refuses a dirty tree, or a pushed
  ref whose sha is not `HEAD`, and says what to do. It scrubs git's env before running checks.
- Over ssh GitHub can drop the idle connection while the hook runs (rc 141/128); then push over
  HTTPS with the global git config skipped:
  `GIT_CONFIG_GLOBAL=/dev/null git push https://github.com/Just-Git-Dev/infra-provisioning-template.git <branch>`.
- The hook is the whole local gate and no bypass is offered; CI runs every check on the pull request.
- Why: DECISIONS.md, "Local gate == CI".

## Bootstrap (`bootstrap/`)

`anchor.sh` (per-project) or `fleet-anchor.sh` (one SA reaches all projects) establish the
keyless GitHub→GCP WIF path a human runs once with Owner. `provisioner-roles.txt` is the
single source of truth for the provisioner's least-privilege roles (also read by `--prune`).
A line carrying `{project}` names a **project-scoped custom role**: the anchor scripts create
and reconcile it before granting, and `fleet-anchor.sh` skips it when granting at folder/org
scope (a project-scoped role does not exist there — it is granted per-project instead).
Edit the `PROVISIONER_REPO` / `PROJECTS` placeholders (or set `PROVISIONER_REPO` via env).

## Apply behaviour: retries

An apply that creates a service account (SA) and binds roles to it in the same run can hit a short
lag: the new SA is not yet visible to the bind, which fails with `Service account … does not exist`
(or `NOT_FOUND` for a bind made on an SA). The engine retries exactly that case.

- **What is retried:** a bind (project role, `act_as` / `deployed_by`, `resource_roles`, `principals`,
  `wif` binding on the SA) that names an SA **created earlier in this same run** (for a bind made ON an
  SA, the SA bound on must be the new one), and the existence check that
  `resource_roles` / `principals` make on such an SA before binding.
- **How long:** up to 7 attempts, waiting 2, 4, 8, 16, 30 and 30 seconds between them (90 s in all). If
  the SA still is not visible the run fails with gcloud's error plus `waited 90 s for <sa> to appear`.
- **Everything else fails at once:** any other error (for example `PERMISSION_DENIED`), and any bind that
  names an SA that already existed before the run. A dry-run never creates an SA, so it never waits.
- A retried bind still counts as one mutation.

## Safety notes

- **Least privilege:** the provisioner GRANTS roles to app SAs via `projectIamAdmin` without
  holding them — 2 identity/IAM-admin roles in `provisioner-roles.txt`, the org **custom** role
  `jgdFleetSaAdmin` (service-account admin **without** `delete`/`undelete`/`disable`; defined by
  `fleet-anchor.sh`, allowed by name in the scope audit, so a leaked provisioner cannot delete a
  service account), plus one more **custom** role, `jgdSecretIamAdmin`, that
  `resource_roles.secrets` needs. `projectIamAdmin` confers
  `setIamPolicy` on the **project**, not on a resource, so binding a role on a *secret* needs
  `secretmanager.secrets.setIamPolicy` on that secret. It is a custom role and not
  `roles/secretmanager.admin` deliberately: admin includes `versions.access`, which would let
  the identity broker read every secret **payload** in the fleet. The custom role can neither
  create, delete, nor read a secret — only manage who may access one. The anchor scripts create
  and reconcile it.
  `jgdResourceIamAdmin` is its twin for the other resource kinds that need it: twelve permissions,
  `get`/`getIamPolicy`/`setIamPolicy` on each of `run.services`, `run.jobs`, `pubsub.topics` and
  `cloudkms.cryptoKeys` (what `resource_roles.run_services`, `.run_jobs`, `.pubsub_topics` and
  `.kms_keys` need). `jgdQueueIamAdmin` holds exactly `cloudtasks.queues.{get,getIamPolicy,setIamPolicy}`
  for `resource_roles.cloudtasks_queues`. It is separate because two of those permissions are
  TESTING-level: `gcloud iam roles create|update` prompts for confirmation, and if Google withdraws
  one only the queue role is affected, not the shared role. `jgdGarIamAdmin` holds exactly
  `artifactregistry.repositories.{get,getIamPolicy,setIamPolicy,list}` and
  `artifactregistry.locations.list`, for `resource_roles.artifact_repositories` (own SAs and
  foreign members). The two list permissions are for `--prune foreign_members`, which lists every
  repository in every location: gcloud lists the locations first. It cannot create, delete, push to
  or pull from a repository. Project-scoped, so the org scope audit is unaffected. Trade-off: `setIamPolicy` on a
  resource lets the provisioner grant ANY role on it, and the `grantable-roles.txt` condition
  does not reach resource-level grants (same as secrets).
- **`principals` is guarded by a FILE, not by IAM.** `modifiedGrantsByRole` — the IAM Condition
  behind `grantable-roles.txt` — applies to **project/folder/org** allow policies only. A
  service-account resource policy has no equivalent attribute, so the provisioner's
  `jgdFleetSaAdmin` is unconditioned there and IAM will not refuse a bad `principals:`
  entry. `bootstrap/principal-grantable-roles.txt` and the reviewer are the only mechanical
  controls. That is the same posture resource-scoped SA bindings have always had; `principals`
  is the first block that points it at a **human**, which is why the allow-list exists at all
  and why it starts with one role.
- **Keyless:** WIF/OIDC everywhere — no long-lived keys or secrets in a consumer repo.
- **Pin third-party actions to a commit SHA** for production (the examples use `@vN` tags for
  readability). This engine mints cloud credentials — treat a moved tag as a supply-chain event.
- **Deletion is a separate, explicit mode.** Only `--retire` deletes a service account, and only one marked
  `retire: true`, live, and holding zero project roles; no add or prune path emits
  `service-accounts delete` (a test scans every argv). The separation is in code, not in identity:
  the identity running the engine may still hold delete permission.
- **Prune is opt-in and conservative:** the WIF pruner removes only members of this project's own
  pool; k8s prune is label-scoped and never deletes a Namespace
  or ResourceQuota.

## License

MIT — see [LICENSE](LICENSE).
