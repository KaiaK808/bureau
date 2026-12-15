## Update Mode

When the user requests `--update`:

Resolve the secrets file as the stages do: non-empty process `BUREAU_ENV_FILE`, otherwise `repo.env_file`, otherwise `.env` next to `.bureau.json`. A relative process override counts from that JSON file's directory; `repo.env_file` must be absolute or start with `~/`. Do not create a checkout `.env` when the installation uses an external file. Moving outside blocks the conventional checkout path only; it does not stop a process with the user's permissions from discovering and reading the file. See [migration](../docs/migration.md#move-the-secrets-file-outside-the-checkout).

For a v3.12.3 upgrade from v3.12.2, once published, pause/drain drivers and preserve work, select the source and compare installed script drift first, then run `/bureau-init --resync-scripts` (`$bureau-init --resync-scripts` in Codex) for the complete scripts scope including `bureau-boundary.py`, diagnose and restart drivers with fresh stage sessions before dispatch. No configuration key, default, protocol value or dependency changes; no interfaces/CI/workflows resync is required. A repository that held a Claude stage under v3.12.2 resolves that hold as usual before retrying the stage. Adopters still on v3.12.1 or earlier follow the v3.12.2 upgrade first. The v3.12.2 publication record itself needs only a source checkout update, with no adopting-repository resync or compatibility change. See [Upgrade from v3.12.2](../docs/migration.md#upgrade-from-v3122) for the ordered drift/preview/apply, diagnostics, hold recovery, restart/dispatch and rollback procedure. Its separate optional plugin-sync workaround sets `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1` in the environment that starts the Claude stage. `--update` remains configuration-only.

For a v3.12.2 upgrade from v3.12.1, once published, pause/drain drivers and preserve work, select the source and compare installed script drift first, then resync the complete scripts scope including `bureau-boundary.py`, diagnose and restart drivers with fresh stage sessions before dispatch. No configuration key, default, protocol value or dependency changes; no interfaces/CI/workflows resync is required. A repository that held a Claude stage under v3.12.0 or v3.12.1 resolves that hold as usual before retrying the stage. Adopters that rolled back to v3.11.0 because of this defect, and those still on v3.11.0 or earlier, follow the v3.12.0 upgrade first, then this procedure. The v3.12.1 publication record itself needs only a source checkout update. See [Upgrade from v3.12.1](../docs/migration.md#upgrade-from-v3121) for the ordered drift/preview/apply, diagnostics, hold recovery, restart/dispatch and rollback procedure. `--update` remains configuration-only.

For a v3.12.1 upgrade from v3.12.0, once published, pause/drain drivers and preserve work, select the source and compare installed script drift before resyncing the complete scripts scope, then diagnose and restart drivers with fresh stage sessions before dispatch. Install `bureau-config.sh` and `code-review-pipeline.sh` together, plus `bureau-acceptance.py`, `bureau-review-context.py`, `bureau-review.py` and the rest of the scripts scope. No configuration key, default, protocol value or dependency changes; no interfaces/CI/workflows resync is required. Existing optional features stay opt-in, automatic merge remains the existing default, and frozen acceptance briefs keep their bodies. The v3.12.0 publication record itself needs only a source checkout update. Adopters on v3.11.0 or earlier must follow the v3.12.0 upgrade first. See [Upgrade from v3.12.0](../docs/migration.md#upgrade-from-v3120) for the ordered drift/preview/apply, diagnostics, restart/dispatch and rollback recipes. `--update` remains configuration-only.

For a v3.12.0 upgrade from v3.11.0, once published, pause/drain drivers, compare installed script drift, resync the complete scripts scope and restart drivers with fresh stage sessions. Install `bureau-boundary.py`, `bureau-config.sh`, the provider, admission, acceptance and conflict helpers, all stage publishers and the remaining scripts together. Custom stages must move publication into the trusted shell and required commit-hook validation into shell checks or CI. Askpass authentication must come from trusted `GIT_ASKPASS`, `SSH_ASKPASS` or direct system/global `core.askPass` with executable helpers outside worktrees, Git directories and temp roots; repository and included askpass selections are ignored. Older/malformed pins latch 24 and need a fresh stage. Git 2.26+ is required for scoped askpass discovery; no new package is needed. Unattended Claude now disables its advisor unless trusted `agents.<stage>.advisor_enabled: true` opts in; invalid values fail with 22, Codex is unchanged, and there is no other configuration change. CI cause evidence and private admission snapshots need no key changes. Existing scanners/charter enrollment and log commands remain opt-in; frozen briefs retain their bodies. No adopter interfaces/CI/workflows resync is required; Pages configuration is for this source repository's maintainers only. See [Upgrade from v3.11.0](../docs/migration.md#upgrade-from-v3110) for the ordered procedure, custom-stage recipe, askpass relocation/selection, advisor configuration, diagnostics, fresh-stage restart/dispatch and rollback. `--update` remains configuration-only.

For a v3.11.0 upgrade from v3.10.0, once published, drain drivers, compare installed drift and resync the complete scripts scope together, including `bureau-redact.py`, the provider, secrets, scan, acceptance, review-context and hold-context helpers, `bureau-config.sh` and `code-review-pipeline.sh`, then restart all drivers. No `.bureau.json` keys or defaults change, no new dependency is required, and no interfaces/CI/workflows resync is needed. Outbound Linear, GitHub and Telegram text now redacts by default and refuses CR (including CRLF), NUL and other forbidden controls with scanner exit 2 and no stdout; helpers withhold publication and log `Secret scanner failed; publication stopped.` Required publications keep stage exits 18/24. Committed-secret scanning remains always on, measures up to 5,000 changed files in one pass and holds larger ranges with `changed files exceed the secret scan limit`; there is no override. Log scan/export stays optional and local; release pre-flight is a maintainer step with no adopter action. Existing optional scanners and merge-charter enrollment remain opt-in. See [Upgrade from v3.10.0](../docs/migration.md#upgrade-from-v3100) for preview/apply, LF-only input recovery, log commands, restart/dispatch and rollback recipes. `--update` remains configuration-only.

For a v3.10.0 upgrade from v3.9.2, once published, drain drivers, compare installed drift, publish valid `agents.merge_publishers` on the actual default branch before resync, then resync the complete scripts scope and restart drivers together. Charter gates stay opt-in through sanitized default-branch `agents.merge_charter` policy plus explicit maintainer enrollment; unenrolled runs add one local Git common-directory read. Background Claude auto-memory is forced off and committed-secret scanning becomes an unconditional review floor; `repo.test_wrapper` remains dormant. Optional lean profiles need their own login; restore full history for enrolled classification and replace obsolete `status --local` callers. No interfaces/CI/workflows resync or new runtime dependency is required. Local suite-wrapper adoption is separate; acceptance contracts remain offline declarations. See [Upgrade from v3.9.2](../docs/migration.md#upgrade-from-v392) for runnable policy, enrollment, preview/apply, diagnostics, restart/dispatch and rollback recipes. `--update` remains configuration-only.

For a v3.9.2 upgrade from v3.9.0, drain old drivers, compare installed drift and resync the complete scripts scope together with interfaces, including evidence writers and readers. Reissue open implementation holds with fresh IDs while keeping them held; answers require a later reply beginning with the exact `Answer: <hold-id>` line and a nonblank body. Older approvals without binding lines need one fresh review, and earlier Trivy receipts are remeasured once. Target validation remains observational. See the [v3.9.2 upgrade steps](../docs/migration.md#from-v390) for preview, apply and rollback.

For a v3.9.0 upgrade, remove `qa.trivy.image_archive_command` if present. See the [v3.9.0 upgrade steps](../docs/migration.md#from-v380) for the source tag, scripts resync and tracked-cache cleanup.

1. **Show current effective config first.** Run `bash scripts/bureau-status.sh --config` and display the output. This surfaces both `.bureau.json` values and the env-only knobs (`BUREAU_IMPL_*`, `BUREAU_SUPERVISOR_*`, `LINEAR_API_KEY` set/unset, etc.) the user might want to change.

2. Ask: "What would you like to change?" Present these option groups:
   - **Linear** — teams, labels, states (`.bureau.json` → `.linear.*`)
   - **Agents** — toggle on/off (`.bureau.json` → `.agents.<stage>`)
   - **Tuning** — poll interval, max review cycles, concurrency cap, sampling threshold, merge strategy (`.bureau.json` → `.agents.*`)
   - **Models** — provider defaults and per-stage overrides; select fields using the compatibility rules below
   - **Repo** — branch prefix, commit prefix, specs dir (`.bureau.json` → `.repo.*`)
   - **Retry loop** — `BUREAU_IMPL_MAX_ITER`, `BUREAU_IMPL_ITER_TIMEOUT`, `BUREAU_IMPL_TOTAL_TIMEOUT` (resolved secrets file, env-only)
   - **Supervisor** — `supervisor.max_crashes`, `supervisor.stability_window` (`.bureau.json` OR resolved secrets file — env overrides; ask which surface)
   - **Runtime** — `BUREAU_DRY_RUN`, `BUREAU_SESSION_NAME` (resolved secrets file, env-only)

3. **For the selected section, edit the right surface:**
   - JSON-backed values → modify `.bureau.json` in place. Preserve unrelated keys, preserve key ordering where possible.
   - Env-only values → update the resolved secrets file inside the bureau-managed block (see below), wherever it is; preserve mode 0600. **Never** delete or reorder unrelated entries (`LINEAR_API_KEY`, `TELEGRAM_BOT_TOKEN`, user-set vars).
   - Model changes → inspect the selected runner and `agents.model_compatibility` first. Version 1 (including an absent version), and migrated configs retaining `model_compatibility: "v1"`, ignore generic model fields for Codex. Preserve those Claude settings. Use `agents.providers.codex.model` for a Codex default, or `BUREAU_CODEX_MODEL_<STAGE>` for a stage-specific Codex override. Provider-specific stage environment overrides also work for Claude. Only v2 model semantics allow `agents.<stage>.model` to select that stage's runner model; changing to those semantics is a separate explicit configuration choice, not a side effect of selecting a model. See [model precedence](../docs/provider-runtime.md).
   - Verify each changed stage with `python3 scripts/bureau-provider.py --stage STAGE --describe` in the same trusted environment used to launch it. Doctor and provider description do not load `.env`; account for its overrides without printing credentials. Confirm the resolved provider/model, and identify higher-priority settings when a changed default has no effect. This read-only check does not prove model access or invoke a model.

4. **The bureau-managed block in the resolved secrets file:** Bureau-init manages env-only knobs inside delimited markers so the user can hand-edit secrets and other vars above the block freely.

   ```
   # User-set entries (LINEAR_API_KEY, TELEGRAM_*, etc.) live above this line.

   # ── bureau-init managed (do not edit between markers; run /bureau-init --update instead) ──
   BUREAU_IMPL_MAX_ITER=5
   BUREAU_IMPL_ITER_TIMEOUT=2400
   BUREAU_DRY_RUN=0
   # ── end bureau-init managed ──
   ```

   When updating: locate the markers (or append the block at end of file if absent), rewrite ONLY the lines between them. Drop a line by setting it to its default value (the script reads `${VAR:-default}` style, so the line just exists as documentation in that case — or remove the line entirely; both are equivalent at runtime).

5. **Keep update config-only.** Do not regenerate scripts, interfaces or Spec Kit assets. Scripts read configuration at runtime; asset changes use the explicit resync modes.

6. **Re-run `bash scripts/bureau-status.sh --config`** and show the diff between before/after. Summarize the applied changes and any remaining validation.

**Source legend in the status output:**
- `json` — value comes from `.bureau.json`
- `env *` — env var is set and takes precedence over any `.bureau.json` value
- `def` — value is the in-code default (env unset, no `.bureau.json` key)


For model choices, use the provider's available models or the current configured default. Do not hardcode pricing or assume a Claude model identifier works with Codex.
