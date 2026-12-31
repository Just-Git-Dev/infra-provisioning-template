# Fast publish checks: the pre-push hook AND ci.yml run them; the test suites run in CI only (owner
# rule 2026-12-14). ci.yml calls the same targets, so the two cannot drift (tests/test_ci_make_targets.py
# fails if they do). Tool pins below must equal the SC_VERSION / AL_VERSION / ZZ_VERSION in ci.yml.
SHELL := bash
.SHELLFLAGS := -eo pipefail -c

SHELLCHECK_VERSION := 0.11.0
ACTIONLINT_VERSION := 1.7.12
ZIZMOR_VERSION := 1.31.1

# A fetched gitleaks (see tools-gitleaks) goes first on PATH for every target.
export PATH := $(CURDIR)/.tools/bin:$(PATH)

# Commits whose messages `make names` scans. The pre-push hook pins the tree to the pushed commit,
# so origin/main..HEAD is exactly what is being pushed.
NAMES_RANGE ?= origin/main..HEAD

# Fast publish checks: the hook AND ci.yml run them (owner rule 2026-12-14); order here is the
# hook's run order. Add a check by adding a target, listing it here and calling it in ci.yml.
PREPUSH_CHECKS := tools actionlint canary shellcheck composite zizmor
# Laptop-only, run by the hook after PREPUSH_CHECKS. secrets scans only the pushed commits.
LOCAL_CHECKS := names secrets
# ci.yml runs these; the laptop runs one on demand (make <target>), never as a set (owner rule
# 2026-12-14: a public repo runs its test suites in GitHub CI). venv is reached from the hook only
# as a prerequisite of composite.
CI_ONLY_CHECKS := venv tests
# Everything ci.yml must call. Derived; no aggregate target runs it.
CHECKS := $(PREPUSH_CHECKS) $(CI_ONLY_CHECKS)

# CI runs python3.12; prefer it, then 3.13 (the laptop's python3 may be newer with no pytest).
PYBIN := $(shell command -v python3.12 || command -v python3.13 || command -v python3)
VENV := .venv
PY := $(VENV)/bin/python

.PHONY: prepush ci hooks $(CHECKS) $(LOCAL_CHECKS) tools-gitleaks

# The pre-push hook's gate: the fast publish checks only, in the lists' order.
prepush:
	@if [ "$$(git config core.hooksPath 2>/dev/null)" != ".githooks" ]; then \
	  echo "prepush: warning: pre-push hook not installed; run 'make hooks'"; fi
	@start=$$(date +%s); n=0; for t in $(PREPUSH_CHECKS) $(LOCAL_CHECKS); do \
	  echo "== prepush: $$t"; \
	  make --no-print-directory $$t || { echo "prepush: FAILED at target '$$t' ($$n of $(words $(PREPUSH_CHECKS) $(LOCAL_CHECKS)) checks passed before it)"; exit 1; }; \
	  n=$$((n+1)); \
	done; echo "prepush: OK, $$n of $(words $(PREPUSH_CHECKS) $(LOCAL_CHECKS)) checks ran and passed, $$(( $$(date +%s) - start ))s"

# Retired: a stale "run make ci before pushing" must fail loudly, not run suites on the laptop.
ci:
	@echo "make ci is retired: the hook runs \`make prepush\`; the suites run in GitHub CI on the pull request; to reproduce one CI job run \`make <target>\`" >&2; exit 2

hooks:
	git config core.hooksPath .githooks
	@echo "pre-push hook installed (core.hooksPath=.githooks)"

# Build .venv from the pinned requirements on first run; rebuild when the file changes.
venv: $(VENV)/.stamp
$(VENV)/.stamp: requirements-ci.txt
	$(PYBIN) -m venv $(VENV)
	$(PY) -m pip install --quiet --require-hashes --only-binary :all: -r requirements-ci.txt
	touch $@

# Maintenance, NOT in CHECKS: regenerate the hash-locked requirements-ci.txt from requirements-ci.in
# with a pinned pip-tools in its own venv (all platforms' hashes, so the laptop and CI both install).
LOCKVENV := .venv-lock
.PHONY: lock
lock:
	$(PYBIN) -m venv $(LOCKVENV)
	$(LOCKVENV)/bin/python -m pip install --quiet -r requirements-lock.txt
	$(LOCKVENV)/bin/pip-compile --quiet --generate-hashes --allow-unsafe --strip-extras --no-emit-index-url --output-file requirements-ci.txt requirements-ci.in

# Engine unit tests (gcloud/kubectl seams stubbed, no cloud access), the bootstrap anchors
# (gcloud stubbed on PATH), and this gate's own tests.
tests: venv
	$(PY) tests/test_engine.py
	$(PY) tests/test_kubernetes.py
	$(PY) tests/test_provider_isolation.py
	$(PY) tests/test_repo_links.py
	$(PY) tests/test_service_agents.py
	$(PY) tests/test_baseline.py
	$(PY) tests/test_custom_role_exists.py
	$(PY) tests/test_secret_audit.py
	$(PY) tests/test_retire.py
	$(PY) tests/test_retired_soft_deleted.py
	$(PY) tests/test_sa_orphans.py
	$(PY) tests/test_stray_roles.py
	$(PY) tests/test_wif_prune.py
	$(PY) tests/test_human_managed.py
	$(PY) tests/test_foreign_members.py
	$(PY) tests/test_absent_account.py
	$(PY) tests/test_image_consumers.py
	$(PY) tests/test_no_new_keys_no_change.py
	$(PY) tests/test_account_set_roles.py
	$(PY) tests/test_job_audit.py
	$(PY) tests/test_handover.py
	$(PY) tests/test_project_made_prune.py
	$(PY) tests/test_kms_used_by.py
	$(PY) tests/test_anchor.py
	$(PY) tests/test_ci_make_targets.py
	$(PY) tests/test_pre_push_hook.py
	$(PY) tests/test_hash_locked_installs.py
	$(PY) tests/test_no_real_cloud_cli.py
	$(PYBIN) scripts/test_check_secrets.py

# Fails when a local linter differs from the version CI pins: another version is not the same gate.
tools:
	@bad=0; \
	got=$$(shellcheck --version 2>/dev/null | sed -n 's/^version: //p'); \
	[ "$$got" = "$(SHELLCHECK_VERSION)" ] || { echo "tools: shellcheck '$$got' != pinned $(SHELLCHECK_VERSION); install: brew install shellcheck (or the v$(SHELLCHECK_VERSION) release from github.com/koalaman/shellcheck)"; bad=1; }; \
	got=$$(actionlint --version 2>/dev/null | sed -n 1p); \
	[ "$$got" = "$(ACTIONLINT_VERSION)" ] || { echo "tools: actionlint '$$got' != pinned $(ACTIONLINT_VERSION); install: go install github.com/rhysd/actionlint/cmd/actionlint@v$(ACTIONLINT_VERSION) (or the release from github.com/rhysd/actionlint)"; bad=1; }; \
	[ $$bad = 0 ] && echo "tools: shellcheck $(SHELLCHECK_VERSION), actionlint $(ACTIONLINT_VERSION)"

# actionlint runs shellcheck over every `run:` body; the explicit path stops it falling back to another one.
actionlint: tools
	actionlint -shellcheck="$$(command -v shellcheck)"

# Positive control: a wrong -shellcheck path makes actionlint report success with no shellcheck at all.
canary: tools
	@d=.ci-canary; rm -rf $$d; mkdir -p $$d/.github/workflows; trap 'rm -rf $$d' EXIT; \
	printf 'on: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: |\n          f=$$(ls)\n          rm $$f\n' \
	  > $$d/.github/workflows/canary.yml; \
	cd $$d; out=$$(actionlint -shellcheck="$$(command -v shellcheck)" .github/workflows/canary.yml 2>&1 || true); \
	grep -q SC2086 <<<"$$out" || { echo "::error::canary SC2086 not reported; shellcheck is not running inside actionlint"; echo "$$out"; exit 1; }; \
	echo "canary: SC2086 reported (examined 1 canary workflow)"

# actionlint's shellcheck pass covers `run:` bodies only; bootstrap/*.sh are the anchors.
shellcheck: tools
	shellcheck bootstrap/*.sh

# actionlint lints workflows, not action.yml: extract the composite action's run: bodies and shellcheck them.
composite: tools venv
	$(PY) scripts/extract_action_shell.py > .ci-action-steps.sh
	rc=0; shellcheck --shell=bash .ci-action-steps.sh || rc=$$?; rm -f .ci-action-steps.sh; exit $$rc

# A moved tag on an action in our workflows or action.yml is a supply-chain event for every consumer.
# zizmor security audit, default persona, policy in zizmor.yml (unpinned refs among it). --offline:
# the online audits need a token, and a PR from a fork must not be handed one. Checks its own version,
# not via `tools`: the CI job that runs it installs only zizmor.
zizmor:
	@got=$$(zizmor --version 2>/dev/null | awk '{print $$2}'); \
	[ "$$got" = "$(ZIZMOR_VERSION)" ] || { echo "zizmor: '$$got' != pinned $(ZIZMOR_VERSION); install: brew install zizmor (or the v$(ZIZMOR_VERSION) release from github.com/zizmorcore/zizmor)"; exit 1; }
	zizmor --offline --no-progress --config zizmor.yml .github/workflows action.yml

# This repo is public: no consumer project, person or org id (DECISIONS 2026-11-23). Laptop-only
# (LOCAL_CHECKS): the list is NOT in the repo, it is $$NAME_DENYLIST_FILE or
# ~/.config/jgd/public-denylist.txt; no list = FAIL. Prints file:line + pattern number, never the
# text. Vendored from the fleet skill public-name-guard: never edit scripts/check_names.py here.
# Self-test first (stdlib only, no venv), then the check.
names:
	$(PYBIN) scripts/test_check_names.py
	NAMES_RANGE="$(NAMES_RANGE)" $(PYBIN) scripts/check_names.py --root .

# The local secret scanner, vendored from the fleet skill public-secret-guard (never edit
# scripts/check_secrets.py here). Scans only the commits being pushed (PUSH_RANGES_FILE, set by the
# hook; unset means HEAD --not --remotes). Laptop-only (LOCAL_CHECKS).
secrets: tools-gitleaks
	$(PYBIN) scripts/check_secrets.py --root .

# Fetch the pinned gitleaks into the gitignored .tools/bin (checksum verified; idempotent).
tools-gitleaks:
	$(PYBIN) scripts/check_secrets.py --install
