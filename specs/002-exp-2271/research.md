# Research — Git prerequisites

The maintainer chose documentation only on 2026-12-20. The [specification](spec.md) supplies the two minimums. The evidence below comes from the existing checkout. It establishes where the requirements apply and what earlier releases reported.

## Which operation needs which Git version?

**Decision** — Keep Git 2.26+ for the shared runtime. Specify Git 2.28+ for Bureau's test suite because fixtures use `git init -b` to create temporary repositories on `main`.

**Rationale** — `README.md:21` documents the runtime floor. `docs/configuration.md:958` explains scoped configuration discovery and `templates/scripts/bureau-boundary.py:643–654` uses `--show-scope`. The shell harness at `tests/lib/harness.sh:54` and Python fixture at `tests/shared_runtime_test.py:63` both pass `init -q -b main`. A contributor on Git 2.27 can meet the runtime requirement and still fail during repository setup.

**Alternatives considered** — A single 2.28 floor would needlessly direct operators to upgrade. Reworking fixtures to support older Git, adding a guard test or qualifying Git 2.26 would exceed the selected option.

## How wide is the editorial change?

**Decision** — Make every prerequisite self-contained. In documents that mention only a feature version or a recorded environment, add a short present-day clarification near the relevant discussion. See the [coverage table](contracts/git-requirements.md#source-coverage) for the passages to revisit.

**Rationale** — Readers can enter `docs/migration.md` at the v3.12.3 upgrade, the v3.11.0 upgrade or the older pre-change checklist. A search for the two general minimums alone misses `docs/stage-protocol.md:84` (“Git before 2.38”), `docs/troubleshooting.md:508` (lowercase “git 2.54”) and `docs/release-notes-v3.4.0.md:78` (hook behavior on 2.55). Merge-tree verification retains its own Git 2.38+ requirement.

**Alternatives considered** — A link to the README would make an isolated upgrade step ambiguous. Replacing all version numbers would erase feature requirements and test history.

## How can a current requirement coexist with a release record?

**Decision** — Label additions to historical text **Current Git requirements**. Keep the existing account of each release, including its limitations. Apply this to the dated v3.12.0 changelog passage too. Leave the Unreleased pointer and published releases alone.

**Rationale** — `docs/release-notes.md:83` bases support for the protected-settings check on version history and records execution only on a current Git. `docs/release-notes-v3.12.0.md:93,119`, `docs/migration.md:755` and `CHANGELOG.md:115` distinguish recorded checks on Git 2.50.1 from unverified execution on 2.26. The suite minimum says nothing about which version an earlier release ran.

**Alternatives considered** — Retrofitting the suite requirement into an old dependency list without a time label would imply a historical claim. Removing the old limitations would overstate validation.

## How should the field manual be regenerated?

**Decision** — Use the existing Pandoc renderer with `--ref v3.13.1`, the repository-link pin recorded in `docs/releases.md:31` and visible in `docs/site/index.html`. Review the generated diff against the Markdown changes.

**Rationale** — `scripts/render_docs.py:17–18` defines the source map. Its `main()` renders the whole map, inserts the source digest and rewrites links. `docs/site/README.md:3–5` describes the build and forbids hand edits. `tests/test_docs.sh:4–14` checks source hashes, and the link checks validate destinations. A valid hash cannot establish that the wording answers either reader's question.

**Alternatives considered** — The default ref would move existing repository links to `main`. Editing the HTML or its hash by hand would bypass generation. Adding pages for unmapped files would expand the manual's scope.

## How should the change ship?

**Decision** — Use one `Documentation` fragment, `changes/unreleased/git-minimums.md`. Describe the contributor action, absence of runtime or resync work, actual checks and remaining evidence limits.

**Rationale** — `changes/README.md:3–19` and `scripts/changelog.py:31–68` define the one-item format and pointer-only Unreleased section. The fragment reaches contributors without changing release metadata.

**Alternatives considered** — Direct Unreleased edits violate the parser contract. A new validator would change the test surface and conflict with FR-005.

All design questions are resolved. Renderer availability and output differences, final passage coverage, fragment validity and test results remain for implementation and QA. Execution on Git 2.26 remains unverified and is outside this change.
