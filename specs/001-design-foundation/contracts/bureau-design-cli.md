# Contract: `scripts/bureau-design.py` command line

Stdlib-only Python 3.9+. Installed with the scripts scope like every other helper. Invoked as `python3 -I -B scripts/bureau-design.py <command> [--repo DIR] [--config PATH]`. `--repo` defaults to the current directory's repository root, and `--config` to `<repo>/.bureau.json`. A missing `.bureau.json` means the defaults (`design/`, `auto`), so adopter CI can run the validator without Bureau's secrets file. The helper reads git objects and files; it never uses the network, never runs repository code and never reads `.env`.

Exit codes are internal to the helper. Stages map any non-zero exit to their own protocol (24 for the precondition, `not_measured` for the review check). They are never stage exits.

| Exit | Meaning |
|---|---|
| 0 | success (valid; plan printed; result produced) |
| 1 | validation failed (failures printed) |
| 3 | refused, nothing written (scaffold needs a token decision; import rejected input or unknown layout; no frontend without `--force`) |
| 4 | usage or configuration error |

## `detect`

Prints `{"frontend": bool, "how": "config"|"manifest", "reason": str|null, "matches": [{"manifest","dependency","section"}], "errors": [str]}`. Exit 0, or 4 on configuration error.

## `validate [--json]`

Validates the configured foundation. Text mode prints one `file:line: code: message` per failure, sorted by file and line, then `design foundation: N failure(s)` or `design foundation: valid`. `--json` prints `{"valid": bool, "foundation": str, "frontend": <detect object>, "failures": [{"file","line","code","message"}]}`. Without a frontend and without a foundation folder it exits 0 with `"applicable": false`. Doctor calls the same `validate()` function in-process.

## `scaffold [--token-file PATH | --new-token-file] [--force] [--apply]`

Prints a plan `{"foundation", "files": [{"path","action":"create"|"exists"}], "token_file", "candidates": [...]}`. With `--apply` it creates only the files marked `create`. It never overwrites a file and never writes outside the foundation, except `design/tokens.css` with `--new-token-file`. Exit 3 when token candidates exist and no token flag was given, or when there is no frontend and no `--force`.

## `refresh [--apply]`

Renders `coverage.md` and `decisions.md`. It prints which files would change, and writes them with `--apply`. Exit 1 if the sources themselves are invalid.

## `context --task design|implement-ui|review-ui|copy`

Prints the brief block described in research R12 to stdout. Exit 1 if the foundation is invalid or the task's files exceed the budget, which the stage gate should already have caught.

## `parts --result FILE --ticket ID`

Reads a UX result JSON and the register. Prints `{"status": "ok"|"unlabelled"|"hold", "unlabelled": [{"name","problem"}], "one_offs": [{"name","job","reason","candidates","second_use": bool}]}`. Exit 0 for any status, and 1 for an unreadable result.

## `register add --name N --job J --ticket ID --decision wait|existing|update|component [--apply]`

Adds or updates a row in `one-offs.md`. A name already present gets `Uses` incremented. The date is today's date in UTC.

## `rawvalues --base SHA --head SHA`

Prints the raw-value result (data-model, "Raw-value result"; [review-evidence.md](review-evidence.md)). Exit 0 whenever a result was produced, including `not_measured`.

## `import EXPORT_DIR --source LABEL [--apply]`

See [brand-import.md](brand-import.md). Exit 3 on any rejected input or an unrecognised layout, and nothing is written.

## Shell wrapper (`templates/scripts/bureau-design.sh`)

- `bureau_ui_ticket <spec-dir>`: needs-UX label or `design.md`. `bureau_impeccable_ui` becomes `enabled && bureau_ui_ticket`.
- `bureau_design_active`: frontend decided true.
- `bureau_design_gate <stage> <spec-dir>`: on a UI ticket in a frontend repository, runs `validate`; on failure posts one comment (first 20 failures, the count, `python3 scripts/bureau-design.py scaffold --apply` or `validate` as the next step) and returns 24. Without a frontend it returns 0 and prints nothing.
- `bureau_design_context <task>`: wraps `context`, empty without a frontend or on a non-UI ticket.
