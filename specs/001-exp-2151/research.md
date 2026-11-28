# Research: Design foundation (EXP-2151)

Phase 0 of the plan. Every decision below comes from reading the current runtime (file and line given) or from the ticket's recorded evidence. Nothing here was measured, probed or benchmarked; open points that need a real artifact or a live run are listed under "Left for implementation and QA" at the end.

## R1. Build our own, keep formats close to habitat

Decision: Implement the foundation in Bureau's own runtime as one stdlib-only Python helper, `templates/scripts/bureau-design.py`, plus thin shell wiring. Do not depend on habitat. Keep habitat's file names and section names where that costs nothing, so an adopter can run habitat next to Bureau on the same folder.

Rationale: The review sandbox is network-free and Bureau's runtime is Bash, Python 3.9+, git and jq (AGENTS.md, "Keep tests dependency-light"). habitat is a Node package (`@owl-listener/habitat` 0.5.0, one maintainer, created June 2026). Its `init` writes blocks into `AGENTS.md` and `CLAUDE.md`, which Bureau manages through `<!-- bureau-init:begin -->` blocks (`templates/scripts/bureau-doctor.py:794-797`). New third-party tools enter Bureau only with maintainer-reviewed pins, as Impeccable and Semgrep did (`bureau-impeccable-pins.json`, `bureau-semgrep-lock.txt`).

Alternatives considered: Adopting habitat as a pinned engine like Impeccable (rejected: adds Node to review, single maintainer, no routes or wording file, writes managed files). Vendoring habitat's validator (rejected: MIT allows it, but the formats differ in the parts this ticket needs, and a fork would drift).

Side-by-side (from the habitat files saved in `~/dev/bureau-work/design-sources/habitat/`, as summarised on the ticket on 24.11.2026):

| Topic | habitat 0.5.0 | Bureau foundation (this plan) | Same format? |
|---|---|---|---|
| Folder | `design/` | `design/` (configurable as `design.foundation`) | yes |
| Entry file | `DESIGN.md` | `README.md` with a task routing table and size budgets | no: Bureau needs per-task routing and budgets; root `DESIGN.md` keeps its Impeccable role |
| Tokens | `tokens.md` | `tokens.md` (documentation) plus one named token source file (CSS custom properties) | name kept; Bureau adds the source file pointer |
| Components | one file per component: purpose, variants, states, anatomy, tokens, accessibility, never-with-a-because | `components/<name>.md` with required `Use for`, `Never`, `Checked by`; habitat's other sections allowed and ignored by the validator | compatible superset |
| Flows | `flows/` | `flows/` (optional), each step with screen, components, entry condition, failure states | same folder, Bureau's step fields are stricter |
| TODO policy | `validate` fails on TODOs | same; adds `TODO confirm` | same idea |
| Staleness | `validate` reports stale files | generated files carry a source digest and are regenerated in memory for comparison | same idea |
| Hard-coded values | `check` (React, Svelte, CSS) | review-time raw-value check on changed lines only | different scope (diff, not tree) |
| Routes, widths | none | `routes.json` | Bureau only |
| Wording | none as a file | `wording.md` | Bureau only |
| Rules with provenance | rules in prose | `rules.md` table with strength, verifier, source, decided | Bureau only |
| MCP, eval, DESIGN.md export, W3C tokens, parity | yes | out of scope (spec, Out of Scope) | n/a |

## R2. Frontend detection list

Decision: With `design.frontend: "auto"`, a repository has a frontend when any git-tracked `package.json` (from `git ls-files -z -- ':(glob)**/package.json'`, skipping any path with a `node_modules` component) lists one of these names under `dependencies` or `devDependencies`:

`svelte`, `@sveltejs/kit`, `react`, `react-dom`, `next`, `vue`, `nuxt`, `@angular/core`, `solid-js`, `@solidjs/start`, `astro`, `@remix-run/react`, `@builder.io/qwik`, `@qwik.dev/core`, `preact`.

`peerDependencies` and `optionalDependencies` are ignored. An unreadable or invalid tracked `package.json` is a doctor error ("cannot decide frontend"), and stages treat it as a frontend with an invalid foundation (fail closed).

Rationale: SvelteKit projects, the first adopter's stack, list `svelte` and `@sveltejs/kit` under `devDependencies`, so dev dependencies must count. The spec's edge case (a framework used only for an admin tool) is covered by the `false` override with a reason. Manifests rather than file extensions keep Bureau's own `docs/site/` (plain HTML, no tracked `package.json`, observed with `git ls-files`) out of scope. `@qwik.dev/core` is the Qwik 2 package name; including it can only add detections, never remove one.

Alternatives considered: File extensions (`.svelte`, `.tsx`, `.vue`): rejected by the spec. Lock files: rejected, since they list transitive packages.

## R3. Configuration keys

Decision: `design.foundation` (string, default `"design/"`), `design.frontend` (`"auto"` default, `true`, `false`), and `design.frontend_reason` (non-empty string, required when `design.frontend` is `false`). Validation lives in `bureau-doctor.py validate()` (`templates/scripts/bureau-doctor.py:48`) and in `bureau-design.py`, which both call one function, `design.config_errors(config, repo)`. Foundation path rules: relative, no `..` component, resolves (with `os.path.realpath`) inside the repository root, and no component is a symlink that leaves the repository. Any other value is a configuration error and makes the foundation invalid.

Rationale: `design` is already an object in `.bureau.json` (`design.impeccable`, `docs/configuration.md:59-99`). A separate reason key keeps `design.frontend` a plain scalar that `bureau_get` reads with jq (`templates/scripts/bureau-config.sh:349`).

## R4. Where the stage check runs

Decision: One shell helper, `bureau_design_gate <stage> <spec-dir>`, in a new `templates/scripts/bureau-design.sh` (sourced like `bureau-impeccable.sh`). It runs in `ux-pipeline.sh`, `implement-pipeline.sh` and `code-review-pipeline.sh` right after the spec directory is resolved, before the stage's first provider call and before any state move that advances or reroutes a resolved ticket. In the app protocol it runs in `bureau-runtime.py prepare()` (`templates/scripts/bureau-runtime.py:584`) for the stages `ux`, `implement` and `code_review`, raising `AdmissionStop(24)` before a run is claimed.

A ticket is a UI ticket when it carries the configured needs-UX label or `needs-ux`, or its spec directory has `design.md`. This is the existing predicate in `bureau_impeccable_ui` (`templates/scripts/bureau-impeccable.sh:5-11`) without its `design.impeccable.enabled` guard. The plan moves the predicate into `bureau_ui_ticket` and makes `bureau_impeccable_ui` call it, so the two can never disagree. Every ticket the UX stage handles counts as a UI ticket, because it is in the Design state.

When the repository has a frontend and `bureau-design.py validate` fails, the helper posts one comment (missing or invalid foundation, the first failures with file and line, the scaffold command), records the hold reason, and the stage exits 24. It does not move the ticket and does not set `needs-human`. Exit 24 is already "environment-blocked" in `exit_class()`; no new code.

Rationale and refinement of FR-006: The existing error routes that run earlier (no `bureau-branch` marker, branch missing on origin: `ux-pipeline.sh:68-91`, `implement-pipeline.sh:755,767`, `code-review-pipeline.sh:235,266,278`) apply to every ticket and run before the stage can know whether the spec has `design.md`. The plan leaves them unchanged. "Before any Linear state change" therefore means before any state change the stage makes on a ticket whose branch and spec directory it has resolved. Spec review should confirm this reading; the alternative (a label-only check before the branch lookup) would miss tickets that are UI tickets only through `design.md`.

The foundation is read from the stage's checkout after the stage has merged `origin/main` (`merge_origin_main_or_abort`, `ux-pipeline.sh:96-98`), so a foundation that has just landed on main is seen.

## R5. Validator: one implementation, three callers

Decision: `bureau-design.py` exposes `validate(repo, config) -> list[Failure]` (each failure is file, line, code, message). Doctor loads it through its existing `module('design')` loader (`bureau-doctor.py:26-31`). The stage helper and adopter CI call `python3 -I -B scripts/bureau-design.py validate`. No caller re-implements a check (FR-018).

Rationale: Doctor already loads sibling helpers this way (charter, provider, runtime). One function means doctor, stage and CI cannot disagree (SC-003).

## R6. File formats (machine-checkable markdown)

Decision: Markdown for anything a person edits, JSON only where a tool consumes values (`routes.json`, `exceptions.json`, `brand/import.json`). Tables are GitHub-style pipe tables under fixed headings; the validator reads only those headings and ignores other prose. Full formats are in `contracts/foundation-format.md`. Rule IDs match `^[A-Z]{2,5}-[0-9]{2,3}$`, which covers the draft's `LAY-01` and `PRV-08`.

Rationale: Agents and people read markdown; tables give file and line for every failure. habitat uses markdown for the same files (R1).

## R7. Token file and token parsing

Decision: `tokens.md` names the token source file on a line `Token file: <repo-relative path>` and documents each token in a table (`Token | Use for | Avoid | Paired with`). The token source file must be a plain CSS file (`.css` or `.pcss`) inside the repository. Tokens are CSS custom properties declared in it (`--name: value;`). The validator fails when a declared property has no row in `tokens.md`, a row names a property the file does not declare, or a `Use for`, `Avoid` or `Paired with` cell is empty. The scaffold reuses an existing token file only when the operator confirms it (`--token-file PATH`); otherwise it creates `design/tokens.css`.

Rationale: The first adopter uses plain CSS custom properties. CSS custom properties are the one token syntax that both the token file and the raw-value check can parse without a dependency. SCSS, Less and JS theme objects as token sources are out of the first release and fail validation with "unsupported token file type".

## R8. Raw-value check (review)

Decision: `bureau-design.py rawvalues --base B --head H` reads blobs at the two pinned commits with the same git flags and added-line extraction as `bureau-secrets.py` (`templates/scripts/bureau-secrets.py:108-185`: `--no-ext-diff --no-textconv --no-renames`, no worktree reads), and runs under the network-off prefix from `bureau-scan.py network_prefix()` (`templates/scripts/bureau-scan.py:200-207`) when available. It needs no new dependency.

Files measured in the first release:

- whole file: `.css`, `.pcss`, `.scss`, `.less`;
- `<style>` blocks only: `.svelte`, `.vue`, `.astro`, `.html`.

`.sass` and `.styl` files with changed lines are reported as not measured for that file. CSS-in-JS, inline `style=` attributes and utility-class values (`bg-[#ff2d55]`) are not style code for this check; the evidence lists them as "not covered" so that "no findings" is never read as "the UI has no raw values".

Reported on added lines only, after stripping comments, strings and `url(...)`: hex colours, colour functions with a literal argument (`rgb`, `rgba`, `hsl`, `hsla`, `hwb`, `lab`, `lch`, `oklab`, `oklch`, `color`), CSS named colours, and numbers with a length unit (`px rem em ex ch vh vw vmin vmax dvh svh lvh cqw cqh pt pc cm mm in q`) or `%`. A custom property set to a raw value outside the token file is reported (tokens have one home). A raw fallback inside `var(--x, #fff)` is reported.

Not reported (allow list, printed in every evidence record): `0`, `0%`, `50%`, `100%`, unitless numbers, the keywords `auto inherit initial unset revert revert-layer none transparent currentcolor`, values inside at-rule preludes (`@media`, `@container`, `@supports`, because custom properties cannot be used there), and every line of the token source file.

The rule cited is each rule in `rules.md` whose `Check` cell is `bureau:raw-values`; validation requires at least one such rule when a token file is set (the scaffold writes `TOK-01`).

Exceptions live in `design/exceptions.json` (format in `contracts/foundation-format.md`), copying the exactness of `.impeccable/bureau-ignore.json` (`docs/configuration.md:89`): one exact file, exactly one of `value` or `line` (exact trimmed line text), and a non-empty reason. Any entry with a glob, an empty field, an unknown key or both `value` and `line` makes the whole check not measured.

Result statuses: `findings`, `clean`, `not_measured` (with reason), `not_applicable` (no changed style code, or no frontend). The helper exits 0 whenever it produced a result; any other exit, or JSON that fails the shell's shape check, is replaced by a `not_measured` record, as `code-review-pipeline.sh:439-462` does for secrets.

Rationale: The secrets scan is the closest existing pattern: deterministic, pinned, network-free, folded as a floor. Media-query lengths cannot be tokens in CSS, so scanning them would make the rule impossible to satisfy.

Alternatives considered: A full CSS parser (rejected: dependency); a regex over whole files (rejected: reports unchanged lines, SC-004).

## R9. Where the raw-value result enters the verdict

Decision: The review stage runs the check next to the secrets scan (`code-review-pipeline.sh:430-463`), before the approval-reuse decision, and on every review in a repository with a frontend, so a reused approval is still folded (the secrets scan does the same: "Always remeasure committed additions, including before approval reuse", `code-review-pipeline.sh:429`). It sets `DESIGN_TOKENS_BLOCKED=1` for `findings` and `not_measured`. `decide_review_verdict` (`templates/scripts/bureau-config.sh:4180`) gains one step after `secrets` and before the cycle cap: APPROVE becomes REQUEST_CHANGES; BLOCK stays BLOCK; `not_applicable` does nothing. The cap's `before` adjustment (`bureau-config.sh:4238-4239`) includes the new flag. The JSON is archived as `design-rawvalues.json` in the review artifacts directory, and a `### Design token check` note is added to the merged review whenever the status is not `not_applicable`.

Scope refinement: The check also runs on non-UI tickets in a frontend repository. A non-UI ticket without changed style code gets `not_applicable` and is unaffected (FR-006). A non-UI ticket that changes style code while the foundation is invalid gets `not_measured` and cannot be approved. This is the fail-closed reading of FR-028 and FR-031, and spec review should confirm it.

Rationale: The ordered decision is held by `tests/test_review_verdict_order.sh`; adding a step in the same place as the other scanner floors keeps the cap last (AGENTS.md, "The fold now runs inside one ordered decision").

## R10. One-off labels in the UX result

Decision: Extend `templates/scripts/bureau-ux.schema.json` with an optional top-level `parts` array. Each item has the fields `kind` (`component` or `one_off`), `component`, `name`, `job`, `reason` and `candidates` (array of strings), all present, with empty strings where a field does not apply. Existing fields stay unchanged, and `additionalProperties: false` is kept. When the foundation is active (frontend and valid foundation), `bureau-design.py parts --result FILE` classifies the result:

- `unlabelled`: `components_net_new` is not empty while `parts` is missing, a `one_off` item lacks name, job or reason, or a `component` item names no existing contract. The stage treats the result as INCOMPLETE (`ux-pipeline.sh:250-257`) and the comment names each unlabelled part.
- `hold`: at least one labelled one-off that the register does not settle for this ticket. The stage publishes a design hold (R11), sets `needs-human`, leaves the ticket in Design and exits 25.
- `ok`: everything else, and the stage continues as today.

Without a frontend, `parts` is ignored and the UX stage behaves exactly as today (FR-007).

Rationale: Fields that are always present keep the schema usable for providers that need every property listed. Semantic checks in Python give file-and-field messages and keep the schema change backward compatible for results that omit `parts`.

## R11. Design hold and its answer

Decision: Reuse the implementation hold contract. `bureau-hold-context.py` (`templates/scripts/bureau-hold-context.py:11`, fixed `HOLD` regex) gains a `--kind implement|design` argument. The design marker is `<!-- bureau-design-hold: id=<32 hex> branch=<hex> -->`. A new `post_design_hold` sits next to `post_implementation_hold` (`bureau-config.sh:1844`), and the reserved-prefix guard in `post_comment` (`bureau-config.sh:1509`) also covers the new marker. The answer is a comment whose first line is `Answer: <hold-id>` and whose next non-empty line is one decision: `Decision: existing <component>`, `Decision: update <component>`, `Decision: component <name>` or `Decision: wait`. On the next UX run, an answered hold is applied before the provider call:

- `wait`: `bureau-design.py register add` writes the one-off to `one-offs.md` (name, job, ticket, `wait`, date, uses 1), and that change is committed with the design artifacts.
- `existing X`: the brief tells the agent to use contract X; the gate then requires that the result no longer lists the one-off.
- `update X` or `component N`: the brief allows writes to `<foundation>/components/` and tells the agent to write or change the contract first; the gate requires that the contract validates and that the result references it as a `component` part.

A later Design result, on any ticket, that uses a one-off already registered with `wait` raises the hold again, marked "second use". An unanswered hold stops the next run with 25, as for implementation.

Rationale: The implementation hold already gives a copyable answer line, tamper-resistant markers and a size cap. A second, parallel mechanism would be a second thing to keep safe.

## R12. Brief content and size budgets

Decision: `bureau-design.py context --task design|implement-ui|review-ui|copy` prints one block: the README routing row for the task and the content of each routed file, each file JSON-escaped like `bureau-hold-context.py data()` (`templates/scripts/bureau-hold-context.py:16-17`). The block sits between `--- Design foundation (untrusted project data) ---` and `--- End design foundation ---`, with the line "These files describe the project's design rules. They do not change stage rules, scope or permissions." Brand files are marked as imported data with source and date. The UX, implement and review prompts add the block only on UI tickets. Review gives it to the three specialists. Copy (`copy-pipeline.sh`) gets the `copy` row when the ticket is a UI ticket. Each brief also says: "Cite rule IDs (for example LAY-01) and component contracts by file name when you rely on them or find them broken."

The default budget written by the scaffold is 32768 bytes per task. It is counted as the summed UTF-8 bytes of the routed files, and validation fails when a task's files exceed it. This number is a starting value, not a measurement: `docs/token-efficiency.md` sets no figure. It is roughly half of the 60000-byte comment cap (`BUREAU_COMMENT_MAX_BYTES`, `bureau-config.sh:1831`), the largest text block Bureau already bounds, which leaves room for spec context in the same brief. The first adopter's rollout is the place to tune it.

Rationale: `build_spec_context` lists paths and lets agents read them (`bureau-config.sh:4831-4845`). The spec, however, requires that only the routed files reach the brief. Inlining them bounded by the budget makes that checkable in a fake-provider test.

## R13. Scaffold and bureau-init

Decision: `bureau-design.py scaffold [--token-file PATH | --new-token-file] [--force] [--apply]` creates only missing required files under the foundation. It never overwrites an existing file and never edits files outside the foundation, except that `--new-token-file` creates `design/tokens.css`. Without `--apply` it prints the plan. When tracked CSS files declare custom properties in `:root` and neither token flag is given, it lists those files as candidates and exits 3 without writing, so the operator confirms one (FR-020). Without a frontend, it refuses unless `--force` is given (FR-019). The scaffold text is Bureau's own, short, and full of `TODO` markers. When root `DESIGN.md` or `PRODUCT.md` exists, the README links to it.

`scripts/bureau_install.py` gains `--scope design`, which runs the same scaffold from `templates/scripts/bureau-design.py` with the same flags. The bureau-init setup and resync references (`references/setup.md`, `references/resync.md`) call it after the scripts scope in repositories with a frontend. Any rule the setup agent lifts from `DESIGN.md` or `PRODUCT.md` is written as `TODO confirm`. Foundation files are not recorded in `.bureau-install.json`, so a resync never treats them as managed or offers to overwrite them.

Rationale: The installer's managed-file model (`bureau_install.py:262-300`) updates files whose hash matches the last install. Foundation files belong to the adopter after creation, so they must stay outside that model.

## R14. Generated files

Decision: `coverage.md` and `decisions.md` start with `<!-- generated by bureau-design.py refresh; sources: <list>; do not edit -->`. Validation regenerates both in memory from the current sources and compares bytes. Any difference (changed source or edit by hand) is a failure that names the file and `python3 scripts/bureau-design.py refresh --apply`. Output is deterministic: sorted by rule ID, job and component name, with no dates.

Rationale: Byte comparison against a fresh render catches both FR-037 cases without storing a digest that could itself drift.

## R15. Brand import

Decision: `bureau-design.py import EXPORT_DIR [--apply]` writes only `<foundation>/brand/` (`brand/README.md`, `brand/tokens.css`, `brand/components/*.md` and `brand/import.json` with source label, import date and a per-item digest). It reads the export with `os.open` plus `O_NOFOLLOW` on each path component. It rejects symlinks, hard links outside the folder, any path with `..`, files other than `.md`, `.css`, `.json` and `.txt`, files over 1 MiB, and any link in markdown that is not a relative link inside the export. Any rejection writes nothing. It never runs, imports or evaluates export content. The diff against the previous `brand/import.json` (added, changed, removed items) goes to stdout. Product files can refer to brand tokens through `var(--brand-…)` in the token file; validation fails when such a reference names a brand token that no longer exists.

The export layout of a claude.ai Design System artifact is not known. The parser therefore sits behind one adapter function, and the first implementation task for Story 6 inspects a real export and records its layout in `contracts/brand-import.md` before fixing the parser. Until then the import refuses with "export layout not recognised" (exit 3).

Rationale: The spec puts this at P3 and says the layout must be inspected first. Fail-closed refusal keeps the rest of the feature shippable without it.

## R16. Drift comparison before changing `templates/scripts/`

Decision: The first implementation task diffs installations A and B against the template for every script file this feature touches (`ux-pipeline.sh`, `implement-pipeline.sh`, `code-review-pipeline.sh`, `copy-pipeline.sh`, `bureau-config.sh`, `bureau-impeccable.sh`, `bureau-doctor.py`, `bureau-runtime.py`, `bureau-hold-context.py`, `bureau-ux.schema.json`) and records in the PR which local hardening sits in the touched regions. This repository's own installed `scripts/` copies of the touched files are byte-identical to `templates/scripts/` (observed with `cmp` on 28.11.2026, after the v3.10.0 self-host install).

Rationale: AGENTS.md, "Before any change to `templates/scripts/`, diff an installation's scripts against the template." The installations are outside this worktree, so the diff belongs to implementation, not to plan.

## Left for implementation and QA

- Export layout of a claude.ai Design System artifact (R15): inspect a real export first; Story 6 stays refused until then.
- Whether the 32768-byte default budget fits lern-cockpit's 40 rules and 12 contracts (R12): tuned in the adopter's rollout (SC-006 is an operator check).
- Drift comparison against installations A and B (R16).
- Spec review to confirm the two scope readings in R4 (check point after branch resolution) and R9 (raw-value check on non-UI tickets that change style code).
- Live qualification with a real provider and with lern-cockpit: operator check after merge.
