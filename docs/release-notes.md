# Bureau v3.12.1 — Acceptance gaps and merge authority stated correctly

**Release preparation · planned 2026-12-12 · source tag `v3.12.1` once published.** v3.12.1 is a patch release on [v3.12.0](release-notes-v3.12.0.md), with compatible fixes only. Tagging and publication remain separate maintainer operations.

The release includes [#208](https://github.com/KaiaK808/bureau/pull/208), [#203](https://github.com/KaiaK808/bureau/pull/203) and [#205](https://github.com/KaiaK808/bureau/pull/205) in first-parent merge order, through main `5a8c68b`. The [changelog](../CHANGELOG.md#3121---2026-12-12) collects all three fragments; there are no fragmentless merges in this release.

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

**From v3.12.0, once v3.12.1 is published.** Follow the single ordered [Upgrade from v3.12.0](migration.md#upgrade-from-v3120): pause/drain and preserve work, select the source and compare installed script drift, preview/apply the complete scripts scope, diagnose, then restart all drivers with fresh stage sessions before resuming dispatch. Install both `bureau-config.sh` and `code-review-pipeline.sh` together, along with `bureau-acceptance.py`, `bureau-review-context.py`, `bureau-review.py` and the rest of the scripts scope. Do not copy individual changed scripts over a locally hardened installation. No configuration change or interfaces, CI or workflows resync is needed; `--update` alone changes configuration only.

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

The release branch's own validation remains to be recorded by the maintainer. No combined gate suite, release CI, live endpoint, manual live injection sample or adopter qualification is claimed here:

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

Before publication, record exact refs and results, run [release tree verification](releases.md#verify-the-tested-release-trees) and the [published-text pre-flight](releases.md#pre-flight-the-published-text). This release preparation changes documentation only; templates, tests and scripts must remain identical to `5a8c68b`. The manual is regenerated with `python3 -B scripts/render_docs.py --ref v3.12.1` so repository links bind to the planned release tag; this does not verify remote tag contents or deployment.

## Known limitations

- Whether a live reviewer model follows the acceptance-gap exclusion remains unverified. Failed checks and unmet criteria still count; the prompt correction is no guarantee of model compliance.
- Human inspection guidance does not add a new gate to automatic merging. Merge authority, review dispositions and all existing merge checks retain their behavior.
- Already frozen briefs keep their bodies. Source updates alone do not update installed scripts or running drivers.
- Historical v3.12.0 validation and focused fragment checks do not qualify this combined patch. Live merge/provider behavior, manual injection and adopter qualification require separate evidence; the [v3.12.0 compatibility and limitations](release-notes-v3.12.0.md#known-limitations) continue to apply.
