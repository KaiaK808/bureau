section: Documentation

- The v3.11.0 upgrade guide now tells adopting repositories whose tests copy single functions out of `scripts/bureau-config.sh` to also copy the three redaction helpers, set the scripts directory and keep `python3` available, with a search recipe to find such tests. An adopting repository hit this after its v3.11.0 resync. Documentation only; no script, configuration or behaviour change.
