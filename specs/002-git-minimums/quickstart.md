# Validate the Git prerequisite documentation

## Setup

Start at the repository root. Record the starting revision and any existing work before editing. For a later check, use the same starting revision as `base`. Use the local PR merge base as `pr_base` for the whole-change review.

```bash
base=$(git rev-parse HEAD)
pr_base=$(git merge-base origin/main HEAD)
git status --short --untracked-files=all
git --version
```

The documentation checks use Python, Pandoc, Bash and Git. Do not install other Git versions or run the full suite for this documentation check.

## Check the reader decisions

Review the [current source passages](contracts/git-requirements.md#source-coverage) in isolation, including the README row and each migration prerequisite.

1. **Operator.** Earlier docs incorrectly listed Git 2.26 as the runtime minimum. That version introduced `git config --show-scope` for scoped askpass discovery. The runtime needs Git 2.36+ because the boundary lists worktrees with `git worktree list --porcelain -z`. Production merge-only worker reuse still requires Git 2.38+. In a partial clone with a promisor remote, read-only recovery requires Git 2.45 or later. Older Git versions ignore `GIT_NO_LAZY_FETCH` and may fetch missing objects lazily.
2. **Contributor.** The fixtures need Git 2.28+ for `git init -b`. The full test suite needs Git 2.45+ because the SIGKILL recovery test relies on `GIT_NO_LAZY_FETCH` to prevent downloads of missing objects. Git first honored this setting in 2.45. A merge-only worker test uses `git merge-tree --write-tree`, added in Git 2.38. Compare the [decision table](data-model.md#reader-decisions) with the contributor guide, current release notes and pending fragment.

Check that hook version details, the Git 2.50.1 admission observation and the protected-settings caveat survive. Read the single-line Documentation bullet for both upgrade actions and the limits of validation on Git 2.50.1.

Check the escalation lookup in a temporary directory with a tab-separated `logs/escalations.log`. Run the command from the troubleshooting guide with `ISSUE` unset, empty and set to a full identifier. The first two cases must fail without printing records. The last must print only `ESCALATED` rows for that exact identifier in field three. Include a longer identifier, a different event and matches in the reason and branch fields.

## Regenerate and compare the manual

```bash
python3 -B scripts/render_docs.py --ref v3.13.1
git diff "$base" --name-only -- docs/site
```

Expect the index and the eight pages mapped from the changed top-level documents. Compare each passage with its Markdown source, including inline commands, links and validation limits. Investigate unrelated output. Regenerate after source corrections.

## Run the documentation checks

```bash
python3 -B scripts/changelog.py check
bash tests/test_docs.sh
bash tests/test_no_internal_refs.sh
git diff --check
git diff --stat "$base" -- templates tests scripts .github
git diff --exit-code "$base" -- CHANGELOG.md 'docs/release-notes-v*.md' 'docs/site/release-notes-v*.html'
for file in CHANGELOG.md docs/release-notes-v*.md
do
    git show "$base:$file" | cmp - "$file" || exit 1
done
while IFS= read -r -d '' file
do
    if grep -rn $'\342\200\224' "$file"
    then
        exit 1
    else
        [ "$?" -eq 1 ] || exit 1
    fi
done < <(git diff --name-only --diff-filter=ACMR -z "$pr_base" --)
git status --short --untracked-files=all
```

The three documentation checks and whitespace check must exit zero. The protected-path and history diffs must be empty. Compare each historical Markdown file and the changelog byte for byte with the starting revision. The punctuation search must print no matches. Check the final paths against the starting state. Report the Git version used and the limits of the checks. Documentation validation supplies no execution evidence on the minimum versions.
