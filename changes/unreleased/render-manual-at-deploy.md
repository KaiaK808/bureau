section: Documentation

- Pages builds the field manual from Markdown on `main`. Feature PRs leave the release snapshot unchanged. **Upgrade:** Make Pandoc available on `PATH` for the docs check and full test suite. Run `bash tests/test_docs.sh` after editing Markdown. Only release PRs and publication records run `python3 -B scripts/render_docs.py --ref vX.Y.Z` with the actual tag and commit `docs/site`. Adopters need no resync. Validation covers local rendering, link and snapshot checks and the workflow definition. Live deployment was not tested.
