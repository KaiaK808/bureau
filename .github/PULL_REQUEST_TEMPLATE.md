<!--
Thanks for the PR. Follow the shape of the existing merged PRs on `main` —
short Summary, What changed, Test plan, After merge. See any of the recent
merged PRs (e.g. #22, #24, #26) for the reference shape.

Small PRs merge fast. Wide PRs get pushed back to smaller ones.
-->

## Summary

<!-- 1-3 sentences on why this change is here. What problem does it solve? -->

## What changed

<!-- Bullet list of the concrete changes. Reference file paths. -->

-
-

## Test plan

- [ ] Each new guard test includes a negative control that fails on the unchanged code, named in this pull request
- [ ] `bash tests/run.sh` — all green
- [ ] `bash -n` clean on any modified shell scripts
- [ ] `shellcheck -S warning -e SC1091,SC2034,SC2155,SC2086` silent on modified pipeline scripts
- [ ] Manual smoke test relevant to the change (describe)

## Docs

<!-- Docs travel with code. For user-facing changes, add a changes/unreleased/<slug>.md fragment (format: changes/README.md), run python3 scripts/changelog.py check, and state upgrade/resync actions, compatibility impact, and known limits. Do not add entries directly under Unreleased in CHANGELOG.md. Link docs/migration.md changes when existing installs are affected. Config schema versions are not release numbers. -->

## After merge

<!-- What still needs to happen after this lands (target-repo resync, follow-up ticket, etc.). Delete if nothing. -->
