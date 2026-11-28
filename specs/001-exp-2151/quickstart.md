# Quickstart: validating the design foundation (EXP-2151)

These are the scenarios that prove the feature end to end. They run in throwaway fixture repositories created by the tests, with fake Linear and fake providers, like the existing stage tests. They need no network, no secrets and no new dependency. Formats are in [contracts/foundation-format.md](contracts/foundation-format.md), commands in [contracts/bureau-design-cli.md](contracts/bureau-design-cli.md).

## Prerequisites

Bash 3.2+, Python 3.9+, git, jq. From this repository's root:

```sh
bash tests/run.sh            # whole suite, required before committing runtime changes
bash tests/test_design_foundation.sh   # new: detection, validator, scaffold, refresh, import
bash tests/test_design_rawvalues.sh    # new: raw-value check
bash tests/test_ux_design_foundation.sh  # new: UX gate, parts, hold (fake provider)
bash tests/test_review_verdict_order.sh  # extended: design-token floor
bash tests/test_doctor.sh tests/test_installation.sh tests/test_shared_runtime.sh  # extended
```

## Scenarios

| # | Setup | Action | Expected |
|---|---|---|---|
| 1 | fixture with `package.json` devDependency `@sveltejs/kit`, no `design/` | `bureau-doctor.py` | `ok: false`; error names `design/`, `package.json` and `@sveltejs/kit`, and `python3 scripts/bureau-design.py scaffold --apply` |
| 2 | same, `design.frontend: false`, reason "admin tool only" | doctor | no foundation error; `design_foundation.how == "config"` and the reason shown |
| 3 | no manifest, no `design` key | doctor | no `design_foundation` key, and errors and warnings identical to the same fixture run with the design helper absent |
| 4 | scenario 1, then `scaffold --new-token-file --apply` | `validate` | exit 1; the only failures are `todo`/`todo-confirm` lines; every required file exists |
| 5 | fixture with `src/app.css` declaring `:root { --accent: … }` | `scaffold --apply` without token flag | exit 3, `src/app.css` listed as candidate, nothing written |
| 6 | existing `DESIGN.md` and `PRODUCT.md` | scaffold | both files byte-identical afterwards; `design/README.md` links them |
| 7 | filled valid foundation | `validate`, doctor, `bureau_design_gate` | all three agree (valid); then add a duplicate rule ID: all three report the same `file:line` |
| 8 | invalid foundation, ticket labelled `needs-ux` | run `ux-pipeline.sh`, `implement-pipeline.sh`, `code-review-pipeline.sh` with fakes | each exits 24, no `move_issue` call recorded, one comment naming the failures; a non-UI ticket in the same repo runs as before |
| 9 | same, app protocol | `bureau-runtime.py prepare ISSUE ux` | refused with 24 before a run is claimed |
| 10 | valid foundation, UI ticket, fake provider recording its prompt | UX stage | prompt contains the `design` routing row and the routed files inside the untrusted-data block, no unrouted file, and the cite-rule-IDs instruction; same for implement (`implement-ui`) and review (`review-ui`) |
| 11 | fake UX result with `components_net_new` and no `parts` | UX stage | INCOMPLETE, routed to Spec Review, comment names the part |
| 12 | fake UX result with one labelled one-off | UX stage | design hold comment with the four decisions and `Answer: <id>`; `needs-human`; state unchanged; exit 25 |
| 13 | scenario 12, then answer `Decision: wait`, label removed | UX stage again | register row added and committed; result accepted; a later ticket using the same one-off gets a hold marked "second use" |
| 14 | PR adds `color: #ff2d55` in a `.svelte` style block | review with fake specialists approving | `design-rawvalues.json` has the finding with file, line, value and `TOK-01`; verdict REQUEST_CHANGES |
| 15 | PR adds `color: var(--accent)`; raw value only on unchanged lines; raw value in token file; exact exception | review | no finding; exception listed in the evidence |
| 16 | helper made to fail; `.sass` file changed | review | `not_measured`, APPROVE lowered, BLOCK kept |
| 17 | PR changes no style code | review | `not_applicable`; verdict unchanged; no comment note |
| 18 | change a rule's verifier without refresh; edit `coverage.md` by hand | `validate` | `generated-stale` naming the file and the refresh command; after `refresh --apply`, valid |
| 19 | flow step without `Fails:`; remove `flows/` | `validate` | first fails with `flow-field`; second passes |
| 20 | export fixture with a symlink, an `.sh` file and an `https:` link | `import --apply` | exit 3, nothing written under `design/`; with a clean fixture of the recorded layout, only `brand/` changes and product files hash the same |

## Operator checks after merge (not Bureau tests)

- lern-cockpit expresses its draft rules, contracts and widths in this format (SC-006) and tunes the size budget.
- One live UX, implement and review run with a real provider on a lern-cockpit UI ticket.
- Upgrade path on an existing installation with a frontend: scaffold (or opt out) before the resync, as the changes fragment says.
