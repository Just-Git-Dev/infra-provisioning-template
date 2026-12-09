#!/usr/bin/env bash
#
# fleet-anchor.sh — ADR-003 Phase 4 FLEET trust anchor for Just-Git-Dev/infra-provisioning.
#
# WHAT THIS CHANGES vs. anchor.sh
#   anchor.sh (per-project) mints a SEPARATE `infra-provisioner` SA + WIF pool + provider
#   in EVERY target project. This script mints ONE fleet SA + ONE WIF pool + provider in a
#   single HOST project, then REACHES each target project by either:
#     • REACH=grant  (default, no GCP org needed) — one explicit IAM grant per project, or
#     • REACH=folder / REACH=org — grant the roles once at a folder/organization so every
#       project under it inherits (zero per-project step, incl. future projects).
#   The rule: 1 config-repo = 1 SA = 1 trust boundary. Onboarding a project then drops from
#   a full anchor run to at most one `add-iam-policy-binding` — or nothing under a folder/org.
#   NOTHING about the keyless two-tier WIF idea changes: the repo still impersonates a
#   keyless, least-privilege SA with no stored secrets; there is just ONE such SA now.
#
# WHAT IT ENSURES (idempotent, create-if-missing / verify-if-present):
#   In the HOST project:
#     1. required APIs enabled
#     2. a dedicated fleet WIF pool + OIDC provider, repo-scoped to EXACTLY the config repo
#     3. the fleet `infra-provisioner-fleet` service account
#     4. a workloadIdentityUser binding so ONLY Just-Git-Dev/infra-provisioning may impersonate it
#   Reach (per REACH mode) — the fleet SA is granted the identity/IAM-admin roles from
#     bootstrap/provisioner-roles.txt on each target project (grant) or once on the
#     folder/org (folder/org). Target projects also get the required APIs enabled.
#
# WHO RUNS IT
#   A human with Owner/admin on the HOST project AND on each target project (or on the
#   folder/org for those modes), authenticated as themselves:
#     gcloud auth login <you@example.com>
#
# USAGE
#   HOST_PROJECT=jgd-admin ./fleet-anchor.sh                 # host + reach ALL projects (grant mode)
#   HOST_PROJECT=jgd-admin ./fleet-anchor.sh my-proj         # host + reach one project by key
#   HOST_PROJECT=jgd-admin REACH=folder FOLDER_ID=123456 ./fleet-anchor.sh   # host + folder-wide reach
#   HOST_PROJECT=jgd-admin REACH=org    ORG_ID=987654    ./fleet-anchor.sh   # host + org-wide reach
#   HOST_PROJECT=jgd-admin DRY_RUN=1 ./fleet-anchor.sh       # validate only: report gaps, change nothing
#   HOST_PROJECT=jgd-admin ACCOUNT=you@x.com ./fleet-anchor.sh   # force a specific gcloud account
#
# COEXISTENCE / CUTOVER
#   Add-only and idempotent — it does NOT touch the existing per-project anchors, so both
#   paths can coexist during cutover. To actually USE the fleet identity, repoint the
#   Provision workflow's WIF auth (`.github/workflows/provision.yml`) at the fleet
#   provider + SA printed at the end. Retiring the old per-project SAs/pools is a SEPARATE,
#   later step (do it only after the fleet path is verified). See docs/FLEET-ANCHOR.md.
#
set -euo pipefail

# ── Config ──────────────────────────────────────────────────────────────────
# Every resource these anchors create says WHO manages it. Audited 2026-08-30: provenance
# was determinable for ZERO resources in the fleet — the WIF providers carried no
# displayName or description at all, so a console reader saw only an attributeCondition.
# GCP has no labels on SAs, WIF pools/providers or custom roles; `description` is the only
# slot available, so it has to carry both purpose and origin.
PROVENANCE="Created by bootstrap/fleet-anchor.sh in the infra-provisioning config repo — do not edit by hand."


PROVISIONER_REPO="${PROVISIONER_REPO:-YourOrg/your-config-repo}"   # the only repo allowed to impersonate the fleet SA

# Fleet WIF names — distinct from anchor.sh's per-project `jgd-provisioner-pool` so the two
# trust anchors never collide during coexistence.
POOL_ID="jgd-fleet-pool"
PROVIDER_ID="jgd-fleet"
GITHUB_ISSUER="https://token.actions.githubusercontent.com"

SA_ID="infra-provisioner-fleet"
SA_DISPLAY="Infra provisioner FLEET — one keyless WIF admin for all projects"

# The HOST project where the fleet SA + WIF pool/provider live. Use a DEDICATED admin/host
# project you own (e.g. create `jgd-admin`), NOT an app project — so the trust anchor is not
# entangled with any workload project. Required.
HOST_PROJECT="${HOST_PROJECT:-}"

# Reach mode: how the fleet SA gets admin on the target projects.
#   grant  (default) — explicit per-project IAM grant (no GCP org required)
#   folder           — grant once on FOLDER_ID (projects under it inherit)
#   org              — grant once on ORG_ID (all projects under it inherit)
REACH="${REACH:-grant}"
FOLDER_ID="${FOLDER_ID:-}"
ORG_ID="${ORG_ID:-}"

# key:gcp_project_id — the target projects. Used for API enablement always, and (in grant
# mode) for the per-project role grants. (Indexed array → runs on macOS bash 3.2 + CI bash 4+.)
PROJECTS=(
  # EDIT: one row per project — "key:gcp_project_id" (key = folder under projects/)
  "example:your-gcp-project"
)
proj_for_key(){ local e; for e in "${PROJECTS[@]}"; do [ "${e%%:*}" = "$1" ] && { printf '%s' "${e#*:}"; return 0; }; done; return 1; }
all_keys(){ local e; for e in "${PROJECTS[@]}"; do printf '%s\n' "${e%%:*}"; done; }

# LEAST-PRIVILEGE — same three identity/IAM-admin roles as the per-project anchor, from the
# SINGLE SOURCE OF TRUTH bootstrap/provisioner-roles.txt (also read by the engine's --prune).
# The fleet SA GRANTS roles to app SAs via projectIamAdmin without HOLDING them; it needs only
# these three on each target. Edit that file — not this script — to change them.
_ROLES_FILE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/provisioner-roles.txt"
PROVISIONER_ROLES=()
while IFS= read -r _line; do
  _line="${_line%%#*}"; _line="${_line//[[:space:]]/}"
  [ -n "$_line" ] && PROVISIONER_ROLES+=("$_line")
done < "$_ROLES_FILE"

REQUIRED_APIS=(
  iam.googleapis.com
  iamcredentials.googleapis.com
  sts.googleapis.com
  cloudresourcemanager.googleapis.com
  serviceusage.googleapis.com
)

DRY_RUN="${DRY_RUN:-0}"
ACCOUNT="${ACCOUNT:-}"
GAUTH=(); [ -n "$ACCOUNT" ] && GAUTH=(--account="$ACCOUNT")

exec 3>&1   # see do_or_dry: dry-run notes go here so `>/dev/null` cannot eat them

# ── helpers ─────────────────────────────────────────────────────────────────
ok(){  printf '  \033[32m✓\033[0m %s\n' "$*"; }
# A `+` means "changed it". In dry-run nothing changed, and do_or_dry has already
# printed the `~ would:` line, so claiming an add here would be a lie (fixed 2026-08-23).
add(){ [ "$DRY_RUN" = "1" ] && return 0; printf '  \033[33m+\033[0m %s\n' "$*"; }
err(){ printf '  \033[31m✗\033[0m %s\n' "$*" >&2; }
# ...on fd 3, not stdout: call sites redirect gcloud's chatter with `>/dev/null`, and that
# redirect applies to the whole do_or_dry call — it used to swallow this announcement too.
do_or_dry(){ if [ "$DRY_RUN" = "1" ]; then printf '  \033[36m~\033[0m would: %s\n' "$*" >&3; else "$@"; fi; }
g(){ gcloud ${GAUTH[@]+"${GAUTH[@]}"} "$@"; }

command -v gcloud >/dev/null || { err "gcloud not on PATH"; exit 1; }
ACTIVE="$(g config get-value account 2>/dev/null || true)"
[ -n "$ACTIVE" ] || { err "no active gcloud account; run 'gcloud auth login'"; exit 1; }
[ -n "$HOST_PROJECT" ] || { err "HOST_PROJECT is required (a dedicated admin/host project you own)"; exit 1; }
case "$REACH" in
  grant) ;;
  folder) [ -n "$FOLDER_ID" ] || { err "REACH=folder requires FOLDER_ID"; exit 1; } ;;
  org)    [ -n "$ORG_ID"    ] || { err "REACH=org requires ORG_ID"; exit 1; } ;;
  *) err "REACH must be one of: grant | folder | org (got '$REACH')"; exit 1 ;;
esac

if [ "$REACH" = folder ]; then
  for _r in "${PROVISIONER_ROLES[@]}"; do
    case "$_r" in *"{scope}"*)
      err "REACH=folder: '$_r' is a {scope} custom role, and a custom role cannot be defined at a folder."
      err "  Use REACH=org (with ORG_ID) or REACH=grant."
      exit 1 ;;
    esac
  done
fi

FLEET_SA="${SA_ID}@${HOST_PROJECT}.iam.gserviceaccount.com"

echo "Active account  : $ACTIVE"
echo "Provisioner repo: $PROVISIONER_REPO"
echo "Host project    : $HOST_PROJECT"
echo "Fleet SA        : $FLEET_SA"
echo "Fleet WIF       : $POOL_ID / $PROVIDER_ID"
echo "Reach mode      : $REACH${FOLDER_ID:+ (folder $FOLDER_ID)}${ORG_ID:+ (org $ORG_ID)}"
[ "$DRY_RUN" = "1" ] && echo "MODE            : DRY-RUN (validate only, no changes)"

# ── idempotent binding checks (per scope) ────────────────────────────────────

# ── project-scoped custom roles ─────────────────────────────────────────────
# A line in provisioner-roles.txt carrying `{scope}` names a custom role at the provisioner's
# REACH: created at the ORG under REACH=org (once, bound at the org), per project under
# REACH=grant, refused under REACH=folder (a custom role cannot be defined at a folder). A
# legacy `{project}` line is a PROJECT-SCOPED custom role, always per-project. It must exist before it can be granted, and it is reconciled (not just created)
# so a permission added to CUSTOM_ROLE_PERMS below reaches projects anchored earlier.
#
# Only jgdSecretIamAdmin is defined today: the three permissions the engine needs to
# manage IAM ON a secret (resource_roles.secrets, ADR-005). Deliberately NOT
# roles/secretmanager.admin — that includes secretmanager.versions.access, which would
# let the identity broker read every secret payload in the fleet.
ensure_custom_role(){ # scope-flag role_id   (scope-flag: --project=<id> | --organization=<id>)
  local sf="$1" id="$2" perms title desc live want
  case "$id" in
    jgdSecretIamAdmin)
      # Exactly what the engine needs to manage IAM ON a secret, and nothing more.
      perms="secretmanager.secrets.get,secretmanager.secrets.getIamPolicy,secretmanager.secrets.setIamPolicy"
      title="JGD Secret IAM Admin"
      desc="Manage WHO may access a secret. Cannot create, delete, or read one (no versions.access). Held by the provisioner SA so resource_roles.secrets can bind. | $PROVENANCE"
      ;;
    jgdResourceIamAdmin)
      # Exactly what the engine needs to manage IAM ON a Cloud Run service or job, Pub/Sub topic
      # or KMS key (resource_roles run_services / run_jobs / pubsub_topics / kms_keys), and
      # nothing more. Cloud Tasks queues are in jgdQueueIamAdmin below, not here.
      perms="run.services.get,run.services.getIamPolicy,run.services.setIamPolicy,pubsub.topics.get,pubsub.topics.getIamPolicy,pubsub.topics.setIamPolicy,cloudkms.cryptoKeys.get,cloudkms.cryptoKeys.getIamPolicy,cloudkms.cryptoKeys.setIamPolicy,run.jobs.get,run.jobs.getIamPolicy,run.jobs.setIamPolicy"
      title="JGD Resource IAM Admin"
      desc="Manage WHO may access a Cloud Run service or job, Pub/Sub topic or KMS key. Cannot create, delete, run, publish or use one. Held by the provisioner SA. | $PROVENANCE"
      ;;
    jgdQueueIamAdmin)
      # Exactly what the engine needs to manage IAM ON a Cloud Tasks queue (resource_roles
      # cloudtasks_queues), and nothing more. Its own role because queues.getIamPolicy and
      # queues.setIamPolicy are TESTING-level: `gcloud iam roles create|update` prompts for
      # confirmation (cancel on "n"), and if Google withdraws one only this role is affected,
      # not jgdResourceIamAdmin. See DECISIONS.md 2026-11-20.
      perms="cloudtasks.queues.get,cloudtasks.queues.getIamPolicy,cloudtasks.queues.setIamPolicy"
      title="JGD Queue IAM Admin"
      desc="Manage WHO may access a Cloud Tasks queue. Cannot create, delete, pause or purge a queue, or enqueue. Its permissions are TESTING-level, so gcloud prompts on create/update. Held by the provisioner SA. | $PROVENANCE"
      ;;
    jgdGarIamAdmin)
      # Exactly what the engine needs to manage IAM ON an Artifact Registry repository
      # (resource_roles artifact_repositories, own SAs and foreign members), and nothing more.
      # The two list permissions serve --prune foreign_members, which scans every repository in
      # every location (gcloud lists the locations first). See DECISIONS.md 2026-12-08.
      perms="artifactregistry.repositories.get,artifactregistry.repositories.getIamPolicy,artifactregistry.repositories.setIamPolicy,artifactregistry.repositories.list,artifactregistry.locations.list"
      title="JGD Registry IAM Admin"
      desc="Manage WHO may access an Artifact Registry repository, and list repositories. Cannot create, delete, push to or pull from one. Held by the provisioner SA. | $PROVENANCE"
      ;;
    jgdProjectBaseline)
      # ADR-016 (project baseline): turn an API on and create a KMS key ring / key, and read them,
      # nothing more. No serviceusage.services.disable, no *.delete, no cryptoKeyVersions.destroy,
      # no cryptoKeys.update, no setIamPolicy (jgdResourceIamAdmin covers a key's grants), no
      # encrypt/decrypt. serviceusage.operations.get is INFERRED (enable waits on an operation).
      perms="serviceusage.services.enable,serviceusage.services.get,serviceusage.services.list,serviceusage.operations.get,cloudkms.keyRings.create,cloudkms.keyRings.get,cloudkms.keyRings.list,cloudkms.cryptoKeys.create,cloudkms.cryptoKeys.get,cloudkms.cryptoKeys.list,cloudkms.locations.get,cloudkms.locations.list"
      title="JGD Project Baseline"
      desc="Enable a project API and create/read KMS key rings and keys (ADR-016). Cannot disable an API, delete or destroy a key, change one, or use one. Held by the provisioner SA. | $PROVENANCE"
      ;;
    *)
      err "provisioner-roles.txt names custom role '$id', which this script does not define"
      return 1
      ;;
  esac
  # A deleted-but-not-purged role still describes (GCP keeps it ~7 days); an update on one
  # fails loud, which is the right outcome — undelete is a human decision, not a script's.
  live="$(g iam roles describe "$id" "$sf" \
            --format='value[delimiter=","](includedPermissions)' 2>/dev/null || true)"
  # Compare the DESCRIPTION too, not just permissions: a role whose description goes stale
  # (or predates provenance) would otherwise never be corrected — the audit of 2026-08-30
  # found exactly that.
  live_desc="$(g iam roles describe "$id" "$sf" \
                --format='value(description)' 2>/dev/null || true)"
  want="$(printf '%s' "$perms" | tr ',' '\n' | sort | tr '\n' ' ')"
  if [ -z "$live" ]; then
    do_or_dry g iam roles create "$id" "$sf" --title="$title" \
      --description="$desc" --permissions="$perms" --stage=GA >/dev/null && add "custom role $id"
  elif [ "$(printf '%s' "$live" | tr ',' '\n' | sort | tr '\n' ' ')" != "$want" ] \
       || [ "$live_desc" != "$desc" ]; then
    # Reconcile: the role exists but its permissions have drifted from this definition.
    do_or_dry g iam roles update "$id" "$sf" --title="$title" \
      --description="$desc" --permissions="$perms" --stage=GA >/dev/null \
      && add "custom role $id (metadata synced)"
  else
    ok "custom role $id"
  fi
}

# Never `gcloud ... | grep -q` under pipefail: -q exits at the first match and closes the pipe, and
# if gcloud is still writing it dies of SIGPIPE (141), so pipefail reads a MATCH as "absent"
# (DECISIONS 2026-12-09). `grep -x ... >/dev/null` reads to EOF; tests/test_anchor.py pins it.
project_has_role(){ # proj role member
  g projects get-iam-policy "$1" --flatten='bindings[].members' \
    --filter="bindings.role=$2 AND bindings.members=$3" \
    --format='value(bindings.role)' 2>/dev/null | grep -x "$2" >/dev/null
}
folder_has_role(){ # folder role member
  g resource-manager folders get-iam-policy "$1" --flatten='bindings[].members' \
    --filter="bindings.role=$2 AND bindings.members=$3" \
    --format='value(bindings.role)' 2>/dev/null | grep -x "$2" >/dev/null
}
org_has_role(){ # org role member
  g organizations get-iam-policy "$1" --flatten='bindings[].members' \
    --filter="bindings.role=$2 AND bindings.members=$3" \
    --format='value(bindings.role)' 2>/dev/null | grep -x "$2" >/dev/null
}

ensure_apis(){ # proj
  local proj="$1" enabled api
  enabled="$(g services list --enabled --project="$proj" --format='value(config.name)' 2>/dev/null || true)"
  for api in "${REQUIRED_APIS[@]}"; do
    if grep -qx "$api" <<<"$enabled"; then ok "api $api"
    else do_or_dry g services enable "$api" --project="$proj" && add "api $api"; fi
  done
}

# ── HOST: fleet SA + WIF pool/provider + impersonation binding ───────────────
ensure_host(){
  echo ""
  echo "════════════ HOST  ($HOST_PROJECT) ════════════"
  if ! g projects describe "$HOST_PROJECT" >/dev/null 2>&1; then
    err "cannot access host '$HOST_PROJECT' as $ACTIVE — need Owner/admin."
    return 1
  fi
  local num; num="$(g projects describe "$HOST_PROJECT" --format='value(projectNumber)')"
  ok "host project reachable (number $num)"

  # 1) APIs on the host
  ensure_apis "$HOST_PROJECT"

  # 2) fleet WIF pool
  if g iam workload-identity-pools describe "$POOL_ID" --project="$HOST_PROJECT" --location=global >/dev/null 2>&1; then
    # RECONCILE, don't just create: these were created before provenance existed, so the
    # live pool carries an empty description. A create-only fix would never reach it.
    _want="Fleet WIF pool — one trust anchor for every project in the reach | $PROVENANCE"
    _have="$(g iam workload-identity-pools describe "$POOL_ID" --project="$HOST_PROJECT" \
              --location=global --format='value(description)' 2>/dev/null || true)"
    if [ "$_have" != "$_want" ]; then
      do_or_dry g iam workload-identity-pools update "$POOL_ID" --project="$HOST_PROJECT" \
        --location=global --description="$_want" >/dev/null && add "wif pool $POOL_ID (description synced)"
    else
      ok "wif pool $POOL_ID"
    fi
  else
    do_or_dry g iam workload-identity-pools create "$POOL_ID" --project="$HOST_PROJECT" --location=global \
      --display-name="JGD fleet provisioner" \
      --description="Fleet WIF pool — one trust anchor for every project in the reach | $PROVENANCE"
    add "wif pool $POOL_ID"
  fi

  # 3) fleet OIDC provider — trust GitHub, restrict to EXACTLY the config repo
  if g iam workload-identity-pools providers describe "$PROVIDER_ID" --project="$HOST_PROJECT" --location=global \
       --workload-identity-pool="$POOL_ID" >/dev/null 2>&1; then
    _want="OIDC provider — only ${PROVISIONER_REPO} may mint tokens here. | $PROVENANCE"
    # displayName too, not just description: it is the field the console LIST view shows,
    # and providers created before this carried NEITHER (audit 2026-08-30) — a
    # description-only sync left them still nameless in the list.
    _have="$(g iam workload-identity-pools providers describe "$PROVIDER_ID" \
              --project="$HOST_PROJECT" --location=global --workload-identity-pool="$POOL_ID" \
              --format='value(description)' 2>/dev/null || true)"
    _have_dn="$(g iam workload-identity-pools providers describe "$PROVIDER_ID" \
                 --project="$HOST_PROJECT" --location=global --workload-identity-pool="$POOL_ID" \
                 --format='value(displayName)' 2>/dev/null || true)"
    if [ "$_have" != "$_want" ] || [ "$_have_dn" != "$PROVIDER_ID" ]; then
      do_or_dry g iam workload-identity-pools providers update-oidc "$PROVIDER_ID" \
        --project="$HOST_PROJECT" --location=global --workload-identity-pool="$POOL_ID" \
        --display-name="$PROVIDER_ID" \
        --description="$_want" >/dev/null && add "wif provider $PROVIDER_ID (metadata synced)"
    else
      ok "wif provider $PROVIDER_ID"
    fi
  else
    do_or_dry g iam workload-identity-pools providers create-oidc "$PROVIDER_ID" \
      --project="$HOST_PROJECT" --location=global --workload-identity-pool="$POOL_ID" \
      --issuer-uri="$GITHUB_ISSUER" \
      --attribute-mapping="google.subject=assertion.sub,attribute.repository=assertion.repository,attribute.repository_owner=assertion.repository_owner" \
      --attribute-condition="assertion.repository=='${PROVISIONER_REPO}'" \
      --display-name="$PROVIDER_ID" \
      --description="OIDC provider — only ${PROVISIONER_REPO} may mint tokens here. | $PROVENANCE"
    add "wif provider $PROVIDER_ID (repo-scoped: $PROVISIONER_REPO)"
  fi

  # 4) fleet SA
  if g iam service-accounts describe "$FLEET_SA" --project="$HOST_PROJECT" >/dev/null 2>&1; then
    _want="One keyless WIF access/identity broker for the whole fleet | $PROVENANCE"
    _have="$(g iam service-accounts describe "$FLEET_SA" --project="$HOST_PROJECT" \
              --format='value(description)' 2>/dev/null || true)"
    if [ "$_have" != "$_want" ]; then
      do_or_dry g iam service-accounts update "$FLEET_SA" --project="$HOST_PROJECT" \
        --description="$_want" >/dev/null && add "sa $FLEET_SA (description synced)"
    else
      ok "sa $FLEET_SA"
    fi
  else
    do_or_dry g iam service-accounts create "$SA_ID" --project="$HOST_PROJECT" --display-name="$SA_DISPLAY" \
      --description="One keyless WIF access/identity broker for the whole fleet | $PROVENANCE"
    add "sa $FLEET_SA"
  fi

  # 5) workloadIdentityUser — only the config repo may impersonate the fleet SA
  local member="principalSet://iam.googleapis.com/projects/${num}/locations/global/workloadIdentityPools/${POOL_ID}/attribute.repository/${PROVISIONER_REPO}"
  if g iam service-accounts get-iam-policy "$FLEET_SA" --project="$HOST_PROJECT" --flatten='bindings[].members' \
       --filter="bindings.role=roles/iam.workloadIdentityUser AND bindings.members=$member" \
       --format='value(bindings.role)' 2>/dev/null | grep . >/dev/null; then
    ok "wif impersonation binding"
  else
    do_or_dry g iam service-accounts add-iam-policy-binding "$FLEET_SA" --project="$HOST_PROJECT" \
      --role=roles/iam.workloadIdentityUser --member="$member" >/dev/null
    add "wif impersonation binding"
  fi

  HOST_NUM="$num"
}

# ── IAM Condition: limit WHICH roles the fleet SA may grant ─────────────────────────
#
# `projectIamAdmin` confers projects.setIamPolicy, which does not care WHICH role is being
# bound — so unconditioned, the fleet SA can grant `roles/owner` to anyone on any project in
# the org. `iam.googleapis.com/modifiedGrantsByRole` constrains each setIamPolicy call to an
# allow-list (bootstrap/grantable-roles.txt).
#
# hasOnly() caps at 10 roles and the docs FORBID joining several hasOnly() with `||` (a
# request touching two groups makes both false). So the list is chunked into <=10 and granted
# as SEPARATE conditional bindings — allow policies are additive, so each single-role call is
# authorised by whichever binding covers it. That relies on the engine issuing ONE
# add-iam-policy-binding per role, which it does; see grantable-roles.txt.
#
# gcloud's inline --condition is comma-separated and a role list contains commas, so the
# condition MUST go through --condition-from-file.
GRANTABLE_FILE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/grantable-roles.txt"
COND_TITLE_PREFIX="jgd-grantable"

grant_conditional_project_iam_admin(){ # kind id
  local kind="$1" id="$2" role="roles/resourcemanager.projectIamAdmin"
  local all=() chunk=()
  local line n=0 i=0 expr title tmp have
  while IFS= read -r line; do
    line="${line%%#*}"; line="$(printf '%s' "$line" | tr -d '[:space:]')"
    [ -n "$line" ] && all+=("$line")
  done < "$GRANTABLE_FILE"
  [ "${#all[@]}" -gt 0 ] || { err "no roles in $GRANTABLE_FILE"; return 1; }

  while [ "$i" -lt "${#all[@]}" ]; do
    chunk=("${all[@]:$i:10}")
    n=$((n + 1)); i=$((i + 10))
    title="${COND_TITLE_PREFIX}-${n}"
    expr="api.getAttribute('iam.googleapis.com/modifiedGrantsByRole', []).hasOnly([$(printf "'%s'," "${chunk[@]}" | sed 's/,$//')])"
    if [ "$kind" = org ]; then
      have="$(g organizations get-iam-policy "$id" --flatten='bindings[].members' \
                --filter="bindings.role=$role AND bindings.members=serviceAccount:$FLEET_SA" \
                --format='value(bindings.condition.title)' 2>/dev/null || true)"
    else
      have="$(g resource-manager folders get-iam-policy "$id" --flatten='bindings[].members' \
                --filter="bindings.role=$role AND bindings.members=serviceAccount:$FLEET_SA" \
                --format='value(bindings.condition.title)' 2>/dev/null || true)"
    fi
    if printf '%s\n' "$have" | grep -qx "$title"; then
      ok "conditional $role [$title] (${#chunk[@]} roles)"
      continue
    fi
    # Print the expression itself: the `~ would:` line can only show the temp file path,
    # and an unreviewable plan is exactly what this whole runbook tells you not to accept.
    echo "      condition [$title]: $expr"
    tmp="$(mktemp)"
    printf 'expression: |\n  %s\ntitle: %s\ndescription: %s\n' "$expr" "$title" \
      "Fleet provisioner may grant only the roles in bootstrap/grantable-roles.txt (group $n)" > "$tmp"
    if [ "$kind" = org ]; then
      do_or_dry g organizations add-iam-policy-binding "$id" \
        --member="serviceAccount:$FLEET_SA" --role="$role" --condition-from-file="$tmp" >/dev/null \
        && add "conditional $role [$title] (${#chunk[@]} roles)"
    else
      do_or_dry g resource-manager folders add-iam-policy-binding "$id" \
        --member="serviceAccount:$FLEET_SA" --role="$role" --condition-from-file="$tmp" >/dev/null \
        && add "conditional $role [$title] (${#chunk[@]} roles)"
    fi
    rm -f "$tmp"
  done

  echo "  NB: these are ADDITIVE. While the UNCONDITIONAL $role binding still exists the"
  echo "      conditions change nothing — an unconditional binding always authorises the call."
  echo "      Removing it is a deliberate, separate step (docs/FLEET-ANCHOR.md): it is the"
  echo "      only moment with a breakage window, and rollback is re-adding it."
}

# ── scope-scoped custom role: let the pruner SEE the grants it must never touch ──────
#
# Under folder/org reach the fleet SA's predefined roles live at the SCOPE node, not on any
# project. The engine's `--prune provisioner` reads PROJECT bindings, so after cutover it
# cannot see those grants at all — it would report a clean run while policing nothing.
#
# The fix is READ access at the scope, and deliberately nothing more:
#   * No predefined role works. `roles/resourcemanager.organizationViewer` sounds right and
#     is not — it carries only `organizations.get`, NOT `getIamPolicy` (verified 2026-08-30).
#     The only predefined role with `organizations.getIamPolicy` is `organizationAdmin`,
#     which also carries `organizations.setIamPolicy`.
#   * Granting setIamPolicy would let the fleet SA REWRITE ITS OWN org bindings — a
#     self-escalation path, and it would let the identity being policed silently "fix" its
#     own drift. Drift at the scope node must page a human, not be auto-corrected by the
#     beneficiary. So the pruner is a DETECTOR here, never a mutator.
# Same reasoning as jgdSecretIamAdmin: the predefined roles are too coarse in the wrong
# direction, so the least-privilege answer is a custom role with exactly the reads needed.
#
# Custom roles exist at PROJECT or ORGANIZATION scope only — never folder — so under
# REACH=folder this is still created at the org and granted at the folder, which requires
# ORG_ID. Folder reads are included so one role definition serves either reach.
SCOPE_READER_ROLE_ID="jgdScopeIamViewer"
SCOPE_READER_PERMS="resourcemanager.organizations.get,resourcemanager.organizations.getIamPolicy,resourcemanager.folders.get,resourcemanager.folders.getIamPolicy"

ensure_scope_reader_role(){ # org_id
  local org="$1" live want
  local title="JGD Scope IAM Viewer"
  local desc="READ-ONLY view of org/folder IAM so --prune can DETECT drift on the fleet provisioner. Deliberately no setIamPolicy: the policed identity must never rewrite its own grants. | $PROVENANCE"
  live="$(g iam roles describe "$SCOPE_READER_ROLE_ID" --organization="$org" \
            --format='value[delimiter=","](includedPermissions)' 2>/dev/null || true)"
  # Compare the DESCRIPTION too, not just permissions: a role whose description goes stale
  # (or predates provenance) would otherwise never be corrected — the audit of 2026-08-30
  # found exactly that.
  live_desc="$(g iam roles describe "$SCOPE_READER_ROLE_ID" --organization="$org" \
                --format='value(description)' 2>/dev/null || true)"
  want="$(printf '%s' "$SCOPE_READER_PERMS" | tr ',' '\n' | sort | tr '\n' ' ')"
  if [ -z "$live" ]; then
    do_or_dry g iam roles create "$SCOPE_READER_ROLE_ID" --organization="$org" --title="$title" \
      --description="$desc" --permissions="$SCOPE_READER_PERMS" --stage=GA >/dev/null \
      && add "custom role $SCOPE_READER_ROLE_ID (org $org)"
  elif [ "$(printf '%s' "$live" | tr ',' '\n' | sort | tr '\n' ' ')" != "$want" ] \
       || [ "$live_desc" != "$desc" ]; then
    do_or_dry g iam roles update "$SCOPE_READER_ROLE_ID" --organization="$org" --title="$title" \
      --description="$desc" --permissions="$SCOPE_READER_PERMS" --stage=GA >/dev/null \
      && add "custom role $SCOPE_READER_ROLE_ID (metadata synced)"
  else
    ok "custom role $SCOPE_READER_ROLE_ID"
  fi
}

# ── fleet SA's service-account admin: roles/iam.serviceAccountAdmin MINUS delete ────────────────
# The provisioner must not be able to delete, undelete or disable a service account. No predefined
# role is "serviceAccountAdmin without delete", so this is the predefined role's permission list
# (19, read 2026-11-14) minus those three. Org-scoped (custom roles are never folder-scoped), bound
# at the scope node by grant_scope. The engine's scope audit allows it by name (gcp.py
# FLEET_SA_ADMIN_ROLE_ID, tied to this id by tests/test_anchor.py).
FLEET_SA_ADMIN_ROLE_ID="jgdFleetSaAdmin"
LEGACY_SA_ADMIN_ROLE="roles/iam.serviceAccountAdmin"   # what jgdFleetSaAdmin replaced; removed after the add
FLEET_SA_ADMIN_PERMS="iam.serviceAccountApiKeyBindings.create,iam.serviceAccountApiKeyBindings.delete,iam.serviceAccountApiKeyBindings.undelete,iam.serviceAccounts.create,iam.serviceAccounts.createTagBinding,iam.serviceAccounts.deleteTagBinding,iam.serviceAccounts.enable,iam.serviceAccounts.get,iam.serviceAccounts.getIamPolicy,iam.serviceAccounts.list,iam.serviceAccounts.listEffectiveTags,iam.serviceAccounts.listTagBindings,iam.serviceAccounts.setIamPolicy,iam.serviceAccounts.update,resourcemanager.projects.get,resourcemanager.projects.list"

ensure_fleet_sa_admin_role(){ # org_id
  local org="$1" live live_desc want
  local title="JGD Fleet SA Admin"
  local desc="Service-account admin for the fleet provisioner: create/update/enable/get/list and IAM on SAs. NO delete/undelete/disable (only a separate retirer identity deletes). | $PROVENANCE"
  live="$(g iam roles describe "$FLEET_SA_ADMIN_ROLE_ID" --organization="$org" \
            --format='value[delimiter=","](includedPermissions)' 2>/dev/null || true)"
  live_desc="$(g iam roles describe "$FLEET_SA_ADMIN_ROLE_ID" --organization="$org" \
                --format='value(description)' 2>/dev/null || true)"
  want="$(printf '%s' "$FLEET_SA_ADMIN_PERMS" | tr ',' '\n' | sort | tr '\n' ' ')"
  if [ -z "$live" ]; then
    do_or_dry g iam roles create "$FLEET_SA_ADMIN_ROLE_ID" --organization="$org" --title="$title" \
      --description="$desc" --permissions="$FLEET_SA_ADMIN_PERMS" --stage=GA >/dev/null \
      && add "custom role $FLEET_SA_ADMIN_ROLE_ID (org $org)"
  elif [ "$(printf '%s' "$live" | tr ',' '\n' | sort | tr '\n' ' ')" != "$want" ] \
       || [ "$live_desc" != "$desc" ]; then
    do_or_dry g iam roles update "$FLEET_SA_ADMIN_ROLE_ID" --organization="$org" --title="$title" \
      --description="$desc" --permissions="$FLEET_SA_ADMIN_PERMS" --stage=GA >/dev/null \
      && add "custom role $FLEET_SA_ADMIN_ROLE_ID (metadata synced)"
  else
    ok "custom role $FLEET_SA_ADMIN_ROLE_ID"
  fi
}

# ── REACH: give the fleet SA admin on the targets ────────────────────────────
grant_project(){ # key
  local key="$1" proj role
  proj="$(proj_for_key "$key" || true)"
  [ -n "$proj" ] || { err "unknown project key '$key'"; return 1; }
  echo ""
  echo "──────────── reach: $key  ($proj) ────────────"
  if ! g projects describe "$proj" >/dev/null 2>&1; then
    err "cannot access '$proj' as $ACTIVE — need Owner/admin. Skipping."
    return 1
  fi
  ensure_apis "$proj"
  local role_id
  for role in "${PROVISIONER_ROLES[@]}"; do
    if [ "${role#*\{project\}}" != "$role" ] || [ "${role#*\{scope\}}" != "$role" ]; then
      role_id="${role##*/}"
      ensure_custom_role "--project=$proj" "$role_id" || return 1
      role="${role//\{project\}/$proj}"
      role="${role//\{scope\}/projects/$proj}"   # REACH=grant: the reach IS the project
    fi
    if project_has_role "$proj" "$role" "serviceAccount:$FLEET_SA"; then ok "role $role"
    else do_or_dry g projects add-iam-policy-binding "$proj" \
           --member="serviceAccount:$FLEET_SA" --role="$role" --condition=None >/dev/null && add "role $role"; fi
  done
}

grant_scope(){ # kind id  (folder|org)
  local kind="$1" id="$2" role
  echo ""
  echo "──────────── reach: $kind $id (inherited by all projects under it) ────────────"
  for role in "${PROVISIONER_ROLES[@]}"; do
    # A `{scope}` role is defined at the org (REACH=org; REACH=folder was refused up front) and
    # bound here once. A legacy `{project}` role cannot exist at folder/org scope: it is bound
    # per-project by grant_project_custom_roles (which also enables the APIs).
    if [ "${role#*\{scope\}}" != "$role" ]; then
      ensure_custom_role "--organization=$id" "${role##*/}" || return 1
      role="${role//\{scope\}/organizations/$id}"
    elif [ "${role#*\{project\}}" != "$role" ]; then
      ok "skip $role (project-scoped custom role — granted per-project)"
      continue
    fi
    if [ "$kind" = folder ]; then
      if folder_has_role "$id" "$role" "serviceAccount:$FLEET_SA"; then ok "role $role"; else
        do_or_dry g resource-manager folders add-iam-policy-binding "$id" \
          --member="serviceAccount:$FLEET_SA" --role="$role" --condition=None >/dev/null && add "role $role"; fi
    else
      if org_has_role "$id" "$role" "serviceAccount:$FLEET_SA"; then ok "role $role"; else
        do_or_dry g organizations add-iam-policy-binding "$id" \
          --member="serviceAccount:$FLEET_SA" --role="$role" --condition=None >/dev/null && add "role $role"; fi
    fi
  done
  # The scope-scoped read role — so `--prune provisioner` can SEE the grants above.
  # Without it the pruner reports a clean run over bindings it cannot read at all.
  local _org_for_role=""
  if [ "$kind" = org ]; then _org_for_role="$id"; else _org_for_role="${ORG_ID:-}"; fi
  if [ -z "$_org_for_role" ]; then
    err "REACH=folder needs ORG_ID too: a custom role cannot be created at folder scope, and"
    err "  without $SCOPE_READER_ROLE_ID the provisioner prune silently polices nothing."
    return 1
  fi
  ensure_scope_reader_role "$_org_for_role" || return 1
  local _reader="organizations/$_org_for_role/roles/$SCOPE_READER_ROLE_ID"
  if [ "$kind" = folder ]; then
    if folder_has_role "$id" "$_reader" "serviceAccount:$FLEET_SA"; then ok "role $_reader"; else
      do_or_dry g resource-manager folders add-iam-policy-binding "$id" \
        --member="serviceAccount:$FLEET_SA" --role="$_reader" --condition=None >/dev/null && add "role $_reader"; fi
  else
    if org_has_role "$id" "$_reader" "serviceAccount:$FLEET_SA"; then ok "role $_reader"; else
      do_or_dry g organizations add-iam-policy-binding "$id" \
        --member="serviceAccount:$FLEET_SA" --role="$_reader" --condition=None >/dev/null && add "role $_reader"; fi
  fi

  # The provisioner's service-account admin, WITHOUT delete. ADD the custom role's binding first and
  # remove the predefined role's only after it: a failed add must never leave the fleet SA with no
  # service-account admin at all.
  ensure_fleet_sa_admin_role "$_org_for_role" || return 1
  local _sa_admin="organizations/$_org_for_role/roles/$FLEET_SA_ADMIN_ROLE_ID" _fm="serviceAccount:$FLEET_SA"
  local _has _bind _unbind
  if [ "$kind" = folder ]; then
    _has=folder_has_role; _bind=(resource-manager folders); _unbind=(resource-manager folders)
  else
    _has=org_has_role; _bind=(organizations); _unbind=(organizations)
  fi
  if "$_has" "$id" "$_sa_admin" "$_fm"; then ok "role $_sa_admin"; else
    if do_or_dry g "${_bind[@]}" add-iam-policy-binding "$id" \
         --member="$_fm" --role="$_sa_admin" --condition=None >/dev/null; then add "role $_sa_admin"; else
      err "could not bind $_sa_admin — leaving $LEGACY_SA_ADMIN_ROLE in place"; return 1; fi
  fi
  if "$_has" "$id" "$LEGACY_SA_ADMIN_ROLE" "$_fm"; then
    if do_or_dry g "${_unbind[@]}" remove-iam-policy-binding "$id" \
         --member="$_fm" --role="$LEGACY_SA_ADMIN_ROLE" --condition=None >/dev/null; then
      add "removed $LEGACY_SA_ADMIN_ROLE from $_fm at $kind $id"; else
      err "could not remove $LEGACY_SA_ADMIN_ROLE: the provisioner can STILL delete service accounts"; return 1; fi
  else ok "no $LEGACY_SA_ADMIN_ROLE binding at $kind $id"; fi

  grant_conditional_project_iam_admin "$kind" "$id" || return 1

  echo "  NB: folder/org grants PREDEFINED roles only — APIs and project-scoped CUSTOM roles"
  echo "      are still per-project. This run does both on the targets below; a NEW project"
  echo "      needs its APIs enabled AND its custom roles bound before the fleet SA can serve it."
}

# Under folder/org reach the scope grant covers PREDEFINED roles only. A project-scoped
# custom role does not exist at that scope, so it must still be created and bound on every
# target — otherwise the fleet SA silently lacks it, `resource_roles.secrets` fails
# PERMISSION_DENIED fleet-wide after cutover, and dry-run cannot see it (the engine cannot
# read what it has no access to, so it reports a confident zero-drift). Guarded by
# tests/test_anchor.py::test_scope_reach_still_binds_project_scoped_custom_role.
grant_project_custom_roles(){ # key
  local key="$1" proj role role_id
  proj="$(proj_for_key "$key" || true)"
  [ -n "$proj" ] || { err "unknown project key '$key'"; return 1; }
  echo ""
  echo "──────────── per-project: $key ($proj) ────────────"
  if ! g projects describe "$proj" >/dev/null 2>&1; then
    err "cannot access '$proj' — enable APIs and bind custom roles manually"; return 1
  fi
  ensure_apis "$proj"
  for role in "${PROVISIONER_ROLES[@]}"; do
    # predefined roles and {scope} roles (org-level) came from the scope grant; only the legacy
    # {project}-templated ones remain per-project
    [ "${role#*\{project\}}" != "$role" ] || continue
    role_id="${role##*/}"
    ensure_custom_role "--project=$proj" "$role_id" || return 1
    role="${role//\{project\}/$proj}"
    if project_has_role "$proj" "$role" "serviceAccount:$FLEET_SA"; then ok "role $role"
    else do_or_dry g projects add-iam-policy-binding "$proj" \
           --member="serviceAccount:$FLEET_SA" --role="$role" --condition=None >/dev/null && add "role $role"; fi
  done
}

# ── run ─────────────────────────────────────────────────────────────────────
rc=0
ensure_host || rc=1

if [ "$REACH" = grant ]; then
  KEYS=()
  if [ "$#" -gt 0 ]; then KEYS=("$@"); else while IFS= read -r _k; do KEYS+=("$_k"); done < <(all_keys); fi
  for k in "${KEYS[@]}"; do grant_project "$k" || rc=1; done
  # jgdFleetSaAdmin is an ORG role: REACH=grant binds no service-account admin at all. Say so.
  echo "  ! REACH=grant binds NO service-account admin: jgdFleetSaAdmin is an org custom role (needs REACH=org|folder with ORG_ID)."
else
  # folder/org: grant reach once at scope, then still enable APIs on the known targets.
  if [ "$REACH" = folder ]; then grant_scope folder "$FOLDER_ID" || rc=1; else grant_scope org "$ORG_ID" || rc=1; fi
  KEYS=()
  if [ "$#" -gt 0 ]; then KEYS=("$@"); else while IFS= read -r _k; do KEYS+=("$_k"); done < <(all_keys); fi
  for k in "${KEYS[@]}"; do
    grant_project_custom_roles "$k" || rc=1
  done
fi

echo ""
echo "  → Provision workflow inputs (repoint .github/workflows/provision.yml auth at these):"
echo "      wif_provider    = projects/${HOST_NUM:-<HOST_NUMBER>}/locations/global/workloadIdentityPools/${POOL_ID}/providers/${PROVIDER_ID}"
echo "      service_account = ${FLEET_SA}"
echo ""
if [ "$rc" = 0 ]; then
  [ "$DRY_RUN" = "1" ] && echo "Dry-run complete — no changes made." || echo "Fleet anchor complete (host: $HOST_PROJECT, reach: $REACH)."
else
  echo "Finished with errors (see ✗ above). Fix access and re-run — it is idempotent."
fi
exit "$rc"
