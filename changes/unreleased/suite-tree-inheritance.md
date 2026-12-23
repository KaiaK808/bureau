section: Added

- Local full-suite receipts now record the tested Git tree. `scripts/suite_inherit.py` lets a commit inherit a green suite only when its entire tree matches the tested commit, including documentation. **Upgrade:** Maintainers should verify the new `tree` field before reusing a receipt. Older version 1 receipts without it cannot qualify. Adopting repositories need no changes. Validation: focused local tests with temporary Git repositories, mutation checks, and a full two-shard suite on self-hosted Linux that passed after serial reruns of three slow files.
