# Bureau v3.12.3 — Claude Code's file-system watcher no longer holds a stage

**Published release · 2026-12-15 · source tag `v3.12.3`.** The [GitHub Release](https://github.com/KaiaK808/bureau/releases/tag/v3.12.3), "Bureau v3.12.3 — Claude Code's file-system watcher no longer holds a stage", is published as latest on 2026-12-15, with [`docs/release-notes.md` at the tag](https://github.com/KaiaK808/bureau/blob/v3.12.3/docs/release-notes.md) as its body. Annotated tag `v3.12.3` (tag object `9a7ac66f37be243a430b76a429ee1c9862460306`) points at merge commit `b7740a922c1ccf8fe9cb85d4583a3dd691ef91ac` of [#221](https://github.com/KaiaK808/bureau/pull/221) into `release/v3.12.x`, merged on 2026-12-15. The merge has parents `7d89868` and `6596d1b`; its tree equals release head `6596d1b`. v3.12.3 is a patch release on [v3.12.2](release-notes-v3.12.2.md), with compatible fixes only.

Release content delivered through [#219](https://github.com/KaiaK808/bureau/pull/219) and [#221](https://github.com/KaiaK808/bureau/pull/221) on the maintenance line since v3.12.2 is [0320438](https://github.com/KaiaK808/bureau/commit/03204385d1a273aee15fff1e5f8ad2e5fd122725), then [fb5004d](https://github.com/KaiaK808/bureau/commit/fb5004d70c39dd4e16e31036790d42f97f136b2d), release documentation [744c725](https://github.com/KaiaK808/bureau/commit/744c725) and the running-tmux-server plugin-sync upgrade guidance in [6596d1b](https://github.com/KaiaK808/bureau/commit/6596d1b). The [changelog](../CHANGELOG.md#3123---2026-12-15) collects both release fragments. See the [v3.12.2 comparison](https://github.com/KaiaK808/bureau/compare/v3.12.2...v3.12.3).

## What changed since v3.12.2

### Fixed

**Claude Code's file-system watcher no longer triggers a human hold (0320438).** Claude Code starts `git fsmonitor--daemon` on its own. Under v3.12.2, that call reached the agent Git wrapper, which classified it as unsupported, wrote denial evidence and latched a false human hold (25). The wrapper now refuses every subcommand of `git fsmonitor--daemon` with exit 1 and the stderr line `Bureau refuses the Git file-system watcher daemon.` It runs no daemon and writes no denial evidence for that refusal. Every other unknown operation still fails closed with denial evidence and exit 25. Agent publication remains denied; see [boundary behavior and limits](configuration.md#agent-git-publication-boundary).

The regression method replays Claude Code's hardened call shape for `run`, `start` and `stop`, checks that no daemon runs and that the stage does not hold, and keeps an unknown command on the deny path. Against the unchanged wrapper it fails with exit 25. The combined gate suites are recorded below; live-provider qualification remains unverified for this patch.

### Documentation

**Published v3.12.2 record (fb5004d).** The unchanged [archived notes](release-notes-v3.12.2.md) and [historical validation record](releases.md#v3122-validation-record) preserve the published tag and maintenance-line merge, GitHub Release and source-tag footer, independent fix and release reviews including the declined release-title finding, both full gate suites without reruns, release CI including the release-branch push on the merge commit, tested-tree comparisons and generic published-text pre-flight with the private-terms list not recreated. That record refreshed install and upgrade markers and regenerated the manual for `main` after the tag. Tag CI passed on the first attempt; no manual live injection sample ran and adopter qualification remained pending, with no v3.12.2 resync yet and the maintained adopter planning one resync after its current change merges. These historical results do not validate v3.12.3; the record itself requires only a source checkout update, with no adopting-repository resync or compatibility change.

## New files

| File | Installation and purpose |
|---|---|
| `docs/release-notes-v3.12.2.md` | Unchanged archive of the previous release notes. |

No new runtime file is introduced. The manual also retains the [v3.12.1 archive](release-notes-v3.12.1.md), the [v3.12.0 archive](release-notes-v3.12.0.md) and earlier release notes.

## Configuration and exit-code changes

No configuration key, default, protocol value or dependency changes in v3.12.3. Configuration schema versions 1 and 2, the v3 exit vocabulary, Spec Kit 1.2.2 and the current-workspace prepare/finish protocol remain. Human hold 25 keeps its existing meaning. Existing optional features remain opt-in, and `agents.merge_mode` keeps its existing `auto` default.

Bash 3.2+, Python 3.9+, Git 2.26+, jq and curl remain required; merge-only worker reuse still needs Git 2.38+, and the shared scheduler needs Node 18+. Existing authenticated provider/GitHub CLI requirements remain.

## Upgrade an existing installation

**From v3.12.2.** Follow the single ordered [Upgrade from v3.12.2](migration.md#upgrade-from-v3122): pause/drain and preserve work, select the source and compare installed script drift first, preview/apply the complete scripts scope with `/bureau-init --resync-scripts` (`$bureau-init --resync-scripts` in Codex), diagnose, then restart drivers with fresh stage sessions before dispatch. No configuration change or interfaces, CI or workflows resync is needed; `--update` alone changes configuration only. A repository that held a Claude stage under v3.12.2 resolves that hold as usual before retrying the stage.

**Optional plugin-sync workaround.** Set `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1` in the environment that starts the Claude stage, and on an already running tmux server with `tmux set-environment -g`, to stop the background plugin sync described under [Known limitations](#known-limitations). This is a separate optional upgrade step; v3.12.3 does not set it by default.

**From v3.12.1 or earlier.** Follow the [v3.12.2 upgrade](migration.md#upgrade-from-v3121) and its cumulative prerequisites first, then this patch procedure. The v3.12.2 publication record itself needs only the [source checkout update](migration.md#select-the-source-release).

## Compatibility and rollback

The watcher daemon is refused with exit 1 and no denial evidence; other unknown operations still fail closed with exit 25. Existing transport restrictions, publication boundaries and merge gates remain. Source updates alone do not update installed scripts or running drivers.

For rollback, pause dispatch, drain/stop drivers and follow the [restore procedure](migration.md#restore-the-pre-upgrade-installation) to select the recorded previous source commit and restore the complete previous assets and installer records. Preserve subsequent work and shared holds/evidence, reconcile ownership and remote refs, diagnose and restart fresh stages before dispatch. No configuration reversal or dependency downgrade is required for this patch. Returning to v3.12.2 restores the watcher false-hold defect; rollback cannot undo comments, merges or other remote effects.

## Validation

The release head is `6596d1b` on `release/v3.12.x`. Changes follow maintenance-line commit order:

| Commit | Change |
|---|---|
| `0320438` | Refuse the file-system watcher daemon without running it or latching a hold |
| `fb5004d` | v3.12.2 publication record carried from main's [publication-record PR](https://github.com/KaiaK808/bureau/pull/217) |
| `744c725` | v3.12.3 release documentation |
| `6596d1b` | Add the plugin-sync switch on a running tmux server to the upgrade guide and notes |

The [fragments](../CHANGELOG.md#3123---2026-12-15) record checks at their individual revisions. The watcher-fix fragment records the focused daemon-refusal, background-Git-environment and transport-override/helper regression methods, an unchanged-source negative control, the internal-reference shell check, changelog validation, manual rendering for `main` and `git diff --check`. It explicitly leaves the full suite, unsupported-fsmonitor platforms and live provider sessions unverified. The publication record's release and CI facts are historical maintainer-supplied results; its own checks were changelog validation, manual rendering for `main` and `git diff --check`, with shell test drivers not run under its documentation-only execution limit.

The maintainer-supplied fix and release reviews, both gate suites, release CI, final candidate/tag tree comparisons and published-text pre-flight are recorded below. `744c725` is tree-identical to tested head `0320438` under `templates/`, `tests/` and `scripts/`, and final release head `6596d1b` changes documentation only on top; both suites therefore cover the released tree, as the tested-tree comparison below confirms. No manual live injection sample was run for v3.12.3, and no adopting repository has resynced to v3.12.3 yet; the maintained adopter has the resync steps and plans one resync after its current change merges.

| Release check | Result / reference |
|---|---|
| Independent fix review rounds | One round on `0320438`: no P1 or P2 findings and one P3 (the rendered manual still linked the v3.12.2 tag), resolved by the release step, which rendered the manual with `--ref v3.12.3`. Narrowness, state handling, tests and the cherry-pick were confirmed with file-and-line evidence. |
| Independent release review rounds | Two rounds. Round 1 on `744c725` found one P2 (the plugin-sync switch was not set for a tmux server that is already running), fixed in `6596d1b`. Round 2 on `6596d1b` returned APPROVE with no findings and file-and-line evidence. |
| macOS gate suite and tested ref | Full suite through the shared Mac slot on `0320438`, two shards with 106 passed and 0 failed each (212 passed), no reruns, from 2026-12-15 04:13 to 07:04 CET. |
| Remote gate suite and tested ref | Full suite on the remote suite host on exact SHA `744c725`, two shards with 106 passed and 0 failed each (212 passed), no reruns, from 2026-12-15 08:55 to 12:26 CET. |
| Release PR CI jobs, runs and results | Fix [#219](https://github.com/KaiaK808/bureau/pull/219): [run 49485036971](https://github.com/KaiaK808/bureau/actions/runs/49485036971) succeeded on attempt 2. The first attempt had one failed job, hosted macOS focused shard 2, on a timing assertion in `test_silence_watchdog_fix1.sh`; that test passed a direct serial rerun on `0320438` (14 tests), and the one rerun of the failed job passed. Release [#221](https://github.com/KaiaK808/bureau/pull/221): pull-request [run 49529255577](https://github.com/KaiaK808/bureau/actions/runs/49529255577) succeeded, all jobs including full macOS, no reruns. |
| Release-branch push CI jobs, runs and results | Release-branch push [run 49529243949](https://github.com/KaiaK808/bureau/actions/runs/49529243949) succeeded, all jobs including full macOS, no reruns. After the merges, release-branch push on `7d89868`: [run 49557821461](https://github.com/KaiaK808/bureau/actions/runs/49557821461) was cancelled by the next push. Release-branch push on `b7740a9`: [run 49557939118](https://github.com/KaiaK808/bureau/actions/runs/49557939118) succeeded. |
| Tag CI jobs, run and result | Tag `v3.12.3` (peeled `b7740a9`): [run 49558005247](https://github.com/KaiaK808/bureau/actions/runs/49558005247) succeeded on the first attempt, all jobs including full macOS. |
| Final candidate/tag tested-tree comparison (`release_verify`) | `scripts/release_verify.py` passed for `0320438` and for `744c725` against `6596d1b`, merge commit `b7740a9` and tag `v3.12.3`: `templates/`, `tests/` and `scripts/` are tree-identical. |
| Published-text pre-flight (`release_preflight`) | `scripts/release_preflight.py` with generic rules: 0 hits on `6596d1b` and 0 on tag `v3.12.3` (633 text files). The private-terms list was not used for this release. |
| Tag object and merge commit | Annotated tag `v3.12.3`, tag object `9a7ac66f37be243a430b76a429ee1c9862460306`, on merge commit `b7740a922c1ccf8fe9cb85d4583a3dd691ef91ac` of [#221](https://github.com/KaiaK808/bureau/pull/221) into `release/v3.12.x`, merged 2026-12-15. Parents: `7d89868` and `6596d1b`; the merge tree equals release head `6596d1b`. The watcher fix [#219](https://github.com/KaiaK808/bureau/pull/219), head `0320438`, merged into `release/v3.12.x` first as `7d89868`, with parents `c9750d1` and `0320438`. |
| Publication date | [GitHub Release](https://github.com/KaiaK808/bureau/releases/tag/v3.12.3), "Bureau v3.12.3 — Claude Code's file-system watcher no longer holds a stage", published 2026-12-15 and marked latest, with [`docs/release-notes.md` at the tag](https://github.com/KaiaK808/bureau/blob/v3.12.3/docs/release-notes.md) as its body. |
| Manual live injection sample and adopter qualification | Manual live injection sample: not run. Adopter qualification: none; no adopting repository has resynced to v3.12.3 yet. The maintained adopter has the resync steps and plans one resync after its current change merges. |

The tag-bound manual uses `--ref v3.12.3`; this publication record lands on main after the tag and regenerates the manual with `python3 -B scripts/render_docs.py --ref main`, so main's manual repository links follow main again.

See [release tree verification](releases.md#verify-the-tested-release-trees) and the [published-text pre-flight](releases.md#pre-flight-the-published-text) for the procedures. The manual live injection sample remains a separate release-checklist item.

## Known limitations

- In headless runs, Claude Code's background plugin sync also calls Git (`ls-remote`, `clone`, `fetch` in its own plugin directory) about two minutes after start. Those calls still reach the wrapper and can hold the stage. Setting `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1` in the environment that starts the Claude stage stops that sync. Bureau's own Claude provider is planned to set it in the next minor release; no date is promised.
- The recorded combined gate suites and focused checks do not establish full-stage live provider behavior, manual injection or adopter qualification.
- Unsupported-fsmonitor platforms and live provider sessions remain unverified for this fix.
- Existing human holds require their usual resolution before retrying a fresh stage; scripts resync does not clear holds.
- The [v3.12.0 boundary limitations](release-notes-v3.12.0.md#known-limitations) continue to apply, including the need for server-side protected-base controls.
