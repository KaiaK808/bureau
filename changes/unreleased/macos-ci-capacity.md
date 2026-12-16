section: Changed

- Refresh the macOS shard weights from measured hosted CI timings, run the full macOS suite in ten shards instead of seven so each shard stays under one hour, and allow the focused pull request macOS set 60 to 120 runner-minutes, since the current weights estimate about 107. **Upgrade:** no adopting-repository action or asset resync is required; this changes only Bureau's own CI.
