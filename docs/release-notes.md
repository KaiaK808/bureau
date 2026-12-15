# Bureau v3.12.3 — Claude Code's file-system watcher no longer holds a stage

**Release preparation · planned 2026-12-15 · source tag `v3.12.3` once published.** v3.12.3 is a patch release on [v3.12.2](release-notes-v3.12.2.md), with compatible fixes only. Tagging and publication remain separate maintainer operations.

v3.12.3 is built on the v3.12 maintenance line; the same fix reaches main separately and ships with the next minor release. Content since v3.12.2 is [0320438](https://github.com/KaiaK808/bureau/commit/03204385d1a273aee15fff1e5f8ad2e5fd122725), then [fb5004d](https://github.com/KaiaK808/bureau/commit/fb5004d70c39dd4e16e31036790d42f97f136b2d). The [changelog](../CHANGELOG.md#3123---2026-12-15) collects both release fragments; there are no fragmentless commits in this release. See the [v3.12.2 comparison](https://github.com/KaiaK808/bureau/compare/v3.12.2...v3.12.3) once the tag is published.

## What changed since v3.12.2

### Fixed

**Claude Code's file-system watcher no longer triggers a human hold (0320438).** Claude Code starts `git fsmonitor--daemon` on its own. Under v3.12.2, that call reached the agent Git wrapper, which classified it as unsupported, wrote denial evidence and latched a false human hold (25). The wrapper now refuses every subcommand of `git fsmonitor--daemon` with exit 1 and the stderr line `Bureau refuses the Git file-system watcher daemon.` It runs no daemon and writes no denial evidence for that refusal. Every other unknown operation still fails closed with denial evidence and exit 25. Agent publication remains denied; see [boundary behavior and limits](configuration.md#agent-git-publication-boundary).

The regression method replays Claude Code's hardened call shape for `run`, `start` and `stop`, checks that no daemon runs and that the stage does not hold, and keeps an unknown command on the deny path. Against the unchanged wrapper it fails with exit 25. Full-suite and live-provider qualification remain pending for this patch.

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

**From v3.12.2, once v3.12.3 is published.** Follow the single ordered [Upgrade from v3.12.2](migration.md#upgrade-from-v3122): pause/drain and preserve work, select the source and compare installed script drift first, preview/apply the complete scripts scope with `/bureau-init --resync-scripts` (`$bureau-init --resync-scripts` in Codex), diagnose, then restart drivers with fresh stage sessions before dispatch. No configuration change or interfaces, CI or workflows resync is needed; `--update` alone changes configuration only. A repository that held a Claude stage under v3.12.2 resolves that hold as usual before retrying the stage.

**Optional plugin-sync workaround.** Set `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1` in the environment that starts the Claude stage, and on an already running tmux server with `tmux set-environment -g`, to stop the background plugin sync described under [Known limitations](#known-limitations). This is a separate optional upgrade step; v3.12.3 does not set it by default.

**From v3.12.1 or earlier.** Follow the [v3.12.2 upgrade](migration.md#upgrade-from-v3121) and its cumulative prerequisites first, then this patch procedure. The v3.12.2 publication record itself needs only the [source checkout update](migration.md#select-the-source-release).

## Compatibility and rollback

The watcher daemon is refused with exit 1 and no denial evidence; other unknown operations still fail closed with exit 25. Existing transport restrictions, publication boundaries and merge gates remain. Source updates alone do not update installed scripts or running drivers.

For rollback, pause dispatch, drain/stop drivers and follow the [restore procedure](migration.md#restore-the-pre-upgrade-installation) to select the recorded previous source commit and restore the complete previous assets and installer records. Preserve subsequent work and shared holds/evidence, reconcile ownership and remote refs, diagnose and restart fresh stages before dispatch. No configuration reversal or dependency downgrade is required for this patch. Returning to v3.12.2 restores the watcher false-hold defect; rollback cannot undo comments, merges or other remote effects.

## Validation

The content baseline is `fb5004d` on `release/v3.12.3`, built on `release/v3.12.x` at `c9750d1`, the v3.12.2 release merge. Changes follow maintenance-line commit order:

| Commit | Change |
|---|---|
| `0320438` | Refuse the file-system watcher daemon without running it or latching a hold |
| `fb5004d` | v3.12.2 publication record carried from main's [publication-record PR](https://github.com/KaiaK808/bureau/pull/217) |

The [fragments](../CHANGELOG.md#3123---2026-12-15) record checks at their individual revisions. The watcher-fix fragment records the focused daemon-refusal, background-Git-environment and transport-override/helper regression methods, an unchanged-source negative control, the internal-reference shell check, changelog validation, manual rendering for `main` and `git diff --check`. It explicitly leaves the full suite, unsupported-fsmonitor platforms and live provider sessions unverified. The publication record's release and CI facts are historical maintainer-supplied results; its own checks were changelog validation, manual rendering for `main` and `git diff --check`, with shell test drivers not run under its documentation-only execution limit.

The release branch's own suites, review, CI, tested-tree comparison, pre-flight, publication and manual live injection sample remain to be recorded by the maintainer. This preparation changes documentation only; templates, tests and scripts must remain identical to `fb5004d`.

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

Record exact refs and results, run [release tree verification](releases.md#verify-the-tested-release-trees) and the [published-text pre-flight](releases.md#pre-flight-the-published-text). The manual is regenerated with `python3 -B scripts/render_docs.py --ref v3.12.3` so repository links bind to the planned release tag; this does not verify remote tag contents or deployment.

## Known limitations

- In headless runs, Claude Code's background plugin sync also calls Git (`ls-remote`, `clone`, `fetch` in its own plugin directory) about two minutes after start. Those calls still reach the wrapper and can hold the stage. Setting `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1` in the environment that starts the Claude stage stops that sync. Bureau's own Claude provider is planned to set it in the next minor release; no date is promised.
- Individual-fragment checks and historical v3.12.2 validation do not qualify the combined patch; full release validation remains pending.
- Unsupported-fsmonitor platforms and live provider sessions remain unverified for this fix.
- Existing human holds require their usual resolution before retrying a fresh stage; scripts resync does not clear holds.
- The [v3.12.0 boundary limitations](release-notes-v3.12.0.md#known-limitations) continue to apply, including the need for server-side protected-base controls.
