# Contract: raw-value check in review

## Placement in `code-review-pipeline.sh`

Next to the committed-secrets scan (currently `code-review-pipeline.sh:430-463`), before the approval-reuse decision, so a reused approval is also folded. It runs only when `bureau_design_active` (frontend). Without a frontend: no run, no file, no note, no policy change (FR-007).

```bash
DESIGN_TOKENS_BLOCKED=0
bureau_without_secrets python3 -I -B "$SCRIPT_REPO/scripts/bureau-design.py" --repo "$PWD" rawvalues \
  --base "$REVIEW_BASE" --head "$REVIEW_HEAD" > "$REVIEW_TMP/design-rawvalues.json" || rc=$?
# rc 130 → exit 130; rc != 0 or shape check fails → write the not_measured record below
```

Fallback record: `{"tool":"design-rawvalues","status":"not_measured","reason":"raw-value check helper or output unavailable","findings":[],"blocking":true}`.

The shell's jq shape check accepts exactly: `tool == "design-rawvalues"`, matching `base`/`head`, a `status` from the four values, `blocking == (status in findings, not_measured)`, `findings` an array of `{file, line (int > 0), value, rule_ids}` with at most 50 items, and `reason` non-null exactly for `not_measured` and `not_applicable`. Anything else is replaced by the fallback.

## Verdict

`decide_review_verdict` reads `DESIGN_TOKENS_BLOCKED` like `SEMGREP_BLOCKED` and `SECRETS_BLOCKED`. New step 7b, after `secrets` and before the cycle cap:

```text
design-tokens: DESIGN TOKEN FLOOR: raw colour or length values on changed style lines, or a check that could not measure, require changes. Downgraded APPROVE to REQUEST_CHANGES.
```

BLOCK stays BLOCK. REQUEST_CHANGES stays. The cap's `before` adjustment treats the flag like the other scanner floors. `tests/test_review_verdict_order.sh` gains the cases: APPROVE+findings → REQUEST_CHANGES; BLOCK+findings → BLOCK; APPROVE+not_measured → REQUEST_CHANGES; APPROVE+not_applicable → APPROVE; REQUEST_CHANGES at cap+findings → BLOCK (cap last).

## Comment and archive

- `design-rawvalues.json` stays in `$REVIEW_TMP` with the other review artifacts (archived the same way as `impeccable.json`).
- When the status is not `not_applicable`, the merged review gets:

```text
### Design token check
status: findings · 2 finding(s) · rule TOK-01
- src/lib/Card.svelte:14 `#ff2d55`
- src/app.css:88 `12px`
exceptions used: src/routes/+layout.svelte `1px` (hairline under the header, approved in TEAM-123)
not covered: CSS-in-JS, inline style attributes, utility classes, at-rule preludes
allow list: 0, 0%, 50%, 100%, unitless numbers, auto, inherit, initial, unset, revert, revert-layer, none, transparent, currentcolor
```

- `not_measured` prints its reason and the files it could not parse. It never says clean.
- `not_applicable` prints nothing in the comment and is recorded only in the JSON. It is never counted as clean in any summary.
