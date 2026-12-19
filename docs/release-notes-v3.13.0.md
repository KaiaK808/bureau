# Bureau v3.13.0 — The agent boundary covers GitHub and protected paths

**Published release · 2026-12-18 · source tag `v3.13.0`.** The [GitHub Release](https://github.com/KaiaK808/bureau/releases/tag/v3.13.0), "Bureau v3.13.0 — The agent boundary covers GitHub and protected paths", was published on 2026-12-18 and marked latest. Annotated tag `v3.13.0` (tag object `5889e6a2942323f3d447c59712a948f5eca341e8`) points at merge commit `90eb18fcc0e341507723a5c16f935e26a7151c8a` of [#227](https://github.com/KaiaK808/bureau/pull/227), merged on 2026-12-18. The merge has parents `d84ffe2` and `04c8064`. Its tree equals the tree of release head `04c8064`. v3.13.0 is a minor release on [v3.12.3](release-notes-v3.12.3.md).

The release includes [#210](https://github.com/KaiaK808/bureau/pull/210), [#211](https://github.com/KaiaK808/bureau/pull/211), [#212](https://github.com/KaiaK808/bureau/pull/212), [#213](https://github.com/KaiaK808/bureau/pull/213), [#216](https://github.com/KaiaK808/bureau/pull/216), [#217](https://github.com/KaiaK808/bureau/pull/217), [#218](https://github.com/KaiaK808/bureau/pull/218), [#220](https://github.com/KaiaK808/bureau/pull/220), [#222](https://github.com/KaiaK808/bureau/pull/222), [#223](https://github.com/KaiaK808/bureau/pull/223), [#224](https://github.com/KaiaK808/bureau/pull/224), [#225](https://github.com/KaiaK808/bureau/pull/225) and [#226](https://github.com/KaiaK808/bureau/pull/226) in first-parent merge order, through main `d84ffe2`. The [changelog](../CHANGELOG.md#3130---2026-12-18) includes all fifteen release fragments and a separate entry for the test-only merge #220, which had no fragment. This content accumulated on main alongside the v3.12 maintenance releases; it is not a linear range of changes made after the v3.12.3 publication.

## What changed since v3.12.3

### Security

**Agent GitHub CLI boundary and trusted PR snapshots (#212).** Every unattended Claude and Codex child receives a wrapper denying every `gh` invocation, including reads, authentication, aliases, extensions and API calls. After either environment filter and provider login setup, a fresh empty `GH_CONFIG_DIR` and disabled prompts isolate the normal stored CLI login; existing token filtering remains. A mediated call records a boundary event and holds with 25 even if the agent ignores its command failure. Trusted shell reads supply agent context. Before and after each agent stage, shell snapshots bind the known PR number, state, head SHA, head branch, target and merge commit. Unexpected merges or changed PR state, head or target hold before further routing, with PR checks preceding base-advance classification. The merge stage keeps trusted shell authority and independent gates; its agent conflict resolver receives the same child boundary. No operator logout or credential migration is required.

**Protected paths held before staging, publication and automatic merge (#213).** The boundary freezes trusted instruction imports, prompts, lessons, configuration and enforcement runtime before agent work. It checks every unpublished commit, including an edit later restored, the final tree, index, worktree and stageable untracked content before staging and again before publication or confirmation. Protection includes instruction symlinks and exact in-repository imports, all installed runtime paths at any depth, committed caches, root `.env`, Spec Kit helpers and the constitution, with case-insensitive matching. Ordinary untracked helper bytecode and `.env` keep their staging exclusions. Trusted merge/rebase layers must match an operation side or Bureau's clean three-way merge using pinned base attributes; custom merge drivers or ambiguous dirty protected layers hold. Pending records precede launch, frozen validators and private checksums survive editable-checkout changes, and bounded outward reports retain full local evidence. Holds preserve the checkout and commits, publish nothing and keep held spec work out of Triage, including failure, timeout and EXIT preservation paths.

Every automatic merge independently requires a clean protected-path scan and a trusted publication record bound to the exact head, ticket ref, base and destination, in both gate evaluations and regardless of charter enrollment. There is no grandfathering or protected-path authorization in this version. Open PRs with protected changes require human inspection and merge; clean PRs without proof require a human merge or fresh validated publication. Source `templates/scripts/`, `SPEC.md` and CI workflows are outside this rule unless another protected rule or trusted import applies. CI policy retains its charter and write-scope rules. See [protected publication validation](configuration.md#protected-publication-validation).

**Neutralised alternate-reference command (#218).** Agent Git fixes `core.alternateRefsCommand` to a trusted shell no-op after caller settings, preventing alternate-reference enumeration from executing a configured program supplied through `-c`, `--config-env` or repository configuration. `core.alternateRefsPrefixes` keeps its filtering behavior, and Claude Code's accepted background Git calls remain accepted without attempt events.

### Added

**Read-only recovery report after a killed stage (#211).** `python3 -B scripts/bureau-runtime.py recovery-report --repo "$PWD" --ticket "$ISSUE"` inventories the selected ticket's leftovers in hold, lease, merge commit, worktree order. Existing unregistered-worktree, local-commit and stale ownership/release refusals point to it without changing their exits or adding a start gate. The report continues past malformed or deeply nested records, unsafe paths and per-record/workspace failures, bounds regular-file reads to 1 MiB, escapes controls and quotes commands. It respects current ownership and clean review checkpoints, disables Git hooks, fsmonitor, global/system configuration, optional locks and lazy fetching, and skips status for split-index checkouts to avoid refreshing shared indexes. Repository-local status filters remain operator-controlled. A printed report returns 0 even with leftovers; usage/repository errors return nonzero. It never signals processes or clears ownership and prints no command that moves, removes or resets a folder. Save partial work, including untracked and ignored files, and stop all writers before following its guidance. See [recovery guidance](troubleshooting.md#sigkill-left-a-process-hold-at-restart).

**Optional pinned history deadlines and session stores (#213).** `repo.boundary_history.initial_fetch_seconds` defaults to 600 (range 30 to 7200); `incremental_fetch_seconds` and `read_seconds` each default to 120 (range 10 to 1800). Integer seconds are pinned from the initial trusted configuration; unknown keys, invalid types and out-of-range values refuse preparation. Session-owned private history stores retain only validated remote tips for incremental negotiation, with independent objects and raw hash-checked local imports kept separate from remote provenance. Every call recreates the empty graft file and refuses commondir redirects. Stores are removed on holds and after the last session publication, including EXIT preservation and upstream ports; preparation nonblockingly prunes dead-owner stores older than 24 hours. Removal failures are reported without changing state, and live or reused owner PIDs delay pruning. Small state, checksum and event records remain. The first fetch requires complete remote history and private disk space; large-repository cost is unmeasured.

### Fixed

**Boundary state validation (#212).** Exact field types, latch codes, required fields, ref maps, PR records and denial events are validated before use. Malformed, partial, unknown, duplicate-key, undecodable or unreadable state cannot authorize publication or expose its contents. Invalid establishment latches 24, unusable remote-read state latches 18, and a recognizable existing human hold stays 25 in both state and outcome. Invalidation atomically replaces unusable state with the failure latch; status without a pin returns 24. Unwritable storage still cannot establish durability.

**PR discovery and legacy snapshots (#212).** Resolve the ticket branch once for PR lookup and the Git snapshot. Full symbolic `refs/heads/` fallback keeps protected-base exclusions and resists same-named tag collisions; detached or non-branch symbolic HEAD provides no fallback. Invalid PR head/base refs and JSON decoder exceptions latch 18 rather than escaping with arbitrary failures. The original writer's exact begin/completed snapshot shapes are accepted only for pins without a PR, normalizing missing PR fields to null. Controls and surrogates in saved refs are refused before Git; invalid denied target refs become null so denial events still reach the journal.

**Intermediate protected-history trees (#213).** Required validation imports intermediate unpublished trees even when the final tip restores a trusted tree or an earlier provenance check imported only commits. Edit-then-restore remains a human hold. The merge harness resolves its source when sourced, and the reused-temp askpass fixture establishes its frozen validator through the real shell before checking refusal on the next pass.

**Process-state row tolerance (#222).** Malformed rows for unrelated numeric process groups no longer invalidate inspection. Checked groups remain strict; an unreadable group field triggers one retry with the same arguments and timeout. Errors retain their existing text with a fixed row-shape label and no process output. Zombie handling is unchanged.

**Disabled nonessential Claude traffic in background stages (#225).** Every background Claude child Bureau launches gets `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1` forced after environment filtering, preventing background plugin and marketplace sync from calling Git inside a stage and reaching the agent boundary. A parent value cannot relax the guard; Codex children and interactive Claude outside Bureau are unchanged. Live Claude behavior was not tested.

**Included from the v3.12 maintenance line.** The fixes already released in [v3.12.1](release-notes-v3.12.1.md), [v3.12.2](release-notes-v3.12.2.md) and [v3.12.3](release-notes-v3.12.3.md) reached main through [#209](https://github.com/KaiaK808/bureau/pull/209), #216 and #223. They are included here as previously released fixes.

### Testing

**Deterministic insight-comment privacy fixture (#220).** The test's `python3` shadow forwards through a subshell, keeping Bash from replacing a background specialist shell before its provider runs. Runtime behavior is unchanged; this test-only merge has no fragment or adopter resync.

**CI shard weights and macOS capacity (#224).** Bureau's own CI adds twelve missing Linux weight rows and a coverage check that rejects test entrypoints without a row and rows for deleted files. Refreshed macOS weights spread the full macOS matrix across ten shards; the focused macOS set may now use 60 to 120 runner-minutes, with a current estimate of about 107. No adopter action or asset resync is required.

**Longer CI test job limit (#226).** Bureau's own CI test jobs may now run for up to 120 minutes, up from 90, because the longest Linux full shard was finishing within seconds of the old limit. The Trivy qualification job keeps its 20-minute limit, and the adopter workflow templates are unchanged, so no adopter action or asset resync is required.

### Documentation

**Published v3.12.1, v3.12.2 and v3.12.3 records (#210, #217, #223).** Archived release notes and the [historical validation records](releases.md#previous-stable-releases) preserve published tags/merges, release bodies and source-tag footers, independent reviews, gate suites, CI reruns and cancellations, tested-tree comparisons and pre-flight limits. The v3.12.1 record's private-terms list was recreated with limits; v3.12.2 did not recreate it and v3.12.3 did not use it. These records refreshed install/upgrade markers and rendered the manual for main after publication. They require only a source checkout update, with no separate adopter resync or compatibility change, and do not validate v3.13.0. Their recorded lack of manual live injection and pending adopter qualification remain historical facts.

## New files and state

| File or state | Installation and purpose |
|---|---|
| `docs/release-notes-v3.12.3.md` | Unchanged archive of the previous release notes. |
| `<git common dir>/bureau/agent-boundaries/` | Extended private session state, frozen validators, checksums, events and own-object history stores; keep inspection records when reconciling holds. |
| `<git common dir>/bureau/publications/` | Trusted exact-head publication proof required by automatic merge; resync does not fabricate records. |

The complete scripts scope updates existing runtime helpers together; no new runtime executable is introduced. Test fixtures remain source-repository assets.

## Configuration and exit-code changes

| Behavior or key | Default and operator action |
|---|---|
| Agent GitHub CLI and PR snapshots | Mandatory for both providers; no agent-side `gh` exemption. Move custom calls to trusted shell steps. |
| Protected paths and exact-head publication proof | Mandatory before publication and automatic merge, independent of charter enrollment; old PRs receive no exemption. |
| `repo.boundary_history.initial_fetch_seconds` | Optional integer override; default 600, range 30 to 7200 seconds. |
| `repo.boundary_history.incremental_fetch_seconds` | Optional integer override; default 120, range 10 to 1800 seconds. |
| `repo.boundary_history.read_seconds` | Optional integer override; default 120, range 10 to 1800 seconds. |
| `core.alternateRefsCommand` in agent Git | Fixed trusted no-op; no operator Git configuration change. |
| Existing optional features | Semgrep, Trivy, merge-charter enrollment, acceptance declarations and local log scan/export stay opt-in; test-wrapper stage routing stays dormant. |

There is no other configuration change or new dependency. Configuration schema versions 1 and 2, Spec Kit 1.2.2, the v3 exit vocabulary and current-workspace prepare/finish protocol remain. Bash 3.2+, Python 3.9+, Git 2.26+, jq and curl remain required; merge-only worker reuse needs Git 2.38+ and the shared scheduler needs Node 18+. Existing authenticated provider/GitHub CLI requirements remain in the trusted shell. `agents.merge_mode` keeps its existing `auto` default and the unattended Claude advisor remains off unless explicitly enabled. Bureau's Claude provider now forces `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1` for its own background children; no new configuration key is added.

Boundary failures reuse 18 (required remote/PR reads), 20 (fresh preparation), 24 (unavailable boundary or invalid configuration) and 25 (human hold). Protected-path findings take precedence over a provider timeout with 25; cancellation remains 130. Other command denials retain timeout 124 and cancellation 130 precedence. No numeric exit is added. See [exit codes](exit-codes.md).

## Upgrade an existing installation

**From v3.12.3.** Follow the single ordered [Upgrade from v3.12.3](migration.md#upgrade-from-v3123): pause/drain and preserve work, select the source and compare installed drift, move custom agent `gh` calls to trusted shell steps, inspect open PRs, optionally set history deadlines and check history/disk requirements, preview/apply the complete scripts scope with `/bureau-init --resync-scripts` (`$bureau-init --resync-scripts` in Codex), diagnose/reconcile leftovers, then restart all drivers with fresh boundary sessions before dispatch. Frozen validators, private checksums and history stores must use the same version. No interfaces, CI or workflows resync is required; `--update` alone changes configuration only.

After the scripts resync, the optional manual `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1` step from the [v3.12.3 upgrade guide](migration.md#upgrade-from-v3122) is no longer needed, and leaving it set is harmless.

Operators still on v3.12.0, v3.12.1 or v3.12.2 first follow the existing [v3.12.1 upgrade](migration.md#upgrade-from-v3120), [v3.12.2 upgrade](migration.md#upgrade-from-v3121) and [v3.12.3 upgrade](migration.md#upgrade-from-v3122) sections as applicable, then this procedure.

## Compatibility and rollback

Malformed boundary state that previously passed now fails closed. Legacy no-PR snapshot normalization is narrow and is not a reason to reuse old sessions after resync. Existing holds require human reconciliation; installing scripts neither clears holds nor creates publication proof. Required protected history is strict even when optional stage evidence is null. The recovery report is optional, local and read-only; it does not authorize cleanup or restart.

For rollback, pause dispatch, drain/stop drivers and follow the [restore procedure](migration.md#restore-the-pre-upgrade-installation) to restore the complete previous assets, installer records and recorded source commit, preserving subsequent work and shared holds/evidence. Remove an optional `repo.boundary_history` block if returning to a release that does not support it, reconcile ownership and remote refs, diagnose and start fresh sessions before dispatch. Returning to v3.12.3 removes these new GitHub/protected-path guards and cannot undo remote effects.

## Validation

The merged content baseline is main `d84ffe2`. Changes follow first-parent merge order:

| PR | Merge commit | Change |
|---|---|---|
| [#210](https://github.com/KaiaK808/bureau/pull/210) | `a955dc3` | v3.12.1 publication record |
| [#211](https://github.com/KaiaK808/bureau/pull/211) | `6943877` | Read-only recovery report for killed-stage leftovers |
| [#212](https://github.com/KaiaK808/bureau/pull/212) | `8b50be7` | GitHub CLI boundary, trusted PR snapshots, state validation and legacy compatibility |
| [#213](https://github.com/KaiaK808/bureau/pull/213) | `51d2e8c` | Protected-path publication/merge holds, session history and intermediate tree imports |
| [#216](https://github.com/KaiaK808/bureau/pull/216) | `4ef7c90` | Forward merge of v3.12.2 maintenance line |
| [#217](https://github.com/KaiaK808/bureau/pull/217) | `79ff3e2` | v3.12.2 publication record |
| [#218](https://github.com/KaiaK808/bureau/pull/218) | `d35fd36` | Trusted alternate-reference no-op |
| [#220](https://github.com/KaiaK808/bureau/pull/220) | `73c0e50` | Deterministic privacy fixture; test only, no fragment |
| [#222](https://github.com/KaiaK808/bureau/pull/222) | `a3cf96d` | Process-state row tolerance |
| [#223](https://github.com/KaiaK808/bureau/pull/223) | `c709d72` | Forward merge of v3.12.3 maintenance line and publication record |
| [#224](https://github.com/KaiaK808/bureau/pull/224) | `910d852` | CI weight coverage and refreshed macOS weights, ten full-suite shards and focused budget |
| [#225](https://github.com/KaiaK808/bureau/pull/225) | `abc26d6` | Forced nonessential-traffic guard for every background Claude child |
| [#226](https://github.com/KaiaK808/bureau/pull/226) | `d84ffe2` | Repository CI test job limit raised to 120 minutes |

The [fragments](../CHANGELOG.md#3130---2026-12-18) record focused offline checks at their own revisions, including Python 3.9/3.14 boundary regressions, negative controls, isolated local Git recovery fixtures, individual protected-path methods, alternate-reference probes on Git 2.50.1 and mocked process-listing tolerance/failure controls. At the protected-tree fragment's validation revision, the persisted-pin status test incorrectly required the optional `paths` and `history_limits` fields; commit `e84301e` in #213 corrected those expectations before merge. The earlier publication records describe validation of the v3.12 patches. Full suites, hosted cross-platform execution, authenticated network behavior, live providers, unwritable-storage durability, other Git versions and large-repository history cost are outside those focused records.

The maintainer supplied the independent review, gate suite results, CI records and final tree comparisons below. Both gate suites ran on release head `04c8064`.

| Release check | Result / reference |
|---|---|
| Independent release review rounds | Four rounds by an independent Codex reviewer. Round 1 on `0638218` (2026-12-16) returned REQUEST_CHANGES with two P2 findings. The note about the persisted-pin status test was obsolete and the changelog omitted #220. Commit `476746b` fixed both. Round 2 on `476746b` (2026-12-16) returned APPROVE with file-and-line evidence. Round 3 on `265e654` (2026-12-17), after #225 was included, returned APPROVE with no findings and file-and-line evidence. Round 4 on release head `04c8064` (2026-12-17), after #226 was included, returned APPROVE with no findings and file-and-line evidence. An approval without evidence does not count as a check. |
| macOS gate suite and tested ref | The full macOS suite ran through the shared suite slot on release head `04c8064` on 2026-12-17. Each of the two shards reported 107 passed and 0 failed (214 passed in total). There were no reruns. |
| Remote gate suite and tested ref | The remote Linux suite host ran the full suite on exact SHA `04c8064` on 2026-12-17. The two shards reported 106 passed and 1 failed, and 105 passed and 2 failed. All three failures were known timeouts under parallel load. Each passed a direct serial rerun on the same checkout (`test_inline_merge_result` in 603 s, `test_insight_comment_privacy` in 606 s and `test_judged_stage_results` in 681 s). The suite counts as green after those reruns. |
| Release PR CI jobs, runs and results | Pull-request [run 50143880397](https://github.com/KaiaK808/bureau/actions/runs/50143880397) for [#227](https://github.com/KaiaK808/bureau/pull/227) on `04c8064` succeeded on attempt 1. |
| Release-branch and main push CI jobs, runs and results | Release-branch push [run 50143867115](https://github.com/KaiaK808/bureau/actions/runs/50143867115) on `04c8064` succeeded on attempt 1. Main push test [run 50301720769](https://github.com/KaiaK808/bureau/actions/runs/50301720769) on merge commit `90eb18f` succeeded on attempt 1 with all 15 jobs passing, without reruns. The Pages [run 50301720817](https://github.com/KaiaK808/bureau/actions/runs/50301720817) on `90eb18f` succeeded. |
| Tag CI jobs, run and result | Tag push test [run 50301761761](https://github.com/KaiaK808/bureau/actions/runs/50301761761) on `v3.13.0` (peeled `90eb18f`) failed on attempt 1 in one job, `macos-latest (full, shard 1/10)`, where `test_supervisor_waits_for_inherited_lane_without_spending_crash_budget` in `test_dispatcher.sh` failed with an `AssertionError` timeout in the `wait_for` call of `inherited_lane_supervisor`, which waits 120 seconds for the second fixture ticket to start; that shard took 2713 seconds for 50 tests, and the same tree passed every other run listed here. Only the failed job was rerun, once, as attempt 2, which succeeded with all 15 jobs passing. |
| Final candidate/tag tested-tree comparison (`release_verify`) | `scripts/release_verify.py 04c8064` passed against release head `04c8064`, merge commit `90eb18f` and tag `v3.13.0`. The `templates/`, `tests/` and `scripts/` trees are identical to those at tested head `04c8064`. |
| Published-text pre-flight (`release_preflight`) | `scripts/release_preflight.py` with generic rules: 0 hits on `04c8064` and 0 on tag `v3.13.0` (642 text files). The private-terms list was not used for this release. |
| Tag object and merge commit | Annotated tag `v3.13.0` (tag object `5889e6a2942323f3d447c59712a948f5eca341e8`) points at merge commit `90eb18fcc0e341507723a5c16f935e26a7151c8a` of [#227](https://github.com/KaiaK808/bureau/pull/227), merged on 2026-12-18. The merge has parents `d84ffe2` and `04c8064`. Its tree equals the tree of release head `04c8064`. |
| Publication date | The [GitHub Release](https://github.com/KaiaK808/bureau/releases/tag/v3.13.0), "Bureau v3.13.0 — The agent boundary covers GitHub and protected paths", was published on 2026-12-18 and marked latest. |
| Manual live injection sample and adopter qualification | The manual live injection sample was not run. Adopter qualification remains pending. No adopting repository has resynced to v3.13.0. The maintained adopter has the resync steps from v3.12.3 and will resync after its maintainer gives the go-ahead. It will qualify the resync on its next Claude QA stage. A second adopting repository will stay on an earlier release until its next change. |

This publication record follows the tag on main. The manual was regenerated with `python3 -B scripts/render_docs.py`, which defaults to `--ref main` for repository links.

See [release tree verification](releases.md#verify-the-tested-release-trees) and the [published-text pre-flight](releases.md#pre-flight-the-published-text) for the procedures. The manual live injection sample remains a separate release-checklist item.

## Known limitations

- Command mediation, normal-login isolation and publication holds cannot contain arbitrary code with the same user's permissions. Absolute executables, direct API calls, accessible credentials, replaced wrappers and private-state tampering remain outside this boundary. Server-side separation of agent credentials from merge authority and protection against direct base pushes remain the stronger backstop.
- PR/ref snapshots detect some persistent effects after completion and cannot undo a merge or other remote write. Transient changes between snapshots, other refs and other clones may escape detection; a bypass base push indistinguishable from an independent advance still returns 20.
- Protected-path enforcement prevents subsequent Bureau publication/automatic merge, not local writes. Held checkouts need human reconciliation; no protected-path exemption exists. Unimported source templates, `SPEC.md` and CI workflows retain their separate policy boundaries.
- Initial history fetches need complete remote history and private disk space. Abnormal termination, live/reused owner PIDs, locked stores or removal failures can delay cleanup. Large-repository cost and durability on unwritable storage remain unqualified.
- Live Claude behavior with the forced nonessential-traffic guard was not tested.
- The combined gate suites and focused offline checks do not establish live-provider, manual injection or adopter qualification. Existing askpass, redaction/scanner, merge-charter and acceptance-contract limits continue; no merge gate is relaxed.
