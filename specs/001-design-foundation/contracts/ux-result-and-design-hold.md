# Contract: UX result `parts` and the design hold

## Schema addition (`templates/scripts/bureau-ux.schema.json`)

One optional top-level property. All existing properties, `required` and `additionalProperties: false` are unchanged.

```json
"parts": {
  "type": "array",
  "items": {
    "type": "object",
    "additionalProperties": false,
    "properties": {
      "kind": {"type": "string", "enum": ["component", "one_off"]},
      "component": {"type": "string"},
      "name": {"type": "string"},
      "job": {"type": "string"},
      "reason": {"type": "string"},
      "candidates": {"type": "array", "items": {"type": "string"}}
    },
    "required": ["kind", "component", "name", "job", "reason", "candidates"]
  }
}
```

The UX prompt asks for `parts` only when the foundation is active, and adds: "List every UI part you use. For a part the foundation's `components/` covers, give kind component and its contract name. For anything else, give kind one_off with name, the user job it serves and why no contract fit, and list the contracts you considered."

## Gate in `ux-pipeline.sh` (after the result is parsed, before commit and routing)

| `parts` status | Stage behaviour |
|---|---|
| foundation not active | today's behaviour, `parts` ignored |
| `unlabelled` | `DESIGN_STATUS=INCOMPLETE`; comment lists each unlabelled part and what is missing; routed to Spec Review as today |
| `hold` | design artifacts committed and pushed; design hold published; `needs-human`; ticket stays in Design; exit 25 |
| `ok` | today's COMPLETE/INCOMPLETE/NEEDS_HUMAN routing |

## Design hold comment

```text
<!-- bureau-design-hold: id=<32 hex> branch=<hex of branch name> -->
🧩 Design needs a decision on a part outside the design system.

Part: <name>
Job: <job>
Why nothing fit: <reason>
Candidates the agent considered: <list or "none">
<"This is the second use of a registered one-off (first: <ticket>, <date>)." when applicable>

Reply with a new comment. First line: `Answer: <id>`. Next line, one of:
- `Decision: existing <component>`: use an existing part
- `Decision: update <component>`: change that component's contract to cover this
- `Decision: component <name>`: make this a new component
- `Decision: wait`: keep it as a one-off until a second use
Then remove `needs-human`; the Design stage runs again.
```

With several one-offs in one result, one hold comment lists them all, and the answer carries one `Decision:` line per part, in the same order, each prefixed with the part name: `Decision: <part> wait`.

`post_comment` prefixes `## Bureau update` to any ordinary comment that starts with `<!-- bureau-design-hold:`, as it does today for `Answer:` and the implementation hold marker, so automation cannot forge a hold.

## Answer handling on the next UX run

`bureau-hold-context.py --kind design` returns the latest hold for the branch and the answers after it. No answer means the stage exits 25 and prints the `Answer:` line to post. An unreadable decision line means 25 with "decision not understood", and the hold stays. A readable answer is applied before the provider call, as described in research R11. The answer text reaches the brief as untrusted JSON data, like implementation answers.
