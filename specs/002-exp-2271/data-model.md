# Documentation model for Git prerequisites

## Reader decisions

| Installed Git | Fixture initialization | Shared runtime | Full test suite | Production merge-only worker reuse |
|---|---|---|---|---|
| Earlier than 2.26 | No | No | No | No |
| 2.26 or 2.27 | No | No | No | No |
| 2.28 through 2.35 | Yes | No | No | No |
| 2.36 or 2.37 | Yes | Yes | No | No |
| 2.38 or later | Yes | Yes | Yes | Yes |

Each answer covers only the Git requirement. Other tools and worker eligibility checks still apply. The earlier Git 2.26 runtime minimum was wrong. That version supplies `git config --show-scope` for scoped askpass discovery.

| Activity | Minimum | Reason |
|---|---|---|
| Fixture initialization | Git 2.28 | `git init -b` selects the initial branch. |
| Shared runtime | Git 2.36 | The boundary lists worktrees with `git worktree list --porcelain -z`. |
| Full test suite | Git 2.38 | A merge-only worker test requires a successful retry using `git merge-tree --write-tree`. |
| Production merge-only worker reuse | Git 2.38 | The same command verifies the committed merge tree before reuse. |

## Publication rules

Review each table row, step or paragraph as an independent prerequisite. Preserve the local explanation of askpass discovery, hooks, merge checks and measured versions. Keep versioned release notes and the changelog unchanged.

A mapped Markdown source and its generated page must give the same answers. Compare both against the [reader contract](contracts/git-requirements.md). The single Documentation entry states when operators and contributors must upgrade. The version table describes requirements only. No run on Git 2.36 or 2.37 was performed.
