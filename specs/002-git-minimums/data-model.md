# Documentation model for Git prerequisites

## Reader decisions

| Installed Git | Fixture initialization | Shared runtime | Production merge-only worker reuse | Read-only recovery in a partial clone with a promisor remote | Full test suite |
|---|---|---|---|---|---|
| Earlier than 2.26 | No | No | No | No | No |
| 2.26 or 2.27 | No | No | No | No | No |
| 2.28 through 2.35 | Yes | No | No | No | No |
| 2.36 or 2.37 | Yes | Yes | No | No | No |
| 2.38 through 2.44 | Yes | Yes | Yes | No | No |
| 2.45 or later | Yes | Yes | Yes | Yes | Yes |

Each answer covers only the Git requirement. Other tools and worker eligibility checks still apply. The earlier Git 2.26 runtime minimum was wrong. That version supplies `git config --show-scope` for scoped askpass discovery.

| Activity | Minimum | Reason |
|---|---|---|
| Fixture initialization | Git 2.28 | `git init -b` selects the initial branch. |
| Shared runtime | Git 2.36 | The boundary lists worktrees with `git worktree list --porcelain -z`. |
| Production merge-only worker reuse | Git 2.38 | `git merge-tree --write-tree` verifies the committed merge tree before reuse. |
| Read-only recovery in a partial clone with a promisor remote | Git 2.45 | Older Git versions ignore `GIT_NO_LAZY_FETCH` and may fetch missing objects lazily. |
| Full test suite | Git 2.45 | The SIGKILL recovery test needs Git to honor `GIT_NO_LAZY_FETCH`, added in 2.45. A merge-only worker test needs `git merge-tree --write-tree`, added in 2.38. |

## Publication rules

Review each table row, step or paragraph as an independent prerequisite. Preserve the local explanation of askpass discovery, hooks, merge checks and measured versions. Keep versioned release notes and the changelog unchanged.

A mapped Markdown source and its generated page must give the same answers. Compare both against the [reader contract](contracts/git-requirements.md). The single Documentation entry states when operators and contributors must upgrade. The version table describes requirements only. The documentation checks ran on Git 2.50.1 only.
