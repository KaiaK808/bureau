section: Changed

- Repository CI test jobs may now run for up to 120 minutes, up from 90, because the longest Linux full shard was finishing within seconds of the old limit. The Trivy qualification job keeps its 20-minute limit. **Upgrade:** none; this changes only Bureau's own CI workflow, and adopter templates are unchanged.
