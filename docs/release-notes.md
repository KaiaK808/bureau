# Bureau v3.11.0 — Secrets stay on the machine

**Published release · 2026-12-02 · source tag `v3.11.0`.** The [GitHub Release](https://github.com/KaiaK808/bureau/releases/tag/v3.11.0), "Bureau v3.11.0 — Secrets stay on the machine", is published as latest on 2026-12-02. Annotated tag `v3.11.0` (tag object `57f24b51eb9bbf7e2216cf9d0231185a859a9f67`) points at merge commit `7183012e271a0e898e02f0dd553cbac58ebdbabd` of [#194](https://github.com/KaiaK808/bureau/pull/194), merged on 2026-12-02. v3.11.0 is a minor release on [v3.10.0](release-notes-v3.10.0.md).

The release includes [#186](https://github.com/KaiaK808/bureau/pull/186), [#187](https://github.com/KaiaK808/bureau/pull/187), [#188](https://github.com/KaiaK808/bureau/pull/188), [#189](https://github.com/KaiaK808/bureau/pull/189), [#190](https://github.com/KaiaK808/bureau/pull/190) and [#192](https://github.com/KaiaK808/bureau/pull/192) in first-parent merge order. All content changes are merged. The [changelog](../CHANGELOG.md#3110---2026-12-02) collects all six release fragments; #187 contains design documentation without a fragment. The locator-anchor fix belongs to #189.

## What changed since v3.10.0

### Security

**Redact outbound publication before transport (#190).** Generated Linear comments, implementation holds and acceptance briefs, GitHub PR comments, titles, bodies and squash/merge messages, and Telegram alerts and log tails pass through local secret redaction before delivery. The scanner combines shared rules, log/publication extensions and exact caller credentials from a private snapshot. It separates its status, bounded notice and body so comment capping cannot remove the scanner notice or mistake body text for one. The optional notice follows the review binding footer. Large same-attempt hold retries drain their input before returning the saved envelope, and every failed hold publication names its failed step without printing the body.

Publication input for Linear, GitHub and Telegram now refuses CR (including CRLF), NUL, other C0 controls except HT/tab and LF, DEL and C1 controls (U+007F through U+009F) before scanning. The scanner exits 2 with no stdout; helpers withhold publication and log `Secret scanner failed; publication stopped.` Required review reservation/verdict, PR creation and merge-message failures retain stage exit 18; required implementation holds retain 24 with a step-specific diagnostic. Diagnostic comments and alerts remain best effort; withholding them cannot override a selected human hold or stage exit. Acceptance delivery remains pending for retry. A failed review reservation stops before paid specialist calls and retains local `not_measured` evidence and `REQUEST_CHANGES` when the secret check is unavailable.

Hits add `Bureau redacted N value(s) before publishing (rules: a, b).`; exact caller-credential hits also warn that the secret should be rotated. Helpers suspend xtrace while copying credentials, scanning and handing text to transports, restoring the caller's trace state on return. Stage-level `bash -x` can still trace unredacted input before the helper call; that local debug output must not be shared. Import output and scanner failures cannot forge a successful publication result. Dry runs retain their behavior. Rebase merge messages and direct Git pushes are outside this publication path. See [publication redaction](configuration.md#secret-scanning-and-provider-log-exports).

### Added

**Local provider-log scanning and redacted exports (#189).** `bureau-redact.py scan` reports per-file/rule counts without changing originals; `export` creates a separate private copy with original SHA-256 digests and a `REDACTION.txt` manifest. Both inspect raw and decoded JSON strings using shared secret rules, log-only extensions and exact inherited credentials. These extensions do not widen the blocking committed-secret rules.

Exports replace every Claude/Codex streaming payload subtree and initial Claude block, including harmless prose and nested dynamic keys, with a fixed marker. Fragment envelopes retain only known event names, integer indices from 0 to 1,000,000 and opaque export-local references whose mapping stays in memory; other values and unknown names are masked. Malformed fragments and unexpected walker failures omit the whole affected record. Complete messages, snapshots, done records and tool results receive normal scanning. Original detection spans remain binding across omissions, including private-key blocks crossing fragment and complete-record boundaries. Output JSON keeps valid container whitespace and closing delimiters. `fragment_payloads_omitted` counts replaced subtrees, not nested strings, or one per malformed omitted record. Consumers must accept marker strings and opaque IDs.

Only `scan` assembles recognized fragments for lifetime and lifecycle-segment counts. Above 16,777,216 characters or 262,144 relevant records per file, it records one `stream-limit` note and continues individual-record scanning, so fragment-spanning counts may be incomplete. Nested decoding allows four levels and 4,194,304 decoded characters per JSONL record. Export never assembles fragments, follows no source symlinks, writes through held directory descriptors and rescans outputs; unsafe files are omitted. Raw logs remain unchanged. Other encodings, cross-file secrets and arbitrary private prose remain outside coverage. See [operator commands and export limits](configuration.md#secret-scanning-and-provider-log-exports).

**Offline release pre-flight (#188).** Maintainers can check every tracked text blob in an immutable commit/tag or tracked plus non-ignored untracked working files for internal references and shared secret patterns. Optional private terms stay outside repository trees. Whole-run masking protects diagnostics even when a secret is detected later or overlaps another match. Original-line matching preserves literal underscores, asterisks and punctuation; only ASCII letters/digits exclude outer boundaries. Generic private host suffixes require host context; tailnet and configured hosts remain strict. Bare all-letter private hosts without context need explicit configuration.

Working-file reads refuse symlink traversal and scan replacement links as text. Immutable blobs stream once per distinct object ID in chunks of at most 1 MiB, with a 256 MiB blob bound and strict response checks. Usage/Git/input failures block with exit 2 without argument values or tracebacks; findings block with 1. Binary files are counted but not audited. Under `tests/`, every rule scans only full-line `#` comments; test bodies remain outside this check. This is a maintainer release step with no adopter action or runtime change. See [published-text pre-flight](releases.md#pre-flight-the-published-text).

### Fixed

**Measure committed-secret ranges up to 5,000 changed files (#192).** The review scanner measures surviving changed paths in one sorted pass, checking the fixed total bound after unsafe-path validation and before any blob read, including exception policy. Larger ranges still hold review as blocking `not_measured` with the distinct reason `changed files exceed the secret scan limit`; other failures keep the generic reason. The 1 MiB per-version blob bound, 15-second Git command timeout, per-file patch validation, global 20-finding cap, suppression counts and metadata masking remain. There is no limit override or configuration migration.

**Anchor finding locators at the absolute end (#189).** The parser rejects trailing newlines in blob IDs, path digests and rule IDs and requires head OIDs of exactly 40 or 64 hexadecimal characters. Malformed helper output remains unmeasured and held. Resync the review parser/pipeline with the secret helper.

### Documentation

**Published v3.10.0 record (#186).** The tag/merge, GitHub Release, six review rounds and their limits, first-pass gate suites, CI history including the earlier artifact-upload job rerun, and tested-tree comparisons remain in the unchanged [archived notes](release-notes-v3.10.0.md) and [historical validation record](releases.md#v3100-validation-record). These are historical facts, not v3.11.0 validation; only a source checkout update is needed for this record.

**Design foundation specification (#187).** The [specification](../specs/001-design-foundation/spec.md), plan, tasks, data model, research and contracts describe a future design foundation, brand import, UX holds and review evidence. This merge is documentation only: its proposed commands, gates and configuration are not installed features and require no adopter action.

## New files

| File | Installation and purpose |
|---|---|
| `templates/scripts/bureau-redact.py` | Scripts scope; local log scan/export and outbound publication redaction. |
| `scripts/release_preflight.py`, `scripts/release-preflight-exceptions.json` | Source-only offline release pre-flight and narrowly scoped exception policy. |
| `specs/001-design-foundation/` | Source-only design specification, plan, tasks and contracts; no runtime activation. |
| `docs/release-notes-v3.10.0.md` | Unchanged archive of the previous release notes. |

## Configuration and exit-code changes

No `.bureau.json` key is added, changed or given a new default in v3.11.0; no configuration migration is required.

| Behavior | Default and operator action |
|---|---|
| Outbound generated prose | Redaction and control-character refusal apply by default after scripts resync; no enable switch. Produce LF-only text without forbidden controls. |
| Committed-secret review floor | Remains always on; one pass measures up to 5,000 changed files, larger ranges remain held with the distinct limit reason. No limit overrides. |
| Provider-log `scan` / `export` | Optional local operator commands; originals stay local and unchanged. Review copies before sharing. |
| Release pre-flight | Required maintainer step before tag authorization and against the tag; no adopter resync for this source-only tool. |
| Existing optional features | Semgrep, Trivy and merge-charter enrollment remain opt-in; acceptance declarations remain optional and test-wrapper stage routing stays dormant. |

The v3 exit vocabulary is unchanged. Scanner exit 2 is a local scanner failure, not the queue-empty meaning of a top-level stage exit 2; required publication failures keep stage exits 18/24 as described above. No new dependency is required: Bash 3.2+, Python 3.9+, git and jq remain, with Node 18+ for the shared scheduler and authenticated `gh` for background GitHub stages. Redaction and release pre-flight use the Python standard library and local Git, without a scanner binary, database or live provider.

## Upgrade an existing installation

**From v3.10.0.** Follow [Upgrade from v3.10.0](migration.md#upgrade-from-v3100) for source selection, drain/backup, drift comparison, complete scripts preview/apply, optional local log commands, refusal recovery, diagnostics and restart/dispatch recipes. Resync `bureau-redact.py` with the provider, secrets, scan, acceptance, review-context and hold-context helpers, `bureau-config.sh` and `code-review-pipeline.sh`, plus the remaining scripts scope. Restart every driver together. No interfaces, CI or workflows resync is required; `--update` remains configuration-only.

Outbound redaction and control-character refusal take effect without opt-in. The committed-secret floor stays on. Log scan/export remain explicit local commands; release pre-flight and the two documentation merges require no adopter action beyond the source update. There is no new design-foundation runtime to enable.

**From earlier versions.** Apply the cumulative steps through [v3.10.0](migration.md#upgrade-from-v392), then this upgrade. Live adopter qualification remains pending.

## Compatibility and rollback

Configuration schema versions 1 and 2, Spec Kit 1.2.2, the v3 exit vocabulary and current-workspace prepare/finish protocol remain. CRLF publication sources must be regenerated with LF; embedded forbidden controls require correction before retry. Log exports are incomplete by design and may replace payload objects with marker strings. Pattern detection cannot guarantee that arbitrary prose or encodings are safe to share.

For rollback, pause dispatch, stop drivers and follow the [restore procedure](migration.md#restore-the-pre-upgrade-installation) to restore the complete v3.10.0 asset and installer set from the private backup, preserving subsequent work and shared holds/evidence. Restoring v3.10.0 removes outbound redaction and refusal safeguards; it cannot retract already published text, undo credential exposure or revoke credentials. Rotate exposed credentials through their issuer before reusing them. Never delete leases or reset user-owned worktrees to clear a hold.

## Validation

The merged content baseline is main `dd7449b`. Changes follow first-parent merge order:

| PR | Merge commit | Change |
|---|---|---|
| [#186](https://github.com/KaiaK808/bureau/pull/186) | `2aec296` | v3.10.0 publication record |
| [#187](https://github.com/KaiaK808/bureau/pull/187) | `cb64794` | Design foundation specification, plan and tasks; no fragment |
| [#188](https://github.com/KaiaK808/bureau/pull/188) | `2db6334` | Offline release pre-flight |
| [#189](https://github.com/KaiaK808/bureau/pull/189) | `2062a7c` | Provider-log scan/export and absolute-end locator anchors |
| [#190](https://github.com/KaiaK808/bureau/pull/190) | `2e79d1e` | Outbound publication redaction and control-character refusal |
| [#192](https://github.com/KaiaK808/bureau/pull/192) | `dd7449b` | Committed-secret scan in one pass up to 5,000 changed files |

The fragments record focused offline checks at their individual revisions: pre-flight matcher/tree/batch/symlink/scaling cases on current and system Python; log export regressions, negative controls and performance checks on Python 3.9.6 and 3.14.7; real-jq malformed-locator regressions; and 40 outbound-publication plus 42 secret tests in the publication fix round. The committed-scan bound fragment states no separate validation result. The v3.10.0 publication facts are maintainer-supplied. See [fragment validation](../CHANGELOG.md#3110---2026-12-02); these historical checks do not qualify the combined release.

The maintainer-supplied release review, both gate suites, release CI, final candidate/tag tree comparisons and published-text pre-flight are recorded below. The release PR changed documentation only. No manual live injection sample was run for v3.11.0, and adopter qualification remains pending.

| Release check | Result / reference |
|---|---|
| Independent release review rounds | Two rounds on the release PR. Round 1 on `2a17110` returned CHANGES with one P2 finding: the changelog's Documentation section did not list #187 (design-foundation specification), so the release status wrongly said both documents cover every PR. Fixed in `b4896d8` (documentation only), which describes #187 as proposed functionality with no installed feature or adopter action. Round 2 on `b4896d8` approved with no findings, with file and line evidence. |
| macOS gate suite and tested ref | Exactly `2a17110`, two shards: 211 of 211 (105 and 106) on the first pass, no reruns (2026-12-02). |
| Remote gate suite and tested ref | `openclaw-01`, exactly `2a17110`, two shards: 211 of 211 (105 and 106) on the first pass, no reruns (2026-12-02). |
| Release PR CI jobs, runs and results | [#194](https://github.com/KaiaK808/bureau/pull/194) at `b4896d8`: `test` workflow pull-request [run 46883332742](https://github.com/KaiaK808/bureau/actions/runs/46883332742), passed on the first attempt. |
| Release-branch and main push CI jobs, runs and results | Release-branch push at `b4896d8`: `test` workflow [run 46883322074](https://github.com/KaiaK808/bureau/actions/runs/46883322074), passed on the first attempt. Main push on merge commit `7183012`: `test` workflow [run 46907451678](https://github.com/KaiaK808/bureau/actions/runs/46907451678), passed on the first attempt. Content baseline main `dd7449b` (before the release branch): `test` workflow [run 46833371673](https://github.com/KaiaK808/bureau/actions/runs/46833371673), passed on its second attempt; on the first attempt hosted macOS full shard 4/7 failed in the ticket kill-switch test with a 45-second subprocess timeout on a slow runner, and the rerun of the failed job passed. |
| Tag CI jobs, run and result | Tag `v3.11.0`: `test` workflow [run 46907480298](https://github.com/KaiaK808/bureau/actions/runs/46907480298), passed on the first attempt. |
| Final candidate/tag tested-tree comparison (`release_verify`) | `python3 scripts/release_verify.py 2a17110 b4896d8`, `python3 scripts/release_verify.py 2a17110 7183012` and `python3 scripts/release_verify.py 2a17110 v3.11.0` passed: `templates/`, `tests/` and `scripts/` are tree-identical to the tested head `2a17110`; `b4896d8` changed documentation only. |
| Published-text pre-flight (`release_preflight`) | `scripts/release_preflight.py` with private terms: 0 hits on the release head before merge and 0 hits on the tag. |
| Tag object and merge commit | Annotated tag `v3.11.0`, tag object `57f24b51eb9bbf7e2216cf9d0231185a859a9f67`, on merge commit `7183012e271a0e898e02f0dd553cbac58ebdbabd` of [#194](https://github.com/KaiaK808/bureau/pull/194), merged 2026-12-02. |
| Publication date | [GitHub Release](https://github.com/KaiaK808/bureau/releases/tag/v3.11.0), "Bureau v3.11.0 — Secrets stay on the machine", published 2026-12-02 and marked latest. |
| Manual live injection sample and adopter qualification | Manual live injection sample: not run for v3.11.0. Adopter qualification: none recorded yet; adopting installations resync later, each on a separate maintainer decision. |

The published-text pre-flight ran after the maintainer's publication go and before the merge; the documented order runs it before the publication question.

See [release tree verification](releases.md#verify-the-tested-release-trees) and the [published-text pre-flight](releases.md#pre-flight-the-published-text) for the procedures. The manual live injection sample remains a separate release-checklist item.

## Known limitations

- Outbound redaction detects bounded formats and exact available caller credentials; arbitrary encodings, rebase merge messages, direct Git pushes and local pre-call xtrace are outside that publication guarantee. Dry runs retain their behavior.
- Log exports intentionally omit streaming payloads, including harmless text. Scan-only assembly limits and unknown/malformed identities can make fragment-spanning counts incomplete. Cross-file secrets and arbitrary private prose remain outside coverage.
- Release pre-flight scans text, not history or binary content, and under tests only full-line `#` comments. Without private terms, a generic pass cannot establish their absence. Blobs above 256 MiB block with exit 2 and require separate review.
- Committed-secret review covers added committed physical lines within its fixed bounds, not decoded/split secrets or complete history. Ranges above 5,000 changed files remain held; malformed locators and unavailable measurements prevent approval.
- Live providers, transports, manual injection and adopting installations remain unqualified by the focused offline fragment records. Existing merge-charter, acceptance-contract and dormant-wrapper limitations continue; the design foundation remains a specification.
