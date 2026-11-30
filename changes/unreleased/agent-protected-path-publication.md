section: Security

- Agent stages now hold protected instruction, lessons, prompt, configuration and enforcement-runtime changes before staging or publication, including intermediate commits and preservation paths. Every automatic merge independently requires a clean protected-path scan and trusted publication proof for the exact head, regardless of charter enrollment.
  Upgrade: Compare installation drift, resync scripts and restart drivers.
  Upgrade: Open PRs with protected changes need human inspection and merge, with no grandfathering; existing clean PRs without proof need human merge or a fresh validated publication.
  Validation: Added offline fixtures for protected-path variants, preservation routes and separate publication/merge mutation controls. Full test drivers and live providers were not run; syntax, compilation, documentation checks and small local file-remote probes were used.
  Validation: Agents can still write locally; held checkouts require human reconciliation and shared-account record tampering remains outside the boundary.
