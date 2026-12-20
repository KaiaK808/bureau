section: Added

- Maintainers can regenerate prompt goldens with offline fixtures and check each added line against its source template. **Upgrade:** After changing a prompt or acceptance brief, run `BUREAU_UPDATE_GOLDENS=1 python3 -B tests/update_goldens.py` locally and include the reviewed fixtures with the template change. Existing installations need no resync. Validation uses fake providers and local Git history. The guard needs the change's merge base or the previous commit.
