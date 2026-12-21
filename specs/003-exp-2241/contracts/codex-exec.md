# Command contract — Bureau to Codex

Applies whenever the background provider starts a Codex stage child (FR-001–005). The interface is the argument array received by the executable.

## Required arguments

Keep `codex exec --json -C <working-directory> -s <sandbox> -o <final-file>`. Add the following adjacent option/value pairs immediately after the final file path, before conditional arguments.

| Option | Value | Effect requested for this process |
| --- | --- | --- |
| `--disable` | `memories` | Turn off the feature |
| `-c` | `memories.generate_memories=false` | Disable generation |
| `-c` | `memories.use_memories=false` | Disable use |

Each cell in the first two columns represents one argument. Use literal Boolean assignments. Keep the final `-` for stdin. Check each pair exactly once in option position, including both separate `-c` tokens. Reject conflicting settings anywhere in the command, including `--enable memories` or a re-enabling `-c`/`--config` assignment. A prompt, environment value or detached string cannot satisfy the contract.

Preserve model, reasoning effort, output schema and result parsing. Protected calls still use pinned instructions, `--ignore-rules`, zero project document bytes, empty fallback filenames and disabled hooks. Read-only requests still use private scratch with restricted writable roots and network access. Existing provider error handling applies if a CLI rejects an option. No fallback may drop these pairs.

## Expected launch matrix

Exercise each named call through the adapter with Codex selected under both `repo.untrusted_env` values and both [fixture profiles](../data-model.md). Each listed stage or phase is a separate expectation. Locations below are relative to `templates/scripts/`.

| Stage | Phase or case | Caller |
| --- | --- | --- |
| `spec` | `specify`, `plan`, `tasks`, `digest` | `spec-pipeline.sh:359,413,428,488` |
| `spec_review` | Stage default | `spec-review-pipeline.sh:16,141` |
| `research` | Stage default | `spec-pipeline.sh:150–152` |
| `ux`, `copy` | Each stage default | `ux-pipeline.sh:17,153`, `copy-pipeline.sh:21,116` |
| `implement` | Failed attempt followed by a fresh successful invocation | `implement-pipeline.sh:25,1239–1240,1367` |
| `qa` | Agent pass with pinned base | `qa-pipeline.sh:21,330,363` |
| `code_review` | `correctness`, `security`, `performance` | `code-review-pipeline.sh:675,700,725` |
| `code_review` | `correctness_late`, `security_late`, `performance_late` when extra evidence triggers follow-up | `code-review-pipeline.sh:775–800` |
| `code_review` | `verdict` for fallback after the review helper returns 3 | `code-review-pipeline.sh:817–845` |
| `conflict_resolver` | With and without a pinned base | `bureau-conflicts.py:454–477`, `bureau-provider.py:509–510` |
| `upstream_port`, `upstream_summary` | Each helper's stage default | `upstream-port.sh:226,758` |

The matrix exercises possible launches independently. An ordinary ticket need not trigger every optional pass. Each additional attempt inherits the contract. The compatibility runner delegates to `implement`.

## Cases without a Codex stage child

- `codex login status` stays unchanged. A successful login alone cannot satisfy a launch expectation.
- `code_review/finding_verifier` must return 22 with the tool-free verifier unavailable diagnostic and zero `exec` captures. The filesystem sandbox cannot provide that tool restriction.
- A deterministic review merge with helper exit 0 has no fallback child. Claude executions retain their existing environment guards and receive no Codex memory arguments.
