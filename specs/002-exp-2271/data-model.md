# Documentation model — Git prerequisites

The unit of review is the passage a reader encounters, such as a table row, upgrade step or compatibility paragraph. These are editorial rules for existing files. They introduce no stored records, configuration keys or runtime states.

## Reader decisions

| Installed Git | Shared runtime minimum met | Bureau test suite minimum met | Merge-only worker reuse Git minimum met |
|---|---|---|---|
| Earlier than 2.26 | No | No | No |
| 2.26 or 2.27 | Yes | No | No |
| 2.28 through 2.37 | Yes | Yes | No |
| 2.38 or later | Yes | Yes | Yes |

Each “Yes” covers only the Git requirement for that activity. Other dependencies and worker eligibility rules still apply. The test suite requires Git 2.28+ because its fixtures use `git init -b` to initialize repositories on `main`. Execution on Git 2.26 remains unverified.

## Content and relationships

| Item | Fields | Rules |
|---|---|---|
| Prerequisite passage | Source, section, audience, activity, minimum, reason | Each general prerequisite contains both activity/version pairs and the fixture reason. Retain the local reason for scoped configuration or merge-tree verification where relevant. |
| Release or feature context | Passage, time frame, feature, version mentioned, recorded evidence, limits | A passage can have several contexts. Label today's guidance in historical text. Preserve every feature-specific threshold, observed version and qualification limit. |
| Manual page | Source path, output path, source digest, repository-link ref | A mapped source yields one page. All its passages carry the same meaning after rendering. Unmapped sources stay Markdown only. |
| Unreleased entry | Section, summary, contributor action, operator action, validation scope | One new Documentation entry carries the same prerequisite and reason. Upgrade Git below 2.28 before running the suite. This clarification requires no runtime upgrade or asset resync. |

## Review sequence

1. Identify each passage and classify its version references as general requirements, feature requirements or recorded observations. A single paragraph can contain all three.
2. Apply the [reader contract](contracts/git-requirements.md) to the source. Keep every independently readable prerequisite complete.
3. Regenerate mapped pages after source edits. A further Markdown edit invalidates that page's previous digest.
4. Compare the source and page against the table above. Review the fragment separately, including the limits of any reported checks. The [validation guide](quickstart.md) covers both reader scenarios.
