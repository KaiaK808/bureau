section: Fixed

- Add the eleven missing Linux shard-weight rows and check entrypoint coverage in the existing shard driver, rejecting missing and stale rows while ignoring comments. **Upgrade:** no adopting-repository action or asset resync is required; contributors must include a weight row with each new test entrypoint. Existing weights are preserved and the new macOS cells remain unmeasured (`-`). Validation: focused shard-driver controls, documentation and internal-reference checks; full-suite and hosted CI validation remain required separately.
