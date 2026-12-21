# Data model — Child-only memory policy

The [specification](spec.md#key-entities) concerns one process at a time. The policy adds no persistent Bureau entity. The following records describe the existing inputs and the temporary evidence needed for validation.

## Profile and environment

| Field | Rule |
| --- | --- |
| `HOME`, `CODEX_HOME` | Tests supply temporary directories. The adapter retains the selected home through both environment policies. |
| `config.toml` | Test with no profile file and with `memories = true` under `[features]` plus `generate_memories = true` and `use_memories = true` under `[memories]`. Compare existence and bytes before and after each attempt. |
| Saved memory | Seed a synthetic file under the fixture's `memories/`. Check directory entries and bytes for changes. Never inspect real memory data. |
| Parent environment | Compare inside the adapter process around `run` on success and failure. Report only whether the environment changed. |

One profile can serve many calls. Its values never decide whether Bureau includes the overrides. These fixtures test Bureau's handling of the profile. A fake does not implement Codex's configuration precedence.

## Stage call

A call has a runner, stage, phase, environment policy, requested sandbox and attempt identity. Phase comes from `--phase`, then `BUREAU_PROVIDER_PHASE`, then the stage name. The [contract](contracts/codex-exec.md) specifies how each supported Codex call maps to one ordered argument list. Memory feature, generation and use are three independent false values for that child.

1. Bureau resolves the runner and checks authentication. A login check creates no execution record.
2. A refusal ends the call before execution. An allowed call builds its own arguments, applies existing restrictions and launches the child.
3. Success and failure both end that attempt. A later pass creates a new call with the same mandatory policy.

## Test observation

Key each expected call by profile, filtering mode, stage, phase and attempt. Retain the fake's ordered argument array, its output path and the adapter outcome in the temporary fixture. Match `-o` to that attempt's `final.txt` and sibling `result.json`. The latter reports the original stage and a normalized phase. `templates/scripts/bureau-evidence.py:27–30,451–455` hashes unlisted tags such as `digest` and `upstream_port`, so retain the original case names for diagnostics.

Require a one-to-one match between expected launches and fresh captures. Missing, reused, extra or misidentified captures fail before checking settings. Keep fixture evidence out of production receipts and published files.
