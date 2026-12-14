# Bureau v3.12.1 — Acceptance gaps and merge authority stated correctly

**Published release · 2026-12-12 · source tag `v3.12.1`.** The [GitHub Release](https://github.com/KaiaK808/bureau/releases/tag/v3.12.1), "Bureau v3.12.1 — Acceptance gaps and merge authority stated correctly", is published as latest on 2026-12-12, with [`docs/release-notes.md` at the tag](https://github.com/KaiaK808/bureau/blob/v3.12.1/docs/release-notes.md) as its body plus a short footer naming source tag `v3.12.1` and linking the [tag-bound upgrade section](https://github.com/KaiaK808/bureau/blob/v3.12.1/docs/migration.md#upgrade-from-v3120) and [tag-bound field manual](https://github.com/KaiaK808/bureau/tree/v3.12.1/docs/site). Annotated tag `v3.12.1` (tag object `4390646eb8f2b9c7eea41f1f4e76e06d62cca254`) points at merge commit `eecbfd149f812a78216863884fbdd7e1c28d4ce3` of [#209](https://github.com/KaiaK808/bureau/pull/209), merged on 2026-12-12. The merge has parents `5a8c68b` and `a8aa508`; its tree equals release head `a8aa508`. v3.12.1 is a patch release on [v3.12.0](release-notes-v3.12.0.md), with compatible fixes only.

The release includes [#208](https://github.com/KaiaK808/bureau/pull/208), [#203](https://github.com/KaiaK808/bureau/pull/203) and [#205](https://github.com/KaiaK808/bureau/pull/205) in first-parent merge order, through main `5a8c68b`. The [changelog](../CHANGELOG.md#3121---2026-12-12) collects all three release fragments; there are no fragmentless merges in this release.

## What changed since v3.12.0

### Fixed

**Acceptance gaps and the actual convergence reason (#203).** Specialist and merger prompts exclude tasks that only ask to run Bureau's own post-review checks from `acceptance_gaps` and `missing_acceptance`. These include the selected build/test command, PR identity/head/base freshness and configured merge gates. Previously such tasks could force repeated REQUEST_CHANGES and eventually BLOCK even when every reviewer approved, because implementation could not close work owned by the pipeline. Failed checks and criteria the diff does not meet still count as acceptance gaps; verdict rules and human holds are unchanged.

When convergence changes the provider verdict, its explanation now names the deciding rule with security issue or acceptance gap counts, retaining findings wording when findings decide. The specialist sentence uses generic blocking security scan gates rather than naming optional scanners whose evidence arrives later. Prompt goldens and the ADR fixture reflect the wording without changing frozen legacy prompts. Install `bureau-config.sh` and `code-review-pipeline.sh` together through the complete scripts scope.

**Merge authority in acceptance briefs and reviewer guidance (#205).** The advisory risk tier changes no routing, holds, verdicts or merge decision; the brief now names `agents.merge_mode` as the authority for who merges. Agent configuration findings ask for human inspection before the merge regardless of merge mode, retaining the existing `human_merge` disposition and requiring no implementation fix. This corrects output and prompt text without changing merge logic or protocol values.

### Documentation

**Merge default and automatic-merge checks (#205).** The README now states that `agents.merge_mode: "auto"` is the existing default. Bureau merges an approved PR after its checks, including exact-commit review binding, CI and base freshness rechecked just before merge when their gates are enabled, and a stop for `needs-human`. Explicit `"manual"` mode plus a Merge state parks approved work for a person. The configuration reference, stage protocol and dated decision-record clarification describe that existing authority consistently.

**Linear key location and resolution order (#205).** Setup writes the key to `~/.config/bureau/<repository directory name>.env` and records `repo.env_file`; older installations can retain `.env` next to `.bureau.json`. A non-empty process `BUREAU_ENV_FILE` wins, then `repo.env_file`, then the adjacent `.env`. A relative process override resolves from the JSON file's directory; `repo.env_file` must be absolute or start with `~/`. The troubleshooting append recipe uses the resolved file, enforces directory mode 0700 and file mode 0600, preserves existing records and inserts a separating newline only when needed. This is guidance for existing behavior, with no secrets migration required. See [the runnable key recipe](troubleshooting.md#linear_api_key-not-set).

**Retired landscape page (#205).** The outdated landscape page and its manual navigation are removed. This retires documentation only and adds no adopter action.

**Published v3.12.0 record (#208).** The unchanged [archived notes](release-notes-v3.12.0.md) and [historical validation record](releases.md#v3120-validation-record) preserve the published tag/merge and GitHub Release, three release review rounds, both full gate suites without reruns, release CI including hosted-macOS job reruns, tested-tree comparisons and published-text pre-flight with the recreated private-terms list limits. That record regenerated the manual for `main` after the tag. These historical results do not validate v3.12.1; the record itself requires only a source checkout update.

## New files

| File | Installation and purpose |
|---|---|
| `docs/release-notes-v3.12.0.md` | Unchanged archive of the previous release notes. |

No new runtime file is introduced. The manual also retains the [v3.11.0 archive](release-notes-v3.11.0.md) and earlier release notes.

## Configuration and exit-code changes

No configuration key, default, protocol value or dependency changes in v3.12.1. Configuration schema versions 1 and 2, the v3 exit vocabulary, Spec Kit 1.2.2 and the current-workspace prepare/finish protocol remain. `agents.merge_mode` keeps its existing `auto` default; choosing `manual` remains an explicit operator decision. The corrected prompts and output apply after scripts resync; already frozen acceptance briefs retain their bodies.

Bash 3.2+, Python 3.9+, Git 2.26+, jq and curl remain required; merge-only worker reuse still needs Git 2.38+, and the shared scheduler needs Node 18+. Existing authenticated provider/GitHub CLI requirements remain. Semgrep, Trivy and merge-charter enrollment remain opt-in, log scan/export and acceptance declarations remain optional, test-wrapper stage routing stays dormant, and unattended Claude's advisor remains off unless its existing trusted per-stage setting enables it.

## Upgrade an existing installation

**From v3.12.0.** Follow the single ordered [Upgrade from v3.12.0](migration.md#upgrade-from-v3120): pause/drain and preserve work, select the source and compare installed script drift, preview/apply the complete scripts scope, diagnose, then restart all drivers with fresh stage sessions before resuming dispatch. Install both `bureau-config.sh` and `code-review-pipeline.sh` together, along with `bureau-acceptance.py`, `bureau-review-context.py`, `bureau-review.py` and the rest of the scripts scope. Do not copy individual changed scripts over a locally hardened installation. No configuration change or interfaces, CI or workflows resync is needed; `--update` alone changes configuration only.

**From v3.11.0 or earlier.** Follow the [v3.12.0 upgrade](migration.md#upgrade-from-v3110) and its cumulative prerequisites first, including publication boundaries, askpass and the advisor default, then this patch procedure. The v3.12.0 publication record itself needs only the [source checkout update](migration.md#select-the-source-release).

## Compatibility and rollback

The fixes change review instructions, convergence explanations and merge-authority wording; they do not relax build or merge gates, change verdict rules, alter human holds or choose a merge mode. A live reviewer may still misclassify a pipeline-only task, and existing frozen acceptance briefs are not rewritten.

For rollback, pause dispatch, drain/stop drivers and follow the [restore procedure](migration.md#restore-the-pre-upgrade-installation) to select the recorded previous source commit and restore the complete previous asset/installer set. Preserve subsequent work and shared holds/evidence, reconcile ownership and remote refs, diagnose and restart fresh stages before resuming dispatch. No configuration reversal or dependency downgrade is required for this patch. Rollback restores the earlier prompt/output wording and cannot undo comments, merges or other remote effects.

## Validation

The merged content baseline is main `5a8c68b`. Changes follow first-parent merge order:

| PR | Merge commit | Change |
|---|---|---|
| [#208](https://github.com/KaiaK808/bureau/pull/208) | `afd9d18` | v3.12.0 publication record |
| [#203](https://github.com/KaiaK808/bureau/pull/203) | `c6640d4` | Pipeline-only acceptance exclusions and actual convergence reason |
| [#205](https://github.com/KaiaK808/bureau/pull/205) | `5a8c68b` | Merge-authority wording, secrets guidance and landscape retirement |

The [fragments](../CHANGELOG.md#3121---2026-12-12) record checks at their individual revisions. The acceptance-gap fragment records regression methods for gap/security/findings wording, precedence and exact prompt sentences, failing against unchanged scripts, plus the full suite. Its merge record also records three fixture failures on an earlier revision and the subsequent generic scan-gate sentence and fixture corrections. The merge-authority fragment records focused acceptance/reviewer methods, prompt-golden checks and documentation/static checks; it explicitly leaves the full suite and live merge behavior unverified locally. The publication record's release and CI facts are historical maintainer-supplied results. None of these records establishes combined v3.12.1 qualification or live reviewer compliance.

The maintainer-supplied release review, both gate suites, release CI, final candidate/tag tree comparisons and published-text pre-flight are recorded below. The release PR changed documentation only. No manual live injection sample was run for v3.12.1, and no adopting repository has resynced to v3.12.1 yet; the maintained adopter has the resync steps and plans one resync after its current run.

| Release check | Result / reference |
|---|---|
| Independent release review rounds | One round on the release PR. Round 1 on `a8aa508` returned APPROVE with no findings, a whole-PR verdict on `5a8c68b..a8aa508` and file-and-line evidence. |
| macOS gate suite and tested ref | Full suite through the shared Mac slot on exactly `a8aa508`, two shards with 106 passed and 0 failed each (212 passed), no reruns, from 2026-12-12 14:07 to 16:51 CET. |
| Remote gate suite and tested ref | Full suite on the remote suite host on exactly `a8aa508`, two shards with 106 passed and 0 failed each (212 passed), no reruns, from 2026-12-12 12:02 to 15:26 CET. |
| Release PR CI jobs, runs and results | [#209](https://github.com/KaiaK808/bureau/pull/209): pull-request [run 48966286914](https://github.com/KaiaK808/bureau/actions/runs/48966286914) on merged head `a8aa508` succeeded. |
| Release-branch and main push CI jobs, runs and results | Release-branch push on `a8aa508`: [run 48966282335](https://github.com/KaiaK808/bureau/actions/runs/48966282335) succeeded on attempt 2 after one rerun of macOS full shard 4/7; its first attempt failed `test_shared_runtime.sh` with "process-state inspection unavailable: unparsable process-state row", the known hosted-macOS process-listing flake also recorded for v3.12.0. Main push on merge commit `eecbfd1`: [run 48994081521](https://github.com/KaiaK808/bureau/actions/runs/48994081521) succeeded on the first attempt, all jobs including full macOS. |
| Tag CI jobs, run and result | Tag `v3.12.1` (peeled `eecbfd1`): [run 48994116579](https://github.com/KaiaK808/bureau/actions/runs/48994116579) succeeded on the first attempt, all jobs including full macOS. |
| Final candidate/tag tested-tree comparison (`release_verify`) | `scripts/release_verify.py a8aa508` passed against `a8aa508`, merge commit `eecbfd1` and tag `v3.12.1`: `templates/`, `tests/` and `scripts/` are tree-identical to tested head `a8aa508`. |
| Published-text pre-flight (`release_preflight`) | `scripts/release_preflight.py` with generic rules: 0 hits on `a8aa508` and on tag `v3.12.1`. A run with the same recreated private-terms list as for v3.12.0 found 43 hits on `a8aa508` and on the tag, the same hit set as v3.12.0 once line numbers are ignored: all in text already published (archived notes and validation records) or in license and decision-record author lines, so none is new in v3.12.1. |
| Tag object and merge commit | Annotated tag `v3.12.1`, tag object `4390646eb8f2b9c7eea41f1f4e76e06d62cca254`, on merge commit `eecbfd149f812a78216863884fbdd7e1c28d4ce3` of [#209](https://github.com/KaiaK808/bureau/pull/209), merged 2026-12-12. Parents: `5a8c68b` and `a8aa508`; the merge tree equals release head `a8aa508`. |
| Publication date | [GitHub Release](https://github.com/KaiaK808/bureau/releases/tag/v3.12.1), "Bureau v3.12.1 — Acceptance gaps and merge authority stated correctly", published 2026-12-12 and marked latest, with [`docs/release-notes.md` at the tag](https://github.com/KaiaK808/bureau/blob/v3.12.1/docs/release-notes.md) as its body plus a short footer naming source tag `v3.12.1` and linking the [tag-bound upgrade section](https://github.com/KaiaK808/bureau/blob/v3.12.1/docs/migration.md#upgrade-from-v3120) and [tag-bound field manual](https://github.com/KaiaK808/bureau/tree/v3.12.1/docs/site). |
| Manual live injection sample and adopter qualification | Manual live injection sample: not run. Adopter qualification: none; no adopting repository has resynced to v3.12.1 yet. The maintained adopter has the resync steps and plans one resync after its current run. |

The tag-bound manual uses `--ref v3.12.1`; this publication record lands on main after the tag and regenerates the manual with `python3 -B scripts/render_docs.py --ref main`, so main's manual repository links follow main again.

See [release tree verification](releases.md#verify-the-tested-release-trees) and the [published-text pre-flight](releases.md#pre-flight-the-published-text) for the procedures. The manual live injection sample remains a separate release-checklist item.

## Known limitations

- Whether a live reviewer model follows the acceptance-gap exclusion remains unverified. Failed checks and unmet criteria still count; the prompt correction is no guarantee of model compliance.
- Human inspection guidance does not add a new gate to automatic merging. Merge authority, review dispositions and all existing merge checks retain their behavior.
- Already frozen briefs keep their bodies. Source updates alone do not update installed scripts or running drivers.
- The recorded combined gate suites and focused checks do not establish live merge/provider behavior, manual injection or adopter qualification; the [v3.12.0 compatibility and limitations](release-notes-v3.12.0.md#known-limitations) continue to apply.
