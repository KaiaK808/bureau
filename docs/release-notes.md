# Bureau v3.12.2 — Claude stages pass the Git boundary again

**Release preparation · planned 2026-12-14 · source tag `v3.12.2` once published.** v3.12.2 is a patch release on [v3.12.1](release-notes-v3.12.1.md), with compatible fixes only. Tagging and publication remain separate maintainer operations.

v3.12.2 is cut from the v3.12.1 tag on a maintenance line and is merged forward into main afterwards. Content since v3.12.1 is [6328a43](https://github.com/KaiaK808/bureau/commit/6328a434e5a669388c635df4a33ab7001216bf81), then [2050b71](https://github.com/KaiaK808/bureau/commit/2050b7116a26d3564b43eea4557d216c4ccf811b), then [b3f3265](https://github.com/KaiaK808/bureau/commit/b3f32652d16e4ea91aaee8ac33e23f2b1eaf9ae6). The [changelog](../CHANGELOG.md#3122---2026-12-14) collects both release fragments; 2050b71 corrects the fix's fragment and configuration reference wording, and there are no other fragmentless commits in this release.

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

**From v3.12.1, once v3.12.2 is published.** Follow the single ordered [Upgrade from v3.12.1](migration.md#upgrade-from-v3121): pause/drain and preserve work, select the source and compare installed script drift first, preview/apply the complete scripts scope, diagnose, then restart drivers with fresh stage sessions before dispatch. No configuration change or interfaces, CI or workflows resync is needed; `--update` alone changes configuration only. A repository that held a Claude stage under v3.12.0 or v3.12.1 resolves that hold as usual before retrying the stage.

**From v3.12.0.** Include the [v3.12.1 upgrade](migration.md#upgrade-from-v3120) before this procedure. **Rolled back to v3.11.0 because of this defect, or still on v3.11.0 or earlier:** follow the [v3.12.0 upgrade](migration.md#upgrade-from-v3110) and its cumulative prerequisites first, then this patch procedure. The v3.12.1 publication record itself needs only the [source checkout update](migration.md#select-the-source-release).

## Compatibility and rollback

The fix admits only the two exact values Claude Code sets for its own background calls; `GIT_ALLOW_PROTOCOL=/` in those calls blocks their transports. Other transport overrides still fail closed, and agent publication remains denied. Existing merge gates are unchanged. Source updates alone do not update installed scripts or running drivers.

For rollback, pause dispatch, drain/stop drivers and follow the [restore procedure](migration.md#restore-the-pre-upgrade-installation) to select the recorded previous source commit and restore the complete previous assets and installer records. Preserve subsequent work and shared holds/evidence, reconcile ownership and remote refs, diagnose and restart fresh stages before dispatch. No configuration reversal or dependency downgrade is required for this patch. Returning to v3.12.0 or v3.12.1 restores the Claude false-hold defect; rollback cannot undo comments, merges or other remote effects.

## Validation

The content baseline is `b3f3265` on `release/v3.12.2`, cut from the v3.12.1 tag (`eecbfd1`). Changes follow maintenance-line commit order:

| Commit | Change |
|---|---|
| `6328a43` | Claude Code background Git environment passes the agent boundary |
| `2050b71` | Exact description of the two admitted Git values and a runnable Upgrade step |
| `b3f3265` | v3.12.1 publication record carried from main's [publication-record PR](https://github.com/KaiaK808/bureau/pull/210) |

The [fragments](../CHANGELOG.md#3122---2026-12-14) record checks at their individual revisions. The boundary-fix fragment records the regression method failing on the unchanged wrapper, a live one-turn Claude call recording no attempt events through the fixed wrapper against nine through the unchanged one, and the full suite. This one-turn observation does not qualify every Claude stage or the combined release. The publication record's release and CI facts are historical maintainer-supplied results; its own checks were changelog validation, manual rendering for `main` and `git diff --check`, with shell test drivers not run under its documentation-only execution limit.

The release branch's own suites, review, CI, tested-tree comparison, pre-flight, publication and manual live injection sample remain to be recorded by the maintainer. This preparation changes documentation only; templates, tests and scripts must remain identical to `b3f3265`.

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

Record exact refs and results, run [release tree verification](releases.md#verify-the-tested-release-trees) and the [published-text pre-flight](releases.md#pre-flight-the-published-text). The manual is regenerated with `python3 -B scripts/render_docs.py --ref v3.12.2` so repository links bind to the planned release tag; this does not verify remote tag contents or deployment.

## Known limitations

- Individual-fragment checks and historical v3.12.1 validation do not qualify the combined patch; full release validation remains pending.
- The recorded one-turn Claude call does not establish full-stage live provider behavior, a manual live injection sample or adopter qualification for v3.12.2.
- Existing human holds require their usual resolution before retrying a fresh stage; scripts resync does not clear holds.
- The [v3.12.0 boundary limitations](release-notes-v3.12.0.md#known-limitations) continue to apply, including the need for server-side protected-base controls.
