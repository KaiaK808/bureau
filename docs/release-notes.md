# Bureau v3.13.1 — local Git checks run without GitHub tokens

**Release preparation · planned 2026-12-19 · source tag `v3.13.1` once published.** v3.13.1 is a patch release on [v3.13.0](release-notes-v3.13.0.md) with compatible fixes only. Tagging and publication remain separate maintainer operations.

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

Bash 3.2+, Python 3.9+, Git 2.26+, jq and curl remain required. Merge-only worker reuse needs Git 2.38+ and the shared scheduler needs Node 18+. Existing provider and GitHub CLI authentication requirements remain. Semgrep, Trivy, merge-charter enrollment, acceptance declarations and local log scan/export stay optional. Test-wrapper stage routing stays dormant.

## Upgrade an existing installation

**From v3.13.0, once v3.13.1 is published.** Follow [Upgrade from v3.13.0](migration.md#upgrade-from-v3130) in order. Pause dispatch, drain and stop drivers, and preserve work. Select the published source and compare installed script drift before resyncing the complete scripts scope with `/bureau-init --resync-scripts` (`$bureau-init --resync-scripts` in Codex). Install `bureau-boundary.py` and `bureau-review-config.py` together with the other scripts. Move any `http.extraHeader` set only via `GIT_CONFIG` to global or repository configuration. Run diagnostics. With schedulers and recurring automation still stopped, qualify one selected ticket through review in a fresh session without merging. For background runs, mark the start and check the boundary records changed since then. Accept the run only if every changed state has `"blocked": 0` and no event has `"operation": "remote_changed"`, even with a fresh `APPROVE` and exit 20. Inspect and accept the result before restarting the launcher or scheduler and unpausing dispatch. No Bureau configuration change or interfaces, CI or workflows resync is required. `--update` changes configuration only.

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

The combined v3.13.1 release checks remain pending. The maintainer will record the tested refs and results below.

| Release check | Result / reference |
|---|---|
| Independent release review rounds | TBD |
| macOS gate suite and tested ref | TBD |
| Remote gate suite and tested ref | TBD |
| Release PR CI jobs, runs and results | TBD |
| Release-branch and main push CI jobs, runs and results | TBD |
| Tag CI jobs, run and result | TBD |
| Final candidate/tag tested-tree comparison (`release_verify`) | TBD |
| Published-text pre-flight (`release_preflight`) | TBD |
| Tag object and merge commit | TBD |
| Publication date | TBD |
| Manual live injection sample and adopter qualification | TBD |

Before publication, record exact refs and results, run [release tree verification](releases.md#verify-the-tested-release-trees) and complete the [published-text pre-flight](releases.md#pre-flight-the-published-text). This preparation changes documentation only. The `templates/`, `tests/` and `scripts/` trees must remain identical to `34f2305`. Rendering the manual with `python3 -B scripts/render_docs.py --ref v3.13.1` binds repository links to the planned tag without verifying the remote tag or deployment.

## Known limitations

- Validation of the fix used local Git filters and disposable file remotes with dummy tokens. Live GitHub authentication was not tested.
- The protected-settings check reads `git config --null --show-origin --list`. Support on the documented minimum Git 2.26 is based on Git's version history. Only a current Git version was executed.
- Command mediation, normal-login isolation and publication holds cannot contain arbitrary code running as the same user. Absolute executables, direct API calls, accessible credentials, replaced wrappers and private-state tampering remain outside the boundary. Keep agent credentials separate from merge authority and prevent direct base pushes on the server.
- PR and ref snapshots can detect some persistent changes after completion. They cannot undo merges or other remote writes. Transient changes, other refs and other clones may escape detection. A bypass base push indistinguishable from an independent advance still returns 20.
- Protected-path enforcement blocks subsequent Bureau publication and automatic merge. Local writes remain possible and held checkouts require human reconciliation. There are no protected-path exemptions. Unimported source templates, `SPEC.md` and CI workflows retain their separate policies.
- Initial history fetches need complete remote history and private disk space. Abnormal termination, live or reused owner PIDs, locked stores and removal failures can delay cleanup. Large-repository cost and durability on unwritable storage remain unqualified.
- Live Claude behavior with the forced nonessential-traffic guard was not tested.
- Focused offline checks and historical v3.13.0 results do not establish combined-release, live-provider, manual injection or adopter qualification. Existing askpass, redaction/scanner, merge-charter and acceptance-contract limits continue to apply. No merge gate is relaxed.
