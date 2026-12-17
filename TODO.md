# TODO

- `engine/providers/gcp.py` (`ensure_service_accounts`, the `describe` read at ~:430): a live account whose display name AND description are both blank reads as absent (`core.read` strips the answer to ''), so every apply tries `create` and exits with ALREADY_EXISTS. Loud, nothing changed. Older than v1.19.0.
- `engine/providers/gcp.py` (`ensure_service_accounts`, the description compare): a config `description:` of only spaces updates the account on every run (the live value is trimmed, the wanted one is not). Older than v1.19.0.
- `engine/providers/gcp.py` (`_sa_audit_findings`, the `no readable policy (SA absent?)` line): decide whether the audit should report a declared, not-retired account that is missing as a finding (today, since v1.19.1, it prints the line and goes on, as it did for NOT_FOUND). Not a finding in v1.19.1; not yet put to the owner.
