# bureau-init test harness

Shell-based smoke tests for the pipeline scripts under `templates/scripts/`.

## Prompt goldens

Run `BUREAU_UPDATE_GOLDENS=1 python3 -B tests/update_goldens.py` locally from the repository root after changing template wording. Optional arguments select exact repository-relative paths. Offline captures inherit only `PATH`, `HOME`, `LANG` and `BUREAU_TEST_WAIT_SCALE` from the caller. The capture harness uses the scale for the ADR review. Each generator has a fixed 240-second capture limit to stop hangs. The guard and updater give each capture a private `TMPDIR` outside the checkout. If a capture changes a frozen field, the updater names the field and stops before writing any file. Review that change by hand. Paths below are relative to `tests/fixtures/`.

| Fixture | Regenerated text | Frozen comparisons |
|---|---|---|
| `impeccable/disabled-prompts.json` | Each stage's `prompt` strings | Stage and phase identities |
| `semgrep-disabled-review.json` | Strings under `prompts` | Comment, verdict, reuse identity (`review_policy`) and role names |
| `trivy-disabled-qa.json` | `normal.prompt` and `no-harness.prompt` | Both `calls` logs, including comments and routing |
| `absent-lessons.json` | Implementation and QA prompts | None |
| `qa-changed-tests/disabled-brief.md` | Acceptance brief | None |
| `review-adr-normalization.txt` | Three guidance lines from the captured merger prompt | None |
| `review-legacy/`, `review-merge/`, `semgrep-disabled-merge.json`, `qa-changed-tests/disabled-requests.json` | None | Entire files |

Run `bash tests/test_goldens.sh ChangeTests` for the read-only guard. It runs the updater's six offline captures against the comparison base and again against the head or local working tree. Both runs use the head's test harness, fixtures and scrubbed environment. Each added or removed golden line needs a matching addition or removal in the same captured field. The guard counts duplicate lines separately and decodes JSON fields, including the embedded review stage document. The guard also reports an unchanged field when its capture changes between revisions and the head capture differs from the golden. Edits to the harness alone cannot explain a golden change.

The guard prints one line and skips captures only when neither the Git range nor the working tree changes a file under `templates/` or one of the six regenerable goldens above. One local macOS measurement took 0.11 seconds on that path and 42.66 seconds with both sets of captures. The complete `bash tests/test_goldens.sh` also tests refusal cases and runs the updater and consumer tests in temporary repositories.

Local checks include working tree edits. Feature branches use the merge base with `origin/main`. Main and release checkouts use `HEAD^`, also the reported fallback when no merge base is available. In CI, pull requests use the merge base with `origin/$GITHUB_BASE_REF`. Pushes compare the event's before and after commits. A new branch uses the merge base with the repository's default branch. Keep enough Git history for the selected range.

## Offline scanner coverage

`bash tests/test_semgrep.sh` checks the shared scanner boundary, synthetic-wheel manifest generation, explicit environment/argv, injected network isolation, bytecode tampering, occurrence-aware newness, base-only policy, durable receipts and projection bounds. Each probe and scan uses its own shadow venv: tests check its exact config, executable directory and linked site-packages, unverified helpers beside the executable and through PATH, duplicate operator system-package settings, manifest verification before the probe, and invalidation of receipts from the old execution boundary. It builds its own pip-free fake venv and manifest under `tempfile`; no downloads or provider credentials are needed.

`bash tests/test_semgrep_pipeline.sh` uses the real review and merge stages with fake providers and GitHub. It checks disabled review behavior, all three late-role receipts, the ordered blocking floor, reuse invalidation and final-head remeasurement/refusal. Merge races cover head/base changes during a scan, a retarget or CI change during the last base fetch, stale blocking/failed results retrying without needs-human, gate marks bound to the scanned head, and the single base-name read followed by a head-pinned merge after the final gates. Disabled and advisory merge call logs must match the frozen disabled baseline. Tests inject the isolation probe only in temporary installed scripts. Production has no test override in repository settings or the CLI. The review capture normalizes fixture paths and Git/run IDs.

Both entrypoints are discovered by `tests/run.sh` and run in every full shard on macOS and Ubuntu; they are not in the focused macOS pull-request manifest, which keeps its runner-minute budget. Their sharding estimates use the runner's fallback until hosted timing records are available. The optional real Semgrep test requires `BUREAU_SEMGREP_VENV` and a GitHub-hosted Ubuntu runner; otherwise unittest reports a skip. It scans every shipped rule fixture through the production invocation and requires exactly the annotated `ruleid` lines to match and no `ok` line, then runs one scan through real network isolation. On macOS Python inserts `__CF_USER_TEXT_ENCODING` after exec even under `-I -S`: tests separately assert the exact environment passed to every process and the fake tool's environment, allowing only that OS-generated, non-inherited addition.

## Running

```bash
bash tests/run.sh
```

Direct calls run once. Hosted CI never retries. With Pandoc on `PATH`, `bash tests/test_docs.sh` renders a temporary manual and leaves the release snapshot untouched. Without Pandoc, local runs of the docs check and full suite print a `SKIP` for checks that require rendering.

On a local feature branch with neither `origin/main` nor `main`, the docs check prints a separate `SKIP` for committed history. It still checks the worktree and index for changes under `docs/site`. If a main ref exists, the check needs enough history to find the merge base. CI permits neither skip. The check treats `GITHUB_ACTIONS=true` or any non-empty `CI` value except `false` and `0` as CI.

Use the local full-suite entrypoint below for a full local validation; on shared
machines follow the maintainer's scheduled-suite limits.

## Local full suite and serial reruns

```bash
python3 tests/run_suite.py --out "$SUITE_OUTPUT" --tag sample --project sample --shards 2
```

Set `SUITE_OUTPUT` to an output directory outside the worktree and use a fresh tag for that directory. The orchestrator refuses even empty `CI`, `GITHUB_ACTIONS`, `BUREAU_TEST_SHARD` or `BUREAU_TEST_MANIFEST` variables. Both the runner and the inheritance helper use the repository containing the scripts. Unset Git overrides before running either command, including `GIT_DIR`, `GIT_WORK_TREE`, `GIT_INDEX_FILE`, `GIT_OBJECT_DIRECTORY`, `GIT_ALTERNATE_OBJECT_DIRECTORIES`, `GIT_COMMON_DIR`, `GIT_NAMESPACE`, `GIT_IMPLICIT_WORK_TREE` and `GIT_SHALLOW_FILE`. An empty value still counts as set.

Start with a clean checkout. The runner rejects an incomplete checkout (sparse checkout or missing tracked test files). A partial clone with all current files present is allowed. The runner records the commit and its root tree before launching tests. It checks HEAD and checkout integrity at the start, after shards, around each rerun and before publishing a green receipt. An invalid receipt includes a `reason`.

At each checkpoint the runner compares the exact spelling of each tracked path component, file types, owner execute bits, raw file contents and symlink targets directly with the commit tree in the main checkout and every initialized submodule, up to 32 levels deep. If `.gitattributes`, `info/attributes`, a configured filter or line ending conversion changes the checked-out bytes at any level, the run is invalid (exit 2) and its receipt cannot be inherited.

The checkpoints detect changes that tests make to the checkout between checkpoints, but they do not defend against code that swaps files or renames entries while the runner is reading them. Only inherit receipts between commits on a trusted branch.

The check does not cover ignored files that tests read, so test outcomes must not depend on ignored inputs.

The runner rejects deeper nesting, populated submodule directories without usable Git metadata, `core.worktree` redirects to a different directory and index entries marked assume-unchanged or skip-worktree. It runs Git status with untracked files and submodule changes visible even when local configuration hides them. Symlinks to the same checkout and linked worktrees are allowed, but a directory inside the checkout cannot be replaced by a symlink.

An uninitialized submodule may have an empty directory or no directory. The suite can still pass, but its receipt cannot be inherited. The runner allows only the exact Git status rows for a missing gitlink and its modified ancestors. If a later checkpoint finds a previously initialized submodule absent or empty, the run is invalid. Initialize all submodules before running the suite for verification or inheritance.

The runner compares `run.sh --list` with the top-level `tests/test_*.sh` paths in the recorded commit, then freezes a disjoint, exhaustive partition. It runs manifests with the shard selector unset and waits for every shard to end. Only then can it rerun failed files, once each and serially. A direct `run.sh` invocation never retries.

Only `FAIL` and cleanly terminated `TIMEOUT` files with complete, consistent records and successful process-group cleanup qualify. A crashed or interrupted shard, missing, malformed or duplicate records, a vanished selected file, failed cleanup or a nonzero exit without a failed file prevents reruns and green. The entire failed set must fit both limits of five files and 3600 seconds of expected runtime from the current OS's weights or fallbacks. Deadlines retain the original rule and any explicit `BUREAU_TEST_FILE_TIMEOUT`. The first unsuccessful rerun stops the run and the result lists the remaining files as not attempted.

Output includes `suite-TAG-s1.log`, `suite-TAG-s2.log` (with the default two shards), `suite-TAG-rerun-<file>.log` and the atomic receipt `suite-TAG-result.json`. Schema version 1 records the tested commit (`sha`) and its root Git tree (`tree`) as 40-digit hexadecimal IDs, plus `tag`, `project`, `state` and the evidence below.

- `submodules.uninitialized` lists the sorted, repository-relative gitlink paths found empty or absent at any checkpoint, even if later restored. A complete checkout records `"submodules": {"complete": true, "uninitialized": []}`, including when there are no gitlinks. An incomplete check sets `complete` to `false`.
- `shards` lists each shard's files, log and exit code. `attempts` maps each selected file to its parallel result and any serial result. Each attempt records the file, phase, outcome, log, deadline, elapsed seconds and cleanup status.
- `first_pass_failures` lists the initial failures. `rerun_logs` and `recovered` map files to serial logs and recovery reasons. `not_attempted` lists skipped reruns. A recovered green receipt also carries `proposal_ids`, which can be empty.

Inheritance trusts the receipt as the runner wrote it, and the checks detect only malformed or inconsistent receipts. Never use a receipt edited by hand or copied from an untrusted checkout.

The green states are `passed` and `passed_after_serial_rerun` (exit 0). Other outcomes are `failed` (1), `invalid` or usage/I/O error (2), and `cancelled` (130). SIGINT, SIGTERM and SIGHUP stop new work, signal active runners for their own cleanup, and wait up to 50 seconds before killing a stuck runner, with a further three-second reap deadline per forced kill.

Finalization blocks those signals and checks pending cancellation again after fsync, immediately before replacing the result. Once a green receipt replaces the result, a pending signal cannot change the receipt or its exit code. Failed publication removes any old result and attempts a non-green receipt. If that also fails, stderr reports the error and the exit is 2 (130 when cancelled). A missing result never means green.

After [verifying the original receipt](../docs/migration.md#optional-offline-tools-and-local-suite-wrappers), run the helper in the repository containing both commits. Replace `HEAD` with the candidate ref if needed.

```bash
python3 scripts/suite_inherit.py "$SUITE_OUTPUT/suite-sample-result.json" HEAD
```

The runner and helper use `is_green` in `tests/run_suite.py`. Every tracked test must appear exactly once in the shard selection with matching attempts, cleanup evidence, logs and shard exit codes. A `passed` receipt requires every parallel attempt to pass. For `passed_after_serial_rerun`, each initial failure must have exactly one successful serial attempt with the same deadline, and the failure, rerun and recovery lists must agree. Neither state allows outstanding reruns.

The helper also requires `submodules.complete` to be `true` and `submodules.uninitialized` to be empty. It requires `sha` to name a commit object and checks `tree` against both that commit and the resolved candidate. Any commit with exactly the tested tree can inherit a qualifying receipt, including an empty commit on top of it. Success exits 0 and prints exactly one line, `suite inherited from <sha>, tree <tree>, candidate <resolved-candidate-sha>`. Use the printed candidate ID for subsequent steps because a branch can move.

Refusals exit 1 with a `refused:` reason. These include ambiguous refs, inconsistent evidence, older version 1 receipts missing `tree` or `submodules`, and any tree difference, even a single byte under `docs/`. If a branch and tag share a name, pass the full ref or the commit ID.

A recovered file has reason `failed_in_parallel_passed_serially`: an **observed
file-level flake**, not a proven cause. Detached processes that left their test's
process group and persistent fixtures are not tracked. External wrappers must
keep exclusive suite/worktree admission throughout execution and publication;
these snapshot checks cannot detect transient edits or unrelated concurrent suites.

`--state-dir DIR` overrides `$XDG_STATE_HOME/bureau/suites/KEY`, defaulting to
`~/.local/state/bureau/suites/KEY` when XDG_STATE_HOME is unset. State also stays
outside the worktree. `flakes.jsonl` is append-only, locked with `fcntl.flock`,
flushed and fsynced. Entries identify the file (`test_name` equals the filename,
`identity_scope: file`), SHA, UTC timestamp and run tag. Replaying the same
SHA/tag/file does not append twice. Distinct SHAs count once using their earliest
observation in the episode; repeats cannot refresh the seven-day window. The
third SHA within the inclusive rolling seven days creates one
`proposals/<id>.json`; an open proposal suppresses another for that file.

```bash
python3 tests/run_suite.py --state-dir "$SUITE_STATE" --project sample --resolve-proposal ID
```

Resolution starts a new counting episode using only later observations. Under
the lock, a non-empty ledger without a trailing newline or a malformed proposal
is rejected before append or resolution, without automatic repair. Proposals
require a matching lowercase hex ID, file, open/resolved status, non-empty SHA
and run-tag lists, creation time and a resolution time only when resolved.

Ledger or proposal validation/persistence errors prevent recovered green. The code calls no Linear, GitHub or network service. A maintainer wrapper reads the proposal outbox and must validate the schema, tag, project, expected commit and tree, complete attempts and state before accepting local green. Wrapper adoption is separate from this checkout and cannot override red hosted checks.

`BUREAU_TEST_RESULTS=path` optionally makes `run_test_files.py` append one JSON
line per selection: `file`, `outcome` (`PASS`, `FAIL`, `TIMEOUT`, `MISSING`),
`cleanup_ok`, `elapsed_seconds` and `deadline`. It must use a separate file for
each runner. Without it, leaf output, exits and missing-file skipping stay unchanged.
`test_run_suite.sh` uses only tiny private temporary Git repositories and real
copies of the selection/runner scripts, with no provider or real state access.

## Leaf runner details

Required tooling: `bash`, `git`, `jq`, `timeout` (GNU coreutils). On macOS, install with `brew install coreutils` (provides `timeout`; `bash` and `jq` are usually present).

The runner also requires Python 3.9+. Each file has its own process group and a
deadline of `max(600, 3 * estimated_seconds)` using the current OS's shard weight
and the same fallback estimates as sharding. `BUREAU_TEST_FILE_TIMEOUT` overrides
all file deadlines with a positive integer in seconds. Expiry prints `TIMEOUT`,
sends TERM then KILL after one second, counts a failure and continues. Background
group members are stopped even after a successful test.

The runner exports `BUREAU_TEST_WAIT_SCALE` for each file as its deadline divided by its estimated runtime, clamped to 1 through 3. It scales the labelled dispatcher lane start, QA worker, convergence negative control and ADR review waits. It also scales the 90-second ADR negative control limit and the 180-second limit for golden commands that can reach the ADR review. Product scripts never read the variable. `test_wait_scale_boundary.sh` rejects any mention under `templates/` or `scripts/`. The harness strips the variable in `tests/process_helpers.py` (`product_environment()`), `tests/lib/harness.sh` (`run_pipeline`) and `tests/lib/pr5-interrupt.sh` (`_pr5_env` and `pr5_shepherd_start`). Other launches can inherit it. Direct runs keep the original limits when the variable is unset and reject values outside the finite range 1 through 3.

Test files start with default SIGINT, SIGQUIT and SIGHUP dispositions, so starting
the suite in the background or under `nohup` no longer changes results. The
runner's own Ctrl-C handling without `BUREAU_TEST_RESULTS` is unchanged: it exits
130 and stops the active test group when SIGINT is handled, and still ignores
SIGINT if it inherited that setting. The optional results path handles INT, TERM
and HUP explicitly, defers interruption while registering a new child and during
process-group cleanup, and ignores repeated signals while the first
interruption's cleanup finishes.

Both `tests/run.sh` and direct `tests/run_test_files.py` runs set
`PYTHONDONTWRITEBYTECODE=1` for every test, keeping template imports free of
bytecode caches. The internal-reference guard scans Git-tracked and non-ignored
new files; ignored caches are excluded, while tracked files remain covered even
when an ignore rule matches them.

`BUREAU_TEST_MANIFEST=tests/macos-manifest.txt` selects the 56 focused macOS tests;
unset or empty selects every entrypoint. Manifest paths resolve from the invoking
directory. File names may have trailing `#` reason comments; blank/comment lines
are ignored, unknown names and empty manifests fail. Selection precedes weighted
sharding; `--list` shows the resulting files without running them. See
[contributor CI coverage](../CONTRIBUTING.md#ci-coverage) for focused/full events
and the rule for adding platform tests. Current weights estimate 106.83 macOS
runner-minutes, including four minutes of setup across two jobs.

Set `BUREAU_TEST_TIMINGS=timings.tsv` to record monotonic elapsed seconds (including
group cleanup), outcome (`PASS`, `FAIL`, `TIMEOUT`) and OS (`Linux`, `macOS`). The
path is relative to the invoking directory; each run replaces the file. CI uploads
one timing artifact per OS/shard even on failure. After checking that the source
jobs succeeded, merge their files with
`python3 tests/update_shard_weights.py path/to/timings.tsv [more-files.tsv ...]`.
The updater rejects files containing failures/timeouts, rounds the slowest observed
successful duration up to whole seconds and changes only the matching OS column.
Unmeasured files without data and existing comments stay intact; new rows retain
a dash for the other OS. An interrupted run may have only partial timings, so its
artifact must not be used even if all recorded rows passed.

Hosted timings can overwrite weights from the slower self-hosted Linux suite host. After merging, raise any Linux values below these floors and keep higher measurements. The floors use the slowest December 2026 serial run for each file, multiplied by 1.5, divided by 3 and rounded up to the next 10 seconds.

| Test file | Minimum Linux weight (s) |
| --- | ---: |
| `test_inline_merge_result.sh` | 320 |
| `test_insight_comment_privacy.sh` | 320 |
| `test_judged_stage_results.sh` | 360 |
| `test_ticket_kill_switch.sh` | 580 |

Run `bash tests/test_run_deadlines.sh` to check the deadlines and `bash tests/test_run_shards.sh` to check the new shard balance.

Each test runs in an isolated `mktemp -d` sandbox with a real `git init`. Linear/GitHub helpers are stubbed via `tests/lib/stub-bureau-config.sh` (substituted for the real `bureau-config.sh` when the pipeline sources it). `$CLAUDE` is replaced with `tests/lib/fake_claude.sh`, which emits fixture JSON from `tests/fixtures/` and optionally creates real git commits to exercise the commit-count signal in the stuck detector.

## Mutation controls

`mutation_checks.py` requires the unchanged test to pass at the private mutation
paths before accepting any mutation failure or error. Both executions use the
same command, environment, inventory, resolved cwd and `TMPDIR`. Each pair owns
a random temporary root from the platform temp directory; separate pairs never
share one. Historical controls overlay the requested Git archive onto a complete
current private inventory and restore current bytes there for the baseline.

Every execution has a positive finite deadline (300 seconds by default); `None`,
infinity and nonpositive values are rejected before launch. Harnesses can pass a
different finite `timeout`; conflict controls expose
`BUREAU_CONFLICT_CONTROL_TIMEOUT` and `BUREAU_MODEL_CONFLICT_CONTROL_TIMEOUT`
(seconds, default 300) for slower machines. Timeout cleanup uses a one-second
bounded `ps -axo pid=,command=` on macOS/Linux, plus `/proc/<pid>/cwd` on Linux.
Only paths within that unique root match. Cleanup sends TERM, then KILL after a
one-second grace, allows three seconds for reaping and bounds the final output
drain to one second. Linux adopts orphans for reaping. Process inspection must
work before a fixture can start; unavailable inspection fails the harness.

The review-base/review-convergence lifecycles, shepherd outcome and judged
overlap-readiness integration tests use a
135-second pipeline deadline: three 45-second command budgets for setup/re-entry,
the judged stage and routing/cleanup. On macOS CI the previous single 45-second
budget expired after the review reported BLOCK/25. A readiness subcase timeout
also skipped its fixture cleanup, leaving reservations that correctly blocked
later subcases. These tests assert behavior, not performance;
exit codes, outcome counts, paid-call counts and routing remain exact. Direct
overlap commands retain their 45-second budget. After auditing every recorded
transport PID, survivor assertions allow five additional seconds total for
teardown; live survivors and unavailable process inspection still fail.
The two review fixtures also use the shared fixture supervisor: it drains both
pipes and joins descendants before assertions return or fixture directories are
removed. Process inspection must be available, including for detached children.

Baseline inventory audit (all locations below are private, resolved temp paths):

| Harness | Baseline location before mutation |
| --- | --- |
| `acceptance_insights_negative_controls.py` | Same `templates/scripts/` copy, with the copied shell tests and companion fixtures unchanged |
| `test_bounded_lessons_negative_control.sh` | Same `scripts/` inventory |
| `conflicts_negative_controls.py` | Same `scripts/` copy; historical/withdrawal/worker controls restore current bytes in the same `templates/scripts/` overlay |
| `dispatcher_negative_control.py` | Same fixture instance, repo, service inventory and worker paths; joined/audited baseline state is restored before mutation |
| `evidence_negative_controls.py` | Same selected scripts at the private root, including companion modules |
| `failure_insights_negative_controls.py` | Same `templates/scripts/` inventory |
| `file_overlap_negative_control.py` | Same `scripts/` inventory |
| `model_conflict_negative_controls.py` | Same `scripts/` copy; historical cases restore current bytes in the same `templates/scripts/` overlay |
| `review_convergence_negative_controls.py` | Same per-control `.sh` file and environment |
| `silence_watchdog_negative_controls.py` | Same `scripts/` inventory |
| `silence_watchdog_fix1_negative_controls.py` | Same per-control `scripts/` inventory |
| `spec_resume_negative_controls.py` | Same `scripts/` inventory |
| `ticket_kill_switch_test.py` (embedded control) | Same fixture, script, worker path and environment; joined/audited baseline state is restored before mutation |

## Adding a test

1. Drop a fixture under `tests/fixtures/` if you need a new Claude response shape.
2. Add `tests/test_<name>.sh` that:
   ```bash
   source "$(dirname "$0")/lib/harness.sh"
   sandbox_init "EXP-XXX" "test-branch"
   export FAKE_CLAUDE_FIXTURES="$FIXTURES_DIR/your_fixture.txt"
   run_implement_pipeline
   assert_eq 0 "$LAST_RC" "exit code"
   assert_calls_include 'pattern' "label"
   ```
3. `bash tests/run.sh` to verify.

## When to run

Before committing changes to `templates/scripts/` — especially anything touching the retry loop, status parsing, or escalation log. CI runs the same suite on push (see `.github/workflows/test.yml`).

`bash tests/test_trivy.sh` checks verified private binary bytes (including digest/size mismatch, symlinks and special files), exact allowlist/argv and per-call network wrapping, external-cache copying/digests and UpdatedAt freshness, explicit networked refresh, embedded checks, inventory/lockfile consistency, pnpm sibling metadata and nested-table exclusions, TOML fallback table scope, package-lock/Yarn metadata controls, base-only expiring exceptions, occurrence-aware identities with LF-only cause lines, durable receipts and the projection bound. Trivy v1 scans dependencies and configuration only; image scanning is not part of this release, as every projection states. Tests reject the removed `qa.trivy.image_archive_command` key in runtime and doctor validation, even while disabled, before any command can run. Fixtures and fake pins are private temporary files; no installed scanner or download is needed. `BUREAU_TRIVY_REAL_TEST=1`, `BUREAU_TRIVY_BIN` and `BUREAU_TRIVY_CACHE` enable the separate real-binary qualification, which verifies the shipped pin and exercises the central flag table on lockfile and Dockerfile filesystem fixtures under real network denial.

`bash tests/test_trivy_pipeline.sh` runs the installed QA/merge scripts with fake providers/GitHub, real local Git and a pinned fake scanner. It checks disabled QA behavior, QA commit/push placement and receipt-hash archival, no-harness scans, blocking holds, absent QA-state merge coverage, final-head reuse/invalidation, stale passing/blocking/failed scan retries and scanned-head marks. Merge tests also cover retarget/base/CI races around the last fetch and final gates, the single post-gate base-name read, every merge strategy's last-step ticket checkpoint, and disabled/advisory GitHub/Git logs against the existing frozen baseline. Guard-removal controls demonstrate the unsafe merge/QA handoff that the receipt requirements prevent. Both Trivy suites are discovered by the ordinary local and full runner and sharded like every other entrypoint. The focused macOS pull-request manifest and shard budget are unchanged.
