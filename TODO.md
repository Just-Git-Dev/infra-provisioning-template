# TODO

- `engine/providers/gcp.py` (`ensure_service_accounts`, the `describe` read at ~:430): a live account whose display name AND description are both blank reads as absent (`core.read` strips the answer to ''), so every apply tries `create` and exits with ALREADY_EXISTS. Loud, nothing changed. Older than v1.19.0.
- `engine/providers/gcp.py` (`ensure_service_accounts`, the description compare): a config `description:` of only spaces updates the account on every run (the live value is trimmed, the wanted one is not). Older than v1.19.0.
