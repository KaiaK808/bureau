# Bureau v3.12.0 — Agents publish only through the boundary

**Published release · 2026-12-11 · source tag `v3.12.0`.** The [GitHub Release](https://github.com/KaiaK808/bureau/releases/tag/v3.12.0), "Bureau v3.12.0 — Agents publish only through the boundary", is published as latest on 2026-12-11, with [`docs/release-notes.md` at the tag](https://github.com/KaiaK808/bureau/blob/v3.12.0/docs/release-notes.md) as its body. Annotated tag `v3.12.0` (tag object `4b6b91fe3920c61a08739e9ce7847ebd02111050`) points at merge commit `b273fc18ab095075bff1da2294cc1a0f08e7461f` of [#207](https://github.com/KaiaK808/bureau/pull/207), merged on 2026-12-11. The merge has parents `47ae0f6` and `ffab0dc`; its tree equals release head `ffab0dc`. v3.12.0 is a minor release on [v3.11.0](release-notes-v3.11.0.md).

The release includes [#195](https://github.com/KaiaK808/bureau/pull/195), [#196](https://github.com/KaiaK808/bureau/pull/196), [#197](https://github.com/KaiaK808/bureau/pull/197), [#198](https://github.com/KaiaK808/bureau/pull/198), [#199](https://github.com/KaiaK808/bureau/pull/199), [#191](https://github.com/KaiaK808/bureau/pull/191), [#200](https://github.com/KaiaK808/bureau/pull/200), [#201](https://github.com/KaiaK808/bureau/pull/201), [#206](https://github.com/KaiaK808/bureau/pull/206), [#202](https://github.com/KaiaK808/bureau/pull/202) and [#204](https://github.com/KaiaK808/bureau/pull/204) in first-parent merge order, through main `47ae0f6`. The [changelog](../CHANGELOG.md#3120---2026-12-11) collects all nine release fragments. The three test-only merges without fragments, #198, #206 and #204, are covered below.

## What changed since v3.11.0

### Security

**Agent Git publication boundary (#195).** Every unattended Claude and Codex creative pass receives a mandatory child-only Git wrapper that denies pushes, including ticket-branch pushes, and remote-write helpers. Nested plain Git remains wrapped through a private helper path. Agent hooks and command-executing transport overrides are disabled, and agent `git replace` is denied while trusted boundary checks ignore replacement refs; read and pack-transfer helpers remain available under restricted protocols. Agents can still edit and, where permitted, commit locally. Custom stages must hand publication to the trusted shell and run required commit-hook validation as shell checks or CI.

Bureau's shell publisher pins the destination, exact commit SHA, explicit ticket ref and transport configuration outside the agent environment without mutating existing remote URLs or Git configuration. It serializes private credentials without values in argv and suppresses xtrace during setup. Before and after agent work, Bureau reads observed ticket and protected-base refs from that destination with its own credentials; local tracking refs and object presence provide no exemption. Stage-added history is end HEAD minus start HEAD and the protected base tips read from the pinned remote. Trusted ancestry and confirmation use fresh private bare repositories with independent complete history, replacement refs/grafts and commit-graph reads disabled, inherited Git selectors cleared and no checkout alternates or shallow metadata. Relative credential helpers retain their pinned repository working directory. Unchanged passes skip history fetching; optional stage evidence may be null without changing the boundary decision.

Denied publication, unexplained ticket changes and protected-base deletion or non-forward rewrite hold for a human with 25. An independently advanced base returns 20 for fresh preparation; this also covers a bypass publication indistinguishable from that advance, so server-side protection denying direct base pushes by the automation identity remains the backstop. Setup failures return 24, remote-read failures return 18 and block that session until a fresh stage; known denials survive later read failures, while timeout 124 and cancellation 130 keep precedence. Holds preserve local work and require reconciliation. This is a command/publication guard with detection of some bypasses, not same-user containment or a way to undo remote effects. See [boundary behavior and limits](configuration.md#agent-git-publication-boundary).

**Pinned askpass transport (#201).** Trusted-shell `GIT_ASKPASS`, `SSH_ASKPASS` and valid `SSH_ASKPASS_REQUIRE` values, plus a direct system/global `core.askPass`, are captured before launch and restored only from that pin. Git's normal discovery includes XDG global configuration and uses the last system/global value; absent global files or `HOME` do not prevent preparation. Repository askpass and system/global `include` or `includeIf` selections are ignored, with a diagnostic for includes. Direct settings remain available. Helper paths resolve once to absolute executables and are refused with 24 inside worktrees, Git administrative directories or temporary roots, including symlink/case aliases. Pins are by resolved path without a content hash or owner check. Older or malformed `askpass_env` records latch 24 and require a fresh stage. Repository `credential.helper` and `core.sshCommand` retain their existing behavior. Scoped discovery requires Git 2.26+; authenticated network publication remains unverified.

### Changed

**Advisor off in unattended Claude stages (#200).** Bureau forces `CLAUDE_CODE_DISABLE_ADVISOR_TOOL=1` unless the trusted per-stage boolean `agents.<stage>.advisor_enabled` is `true`. Opt-in removes that variable, including an inherited value, and permits Claude's configured advisor without selecting a model. Missing or false keeps it off; invalid values, including null, fail with 22. Review/verifier phases share their stage's setting. Interactive Claude and Codex stages are unchanged. No configuration edit is needed to keep the new default.

### Added

**Cause evidence for each red CI check (#202).** Acceptance briefs show a failing total and CI-caused, code-caused or unknown evidence per failing check, with cancelled and expired queued checks kept separate. CI-caused needs `startup_failure` or an expired no-runner queue measured from the Actions job's own readable `created_at` and `agents.merge_ci_queued_grace_seconds`. Check-run timestamps, output and annotations cannot establish a platform cause. Code-caused needs an assigned runner and a complete prefix numbered from 1 through the first failed step, with known completed statuses and preceding success/skipped conclusions. Step names, missing/truncated steps, pagination gaps, ambiguous binding and exhausted collection budgets leave the cause unknown. Collection shares the existing 90-second deadline. This is evidence only: routing, holds, verdicts and the stricter merge gate are unchanged, and existing frozen brief bodies stay frozen.

### Fixed

**Admission snapshots avoid tracking-ref locks (#199).** Branch and base snapshot fetches use an empty `--refmap=` to write only private refs. Another lane's push can no longer make admission fail with 18 merely by holding a remote-tracking ref lock. Missing branches and other fetch failures retain their stop codes and messages; no configuration changes.

**Kill-switch test stage limit (#198).** The per-call test timeout rises from 45 to 120 seconds to leave headroom on hosted macOS. It remains a hung-stage guard; assertions and runtime stage limits are unchanged. This test-only merge has no fragment or adopter resync.

**Publication-boundary fixtures (#195, #206, #204).** Private runtime fixtures, push observers, environment comparisons, resolver outcomes, base holds and provider signalling probes reflect the boundary without changing runtime behavior. The askpass include fixture derives its path from Git's absolute Git directory, and the review base fixture advances the remote only after all three specialists start, making those probes deterministic. The documented-limit test reads its fragment before a release and the released changelog after consumption, so removing fragments does not break release CI. These test/documentation corrections need no separate runtime resync; use the complete boundary upgrade.

### Documentation

**Field manual on GitHub Pages (#191).** `docs/site` keeps site navigation relative and rewrites repository links to GitHub blob/tree URLs at a selectable URL-safe single-component ref, default `main`. Exact indexed paths and kinds are checked, including staged additions and implied directories; intent-to-add entries are excluded. Query-only links stay on their page, embeds require `raw=true`, and fragment/directory-index checks cover the manual. Deployment accepts and explicitly checks out only main. Repository maintainers must enable Pages with GitHub Actions and restrict the `github-pages` environment to main; adopters have no Pages action. Rendering checks the local index, not the contents of a remote release ref.

**Adopter tests extracting single helpers (#197).** The [v3.11.0 upgrade note](migration.md#adopting-repository-tests-that-copy-single-helpers) explains copying `bureau_redact`, `_bureau_redact_snapshot` and `_bureau_redact_python` alongside individual callers, setting `_BUREAU_SCRIPTS_DIR` to the complete installed scripts directory and keeping `python3` on `PATH`. Tests sourcing the whole library need no change. This is guidance only, with no script or configuration change.

**Published v3.11.0 record (#196).** The unchanged [archived notes](release-notes-v3.11.0.md) and [historical validation record](releases.md#v3110-validation-record) preserve the tag/merge, GitHub Release, both review rounds, first-pass gate suites, CI including the earlier content-baseline rerun, tested-tree comparisons and published-text pre-flight with its late pre-merge timing. These historical results do not validate v3.12.0 and require no adopter resync themselves.

## New files

| File | Installation and purpose |
|---|---|
| `templates/scripts/bureau-boundary.py` | Complete scripts scope; boundary state, agent Git wrapper and pinned shell publication transport. |
| `.github/workflows/pages.yml` | Source repository only; main-only field-manual deployment. |
| `docs/release-notes-v3.11.0.md` | Unchanged archive of the previous release notes. |

## Configuration and exit-code changes

| Behavior | Default and operator action |
|---|---|
| Agent Git publication | Mandatory for both providers; no opt-out. Publish from the trusted shell and move required agent commit-hook checks into shell gates or CI. |
| `agents.<stage>.advisor_enabled` | New trusted Claude-only boolean, default `false`; explicitly set `true` per stage to permit its configured advisor. Invalid values fail with 22. Codex ignores it. |
| Askpass transport | Pin trusted environment or direct system/global helpers outside worktrees/Git directories/temp roots; includes and repository askpass cannot select a helper. Old pins require fresh stage sessions. |
| CI cause evidence | On after scripts resync; existing queue-grace configuration is reused and frozen briefs are unchanged. No new key. |
| Existing optional features | Semgrep, Trivy and merge-charter enrollment remain opt-in; log scan/export stay optional, acceptance declarations remain optional and test-wrapper stage routing stays dormant. |

There is no other configuration change or remote-URL migration. Configuration schema versions 1 and 2, Spec Kit 1.2.2, the v3 exit vocabulary and current-workspace prepare/finish protocol remain. Git 2.26+ is required for scoped askpass discovery; the other dependencies remain Bash 3.2+, Python 3.9+, jq, Node 18+ for the shared scheduler and authenticated `gh` for GitHub stages. No new package, provider or external scanner is required.

## Upgrade an existing installation

**From v3.11.0.** Follow the ordered [Upgrade from v3.11.0](migration.md#upgrade-from-v3110): pause/drain and preserve work, select the source, compare installed script drift, adapt custom publication/hook checks and askpass selection, preview/apply the complete scripts scope, diagnose, then restart all drivers with fresh stage sessions before resuming dispatch. Do not mix old pins or running drivers with the new helpers. No interfaces, CI or workflows resync is required for adopters; `--update` alone changes configuration only.

**From earlier versions.** Apply the cumulative steps through [v3.11.0](migration.md#upgrade-from-v3100), including the extracted-helper test note, then this upgrade. Pages is a separate source-repository maintainer recipe, not an adopter deployment requirement.

## Compatibility and rollback

Agent pre-commit/post-commit hooks are skipped independently of `repo.remote_git_runs_hooks`; trusted shell commits and remote publication retain their existing hook policies. Boundary failures preserve work and can require a fresh stage even after the underlying transport recovers. Askpass helpers selected by repository configuration, includes or temporary paths must be relocated/reselected before restart. The CI cause split does not soften merge gates.

For rollback, pause dispatch, stop drivers and follow the [restore procedure](migration.md#restore-the-pre-upgrade-installation) to restore the complete previous asset/installer set and recorded source commit, preserving subsequent work and shared holds/evidence. Reconcile remote refs before restarting fresh stages; never remove a lease or reset a user-owned checkout to clear a hold. Restoring v3.11.0 removes these publication guards and restores inherited unattended advisor behavior; it cannot reverse a remote write or retract published text. Remove any newly added advisor opt-in if returning to the earlier configuration.

## Validation

The merged content baseline is main `47ae0f6`. Changes follow first-parent merge order:

| PR | Merge commit | Change |
|---|---|---|
| [#195](https://github.com/KaiaK808/bureau/pull/195) | `41beb5d` | Agent Git publication boundary and aligned fixtures |
| [#196](https://github.com/KaiaK808/bureau/pull/196) | `3c52ff7` | v3.11.0 publication record |
| [#197](https://github.com/KaiaK808/bureau/pull/197) | `5c38996` | Adopter extracted-helper test guidance |
| [#198](https://github.com/KaiaK808/bureau/pull/198) | `01dc2d9` | Kill-switch test timeout; no fragment |
| [#199](https://github.com/KaiaK808/bureau/pull/199) | `b67996a` | Private admission snapshots |
| [#191](https://github.com/KaiaK808/bureau/pull/191) | `8debba8` | Pages field manual and exact link checks |
| [#200](https://github.com/KaiaK808/bureau/pull/200) | `5de67ee` | Unattended Claude advisor default off |
| [#201](https://github.com/KaiaK808/bureau/pull/201) | `94964eb` | Pinned askpass transport |
| [#206](https://github.com/KaiaK808/bureau/pull/206) | `b63b2da` | Deterministic askpass include and review base fixtures; test only |
| [#202](https://github.com/KaiaK808/bureau/pull/202) | `808a8f2` | Per-check CI cause evidence |
| [#204](https://github.com/KaiaK808/bureau/pull/204) | `47ae0f6` | Boundary test reads released changelog; test only, no fragment |

The [fragments](../CHANGELOG.md#3120---2026-12-11) record focused offline boundary/provenance, askpass, fake-provider, CI attribution and documentation checks at their individual revisions. The admission fragment records a Git 2.50.1 lock probe, regression and full suite; it does not qualify other Git versions or the combined release. The v3.11.0 publication facts are historical maintainer-supplied records. Authenticated network publication, live Claude advisor behavior, live Actions attribution, Git 2.26 execution, Pages/environment settings and live adopters remain outside those focused records.

The maintainer-supplied release review, both gate suites, release CI, final candidate/tag tree comparisons and published-text pre-flight are recorded below. The release PR changed documentation only. No manual live injection sample was run for v3.12.0, and no adopting repository has resynced to v3.12.0; the maintained adopter plans one resync to the next patch release.

| Release check | Result / reference |
|---|---|
| Independent release review rounds | Three rounds on the release PR. Round 1 on `cbfbc8c` returned REQUEST_CHANGES with four P2 findings (stale changelog comparison links; the changelog omitted the three fragmentless test-only merges #198, #206 and #204; release notes overstated replacement-ref protection; the GitHub Pages hostname was misspelt in README and the site) and one P3 (fragmentless-merge count). Fixed in `0bc7261`. Round 2 on `0bc7261` confirmed all five fixes and raised one P2 (the inherited missing v3.8.0 comparison link), fixed in `a3bddee`. Round 3 on `a3bddee` returned APPROVE with no findings, a whole-PR verdict on `47ae0f6..a3bddee` and file-and-line evidence. |
| macOS gate suite and tested ref | Full suite through the shared Mac slot on exactly `cbfbc8c`, two shards with 106 passed and 0 failed each (212 passed), no reruns, from 2026-12-10 22:36 to 2026-12-11 01:42 CET. |
| Remote gate suite and tested ref | Full suite on the remote suite host on exactly `cbfbc8c`, two shards with 106 passed and 0 failed each (212 passed), no reruns, finished 2026-12-11 about 01:45 CET. |
| Release PR CI jobs, runs and results | [#207](https://github.com/KaiaK808/bureau/pull/207): pull-request [run 48686640651](https://github.com/KaiaK808/bureau/actions/runs/48686640651) on `a3bddee` succeeded; pull-request [run 48733064307](https://github.com/KaiaK808/bureau/actions/runs/48733064307) on merged head `ffab0dc` succeeded. |
| Release-branch and main push CI jobs, runs and results | Release-branch push on `a3bddee`: [run 48686634008](https://github.com/KaiaK808/bureau/actions/runs/48686634008) succeeded. Release-branch push on `ffab0dc`: [run 48733056864](https://github.com/KaiaK808/bureau/actions/runs/48733056864) succeeded on attempt 2 after one rerun of macOS full shard 4/7; its first attempt failed `test_shared_runtime.sh` with "process-state inspection unavailable: unparsable process-state row", a known hosted-macOS process-listing flake. The same job passed on `a3bddee`, whose tree differs only in `docs/site`. Main push on merge commit `b273fc1`: [run 48765073476](https://github.com/KaiaK808/bureau/actions/runs/48765073476) succeeded on attempt 2. Attempt 1 failed on two hosted-macOS jobs: full shard 7/7, where the review-convergence negative-control re-run of one unmutated test timed out after 60 seconds after its 29 tests had passed; and full shard 4/7, cancelled at the 90-minute job limit after its last test passed. Both jobs passed when rerun once; the tag run on the same commit passed on its first attempt. |
| Tag CI jobs, run and result | Tag `v3.12.0` (peeled `b273fc1`): [run 48765143859](https://github.com/KaiaK808/bureau/actions/runs/48765143859) succeeded on the first attempt, all jobs including full macOS. |
| Final candidate/tag tested-tree comparison (`release_verify`) | `scripts/release_verify.py cbfbc8c a3bddee`, `scripts/release_verify.py cbfbc8c ffab0dc`, `scripts/release_verify.py cbfbc8c b273fc1` and `scripts/release_verify.py cbfbc8c v3.12.0` passed: `templates/`, `tests/` and `scripts/` are tree-identical to tested head `cbfbc8c`. |
| Published-text pre-flight (`release_preflight`) | `scripts/release_preflight.py` with generic rules: 0 hits on `ffab0dc`, on `b273fc1` and on tag `v3.12.0`. A run with a recreated private-terms list on `a3bddee` found 43 hits, all in text already published with v3.11.0 (its archived notes and validation record) or in license and decision-record author lines; none is new in v3.12.0. The private-terms list used for v3.11.0 was not available. |
| Tag object and merge commit | Annotated tag `v3.12.0`, tag object `4b6b91fe3920c61a08739e9ce7847ebd02111050`, on merge commit `b273fc18ab095075bff1da2294cc1a0f08e7461f` of [#207](https://github.com/KaiaK808/bureau/pull/207), merged 2026-12-11. Parents: `47ae0f6` and `ffab0dc`; the merge tree equals release head `ffab0dc`. |
| Publication date | [GitHub Release](https://github.com/KaiaK808/bureau/releases/tag/v3.12.0), "Bureau v3.12.0 — Agents publish only through the boundary", published 2026-12-11 and marked latest, with [`docs/release-notes.md` at the tag](https://github.com/KaiaK808/bureau/blob/v3.12.0/docs/release-notes.md) as its body. |
| Manual live injection sample and adopter qualification | Manual live injection sample: not run. Adopter qualification: none; no adopting repository has resynced to v3.12.0. The maintained adopter plans one resync to the next patch release. |

After approval, `ffab0dc` regenerated the tag-bound manual with `python3 -B scripts/render_docs.py --ref v3.12.0` as required by the release procedure (documentation only; not separately reviewed). This publication record lands on main after the tag and regenerates the manual with `python3 -B scripts/render_docs.py --ref main`, so main's manual repository links follow main again.

See [release tree verification](releases.md#verify-the-tested-release-trees) and the [published-text pre-flight](releases.md#pre-flight-the-published-text) for the procedures. The manual live injection sample remains a separate release-checklist item.

## Known limitations

- The boundary cannot contain arbitrary code with the same user's permissions. Absolute Git/direct helpers, replaced executables, direct SSH, other clones, `gh`, unobserved refs, transient push-and-restore, protected paths, write scope and same-user evidence edits remain outside it. Snapshots detect persistent changes to observed refs only; already completed remote writes cannot be undone.
- A bypass base push indistinguishable from an independent forward advance returns 20. Denying direct protected-base pushes by the automation identity at the server is the backstop. Optional stage history may be null; unchanged passes skip its fetch.
- Askpass pins protect resolved paths, without content hashes or owner checks. Same-user replacement outside refused roots remains possible. Authenticated network publication and Git 2.26 execution remain unverified by the offline askpass checks.
- CI cause evidence is conservative and may remain unknown. Check output and step names establish no platform cause; incomplete steps or missing job creation times cannot qualify attribution. No merge gate is relaxed.
- The recorded combined gate suites and focused offline checks do not establish live-provider, Pages, manual injection or adopter qualification. Existing redaction/scanner, merge-charter, acceptance-contract and dormant-wrapper limits continue; the design foundation remains a specification.
