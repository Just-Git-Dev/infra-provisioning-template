# Recorded gcloud output (read-only, 2026-10-21; org id and account replaced with placeholders)

- `role_describe_org_exists.out` — `gcloud iam roles describe repoAdmin --organization=123456789012 '--format=value(name,stage,deleted)'` (stdout, rc 0)
- `role_describe_org_missing.err` — `gcloud iam roles describe noSuchRoleXyz --organization=123456789012 '--format=value(name,stage,deleted)'` (stderr, rc 1, NOT_FOUND)
- `role_describe_denied.err` — `gcloud iam roles describe repoAdmin --project=no-such-proj-zz9 '--format=value(name,stage,deleted)'` (stderr, rc 1, PERMISSION_DENIED)

Not recorded: a DELETED role (none exists to record); the engine's handling of one is unverified.

`jobs_list.json` is the recorded shape of `gcloud run jobs list --format=json(metadata.name,metadata.labels)` with the names replaced.

`handover-cases.json` is the shared hand-over fixture, byte for byte the same in the shared register workflows; its sha256 is pinned in `tests/test_handover.py`.
