# Contract: brand import (P3, layout pending)

`python3 scripts/bureau-design.py import EXPORT_DIR --source LABEL [--apply]`

## Input safety (fixed now)

- `EXPORT_DIR` must be a real directory, not a symlink. Every file is opened with `O_NOFOLLOW` along a path checked component by component.
- Rejected, with nothing written: symlinks; any path with `..` or an absolute path; files other than `.md`, `.css`, `.json` and `.txt`; files over 1 MiB; more than 500 files; markdown links or images whose target is not a relative path inside the export (no `http:`, `https:`, `file:`, `data:` or `javascript:` schemes); executable mode bits; non-UTF-8 text.
- Nothing is executed, imported or evaluated. JSON is parsed with `json.loads` only. CSS is read for `--name: value;` declarations only.
- Imported prose is stored as is under `brand/` and reaches briefs only inside the untrusted-data block (research R12), labelled `brand (imported from <source> on <date>)`.

## Output (fixed now)

Written only with `--apply`, and only under `<foundation>/brand/`:

- `brand/README.md`: the export's README text, with a first line stating the source and date.
- `brand/tokens.css`: brand custom properties, names prefixed `--brand-` when they are not already.
- `brand/components/<name>.md`: brand component notes.
- `brand/import.json`: `{"version":1,"source":LABEL,"imported_at":"YYYY-MM-DD","items":{"<kind>:<name>":"<sha256>"}}`.

Stdout: `{"added":[…],"changed":[…],"removed":[…]}` against the previous `import.json`. Product files (everything outside `brand/`) are never opened for writing; SC-007 is tested by hashing them before and after.

## Layout adapter (pending)

The file layout and token syntax of an exported claude.ai Design System artifact are not known yet. The first Story 6 task inspects a real export, records here which files hold tokens, component notes and the README, and adds a fixture built from that layout (Bureau's own text, not the export's content). Until then `import` exits 3 with "export layout not recognised".
