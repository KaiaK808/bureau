# Bureau v3.12.2 — Claude stages pass the Git boundary again

**Published release · 2026-12-14 · source tag `v3.12.2`.** The [GitHub Release](https://github.com/KaiaK808/bureau/releases/tag/v3.12.2), "Bureau v3.12.2 — Claude stages pass the Git boundary again", is published as latest on 2026-12-14, with [`docs/release-notes.md` at the tag](https://github.com/KaiaK808/bureau/blob/v3.12.2/docs/release-notes.md) as its body plus a short footer naming source tag `v3.12.2` and linking the [tag-bound upgrade section](https://github.com/KaiaK808/bureau/blob/v3.12.2/docs/migration.md#upgrade-from-v3121) and [tag-bound field manual](https://github.com/KaiaK808/bureau/tree/v3.12.2/docs/site). Annotated tag `v3.12.2` (tag object `f9496c948578d11b0d8e47179816c96f94566eb7`) points at merge commit `c9750d1d198c9a1a70bab8979e87cd78b7662eb3` of [#215](https://github.com/KaiaK808/bureau/pull/215) into `release/v3.12.x`, merged on 2026-12-14. The merge has parents `0d46abe` and `c80f8c4`; its tree equals release head `c80f8c4`. v3.12.2 is a patch release on [v3.12.1](release-notes-v3.12.1.md), with compatible fixes only.

Release content delivered through [#214](https://github.com/KaiaK808/bureau/pull/214) and [#215](https://github.com/KaiaK808/bureau/pull/215) on the maintenance line since v3.12.1 is [6328a43](https://github.com/KaiaK808/bureau/commit/6328a434e5a669388c635df4a33ab7001216bf81), then [2050b71](https://github.com/KaiaK808/bureau/commit/2050b7116a26d3564b43eea4557d216c4ccf811b), then [b3f3265](https://github.com/KaiaK808/bureau/commit/b3f32652d16e4ea91aaee8ac33e23f2b1eaf9ae6). The [changelog](../CHANGELOG.md#3122---2026-12-14) collects both release fragments; 2050b71 corrects the fix's fragment and configuration reference wording, and there are no other fragmentless commits in this release.

## What changed since v3.12.1

### Fixed

**Claude Code's background Git calls pass the agent boundary (6328a43).** Claude Code runs its own background Git calls with exactly `GIT_SSH_COMMAND=false` and an empty `GIT_PROXY_COMMAND`. Under v3.12.0 and v3.12.1, the agent Git command boundary denied any call carrying those variables, so every Claude-provider stage recorded denied publication attempts the agent never made and ended in a human hold (25). Those two exact values now pass through unchanged: `false` makes any SSH connection fail, an empty proxy command configures none, and Claude Code blocks transports for these calls with `GIT_ALLOW_PROTOCOL=/`. Every other `GIT_SSH*` or `GIT_PROXY_COMMAND` value still fails closed. The exception has no provider condition, so a Git call from any provider stage that carries exactly these values passes as well. The false hold was reported for Claude-provider stages; Codex stages were not examined for it.

The regression method replays the recorded background call shapes and environment and checks negative controls for other values. This fixes the false holds without permitting agent publication or changing the trusted-shell publication boundary. See [boundary behavior and limits](configuration.md#agent-git-publication-boundary).

### Documentation

**Published v3.12.1 record (b3f3265).** The unchanged [archived notes](release-notes-v3.12.1.md) and [historical validation record](releases.md#v3121-validation-record) preserve the published tag/merge and GitHub Release with its source-tag footer, independent release review, both gate suites without reruns, release CI including the hosted-macOS job rerun, tested-tree comparisons and published-text pre-flight with the recreated private-terms list limits. That record refreshed install and upgrade markers and regenerated the manual for `main` after the tag. Main and tag CI passed on the first attempt; no manual live injection sample ran and adopter qualification remained pending. These historical results do not validate v3.12.2; the record itself requires only a source checkout update, with no adopting-repository resync or compatibility change.

## New files

| File | Installation and purpose |
|---|---|
| `docs/release-notes-v3.12.1.md` | Unchanged archive of the previous release notes. |

No new runtime file is introduced. The manual also retains the [v3.12.0 archive](release-notes-v3.12.0.md) and earlier release notes.

## Configuration and exit-code changes

No configuration key, default, protocol value or dependency changes in v3.12.2. Configuration schema versions 1 and 2, the v3 exit vocabulary, Spec Kit 1.2.2 and the current-workspace prepare/finish protocol remain. Human hold 25 keeps its existing meaning. Existing optional features remain opt-in, and `agents.merge_mode` keeps its existing `auto` default.

Bash 3.2+, Python 3.9+, Git 2.26+, jq and curl remain required; merge-only worker reuse still needs Git 2.38+, and the shared scheduler needs Node 18+. Existing authenticated provider/GitHub CLI requirements remain.

## Upgrade an existing installation

**From v3.12.1.** Follow the single ordered [Upgrade from v3.12.1](migration.md#upgrade-from-v3121): pause/drain and preserve work, select the source and compare installed script drift first, preview/apply the complete scripts scope, diagnose, then restart drivers with fresh stage sessions before dispatch. No configuration change or interfaces, CI or workflows resync is needed; `--update` alone changes configuration only. A repository that held a Claude stage under v3.12.0 or v3.12.1 resolves that hold as usual before retrying the stage.

**From v3.12.0.** Include the [v3.12.1 upgrade](migration.md#upgrade-from-v3120) before this procedure. **Rolled back to v3.11.0 because of this defect, or still on v3.11.0 or earlier:** follow the [v3.12.0 upgrade](migration.md#upgrade-from-v3110) and its cumulative prerequisites first, then this patch procedure. The v3.12.1 publication record itself needs only the [source checkout update](migration.md#select-the-source-release).

## Compatibility and rollback

The fix admits only the two exact values Claude Code sets for its own background calls; `GIT_ALLOW_PROTOCOL=/` in those calls blocks their transports. Other transport overrides still fail closed, and agent publication remains denied. Existing merge gates are unchanged. Source updates alone do not update installed scripts or running drivers.

For rollback, pause dispatch, drain/stop drivers and follow the [restore procedure](migration.md#restore-the-pre-upgrade-installation) to select the recorded previous source commit and restore the complete previous assets and installer records. Preserve subsequent work and shared holds/evidence, reconcile ownership and remote refs, diagnose and restart fresh stages before dispatch. No configuration reversal or dependency downgrade is required for this patch. Returning to v3.12.0 or v3.12.1 restores the Claude false-hold defect; rollback cannot undo comments, merges or other remote effects.

## Validation

The content baseline is `b3f3265` on `release/v3.12.x`. Changes follow maintenance-line commit order:

| Commit | Change |
|---|---|
| `6328a43` | Claude Code background Git environment passes the agent boundary |
| `2050b71` | Exact description of the two admitted Git values and a runnable Upgrade step |
| `b3f3265` | v3.12.1 publication record carried from main's [publication-record PR](https://github.com/KaiaK808/bureau/pull/210) |

The [fragments](../CHANGELOG.md#3122---2026-12-14) record checks at their individual revisions. The boundary-fix fragment records the regression method failing on the unchanged wrapper, a live one-turn Claude call recording no attempt events through the fixed wrapper against nine through the unchanged one, and the full suite. This one-turn observation does not qualify every Claude stage or the combined release. The publication record's release and CI facts are historical maintainer-supplied results; its own checks were changelog validation, manual rendering for `main` and `git diff --check`, with shell test drivers not run under its documentation-only execution limit.

The maintainer-supplied fix and release reviews, both gate suites, release CI, final candidate/tag tree comparisons and published-text pre-flight are recorded below. `2050b71` is tree-identical to tested head `6328a43` under `templates/`, `tests/` and `scripts/`, and final release head `c80f8c4` changes documentation only on top; both suites therefore cover the released tree, as the tested-tree comparison below confirms. No manual live injection sample was run for v3.12.2, and no adopting repository has resynced to v3.12.2 yet; the maintained adopter has the resync steps and plans one resync after its current change merges.

| Release check | Result / reference |
|---|---|
| Independent fix review rounds | Two rounds. Round 1 on `6328a43` found one P2 (documentation and the code comment called the two admitted values transport-disabling; `GIT_ALLOW_PROTOCOL=/` is what blocks those transports) and one P3 (the Upgrade line was not runnable), both fixed in `2050b71` (documentation only, tree-identical code). It also reported a pre-existing gap outside this patch, tracked as a separate change for the next minor release. Round 2 on `2050b71` returned APPROVE with no findings and file-and-line evidence. |
| Independent release review rounds | Four rounds. Round 1 on the first release head found one P2 (a categorical claim that Codex stages were unaffected; the exception has no provider condition) and one P3 (missing changelog comparison link), both fixed. Round 2 found one P2 (the same claim remained in the upgrade guide), fixed. Round 3 found one P3 (the notes still named a pre-rebase commit as the baseline), fixed in `c80f8c4`. Round 4 on `c80f8c4`, reviewing only the fix diff, found one P3 on the em dash in the quoted release title, declined by the maintainer under the release-title convention that earlier records follow; every other check passed with file-and-line evidence. |
| macOS gate suite and tested ref | Full suite through the shared Mac slot on `6328a43`, two shards with 106 passed and 0 failed each (212 passed), no reruns, from 2026-12-14 07:47 to 10:56 CET. |
| Remote gate suite and tested ref | Full suite on the remote suite host on exact SHA `6328a43`, two shards with 106 passed and 0 failed each (212 passed), no reruns, from 2026-12-14 09:49 to 13:24 CET. |
| Release PR CI jobs, runs and results | Fix [#214](https://github.com/KaiaK808/bureau/pull/214): [run 49263865491](https://github.com/KaiaK808/bureau/actions/runs/49263865491) succeeded. Release [#215](https://github.com/KaiaK808/bureau/pull/215): pull-request [run 49265447159](https://github.com/KaiaK808/bureau/actions/runs/49265447159) succeeded. All jobs including full macOS, no reruns. |
| Release-branch push CI jobs, runs and results | Release-branch push [run 49265412060](https://github.com/KaiaK808/bureau/actions/runs/49265412060) succeeded, all jobs including full macOS, no reruns. After the merges, release-branch push on `0d46abe`: [run 49320295338](https://github.com/KaiaK808/bureau/actions/runs/49320295338) was cancelled by the next push. Release-branch push on `c9750d1`: [run 49320327922](https://github.com/KaiaK808/bureau/actions/runs/49320327922) succeeded on the first attempt, all jobs including full macOS. |
| Tag CI jobs, run and result | Tag `v3.12.2` (peeled `c9750d1`): [run 49320383698](https://github.com/KaiaK808/bureau/actions/runs/49320383698) succeeded on the first attempt, all jobs including full macOS. |
| Final candidate/tag tested-tree comparison (`release_verify`) | `scripts/release_verify.py 6328a43` passed against `c80f8c4`, merge commit `c9750d1` and tag `v3.12.2`: `templates/`, `tests/` and `scripts/` are tree-identical to tested head `6328a43`. |
| Published-text pre-flight (`release_preflight`) | `scripts/release_preflight.py` with generic rules: 0 hits on `c80f8c4` and on tag `v3.12.2` (631 text files, run after the tag on identical trees). The private-terms list was not recreated for this release. |
| Tag object and merge commit | Annotated tag `v3.12.2`, tag object `f9496c948578d11b0d8e47179816c96f94566eb7`, on merge commit `c9750d1d198c9a1a70bab8979e87cd78b7662eb3` of [#215](https://github.com/KaiaK808/bureau/pull/215) into `release/v3.12.x`, merged 2026-12-14. Parents: `0d46abe` and `c80f8c4`; the merge tree equals release head `c80f8c4`. The boundary fix [#214](https://github.com/KaiaK808/bureau/pull/214), head `2050b71`, merged into `release/v3.12.x` first as `0d46abe`, with parents `eecbfd1` and `2050b71`. |
| Publication date | [GitHub Release](https://github.com/KaiaK808/bureau/releases/tag/v3.12.2), "Bureau v3.12.2 — Claude stages pass the Git boundary again", published 2026-12-14 and marked latest, with [`docs/release-notes.md` at the tag](https://github.com/KaiaK808/bureau/blob/v3.12.2/docs/release-notes.md) as its body plus a short footer naming source tag `v3.12.2` and linking the [tag-bound upgrade section](https://github.com/KaiaK808/bureau/blob/v3.12.2/docs/migration.md#upgrade-from-v3121) and [tag-bound field manual](https://github.com/KaiaK808/bureau/tree/v3.12.2/docs/site). |
| Manual live injection sample and adopter qualification | Manual live injection sample: not run. Adopter qualification: none; no adopting repository has resynced to v3.12.2 yet. The maintained adopter has the resync steps and plans one resync after its current change merges. |

The tag-bound manual uses `--ref v3.12.2`; this publication record lands on main after the tag and regenerates the manual with `python3 -B scripts/render_docs.py --ref main`, so main's manual repository links follow main again.

See [release tree verification](releases.md#verify-the-tested-release-trees) and the [published-text pre-flight](releases.md#pre-flight-the-published-text) for the procedures. The manual live injection sample remains a separate release-checklist item.

## Known limitations

- The recorded combined gate suites and focused checks do not establish full-stage live provider behavior, manual injection or adopter qualification.
- The recorded one-turn Claude call does not establish full-stage live provider behavior, a manual live injection sample or adopter qualification for v3.12.2.
- Existing human holds require their usual resolution before retrying a fresh stage; scripts resync does not clear holds.
- The [v3.12.0 boundary limitations](release-notes-v3.12.0.md#known-limitations) continue to apply, including the need for server-side protected-base controls.
