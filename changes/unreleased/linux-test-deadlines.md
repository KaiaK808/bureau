section: Fixed

- Give four tests Linux deadlines at least 50% longer than their slowest observed serial runs. **Upgrade:** No resync is needed. Maintainers should preserve the Linux minimums in `tests/README.md` after merging hosted timings. Validation: Deadline and shard balance tests cover the new weights, and a full two-shard suite on self-hosted Linux passed with no serial reruns.
