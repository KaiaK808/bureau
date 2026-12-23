# Bureau field manual

The manual comes from `README.md` and `docs/*.md`. For an ordinary PR, stage new sources and linked files and run `bash tests/test_docs.sh` from the repository root. The check uses Pandoc to render a temporary site. The installed runtime does not need Pandoc. Leave the HTML and assets here unchanged. This hand-written README is the only file in this directory that feature PRs may edit.

Only release PRs and publication records run `python3 -B scripts/render_docs.py --ref vX.Y.Z` with the actual tag and commit `docs/site`. The docs check validates the snapshot on release branches, release tags and publication record branches. For a preview, set `PREVIEW` to an empty directory outside the checkout and run `python3 -B scripts/render_docs.py --ref main --output-dir "$PREVIEW"`. Open `index.html` there.

The check verifies source hashes, local links, anchors, directory indexes and repository targets. Refs must be valid single-component Git names containing only letters, digits, dots, underscores and hyphens, with no dot segments or URL escaping. Repository paths must match the Git index, including staged additions and the directories they imply, with exact case and the correct blob/tree kind. Untracked files and intent-to-add entries cannot become published targets. Query-only and fragment-only links stay on the current page. Embedded repository files require `raw=true` to serve file bytes. Site directory links require an `index.html`, and every site fragment must match a target `id` or `name`. The planning analysis in `CODEX-SUPPORT-PLAN.md` remains a historical Markdown document.

The [published manual](https://kaiak808.github.io/bureau/) follows `main`. Maintainers enable GitHub Actions as the Pages source and restrict the `github-pages` environment to `main`. On matching pushes or manual dispatch from `main`, Pages checks out `refs/heads/main`, renders with `--ref main` into a fresh directory and uploads that directory without Jekyll processing.

The CSS design assets remain in `assets/colors_and_type.css` and `assets/docs.css`. No server, external font request, client JavaScript or account is required to read the field manual.
