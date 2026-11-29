section: Fixed

- Reject trailing newlines in committed-secret finding blob IDs, path digests and rule IDs, and accept PR head OIDs only at exactly 40 or 64 hexadecimal characters with an absolute-end anchor. Invalid helper output remains unmeasured and held. **Upgrade:** resync `code-review-pipeline.sh`; no configuration migration. Validation: real-jq malformed-locator tests reproduce the newline failures without the fix and pass with absolute-end anchors, with head-OID and rule-ID regressions; no full-suite or hosted-platform validation.
