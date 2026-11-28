# Data model: Design foundation (EXP-2151)

All entities live as files in the adopting repository's foundation folder (`design.foundation`, default `design/`), except configuration (`.bureau.json`) and review evidence (review artifacts directory). File syntax is in [contracts/foundation-format.md](contracts/foundation-format.md). "Fails" below means the validator reports a failure with file and line.

## Configuration (`.bureau.json` → `design`)

| Field | Type | Default | Rules |
|---|---|---|---|
| `foundation` | string | `"design/"` | Relative and inside the repository after `realpath`; no `..`; no symlinked component that leaves the repository. Otherwise a configuration error and the foundation counts as invalid. |
| `frontend` | `"auto"` \| `true` \| `false` | `"auto"` | Any other value is a configuration error. |
| `frontend_reason` | string | none | Required and non-empty when `frontend` is `false`; shown by doctor. |

## Frontend decision (derived, not stored)

| Field | Meaning |
|---|---|
| `frontend` | bool |
| `how` | `config` or `manifest` |
| `reason` | configured reason (for `config`) |
| `matches` | list of `{manifest, dependency, section}` (for `manifest`); doctor names each one |

States: `config:false` → no foundation topic; `config:true` or a manifest match → foundation required; a manifest that cannot be read → required and invalid (fail closed).

## Design foundation (folder)

Required: `README.md`, `rules.md`, `tokens.md` plus the token source file it names, `components/` (at least one contract), `wording.md`, `routes.json`, `one-offs.md`. Optional: `flows/`, `exceptions.json`, `brand/`. Generated: `coverage.md`, `decisions.md`.

Validity: valid when the validator reports no failure. Failure classes: missing file, structure, duplicate ID, broken reference, budget overrun, `TODO`/`TODO confirm` left, stale generated file, configuration.

## Read-first README → Route entry

| Field | Rules |
|---|---|
| task | one of `design`, `implement-ui`, `review-ui`, `copy`; each must appear exactly once |
| read | comma-separated foundation-relative paths; a path ending in `/` means every `.md` file directly in that folder; each must exist |
| budget | positive integer (bytes); the summed size of the routed files must not exceed it |

## Rule

| Field | Rules |
|---|---|
| id | `^[A-Z]{2,5}-[0-9]{2,3}$`, unique in `rules.md` |
| rule | one line, non-empty, states a pass-or-fail condition (not machine-checked beyond non-empty) |
| strength | `must`, `should`, `must-not` |
| verifier | `automated`, `assisted`, `manual` |
| check | `-`, `bureau:<id>` (must be a known Bureau check: `raw-values`), or `<namespace>:<id>` declared by the adopter (accepted, listed in coverage as not verified by Bureau) |
| source | non-empty; `ours` must be followed by `:` and a reason |
| decided | `<who> <YYYY-MM-DD>` |

Relationships: `automated` with check `-` → listed in coverage. When a token file is set, at least one rule must have check `bureau:raw-values`.

## Token (documentation row in `tokens.md`)

| Field | Rules |
|---|---|
| token | `--name`; must be declared in the token source file, which in turn must declare no undocumented token |
| use for, avoid, paired with | non-empty; `paired with` may name other tokens (must exist) or `none` |

Token source file: one plain CSS file (`.css`/`.pcss`) inside the repository; holds every raw value. A `var(--brand-…)` reference must name a token in `brand/tokens.css`.

## Component contract (`components/<name>.md`)

| Section | Rules |
|---|---|
| `# <Name>` | title; the file stem is the contract name used in results and flows |
| `## Use for` | one or more bullets, each a user job; feeds the decision map |
| `## Never` | one or more bullets |
| `## Checked by` | one or more bullets, each a rule ID that exists or a check reference |
| `## Tokens` (optional) | bullets naming tokens that exist |

Other sections (habitat's purpose, variants, states, anatomy, accessibility) are allowed and ignored.

## Wording entry (`wording.md` table)

`Says | Never says | Why`, all non-empty.

## Route (`routes.json`)

`{ "version": 1, "widths": [int…], "routes": [{ "id", "path", "widths"? }] }`. Rules: version 1; `id` unique `^[a-z0-9-]+$`; `path` starts with `/`; widths integers 200–3840, unique; a route without `widths` uses the top-level list; at least one route. Consumed by the render check ticket, validated here.

## Flow (`flows/<name>.md`, optional)

Ordered `## Step <n>: <title>` sections, each with `Screen:`, `Components:` (comma-separated contract names or registered one-off names), `Allowed when:` and a `Fails:` list of at least one `- <condition> → <what the user sees>`. Fails when a field is missing or a component is unknown.

## One-off label (in a UX result, `parts[]`)

| Field | Rules |
|---|---|
| kind | `component` or `one_off` |
| component | contract name when `kind` is `component`, else empty |
| name, job, reason | non-empty when `kind` is `one_off` |
| candidates | contract names the agent considered (may be empty) |

## One-off register entry (`one-offs.md` table)

`Name | Job | Ticket | Decision | Date | Uses`. Decision is one of `existing`, `update`, `component`, `wait`; Uses is a positive integer. State flow:

```text
labelled in result → hold (needs-human) → answer
  wait      → entry (uses 1)  → same name used again on another ticket → hold "second use" → answer …
  existing  → no entry; result must use the named contract
  update    → contract changed in components/ → result references it
  component → new contract in components/ → result references it
```

## Brand part (`brand/`)

`README.md`, `tokens.css`, `components/*.md` and `import.json` (`{source, imported_at, items: {path: sha256}}`). Written only by the import, never by product edits. Validation treats brand prose as data and checks only references into it.

## Generated file (`coverage.md`, `decisions.md`)

Header comment naming the generator and sources. Valid only when it is byte-equal to a fresh render.

## Raw-value result (review evidence `design-rawvalues.json`)

| Field | Meaning |
|---|---|
| `tool` | `design-rawvalues` |
| `base`, `head` | pinned commits |
| `status` | `findings`, `clean`, `not_measured`, `not_applicable` |
| `reason` | non-null for `not_measured` and `not_applicable` |
| `findings[]` | `{file, line, value, rule_ids}` (at most 50 listed, `findings_omitted` counts the rest) |
| `exceptions_used[]` | `{file, value or line, reason}` |
| `not_measured_files[]` | files with changed lines the check could not parse |
| `not_covered` | fixed list (CSS-in-JS, inline styles, utility classes, at-rule preludes) |
| `allow_list` | the values never reported |
| `blocking` | true for `findings` and `not_measured` |
