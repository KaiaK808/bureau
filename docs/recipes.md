# Recipes

Configuration overlays and launch examples. Merge settings into the existing `.bureau.json`; preserve project IDs, credentials and unrelated choices. Examples that run background work use the review-only boundary.

---

## Documentation-only tickets

Choose a real documentation check before preparing the ticket. In a fresh repository without `package.json`, a default such as `pnpm test` cannot validate the work. Put a reviewed check script in the repository (for example, one that checks Markdown links and required architecture sections), then set this overlay in the **trusted** `.bureau.json`:

```json
{"repo":{"test_command":"bash scripts/check-docs.sh"}}
```

The script must exist and fail on invalid documentation; a no-op is not test evidence. Implementation, QA, review and the app tests action use this configured command. Do not take a command from a ticket, generated result, model suggestion or an unreviewed branch configuration. Bureau has no per-ticket test-command override. For a repository with both application and documentation work, prefer a reviewed repository check script that runs the appropriate checks from known repository inputs. If a maintainer temporarily selects a documentation-only command, stop background drivers and finish/release other runs first: the setting is repository-wide. Set it before prepare, use it through the ticket's last finish, then restore the normal command before resuming other work. Changing it during a prepared run requires [release and prepare again](troubleshooting.md#configuration-changed-since-prepare).

To keep a small documentation ticket as one pickup candidate, keep `tasks.md` as its checklist and run the shared app stages directly. For spec, start in the repository root:

```sh
python3 scripts/bureau-runtime.py prepare TEAM-123 spec --owner docs-task
# Follow scripts/bureau-stage.md and the repository's Spec Kit skills.
# Produce spec.md, plan.md and tasks.md in the canonical feature directory.
# Write the result JSON using the returned run_id and actual artifact paths.
python3 scripts/bureau-runtime.py finish RUN_ID --result RESULT_FILE
```

Continue Spec Review, implementation, QA and review with their own prepare/finish pairs, using the same parent issue and accepted checklist. Respect configured entry states and the requested review/merge boundary. The runtime does not create sub-issues. Do not invoke `linear-to-spec` step 6 or the `linear-implement` sub-issue workflow for this recipe: those interfaces deliberately create/reconcile children, and the queue selects leaf issues once children exist. There is no documentation label that disables their fan-out. Select this workflow before creating children; it does not delete or reparent existing sub-issues. Existing children need an explicit maintainer reconciliation before the parent can become the queue's unit of work again.

---

## Single-flight pipeline

Process exactly one issue end-to-end before another enters Spec. Eliminates cross-issue rebase storms in active repos.

```json
{
  "agents": {
    "max_concurrent_issues": 1,
    "max_concurrent_include_merge": true
  }
}
```

**When to use:** repos with > 3 simultaneous feature tickets where `origin/main` advances faster than the pipeline can drain. Symptom: every cron tick re-runs `merge_origin_main_or_abort` against a different main, conflicts pile up.

**When not to:** small repos where parallelism actually helps. The cap is a knob, not a default.

A single stuck issue (e.g. `needs-human` parking) does *not* deadlock the cap — `count_in_flight_issues` excludes parked issues. Under manual merge mode, Merge is excluded by default: with cap 1 the next spec can start while earlier tickets wait for a manual merge. The explicit `agents.max_concurrent_include_merge: true` above keeps the old single-flight behavior. Auto mode includes Merge by default. Build Review still counts, including an approved `--no-merge` ticket parked there. A full cap names its blockers and returns 28 (`spec-capacity-wait`): the shepherd waits cancellably without stuck ticks or human labels, and bounded ticks retain 28 in their waiting result.

---

## Mixed models per stage

Use a strong reasoning model for spec, a fast cheap model for spec-review, and an *adversarial* model for code-review (catches what the implementer missed).

```json
{
  "agents": {
    "model": "claude-sonnet-4-6",
    "spec":         { "model": "claude-opus-4-7" },
    "spec_review":  { "model": "claude-haiku-4-5-20251001" },
    "implement":    { "model": "claude-opus-4-7" },
    "code_review":  { "model": "claude-haiku-4-5-20251001" }
  }
}
```

These are illustrative Claude model identifiers; use models available to the selected account. Provider/environment overrides also participate in [model precedence](provider-runtime.md). Legacy v1 model fields retain their Claude meaning after migration.

For mixed providers, use a stage runner and provider-specific models. Example overlay (merge into the existing configuration):

```json
{"agents":{"runner":"claude","implement":{"enabled":true,"runner":"codex"},"qa":{"enabled":true,"runner":"codex"},"code_review":{"enabled":true,"runner":"claude"},"workbench_panes":0},"repo":{"test_command":"python3 -m unittest discover"}}
```

Set a real project test command. Leaving models unset uses each provider's CLI defaults. A generic Claude model does not leak into the Codex stages. Current app tasks use their selected model independently. See [provider runtime](provider-runtime.md) and [acceptance](codex-acceptance.md).

---

## Dry-run

Validate a fresh checkout against a real Linear team without polluting state. No Linear mutations, no comments, no PRs, no `git push`.

```sh
BUREAU_DRY_RUN=1 ./scripts/queue-loop.sh implement 1
```

Or pass the flag directly:

```sh
./scripts/queue-loop.sh all 5 --dry-run
```

Queue and shepherd dry-runs report candidate stages without invoking creative work or resetting worktrees. They can read Linear, so they still need appropriate credentials. A dry-run does not validate a model's output, install dependencies, run tests, or prove live workflow completion.

For current-task work, use `$bureau TEAM-123 through review`. For a single background unit, use `bash scripts/bureau-tick.sh --no-merge`. See the [operator guide](OPERATOR-CHEATSHEET.md).

---

## Drive one ticket end-to-end (shepherd)

Drive one selected ticket through its configured stages without starting continuous queues:

```sh
bash scripts/shepherd.sh --no-tmux --no-merge TEAM-123
```

The default disposable checkout is `.worktrees/shepherd/`; `--worktree DIR` selects another worker path; a relative DIR is taken from the repo root. Existing unregistered or unfinished checkouts are preserved and can refuse reuse. Inspect ownership before resuming; never point a disposable worker at an app checkout.

```sh
BUREAU_DRY_RUN=1 bash scripts/shepherd.sh --no-tmux --no-merge TEAM-123
```

The preview reads state and reports the route without running the stages. In a live pass, exit 20 means the review boundary was reached, 25 means pause/human attention, and 26 means cancellation. None means the ticket was merged. Omitting `--no-merge` permits the existing merge path, so do so only for an authorized end-to-end merge run. Run again without `--no-merge` after such a stop, on a PR whose head, base and ticket have not changed, the review reuses the recorded approval (no new model review; the build check runs again) and goes on to the merge gate. A changed model, runner, prompt, configuration or Bureau version is not part of that comparison; to have it judge the PR, run `python3 scripts/bureau-supervision.py resume TEAM-123` first.

**When to use:** a representative acceptance ticket or deliberate recovery after resolving its blocker. For batches use orchestrate; for explicitly requested continuous work use `start-bureau-v2.sh`.

---

## Ship a batch (orchestrate + conflict-aware-schedule)

Predict file footprints, partition overlaps, inspect the schedule, then execute it. The current app task can prepare `input.json`; Claude's installed workflow uses the same partition core. Example shape (replace the tickets and paths with actual predictions):

```json
{
  "tickets": [{"ticket":"TEAM-7","title":"Update guide"},{"ticket":"TEAM-8","title":"Update parser"}],
  "predictions": [{"ticket":"TEAM-7","predicted_paths":["docs/guide.md"]},{"ticket":"TEAM-8","predicted_paths":["src/parser.py"]}]
}
```

```sh
node scripts/bureau-schedule-cli.mjs input.json > schedule.json
# Inspect parallelSafe, serialChains, edges and blocked before execution.
bash scripts/orchestrate.sh --execute --schedule schedule.json --no-merge
```

The planner exits 25 if predictions are missing or invalid. Resolve every `blocked` entry, stop the dispatcher pool and wait for its lanes to finish before executing the batch. A busy lane lock stops the batch with 21 before any lane starts. Add `--dry-run` to preview the schedule without taking the lock. `orchestrate.sh` does not have a `--plan` option. Each lane uses `.worktrees/shepherd-lane-N`. A stopped or failed ticket halts its serial chain while independent lanes can continue. Review-only execution therefore does not automatically drain a chain past an unmerged dependency.

Limit concurrency according to local build capacity and the selected providers' available quota. Separate checkouts isolate files, but shared Git state, inaccurate predictions and later merges can still conflict. See the [operator guide](OPERATOR-CHEATSHEET.md).

---

## Port from upstream (upstream-port)

Fast-path cherry-pick from a configured upstream — skips the shepherd ceremony for mechanical ports.

```jsonc
// .bureau.json
{
  "repo": {
    "upstream": "ultraworkers/claw-code",
    "upstream_port": {
      "build_cmd": "cargo build --release -p your-cli",
      "test_cmd":  "cargo test --workspace --no-fail-fast",
      "work_dir":  "rust"
    }
  }
}
```

```sh
./scripts/upstream-port.sh --sha 53953a8               # port one upstream commit
./scripts/upstream-port.sh --pr  3024                  # or a merged upstream PR
./scripts/upstream-port.sh --sha 53953a8 --with-llm    # LLM-assisted conflict resolution
```

`--with-llm` makes one bounded call through the configured `upstream_port` provider on a `git apply --3way` conflict. It is off by default; non-interactive use additionally requires `--yes`. Inspect the estimated work before opting in. The PR title carries `(LLM-assisted)`. Upstream PR-body summaries are a separate opt-in via `agents.upstream_summary`.

**When to use:** you maintain a fork of an actively developed upstream and want mechanical ports without the full shepherd pipeline.

**When not to:** the ports touch large files diverged materially from upstream. `--with-llm` helps here but eventually a real spec + shepherd run is cheaper than fighting the diff.

---

## Cost tracking + reporting

```jsonc
// .bureau.json
{
  "session": { "cost_tracking": true }
}
```

Provider calls with available usage evidence record token counts and CLI estimates in `~/.bureau/cost/<issue>.jsonl` (overridable with `BUREAU_COST_DIR`). Report:

```sh
./scripts/bureau-status.sh --cost
```

Prints a per-issue, per-stage summary. Unknown cost is `unavailable`, not zero, and CLI estimates are separate from actual billed dollars. Disabling the flag suppresses the optional cost records.

**When to use:** as adoption ramps. Pairs with the token-efficiency stack — turn `cost_tracking` on, measure the baseline, flip `use_goal_loop` / `caveman_level` / `headroom_wrap`, measure the delta.

**Env quick-toggle:** `BUREAU_COST_TRACKING=1` — same effect without editing JSON.

---

## Mixed provider — Codex on code_review

Route background review through Codex while keeping the default provider Claude:

```json
{
  "agents": {
    "runner": "claude",
    "code_review": { "enabled": true, "runner": "codex" }
  }
}
```

The review model inspects the pinned PR head against its actual target branch. The shell pipeline publishes the review and performs state routing; an approval alone never authorizes merge.

Codex-specific overrides work with both legacy and v2 model semantics:

```sh
: "${CODEX_REVIEW_MODEL:?Choose an available Codex model identifier}"
BUREAU_CODEX_MODEL_CODE_REVIEW="$CODEX_REVIEW_MODEL" \
  bash scripts/shepherd.sh --no-tmux --no-merge TEAM-123
```

Use `python3 scripts/bureau-provider.py --stage code_review --describe` in the trusted launch environment to confirm resolution without invoking a model. Account for `.env` overrides; this command does not source that file.

Codex implementation and QA also use the portable adapter. The shell executor owns commits and independent tests; configure a real `repo.test_command` and qualify the required environment capabilities. Do not infer full unattended support from installation alone. A provider change can affect output quality and usage, so measure it on a bounded ticket before broader adoption.

---

## Session-usage throttle

Pause new work when the selected provider's supplied usage signal reaches its threshold. Bureau does not produce account-usage signals itself. Supply one from an operator-controlled producer; ClaudeWatch-compatible files are supported for Claude.

```json
{
  "session": { "usage_threshold_pct": 80, "pause_on_stale_data": false }
}
```

The default Claude signal is `~/.bureau/session-usage.json`, or `BUREAU_USAGE_FILE`. Its numeric timestamp fields use Unix seconds, updated by the producer:

```json
{ "provider": "claude", "pct": 74.3, "reset_epoch": 1788775200, "updated_epoch": 1788773400 }
```

For Codex, set `BUREAU_CODEX_USAGE_FILE`, or point `BUREAU_USAGE_FILE` at a signal tagged `"provider":"codex"`. Claude usage never throttles Codex.

When a signal is older than five minutes, `pause_on_stale_data: false` ignores it; `true` continues applying the configured percentage threshold to it. Missing signals mean unknown usage and allow dispatch in either mode. A bounded tick returns for a later invocation; continuous workers can wait until the signal clears. This guard does not prevent provider quota failures during an active call.

`BUREAU_DISABLE_THROTTLE=1` skips this guard for the current process without changing JSON. Use only as a deliberate override after inspecting the signal.

---

## Monitor escalations

Background escalation sites append a tab-separated audit record after successfully adding the human label. Inspect the stage result and issue comment as well; a failed label update is not evidence of durable parking. Tail the log:

```sh
tail -F logs/escalations.log
```

Line format:

```
2000-01-01T00:00:00Z<TAB>ESCALATED<TAB>TEAM-123<TAB>code-review<TAB>cycle=3<TAB>reason="REQUEST_CHANGES exceeded max_review_cycles"<TAB>pr=56<TAB>branch=049-parliament-debate
```

Filter to today's escalations from a specific pipeline:

```sh
grep ESCALATED logs/escalations.log | grep "$(date -u +%Y-%m-%d)" | grep code-review
```

The matching JSON event also fires to `logs/events.jsonl` (so `/bureau-learnings` picks escalations up automatically). The TSV exists for monitors that prefer flat-text grep over jq.

Hooks fire at five sites: code-review (cycle-limit / merge-fail-after-approve / BLOCK), qa (NEEDS_HUMAN verdict), implement (retry-loop terminal). Logs only on `add_issue_label` success — Linear API hiccups don't produce phantom escalations.

---

## Tune the implement retry budget

`implement-pipeline.sh` runs up to `BUREAU_IMPL_MAX_ITER` provider passes per tick (default 3), each capped at `BUREAU_IMPL_ITER_TIMEOUT` seconds (default 1800), with `BUREAU_IMPL_TOTAL_TIMEOUT` (default 5400) bounding cumulative cost.

Aggressive (small batches, fast feedback):

```sh
BUREAU_IMPL_MAX_ITER=2
BUREAU_IMPL_ITER_TIMEOUT=600
BUREAU_IMPL_TOTAL_TIMEOUT=1800
```

Patient (long-running specs, fewer escalations):

```sh
BUREAU_IMPL_MAX_ITER=5
BUREAU_IMPL_ITER_TIMEOUT=2400
BUREAU_IMPL_TOTAL_TIMEOUT=10800
```

The stuck detector treats an unproductive first `PARTIAL` iteration differently from a later partial result after committed progress. Inspect the final status and Git evidence rather than assuming every zero-commit iteration is stuck.

The Python provider adapter enforces the remaining per-iteration bound for both providers on macOS and Linux. `gtimeout` is not required for this path. Independent project tests and publication can extend the overall stage beyond the provider-loop budget.

---

## Token-efficiency stack

Three optional settings address Claude implementation control flow (`use_goal_loop`), review wording (`caveman_level`) and Claude prompt compression (`headroom_wrap`). All start disabled; Codex retains the portable bounded implementation loop regardless of the goal flag. See [configuration](configuration.md) and the [historical rationale](token-efficiency.md).

Enable one change at a time through the configuration-only update flow, measure a representative ticket, then decide whether to keep it:

1. Verify `/goal` works in the selected Claude installation before enabling `agents.use_goal_loop`. The provider adapter still bounds the call with the total implementation timeout.
2. Select `agents.caveman_level` only when compact review prose is useful to the team. Installing an optional skill or rewriting project instructions is a separate setup choice; resync does not automatically compress `CLAUDE.md`.
3. Install the optional `headroom` wrapper before setting `agents.headroom_wrap`. The adapter reports a missing wrapper; it does not silently bypass it. Validate the installed tool and measure the resulting calls rather than assuming a particular compression ratio.

Use `session.cost_tracking` to retain available usage estimates, keeping unknown costs unavailable. Rollback is a reviewed setting change back to `false` or `"off"`; it needs no asset regeneration. Change configuration between stages, not during a live run.

---

## Telegram alerts

Get a message when a pipeline fails. No-op when the credentials aren't set, so dev environments stay quiet.

In the target repo's `.env`:

```sh
TELEGRAM_BOT_TOKEN=123456:ABC-XYZ
TELEGRAM_ALERT_CHAT_ID=-100123456789
```

Throttling: max 1 alert per issue, pipeline and exit code per hour from each repository, tracked in `<git common dir>/bureau/alert-throttle.log` of the repository that holds `.bureau.json`. Bypass by deleting the line or the file. Each alert names its repository.

See [exit codes](exit-codes.md) for the full alert classification.

---

## Multi-repo, side-by-side

Each repo gets its own tmux session, scoped by folder name. Size parallel activity to machine capacity and provider quotas:

```sh
cd ~/projects/app          && ./scripts/start-bureau-v2.sh   # → bureau-v2-app
cd ~/projects/api          && ./scripts/start-bureau-v2.sh   # → bureau-v2-api
tmux ls | grep bureau-v2-                                      # both listed
```

**Caveat:** use disjoint Linear project scopes for independent repositories/clones. Ownership is shared by Git worktrees of one repository, not by unrelated clones. These continuous launchers can merge; use the bounded review-only commands when that is the requested boundary.

---

## Override the session name

```sh
BUREAU_SESSION_NAME=nightshift ./scripts/start-bureau-v2.sh
tmux attach -t nightshift
```

Useful when you want a single named session you can find without remembering the basename.

---

## Sampling-mode threshold for code-review

Repos with mature CI / type-safety can review larger diffs exhaustively. Repos without CI need stricter sampling.

```json
{
  "agents": {
    "code_review_sampling_threshold": 1000
  }
}
```

Default is `500` lines. Above this, code-review specialists shift to sampling-by-class. Tune up for confidence in tooling, down for legacy code.

---

## Custom merge strategy

Repos with linear-history-via-rebase policies should opt out of squash:

```json
{
  "agents": {
    "merge_strategy": "rebase"
  }
}
```

Valid values: `squash` (default), `merge`, `rebase`. Anything else falls back to `squash` with a warning.

Squash and merge get a subject and body Bureau writes itself, with every CI suppressor (`[skip ci]` and the forms GitHub honours alongside it) defanged, so the push to `main` always runs CI. A rebase merge puts the branch commits on `main` as they are; there the squash-range check in the implement and QA stages is what stops a commit message carrying a suppressor.

---

## Merge by hand

Repos where a person merges every PR set the merge mode instead of editing the pipeline scripts. **`manual` needs a Merge state** (`linear.teams[0].states.merge`): that is where an approved ticket waits for the person who merges.

```json
{
  "agents": {
    "merge_mode": "manual"
  }
}
```

What changes:

- The merge and rebase agents are off: the queue loop, the bounded tick (`bureau-tick.sh`, also with `--allow-merge` or `--stage merge`) and the tmux windows never dispatch them, so a ticket parked in Merge never costs a tick. `queue-loop.sh merge|rebase` started by hand stops before the picker.
- `merge-pipeline.sh` and `rebase-pipeline.sh` print one line and exit `2` (queue empty) before reading `.env`, calling Linear or gh, or touching git — for the queue, a named ticket and the review stage's inline call alike. Nothing is merged, rebased or force-pushed.
- An APPROVE in code review posts that the PR awaits a manual merge and moves the ticket to Merge; the stage ends with `0`. It does so under `--no-merge` too: moving is not merging.
- Without a Merge state, the review stage refuses at its start with `24` (environment-blocked) and one line naming the missing key — before `.env`, Linear, gh, git or a paid review. `bureau-doctor.py` reports the same as an error.
- The shepherd ends its run at Merge with `20` and a comment, without an alert.
- Moving the ticket to Done after the manual merge is not Bureau's job here: the merge stage's recovery of PRs merged outside the pipeline does not run, because the stage refuses first. Linear's GitHub integration or the person who merged moves it. There is no merge `--dry-run` audit under `manual` either; the stage refuses before it.
- The mode holds regardless of `agents.merge`, `agents.rebase` and the shepherd's forced stages, and the environment cannot override it. Any value but exactly `auto` or `manual` — a typo, `"auto\n"`, or `false` meant as "don't merge" — falls closed to `manual` with a warning. `bureau-status.sh --config` and `bureau-doctor.py` show the mode in effect.

Upgrading an installation that disabled merge and rebase by hand (an early `exit 2` at the top of both scripts): check that it has a Merge state, then set `"merge_mode": "manual"` in `.bureau.json` **before** resyncing the scripts; the resync replaces the local block, and without the key automatic merging would be on again.

---

## Require a person's approval of the exact commit

An optional workflow is an accident guard against approval being carried silently to a later push. It records a person's approval as the commit status `bureau/human-approval` on one exact PR head SHA. It is independent of `agents.merge_mode`; Bureau's pipelines never invoke the status writer.

Install or resync the `scripts` scope for `scripts/bureau-approval-status.py`, then preview and install the separate workflow scope:

```sh
python3 "$BUREAU_INIT_ROOT/scripts/bureau_install.py" assets --repo "$PWD" --scope approval
python3 "$BUREAU_INIT_ROOT/scripts/bureau_install.py" assets --repo "$PWD" --scope approval --apply
```

The `approval` scope installs only `.github/workflows/bureau-approval.yml`. Existing scopes and defaults do not install it. Commit the script and workflow to the default branch and publish the allowed GitHub logins there in a tracked `.bureau.json`:

```json
{
  "agents": {
    "merge_approvers": ["merge-person", "second-person"]
  }
}
```

Keep local workspace IDs and credentials out of that tracked file. Use `BUREAU_CONFIG` to select a separate ignored runtime config when it contains private workspace settings, and keep its approver list aligned for doctor. An ignored local config cannot enable the feature: the script reads `.bureau.json` from the repository's default branch through the API, never from the PR or its checkout. Up to 20 logins are allowed; comparison ignores case. Absent or empty means off, and invalid or unreadable policy refuses approval. The sole trigger, `issue_comment` with action `created`, uses the default branch's workflow file. The job checks out only that branch, passes event values through environment variables and never runs PR code.

In branch protection, require the exact context `bureau/human-approval`: GitHub then shows the missing status as expected and blocks a merge until that head is approved. Without branch protection requiring that context, nothing is shown on a new head and this feature does not block a merge. Doctor reminds you of this but never reads or changes branch protection. This change adds no context-specific check to Bureau's merge gate; its existing general CI/status checks remain as configured.

An allowed person can create a PR comment whose entire first line is `/bureau approve <40-hex-sha>`, replacing the placeholder with the full current head SHA. Leading/trailing spaces and explanation on later lines are allowed. Short SHAs, extra words on that first line, edited comments and comments on ordinary issues do not count. Bots, a sender different from the author, closed/merged PRs, unlisted people and approvals of an older commit never succeed through this command.

Approval sets success on that SHA with the person's login and a link to the comment. A new push leaves its new commit without the status; success on an old SHA is not copied, and pushes never write a status. The script reads the current head fresh from the API. A refused command leaves no trace on the commit and shows its reason in the workflow run's log. Other ignored events change nothing. GitHub API failures fail the workflow instead of reporting approval. The workflow's token needs permission to write statuses.

**Limit:** This catches accidents; it does not stop someone who deliberately wants to bypass it. Other workflows in a PR can write the same commit status. Bureau and its agents act with the GitHub login its token belongs to; if that login is in `merge_approvers`, they could then approve on their own behalf. A separate account or token without that login is needed for the approval to mean a person. Doctor warns when `gh api user --jq .login` reveals that overlap and quietly skips the lookup when it cannot be read. An unforgeable form needs a separate Bureau identity and is a later change.

---

## Tighter supervisor

For long-running headless deployments, raise the give-up threshold so a transient flaky tick doesn't kill the pipeline:

```json
{
  "supervisor": {
    "max_crashes": 10,
    "stability_window": 7200
  }
}
```

Or override at launch:

```sh
BUREAU_SUPERVISOR_MAX_CRASHES=10 ./scripts/start-bureau-v2.sh
```

---

## Memory loop (logs → `LESSONS.md`)

Mine the pipeline's own runs for recurring failure modes and review-feedback patterns, then feed a human-curated summary back into future spec + code-review prompts.

### How it works

1. **`queue-loop.sh` emits events.** Every time the queue picks a real candidate, `run_script` writes two JSONL lines to `logs/events.jsonl` — one `stage_start`, one `stage_end` with `issue`, `branch`, `exit_code`, `class`, `duration_s`. Queue-empty ticks emit nothing.

   ```json
   {"ts":"2000-01-01T00:00:00Z","event":"stage_end","mode":"all","stage":"code-review-pipeline.sh","issue":"TEAM-123","branch":"037-foo","exit_code":14,"class":"build-failed","duration_s":287}
   ```

   `logs/` is gitignored. `events.jsonl` is append-only — truncate it manually if it grows large; there's no auto-rotation in v1.

2. **`$bureau-learnings` or `/bureau-learnings` drafts `LESSONS.proposed.md`.** After a week of pipeline activity, run the Codex skill or Claude command in the target repo. It:
   - Filters events to the last 30 days.
   - Pulls Linear comments for failed and successfully-reviewed issues (via the Linear MCP).
   - Clusters failure modes by `(class, first-file-in-trace)`, review feedback by repeated 4–8-word n-grams.
   - Requires ≥3 distinct issues per finding — empty sections are explicitly labeled "below threshold," **not** filled with fabricated patterns.
   - Writes a draft `LESSONS.proposed.md` at the repo root with three sections (failure modes / review feedback / stage timing p50/p90).
   - **Never stages, commits, or pushes.**

3. **You curate.** Read `LESSONS.proposed.md`, incorporate accepted findings into the existing `LESSONS.md`, preserve prior lessons, then review and commit that diff. Anything you dismiss will be re-proposed by future runs if the pattern persists — that's a feature, not a bug.

4. **Pipelines read it back, advisory only.** `bureau-config.sh::build_lessons_context` reads `LESSONS.md` from cwd (the worktree root), selects task/diff path matches plus untagged general lessons, drops expired entries and retains the "Treat as advisory, not binding" preamble. The complete block defaults to 8192 UTF-8 bytes per stage, retaining whole entries in deterministic order and skipping entries that do not fit, followed by the truncation marker; see [lesson budgets](configuration.md#advisory-lesson-budgets) and the [optional entry format](stage-protocol.md#bounded-advisory-lessons). The result is injected into:
   - `spec-pipeline.sh` Phase 1 (`speckit-specify`) — where decisions are first shaped.
   - `implement-pipeline.sh` — both the iteration and `/goal` prompts.
   - `qa-pipeline.sh` — the coverage/repair prompt when a provider pass is needed.
   - `code-review-pipeline.sh` — into all three specialist prompts (correctness, security, performance).

   Other background stages (`spec_review`, `ux`, `copy`, `merge`, `rebase`) have no injected lesson block. If the file is absent or whitespace-only, injection is a no-op; existing free-form files remain one bounded general set.

### Why human-in-the-loop (not auto-applied)

Low-volume early data produces noisy clusters. Auto-applying would amplify garbage. Human curation gates the feedback loop and keeps signal high. The current assistant analyzes the bounded event/comment evidence and proposes the draft. No vector database or embedding service is required; the existing lessons remain unchanged until the maintainer incorporates the proposal.

### Schema fields

| Field | Type | Notes |
|---|---|---|
| `ts` | string | ISO-8601 UTC, auto-injected |
| `event` | string | `stage_start` \| `stage_end` |
| `mode` | string | `queue-loop.sh` mode (`spec`, `implement`, `all`, …) |
| `stage` | string | Pipeline script name (e.g. `spec-pipeline.sh`) |
| `issue` | string | Linear identifier (e.g. `TEAM-123`) |
| `branch` | string | Spec branch from `<!-- bureau-branch: -->` marker (omitted if not yet resolved) |
| `exit_code` | number | Pipeline exit status (only on `stage_end`) |
| `class` | string | Mapping per [`docs/exit-codes.md`](exit-codes.md): `ok`, `queue-empty`, `linear-down`, `build-failed`, … |
| `duration_s` | number | Wall-time seconds between start and end (only on `stage_end`) |

To add your own fields from a pipeline script, call `emit_event "event=..." "key=value" ...` — values matching `^-?[0-9]+$` are auto-typed as JSON numbers. The helper is silent-on-failure (any error logs to stderr and returns 0) so it can never wedge a cron-driven pipeline.

---

## Architecture recipe (ADRs before the first build ticket)

Use an architecture ticket to give later build tickets a shared decision record.

**When to use:** a new project whose first build would otherwise choose the stack implicitly, especially with customer-facing or security-relevant choices; an existing project where code and the constitution may have drifted; or parallel worktrees that need more detail than the constitution's principles.

**When not to:** small repositories, short-lived tools, a stack already fixed by the customer or template, or ticket-sized changes. Fewer than about five real architecture questions usually makes a separate ADR set overhead. Keep the records current as code and requirements change.

Start from Bureau's [ADR template](adr/0000-template.md) and [ADR check](../tests/test_adrs.sh), copying and adapting them into project-owned files. Both contain Bureau-specific status rules, maintainer attribution and checker-path assumptions. Adapt those for prospective and derived records, the project owner and the local checker. `bureau-init` installs nothing for this recipe today.

The ticket uses a normal spec number and the normal stages: spec, spec review rounds with fixes, implement, QA, code review and merge. Set [repo.test_command](configuration.md#repo) to run the adapted ADR check alongside existing tests; the setting applies to the whole repository. A wrapper such as `scripts/bureau-test.sh` can run both. Checks validate document structure and references; review verifies the decisions and their evidence.

### Variant A: a new project

Place this ticket after the constitution and before the first build ticket. Keep ADRs `proposed` during review; merging the ticket accepts the approved decisions through an explicit status edit in the reviewed PR. Link the ADR directory from project instructions so later stages read it.

Copyable ticket text:

```text
Title: Record architecture decisions for a new project

Read the agreed constitution and keep approved inputs under docs/architecture/input/. Identify the architecture questions, such as runtime, data store, authentication, deployment and agent trust boundaries.

Adapt Bureau's template into docs/adr/0000-template.md. Write one numbered ADR per architecture question under docs/adr/ with status proposed, options, rationale, consequences, reversal conditions and evidence.

Track review findings per ADR in docs/architecture/review-findings.md with the round, finding, disposition and verification evidence. Collect owner questions in docs/architecture/owner-questions.md.

Adapt Bureau's ADR check into tools/check-adrs.sh. Use bash tools/check-adrs.sh through repo.test_command alongside existing tests. Link docs/adr/ from AGENTS.md or CLAUDE.md and preserve the constitution.

Run the normal spec review rounds, implement, QA and code review. Resolve findings and include the proposed-to-accepted status edit for approved ADRs in the PR that merges this ticket. Make the first build ticket depend on this merge.

End with docs/architecture/summary.md: a short summary for the owner of decisions, remaining questions and the next build step.
```

### Variant B: an existing project

Derive ADRs from current code, the constitution, lessons and specs with status `accepted (derived)`. Derived ADRs record dated observations and confer no fresh owner approval. The constitution stays authoritative. Record code/constitution deviations as open points; reconciling the constitution is a separate step that the owner authorizes in its own ticket.

Copyable ticket text:

```text
Title: Derive architecture records for an existing project

Read current code, .specify/memory/constitution.md, LESSONS.md if present, and relevant specs. Preserve the constitution and application behavior.

Adapt Bureau's template into docs/adr/0000-template.md. Write one numbered ADR per observed architecture question under docs/adr/ with status accepted (derived). Cite the inspected revision and code paths, date the observations, and label reconstructed alternatives and inferred rationale.

Record deviations between code and constitution in docs/architecture/open-points.md with the principle, observed behavior, evidence and recommendation. The constitution stays authoritative. Reconcile it only in a separate ticket authorized by the owner.

List questions only the owner can answer in docs/architecture/owner-questions.md with recommendations and space for the owner's answers. Track review findings and dispositions per ADR in docs/architecture/review-findings.md.

Adapt Bureau's ADR check into tools/check-adrs.sh and run bash tools/check-adrs.sh through repo.test_command alongside existing tests. Link docs/adr/ from AGENTS.md or CLAUDE.md and run the normal stages for this documentation ticket.

End with docs/architecture/summary.md: a short summary for the owner of observed decisions, deviations and questions requiring an answer.
```

---

## See also

- [Configuration](configuration.md) — full reference
- [Exit codes](exit-codes.md) — what each failure means
- [Troubleshooting](troubleshooting.md) — when things break
