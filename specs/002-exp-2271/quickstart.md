# Validate the Git prerequisite documentation

Use this guide during implementation and QA. It describes future checks. Planning did not run them.

## Setup

Start at the repository root in the feature checkout. The runtime requires Git 2.26+. Use Git 2.28+ for the suite because fixtures use `git init -b`. There is no need to install or exercise Git 2.26.

Use Python 3.9+ and Pandoc to generate the manual. The checks use Bash 3.2+ and local fixtures. The full suite also needs the tools in `tests/README.md`, including jq and GNU timeout, and Node.js 18+ for the scheduler.

Before the documentation edits, save the starting revision in the same shell and note existing work. For a later QA session use the pre-implementation revision as `base`.

```bash
base=$(git rev-parse HEAD)
git status --short --untracked-files=all
```

## Regenerate the manual

After the Markdown changes, use the repository-link ref recorded in `docs/releases.md` for this checkout.

```bash
python3 -B scripts/render_docs.py --ref v3.13.1
git diff "$base" --name-only -- docs/site
```

Compare the output paths with the [source coverage table](contracts/git-requirements.md#source-coverage). Every changed mapped source needs its corresponding page. Investigate unrelated output or link changes. Regenerate after corrections. If Pandoc is unavailable, report the missing build dependency and leave regeneration pending.

## Operator scenario — read one prerequisite at a time

```bash
git grep -n -E '2\.2[678]' -- README.md docs
git grep -n -i -E 'git( before| version)?[[:space:]]+2\.|2\.2[678]' -- '*.md' ':!specs/**'
```

Review **every** match in context, including wrapped HTML and inline code. The second search extends the review to lowercase Git references, feature requirements, release history and files outside the manual, including `references/update.md`. Check the [coverage table](contracts/git-requirements.md#source-coverage) for passages that a line-oriented search could miss.

Read the README row and each migration prerequisite separately, including the scoped askpass step and the older checklist. Open the corresponding local HTML files and repeat. A reader on Git 2.26 or 2.27 must be able to identify the shared runtime as eligible and the test suite as requiring newer Git because fixtures use `git init -b`. Neither version qualifies for merge-only worker reuse. Fail a passage that requires the reader to follow a link to learn the distinction.

## Contributor scenario — compare source, manual and entry

```bash
cat changes/unreleased/git-minimums.md
python3 scripts/changelog.py check
bash tests/test_docs.sh
```

Both checks must exit 0. Read the new fragment directly because default `git grep` can miss untracked files. Compare it with the README, the manual, the current release notes and each affected historical page. Use the [version table](data-model.md#reader-decisions) to check that Git 2.28 meets both general minimums while merge-only reuse still requires 2.38+. A contributor below 2.28 needs to upgrade Git before running the suite. This change requires no runtime upgrade or resync.

Require a present-day label on historical clarifications. In particular, check the v3.12.0 evidence and the current protected-settings limitation. A green documentation check supplies no execution evidence on Git 2.26.

## Scope and pre-review checks

```bash
git diff --name-status "$base" --
git ls-files --others --exclude-standard
git diff --exit-code "$base" -- tests/ templates/ scripts/
git diff --check "$base" --
```

Compare both tracked and new paths to the initial state. Expect only the intended Markdown, mapped HTML and one new Documentation fragment. The protected-path diff must be empty and the whitespace check must exit 0. Inspect the fragment for whitespace too if untracked. The Unreleased pointer and other pending entries stay unchanged.

Before requesting review, run the existing constitution checks in the implementation or QA stage.

```bash
bash tests/test_no_internal_refs.sh
bash tests/run.sh
```

Record actual commands, exit codes and remaining limits. Expect zero for each check. Report missing tools or permission denials separately from failed assertions. No release, live service checks or CI interaction is needed.
