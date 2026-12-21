# Bureau v3.13.1 · local Git checks run without GitHub tokens

**Published release · 2026-12-19 · source tag `v3.13.1`.** The [GitHub Release](https://github.com/KaiaK808/bureau/releases/tag/v3.13.1) (v3.13.1, "local Git checks run without GitHub tokens"), was published on 2026-12-19 and marked latest. Annotated tag `v3.13.1` (tag object `1ef82d605b8025560588ff54f65fd94fb38b976c`) points at merge commit `dcea9db678901567a33b2bb1e950a02b8a5f0851` of [#230](https://github.com/KaiaK808/bureau/pull/230), merged on 2026-12-19. v3.13.1 is a patch release on [v3.13.0](release-notes-v3.13.0.md) with compatible fixes only.

The release includes [#229](https://github.com/KaiaK808/bureau/pull/229) and [#228](https://github.com/KaiaK808/bureau/pull/228) in first-parent merge order through main `34f2305`. The [changelog](../CHANGELOG.md#3131---2026-12-19) includes both fragments. There are no fragmentless merges.

## What changed since v3.13.0

### Security

**Local Git checks run without GitHub tokens (#228).** A worktree diff can run a clean filter selected by the branch. Before running local Git checks that can execute branch code, the publication boundary removes `GH_TOKEN`, `GITHUB_TOKEN`, `GH_ENTERPRISE_TOKEN`, `GITHUB_ENTERPRISE_TOKEN` and copies of their values from the child environment. The filter can still run without inheriting those tokens. The agent Git wrapper screens the filtered environment and applies the same rule to the local commands it runs. If filtering removes any member of a counted Git configuration, the local command drops the whole set to avoid passing incomplete entries.

**Publication uses the pinned Git configuration (#228).** A push URL or URL rewrite supplied alongside a token-bearing HTTP header could disappear when the header was filtered out. Preparation now uses the same configuration for resolving the destination, pinning transport settings and inspecting askpass. These fixed reads retain configuration entries containing token copies and ignore the `GIT_CONFIG` file override that only `git config` honors. Remote Git operations and trusted `gh` calls keep the GitHub token variables. Agent `gh` calls remain blocked.

**Protected Git settings must agree (#228).** The boundary uses one ordered Git configuration listing to pin transport settings and check seven protected settings against the local read. The seven settings are `core.ignoreCase`, `core.precomposeUnicode`, `core.sparseCheckout`, `core.sparseCheckoutCone`, `core.bare`, `core.excludesFile` and `core.worktree`. Every occurrence must match in order, origin and literal value, including duplicate or overridden entries. A difference in either direction, or a change in repository discovery caused by filtering, stops preparation with exit 24. Malformed listings and invalid UTF-8 in the transport configuration also stop preparation with 24. See the [security policy](../SECURITY.md#code-from-the-branch-and-bureau-secrets).

### Documentation

**Published v3.13.0 record (#229).** The [archived notes](release-notes-v3.13.0.md) and [validation record](releases.md#v3130-validation-record) preserve the published tag, merge commit, GitHub Release, four independent review rounds, both full gate suites, release CI and tested-tree comparisons. Three Linux tests passed on serial rerun. Main push CI passed on the first attempt. Tag CI passed on the second attempt after a test timeout led to one macOS job rerun. The record refreshed the install and upgrade markers and regenerated the manual for `main` after publication. It requires only a source checkout update, with no separate adopter resync or compatibility change.

## New files

| File | Installation and purpose |
|---|---|
| `docs/release-notes-v3.13.0.md` | Unchanged archive of the previous release notes. |

This patch adds no runtime file. The manual retains the [v3.12.3 archive](release-notes-v3.12.3.md) and earlier release notes.

## Configuration and exit-code changes

No Bureau configuration key, default, protocol value or dependency changes in v3.13.1. The new preparation checks reuse [exit 24](exit-codes.md) for a blocked environment. Configuration schema versions 1 and 2, Spec Kit 1.2.2 and the current-workspace prepare/finish protocol remain unchanged. `agents.merge_mode` still defaults to `auto`. The unattended Claude advisor remains off unless explicitly enabled.

**Current Git requirements.** Earlier docs incorrectly listed Git 2.26 as the runtime minimum. The runtime needs Git 2.36+ because the boundary lists worktrees with `git worktree list --porcelain -z`. The full test suite needs Git 2.45+ because the SIGKILL recovery test relies on `GIT_NO_LAZY_FETCH` to prevent downloads of missing objects. Git first honored this setting in 2.45. A merge-only worker test uses `git merge-tree --write-tree`, added in Git 2.38. The fixtures themselves need Git 2.28+ for `git init -b`. In production, merge-only worker reuse still requires Git 2.38+.

Bash 3.2+, Python 3.9+, jq and curl remain required. The shared scheduler needs Node 18+. Existing provider and GitHub CLI authentication requirements remain. Semgrep, Trivy, merge-charter enrollment, acceptance declarations and local log scan/export stay optional. Test-wrapper stage routing stays dormant.

## Upgrade an existing installation

**From v3.13.0.** Follow [Upgrade from v3.13.0](migration.md#upgrade-from-v3130) in order. Pause dispatch, drain and stop drivers, and preserve work. Select the published source and compare installed script drift before resyncing the complete scripts scope with `/bureau-init --resync-scripts` (`$bureau-init --resync-scripts` in Codex). Install `bureau-boundary.py` and `bureau-review-config.py` together with the other scripts. Move any `http.extraHeader` set only via `GIT_CONFIG` to global or repository configuration. Run diagnostics. With schedulers and recurring automation still stopped, qualify one selected ticket through review in a fresh session without merging. For background runs, mark the start and check the boundary records changed since then. Accept the run only if every changed state has `"blocked": 0` and no event has `"operation": "remote_changed"`, even with a fresh `APPROVE` and exit 20. Inspect and accept the result before restarting the launcher or scheduler and unpausing dispatch. No Bureau configuration change or interfaces, CI or workflows resync is required. `--update` changes configuration only.

**If preparation stops with exit 24.** Check that filtering preserves repository discovery and that both configurations list the seven protected settings in the same order, with the same origin, value and number of occurrences. `GIT_CONFIG_PARAMETERS`, `GIT_CONFIG_COUNT` or `GIT_CONFIG_GLOBAL` can add a setting only the publication environment sees. A header-only `GIT_CONFIG_GLOBAL` can hide a global setting the local read still sees. Make both configurations agree by moving the setting into repository configuration or including the original global configuration from the header file. Then prepare a fresh stage because retries of the same stage still return 24.

**From v3.12.x or earlier.** Follow the [v3.13.0 upgrade](migration.md#upgrade-from-v3123) and its cumulative prerequisites first. You can resync scripts once to v3.13.1 without installing v3.13.0 separately if you complete every v3.13.0 step, including open PR review and qualification with fresh sessions.

## Compatibility and rollback

The patch preserves the GitHub CLI and protected-path boundaries, existing holds and all merge gates. A source update alone leaves installed scripts and running drivers unchanged. A resync neither clears holds nor creates publication proof.

To roll back, pause dispatch, drain and stop drivers, then follow the [restore procedure](migration.md#restore-the-pre-upgrade-installation) with the recorded previous source commit, complete asset set and installer records. Preserve later work and shared holds and evidence. Reconcile ownership and remote refs, run diagnostics and restart with fresh sessions. Returning to v3.13.0 reintroduces the risk that local Git filters inherit GitHub tokens. Rollback cannot undo a credential disclosure or remote write.

## Validation

The merged content baseline is main `34f2305`. The table follows first-parent merge order.

| PR | Merge commit | Change |
|---|---|---|
| [#229](https://github.com/KaiaK808/bureau/pull/229) | `6b5a2e2` | v3.13.0 publication record |
| [#228](https://github.com/KaiaK808/bureau/pull/228) | `34f2305` | Local Git token filtering, pinned destination and protected settings comparison |

The [fragments](../CHANGELOG.md#3131---2026-12-19) record checks at their own revisions. The security fix was exercised with local Git filters, disposable file remotes and dummy tokens. The publication record reports changelog, manual rendering, diff, documentation and internal-reference checks. Its maintainer-supplied release and CI results belong to v3.13.0. At that release, the manual live injection sample had not run and no adopting repository had resynced.

The maintainer supplied the independent review, gate suite results, CI records, tree comparisons and pre-flight results below. Both full gate suites ran on `e12f3ed`, the fix head of [#228](https://github.com/KaiaK808/bureau/pull/228). The release PR [#230](https://github.com/KaiaK808/bureau/pull/230) changed documentation only.

| Release check | Result / reference |
|---|---|
| Independent release review rounds | Six independent read-only rounds on [#230](https://github.com/KaiaK808/bureau/pull/230). Every round cited file and line evidence. From round 4 onward, review covered only the fix diff. All findings concerned the qualification recipe in [`docs/migration.md`](migration.md#upgrade-from-v3130). No round reported a P1. Round 1 on `dd3b611` found two P2 issues. Normal dispatch resumed before qualification and the combined upgrade could misread qualification results. Commit `e8e2008` fixed both. Round 2 on `e8e2008` found that the invalidation diagnostic could be invisible to the operator (one P2). Commit `d90bfae` fixed it. Round 3 on `d90bfae` found that failed boundary reads could still pass qualification (one P2). Commit `74d78b1` fixed it. Round 4 on `74d78b1` found one P2 and two P3 issues. Malformed states could still pass qualification (P2). Invalidation took precedence over a human hold (P3), and unreadable records bypassed the message that qualification was incomplete (P3). Commit `5ab2312` fixed all three. Round 5 on `5ab2312` found that malformed events could still pass qualification (one P3). Commit `e8b2efc` fixed it. Round 6 on `e8b2efc` approved the release PR with no findings. |
| macOS gate suite and tested ref | The full macOS suite ran on exact SHA `e12f3ed` on 2026-12-19. Each of the two shards reported 107 passed (214 of 214 in total). There were no reruns. |
| Remote gate suite and tested ref | The remote Linux suite host ran the full suite on exact SHA `e12f3ed` on 2026-12-19. The two shards reported 106 passed and 1 failed, and 105 passed and 2 failed. All three failures were known timeouts under parallel load. Each passed a direct serial rerun on the same checkout (`test_inline_merge_result` in 601 s, `test_insight_comment_privacy` in 606 s and `test_judged_stage_results` in 677 s). The suite counts as green after those reruns. |
| Release PR CI jobs, runs and results | Pull-request [run 50512600249](https://github.com/KaiaK808/bureau/actions/runs/50512600249) for [#230](https://github.com/KaiaK808/bureau/pull/230) on `e8b2efc` succeeded on attempt 1. |
| Release-branch and main push CI jobs, runs and results | Release-branch push [run 50512594658](https://github.com/KaiaK808/bureau/actions/runs/50512594658) on `e8b2efc` succeeded on attempt 1. Each new push cancelled the runs on the previous release-branch head. Main push test [run 50535158492](https://github.com/KaiaK808/bureau/actions/runs/50535158492) on merge commit `dcea9db` succeeded on attempt 1 with all 15 jobs passing, without reruns. The Pages [run 50535158618](https://github.com/KaiaK808/bureau/actions/runs/50535158618) on `dcea9db` succeeded. |
| Tag CI jobs, run and result | Tag push test [run 50535174413](https://github.com/KaiaK808/bureau/actions/runs/50535174413) on `v3.13.1` (peeled `dcea9db`) succeeded on attempt 1 with all 15 jobs passing, without reruns. |
| Final candidate/tag tested-tree comparison (`release_verify`) | Both `python3 scripts/release_verify.py e12f3ed e8b2efc` and `python3 scripts/release_verify.py e12f3ed v3.13.1` passed. The `templates/`, `tests/` and `scripts/` trees at the release head and tag are identical to those at tested head `e12f3ed`. |
| Published-text pre-flight (`release_preflight`) | With generic rules, `scripts/release_preflight.py` reported 0 hits on `e8b2efc` and 0 on tag `v3.13.1` (644 text files). Private terms were not configured. |
| Tag object and merge commit | Annotated tag `v3.13.1` (tag object `1ef82d605b8025560588ff54f65fd94fb38b976c`) points at merge commit `dcea9db678901567a33b2bb1e950a02b8a5f0851` of [#230](https://github.com/KaiaK808/bureau/pull/230), merged on 2026-12-19. |
| Publication date | The [GitHub Release](https://github.com/KaiaK808/bureau/releases/tag/v3.13.1) (v3.13.1, "local Git checks run without GitHub tokens"), was published on 2026-12-19 and marked latest. |
| Manual live injection sample and adopter qualification | The manual live injection sample was not run. Adopter qualification remains pending. The maintained adopter is resyncing directly from v3.12.3 to v3.13.1, skipping v3.13.0. It will qualify the resync on its next eligible ticket using the [qualification recipe](migration.md#upgrade-from-v3130). A second adopting repository will stay on an earlier release until its next change. |

This publication record follows the tag on main. The manual was regenerated with `python3 -B scripts/render_docs.py --ref v3.13.1` to keep repository links pinned to the release tag.

See [release tree verification](releases.md#verify-the-tested-release-trees) and the [published-text pre-flight](releases.md#pre-flight-the-published-text) for the procedures. The manual live injection sample remains a separate release-checklist item.

## Known limitations

- Validation of the fix used local Git filters and disposable file remotes with dummy tokens. Live GitHub authentication was not tested.
- The protected-settings check reads `git config --null --show-origin --list`. Support for this command at the runtime minimum is based on Git's version history. Only a current Git version was executed. This correction was not tested on Git 2.36 or 2.37. **Current Git requirements.** Earlier docs incorrectly listed Git 2.26 as the runtime minimum. The runtime needs Git 2.36+ because the boundary lists worktrees with `git worktree list --porcelain -z`. The full test suite needs Git 2.45+ because the SIGKILL recovery test relies on `GIT_NO_LAZY_FETCH` to prevent downloads of missing objects. Git first honored this setting in 2.45. A merge-only worker test uses `git merge-tree --write-tree`, added in Git 2.38. The fixtures themselves need Git 2.28+ for `git init -b`. In production, merge-only worker reuse still requires Git 2.38+.
- Command mediation, normal-login isolation and publication holds cannot contain arbitrary code running as the same user. Absolute executables, direct API calls, accessible credentials, replaced wrappers and private-state tampering remain outside the boundary. Keep agent credentials separate from merge authority and prevent direct base pushes on the server.
- PR and ref snapshots can detect some persistent changes after completion. They cannot undo merges or other remote writes. Transient changes, other refs and other clones may escape detection. A bypass base push indistinguishable from an independent advance still returns 20.
- Protected-path enforcement blocks subsequent Bureau publication and automatic merge. Local writes remain possible and held checkouts require human reconciliation. There are no protected-path exemptions. Unimported source templates, `SPEC.md` and CI workflows retain their separate policies.
- Initial history fetches need complete remote history and private disk space. Abnormal termination, live or reused owner PIDs, locked stores and removal failures can delay cleanup. Large-repository cost and durability on unwritable storage remain unqualified.
- Live Claude behavior with the forced nonessential-traffic guard was not tested.
- The gate suites and focused offline checks do not establish live-provider, manual injection or adopter qualification. Existing askpass, redaction/scanner, merge-charter and acceptance-contract limits continue to apply. No merge gate is relaxed.
