section: Security

- The publication boundary now removes all four GitHub token variables and copies of their values before running local Git checks. A clean filter triggered by a worktree diff can no longer read those tokens from its environment. Remote Git operations and `gh` keep their credentials. **Upgrade:** Compare installed scripts, resync scripts and restart drivers. No configuration changes are required. Validation covers local Git filters and disposable file remotes with dummy tokens. Live GitHub authentication was not tested.
