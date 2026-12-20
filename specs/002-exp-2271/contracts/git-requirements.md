# Reader contract — Git requirements

This contract covers the published Markdown, field manual and pending changelog entry. The CLI and runtime interfaces stay unchanged.

## Wording and placement

**General prerequisite (FR-001, FR-002)**

> Bureau's shared runtime requires Git 2.26 or later. The test suite requires Git 2.28 or later because the fixtures use `git init -b` to create temporary repositories on `main`.

Keep both facts and the literal option together in the same row, paragraph or step. Equivalent concise wording is fine. A link to another section cannot supply a missing fact.

**Historical clarification (FR-002)**

> **Current Git requirements.** The runtime requires Git 2.26+. Today's test suite requires Git 2.28+ because fixtures use `git init -b`.

Place this clarification beside each historical prerequisite. Keep the original account of scoped configuration, tested versions and unverified execution intact. A document that mentions only a feature version or a past observation needs one current clarification near that discussion. Feature-specific requirements remain attached to their own operations.

## Source coverage

Line numbers locate the original passages before editing. Recheck the surrounding text if lines move. Version labels below expand to `docs/release-notes-v<version>.md`.

| Source and starting lines | What must survive the clarification |
|---|---|
| `README.md:21` | Keep both general minimums within the requirements row, alongside the separate Git 2.38+ rule for merge-only worker reuse and the other tools. |
| `docs/migration.md:308,702,755,1772` | Cover the v3.12.3 dependency step, v3.11.0 upgrade overview, `--show-scope` step and older pre-change checklist independently. Preserve the 2.50.1 observation and unverified 2.26 execution at 755. |
| `docs/migration.md:1535,1625` | Retain the v3.5 merge-only requirement and the v3.2 hook behavior. Keep the feature prerequisite understandable when read alone. |
| `docs/configuration.md:550,958`, `docs/releases.md:165`, `references/update.md:17` | Preserve hook behavior and explain scoped askpass discovery where it occurs. Neither an upgrade summary nor a configuration entry should imply the runtime needs 2.28. |
| `docs/release-notes.md:33,83` | Cover dependencies and known limitations separately. The protected-settings claim rests on Git version history. Only a current Git was run. |
| 3.0.0-rc.1, 3.0.0-rc.2, 3.0.0, 3.0.1, 3.0.2 | Annotate each historical dependency paragraph. |
| 3.1.0-rc.1, 3.1.0-rc.2, 3.1.0, 3.2.0-rc.1, 3.2.0, 3.2.1 | Annotate each dependency paragraph. Retain the later Git hook and fixture observations in the 3.2 notes. |
| 3.4.0 line 78 and 3.5.0 lines 33, 147 | Keep the 2.55 hook behavior and both 2.38+ reuse passages distinct from the current general minimums. |
| 3.12.0 lines 17, 61, 93, 119 | Give each of the four passages a current clarification. Preserve both validation caveats, including unverified 2.26 execution and the separate 2.50.1 record. |
| 3.12.1, 3.12.2, 3.12.3, 3.13.0 | Annotate each dependency paragraph. Preserve merge-only requirements and the 3.13.0 validation record. |
| `docs/stage-protocol.md:84`, `docs/adr/0008-preserved-merge-only-workers.md:30`, `CONTRIBUTING.md:18,83` | Keep the 2.38+ merge-tree requirements for reuse and base-merge verification. Give contributors the suite prerequisite where they read the test instructions. |
| `docs/troubleshooting.md:508`, `SECURITY.md:51–55` | Add current context near the hook discussion. Preserve the Git 2.54 and 2.55 details. |
| `CHANGELOG.md:115` | Place a present-day clarification by the dated 3.12.0 scoped-configuration entry. Preserve the original validation claims and all other historical version observations. Leave the Unreleased pointer untouched. |

## Publication and adoption

- **FR-003.** `README.md` maps to `docs/site/index.html`. Each affected top-level `docs/*.md` maps to `docs/site/<lowercase-stem>.html`, including all affected release notes. The renderer excludes `CODEX-SUPPORT-PLAN.md`. The nested ADR, other root files, update reference and fragment have no site page. In each generated passage, readers must see the same activities, versions, reason and caveats as in Markdown.
- **FR-004.** Add only `changes/unreleased/git-minimums.md` for this change. Use `section: Documentation`, one blank line and one nonempty `- ` item. Indent continuation lines by at least two spaces. Include the general prerequisite, contributor upgrade below 2.28, no runtime upgrade or resync for this clarification, and actual validation limits. Keep Git 2.26 execution unverified.
- **FR-005.** Only documentation, its generated counterparts and that fragment change in implementation. Preserve tests, fixtures, templates, scripts and workflows. No release operation or new check is part of this change.
