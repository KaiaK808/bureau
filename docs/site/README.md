# Bureau field manual

Canonical content is README.md and docs/*.md. Run `python3 scripts/render_docs.py` from the repository root after editing those files. The optional documentation build dependency is Pandoc; the installed runtime does not need it. Generated HTML retains the shared field-manual CSS and can be opened directly as local files.

`tests/test_docs.sh` checks source hashes, site-contained links and pinned GitHub repository paths without requiring Pandoc. Repository files and directories outside the site use GitHub blob/tree URLs at `main`; use `--ref TAG` when rendering a release. Embedded repository files add `raw=true` to serve file bytes. Do not hand-edit generated pages. The planning analysis in CODEX-SUPPORT-PLAN.md remains a historical Markdown document, linked from the acceptance record when useful.

The published manual is at https://kaiaak808.github.io/bureau/. Maintainers enable Pages with source GitHub Actions in repository settings once. The Pages workflow uploads only `docs/site` on matching main pushes or manual dispatch; it deploys the static artifact directly without Jekyll processing, so no `.nojekyll` file is needed.

The CSS design assets remain in `assets/colors_and_type.css` and `assets/docs.css`. No server, external font request, client JavaScript or account is required to read the field manual.
